"""Write-side tools: generate .pbip (TMDL) projects openable in Power BI Desktop.

Layout produced (matches what Power BI Desktop itself saves):

    <name>/
    ├── <name>.pbip                          artifact pointer
    ├── .gitignore                           ignore .pbi local state
    ├── <name>.Report/
    │   ├── .platform
    │   ├── definition.pbir                  report -> semantic model (byPath)
    │   └── definition/
    │       ├── report.json
    │       ├── version.json
    │       └── pages/pages.json + pages/<id>/page.json
    └── <name>.SemanticModel/
        ├── .platform
        ├── .pbi/editorSettings.json
        ├── definition.pbism
        └── definition/
            ├── database.tmdl
            ├── model.tmdl
            ├── relationships.tmdl
            └── tables/<Table>.tmdl

Open the .pbip file in Power BI Desktop (File > Open report > Browse reports),
then hit Refresh to load the CSV data.
"""

import json
import re
import uuid
from pathlib import Path

import pandas as pd

from .sandbox import check_read, check_write
from .tmdl_parse import (colref_to_tmdl, parse_colref, parse_model_refs,
                         parse_table_tmdl, tmdl_ident)

REPORT_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/item/report/"
                 "definition/report/3.0.0/schema.json")
VERSION_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/item/report/"
                  "definition/versionMetadata/1.0.0/schema.json")
PAGES_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/item/report/"
                "definition/pagesMetadata/1.0.0/schema.json")
PAGE_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/item/report/"
               "definition/page/2.0.0/schema.json")
PLATFORM_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/gitIntegration/"
                   "platformProperties/2.0.0/schema.json")

INT_RE = re.compile(r"^-?\d+$")
FLOAT_RE = re.compile(r"^-?\d+([.]\d+)?([eE][-+]?\d+)?$")
TRUE_RE = re.compile(r"^(true|false)$", re.IGNORECASE)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2})?)?")

# pandas/TMDL/M type triples
_M_TYPE = {"int64": "Int64.Type", "double": "type number",
           "dateTime": "type datetime", "boolean": "Logical.Type", "string": "type text"}


def _guid() -> str:
    return str(uuid.uuid4())


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _write_json(path: Path, obj) -> None:
    _write(path, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


# --------------------------------------------------------------------------
# project skeleton
# --------------------------------------------------------------------------

def _platform(display_name: str, item_type: str) -> str:
    return json.dumps({
        "$schema": PLATFORM_SCHEMA,
        "metadata": {"type": item_type, "displayName": display_name},
        "config": {"version": "2.0", "logicalId": _guid()},
    }, indent=2) + "\n"


def create_pbip_project(name: str, parent_dir: str, culture: str = "en-US") -> dict:
    """Create the skeleton of a Power BI project. Returns the project paths.

    name:       project name (also the .pbip file name and folder name)
    parent_dir: folder that will contain the new <name>/ project folder
    """
    name = name.strip()
    if not name or re.search(r'[\\/:*?"<>|]', name):
        raise ValueError(f"invalid project name: {name!r}")
    root = check_write(str(Path(parent_dir) / name))
    if root.exists():
        raise FileExistsError(f"project folder already exists: {root}")

    report = root / f"{name}.Report"
    model = root / f"{name}.SemanticModel"
    sm_def = model / "definition"

    # report
    _write_json(report / ".platform", json.loads(_platform(name, "Report")))
    _write_json(report / "definition.pbir", {
        "version": "4.0",
        "datasetReference": {"byPath": {"path": f"../{name}.SemanticModel"}},
    })
    _write_json(report / "definition" / "report.json", {
        "$schema": REPORT_SCHEMA,
        "themeCollection": {},
        "settings": {"useEnhancedTooltips": True},
    })
    _write_json(report / "definition" / "version.json", {
        "$schema": VERSION_SCHEMA, "version": "2.0.0",
    })
    page_id = "ReportSection1"
    _write_json(report / "definition" / "pages" / "pages.json", {
        "$schema": PAGES_SCHEMA, "pageOrder": [page_id], "activePageName": page_id,
    })
    _write_json(report / "definition" / "pages" / page_id / "page.json", {
        "$schema": PAGE_SCHEMA, "name": page_id, "displayName": "Page 1",
        "displayOption": "FitToPage", "width": 1280, "height": 720,
    })

    # semantic model
    _write_json(model / ".platform", json.loads(_platform(name, "SemanticModel")))
    _write_json(model / ".pbi" / "editorSettings.json", {
        "version": "1.0",
        "autodetectRelationships": True,
        "parallelQueryLoading": True,
        "typeDetectionEnabled": True,
        "relationshipImportEnabled": True,
        "shouldNotifyUserOfNameConflictResolution": True,
    })
    _write_json(model / "definition.pbism", {"version": "4.2", "settings": {}})
    _write(sm_def / "database.tmdl", "database\n\tcompatibilityLevel: 1550\n\n")
    _write_model_tmdl(sm_def, [], culture)
    _write(sm_def / "relationships.tmdl", "")
    (sm_def / "tables").mkdir(parents=True, exist_ok=True)

    # artifact pointer + git hygiene
    _write_json(root / f"{name}.pbip", {
        "version": "1.0",
        "artifacts": [{"report": {"path": f"{name}.Report"}}],
        "settings": {"enableAutoRecovery": True},
    })
    _write(root / ".gitignore", "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n")

    return {
        "created": str(root),
        "pbip": str(root / f"{name}.pbip"),
        "report": str(report),
        "semantic_model": str(model),
        "next": ("open the .pbip in Power BI Desktop, then add CSV tables with "
                 "add_csv_table, measures with add_measure, relationships with "
                 "add_relationship; refresh in Desktop loads the data"),
    }


# --------------------------------------------------------------------------
# path resolution for tools that take "the project"
# --------------------------------------------------------------------------

def _project_root(pbip_path: str) -> Path:
    """Accept either the <name>.pbip file or the project folder; return the folder."""
    p = check_write(pbip_path, must_exist=True)
    if p.suffix.lower() == ".pbip":
        p = p.parent
    if not (p / "definition.pbism").exists():
        candidates = list(p.glob("*.SemanticModel/definition.pbism"))
        if len(candidates) == 1:
            return p
        raise FileNotFoundError(f"not a Power BI project folder: {p}")
    # a .SemanticModel folder was passed -> use its parent
    return p.parent


def _sm_def(root: Path) -> Path:
    hits = list(root.glob("*.SemanticModel/definition"))
    if len(hits) != 1:
        raise FileNotFoundError(f"semantic model definition not found under {root}")
    return hits[0]


def _tables_dir(root: Path) -> Path:
    return _sm_def(root) / "tables"


def _model_tmdl_path(root: Path) -> Path:
    return _sm_def(root) / "model.tmdl"


def _rels_path(root: Path) -> Path:
    return _sm_def(root) / "relationships.tmdl"


def _table_path(root: Path, table: str) -> Path:
    return _tables_dir(root) / f"{table}.tmdl"


def _project_name(root: Path) -> str:
    pbips = list(root.glob("*.pbip"))
    return pbips[0].stem if pbips else root.name


# --------------------------------------------------------------------------
# model.tmdl maintenance
# --------------------------------------------------------------------------

def _write_model_tmdl(sm_def: Path, tables: list[str], culture: str) -> None:
    tables = sorted(set(tables))
    lines = [
        "model Model",
        f"\tculture: {culture}",
        "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        f"\tsourceQueryCulture: {culture}",
        "\tdataAccessOptions",
        "\t\tlegacyRedirects",
        "\t\treturnErrorValuesAsNull",
        "",
    ]
    if tables:
        order = json.dumps(tables)
        lines.append(f"annotation PBI_QueryOrder = {order}")
        lines.append("")
        for t in tables:
            lines.append(f"ref table {tmdl_ident(t)}")
        lines.append("")
    _write(sm_def / "model.tmdl", "\n".join(lines))


def _regen_model_tmdl(root: Path) -> list[str]:
    sm_def = _sm_def(root)
    tables = [parse_table_tmdl(p.read_text(encoding="utf-8"))["name"]
              for p in sorted(_tables_dir(root).glob("*.tmdl"))]
    culture = "en-US"
    old = _model_tmdl_path(root)
    if old.exists():
        hit = re.search(r"^\tculture:\s*(\S+)", old.read_text(encoding="utf-8"), re.M)
        if hit:
            culture = hit.group(1)
    _write_model_tmdl(sm_def, tables, culture)
    return tables


# --------------------------------------------------------------------------
# CSV table -> TMDL
# --------------------------------------------------------------------------

def _infer_type(values: list[str]) -> str:
    vals = [v.strip() for v in values if v.strip() != ""]
    if not vals:
        return "string"
    if all(INT_RE.match(v) for v in vals):
        return "int64"
    if all(FLOAT_RE.match(v) for v in vals):
        return "double"
    if all(TRUE_RE.match(v) for v in vals):
        return "boolean"
    if all(DATE_RE.match(v) for v in vals):
        try:
            pd.to_datetime(pd.Series(vals), errors="raise")
            return "dateTime"
        except (ValueError, TypeError):
            pass
    return "string"


def _infer_columns(csv_path: Path, delimiter: str) -> list[dict]:
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False, sep=delimiter)
    cols = []
    for cname in df.columns:
        ctype = _infer_type(df[cname].tolist())
        cols.append({
            "name": str(cname),
            "tmdlType": ctype,
            "mType": _M_TYPE[ctype],
            "summarizeBy": "sum" if ctype in ("int64", "double") else "none",
        })
    return cols


def _m_partition(table: str, csv_path: Path, delimiter: str,
                 cols: list[dict], encoding: int) -> str:
    winpath = str(csv_path).replace('"', '""')
    m_delim = delimiter.replace("\\", "\\\\").replace('"', '""')
    types = ", ".join('{"%s", %s}' % (c["name"], c["mType"]) for c in cols)
    code = [
        "let",
        f'    Source = Csv.Document(File.Contents("{winpath}"),'
        f'[Delimiter="{m_delim}", Columns={len(cols)}, Encoding={encoding}]),',
        '    #"Promoted Headers" = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),',
        f'    #"Changed Type" = Table.TransformColumnTypes(#"Promoted Headers", {{{types}}})',
        "in",
        '    #"Changed Type"',
    ]
    body = "\n\t\t\t\t".join(code)
    return (f"\tpartition {tmdl_ident(table)} = m\n"
            "\t\tmode: import\n"
            "\t\tsource =\n"
            f"\t\t\t\t{body}\n\n"
            "\tannotation PBI_ResultType = Table\n")


def _m_partition_excel(table: str, xlsx_path: Path, sheet: str,
                       cols: list[dict]) -> str:
    """M partition that reads one sheet of an .xlsx via Excel.Workbook."""
    winpath = str(xlsx_path).replace('"', '""')
    m_sheet = sheet.replace('"', '""')
    types = ", ".join('{"%s", %s}' % (c["name"], c["mType"]) for c in cols)
    code = [
        "let",
        f'    Source = Excel.Workbook(File.Contents("{winpath}"), null, true),',
        f'    #"Sheet" = Source{{[Item="{m_sheet}",Kind="Sheet"]}}[Data],',
        '    #"Promoted Headers" = Table.PromoteHeaders(#"Sheet", [PromoteAllScalars=true]),',
        f'    #"Changed Type" = Table.TransformColumnTypes(#"Promoted Headers", {{{types}}})',
        "in",
        '    #"Changed Type"',
    ]
    body = "\n\t\t\t\t".join(code)
    return (f"\tpartition {tmdl_ident(table)} = m\n"
            "\t\tmode: import\n"
            "\t\tsource =\n"
            f"\t\t\t\t{body}\n\n"
            "\tannotation PBI_ResultType = Table\n")


def _table_tmdl(table: str, cols: list[dict], partition: str) -> str:
    out = [f"table {tmdl_ident(table)}", f"\tlineageTag: {_guid()}", ""]
    for c in cols:
        out += [
            f"\tcolumn {tmdl_ident(c['name'])}",
            f"\t\tdataType: {c['tmdlType']}",
            f"\t\tlineageTag: {_guid()}",
            f"\t\tsummarizeBy: {c['summarizeBy']}",
            f"\t\tsourceColumn: {c['name']}",
            "",
        ]
    out.append(partition)
    return "\n".join(out)


def add_csv_table(pbip_path: str, table_name: str, csv_path: str,
                  delimiter: str = ",", encoding: int = 65001) -> dict:
    """Add a table to the project, loaded from a CSV file via Power Query.

    Column data types are inferred from the CSV contents. The CSV file path is
    baked into the M partition, so keep the CSV where it is and refresh in
    Power BI Desktop to load the data.
    """
    root = _project_root(pbip_path)
    table_name = table_name.strip()
    if not table_name or re.search(r'[\\/:*?"<>|]', table_name):
        raise ValueError(f"invalid table name: {table_name!r}")
    target = _table_path(root, table_name)
    if target.exists():
        raise FileExistsError(f"table already exists: {target.name}")

    csv = check_read(csv_path)
    cols = _infer_columns(csv, delimiter)
    partition = _m_partition(table_name, csv, delimiter, cols, encoding)
    _write(target, _table_tmdl(table_name, cols, partition))
    _regen_model_tmdl(root)
    return {
        "table": table_name,
        "csv": str(csv),
        "columns": [{"name": c["name"], "type": c["tmdlType"],
                     "summarizeBy": c["summarizeBy"]} for c in cols],
    }


# --------------------------------------------------------------------------
# Excel (.xlsx) tables
# --------------------------------------------------------------------------

def list_excel_sheets(xlsx_path: str) -> dict:
    """Sheets of an .xlsx file: name, row/column counts and column headers."""
    path = check_read(xlsx_path)
    xl = pd.ExcelFile(path)
    sheets = []
    for s in xl.sheet_names:
        df = xl.parse(s)
        sheets.append({"name": s, "rows": len(df),
                       "columns": [str(c) for c in df.columns]})
    return {"file": str(path), "sheets": sheets}


def _excel_columns(xlsx_path: Path, sheet: str) -> tuple[str, list[dict]]:
    df = pd.read_excel(xlsx_path, sheet_name=sheet)
    cols = []
    for cname in df.columns:
        dt = df[cname].dtype
        if pd.api.types.is_bool_dtype(dt):
            t = "boolean"
        elif pd.api.types.is_integer_dtype(dt):
            t = "int64"
        elif pd.api.types.is_float_dtype(dt):
            t = "double"
        elif pd.api.types.is_datetime64_any_dtype(dt):
            t = "dateTime"
        else:
            t = "string"
        cols.append({
            "name": str(cname),
            "tmdlType": t,
            "mType": _M_TYPE[t],
            "summarizeBy": "sum" if t in ("int64", "double") else "none",
        })
    return str(df.columns.name or sheet), cols


def add_excel_table(pbip_path: str, table_name: str, xlsx_path: str,
                    sheet: str = "") -> dict:
    """Add a table to the project, loaded from one sheet of an .xlsx file.

    Types are taken from the Excel column types (no guessing from text).
    sheet='' uses the first sheet. The .xlsx path is baked into the M
    partition; refresh in Power BI Desktop loads the data.
    """
    root = _project_root(pbip_path)
    table_name = table_name.strip()
    if not table_name or re.search(r'[\\/:*?"<>|]', table_name):
        raise ValueError(f"invalid table name: {table_name!r}")
    target = _table_path(root, table_name)
    if target.exists():
        raise FileExistsError(f"table already exists: {target.name}")

    xlsx = check_read(xlsx_path)
    xl = pd.ExcelFile(xlsx)
    if not sheet:
        sheet = xl.sheet_names[0]
    if sheet not in xl.sheet_names:
        raise ValueError(f"sheet '{sheet}' not in {xl.sheet_names}")
    _, cols = _excel_columns(xlsx, sheet)
    partition = _m_partition_excel(table_name, xlsx, sheet, cols)
    _write(target, _table_tmdl(table_name, cols, partition))
    _regen_model_tmdl(root)
    return {
        "table": table_name,
        "xlsx": str(xlsx),
        "sheet": sheet,
        "columns": [{"name": c["name"], "type": c["tmdlType"],
                     "summarizeBy": c["summarizeBy"]} for c in cols],
    }


# --------------------------------------------------------------------------
# measures, relationships
# --------------------------------------------------------------------------

def add_measure(pbip_path: str, table_name: str, measure_name: str, dax: str,
                format_string: str = "") -> dict:
    """Add a DAX measure to a table, e.g. dax='SUM(Sales[NetAmount])'.

    format_string examples: '#,##0', '0.00%', '\"$\"#,##0.00', 'dd/mm/yyyy'.
    """
    root = _project_root(pbip_path)
    tpath = _table_path(root, table_name)
    if not tpath.exists():
        raise FileNotFoundError(f"table not found: {table_name}")
    table = parse_table_tmdl(tpath.read_text(encoding="utf-8"))
    if any(m["name"] == measure_name for m in table["measures"]):
        raise ValueError(f"measure '{measure_name}' already exists in {table_name}")

    block = [f"\tmeasure {tmdl_ident(measure_name)} = {dax.strip()}"]
    if format_string:
        block.append(f"\t\tformatString: {format_string}")
    block.append(f"\t\tlineageTag: {_guid()}")
    block.append("")
    block_text = "\n".join(block) + "\n"

    text = tpath.read_text(encoding="utf-8")
    idx = text.find("\tpartition ")
    if idx == -1:
        raise ValueError(f"no partition found in {tpath.name}")
    text = text[:idx] + block_text + "\n" + text[idx:]
    _write(tpath, text)
    return {"table": table_name, "measure": measure_name, "dax": dax.strip(),
            "formatString": format_string}


def add_date_table(pbip_path: str, date_column: str,
                   table_name: str = "Päivämäärä") -> dict:
    """Add a calculated calendar table (CALENDAR over MIN..MAX of a date
    column), marked as a date table (dataCategory: Time), with Vuosi / Kuukausi
    / Kuukauden nimi helper columns. Relate it afterwards with add_relationship,
    e.g. from_column='Tilaukset[Tilauspäivämäärä]', to_column='Päivämäärä[Date]'."""
    root = _project_root(pbip_path)
    src_table, src_col = parse_colref(date_column)
    if not _table_path(root, src_table).exists():
        raise FileNotFoundError(f"source table not found: {src_table}")
    target = _table_path(root, table_name)
    if target.exists():
        raise FileExistsError(f"table already exists: {table_name}")

    dax = f"CALENDAR(MIN({src_table}[{src_col}]), MAX({src_table}[{src_col}]))"
    text = "\n".join([
        f"table {tmdl_ident(table_name)}",
        "\tdataCategory: Time",
        f"\tlineageTag: {_guid()}",
        "",
        "\tcolumn Date",
        "\t\tdataType: dateTime",
        "\t\tformatString: dd mmm yyyy",
        "\t\tsummarizeBy: none",
        f"\t\tlineageTag: {_guid()}",
        "\t\tsourceColumn: [Date]",
        "",
        "\tcolumn Vuosi = YEAR([Date])",
        "\t\tsummarizeBy: none",
        f"\t\tlineageTag: {_guid()}",
        "",
        "\tcolumn Kuukausi = MONTH([Date])",
        "\t\tsummarizeBy: none",
        f"\t\tlineageTag: {_guid()}",
        "",
        "\tcolumn 'Kuukauden nimi' = FORMAT([Date], \"MMM\")",
        "\t\tsummarizeBy: none",
        "\t\tsortByColumn: Kuukausi",
        f"\t\tlineageTag: {_guid()}",
        "",
        "\tcolumn Neljännes = QUARTER([Date])",
        "\t\tsummarizeBy: none",
        f"\t\tlineageTag: {_guid()}",
        "",
        "\tcolumn Vuosineljännes = \"Q\" & QUARTER([Date]) & \" \" & YEAR([Date])",
        "\t\tsummarizeBy: none",
        "\t\tsortByColumn: Neljännes",
        f"\t\tlineageTag: {_guid()}",
        "",
        f"\tpartition {tmdl_ident(table_name)} = calculated",
        "\t\tmode: import",
        f"\t\tsource = {dax}",
        "",
    ]) + "\n"
    _write(target, text)
    _regen_model_tmdl(root)
    return {"table": table_name, "source_date_column": f"{src_table}.{src_col}",
            "columns": ["Date", "Vuosi", "Kuukausi", "Kuukauden nimi", "Neljännes", "Vuosineljännes"],
            "note": "relate it: add_relationship(from_column="
                    f"'{src_table}[{src_col}]', to_column='{table_name}[Date]')"}


def add_relationship(pbip_path: str, from_column: str, to_column: str,
                     cross_filter: str = "oneDirection") -> dict:
    """Relate two tables. from_column is the MANY side, to_column the ONE side.

    References use DAX style 'Table[Column]' (or TMDL style 'Table.Column').
    """
    root = _project_root(pbip_path)
    ft, fc = parse_colref(from_column)
    tt, tc = parse_colref(to_column)

    # both ends must exist
    for t, c in ((ft, fc), (tt, tc)):
        tpath = _table_path(root, t)
        if not tpath.exists():
            raise FileNotFoundError(f"table not found: {t}")
        cols = [x["name"] for x in parse_table_tmdl(tpath.read_text(encoding="utf-8"))["columns"]]
        if c not in cols:
            raise ValueError(f"column not found: {t}.{c} (has: {cols})")

    rels_path = _rels_path(root)
    entry = (f"relationship {_guid()}\n"
             f"\tfromColumn: {colref_to_tmdl(ft, fc)}\n"
             f"\ttoColumn: {colref_to_tmdl(tt, tc)}\n")
    if cross_filter == "bothDirections":
        entry += "\tcrossFilteringBehavior: bothDirections\n"
    entry += "\n"
    with rels_path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(entry)
    return {"from": f"{ft}.{fc}", "to": f"{tt}.{tc}", "crossFilter": cross_filter}
