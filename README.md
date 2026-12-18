# E-Commerce Market Intelligence & OLAP Analytics Pipeline

An end-to-end Data Engineering and Business Intelligence pipeline that extracts competitive product listings, enforces schema quality, models an analytical Star Schema and OLAP Cube in **Polars** and **DuckDB**, and surfaces commercial insights on pricing, brand share, and Sponsored vs. Organic visibility.

---

## 1. Business Goals (What Success Looks Like)

* **Grow Revenue & Margin:** Identify high-demand, under-served price tiers and optimize product pricing against real-time competitor shifts.
* **Expand Market Share:** Benchmark organic search ranking against paid (`Sponsored`) ad density to reallocate marketing spend toward high-ROI keywords and categories.
* **Grow Customer Base:** Capture emerging product trends (e.g., Smart Rings vs. traditional fitness trackers) early using monthly sales velocity signals (`est_monthly_units`).

---

## 2. Stakeholder Needs

| Stakeholder Role | Core Needs & Questions Answered |
| :--- | :--- |
| **Category & Pricing Managers** | Need daily visibility into competitor price distributions, discount gaps, and stock/listing changes to adjust catalog pricing. |
| **Performance Marketing / Growth Team** | Need to compare `Sponsored` vs. `Organic` search ranks by brand to avoid overpaying for ads on SKUs that already rank organically on Page 1. |
| **Business Intelligence (BI) Analysts** | Need a clean, documented Star Schema (`dim_products`, `fact_search_placements`) and pre-aggregated OLAP Cube (`cube_market_visibility`) ready for Power BI or Streamlit without manual CSV cleaning. |
| **Data Scientists** | Need reproducible, schema-validated Parquet snapshots with extracted product features (`brand`, `product_category`, `rating`) to train demand and price-elasticity models. |

---

## 3. System Requirements

### 3.1 Functional Requirements (What the System Does)
1. **Automated Multi-Page Extraction (`src/ingest/fetch_data.py`):**
   * Renders dynamic e-commerce search pages via Selenium and parses DOM elements via BeautifulSoup (`lxml`).
   * Extracts `asin`, `title`, `price_local`, `rating`, `bought_past_month`, `is_sponsored`, and canonical `product_url`.
   * Writes immutable, date-partitioned raw logs in NDJSON format (`data/raw/.../ingest_date=YYYY-MM-DD/`).
2. **Data Cleaning & Feature Enrichment (`src/transform/build_warehouse.py`):**
   * Parses unstructured social-proof strings (e.g., `"10K+ bought in past month"`) into conservative lower-bound integers (`est_monthly_units`).
   * Standardizes brand names and classifies items (`Smartwatch / Tracker`, `Smart Ring`, `Pedometer`, `Accessory`, `Book`) to isolate core hardware from accessories.
3. **Dimensional Modeling & OLAP Cube Construction:**
   * Builds a Star Schema separating descriptive attributes (`dim_products`) from placement events (`fact_search_placements`).
   * Materializes a multidimensional OLAP Cube (`cube_market_visibility`) using DuckDB `GROUP BY CUBE` with `GROUPING()` flags across `brand`, `product_category`, `placement_type`, and `snapshot_date`.
4. **Reproducible Sample Mode:**
   * Automatically falls back to `data/sample_data/sample_fitness_trackers.ndjson` when local raw partitions are absent so anyone cloning the repository can execute the pipeline end-to-end.

### 3.2 Non-Functional Requirements
* **Cost Efficiency (\$0 Infrastructure):** Runs 100% locally on commodity hardware (8 GB+ RAM) using open-source vectorized engines (**Polars**, **DuckDB**, **PyArrow**) with zero paid cloud dependencies.
* **Low Latency & Performance:** Decouples browser rendering (Selenium) from HTML parsing (`BeautifulSoup` + `lxml`) and uses columnar Parquet + DuckDB OLAP execution so analytical cube queries complete in milliseconds.
* **Reliability & Idempotency:** Partitioned raw landing zones (`ingest_date=YYYY-MM-DD`) and `CREATE OR REPLACE TABLE` warehouse loads ensure re-running the pipeline never duplicates warehouse records.
* **Scalability:** Storage format (partitioned NDJSON → Parquet) and query engine (DuckDB / Polars) mirror cloud lakehouse architectures (S3 + Athena/Snowflake/BigQuery), enabling seamless migration to cloud object storage as data volume grows.
* **Security & Compliance:**
  * Excludes raw scrapes, local databases, and environment secrets via `.gitignore`.
  * Enforces randomized request delays, rate-limiting, and minimal page-depth sampling to respect target web infrastructure.

---

## 4. Architecture & Star Schema

```text
[Selenium + BeautifulSoup]
           │
           ▼  Date-Partitioned NDJSON (data/raw/ingest_date=YYYY-MM-DD/)
[Polars Transformation Layer]
           │
           ├──► dim_products.parquet
           └──► fact_search_placements.parquet
                       │
                       ▼
           [DuckDB OLAP Warehouse]
           ├──► dim_products (PK: asin)
           ├──► fact_search_placements (FK: asin, search_rank, placement_type)
           └──► cube_market_visibility (Materialized GROUP BY CUBE)
```

---

## 5. Quickstart

```powershell
# 1. Create and activate virtual environment
py -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run the Star Schema & OLAP Cube transformation (uses sample data if raw data is absent)
python src\transform\build_warehouse.py
```

### Analytical Caveats
* **Sales Velocity Proxy:** `est_monthly_units` represents the conservative lower bound parsed from public platform badges (e.g., `"10K+"` → `10000`) and should be interpreted as relative demand velocity rather than exact accounting volume.
* **Regional Currency:** Scraped prices (`price_local`) reflect the localized currency displayed at extraction time.
