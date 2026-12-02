"""Read-side tools: inspect .pbix / .abf / PowerPivot .xlsx files via pbixray.

No Power BI Desktop, no tenant, no XMLA endpoint needed — just a file path.
"""

import json

from pbixray import PBIXRay

from .sandbox import check_read


def _load(path: str) -> PBIXRay:
    return PBIXRay(str(check_read(path)))


def _records(df) -> list[dict]:
    """DataFrame -> JSON-safe records (NaN -> null)."""
    if df is None:
        return []
    try:
        return json.loads(df.to_json(orient="records"))
    except ValueError:
        return json.loads(df.astype(object).where(df.notna(), None).to_json(orient="records"))


def _to_list(tables) -> list[str]:
    return [str(t) for t in list(tables)]


def pbix_overview(path: str) -> dict:
    """Model size, tables, and rough row counts. Start here when looking at a .pbix."""
    m = _load(path)
    tables = _to_list(m.tables)
    schema = m.schema
    measures = m.dax_measures
    rels = m.relationships
    version = ""
    meta = m.metadata
    if not meta.empty and "Value" in meta.columns:
        row = meta[meta["Name"] == "PBIDesktopVersion"]
        if not row.empty:
            version = str(row.iloc[0]["Value"])
    row_counts: dict[str, int] = {}
    stats = m.statistics
    if not stats.empty:
        for t in tables:
            sub = stats[stats["TableName"] == t]
            row_counts[t] = int(sub["Cardinality"].max()) if not sub.empty else 0
    return {
        "file": path,
        "size_mb": round(m.size / 1_048_576, 1),
        "desktop_version": version,
        "tables": tables,
        "table_count": len(tables),
        "column_count": len(schema),
        "measure_count": len(measures),
        "relationship_count": len(rels),
        "approx_row_counts": row_counts,
    }


def pbix_schema(path: str, table: str = "") -> list[dict]:
    """All columns (table, column, data type). Optional table filter."""
    m = _load(path)
    schema = m.schema
    if table:
        schema = schema[schema["TableName"] == table]
    return _records(schema)


def pbix_measures(path: str) -> list[dict]:
    """Every DAX measure with its home table and expression."""
    return _records(_load(path).dax_measures)


def pbix_relationships(path: str) -> list[dict]:
    """All model relationships (from/to table+column, cardinality, active)."""
    return _records(_load(path).relationships)


def pbix_power_query(path: str) -> list[dict]:
    """All Power Query (M) expressions per table."""
    return _records(_load(path).power_query)


def pbix_table_data(path: str, table: str, max_rows: int = 20) -> dict:
    """Decoded rows of one table (capped at max_rows; default 20)."""
    if max_rows > 500:
        max_rows = 500
    m = _load(path)
    if table not in _to_list(m.tables):
        raise ValueError(f"table '{table}' not in file; tables: {_to_list(m.tables)}")
    df = m.get_table(table)
    total = len(df)
    return {
        "table": table,
        "total_rows": total,
        "returned_rows": min(total, max_rows),
        "columns": [str(c) for c in df.columns],
        "rows": _records(df.head(max_rows)),
    }
