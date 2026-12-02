"""Report-side tools: pages and visuals in PBIR format (definition/ folder).

Verified against Desktop-saved projects and the pbir-visual-catalog.

Supported visual types and their field roles (queryState groups):
    card, slicer                 Values
    donutChart, pieChart         Category (legend), Y (values)
    stackedBarChart,             Category (axis), Series (legend), Y (values)
    stackedColumnChart,
    clusteredBarChart,
    clusteredColumnChart, barChart
    filledMap, map               Category (location), Y or Size (measure)
    textbox                      (no fields; options.text = the text)

Fields are given DAX-style: {"Y": "Tilaukset[Myynnin arvo]",
"Category": "Kunnat[Kommun]"}. Measures are detected automatically from the
model; anything else is treated as a column.
"""

import json
import re
import uuid
from pathlib import Path

from .pbip_gen import _project_root, _write, _write_json
from .tmdl_parse import parse_colref, parse_table_tmdl

VISUAL_CONTAINER_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/"
                           "item/report/definition/visualContainer/2.3.0/schema.json")
PAGE_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/item/report/"
               "definition/page/2.0.0/schema.json")
PAGES_SCHEMA = ("https://developer.microsoft.com/json-schemas/fabric/item/report/"
                "definition/pagesMetadata/1.0.0/schema.json")

PAGE_W, PAGE_H = 1280, 720

# accepted aliases -> real PBIR visualType names
# (PBIR has no "stackedBarChart"; plain barChart/columnChart ARE the stacked ones)
VISUAL_ALIASES = {
    "stackedBarChart": "barChart",
    "stackedColumnChart": "columnChart",
}

# roles each visual type understands (for validation of the fields arg)
VISUAL_ROLES = {
    "card": ["Values"],
    "multiRowCard": ["Values"],
    "slicer": ["Values"],
    "donutChart": ["Category", "Series", "Y", "Tooltips"],
    "pieChart": ["Category", "Series", "Y", "Tooltips"],
    "filledMap": ["Category", "Series", "Y", "Tooltips"],
    "map": ["Category", "Series", "Y", "Size", "Tooltips"],
    "azureMap": ["Location", "Latitude", "Longitude", "Size", "Y", "Tooltips"],
    "stackedBarChart": ["Category", "Series", "Y", "Tooltips"],
    "stackedColumnChart": ["Category", "Series", "Y", "Tooltips"],
    "clusteredBarChart": ["Category", "Series", "Y", "Tooltips"],
    "clusteredColumnChart": ["Category", "Series", "Y", "Tooltips"],
    "barChart": ["Category", "Series", "Y", "Tooltips"],
    "columnChart": ["Category", "Series", "Y", "Tooltips"],
    "lineChart": ["Category", "Series", "Y", "Tooltips"],
    "textbox": [],
    "table": ["Values"],
    "matrix": ["Rows", "Columns", "Values"],
}


def _report_def(root: Path) -> Path:
    hits = list(root.glob("*.Report/definition"))
    if len(hits) != 1:
        raise FileNotFoundError(f"report definition not found under {root}")
    return hits[0]


def _pages_dir(root: Path) -> Path:
    return _report_def(root) / "pages"


def _lit(value) -> dict:
    """PBIR literal expression wrapper. bool -> 'true'/'false', str -> quoted."""
    if isinstance(value, bool):
        return {"expr": {"Literal": {"Value": "true" if value else "false"}}}
    return {"expr": {"Literal": {"Value": "'" + str(value).replace("'", "''") + "'"}}}


def _prop(value) -> dict:
    return _lit(value)


def _measures_of(root: Path, table: str) -> set[str]:
    tp = root.glob(f"*.SemanticModel/definition/tables/{table}.tmdl")
    for p in tp:
        return {m["name"] for m in parse_table_tmdl(p.read_text(encoding="utf-8"))["measures"]}
    raise FileNotFoundError(f"table not found in model: {table}")


def _projection(root: Path, ref: str) -> dict:
    table, field = parse_colref(ref)
    if field in _measures_of(root, table):
        fld = {"Measure": {"Expression": {"SourceRef": {"Entity": table}},
                           "Property": field}}
    else:
        fld = {"Column": {"Expression": {"SourceRef": {"Entity": table}},
                          "Property": field}}
        return {"field": fld, "queryRef": f"{table}.{field}",
                "nativeQueryRef": field, "active": True}
    return {"field": fld, "queryRef": f"{table}.{field}", "nativeQueryRef": field}


# --------------------------------------------------------------------------
# pages
# --------------------------------------------------------------------------

def _page_id(display_name: str) -> str:
    return uuid.uuid4().hex[:20]


def add_page(pbip_path: str, display_name: str, width: int = PAGE_W,
             height: int = PAGE_H) -> dict:
    """Add a report page. Returns the page id (use it in add_visual's page arg)."""
    root = _project_root(pbip_path)
    pages = _pages_dir(root)
    pid = _page_id(display_name)
    _write_json(pages / pid / "page.json", {
        "$schema": PAGE_SCHEMA, "name": pid, "displayName": display_name,
        "displayOption": "FitToPage", "width": width, "height": height,
    })
    pages_json = pages / "pages.json"
    data = json.loads(pages_json.read_text(encoding="utf-8")) if pages_json.exists() else {}
    order = data.get("pageOrder", [])
    if pid not in order:
        order.append(pid)
    data["$schema"] = PAGES_SCHEMA
    data["pageOrder"] = order
    data["activePageName"] = pid
    _write_json(pages_json, data)
    return {"page_id": pid, "displayName": display_name}


def list_report(pbip_path: str) -> dict:
    """Pages and their visuals (name, type, position, fields)."""
    root = _project_root(pbip_path)
    pages = _pages_dir(root)
    pages_json = json.loads((pages / "pages.json").read_text(encoding="utf-8"))
    out = []
    for pid in pages_json.get("pageOrder", []):
        pj = pages / pid / "page.json"
        info = {"page_id": pid}
        if pj.exists():
            d = json.loads(pj.read_text(encoding="utf-8"))
            info["displayName"] = d.get("displayName")
        visuals = []
        for vf in sorted((pages / pid / "visuals").glob("*/visual.json")):
            v = json.loads(vf.read_text(encoding="utf-8"))
            vis = v.get("visual", {})
            qs = vis.get("query", {}).get("queryState", {})
            fields = {}
            for role, grp in qs.items():
                refs = []
                for p in grp.get("projections", []):
                    f = p.get("field", {})
                    if "Column" in f:
                        refs.append(f"{f['Column']['Expression']['SourceRef']['Entity']}."
                                    f"{f['Column']['Property']}")
                    elif "Measure" in f:
                        refs.append("m:" + f"{f['Measure']['Expression']['SourceRef']['Entity']}."
                                       f"{f['Measure']['Property']}")
                fields[role] = refs
            visuals.append({"name": v.get("name"), "visualType": vis.get("visualType"),
                            "position": v.get("position"), "fields": fields})
        info["visuals"] = visuals
        out.append(info)
    return {"project": str(root), "pages": out}


# --------------------------------------------------------------------------
# visuals
# --------------------------------------------------------------------------

def _slug(name: str, fallback: str) -> str:
    if name:
        s = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
        return s or fallback
    return fallback


def add_visual(pbip_path: str, page: str, visual_type: str,
               fields: dict | None = None, x: int = 0, y: int = 0,
               width: int = 300, height: int = 200, name: str = "",
               title: bool = False, legend: str = "",
               options: dict | None = None) -> dict:
    """Add a visual to a page.

    page:       page id or display name (from add_page / list_report)
    visual_type: card | slicer | donutChart | pieChart | filledMap | map |
                 stackedBarChart | stackedColumnChart | clusteredBarChart |
                 clusteredColumnChart | barChart | textbox | table | matrix
    fields:     role -> "Table[Field]" (or list of them), e.g.
                {"Y": "Tilaukset[Myynnin arvo]", "Category": "Kunnat[Län]"}
    x,y,width,height: position in pixels on a 1280x720 page
    title:      show the visual title header
    legend:     legend position for charts: "Top" | "Bottom" | "Left" | "Right"
    options:    extra PBIR objects merged into visual.objects, e.g.
                {"general": [{"properties": {"orientation": ...}}]} or for a
                textbox {"text": "Heading"} (uses the textbox paragraph format)
    """
    root = _project_root(pbip_path)
    vt = VISUAL_ALIASES.get(visual_type.strip(), visual_type.strip())
    if vt not in VISUAL_ROLES:
        raise ValueError(f"unsupported visualType '{vt}'. Supported: {sorted(VISUAL_ROLES)}")

    pages = _pages_dir(root)
    pid = _resolve_page(pages, page)
    vdir = pages / pid / "visuals"
    existing = sorted(vdir.glob("*/visual.json"))
    z = len(existing)

    fname = _slug(name, f"Visual{z + 1}")
    i = 1
    base = fname
    while (vdir / fname).exists():
        i += 1
        fname = f"{base}_{i}"

    query_state = {}
    for role, refs in (fields or {}).items():
        if role not in VISUAL_ROLES[vt] and vt != "textbox":
            raise ValueError(f"role '{role}' not valid for {vt}; use {VISUAL_ROLES[vt]}")
        if isinstance(refs, str):
            refs = [refs]
        query_state[role] = {"projections": [_projection(root, r) for r in refs]}

    visual: dict = {"visualType": vt}
    if query_state:
        visual["query"] = {"queryState": query_state}

    objects: dict = {}
    if legend and vt not in ("card", "slicer", "textbox", "map", "filledMap", "table", "matrix"):
        objects["legend"] = [{"properties": {"show": _prop(True), "position": _prop(legend)}}]
    if vt == "slicer":
        objects["general"] = [{"properties": {"orientation": _prop("Vertical")}}]
        objects["header"] = [{"properties": {"show": _prop(True)}}]
        objects["searchBox"] = [{"properties": {"show": _prop(False)}}]
    if vt == "textbox":
        text = (options or {}).pop("text", "Text")
        objects["general"] = [{"properties": {"paragraphs": [{
            "textRuns": [{"value": text, "textStyle": {
                "fontFamily": "Segoe UI Light", "fontSize": "20pt",
                "fontStyle": "normal", "fontWeight": "normal"}}],
            "horizontalTextAlignment": "left"}]}}]
    if options:
        for key, val in options.items():
            objects[key] = val
    if objects:
        visual["objects"] = objects

    container: dict = {
        "$schema": VISUAL_CONTAINER_SCHEMA,
        "name": fname,
        "position": {"x": int(x), "y": int(y), "z": z * 1000,
                     "height": int(height), "width": int(width), "tabOrder": z},
        "visual": visual,
    }
    if title:
        container["visual"]["visualContainerObjects"] = {
            "title": [{"properties": {"show": _prop(True)}}]}

    _write_json(vdir / fname / "visual.json", container)
    return {"page_id": pid, "visual": fname, "visualType": vt,
            "position": container["position"]}


def _resolve_page(pages: Path, page: str) -> str:
    pages_json = pages / "pages.json"
    order = []
    names = {}
    if pages_json.exists():
        d = json.loads(pages_json.read_text(encoding="utf-8"))
        order = d.get("pageOrder", [])
        for pid in order:
            pj = pages / pid / "page.json"
            if pj.exists():
                names[json.loads(pj.read_text(encoding="utf-8")).get("displayName", "")] = pid
    if page in order:
        return page
    if page in names:
        return names[page]
    raise ValueError(f"unknown page '{page}'. Known: {order} / {list(names)}")


def remove_visual(pbip_path: str, page: str, name: str) -> dict:
    """Delete a visual from a page by name."""
    import shutil
    root = _project_root(pbip_path)
    pid = _resolve_page(_pages_dir(root), page)
    target = _pages_dir(root) / pid / "visuals" / name
    if not target.exists():
        raise FileNotFoundError(f"visual not found: {name} on page {page}")
    shutil.rmtree(target)
    return {"removed": str(target)}


def remove_page(pbip_path: str, page: str) -> dict:
    """Delete a whole page (id or display name) and drop it from pages.json."""
    import shutil
    root = _project_root(pbip_path)
    pages = _pages_dir(root)
    pid = _resolve_page(pages, page)
    pages_json = pages / "pages.json"
    data = json.loads(pages_json.read_text(encoding="utf-8"))
    order = [p for p in data.get("pageOrder", []) if p != pid]
    if not order:
        raise ValueError("cannot remove the last page")
    data["pageOrder"] = order
    if data.get("activePageName") == pid:
        data["activePageName"] = order[-1]
    _write_json(pages_json, data)
    shutil.rmtree(pages / pid)
    return {"removed_page": pid, "pageOrder": order}
