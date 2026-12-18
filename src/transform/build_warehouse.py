import re
from pathlib import Path
import duckdb
import polars as pl

RAW_GLOB = "data/raw/amazon_snapshots/*/*.ndjson"
SAMPLE_FILE = "data/sample_data/sample_fitness_trackers.ndjson"
PROCESSED_DIR = Path("data/processed")
DB_PATH = PROCESSED_DIR / "market_intelligence.duckdb"

def parse_monthly_sales(val: str | None) -> int | None:
    if not val:
        return None
    match = re.search(r"([\d.]+)\s*(K)?\+", val, re.I)
    if not match:
        return None
    num = float(match.group(1))
    if match.group(2):
        num *= 1000
    return int(num)

def extract_brand(title: str) -> str:
    known_brands = [
        "Garmin", "Fitbit", "Apple", "WHOOP", "Xiaomi",
        "RingConn", "Hearkent", "Amazfit", "Samsung", "COROS",
        "Huawei", "Polar", "Suunto", "Withings", "Oura"
    ]
    for brand in known_brands:
        if re.search(rf"\b{brand}\b", title, re.I):
            return brand
    return "Generic / Unbranded"

def classify_item(title: str) -> str:
    lower = title.lower()
    if any(w in lower for w in ["band", "strap", "replacement", "charger", "cable"]):
        return "Accessory"
    if any(w in lower for w in ["log book", "journal", "notebook"]):
        return "Book"
    if "ring" in lower:
        return "Smart Ring"
    if "pedometer" in lower:
        return "Pedometer"
    return "Smartwatch / Tracker"

def run_transformation() -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    source_path = RAW_GLOB if list(Path(".").glob(RAW_GLOB)) else SAMPLE_FILE

    df = pl.read_ndjson(source_path).with_row_index("search_rank", offset=1)
    price_col = "price_local" if "price_local" in df.columns else "price_usd"

    # 1. Dimension Table: Unique Product Catalog (1 row per ASIN)
    dim_products = (
        df.group_by("asin")
        .agg([
            pl.col("title").first(),
            pl.col("product_url").drop_nulls().first(),
        ])
        .with_columns([
            pl.coalesce([
                pl.col("product_url"),
                pl.concat_str([pl.lit("https://amazon.com"), pl.col("asin")])
            ]).alias("canonical_url"),
            pl.col("title").map_elements(extract_brand, return_dtype=pl.Utf8).alias("brand"),
            pl.col("title").map_elements(classify_item, return_dtype=pl.Utf8).alias("product_category"),
        ])
        .drop("product_url")
    )

    # 2. Fact Table: Every Search Placement (Sponsored vs Organic)
    fact_placements = df.select([
        pl.col("search_rank"),
        pl.col("asin"),
        pl.when(pl.col("is_sponsored"))
          .then(pl.lit("Sponsored"))
          .otherwise(pl.lit("Organic"))
          .alias("placement_type"),
        pl.col(price_col).alias("price_local"),
        pl.col("rating"),
        pl.col("bought_past_month")
          .map_elements(parse_monthly_sales, return_dtype=pl.Int64)
          .alias("est_monthly_units"),
        pl.col("scraped_at"),
        pl.col("scraped_at").str.slice(0, 10).alias("snapshot_date"),
    ])

    dim_products.write_parquet(PROCESSED_DIR / "dim_products.parquet")
    fact_placements.write_parquet(PROCESSED_DIR / "fact_search_placements.parquet")

    # 3. Load Star Schema & Materialized OLAP Cube into DuckDB
    con = duckdb.connect(str(DB_PATH))
    con.execute("""
        CREATE OR REPLACE TABLE dim_products AS
        SELECT * FROM read_parquet('data/processed/dim_products.parquet');

        CREATE OR REPLACE TABLE fact_search_placements AS
        SELECT * FROM read_parquet('data/processed/fact_search_placements.parquet');

        CREATE OR REPLACE TABLE cube_market_visibility AS
        SELECT
            COALESCE(p.brand, 'ALL_BRANDS') AS brand,
            COALESCE(p.product_category, 'ALL_CATEGORIES') AS product_category,
            COALESCE(f.placement_type, 'ALL_PLACEMENTS') AS placement_type,
            f.snapshot_date,
            GROUPING(p.brand) AS is_brand_subtotal,
            GROUPING(p.product_category) AS is_category_subtotal,
            GROUPING(f.placement_type) AS is_placement_subtotal,
            COUNT(*) AS appearance_count,
            ROUND(AVG(f.search_rank), 1) AS avg_search_rank,
            ROUND(AVG(f.price_local), 2) AS avg_price_local,
            ROUND(AVG(f.rating), 2) AS avg_rating,
            SUM(COALESCE(f.est_monthly_units, 0)) AS total_est_monthly_units
        FROM fact_search_placements f
        JOIN dim_products p ON f.asin = p.asin
        GROUP BY
            f.snapshot_date,
            CUBE(p.brand, p.product_category, f.placement_type);
    """)

    # 4. Query OLAP Cube Roll-Up by Brand & Placement Type (excluding Accessories/Books)
    summary = pl.from_arrow(con.sql("""
        SELECT
            brand,
            placement_type,
            SUM(appearance_count) AS appearances,
            ROUND(AVG(avg_search_rank), 1) AS avg_rank,
            ROUND(AVG(avg_price_local), 2) AS avg_price_local,
            ROUND(AVG(avg_rating), 2) AS avg_rating,
            SUM(total_est_monthly_units) AS total_est_monthly_units
        FROM cube_market_visibility
        WHERE is_brand_subtotal = 0
          AND is_category_subtotal = 0
          AND is_placement_subtotal = 0
          AND product_category NOT IN ('Accessory', 'Book')
        GROUP BY 1, 2
        ORDER BY appearances DESC, avg_rank ASC;
    """).to_arrow_table())

    print("\n--- OLAP Cube Built: Brand Visibility & Sales Velocity ---")
    print(summary)
    con.close()

if __name__ == "__main__":
    run_transformation()
