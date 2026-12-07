"""
DataPulse — Pipeline Engine
Real ETL engine: Bronze (raw) → Silver (cleaned) → Gold (business).
"""

from datetime import datetime
import pandas as pd
from sqlalchemy import inspect
from database import get_session, get_engine, TableRegistry, PipelineRun, LineageEdge, QualityScore, DataProfile, Alert
from pipeline.cleaning import ISSUES_COL, infer_types, is_text
from pipeline.quality import QualityEngine, column_kind
from pipeline.profiler import DataProfiler
from pipeline.schema_tracker import SchemaTracker
from pipeline.alerting import AlertEngine


class PipelineEngine:
    """Executes real ETL transformations through Medallion layers."""

    # ── BRONZE: Raw Ingestion ──────────────────────────────────
    @classmethod
    def ingest_bronze(cls, source_name, df, source_id=None):
        """Ingest raw data into Bronze layer as-is. Returns (table_name, run)."""
        table_name = f"bronze_{source_name}"
        run = cls._start_run(f"{source_name}: ingest → bronze", None, table_name, None, "bronze")
        AlertEngine.clear_outdated(table_name)
        session = get_session()
        engine = get_engine()

        try:
            rows_in = len(df)
            df.to_sql(table_name, engine, if_exists="replace", index=False)

            # Bronze keeps the raw text; schema, profile and quality describe the detected types
            df, _ = infer_types(df)
            # Register table
            previous_rows = cls._register_table(session, table_name, source_name, "bronze", len(df), df, source_id)
            AlertEngine.check_volume_anomaly(table_name, len(df), previous_rows, run.id)
            # Schema snapshot
            SchemaTracker.snapshot(table_name, df)
            # Profile
            cls._save_profiles(table_name, df)
            # Quality
            scores = QualityEngine.score_all(df, last_updated=datetime.utcnow())
            cls._save_quality(session, table_name, "bronze", scores, run.id)
            AlertEngine.check_quality(table_name, scores, run.id)

            cls._complete_run(session, run, "success", rows_in, len(df))
            # Lineage
            cls._set_lineage(session, [f"source:{source_name}"], table_name, "raw_ingest")

            session.commit()
            return table_name, run
        except Exception as e:
            cls._fail_run(session, run, str(e))
            AlertEngine.check_pipeline_failure(f"ingest:{source_name}", str(e), run.id, table_name)
            raise
        finally:
            session.close()

    # ── SILVER: Clean & Validate ───────────────────────────────
    @classmethod
    def clean_silver(cls, bronze_table):
        """Read bronze table, clean it, save to silver. Returns (table_name, run)."""
        silver_name = bronze_table.replace("bronze_", "silver_")
        display = bronze_table.replace("bronze_", "")
        run = cls._start_run(f"{display}: bronze → silver", bronze_table, silver_name, "bronze", "silver")
        AlertEngine.clear_outdated(silver_name)
        session = get_session()
        engine = get_engine()

        try:
            raw = pd.read_sql_table(bronze_table, engine)
            rows_in = len(raw)
            transforms = []

            # 1. Detect types, then remove rows that were identical in bronze
            typed, issues = infer_types(raw)
            converted = [c for c in raw.columns if typed[c].dtype != raw[c].dtype]
            if converted:
                transforms.append(f"detected numbers/dates in {', '.join(converted)}")
            df = typed[~raw.duplicated()].copy()
            issues = issues[df.index]
            dupes = rows_in - len(df)
            if dupes > 0:
                transforms.append(f"removed {dupes} duplicate rows")

            # 2. Lowercase email columns
            for col in df.columns:
                if "email" in col.lower() and is_text(df[col]):
                    df[col] = df[col].map(lambda v: v.lower() if isinstance(v, str) else v)
                    transforms.append(f"lowercased {col}")

            # 3. Flag suspicious values. Never change them: a negative may be a refund.
            for col in df.columns:
                kind = column_kind(col)
                if not pd.api.types.is_numeric_dtype(df[col]) or pd.api.types.is_bool_dtype(df[col]):
                    continue
                if kind == "money":
                    issues[df[col] < 0] += f"negative {col}; "
                if kind == "quantity":
                    q99 = df[col].quantile(0.99)
                    if q99 > 0:
                        issues[df[col] > q99 * 3] += f"extreme {col}; "
            issues = issues.str.rstrip("; ")
            suspicious = issues[issues != ""]

            rows_out = len(df)
            df.assign(**{ISSUES_COL: issues}).to_sql(silver_name, engine, if_exists="replace", index=False)

            cls._register_table(session, silver_name, display, "silver", rows_out, df, parent=bronze_table)
            SchemaTracker.snapshot(silver_name, df)
            cls._save_profiles(silver_name, df)

            # Quality with source comparison
            # The key is the first id column that is (almost) unique; the others just point to other tables
            key_cols = [c for c in df.columns if (c == "id" or c.endswith("_id")) and df[c].nunique() >= len(df) * 0.95][:1]
            scores = QualityEngine.score_all(df, source_df=typed, key_columns=key_cols or None, last_updated=datetime.utcnow())
            cls._save_quality(session, silver_name, "silver", scores, run.id)
            AlertEngine.check_quality(silver_name, scores, run.id)

            if len(suspicious):
                counts = suspicious.str.split("; ").explode().value_counts().to_dict()
                summary = ", ".join(f"{n} {issue}" for issue, n in counts.items())
                transforms.append(f"flagged {len(suspicious)} suspicious rows: {summary}")
                session.add(Alert(
                    severity="warning", category="quality", table_name=silver_name, run_id=run.id,
                    message=f"{len(suspicious):,} suspicious rows in {silver_name}: {summary}", details=counts,
                ))

            run.transformations_applied = transforms
            cls._complete_run(session, run, "success", rows_in, rows_out, rows_in - rows_out)
            cls._set_lineage(session, [bronze_table], silver_name, "clean_validate", "; ".join(transforms))

            session.commit()
            return silver_name, run
        except Exception as e:
            cls._fail_run(session, run, str(e))
            AlertEngine.check_pipeline_failure(f"clean:{bronze_table}", str(e), run.id, silver_name)
            raise
        finally:
            session.close()

    # ── GOLD: Business Aggregations ────────────────────────────
    @classmethod
    def aggregate_gold(cls, gold_name, sql_query, sources, description="aggregation"):
        """Build a Gold table from the given Silver tables. Returns (table_name, run)."""
        full_name = f"gold_{gold_name}"
        run = cls._start_run(f"{gold_name}: silver → gold", ", ".join(sources), full_name, "silver", "gold")
        AlertEngine.clear_outdated(full_name)
        session = get_session()
        engine = get_engine()

        try:
            df = pd.read_sql(sql_query, engine)
            rows_out = len(df)
            df.to_sql(full_name, engine, if_exists="replace", index=False)

            cls._register_table(session, full_name, gold_name, "gold", rows_out, df)
            SchemaTracker.snapshot(full_name, df)
            cls._save_profiles(full_name, df)

            scores = QualityEngine.score_all(df, last_updated=datetime.utcnow())
            cls._save_quality(session, full_name, "gold", scores, run.id)

            cls._complete_run(session, run, "success", 0, rows_out)
            cls._set_lineage(session, sources, full_name, "aggregate", description)

            session.commit()
            return full_name, run
        except Exception as e:
            cls._fail_run(session, run, str(e))
            AlertEngine.check_pipeline_failure(f"aggregate:{gold_name}", str(e), run.id, full_name)
            raise
        finally:
            session.close()

    @classmethod
    def run_gold(cls, configs):
        """Build every Gold table whose Silver tables exist. Returns (run ids, names that failed)."""
        existing = set(inspect(get_engine()).get_table_names())
        run_ids, failed = [], []
        for config in configs:
            if not existing.issuperset(config["sources"]):
                continue
            try:
                _, run = cls.aggregate_gold(config["name"], config["query"], config["sources"], config["description"])
                run_ids.append(run.id)
            except Exception:  # already recorded as a failed run and an alert
                failed.append(config["name"])
        return run_ids, failed

    # ── Helpers ─────────────────────────────────────────────────
    @staticmethod
    def _start_run(name, source, target, layer_from, layer_to):
        session = get_session()
        try:
            run = PipelineRun(
                pipeline_name=name, source_table=source, target_table=target,
                layer_from=layer_from, layer_to=layer_to, status="running", started_at=datetime.utcnow()
            )
            session.add(run)
            session.commit()
            session.refresh(run)
            return run
        finally:
            session.close()

    @staticmethod
    def _complete_run(session, run, status, rows_in, rows_out, rows_dropped=0):
        run.status = status
        run.rows_in = rows_in
        run.rows_out = rows_out
        run.rows_dropped = rows_dropped
        run.completed_at = datetime.utcnow()
        run.duration_sec = round((run.completed_at - run.started_at).total_seconds(), 3)
        session.merge(run)

    @staticmethod
    def _fail_run(session, run, error):
        session.rollback()
        run.status = "failed"
        run.error_message = error
        run.completed_at = datetime.utcnow()
        run.duration_sec = round((run.completed_at - run.started_at).total_seconds(), 3)
        session.merge(run)
        session.commit()

    @staticmethod
    def _register_table(session, name, display_name, layer, row_count, df, source_id=None, parent=None):
        """Create or update the registry entry. Returns the previous row count (None if new)."""
        schema = [{"name": c, "type": str(df[c].dtype)} for c in df.columns]
        existing = session.query(TableRegistry).filter_by(name=name).first()
        previous_rows = existing.row_count if existing else None
        if existing:
            existing.row_count = row_count
            existing.column_count = len(df.columns)
            existing.schema_json = schema
            existing.last_updated = datetime.utcnow()
        else:
            t = TableRegistry(
                name=name, display_name=display_name, layer=layer,
                source_id=source_id, parent_table=parent,
                row_count=row_count, column_count=len(df.columns), schema_json=schema
            )
            session.add(t)
        return previous_rows

    @staticmethod
    def _save_quality(session, table_name, layer, scores, run_id):
        qs = QualityScore(
            table_name=table_name, layer=layer, run_id=run_id,
            completeness=scores["completeness"], accuracy=scores["accuracy"],
            consistency=scores["consistency"], freshness=scores["freshness"],
            uniqueness=scores["uniqueness"], overall=scores["overall"],
            details=scores
        )
        session.add(qs)

    @staticmethod
    def _save_profiles(table_name, df):
        session = get_session()
        try:
            session.query(DataProfile).filter_by(table_name=table_name).delete()
            profiles = DataProfiler.profile_dataframe(df, table_name)
            for p in profiles:
                dp = DataProfile(
                    table_name=table_name, column_name=p["column_name"],
                    data_type=p["data_type"], total_count=p["total_count"],
                    null_count=p["null_count"], null_pct=p["null_pct"],
                    unique_count=p["unique_count"], unique_pct=p["unique_pct"],
                    min_value=p.get("min_value"), max_value=p.get("max_value"),
                    mean_value=p.get("mean_value"), median_value=p.get("median_value"),
                    std_value=p.get("std_value"), top_values=p.get("top_values"),
                    distribution=p.get("distribution")
                )
                session.add(dp)
            session.commit()
        finally:
            session.close()

    @staticmethod
    def _set_lineage(session, sources, target, transform, desc=None):
        """Replace the links that feed a table."""
        session.query(LineageEdge).filter_by(target_table=target).delete()
        for source in sources:
            session.add(LineageEdge(source_table=source, target_table=target, transformation=transform, description=desc))
