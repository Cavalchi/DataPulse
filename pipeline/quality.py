"""
DataPulse — Data Quality Scoring Engine
Computes real quality scores from actual data across 5 dimensions:
Completeness, Accuracy, Consistency, Freshness, Uniqueness.
"""

import re
from datetime import datetime, timedelta
import pandas as pd


class QualityEngine:
    """Calculate data quality scores from real DataFrames."""

    # ── Common validation rules by column name pattern ─────────
    ACCURACY_RULES = {
        "email": lambda v: bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", str(v))),
        "phone": lambda v: bool(re.match(r"^[\d\+\-\(\)\s]{7,20}$", str(v))),
        "price": lambda v: pd.notna(v) and float(v) >= 0,
        "cost": lambda v: pd.notna(v) and float(v) >= 0,
        "amount": lambda v: pd.notna(v) and float(v) >= 0,
        "total": lambda v: pd.notna(v) and float(v) >= 0,
        "quantity": lambda v: pd.notna(v) and 0 < float(v) <= 10000,
        "age": lambda v: pd.notna(v) and 0 < float(v) <= 150,
        "unit_price": lambda v: pd.notna(v) and float(v) >= 0,
        "stock": lambda v: pd.notna(v) and float(v) >= 0,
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
            col_lower = col.lower()
            for pattern, rule in cls.ACCURACY_RULES.items():
                if pattern in col_lower:
                    non_null = df[col].dropna()
                    total_checks += len(non_null)
                    for val in non_null:
                        try:
                            if rule(val):
                                passed_checks += 1
                        except (ValueError, TypeError):
                            pass
                    break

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
            source_keys = set(df_source[key_columns].apply(tuple, axis=1))
            target_keys = set(df_target[key_columns].apply(tuple, axis=1))
            if not source_keys:
                return 100.0
            matched = len(source_keys & target_keys)
            return round((matched / len(source_keys)) * 100, 2)

        # Fallback: ratio-based consistency
        ratio = len(df_target) / max(len(df_source), 1)
        return round(min(ratio * 100, 100), 2)

    @staticmethod
    def score_freshness(last_updated, max_age_minutes=60):
        """
        Freshness: Score based on how recent the data is.
        100 = just updated, 0 = older than max_age_minutes.
        """
        if last_updated is None:
            return 0.0

        if isinstance(last_updated, str):
            last_updated = datetime.fromisoformat(last_updated)

        age = (datetime.utcnow() - last_updated).total_seconds() / 60
        if age <= 0:
            return 100.0
        if age >= max_age_minutes:
            return 0.0
        return round((1 - age / max_age_minutes) * 100, 2)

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
    def score_all(cls, df, source_df=None, key_columns=None, last_updated=None, max_age_minutes=60):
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
        freshness = cls.score_freshness(last_updated, max_age_minutes)
        uniqueness = cls.score_uniqueness(df, key_columns)

        # Weighted average: completeness and accuracy matter most
        weights = {
            "completeness": 0.25,
            "accuracy": 0.25,
            "consistency": 0.20,
            "freshness": 0.15,
            "uniqueness": 0.15,
        }
        overall = round(
            completeness * weights["completeness"] +
            accuracy * weights["accuracy"] +
            consistency * weights["consistency"] +
            freshness * weights["freshness"] +
            uniqueness * weights["uniqueness"],
            2
        )

        return {
            "completeness": completeness,
            "accuracy": accuracy,
            "consistency": consistency,
            "freshness": freshness,
            "uniqueness": uniqueness,
            "overall": overall,
            "detail_completeness": cls.score_completeness_detail(df),
            "detail_accuracy": cls.score_accuracy_detail(df),
        }
