"""
DataPulse — Read-side queries
Answers "which tables belong to this dataset?" and "how good is the data right now?".
"""

from collections import Counter, defaultdict

from sqlalchemy import func, inspect, text

from database import DataSource, LineageEdge, QualityScore, TableRegistry
from pipeline.cleaning import ISSUES_COL
from pipeline.quality import QualityEngine


def _reachable(start, neighbours):
    """Every node reachable from start (included)."""
    seen, pending = set(start), list(start)
    while pending:
        for node in neighbours[pending.pop()]:
            if node not in seen:
                seen.add(node)
                pending.append(node)
    return seen


def dataset_tables(session, source_id):
    """Names of every table fed by a data source. None means no filter."""
    if source_id is None:
        return None
    roots = [name for name, in session.query(TableRegistry.name).filter_by(source_id=source_id)]
    downstream = defaultdict(list)
    for edge in session.query(LineageEdge):
        downstream[edge.source_table].append(edge.target_table)
    return _reachable(roots, downstream)


def current_quality(session):
    """Latest scores per table, with freshness measured now instead of at load time.

    Freshness follows the raw data: re-running the pipeline does not make an old file new.
    """
    tables = {t.name: t for t in session.query(TableRegistry)}
    upstream = defaultdict(list)
    for edge in session.query(LineageEdge):
        upstream[edge.target_table].append(edge.source_table)

    latest_ids = session.query(func.max(QualityScore.id)).group_by(QualityScore.table_name)
    result = {}
    for score in session.query(QualityScore).filter(QualityScore.id.in_(latest_ids)):
        table = tables.get(score.table_name)
        if not table:
            continue
        origins = [tables[n] for n in _reachable([table.name], upstream) if n in tables and tables[n].layer == "bronze"]
        loaded_at = min(t.last_updated for t in origins or [table])
        dims = {
            "completeness": score.completeness, "accuracy": score.accuracy,
            "consistency": score.consistency, "uniqueness": score.uniqueness,
            "freshness": QualityEngine.score_freshness(loaded_at),
        }
        result[table.name] = {**dims, "overall": QualityEngine.overall(dims), "loaded_at": loaded_at}
    return result


def issue_counts(session, table_name):
    """Suspicious rows of a Silver table: (number of rows, {issue: rows}).

    None means nobody looked yet: the table was cleaned before issues were tracked.
    """
    connection = session.connection()
    inspector = inspect(connection)
    if not inspector.has_table(table_name) or ISSUES_COL not in {c["name"] for c in inspector.get_columns(table_name)}:
        return None
    quoted = connection.dialect.identifier_preparer.quote_identifier(table_name)
    rows, issues = 0, Counter()
    for labels, count in connection.execute(
        text(f"SELECT {ISSUES_COL}, COUNT(*) FROM {quoted} WHERE {ISSUES_COL} != '' GROUP BY {ISSUES_COL}")
    ):
        rows += count
        for label in labels.split("; "):
            issues[label] += count
    return rows, dict(issues.most_common())


def lineage_graph(session, source_id=None):
    """Nodes and links of the data flow, with the numbers shown on each step."""
    scope = dataset_tables(session, source_id)
    tables = {t.name: t for t in session.query(TableRegistry)}
    source_rows = {f"source:{s.name}": s.row_count for s in session.query(DataSource)}
    quality = current_quality(session)

    edges = [
        e for e in session.query(LineageEdge).order_by(LineageEdge.id)
        if e.target_table in tables
        and (e.source_table in tables or e.source_table in source_rows)
        and (scope is None or e.target_table in scope)
    ]
    # A Gold table may also need datasets outside the selection: show only the selected path
    if scope is not None:
        edges = [e for e in edges if e.source_table in scope or e.source_table in source_rows]

    nodes = {}
    for name in dict.fromkeys(n for e in edges for n in (e.source_table, e.target_table)):
        if name in source_rows:
            nodes[name] = {"id": name, "layer": "source", "name": name.removeprefix("source:"), "rows": source_rows[name]}
            continue
        table = tables[name]
        nodes[name] = {
            "id": name, "layer": table.layer, "name": table.display_name, "rows": table.row_count,
            "quality": quality[name]["overall"] if name in quality else None,
        }
    for edge in edges:
        target = nodes[edge.target_table]
        if target["layer"] == "silver":
            target["duplicates"] = max(nodes[edge.source_table]["rows"] - target["rows"], 0)
            target["suspicious"], target["issues"] = issue_counts(session, edge.target_table) or (0, {})

    links = [{
        "source": e.source_table, "target": e.target_table,
        "transformation": e.transformation, "description": e.description,
    } for e in edges]
    return {"nodes": list(nodes.values()), "links": links}
