"""BE-05 / The polite scraper — Stage 4: validate normalized records."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from pydantic import BaseModel, ConfigDict, Field, field_validator
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "cache"
BOOKS_CACHE_DIR = CACHE_DIR / "books"
OUTPUT_DIR = BASE_DIR / "output"
BOOKS_OUTPUT_PATH = OUTPUT_DIR / "books.json"
ERRORS_OUTPUT_PATH = OUTPUT_DIR / "errors.json"

PAGE_1_URL = "https://books.toscrape.com/catalogue/page-1.html"
MAX_CATALOGUE_PAGES = 3
POLITE_DELAY_SECONDS = 0.75
TIMEOUT_SECONDS = 10
USER_AGENT = (
    "FlyRankInternshipA9/1.0 "
    "(+https://github.com/Arghachakraborty05/BE-05-The-Polite-Scraper)"
)

RATING_WORDS = {"One", "Two", "Three", "Four", "Five"}


class BookRecord(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1)
    product_url: str = Field(min_length=1)
    price_text: str = Field(min_length=1)
    price_gbp: float = Field(gt=0)
    availability_text: str = Field(min_length=1)
    rating_text: str = Field(min_length=1)
    description: str | None = None
    source_page: str = Field(min_length=1)
    fetched_at: str = Field(min_length=1)

    @field_validator("product_url", "source_page")
    @classmethod
    def must_be_https_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError(f"URL must start with https://: {value}")
        return value


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cache_meta_path(cache_path: Path) -> Path:
    return cache_path.with_name(f"{cache_path.name}.meta.json")


def read_cached_fetched_at(cache_path: Path) -> str:
    meta_path = cache_meta_path(cache_path)
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            fetched_at = meta.get("fetched_at")
            if isinstance(fetched_at, str) and fetched_at.strip():
                return fetched_at.strip()
        except (OSError, json.JSONDecodeError):
            pass

    if cache_path.exists():
        mtime_utc = datetime.fromtimestamp(
            cache_path.stat().st_mtime, tz=timezone.utc
        )
        return mtime_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    return utc_now_iso()


def fetch_cached(url: str, cache_path: Path, delay_seconds: float = POLITE_DELAY_SECONDS) -> tuple[bytes, str, bool]:
    if cache_path.exists():
        data = cache_path.read_bytes()
        fetched_at = read_cached_fetched_at(cache_path)
        print(f"CACHE HIT size={len(data)} file={cache_path.name}")
        return data, fetched_at, False

    headers = {"User-Agent": USER_AGENT}
    response = requests.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to fetch {url}: HTTP {response.status_code}")


    fetched_at = utc_now_iso()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    data = response.content
    cache_path.write_bytes(data)
    cache_meta_path(cache_path).write_text(
        json.dumps({"url": url, "fetched_at": fetched_at}, indent=2),
        encoding="utf-8",
    )
    print(f"FETCH size={len(data)} file={cache_path.name}")

    if delay_seconds > 0:
        time.sleep(delay_seconds)
    return data, fetched_at, True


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
        html_bytes, _, _ = fetch_cached(current_url, cache_file)
        catalogue_pages += 1

        page_books, next_url = parse_catalogue_page(html_bytes, current_url)
        for book_url in page_books:
            discovered.append((book_url, current_url))
        current_url = next_url

    source_by_url: dict[str, str] = {}
    unique_entries: list[tuple[str, str]] = []
    for book_url, source_page in discovered:
        if book_url not in source_by_url:
            source_by_url[book_url] = source_page
            unique_entries.append((book_url, source_page))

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
        html_bytes, fetched_at, _ = fetch_cached(book_url, cache_file)
        records.append(parse_book_detail(html_bytes, book_url, source_page, fetched_at))
    return records


def parse_price_gbp(price_text: str | None) -> float:
    if not price_text:
        raise ValueError("Missing price_text")
    cleaned = re.sub(r"[^\d.]", "", price_text.replace("\xa0", " ").strip())
    if not cleaned or cleaned.count(".") > 1:
        raise ValueError(f"Invalid GBP price format: {price_text!r}")
    value = float(cleaned)
    if value <= 0:
        raise ValueError(f"Non-positive GBP price: {price_text!r}")
    return value


def normalize_and_validate_records(raw_records: list[dict[str, str | None]]) -> tuple[list[dict], list[dict]]:
    deduped_by_url: dict[str, dict] = {}
    errors: list[dict] = []

    for raw in raw_records:
        url = raw.get("product_url") or ""
        try:
            candidate = dict(raw)
            candidate["price_gbp"] = parse_price_gbp(raw.get("price_text"))
            validated = BookRecord.model_validate(candidate)
            record_dict = validated.model_dump()
            deduped_by_url[record_dict["product_url"]] = record_dict
        except Exception as exc:
            errors.append(
                {
                    "product_url": url or None,
                    "reason": str(exc),
                    "raw_record": raw,
                }
            )

    books = [deduped_by_url[k] for k in sorted(deduped_by_url.keys())]
    return books, errors


def write_json_outputs(books: list[dict], errors: list[dict]) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    BOOKS_OUTPUT_PATH.write_text(
        json.dumps(books, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    ERRORS_OUTPUT_PATH.write_text(
        json.dumps(errors, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    catalogue_pages, discovered, unique_entries = discover_catalogue_pages(
        MAX_CATALOGUE_PAGES
    )
    print(
        f"catalogue_pages={catalogue_pages} "
        f"discovered={discovered} "
        f"unique_urls={len(unique_entries)}"
    )

    raw_records = extract_book_records(unique_entries)
    print(f"detail_pages={len(raw_records)}")

    books, errors = normalize_and_validate_records(raw_records)
    write_json_outputs(books, errors)
    print(f"valid_books={len(books)} invalid_records={len(errors)}")


if __name__ == "__main__":
    main()