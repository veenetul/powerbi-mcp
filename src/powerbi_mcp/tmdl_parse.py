"""Light TMDL parsing: extract tables/columns/measures/relationships.

This is NOT a full TMDL parser. It is a tolerant line-based reader that
extracts exactly what summary/validate tools need from the subset of TMDL
this server (and Power BI Desktop) emits for course-scale models.
"""

import re

_IDENT_RE = re.compile(r"^column (.+)$")
_REL_LINE_RE = re.compile(r"^(fromColumn|toColumn):\s*(.+)$")


def tmdl_ident(name: str) -> str:
    """Quote a name for TMDL unless it is a simple identifier."""
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        return name
    return "'" + name.replace("'", "''") + "'"


def unquote_ident(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("'") and raw.endswith("'"):
        return raw[1:-1].replace("''", "'")
    return raw


def parse_table_tmdl(text: str) -> dict:
    """Extract name, columns, measures and CSV source from a table .tmdl."""
    lines = text.split("\n")
    name = ""
    for line in lines:
        if line.startswith("table "):
            name = unquote_ident(line[len("table "):])
            break

    columns: list[dict] = []
    measures: list[dict] = []
    source = None

    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        indent = len(lines[i]) - len(lines[i].lstrip("\t"))
        if indent == 1 and stripped.startswith("column "):
            cname = unquote_ident(stripped[len("column "):])
            col = {"name": cname, "dataType": "string", "summarizeBy": "", "sourceColumn": cname}
            j = i + 1
            while j < len(lines):
                s = lines[j].strip()
                ind = len(lines[j]) - len(lines[j].lstrip("\t"))
                if ind <= 1:
                    break
                if s.startswith("dataType:"):
                    col["dataType"] = s.split(":", 1)[1].strip()
                elif s.startswith("summarizeBy:"):
                    col["summarizeBy"] = s.split(":", 1)[1].strip()
                elif s.startswith("sourceColumn:"):
                    col["sourceColumn"] = s.split(":", 1)[1].strip()
                j += 1
            columns.append(col)
            i = j
            continue
        if indent == 1 and stripped.startswith("measure "):
            m = stripped[len("measure "):]
            mname, _, dax = m.partition("=")
            mname = unquote_ident(mname.strip())
            dax = dax.strip()
            fmt = ""
            j = i + 1
            while j < len(lines):
                s = lines[j].strip()
                ind = len(lines[j]) - len(lines[j].lstrip("\t"))
                if ind <= 1:
                    break
                if s.startswith("formatString:"):
                    fmt = s.split(":", 1)[1].strip()
                elif s.startswith("lineageTag:"):
                    pass
                j += 1
            measures.append({"name": mname, "dax": dax, "formatString": fmt})
            i = j
            continue
        if "File.Contents(" in stripped:
            hit = re.search(r'File\.Contents\("([^"]+)"\)', stripped)
            if hit:
                source = hit.group(1)
        i += 1

    return {"name": name, "columns": columns, "measures": measures, "source": source}


def parse_model_refs(text: str) -> list[str]:
    """Table names from `ref table X` lines in model.tmdl."""
    refs = []
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("ref table "):
            refs.append(unquote_ident(s[len("ref table "):]))
    return refs


def parse_relationships(text: str) -> list[dict]:
    """Relationship entries from relationships.tmdl."""
    out: list[dict] = []
    cur: dict | None = None
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("relationship "):
            cur = {"name": unquote_ident(s[len("relationship "):]), "from": "", "to": ""}
            out.append(cur)
        elif cur is not None:
            m = _REL_LINE_RE.match(s)
            if m:
                cur["from" if m.group(1) == "fromColumn" else "to"] = m.group(2).strip()
    return out


def colref_to_tmdl(table: str, column: str) -> str:
    """'Sales', 'Post Date' -> \"Sales.'Post Date'\" (TMDL dot notation)."""
    return f"{tmdl_ident(table)}.{tmdl_ident(column)}"


def _read_quoted(s: str, i: int) -> tuple[str, int]:
    """Read a single-quoted TMDL name starting at s[i]; returns (name, next_i)."""
    out = []
    i += 1  # skip opening quote
    while i < len(s):
        if s[i] == "'":
            if i + 1 < len(s) and s[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), i + 1
        out.append(s[i])
        i += 1
    return "".join(out), i


def parse_colref(ref: str) -> tuple[str, str]:
    """Accept both 'Table[Column]' (DAX style) and 'Table.Column' (TMDL style).

    Returns (table, column). Raises ValueError on bad input.
    """
    ref = ref.strip()
    m = re.match(r"^(.+)\[(.+)]$", ref)
    if m:  # DAX style Table[Column]
        return unquote_ident(m.group(1)), unquote_ident(m.group(2))
    # TMDL style Table.Column (either side may be single-quoted)
    if ref.startswith("'"):
        table, i = _read_quoted(ref, 0)
        if i < len(ref) and ref[i] == ".":
            rest = ref[i + 1:].strip()
            column = unquote_ident(rest)
            return table, column
        raise ValueError(f"bad column reference '{ref}' — expected Table.Column")
    if "." in ref:
        table, column = ref.split(".", 1)
        return unquote_ident(table.strip()), unquote_ident(column.strip())
    raise ValueError(f"bad column reference '{ref}' — expected Table[Column] or Table.Column")
