"""
DataPulse — Data Profiler
Generates statistical profiles for every column of a DataFrame.
Profiles include: type, nulls, uniques, min/max, mean, distribution, outliers.
"""

import pandas as pd
import numpy as np
from datetime import datetime


class DataProfiler:
    """Generate column-level statistical profiles from real data."""

    @staticmethod
    def _infer_semantic_type(series):
        """Infer a human-readable type for a column."""
        if pd.api.types.is_bool_dtype(series):
            return "boolean"
        if pd.api.types.is_integer_dtype(series):
            return "integer"
        if pd.api.types.is_float_dtype(series):
            return "float"
        if pd.api.types.is_datetime64_any_dtype(series):
            return "datetime"

        # Check if string column could be date
        if pd.api.types.is_object_dtype(series):
            non_null = series.dropna()
            if len(non_null) > 0:
                sample = non_null.head(20)
                date_count = 0
                for val in sample:
                    try:
                        pd.to_datetime(val)
                        date_count += 1
                    except (ValueError, TypeError):
                        pass
                if date_count >= len(sample) * 0.8:
                    return "date_string"
            return "string"

        return "unknown"

    @staticmethod
    def _compute_distribution(series, n_bins=10):
        """Compute histogram distribution for numeric columns."""
        try:
            non_null = series.dropna()
            if len(non_null) < 2:
                return None

            counts, bin_edges = np.histogram(non_null, bins=min(n_bins, len(non_null.unique())))
            buckets = []
            for i in range(len(counts)):
                buckets.append({
                    "range": f"{bin_edges[i]:.2f} - {bin_edges[i+1]:.2f}",
                    "count": int(counts[i]),
                })
            return buckets
        except (ValueError, TypeError):
            return None

    @classmethod
    def profile_column(cls, series, column_name):
        """Profile a single column and return a dict of stats."""
        total = len(series)
        null_count = int(series.isnull().sum())
        non_null = series.dropna()
        unique_count = int(series.nunique())

        profile = {
            "column_name": column_name,
            "data_type": cls._infer_semantic_type(series),
            "total_count": total,
            "null_count": null_count,
            "null_pct": round((null_count / max(total, 1)) * 100, 2),
            "unique_count": unique_count,
            "unique_pct": round((unique_count / max(total, 1)) * 100, 2),
            "min_value": None,
            "max_value": None,
            "mean_value": None,
            "median_value": None,
            "std_value": None,
            "top_values": [],
            "distribution": None,
        }

        if len(non_null) == 0:
            return profile

        # Top values (most frequent)
        value_counts = non_null.value_counts().head(5)
        profile["top_values"] = [
            {"value": str(val), "count": int(count)}
            for val, count in value_counts.items()
        ]

        # Numeric stats
        if pd.api.types.is_numeric_dtype(series):
            profile["min_value"] = str(round(float(non_null.min()), 4))
            profile["max_value"] = str(round(float(non_null.max()), 4))
            profile["mean_value"] = round(float(non_null.mean()), 4)
            profile["median_value"] = round(float(non_null.median()), 4)
            profile["std_value"] = round(float(non_null.std()), 4) if len(non_null) > 1 else 0.0
            profile["distribution"] = cls._compute_distribution(non_null)

        # String stats
        elif pd.api.types.is_object_dtype(series):
            lengths = non_null.str.len()
            if lengths.notna().any():
                profile["min_value"] = str(int(lengths.min()))
                profile["max_value"] = str(int(lengths.max()))
                profile["mean_value"] = round(float(lengths.mean()), 2)

        # DateTime stats
        elif pd.api.types.is_datetime64_any_dtype(series):
            profile["min_value"] = str(non_null.min())
            profile["max_value"] = str(non_null.max())

        return profile

    @classmethod
    def profile_dataframe(cls, df, table_name=None):
        """Profile every column in a DataFrame. Returns list of column profiles."""
        profiles = []
        for col in df.columns:
            p = cls.profile_column(df[col], col)
            if table_name:
                p["table_name"] = table_name
            profiles.append(p)
        return profiles

    @classmethod
    def summary(cls, df):
        """Quick summary stats for a DataFrame."""
        return {
            "total_rows": len(df),
            "total_columns": len(df.columns),
            "total_cells": df.size,
            "total_nulls": int(df.isnull().sum().sum()),
            "null_pct": round((df.isnull().sum().sum() / max(df.size, 1)) * 100, 2),
            "total_duplicates": int(df.duplicated().sum()),
            "memory_mb": round(df.memory_usage(deep=True).sum() / (1024 * 1024), 3),
            "column_types": {
                col: cls._infer_semantic_type(df[col])
                for col in df.columns
            },
        }
