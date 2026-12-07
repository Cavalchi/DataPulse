"""
DataPulse — Data Quality Scoring Engine
Computes real quality scores from actual data across 5 dimensions:
Completeness, Accuracy, Consistency, Freshness, Uniqueness.
"""

import re
import unicodedata
from datetime import datetime
import pandas as pd

# Short words must match exactly: "age" is inside "percentage", "idade" inside "cidade", "custo" inside "customer"
_KIND_WORDS = {
    "age": "age", "idade": "age", "cost": "money", "custo": "money", "qty": "quantity", "qtd": "quantity", "qtde": "quantity",
}
_KIND_PARTS = [
    ("email", "email"), ("phone", "phone"), ("telefone", "phone"), ("celular", "phone"),
    ("stock", "stock"), ("estoque", "stock"), ("quantity", "quantity"), ("quantidade", "quantity"),
    ("price", "money"), ("preco", "money"), ("amount", "money"), ("valor", "money"), ("total", "money"),
]


def column_kind(name):
    """What a column holds, judging by its name: email, phone, stock, quantity, age, money or None."""
    plain = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
    for part, kind in _KIND_PARTS:
        if part in plain:
            return kind
    return next((_KIND_WORDS[w] for w in re.split(r"[^a-z]+", plain) if w in _KIND_WORDS), None)


def _to_number(series):
    return pd.to_numeric(series, errors="coerce")


class QualityEngine:
    """Calculate data quality scores from real DataFrames."""

    WEIGHTS = {"completeness": 0.25, "accuracy": 0.25, "consistency": 0.20, "freshness": 0.15, "uniqueness": 0.15}

    # A dataset is fully fresh for a day and fully stale after a week
    FRESH_HOURS = 24
    STALE_HOURS = 24 * 7

    # ── Validation rules by kind of column: each returns True per valid value ──
    ACCURACY_RULES = {
        "email": lambda s: s.astype(str).str.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+"),
        "phone": lambda s: s.astype(str).str.fullmatch(r"(?:[+\-().\sx]*\d){7,18}[)\s]*"),
        "stock": lambda s: _to_number(s) >= 0,
        "quantity": lambda s: _to_number(s).between(0, 10000, inclusive="right"),
        "age": lambda s: _to_number(s).between(0, 150),
        "money": lambda s: _to_number(s) >= 0,
    }

    @staticmethod
    def score_completeness(df):
        """
        Completeness: % of non-null cells in the entire DataFrame.
        A fully complete dataset scores 100.
        """
        if df.empty:
            return 0.0
        total_cells = df.size
        non_null_cells = df.count().sum()
        return round((non_null_cells / total_cells) * 100, 2)

    @staticmethod
    def score_completeness_detail(df):
        """Per-column completeness breakdown."""
        if df.empty:
            return {}
        total = len(df)
        result = {}
        for col in df.columns:
            non_null = df[col].count()
            result[col] = round((non_null / total) * 100, 2)
        return result

    @classmethod
    def score_accuracy(cls, df):
        """
        Accuracy: % of values that pass validation rules.
        Only checks columns that match known patterns.
        If no rules match, returns 100 (no violations detected).
        """
        if df.empty:
            return 100.0

        total_checks = 0
        passed_checks = 0

        for col in df.columns:
            kind = column_kind(col)
            if kind:
                non_null = df[col].dropna()
                total_checks += len(non_null)
                passed_checks += int(cls.ACCURACY_RULES[kind](non_null).sum())

        if total_checks == 0:
            return 100.0
        return round((passed_checks / total_checks) * 100, 2)

    @staticmethod
    def score_accuracy_detail(df):
        """Per-column accuracy issues."""
        issues = {}
        for col in df.columns:
            col_lower = col.lower()
            col_issues = []

            non_null = df[col].dropna()
            if len(non_null) == 0:
                continue

            # Check for negative values in numeric columns
            if pd.api.types.is_numeric_dtype(df[col]):
                if any(k in col_lower for k in ["price", "cost", "amount", "total", "stock"]):
                    neg_count = (non_null < 0).sum()
                    if neg_count > 0:
                        col_issues.append(f"{neg_count} negative values")

                # Check for extreme outliers (IQR method)
                if len(non_null) > 10:
                    q1 = non_null.quantile(0.25)
                    q3 = non_null.quantile(0.75)
                    iqr = q3 - q1
                    if iqr > 0:
                        outliers = ((non_null < q1 - 3 * iqr) | (non_null > q3 + 3 * iqr)).sum()
                        if outliers > 0:
                            col_issues.append(f"{outliers} extreme outliers")

            # Check email format
            if "email" in col_lower:
                invalid = non_null.apply(
                    lambda v: not bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", str(v)))
                ).sum()
                if invalid > 0:
                    col_issues.append(f"{invalid} invalid emails")

            if col_issues:
                issues[col] = col_issues

        return issues

    @staticmethod
    def score_consistency(df_source, df_target, key_columns=None):
        """
        Consistency: % of records that match between source and target.
        If no key columns provided, compares row counts as a proxy.
        """
        if df_source.empty or df_target.empty:
            return 100.0

        if key_columns and all(k in df_source.columns and k in df_target.columns for k in key_columns):
            source_keys = set(zip(*(df_source[key_columns].dropna()[k] for k in key_columns)))
            target_keys = set(zip(*(df_target[key_columns].dropna()[k] for k in key_columns)))
            if not source_keys:
                return 100.0
            matched = len(source_keys & target_keys)
            return round((matched / len(source_keys)) * 100, 2)

        # Fallback: ratio-based consistency
        ratio = len(df_target) / max(len(df_source), 1)
        return round(min(ratio * 100, 100), 2)

    @classmethod
    def score_freshness(cls, loaded_at):
        """100 while the data is recent, dropping to 0 as it becomes stale."""
        if loaded_at is None:
            return 0.0
        age_hours = (datetime.utcnow() - loaded_at).total_seconds() / 3600
        remaining = (cls.STALE_HOURS - age_hours) / (cls.STALE_HOURS - cls.FRESH_HOURS)
        return round(min(max(remaining, 0), 1) * 100, 2)

    @classmethod
    def overall(cls, scores):
        """Weighted average: completeness and accuracy matter most."""
        return round(sum(scores[dim] * weight for dim, weight in cls.WEIGHTS.items()), 2)

    @staticmethod
    def score_uniqueness(df, key_columns=None):
        """
        Uniqueness: % of records without duplicates.
        If key_columns specified, checks uniqueness on those columns.
        Otherwise checks full row uniqueness.
        """
        if df.empty:
            return 100.0

        if key_columns and all(k in df.columns for k in key_columns):
            subset = df[key_columns]
        else:
            subset = df

        total = len(subset)
        unique = len(subset.drop_duplicates())
        return round((unique / total) * 100, 2)

    @classmethod
    def score_all(cls, df, source_df=None, key_columns=None, last_updated=None):
        """
        Compute all 5 quality dimensions and overall score.
        Returns dict with all scores.
        """
        completeness = cls.score_completeness(df)
        accuracy = cls.score_accuracy(df)
        consistency = cls.score_consistency(
            source_df if source_df is not None else df,
            df,
            key_columns
        )
        freshness = cls.score_freshness(last_updated)
        uniqueness = cls.score_uniqueness(df, key_columns)

        scores = {
            "completeness": completeness,
            "accuracy": accuracy,
            "consistency": consistency,
            "freshness": freshness,
            "uniqueness": uniqueness,
        }
        return {
            **scores,
            "overall": cls.overall(scores),
            "detail_completeness": cls.score_completeness_detail(df),
            "detail_accuracy": cls.score_accuracy_detail(df),
        }
