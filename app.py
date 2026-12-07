"""
DataPulse — Pipeline Intelligence Platform (v2)
Flask backend with real ETL pipeline, SQLite persistence, and data quality engine.
"""

import os
import io
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from zipfile import BadZipFile
from flask import Flask, render_template, jsonify, request, send_file, send_from_directory
import pandas as pd
from sqlalchemy import inspect
from werkzeug.utils import secure_filename

from database import DB_PATH, init_db, get_session, get_engine, DataSource, TableRegistry, PipelineRun, DataProfile, SchemaSnapshot
from pipeline.engine import PipelineEngine
from pipeline.demo_data import load_demo_dataset, get_gold_configs
from pipeline.alerting import AlertEngine
from pipeline.cleaning import clean_columns, read_csv, read_excel, slug
from pipeline.insights import current_quality, dataset_tables, issue_counts, lineage_graph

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

SQL_TIMEOUT_SEC = 5
SQL_MAX_ROWS = 500


# ── Pages ──────────────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/favicon.svg")
def favicon():
    return send_from_directory(os.path.join(app.root_path, "static"), "favicon.svg", mimetype="image/svg+xml")


# ── API: Overview ──────────────────────────────────────────────
def _source_id():
    """Dataset picked in the selector (None = all)."""
    return request.args.get("source_id", type=int)


@app.route("/api/overview")
def api_overview():
    session = get_session()
    try:
        scope = dataset_tables(session, _source_id())
        tables = session.query(TableRegistry).all()
        has_data = len(tables) > 0
        if scope is not None:
            tables = [t for t in tables if t.name in scope]
        runs = _in_scope(session.query(PipelineRun), PipelineRun.target_table, scope).all()
        success_runs = [r for r in runs if r.status == "success"]

        layer_counts = {layer: {"tables": 0, "rows": 0} for layer in ("bronze", "silver", "gold")}
        for t in tables:
            layer_counts[t.layer]["tables"] += 1
            layer_counts[t.layer]["rows"] += t.row_count

        # The headline numbers describe the cleaned data, which is what people use
        silver = [t.name for t in tables if t.layer == "silver"]
        quality = current_quality(session)
        scores = [quality[name] for name in silver if name in quality]
        suspicious, issues, needs_reprocess = 0, [], False
        for name in silver:
            found = issue_counts(session, name)
            if found is None:
                needs_reprocess = True
                continue
            rows, counts = found
            suspicious += rows
            issues += [{"table": name, "issue": issue, "rows": n} for issue, n in counts.items()]
        profiles = session.query(DataProfile).filter(DataProfile.table_name.in_(silver)).all()
        cells = sum(p.total_count for p in profiles)
        empty = sorted((p for p in profiles if p.null_count), key=lambda p: -p.null_pct)

        return jsonify({
            "has_data": has_data,
            "tables": sorted(t.name for t in tables),
            "layer_counts": layer_counts,
            "success_rate": round(len(success_runs) / max(len(runs), 1) * 100, 1),
            "quality_score": round(sum(s["overall"] for s in scores) / len(scores), 1) if scores else None,
            "freshness_score": round(min(s["freshness"] for s in scores), 1) if scores else None,
            "loaded_at": min(s["loaded_at"] for s in scores).isoformat() if scores else None,
            "duplicates": max(layer_counts["bronze"]["rows"] - layer_counts["silver"]["rows"], 0),
            "suspicious": suspicious,
            "needs_reprocess": needs_reprocess,
            "issues": sorted(issues, key=lambda i: -i["rows"]),
            "empty_pct": round(sum(p.null_count for p in profiles) / cells * 100, 2) if cells else 0,
            "empty_columns": [{"table": p.table_name, "column": p.column_name, "pct": p.null_pct} for p in empty[:8]],
        })
    finally:
        session.close()


def _in_scope(query, column, scope):
    return query if scope is None else query.filter(column.in_(scope))


# ── API: Sources (datasets) ────────────────────────────────────
@app.route("/api/sources")
def api_sources():
    """List all uploaded/loaded data sources for the dataset selector."""
    session = get_session()
    try:
        sources = session.query(DataSource).order_by(DataSource.created_at.desc()).all()
        result = []
        for s in sources:
            tables = _in_scope(session.query(TableRegistry), TableRegistry.name, dataset_tables(session, s.id)).all()
            result.append({
                "id": s.id,
                "name": s.name,
                "source_type": s.source_type,
                "row_count": s.row_count,
                "table_count": len(tables),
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
        query = session.query(TableRegistry).order_by(TableRegistry.layer, TableRegistry.name)
        tables = _in_scope(query, TableRegistry.name, dataset_tables(session, _source_id())).all()
        quality = current_quality(session)
        result = {"bronze": [], "silver": [], "gold": []}
        for t in tables:
            score = quality[t.name]["overall"] if t.name in quality else None
            status = "healthy"
            if score is not None and score < AlertEngine.THRESHOLDS["quality_warning"]:
                status = "error" if score < AlertEngine.THRESHOLDS["quality_error"] else "warning"

            result.setdefault(t.layer, []).append({
                "name": t.name,
                "display_name": t.display_name,
                "rows": t.row_count,
                "columns": t.column_count,
                "status": status,
                "quality_score": round(score, 1) if score is not None else None,
                "last_updated": t.last_updated.isoformat() if t.last_updated else None,
                "parent": t.parent_table,
            })
        return jsonify(result)
    finally:
        session.close()


# ── API: Quality ───────────────────────────────────────────────
@app.route("/api/quality")
def api_quality():
    session = get_session()
    try:
        quality = current_quality(session)
        query = session.query(TableRegistry).order_by(TableRegistry.layer, TableRegistry.name)
        tables = _in_scope(query, TableRegistry.name, dataset_tables(session, _source_id())).all()
        return jsonify({"by_table": [
            {"table": t.name, "layer": t.layer, **quality[t.name]} for t in tables if t.name in quality
        ]})
    finally:
        session.close()


# ── API: Pipeline Runs ─────────────────────────────────────────
@app.route("/api/runs")
def api_runs():
    session = get_session()
    try:
        scoped = _in_scope(session.query(PipelineRun), PipelineRun.target_table, dataset_tables(session, _source_id()))
        runs = scoped.order_by(PipelineRun.started_at.desc()).limit(50).all()
        return jsonify([{
            "id": r.id, "pipeline": r.pipeline_name,
            "source": r.source_table, "target": r.target_table,
            "layer_from": r.layer_from, "layer_to": r.layer_to,
            "status": r.status,
            "rows_in": r.rows_in, "rows_out": r.rows_out, "rows_dropped": r.rows_dropped,
            "duration_sec": r.duration_sec,
            "error": r.error_message,
            "transforms": r.transformations_applied,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        } for r in runs])
    finally:
        session.close()


# ── API: Alerts ────────────────────────────────────────────────
def _alert_scope():
    session = get_session()
    try:
        return dataset_tables(session, _source_id())
    finally:
        session.close()


@app.route("/api/alerts")
def api_alerts():
    return jsonify(AlertEngine.get_active(limit=30, tables=_alert_scope()))


@app.route("/api/alerts/summary")
def api_alerts_summary():
    return jsonify(AlertEngine.get_summary(tables=_alert_scope()))


@app.route("/api/table/<table_name>/detail")
def api_table_detail(table_name):
    session = get_session()
    engine_db = get_engine()
    try:
        reg = session.query(TableRegistry).filter_by(name=table_name).first()
        if not reg:
            return jsonify({"error": "Table not found"}), 404
        quality = current_quality(session).get(table_name)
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
            "quality": quality,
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
        return jsonify(lineage_graph(session, _source_id()))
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
    if not query.upper().startswith("SELECT"):
        return jsonify({"error": "Only SELECT queries allowed"}), 403
    if len(query) > 2000:
        return jsonify({"error": "Query too long (max 2000 chars)"}), 400
    try:
        # Read-only connection: SQLite itself refuses any write
        with closing(sqlite3.connect(f"{Path(DB_PATH).resolve().as_uri()}?mode=ro", uri=True)) as conn:
            deadline = time.monotonic() + SQL_TIMEOUT_SEC
            conn.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
            cursor = conn.execute(query)
            rows = cursor.fetchmany(SQL_MAX_ROWS + 1)
            return jsonify({
                "columns": [c[0] for c in cursor.description],
                "rows": rows[:SQL_MAX_ROWS],
                "row_count": min(len(rows), SQL_MAX_ROWS),
                "truncated": len(rows) > SQL_MAX_ROWS,
            })
    except sqlite3.OperationalError as e:
        if str(e) == "interrupted":
            return jsonify({"error": f"Query stopped after {SQL_TIMEOUT_SEC}s"}), 408
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 400


# ── API: Upload CSV / Excel ────────────────────────────────────
@app.route("/api/upload", methods=["POST"])
def api_upload():
    if "file" not in request.files:
        return jsonify({"error": "Nenhum arquivo enviado"}), 400

    file = request.files["file"]
    filename = secure_filename(file.filename)
    ext = os.path.splitext(filename)[1].lower()
    if ext not in {".csv", ".xlsx"}:
        return jsonify({"error": "Formato não suportado. Use CSV (.csv) ou Excel (.xlsx)."}), 400

    file_path = os.path.join(UPLOAD_DIR, filename)
    file.save(file_path)

    try:
        results_all = []
        base = slug(os.path.splitext(filename)[0])

        if ext == ".csv":
            results_all.append(_ingest_dataframe(base, read_csv(file_path), file_path, "csv"))
        else:
            sheets = read_excel(file_path)
            for sheet_name, df in sheets.items():
                source_name = f"{base}_{slug(sheet_name)}" if len(sheets) > 1 else base
                results_all.append(_ingest_dataframe(source_name, df, file_path, "excel"))

        if not results_all:
            return jsonify({"error": "Nenhum dado encontrado no arquivo. Verifique se o arquivo contém dados tabulares."}), 400

        total_rows = sum(r["rows"] for r in results_all)
        return jsonify({
            "success": True,
            "sources": [r["source"] for r in results_all],
            "source_ids": [r["source_id"] for r in results_all],
            "rows": total_rows,
            "sheets": len(results_all),
            "details": results_all,
        })
    except (ValueError, BadZipFile) as e:  # unreadable or malformed file
        return jsonify({"error": f"Não foi possível ler o arquivo: {e}"}), 400
    except Exception as e:
        app.logger.exception("Upload failed")
        return jsonify({"error": f"Erro ao processar arquivo: {e}"}), 500


@app.errorhandler(413)
def file_too_large(_):
    return jsonify({"error": "Arquivo maior que o limite de 50 MB."}), 413


def _ingest_dataframe(source_name, df, file_path, source_type):
    """Ingest a single DataFrame into the pipeline."""
    df.columns = clean_columns(df.columns)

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

    bronze_table, _ = PipelineEngine.ingest_bronze(source_name, df, source_id)
    PipelineEngine.clean_silver(bronze_table)
    return {"source": source_name, "source_id": source_id, "rows": len(df), "columns": len(df.columns)}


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
            gold_runs, failed = PipelineEngine.run_gold(get_gold_configs())
            return jsonify({"success": not failed, "runs": runs + gold_runs,
                            "error": f"Gold tables failed: {', '.join(failed)}" if failed else None})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── API: Load Demo ─────────────────────────────────────────────
@app.route("/api/demo/load", methods=["POST"])
def api_demo_load():
    """Load the demo e-commerce dataset and run full pipeline."""
    try:
        sources = load_demo_dataset()

        # Phase 1: Ingest all sources through Bronze → Silver
        for name, info in sources.items():
            bronze_table, _ = PipelineEngine.ingest_bronze(name, info["df"], info["source_id"])
            PipelineEngine.clean_silver(bronze_table)

        # Phase 2: Run Gold aggregations (need all silver tables to exist first)
        _, failed = PipelineEngine.run_gold(get_gold_configs())
        return jsonify({"success": not failed, "sources": list(sources.keys()),
                        "error": f"Gold tables failed: {', '.join(failed)}" if failed else None})
    except Exception as e:
        app.logger.exception("Demo load failed")
        return jsonify({"error": str(e)}), 500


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
    # No login yet: keep it reachable only from this computer
    app.run(host="127.0.0.1", port=5000)
