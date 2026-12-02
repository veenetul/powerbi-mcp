"""Summaries and structural validation for generated .pbip projects.

Validation catches the mistakes that stop Power BI Desktop from opening a
project: missing files, broken JSON, dangling table refs, unknown columns
in relationships, duplicate lineage tags.
"""

import json
from pathlib import Path

from .pbip_gen import _project_root, _rels_path, _sm_def, _tables_dir
from .tmdl_parse import (parse_colref, parse_model_refs, parse_relationships,
                         parse_table_tmdl)


def get_pbip_summary(pbip_path: str) -> dict:
    """Tables, columns, measures, relationships and data sources of a project."""
    root = _project_root(pbip_path)
    tables = []
    for p in sorted(_tables_dir(root).glob("*.tmdl")):
        t = parse_table_tmdl(p.read_text(encoding="utf-8"))
        tables.append({
            "name": t["name"],
            "columns": [{"name": c["name"], "type": c["dataType"],
                         "summarizeBy": c["summarizeBy"]} for c in t["columns"]],
            "measures": [{"name": m["name"], "dax": m["dax"],
                          "formatString": m["formatString"]} for m in t["measures"]],
            "source": t["source"],
        })
    rels_text = _rels_path(root).read_text(encoding="utf-8") if _rels_path(root).exists() else ""
    rels = parse_relationships(rels_text)
    return {
        "project": str(root),
        "tables": tables,
        "relationships": [{"from": r["from"], "to": r["to"], "name": r["name"]}
                           for r in rels],
    }


def validate_pbip(pbip_path: str) -> dict:
    """Structural checks. Returns {ok, issues[]}; an empty issue list = valid."""
    root = _project_root(pbip_path)
    issues: list[str] = []

    pbip_files = list(root.glob("*.pbip"))
    if not pbip_files:
        issues.append("no .pbip file found in project root")
        return {"ok": False, "issues": issues}

    # -- JSON files must parse and be coherent --------------------------------
    json_files = [
        pbip_files[0],
        *root.glob("*.Report/definition.pbir"),
        *root.glob("*.Report/definition/report.json"),
        *root.glob("*.Report/definition/version.json"),
        *root.glob("*.Report/definition/pages/pages.json"),
        *root.glob("*.Report/definition/pages/*/page.json"),
        *root.glob("*.SemanticModel/definition.pbism"),
    ]
    for jf in json_files:
        if not jf.exists():
            issues.append(f"missing required file: {jf.relative_to(root)}")
            continue
        try:
            json.loads(jf.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            issues.append(f"invalid JSON in {jf.relative_to(root)}: {e}")

    # .pbir must point at the semantic model folder that exists
    pbirs = list(root.glob("*.Report/definition.pbir"))
    for pbir in pbirs:
        try:
            data = json.loads(pbir.read_text(encoding="utf-8"))
            by_path = data.get("datasetReference", {}).get("byPath", {}).get("path", "")
            if by_path and not (pbir.parent / by_path).resolve().exists():
                issues.append(f"definition.pbir points at missing folder: {by_path}")
        except json.JSONDecodeError:
            pass

    # pages.json must list existing page folders and vice versa
    pages_json = list(root.glob("*.Report/definition/pages/pages.json"))
    page_files = list(root.glob("*.Report/definition/pages/*/page.json"))
    if pages_json:
        try:
            data = json.loads(pages_json[0].read_text(encoding="utf-8"))
            order = data.get("pageOrder", [])
            names = {p.parent.name for p in page_files}
            for pg in order:
                if pg not in names:
                    issues.append(f"pages.json lists unknown page: {pg}")
            if not order and page_files:
                issues.append("pages exist but pages.json has empty pageOrder")
        except json.JSONDecodeError:
            pass
    for pf in page_files:
        try:
            pd = json.loads(pf.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        opt = str(pd.get("displayOption", ""))
        if opt and "dynamic" not in opt.lower() and not (
                isinstance(pd.get("width"), (int, float))
                and isinstance(pd.get("height"), (int, float))):
            issues.append(f"{pf.relative_to(root)}: non-dynamic displayOption "
                          f"'{opt}' needs numeric width and height")

    # visual containers must parse and have the essentials
    for vf in root.glob("*.Report/definition/pages/*/visuals/*/visual.json"):
        try:
            v = json.loads(vf.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            issues.append(f"invalid JSON in {vf.relative_to(root)}: {e}")
            continue
        vis = v.get("visual", {})
        if not vis.get("visualType"):
            issues.append(f"{vf.relative_to(root)}: missing visual.visualType")
        pos = v.get("position", {})
        if not all(isinstance(pos.get(k), (int, float))
                   for k in ("x", "y", "width", "height")):
            issues.append(f"{vf.relative_to(root)}: position needs numeric x/y/width/height")
        if v.get("name") != vf.parent.name:
            issues.append(f"{vf.relative_to(root)}: container name '{v.get('name')}' "
                          f"!= folder '{vf.parent.name}'")

    # -- TMDL semantic model ---------------------------------------------------
    sm_def = _sm_def(root)
    for f in ("database.tmdl", "model.tmdl", "relationships.tmdl"):
        if not (sm_def / f).exists():
            issues.append(f"missing TMDL file: {f}")

    table_files = sorted(_tables_dir(root).glob("*.tmdl"))
    tables: dict[str, dict] = {}
    lineages: list[str] = []
    for tf in table_files:
        text = tf.read_text(encoding="utf-8")
        parsed = parse_table_tmdl(text)
        fname = tf.stem
        if parsed["name"] != fname:
            issues.append(f"{tf.name}: declares table {parsed['name']!r} but file is {fname!r}")
        colnames = [c["name"] for c in parsed["columns"]]
        dupes = {c for c in colnames if colnames.count(c) > 1}
        if dupes:
            issues.append(f"{fname}: duplicate columns: {sorted(dupes)}")
        mnames = [m["name"] for m in parsed["measures"]]
        mdupes = {m for m in mnames if mnames.count(m) > 1}
        if mdupes:
            issues.append(f"{fname}: duplicate measures: {sorted(mdupes)}")
        if "\tpartition " not in text:
            issues.append(f"{fname}: no partition (no data source)")
        for line in text.split("\n"):
            s = line.strip()
            if s.startswith("lineageTag:"):
                lineages.append(s.split(":", 1)[1].strip())
        tables[fname] = parsed

    # model.tmdl refs <-> table files
    model_refs = parse_model_refs((sm_def / "model.tmdl").read_text(encoding="utf-8"))
    for ref in model_refs:
        if ref not in tables:
            issues.append(f"model.tmdl references unknown table: {ref}")
    for t in tables:
        if t not in model_refs:
            issues.append(f"table file not referenced in model.tmdl: {t}.tmdl")

    # relationships reference existing tables and columns
    if (sm_def / "relationships.tmdl").exists():
        rels_text = (sm_def / "relationships.tmdl").read_text(encoding="utf-8")
        for r in parse_relationships(rels_text):
            for side in ("from", "to"):
                ref = r[side]
                if not ref:
                    issues.append(f"relationship {r['name']}: missing {side}Column")
                    continue
                try:
                    tname, cname = parse_colref(ref)
                except ValueError:
                    issues.append(f"relationship {r['name']}: malformed column ref '{ref}'")
                    continue
                if tname not in tables:
                    issues.append(f"relationship {r['name']}: unknown table '{tname}'")
                    continue
                colnames = [c["name"] for c in tables[tname]["columns"]]
                if cname not in colnames:
                    issues.append(f"relationship {r['name']}: "
                                  f"unknown column '{tname}.{cname}'")

    # duplicate lineage tags
    seen: set[str] = set()
    for tag in lineages:
        if tag in seen:
            issues.append(f"duplicate lineageTag: {tag}")
        seen.add(tag)

    return {"ok": not issues, "issues": issues}
