"""BE-05 / The polite scraper — Stage 3: extract book details."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "cache"
BOOKS_CACHE_DIR = CACHE_DIR / "books"
PAGE_1_URL = "https://books.toscrape.com/catalogue/page-1.html"
MAX_CATALOGUE_PAGES = 3
POLITE_DELAY_SECONDS = 0.75
TIMEOUT_SECONDS = 10
USER_AGENT = (
    "FlyRankInternshipA9/1.0 "
    "(+https://github.com/Arghachakraborty05/BE-05-The-Polite-Scraper)"
)

RATING_WORDS = {"One", "Two", "Three", "Four", "Five"}

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_cached(url: str, cache_path: Path, delay_seconds: float = POLITE_DELAY_SECONDS) -> tuple[bytes, bool]:
    if cache_path.exists():
        data = cache_path.read_bytes()
        print(f"CACHE HIT size={len(data)} file={cache_path.name}")
        return data, False

    headers = {"User-Agent": USER_AGENT}
    response = requests.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to fetch {url}: HTTP {response.status_code}")

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    data = response.content
    cache_path.write_bytes(data)
    print(f"FETCH size={len(data)} file={cache_path.name}")

    if delay_seconds > 0:
        time.sleep(delay_seconds)
    return data, True


def parse_catalogue_page(html_bytes: bytes, page_url: str) -> tuple[list[str], str | None]:
    soup = BeautifulSoup(html_bytes.decode("utf-8", errors="replace"), "html.parser")
    book_urls: list[str] = []

    for article in soup.select("article.product_pod"):
        link = article.select_one("h3 > a[href]")
        if link and link.get("href"):
            book_urls.append(urljoin(page_url, link["href"]))

    next_link = soup.select_one("ul.pager li.next a[href]")
    next_url = (
        urljoin(page_url, next_link["href"])
        if next_link and next_link.get("href")
        else None
    )
    return book_urls, next_url


def discover_catalogue_pages(max_pages: int = MAX_CATALOGUE_PAGES) -> tuple[int, int, list[tuple[str, str]]]:
    current_url: str | None = PAGE_1_URL
    catalogue_pages = 0
    discovered: list[tuple[str, str]] = []

    for page_num in range(1, max_pages + 1):
        if not current_url:
            break
        cache_file = CACHE_DIR / f"catalogue-page-{page_num}.html"
        html_bytes, _ = fetch_cached(current_url, cache_file)
        catalogue_pages += 1

        page_books, next_url = parse_catalogue_page(html_bytes, current_url)
        for book_url in page_books:
            discovered.append((book_url, current_url))
        current_url = next_url

    unique_urls = list(dict.fromkeys(url for url, _ in discovered))
    source_by_url: dict[str, str] = {}
    for book_url, source_page in discovered:
        source_by_url.setdefault(book_url, source_page)

    unique_entries = [(url, source_by_url[url]) for url in unique_urls]
    return catalogue_pages, len(discovered), unique_entries


def book_cache_path(book_url: str) -> Path:
    parts = [p for p in urlparse(book_url).path.split("/") if p]
    if len(parts) >= 2 and parts[-1] == "index.html":
        slug = parts[-2]
    else:
        slug = "_".join(parts) or "book"
    safe_slug = re.sub(r"[^A-Za-z0-9._-]", "_", slug)
    return BOOKS_CACHE_DIR / f"{safe_slug}.html"


def parse_book_detail(html_bytes: bytes, product_url: str, source_page: str, fetched_at: str) -> dict[str, str | None]:
    soup = BeautifulSoup(html_bytes.decode("utf-8", errors="replace"), "html.parser")
    product = soup.select_one("article.product_page")
    if product is None:
        raise ValueError(f"Missing article.product_page on {product_url}")

    title_el = product.select_one("div.product_main h1")
    title = title_el.get_text(strip=True) if title_el else None

    table_rows: dict[str, str] = {}
    for row in product.select("table.table.table-striped tr"):
        th = row.find("th")
        td = row.find("td")
        if th and td:
            table_rows[th.get_text(strip=True)] = td.get_text(" ", strip=True)

    price_text = table_rows.get("Price (excl. tax)")
    if not price_text:
        price_el = product.select_one("div.product_main p.price_color")
        price_text = price_el.get_text(strip=True) if price_el else None

    availability_text = table_rows.get("Availability")
    if not availability_text:
        avail_el = product.select_one("div.product_main p.instock.availability")
        availability_text = " ".join(avail_el.get_text().split()) if avail_el else None

    rating_text: str | None = None
    rating_el = product.select_one("div.product_main p.star-rating")
    if rating_el:
        for cls in rating_el.get("class", []):
            if cls in RATING_WORDS:
                rating_text = cls
                break

    description: str | None = None
    desc_heading = product.find(id="product_description")
    if desc_heading:
        desc_p = desc_heading.find_next_sibling("p")
        if desc_p:
            text = desc_p.get_text(" ", strip=True)
            description = text if text else None

    return {
        "title": title,
        "product_url": product_url,
        "price_text": price_text,
        "availability_text": availability_text,
        "rating_text": rating_text,
        "description": description,
        "source_page": source_page,
        "fetched_at": fetched_at,
    }


def extract_book_records(unique_entries: list[tuple[str, str]]) -> list[dict[str, str | None]]:
    records: list[dict[str, str | None]] = []
    for book_url, source_page in unique_entries:
        cache_file = book_cache_path(book_url)
        fetched_at = utc_now_iso()
        html_bytes, _ = fetch_cached(book_url, cache_file)
        records.append(parse_book_detail(html_bytes, book_url, source_page, fetched_at))
    return records


def main() -> None:
    catalogue_pages, discovered, unique_entries = discover_catalogue_pages(
        MAX_CATALOGUE_PAGES
    )
    print(
        f"catalogue_pages={catalogue_pages} "
        f"discovered={discovered} "
        f"unique_urls={len(unique_entries)}"
    )

    records = extract_book_records(unique_entries)
    if records:
        print(json.dumps(records[0], ensure_ascii=False, indent=2))
    print(f"detail_pages={len(records)}")


if __name__ == "__main__":
    main()