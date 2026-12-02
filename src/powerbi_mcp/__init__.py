"""powerbi-mcp — local Power BI tools for course work (no tenant needed).

Read side  : inspect .pbix / .abf / PowerPivot .xlsx files (pbixray).
Write side : generate .pbip (TMDL) projects that open in Power BI Desktop,
             then build the model up from CSV files, measures and relationships.

Run:
    powerbi-mcp        stdio (Vibe/VS Code spawn it per session)
    powerbi-mcp-http   streamable HTTP on 127.0.0.1:8003/mcp

Sandbox (env, semicolon-separated):
    MCP_POWERBI_ALLOWED_READ_ROOTS   default  the working directory
    MCP_POWERBI_ALLOWED_WRITE_ROOTS  default  the working directory
"""

import os

from fastmcp import FastMCP

from . import pbip_gen, pbip_report, pbip_validate, pbix_inspect

mcp = FastMCP("powerbi-mcp")


# --------------------------------------------------------------------------
# reading .pbix files
# --------------------------------------------------------------------------

@mcp.tool()
def pbix_overview(path: str) -> dict:
    """Inspect a .pbix (also .abf / PowerPivot .xlsx) without opening it:
    model size, tables, rough row counts, and counts of columns, measures
    and relationships. Start here when looking at a Power BI file."""
    return pbix_inspect.pbix_overview(path)


@mcp.tool()
def pbix_schema(path: str, table: str = "") -> dict:
    """All columns of a .pbix model (table, column, data type). Optional table filter."""
    return {"columns": pbix_inspect.pbix_schema(path, table)}


@mcp.tool()
def pbix_measures(path: str) -> dict:
    """Every DAX measure in a .pbix: home table, name, expression."""
    return {"measures": pbix_inspect.pbix_measures(path)}


@mcp.tool()
def pbix_relationships(path: str) -> dict:
    """All relationships of a .pbix model: from/to table and column, cardinality, active."""
    return {"relationships": pbix_inspect.pbix_relationships(path)}


@mcp.tool()
def pbix_power_query(path: str) -> dict:
    """All Power Query (M) expressions of a .pbix, one per table."""
    return {"queries": pbix_inspect.pbix_power_query(path)}


@mcp.tool()
def pbix_table_data(path: str, table: str, max_rows: int = 20) -> dict:
    """Decoded rows of one table in a .pbix (max 500 rows per call)."""
    return pbix_inspect.pbix_table_data(path, table, max_rows)


# --------------------------------------------------------------------------
# generating .pbip projects
# --------------------------------------------------------------------------

@mcp.tool()
def create_pbip_project(name: str, parent_dir: str, culture: str = "en-US") -> dict:
    """Create a new Power BI project skeleton that opens in Power BI Desktop.
    Makes <parent_dir>/<name>/ containing the .pbip, an empty report and an
    empty semantic model. Follow up with add_csv_table / add_measure /
    add_relationship, then validate_pbip."""
    return pbip_gen.create_pbip_project(name, parent_dir, culture)


@mcp.tool()
def add_csv_table(pbip_path: str, table_name: str, csv_path: str,
                  delimiter: str = ",", encoding: int = 65001) -> dict:
    """Add a table to a project, loaded from a CSV via Power Query.
    Types are inferred from the CSV. pbip_path may be the .pbip file or the
    project folder. Refresh in Power BI Desktop loads the data."""
    return pbip_gen.add_csv_table(pbip_path, table_name, csv_path, delimiter, encoding)


@mcp.tool()
def list_excel_sheets(xlsx_path: str) -> dict:
    """Sheets of an .xlsx file with row/column counts and headers."""
    return pbip_gen.list_excel_sheets(xlsx_path)


@mcp.tool()
def add_excel_table(pbip_path: str, table_name: str, xlsx_path: str,
                    sheet: str = "") -> dict:
    """Add a table to a project, loaded from one sheet of an .xlsx file
    (types come from the Excel column types). sheet='' = first sheet."""
    return pbip_gen.add_excel_table(pbip_path, table_name, xlsx_path, sheet)


@mcp.tool()
def add_measure(pbip_path: str, table_name: str, measure_name: str, dax: str,
                format_string: str = "") -> dict:
    """Add a DAX measure to a table of a project.
    Example: dax='SUM(Sales[NetAmount])', format_string='\"$\"#,##0.00'."""
    return pbip_gen.add_measure(pbip_path, table_name, measure_name, dax, format_string)


@mcp.tool()
def add_relationship(pbip_path: str, from_column: str, to_column: str,
                     cross_filter: str = "oneDirection") -> dict:
    """Relate two tables in a project. from_column = MANY side,
    to_column = ONE side, DAX style like 'Sales[StoreId]'."""
    return pbip_gen.add_relationship(pbip_path, from_column, to_column, cross_filter)


@mcp.tool()
def add_date_table(pbip_path: str, date_column: str,
                   table_name: str = "Päivämäärä") -> dict:
    """Add a calculated calendar table (CALENDAR over MIN..MAX of date_column,
    e.g. 'Tilaukset[Tilauspäivämäärä]'), marked as date table, with
    Vuosi/Kuukausi/Kuukauden nimi/Neljännes/Vuosineljännes columns. Then relate it with add_relationship."""
    return pbip_gen.add_date_table(pbip_path, date_column, table_name)


@mcp.tool()
def get_pbip_summary(pbip_path: str) -> dict:
    """Tables, columns, measures, relationships and CSV sources of a project."""
    return pbip_validate.get_pbip_summary(pbip_path)


@mcp.tool()
def validate_pbip(pbip_path: str) -> dict:
    """Structural validation of a project (required files, JSON, table refs,
    relationship columns, duplicate lineage tags). Empty issues = valid."""
    return pbip_validate.validate_pbip(pbip_path)


# --------------------------------------------------------------------------
# report pages and visuals
# --------------------------------------------------------------------------

@mcp.tool()
def add_page(pbip_path: str, display_name: str, width: int = 1280,
             height: int = 720) -> dict:
    """Add a report page to a project. Returns the page_id for add_visual."""
    return pbip_report.add_page(pbip_path, display_name, width, height)


@mcp.tool()
def add_visual(pbip_path: str, page: str, visual_type: str,
               fields: dict | None = None, x: int = 0, y: int = 0,
               width: int = 300, height: int = 200, name: str = "",
               title: bool = False, legend: str = "",
               options: dict | None = None) -> dict:
    """Add a visual to a page. visual_type: card, slicer, donutChart, pieChart,
    filledMap, map, barChart / columnChart (stacked; "stackedBarChart" is
    accepted as an alias), clusteredBarChart, clusteredColumnChart, textbox,
    table, matrix.
    fields maps roles to fields, e.g. {"Y": "Tilaukset[Myynnin arvo]",
    "Category": "Kunnat[Kommun]", "Series": "Tilaukset[Tuoteryhmä]"}.
    Roles: card/slicer=Values; donut/pie=Category+Y; bar/column charts=
    Category+Series+Y; filledMap/map=Category(+Y/Size); textbox: options
    {"text": "..."}. x/y/width/height are pixels on a 1280x720 page.
    legend: "Top"|"Bottom"|"Left"|"Right". title: show header. options: extra
    PBIR objects merged into the visual."""
    return pbip_report.add_visual(pbip_path, page, visual_type, fields,
                                  x, y, width, height, name, title, legend, options)


@mcp.tool()
def list_report(pbip_path: str) -> dict:
    """Pages and visuals of a project (name, type, position, fields)."""
    return pbip_report.list_report(pbip_path)


@mcp.tool()
def remove_visual(pbip_path: str, page: str, name: str) -> dict:
    """Delete a visual from a page by name."""
    return pbip_report.remove_visual(pbip_path, page, name)


@mcp.tool()
def remove_page(pbip_path: str, page: str) -> dict:
    """Delete a whole page (id or display name). Cannot remove the last page."""
    return pbip_report.remove_page(pbip_path, page)


# --------------------------------------------------------------------------
# entry points
# --------------------------------------------------------------------------

def main() -> None:
    mcp.run(transport="stdio")


def main_http() -> None:
    mcp.settings.host = os.environ.get("FASTMCP_HOST", "127.0.0.1")
    mcp.settings.port = int(os.environ.get("FASTMCP_PORT", "8003"))
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
