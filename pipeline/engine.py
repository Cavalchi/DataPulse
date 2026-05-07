"""
DataPulse — Pipeline Engine
Real ETL engine: Bronze (raw) → Silver (cleaned) → Gold (business).
"""

import time
import traceback
from datetime import datetime
import pandas as pd
from database import get_session, get_engine, TableRegistry, PipelineRun, LineageEdge, QualityScore, DataProfile
from pipeline.quality import QualityEngine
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
        session = get_session()
        engine = get_engine()

        try:
            rows_in = len(df)
            df.to_sql(table_name, engine, if_exists="replace", index=False)

            # Register table
            cls._register_table(session, table_name, source_name, "bronze", len(df), df, source_id)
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
            cls._add_lineage(session, f"source:{source_name}", table_name, "raw_ingest")

            session.commit()
            AlertEngine.info(f"Bronze ingestion complete: {table_name} ({len(df):,} rows)", table_name)
            return table_name, run
        except Exception as e:
            cls._fail_run(session, run, str(e))
            AlertEngine.check_pipeline_failure(f"ingest:{source_name}", str(e), run.id)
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
        session = get_session()
        engine = get_engine()

        try:
            df = pd.read_sql_table(bronze_table, engine)
            rows_in = len(df)
            transforms = []

            # 1. Remove exact duplicates
            before = len(df)
            df = df.drop_duplicates()
            dupes = before - len(df)
            if dupes > 0:
                transforms.append(f"removed {dupes} duplicate rows")

            # 2. Trim whitespace on string columns
            str_cols = df.select_dtypes(include=["object"]).columns
            for col in str_cols:
                df[col] = df[col].astype(str).str.strip()
                df[col] = df[col].replace({"nan": None, "None": None, "": None})
            if len(str_cols) > 0:
                transforms.append(f"trimmed whitespace on {len(str_cols)} string columns")

            # 3. Fix negative values in price/amount columns
            for col in df.columns:
                cl = col.lower()
                if any(k in cl for k in ["price", "cost", "amount", "total"]) and pd.api.types.is_numeric_dtype(df[col]):
                    neg = (df[col] < 0).sum()
                    if neg > 0:
                        df[col] = df[col].abs()
                        transforms.append(f"fixed {neg} negative values in {col}")

            # 4. Cap extreme outliers in quantity-like columns
            for col in df.columns:
                cl = col.lower()
                if "quantity" in cl and pd.api.types.is_numeric_dtype(df[col]):
                    q99 = df[col].quantile(0.99)
                    outliers = (df[col] > q99 * 3).sum()
                    if outliers > 0:
                        df[col] = df[col].clip(upper=q99 * 3)
                        transforms.append(f"capped {outliers} outliers in {col}")

            # 5. Standardize date columns
            for col in df.columns:
                cl = col.lower()
                if any(k in cl for k in ["date", "_at", "timestamp"]):
                    try:
                        df[col] = pd.to_datetime(df[col], errors="coerce")
                        transforms.append(f"standardized dates in {col}")
                    except Exception:
                        pass

            # 6. Lowercase email columns
            for col in df.columns:
                if "email" in col.lower() and col in str_cols:
                    df[col] = df[col].astype(str).str.lower().replace({"nan": None})
                    transforms.append(f"lowercased {col}")

            rows_out = len(df)
            df.to_sql(silver_name, engine, if_exists="replace", index=False)

            cls._register_table(session, silver_name, display, "silver", rows_out, df, parent=bronze_table)
            SchemaTracker.snapshot(silver_name, df)
            cls._save_profiles(silver_name, df)

            # Quality with source comparison
            source_df = pd.read_sql_table(bronze_table, engine)
            key_cols = [c for c in df.columns if "_id" in c.lower()][:1]
            scores = QualityEngine.score_all(df, source_df=source_df, key_columns=key_cols or None, last_updated=datetime.utcnow())
            cls._save_quality(session, silver_name, "silver", scores, run.id)
            AlertEngine.check_quality(silver_name, scores, run.id)

            run.transformations_applied = transforms
            cls._complete_run(session, run, "success", rows_in, rows_out, rows_in - rows_out)
            cls._add_lineage(session, bronze_table, silver_name, "clean_validate", "; ".join(transforms))

            session.commit()
            AlertEngine.info(f"Silver cleaning complete: {silver_name} ({rows_out:,} rows, {len(transforms)} transforms)", silver_name)
            return silver_name, run
        except Exception as e:
            cls._fail_run(session, run, str(e))
            AlertEngine.check_pipeline_failure(f"clean:{bronze_table}", str(e), run.id)
            raise
        finally:
            session.close()

    # ── GOLD: Business Aggregations ────────────────────────────
    @classmethod
    def aggregate_gold(cls, gold_name, sql_query, description="aggregation"):
        """Execute an aggregation query to create a Gold table. Returns (table_name, run)."""
        full_name = f"gold_{gold_name}"
        run = cls._start_run(f"{gold_name}: silver → gold", "silver.*", full_name, "silver", "gold")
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
            cls._add_lineage(session, "silver.*", full_name, description)

            session.commit()
            AlertEngine.info(f"Gold aggregation complete: {full_name} ({rows_out:,} rows)", full_name)
            return full_name, run
        except Exception as e:
            cls._fail_run(session, run, str(e))
            AlertEngine.check_pipeline_failure(f"aggregate:{gold_name}", str(e), run.id)
            raise
        finally:
            session.close()

    # ── FULL PIPELINE ──────────────────────────────────────────
    @classmethod
    def run_full_pipeline(cls, source_name, df, source_id=None, gold_configs=None):
        """Execute the complete Bronze → Silver → Gold pipeline."""
        results = {"bronze": None, "silver": None, "gold": []}

        # Bronze
        bronze_table, bronze_run = cls.ingest_bronze(source_name, df, source_id)
        results["bronze"] = {"table": bronze_table, "run_id": bronze_run.id}

        # Silver
        silver_table, silver_run = cls.clean_silver(bronze_table)
        results["silver"] = {"table": silver_table, "run_id": silver_run.id}

        # Gold (if configs provided)
        if gold_configs:
            for gc in gold_configs:
                gold_table, gold_run = cls.aggregate_gold(gc["name"], gc["query"], gc.get("description", "aggregation"))
                results["gold"].append({"table": gold_table, "run_id": gold_run.id})

        return results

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
        run.status = "failed"
        run.error_message = error
        run.completed_at = datetime.utcnow()
        run.duration_sec = round((run.completed_at - run.started_at).total_seconds(), 3)
        session.merge(run)
        session.commit()

    @staticmethod
    def _register_table(session, name, display_name, layer, row_count, df, source_id=None, parent=None):
        schema = [{"name": c, "type": str(df[c].dtype)} for c in df.columns]
        existing = session.query(TableRegistry).filter_by(name=name).first()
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
    def _add_lineage(session, source, target, transform, desc=None):
        existing = session.query(LineageEdge).filter_by(source_table=source, target_table=target).first()
        if not existing:
            edge = LineageEdge(source_table=source, target_table=target, transformation=transform, description=desc)
            session.add(edge)
