"""
DataPulse — Schema Evolution & Drift Detection
Tracks schema changes over time and detects drift between snapshots.
"""

import hashlib
import json
from datetime import datetime
import pandas as pd
from database import get_session, SchemaSnapshot, Alert


class SchemaTracker:
    """Track and compare schema snapshots to detect drift."""

    @staticmethod
    def extract_schema(df):
        """Extract schema from a DataFrame as a list of column descriptors."""
        columns = []
        for col in df.columns:
            col_type = str(df[col].dtype)
            nullable = bool(df[col].isnull().any())
            columns.append({
                "name": col,
                "type": col_type,
                "nullable": nullable,
            })
        return columns

    @staticmethod
    def schema_hash(columns):
        """Create a deterministic hash of the schema for fast comparison."""
        canonical = json.dumps(columns, sort_keys=True)
        return hashlib.sha256(canonical.encode()).hexdigest()[:16]

    @classmethod
    def snapshot(cls, table_name, df):
        """Take a schema snapshot and save it. Returns (snapshot, drift_detected)."""
        session = get_session()
        try:
            columns = cls.extract_schema(df)
            current_hash = cls.schema_hash(columns)

            # Get previous snapshot
            prev = session.query(SchemaSnapshot) \
                .filter_by(table_name=table_name) \
                .order_by(SchemaSnapshot.created_at.desc()) \
                .first()

            drift = None
            if prev and prev.snapshot_hash != current_hash:
                drift = cls.detect_drift(prev.columns, columns)

            # Save new snapshot
            snap = SchemaSnapshot(
                table_name=table_name,
                columns=columns,
                column_count=len(columns),
                snapshot_hash=current_hash,
            )
            session.add(snap)

            # Generate alert if drift detected
            if drift:
                alert = Alert(
                    severity="warning",
                    category="schema_drift",
                    message=cls.format_drift_message(table_name, drift),
                    table_name=table_name,
                    details=drift,
                )
                session.add(alert)

            session.commit()
            return snap, drift
        finally:
            session.close()

    @staticmethod
    def detect_drift(old_columns, new_columns):
        """Compare two schema snapshots and return drift details."""
        old_map = {c["name"]: c for c in old_columns}
        new_map = {c["name"]: c for c in new_columns}

        old_names = set(old_map.keys())
        new_names = set(new_map.keys())

        drift = {
            "added": list(new_names - old_names),
            "removed": list(old_names - new_names),
            "type_changed": [],
        }

        for col in old_names & new_names:
            if old_map[col]["type"] != new_map[col]["type"]:
                drift["type_changed"].append({
                    "column": col,
                    "old_type": old_map[col]["type"],
                    "new_type": new_map[col]["type"],
                })

        has_changes = drift["added"] or drift["removed"] or drift["type_changed"]
        return drift if has_changes else None

    @staticmethod
    def format_drift_message(table_name, drift):
        """Format drift into a human-readable alert message."""
        parts = []
        if drift["added"]:
            parts.append(f"Columns added: {', '.join(drift['added'])}")
        if drift["removed"]:
            parts.append(f"Columns removed: {', '.join(drift['removed'])}")
        if drift["type_changed"]:
            changes = [f"{c['column']} ({c['old_type']} → {c['new_type']})" for c in drift["type_changed"]]
            parts.append(f"Type changes: {', '.join(changes)}")
        return f"Schema drift in {table_name}: {'; '.join(parts)}"

    @staticmethod
    def get_history(table_name, limit=10):
        """Get schema snapshot history for a table."""
        session = get_session()
        try:
            return session.query(SchemaSnapshot) \
                .filter_by(table_name=table_name) \
                .order_by(SchemaSnapshot.created_at.desc()) \
                .limit(limit) \
                .all()
        finally:
            session.close()
