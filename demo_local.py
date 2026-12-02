"""End-to-end demo: build a small star schema as a .pbip project.

Runs against the FastMCP app in-process (no HTTP), calls every tool the way
a client would, and validates the result.

    uv run demo_local.py            # rebuild demo data + project
    uv run demo_local.py --keep     # refuse to overwrite an existing project

Paths are configurable via env vars (defaults are relative to this file):
    DEMO_DATA_DIR      demo source CSVs        (default: ./demo-data)
    DEMO_EXPORT_DIR    generated .pbip project  (default: ./exports)

Outputs:
    <DEMO_DATA_DIR>/*.csv                        demo source data
    <DEMO_EXPORT_DIR>/CourseDemo/CourseDemo.pbip open this in Power BI Desktop
"""

import asyncio
import os
import sys
from pathlib import Path

from fastmcp import Client

from powerbi_mcp import mcp

HERE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DEMO_DATA_DIR", HERE / "demo-data")).resolve()
EXPORT_DIR = Path(os.environ.get("DEMO_EXPORT_DIR", HERE / "exports")).resolve()

# Let the demo run against the default sandbox (which allows the current
# working directory) without weakening an explicitly configured one.
os.environ.setdefault("MCP_POWERBI_ALLOWED_READ_ROOTS", f"{DATA_DIR};{EXPORT_DIR}")
os.environ.setdefault("MCP_POWERBI_ALLOWED_WRITE_ROOTS", str(EXPORT_DIR))

SALES_CSV = """Date,ProductId,StoreId,Quantity,NetAmount
2026-01-03,1,1,2,499.90
2026-01-03,2,2,1,149.00
2026-01-04,1,2,1,249.95
2026-01-04,3,1,5,1249.50
2026-01-05,2,1,3,447.00
2026-01-05,3,2,2,499.80
2026-01-06,1,2,4,999.80
2026-01-06,2,1,1,149.00
2026-01-07,3,2,6,1499.40
2026-01-07,1,1,2,499.90
"""

PRODUCTS_CSV = """ProductId,Product Name,Category,Unit Price
1,Ultrabook 14,Laptops,249.95
2,Wireless Mouse,Accessories,149.00
3,4K Monitor 27,Monitors,249.90
"""

STORES_CSV = """StoreId,Store Name,City,Country
1,Forum Electronics,Helsinki,Finland
2,Nordic Tech Oulu,Oulu,Finland
"""


def write_demo_csvs() -> dict[str, str]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, content in (("sales", SALES_CSV), ("products", PRODUCTS_CSV),
                          ("stores", STORES_CSV)):
        p = DATA_DIR / f"{name}.csv"
        p.write_text(content, encoding="utf-8", newline="\n")
        out[name] = str(p)
    return out


async def main() -> None:
    keep = "--keep" in sys.argv
    csvs = write_demo_csvs()

    async with Client(mcp) as client:
        # clean slate
        proj = EXPORT_DIR / "CourseDemo"
        if proj.exists():
            if keep:
                print(f"project exists, keeping it: {proj}")
                return
            import shutil
            shutil.rmtree(proj)

        r = await client.call_tool("create_pbip_project", {
            "name": "CourseDemo", "parent_dir": str(EXPORT_DIR)})
        print(r.data)

        for table, csv in (("Sales", csvs["sales"]),
                           ("Products", csvs["products"]),
                           ("Stores", csvs["stores"])):
            r = await client.call_tool("add_csv_table", {
                "pbip_path": str(proj / "CourseDemo.pbip"),
                "table_name": table, "csv_path": csv})
            print(f"table {table}:", r.data)

        for args in (
            {"table_name": "Sales", "measure_name": "Total Revenue",
             "dax": "SUM(Sales[NetAmount])", "format_string": '"$"#,##0.00'},
            {"table_name": "Sales", "measure_name": "Units Sold",
             "dax": "SUM(Sales[Quantity])", "format_string": "#,##0"},
            {"table_name": "Sales", "measure_name": "Average Price",
             "dax": "DIVIDE([Total Revenue], [Units Sold])",
             "format_string": '"$"0.00'},
            {"table_name": "Products", "measure_name": "Product Count",
             "dax": "DISTINCTCOUNT(Products[ProductId])", "format_string": "#,##0"},
        ):
            args["pbip_path"] = str(proj / "CourseDemo.pbip")
            r = await client.call_tool("add_measure", args)
            print("measure:", r.data)

        for args in (
            {"from_column": "Sales[ProductId]", "to_column": "Products[ProductId]"},
            {"from_column": "Sales[StoreId]", "to_column": "Stores[StoreId]"},
        ):
            args["pbip_path"] = str(proj / "CourseDemo.pbip")
            r = await client.call_tool("add_relationship", args)
            print("relationship:", r.data)

        summary = await client.call_tool("get_pbip_summary", {
            "pbip_path": str(proj / "CourseDemo.pbip")})
        print("\n=== SUMMARY ===")
        print(summary.data if summary.data else summary.content)

        validation = await client.call_tool("validate_pbip", {
            "pbip_path": str(proj / "CourseDemo.pbip")})
        print("\n=== VALIDATION ===")
        print(validation.data if validation.data else validation.content)

        print(f"\nOpen in Power BI Desktop: {proj}\\CourseDemo.pbip")
        print("Then: Home > Refresh to load the CSV data, and build visuals.")


if __name__ == "__main__":
    asyncio.run(main())
