"""
DataPulse — Database Layer
SQLAlchemy models + SQLite initialization for the entire platform.
All metadata (runs, quality scores, alerts, schemas, lineage, profiles)
is persisted here. Actual data tables (bronze_*, silver_*, gold_*) are
created dynamically by the pipeline engine.
"""

import os
from datetime import datetime
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, Text, Boolean,
    DateTime, JSON, ForeignKey, event
)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship

# ── Database Setup ─────────────────────────────────────────────
DB_PATH = os.environ.get("DATAPULSE_DB") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "datapulse.db")
ENGINE = create_engine(f"sqlite:///{DB_PATH}", echo=False)
Session = sessionmaker(bind=ENGINE)
Base = declarative_base()


# ── Enable WAL mode for better concurrency ─────────────────────
@event.listens_for(ENGINE, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


# ── Models ─────────────────────────────────────────────────────

class DataSource(Base):
    """A registered data source (CSV upload, API, etc.)"""
    __tablename__ = "data_sources"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), unique=True, nullable=False)
    source_type = Column(String(50), nullable=False)  # csv, api, database
    file_path = Column(String(500), nullable=True)
    description = Column(Text, nullable=True)
    original_schema = Column(JSON, nullable=True)  # {"columns": [...]}
    row_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    tables = relationship("TableRegistry", back_populates="source")


class TableRegistry(Base):
    """Registry of every table across Bronze/Silver/Gold layers."""
    __tablename__ = "table_registry"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)  # e.g. bronze_raw_orders
    display_name = Column(String(255), nullable=False)  # e.g. raw_orders
    layer = Column(String(10), nullable=False)  # bronze, silver, gold
    source_id = Column(Integer, ForeignKey("data_sources.id"), nullable=True)
    parent_table = Column(String(255), nullable=True)  # upstream table name
    row_count = Column(Integer, default=0)
    column_count = Column(Integer, default=0)
    schema_json = Column(JSON, nullable=True)
    transformations = Column(JSON, nullable=True)  # list of transforms applied
    last_updated = Column(DateTime, default=datetime.utcnow)
    created_at = Column(DateTime, default=datetime.utcnow)

    source = relationship("DataSource", back_populates="tables")


class PipelineRun(Base):
    """Record of each pipeline execution."""
    __tablename__ = "pipeline_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    pipeline_name = Column(String(255), nullable=False)  # e.g. "raw_orders: bronze → silver"
    source_table = Column(String(255), nullable=True)
    target_table = Column(String(255), nullable=True)
    layer_from = Column(String(10), nullable=True)  # bronze, silver
    layer_to = Column(String(10), nullable=True)    # silver, gold
    status = Column(String(20), nullable=False, default="running")  # running, success, warning, failed
    rows_in = Column(Integer, default=0)
    rows_out = Column(Integer, default=0)
    rows_dropped = Column(Integer, default=0)
    duration_sec = Column(Float, default=0.0)
    error_message = Column(Text, nullable=True)
    transformations_applied = Column(JSON, nullable=True)
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)


class QualityScore(Base):
    """Data quality scores per table, per run."""
    __tablename__ = "quality_scores"

    id = Column(Integer, primary_key=True, autoincrement=True)
    table_name = Column(String(255), nullable=False)
    layer = Column(String(10), nullable=False)
    run_id = Column(Integer, ForeignKey("pipeline_runs.id"), nullable=True)
    completeness = Column(Float, default=0.0)
    accuracy = Column(Float, default=0.0)
    consistency = Column(Float, default=0.0)
    freshness = Column(Float, default=0.0)
    uniqueness = Column(Float, default=0.0)
    overall = Column(Float, default=0.0)
    details = Column(JSON, nullable=True)  # breakdown per column
    scored_at = Column(DateTime, default=datetime.utcnow)


class SchemaSnapshot(Base):
    """Schema snapshots for drift detection."""
    __tablename__ = "schema_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    table_name = Column(String(255), nullable=False)
    columns = Column(JSON, nullable=False)  # [{"name": ..., "type": ..., "nullable": ...}]
    column_count = Column(Integer, default=0)
    snapshot_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class Alert(Base):
    """Alerts generated by the system."""
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    severity = Column(String(20), nullable=False)  # info, warning, error
    category = Column(String(50), nullable=False)   # quality, schema_drift, freshness, pipeline_failure, volume
    message = Column(Text, nullable=False)
    table_name = Column(String(255), nullable=True)
    run_id = Column(Integer, ForeignKey("pipeline_runs.id"), nullable=True)
    details = Column(JSON, nullable=True)
    resolved = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)


class LineageEdge(Base):
    """Data lineage graph edges."""
    __tablename__ = "lineage_edges"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_table = Column(String(255), nullable=False)
    target_table = Column(String(255), nullable=False)
    transformation = Column(String(255), nullable=True)  # e.g. "deduplicate", "join", "aggregate"
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class DataProfile(Base):
    """Statistical profile for each column of a table."""
    __tablename__ = "data_profiles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    table_name = Column(String(255), nullable=False)
    column_name = Column(String(255), nullable=False)
    data_type = Column(String(50), nullable=False)  # int, float, string, date, boolean
    total_count = Column(Integer, default=0)
    null_count = Column(Integer, default=0)
    null_pct = Column(Float, default=0.0)
    unique_count = Column(Integer, default=0)
    unique_pct = Column(Float, default=0.0)
    min_value = Column(String(255), nullable=True)
    max_value = Column(String(255), nullable=True)
    mean_value = Column(Float, nullable=True)
    median_value = Column(Float, nullable=True)
    std_value = Column(Float, nullable=True)
    top_values = Column(JSON, nullable=True)  # [{"value": ..., "count": ...}, ...]
    distribution = Column(JSON, nullable=True)  # histogram buckets
    profiled_at = Column(DateTime, default=datetime.utcnow)


# ── Init ───────────────────────────────────────────────────────

def init_db():
    """Create all metadata tables."""
    Base.metadata.create_all(ENGINE)


def get_session():
    """Get a new database session."""
    return Session()


def get_engine():
    """Get the SQLAlchemy engine (for pandas to_sql / read_sql)."""
    return ENGINE
