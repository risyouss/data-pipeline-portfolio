import json
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

BASE_URL = "https://www.amazon.com"
START_URL = "https://www.amazon.com/s?k=fitness+trackers"
RAW_DIR = Path("data/raw/amazon_snapshots")


def create_driver() -> webdriver.Chrome:
    options = Options()
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--window-size=1366,768")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    service = Service(ChromeDriverManager().install())
    return webdriver.Chrome(service=service, options=options)


def parse_product_card(card: BeautifulSoup, scraped_at: str) -> dict | None:
    parent_result = card.find_parent("div", attrs={"data-asin": True})
    asin = parent_result["data-asin"].strip() if parent_result else ""
    if not asin:
        return None

    title_el = card.select_one("h2 span")
    title = title_el.get_text(strip=True) if title_el else None

    # Handle both <h2><a> and <a><h2> layouts, or fallback to canonical ASIN URL
    link_el = card.select_one('a[href*="/dp/"]')
    product_url = f"https://amazon.com{asin}"
    if link_el and link_el.has_attr("href"):
        clean_href = link_el["href"].split("?")[0]
        product_url = urljoin(BASE_URL, clean_href)

    price_el = card.select_one("span.a-price span.a-offscreen")
    price_local = None
    if price_el:
        raw_price = re.sub(r"[^\d.]", "", price_el.get_text(strip=True))
        price_local = float(raw_price) if raw_price else None

    rating_el = card.select_one("span.a-icon-alt")
    rating = None
    if rating_el:
        match = re.search(r"([\d.]+)\s+out of 5", rating_el.get_text(strip=True))
        rating = float(match.group(1)) if match else None

    bought_el = card.find(string=re.compile(r"bought in past month", re.I))
    bought_past_month = bought_el.strip() if bought_el else None

    # Check only Amazon's dedicated sponsored label element inside the card
    is_sponsored = bool(card.select_one(".puis-sponsored-label-text, span.a-color-secondary:-soup-contains('Sponsored')"))

    return {
        "asin": asin,
        "title": title,
        "price_local": price_local,
        "rating": rating,
        "bought_past_month": bought_past_month,
        "is_sponsored": is_sponsored,
        "product_url": product_url,
        "scraped_at": scraped_at,
    }



def crawl_search_results(max_pages: int = 3) -> None:
    scraped_at = datetime.now(timezone.utc).isoformat()
    run_date = scraped_at[:10]
    output_dir = RAW_DIR / f"ingest_date={run_date}"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / "fitness_trackers.ndjson"

    driver = create_driver()
    current_url = START_URL
    total_saved = 0

    try:
        with open(output_file, "w", encoding="utf-8") as f:
            for page in range(1, max_pages + 1):
                driver.get(current_url)
                WebDriverWait(driver, 15).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, 'div[data-cy="asin-faceout-container"]'))
                )

                soup = BeautifulSoup(driver.page_source, "lxml")
                cards = soup.select('div[data-cy="asin-faceout-container"]')

                page_count = 0
                for card in cards:
                    record = parse_product_card(card, scraped_at)
                    if record and record["title"]:
                        f.write(json.dumps(record, ensure_ascii=False) + "\n")
                        page_count += 1
                        total_saved += 1

                print(f"Page {page}: extracted {page_count} products")

                next_link = soup.select_one("a.s-pagination-next")
                if not next_link or not next_link.has_attr("href"):
                    break
                current_url = urljoin(BASE_URL, next_link["href"])
                time.sleep(random.uniform(2.5, 4.5))
    finally:
        driver.quit()

    print(f"Done! Saved {total_saved} records -> {output_file}")


if __name__ == "__main__":
    crawl_search_results(max_pages=3)
