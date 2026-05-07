"""
DataPulse — Pipeline Intelligence Platform (v2)
Flask backend with real ETL pipeline, SQLite persistence, and data quality engine.
"""

import os
import json
import io
from datetime import datetime
from flask import Flask, render_template, jsonify, request, send_file, send_from_directory
import pandas as pd
from sqlalchemy import text, inspect

from database import init_db, get_session, get_engine, DataSource, TableRegistry, PipelineRun, QualityScore, Alert, LineageEdge, DataProfile, SchemaSnapshot
from pipeline.engine import PipelineEngine
from pipeline.demo_data import load_demo_dataset, get_gold_configs
from pipeline.alerting import AlertEngine
from pipeline.profiler import DataProfiler

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50MB max upload

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# ── Security: table name validation ────────────────────────────
import re
_TABLE_NAME_RE = re.compile(r'^[a-zA-Z_][a-zA-Z0-9_]*$')

def _validate_table_name(name: str) -> bool:
    """Validate table name to prevent SQL injection."""
    return bool(_TABLE_NAME_RE.match(name)) and len(name) <= 128

_SQL_DANGEROUS = re.compile(
    r'\b(DROP|DELETE|INSERT|UPDATE|ALTER|CREATE|TRUNCATE|EXEC|EXECUTE|GRANT|REVOKE)\b',
    re.IGNORECASE
)


# ── Pages ──────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/favicon.svg")
def favicon():
    return send_from_directory(os.path.join(app.root_path, "static"), "favicon.svg", mimetype="image/svg+xml")


# ── API: Overview ──────────────────────────────────────────────
@app.route("/api/overview")
def api_overview():
    session = get_session()
    try:
        tables = session.query(TableRegistry).all()
        runs = session.query(PipelineRun).all()
        alerts_active = session.query(Alert).filter_by(resolved=False).count()

        total_rows = sum(t.row_count for t in tables)
        success_runs = [r for r in runs if r.status == "success"]
        success_rate = round(len(success_runs) / max(len(runs), 1) * 100, 1)
        avg_latency = round(sum(r.duration_sec for r in success_runs) / max(len(success_runs), 1), 2)
        total_processed = sum(r.rows_out for r in runs if r.rows_out)

        latest_quality = session.query(QualityScore).order_by(QualityScore.scored_at.desc()).first()
        freshness = latest_quality.freshness if latest_quality else 0

        # Layer breakdown
        layer_counts = {}
        for t in tables:
            layer_counts.setdefault(t.layer, {"tables": 0, "rows": 0})
            layer_counts[t.layer]["tables"] += 1
            layer_counts[t.layer]["rows"] += t.row_count

        return jsonify({
            "total_tables": len(tables),
            "total_rows": total_rows,
            "total_runs": len(runs),
            "success_rate": success_rate,
            "avg_latency_sec": avg_latency,
            "active_alerts": alerts_active,
            "freshness_score": round(freshness, 1),
            "total_processed": total_processed,
            "runs_today": len([r for r in runs if r.started_at and r.started_at.date() == datetime.utcnow().date()]),
            "layer_counts": layer_counts,
            "has_data": len(tables) > 0,
        })
    finally:
        session.close()


# ── API: Sources (datasets) ────────────────────────────────────
@app.route("/api/sources")
def api_sources():
    """List all uploaded/loaded data sources for the dataset selector."""
    session = get_session()
    try:
        sources = session.query(DataSource).order_by(DataSource.created_at.desc()).all()
        result = []
        for s in sources:
            # Count tables per source
            table_count = session.query(TableRegistry).filter_by(source_id=s.id).count()
            total_rows = sum(
                t.row_count for t in session.query(TableRegistry).filter_by(source_id=s.id).all()
            )
            result.append({
                "id": s.id,
                "name": s.name,
                "source_type": s.source_type,
                "row_count": s.row_count,
                "table_count": table_count,
                "total_rows": total_rows,
                "schema": s.original_schema,
                "created_at": s.created_at.isoformat() if s.created_at else None,
            })
        return jsonify(result)
    finally:
        session.close()


# ── API: Layers ────────────────────────────────────────────────
@app.route("/api/layers")
def api_layers():
    session = get_session()
    try:
        source_id = request.args.get("source_id", type=int)
        query = session.query(TableRegistry).order_by(TableRegistry.layer, TableRegistry.name)
        if source_id:
            query = query.filter_by(source_id=source_id)
        tables = query.all()
        result = {"bronze": [], "silver": [], "gold": []}
        for t in tables:
            latest_q = session.query(QualityScore).filter_by(table_name=t.name).order_by(QualityScore.scored_at.desc()).first()
            status = "healthy"
            if latest_q:
                if latest_q.overall < 70:
                    status = "error"
                elif latest_q.overall < 85:
                    status = "warning"

            result.setdefault(t.layer, []).append({
                "name": t.name,
                "display_name": t.display_name,
                "rows": t.row_count,
                "columns": t.column_count,
                "status": status,
                "quality_score": round(latest_q.overall, 1) if latest_q else None,
                "last_updated": t.last_updated.isoformat() if t.last_updated else None,
                "parent": t.parent_table,
            })
        return jsonify(result)
    finally:
        session.close()


# ── API: Throughput ────────────────────────────────────────────
@app.route("/api/throughput")
def api_throughput():
    session = get_session()
    try:
        runs = session.query(PipelineRun).filter(
            PipelineRun.status == "success"
        ).order_by(PipelineRun.completed_at.desc()).limit(50).all()

        data = []
        for r in reversed(runs):
            data.append({
                "time": r.completed_at.strftime("%H:%M") if r.completed_at else "",
                "pipeline": r.pipeline_name,
                "rows_in": r.rows_in or 0,
                "rows_out": r.rows_out or 0,
                "duration": r.duration_sec or 0,
                "layer_to": r.layer_to,
            })
        return jsonify(data)
    finally:
        session.close()


# ── API: Quality ───────────────────────────────────────────────
@app.route("/api/quality")
def api_quality():
    session = get_session()
    try:
        # Get latest quality per table
        tables = session.query(TableRegistry).all()
        scores_by_table = []
        totals = {"completeness": [], "accuracy": [], "consistency": [], "freshness": [], "uniqueness": [], "overall": []}

        for t in tables:
            latest = session.query(QualityScore).filter_by(table_name=t.name).order_by(QualityScore.scored_at.desc()).first()
            if latest:
                entry = {
                    "table": t.name, "layer": t.layer,
                    "completeness": latest.completeness, "accuracy": latest.accuracy,
                    "consistency": latest.consistency, "freshness": latest.freshness,
                    "uniqueness": latest.uniqueness, "overall": latest.overall,
                    "scored_at": latest.scored_at.isoformat() if latest.scored_at else None,
                }
                scores_by_table.append(entry)
                for k in totals:
                    totals[k].append(getattr(latest, k))

        avg = {k: round(sum(v) / max(len(v), 1), 1) for k, v in totals.items()}
        return jsonify({"averages": avg, "by_table": scores_by_table})
    finally:
        session.close()


@app.route("/api/quality/<table_name>")
def api_quality_detail(table_name):
    session = get_session()
    try:
        scores = session.query(QualityScore).filter_by(table_name=table_name).order_by(QualityScore.scored_at.desc()).limit(20).all()
        return jsonify([{
            "completeness": s.completeness, "accuracy": s.accuracy,
            "consistency": s.consistency, "freshness": s.freshness,
            "uniqueness": s.uniqueness, "overall": s.overall,
            "scored_at": s.scored_at.isoformat() if s.scored_at else None,
            "details": s.details,
        } for s in scores])
    finally:
        session.close()


# ── API: Pipeline Runs ─────────────────────────────────────────
@app.route("/api/runs")
def api_runs():
    session = get_session()
    try:
        runs = session.query(PipelineRun).order_by(PipelineRun.started_at.desc()).limit(50).all()
        return jsonify([{
            "id": r.id, "pipeline": r.pipeline_name,
            "source": r.source_table, "target": r.target_table,
            "layer_from": r.layer_from, "layer_to": r.layer_to,
            "status": r.status,
            "rows_in": r.rows_in, "rows_out": r.rows_out, "rows_dropped": r.rows_dropped,
            "duration_sec": r.duration_sec,
            "error": r.error_message,
            "transforms": r.transformations_applied,
            "started_at": r.started_at.strftime("%Y-%m-%d %H:%M:%S") if r.started_at else None,
            "completed_at": r.completed_at.strftime("%Y-%m-%d %H:%M:%S") if r.completed_at else None,
        } for r in runs])
    finally:
        session.close()


# ── API: Alerts ────────────────────────────────────────────────
@app.route("/api/alerts")
def api_alerts():
    return jsonify(AlertEngine.get_active(limit=30))


@app.route("/api/alerts/summary")
def api_alerts_summary():
    return jsonify(AlertEngine.get_summary())


@app.route("/api/table/<table_name>/detail")
def api_table_detail(table_name):
    session = get_session()
    engine_db = get_engine()
    try:
        reg = session.query(TableRegistry).filter_by(name=table_name).first()
        if not reg:
            return jsonify({"error": "Table not found"}), 404
        quality = session.query(QualityScore).filter_by(table_name=table_name).order_by(QualityScore.scored_at.desc()).first()
        profiles = session.query(DataProfile).filter_by(table_name=table_name).all()
        schema = session.query(SchemaSnapshot).filter_by(table_name=table_name).order_by(SchemaSnapshot.created_at.desc()).first()
        try:
            df = pd.read_sql(f"SELECT * FROM [{table_name}] LIMIT 50", engine_db)
            sample = {"columns": list(df.columns), "rows": df.fillna("").values.tolist()}
        except Exception:
            sample = {"columns": [], "rows": []}
        return jsonify({
            "name": reg.name, "display_name": reg.display_name, "layer": reg.layer,
            "rows": reg.row_count, "columns": reg.column_count,
            "last_updated": reg.last_updated.isoformat() if reg.last_updated else None,
            "schema": schema.columns if schema else [],
            "quality": {"completeness": quality.completeness, "accuracy": quality.accuracy,
                        "consistency": quality.consistency, "freshness": quality.freshness,
                        "uniqueness": quality.uniqueness, "overall": quality.overall} if quality else None,
            "profiles": [{"column": p.column_name, "type": p.data_type, "nulls": p.null_pct,
                          "uniques": p.unique_pct, "min": p.min_value, "max": p.max_value,
                          "mean": p.mean_value} for p in profiles],
            "sample": sample,
        })
    finally:
        session.close()


@app.route("/api/alerts/<int:alert_id>/resolve", methods=["POST"])
def api_resolve_alert(alert_id):
    ok = AlertEngine.resolve(alert_id)
    return jsonify({"resolved": ok})


# ── API: Lineage ───────────────────────────────────────────────
@app.route("/api/lineage")
def api_lineage():
    session = get_session()
    try:
        edges = session.query(LineageEdge).all()
        nodes = set()
        links = []
        for e in edges:
            nodes.add(e.source_table)
            nodes.add(e.target_table)
            links.append({
                "source": e.source_table, "target": e.target_table,
                "transformation": e.transformation, "description": e.description,
            })
        # Determine node layer
        node_list = []
        for n in nodes:
            layer = "source"
            if n.startswith("bronze_"): layer = "bronze"
            elif n.startswith("silver_"): layer = "silver"
            elif n.startswith("gold_"): layer = "gold"
            node_list.append({"id": n, "layer": layer})
        return jsonify({"nodes": node_list, "links": links})
    finally:
        session.close()


# ── API: Schema ────────────────────────────────────────────────
@app.route("/api/schema/<table_name>")
def api_schema(table_name):
    session = get_session()
    try:
        snaps = session.query(SchemaSnapshot).filter_by(table_name=table_name).order_by(SchemaSnapshot.created_at.desc()).limit(5).all()
        return jsonify([{
            "columns": s.columns, "column_count": s.column_count,
            "hash": s.snapshot_hash,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        } for s in snaps])
    finally:
        session.close()


# ── API: Data Profile ──────────────────────────────────────────
@app.route("/api/profile/<table_name>")
def api_profile(table_name):
    session = get_session()
    try:
        profiles = session.query(DataProfile).filter_by(table_name=table_name).all()
        return jsonify([{
            "column": p.column_name, "type": p.data_type,
            "total": p.total_count, "nulls": p.null_count, "null_pct": p.null_pct,
            "uniques": p.unique_count, "unique_pct": p.unique_pct,
            "min": p.min_value, "max": p.max_value,
            "mean": p.mean_value, "median": p.median_value, "std": p.std_value,
            "top_values": p.top_values, "distribution": p.distribution,
        } for p in profiles])
    finally:
        session.close()


# ── API: Data Explorer ─────────────────────────────────────────
@app.route("/api/explore/<table_name>")
def api_explore(table_name):
    if not _validate_table_name(table_name):
        return jsonify({"error": "Invalid table name"}), 400
    engine = get_engine()
    try:
        insp = inspect(engine)
        if table_name not in insp.get_table_names():
            return jsonify({"error": "Table not found"}), 404
        limit = min(int(request.args.get("limit", 100)), 500)
        df = pd.read_sql(f"SELECT * FROM [{table_name}] LIMIT {limit}", engine)
        return jsonify({
            "columns": list(df.columns),
            "rows": df.fillna("").values.tolist(),
            "total": len(df),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── API: SQL Query ─────────────────────────────────────────────
@app.route("/api/sql", methods=["POST"])
def api_sql():
    data = request.get_json()
    query = data.get("query", "").strip()
    if not query:
        return jsonify({"error": "No query provided"}), 400
    # Safety: only allow SELECT, block dangerous keywords
    if not query.upper().startswith("SELECT"):
        return jsonify({"error": "Only SELECT queries allowed"}), 403
    if _SQL_DANGEROUS.search(query):
        return jsonify({"error": "Dangerous SQL keywords detected"}), 403
    if len(query) > 2000:
        return jsonify({"error": "Query too long (max 2000 chars)"}), 400
    engine = get_engine()
    try:
        df = pd.read_sql(query, engine)
        return jsonify({
            "columns": list(df.columns),
            "rows": df.fillna("").values.tolist()[:500],
            "row_count": len(df),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400


# ── API: Upload CSV / Excel ────────────────────────────────────
@app.route("/api/upload", methods=["POST"])
def api_upload():
    if "file" not in request.files:
        return jsonify({"error": "Nenhum arquivo enviado"}), 400

    file = request.files["file"]
    filename = file.filename.lower()
    ext = os.path.splitext(filename)[1]

    SUPPORTED = {".csv", ".xlsx", ".xls"}
    if ext not in SUPPORTED:
        return jsonify({
            "error": f"Formato '{ext}' não suportado. Use: CSV (.csv) ou Excel (.xlsx, .xls)"
        }), 400

    file_path = os.path.join(UPLOAD_DIR, file.filename)
    file.save(file_path)

    try:
        results_all = []

        if ext == ".csv":
            # Single CSV
            source_name = os.path.splitext(file.filename)[0].lower().replace(" ", "_").replace("-", "_")
            df = pd.read_csv(file_path, encoding_errors="replace")
            results_all.append(_ingest_dataframe(source_name, df, file_path, "csv"))

        elif ext in (".xlsx", ".xls"):
            # Excel: read all sheets
            import openpyxl
            xls = pd.ExcelFile(file_path)
            sheets = xls.sheet_names

            for sheet_name in sheets:
                df = pd.read_excel(file_path, sheet_name=sheet_name)
                if df.empty or len(df.columns) < 2:
                    continue  # Skip empty/header-only sheets
                # Clean name: filename + sheet name
                base = os.path.splitext(file.filename)[0].lower().replace(" ", "_").replace("-", "_")
                source_name = f"{base}_{sheet_name.lower().replace(' ', '_')}" if len(sheets) > 1 else base
                results_all.append(_ingest_dataframe(source_name, df, file_path, "excel"))

        if not results_all:
            return jsonify({"error": "Nenhum dado encontrado no arquivo. Verifique se o arquivo contém dados tabulares."}), 400

        total_rows = sum(r["rows"] for r in results_all)
        return jsonify({
            "success": True,
            "sources": [r["source"] for r in results_all],
            "rows": total_rows,
            "sheets": len(results_all),
            "details": results_all,
        })
    except Exception as e:
        import traceback
        return jsonify({"error": f"Erro ao processar arquivo: {str(e)}", "traceback": traceback.format_exc()}), 500


def _ingest_dataframe(source_name, df, file_path, source_type):
    """Ingest a single DataFrame into the pipeline."""
    # Clean column names
    df.columns = [str(c).strip().lower().replace(" ", "_").replace("-", "_") for c in df.columns]

    session = get_session()
    try:
        # Check if source already exists
        existing = session.query(DataSource).filter_by(name=source_name).first()
        if existing:
            source_id = existing.id
            existing.row_count = len(df)
            existing.original_schema = {"columns": list(df.columns)}
            session.commit()
        else:
            ds = DataSource(name=source_name, source_type=source_type, file_path=file_path,
                            row_count=len(df), original_schema={"columns": list(df.columns)})
            session.add(ds)
            session.commit()
            source_id = ds.id
    finally:
        session.close()

    PipelineEngine.run_full_pipeline(source_name, df, source_id=source_id)
    return {"source": source_name, "rows": len(df), "columns": len(df.columns)}


# ── API: Run Pipeline ──────────────────────────────────────────
@app.route("/api/pipeline/run", methods=["POST"])
def api_pipeline_run():
    """Re-run pipeline for a specific bronze table or all tables."""
    data = request.get_json() or {}
    table = data.get("table")
    engine = get_engine()

    try:
        if table:
            if table.startswith("bronze_"):
                _, run = PipelineEngine.clean_silver(table)
                return jsonify({"success": True, "run_id": run.id})
            else:
                return jsonify({"error": "Can only re-run bronze tables"}), 400
        else:
            # Re-run all bronze → silver
            insp = inspect(engine)
            tables = [t for t in insp.get_table_names() if t.startswith("bronze_")]
            runs = []
            for bt in tables:
                _, run = PipelineEngine.clean_silver(bt)
                runs.append(run.id)
            # Re-run gold
            from pipeline.demo_data import get_gold_configs
            for gc in get_gold_configs():
                try:
                    _, run = PipelineEngine.aggregate_gold(gc["name"], gc["query"], gc.get("description", ""))
                    runs.append(run.id)
                except Exception:
                    pass
            return jsonify({"success": True, "runs": runs})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── API: Load Demo ─────────────────────────────────────────────
@app.route("/api/demo/load", methods=["POST"])
def api_demo_load():
    """Load the demo e-commerce dataset and run full pipeline."""
    try:
        sources = load_demo_dataset()
        all_results = {}

        # Phase 1: Ingest all sources through Bronze → Silver
        for name, info in sources.items():
            bronze_table, _ = PipelineEngine.ingest_bronze(name, info["df"], info["source_id"])
            silver_table, _ = PipelineEngine.clean_silver(bronze_table)
            all_results[name] = {"bronze": bronze_table, "silver": silver_table}

        # Phase 2: Run Gold aggregations (need all silver tables to exist first)
        gold_results = []
        for gc in get_gold_configs():
            try:
                gold_table, _ = PipelineEngine.aggregate_gold(gc["name"], gc["query"], gc.get("description", ""))
                gold_results.append(gold_table)
            except Exception as e:
                gold_results.append(f"FAILED: {gc['name']} - {str(e)}")

        return jsonify({"success": True, "sources": list(sources.keys()), "gold_tables": gold_results})
    except Exception as e:
        import traceback
        return jsonify({"error": str(e), "traceback": traceback.format_exc()}), 500


# ── API: Export ────────────────────────────────────────────────
@app.route("/api/export/<table_name>")
def api_export(table_name):
    engine = get_engine()
    try:
        df = pd.read_sql_table(table_name, engine)
        buf = io.BytesIO()
        df.to_csv(buf, index=False)
        buf.seek(0)
        return send_file(buf, mimetype="text/csv", as_attachment=True, download_name=f"{table_name}.csv")
    except Exception as e:
        return jsonify({"error": str(e)}), 404


# ── API: Table list ────────────────────────────────────────────
@app.route("/api/tables")
def api_tables():
    engine = get_engine()
    insp = inspect(engine)
    all_tables = insp.get_table_names()
    # Filter out metadata tables
    meta = {"data_sources", "table_registry", "pipeline_runs", "quality_scores",
            "schema_snapshots", "alerts", "lineage_edges", "data_profiles"}
    data_tables = [t for t in all_tables if t not in meta]
    return jsonify(data_tables)


# ── Boot ───────────────────────────────────────────────────────
if __name__ == "__main__":
    init_db()
    print("\n  DataPulse v2 -- Pipeline Intelligence Platform")
    print("  http://localhost:5000\n")
    app.run(debug=True, host="0.0.0.0", port=5000)
