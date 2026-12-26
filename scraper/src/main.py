"""BE-05 / The polite scraper — Stage 5: survive failures, report the run."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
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
RUN_REPORT_PATH = OUTPUT_DIR / "run-report.json"

PAGE_1_URL = "https://books.toscrape.com/catalogue/page-1.html"
MAX_CATALOGUE_PAGES = 3
POLITE_DELAY_SECONDS = 0.75
RETRY_DELAY_SECONDS = 1.0
MAX_RETRIES = 1
TIMEOUT_SECONDS = 10
USER_AGENT = (
    "FlyRankInternshipA9/1.0 "
    "(+https://github.com/Arghachakraborty05/BE-05-The-Polite-Scraper)"
)

RATING_WORDS = {"One", "Two", "Three", "Four", "Five"}
NO_RETRY_STATUS_CODES = {403, 404}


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


@dataclass
class RunMetrics:
    catalogue_pages: int = 0
    discovered_links: int = 0
    unique_urls: int = 0
    pages_fetched: int = 0
    cache_hits: int = 0
    retries: int = 0
    records_extracted: int = 0
    valid_records: int = 0
    invalid_records: int = 0
    failed_pages: int = 0
    fatal_errors: list[str] = field(default_factory=list)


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


def fetch_with_retry(url: str, metrics: RunMetrics, max_retries: int = MAX_RETRIES, retry_delay: float = RETRY_DELAY_SECONDS) -> bytes:
    headers = {"User-Agent": USER_AGENT}
    attempt = 0

    while True:
        try:
            response = requests.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
            status = response.status_code

            if status == 200:
                return response.content

            if status in NO_RETRY_STATUS_CODES or (400 <= status < 500):
                raise RuntimeError(f"Non-retryable HTTP {status} for {url}")

            if status >= 500 and attempt < max_retries:
                attempt += 1
                metrics.retries += 1
                print(f"RETRY status={status} attempt={attempt} url={url}")
                time.sleep(retry_delay)
                continue

            raise RuntimeError(f"HTTP {status} for {url}")

        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt < max_retries:
                attempt += 1
                metrics.retries += 1
                print(f"RETRY error={type(exc).__name__} attempt={attempt} url={url}")
                time.sleep(retry_delay)
                continue
            raise RuntimeError(f"Request failed for {url}: {exc}") from exc


def fetch_cached(url: str, cache_path: Path, metrics: RunMetrics, delay_seconds: float = POLITE_DELAY_SECONDS) -> tuple[bytes, str, bool]:
    if cache_path.exists():
        data = cache_path.read_bytes()
        fetched_at = read_cached_fetched_at(cache_path)
        metrics.cache_hits += 1
        print(f"CACHE HIT size={len(data)} file={cache_path.name}")
        return data, fetched_at, False

    data = fetch_with_retry(url, metrics)
    fetched_at = utc_now_iso()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_bytes(data)
    cache_meta_path(cache_path).write_text(
        json.dumps({"url": url, "fetched_at": fetched_at}, indent=2),
        encoding="utf-8",
    )
    metrics.pages_fetched += 1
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


def discover_catalogue_pages(metrics: RunMetrics, max_pages: int = MAX_CATALOGUE_PAGES) -> list[tuple[str, str]]:
    current_url: str | None = PAGE_1_URL
    discovered: list[tuple[str, str]] = []

    for page_num in range(1, max_pages + 1):
        if not current_url:
            break
        cache_file = CACHE_DIR / f"catalogue-page-{page_num}.html"
        html_bytes, _, _ = fetch_cached(current_url, cache_file, metrics)
        metrics.catalogue_pages += 1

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

    metrics.discovered_links = len(discovered)
    metrics.unique_urls = len(unique_entries)
    return unique_entries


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


def extract_book_records(unique_entries: list[tuple[str, str]], metrics: RunMetrics) -> tuple[list[dict[str, str | None]], list[dict]]:
    records: list[dict[str, str | None]] = []
    fetch_errors: list[dict] = []

    for book_url, source_page in unique_entries:
        cache_file = book_cache_path(book_url)
        try:
            html_bytes, fetched_at, _ = fetch_cached(book_url, cache_file, metrics)
            record = parse_book_detail(html_bytes, book_url, source_page, fetched_at)
            records.append(record)
        except Exception as exc:
            metrics.failed_pages += 1
            fetch_errors.append(
                {
                    "stage": "fetch_or_parse",
                    "product_url": book_url,
                    "source_page": source_page,
                    "reason": str(exc),
                }
            )

    metrics.records_extracted = len(records)        
    return records, fetch_errors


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


def normalize_and_validate_records(raw_records: list[dict[str, str | None]], existing_errors: list[dict], metrics: RunMetrics) -> tuple[list[dict], list[dict]]:
    deduped_by_url: dict[str, dict] = {}
    errors: list[dict] = list(existing_errors)

    for raw in raw_records:
        url = raw.get("product_url") or ""
        try:
            candidate = dict(raw)
            candidate["price_gbp"] = parse_price_gbp(raw.get("price_text"))
            validated = BookRecord.model_validate(candidate)
            record_dict = validated.model_dump()
            deduped_by_url[record_dict["product_url"]] = record_dict
        except Exception as exc:
            metrics.invalid_records += 1
            errors.append(
                {
                    "stage": "validation",
                    "product_url": url or None,
                    "reason": str(exc),
                    "raw_record": raw,
                }
            )

    books = [deduped_by_url[k] for k in sorted(deduped_by_url.keys())]
    metrics.valid_records = len(books)
    return books, errors


def write_json_atomic(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
        tmp_path.replace(path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def write_outputs(books: list[dict], errors: list[dict], report: dict) -> None:
    write_json_atomic(BOOKS_OUTPUT_PATH, books)
    write_json_atomic(ERRORS_OUTPUT_PATH, errors)
    write_json_atomic(RUN_REPORT_PATH, report)


def determine_status(metrics: RunMetrics) -> str:
    if metrics.fatal_errors:
        return "failed"
    if metrics.failed_pages > 0 or metrics.invalid_records > 0:
        return "partial"
    return "ok"


def main() -> None:
    started_dt = datetime.now(timezone.utc)
    started_at = started_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    start_monotonic = time.monotonic()

    metrics = RunMetrics()
    books: list[dict] = []
    errors: list[dict] = []

    try:
        unique_entries = discover_catalogue_pages(metrics, MAX_CATALOGUE_PAGES)
        print(
            f"catalogue_pages={metrics.catalogue_pages} "
            f"discovered={metrics.discovered_links} "
            f"unique_urls={metrics.unique_urls}"
        )

        raw_records, fetch_errors = extract_book_records(unique_entries, metrics)
        print(f"detail_pages={metrics.records_extracted}")

        books, errors = normalize_and_validate_records(
            raw_records, fetch_errors, metrics
        )
        print(
            f"valid_books={metrics.valid_records} "
            f"invalid_records={metrics.invalid_records} "
            f"failed_pages={metrics.failed_pages}"
        )
    except Exception as exc:
        metrics.fatal_errors.append(str(exc))
        errors.append({"stage": "fatal", "product_url": None, "reason": str(exc)})
        print(f"FATAL error={exc}")

    finished_dt = datetime.now(timezone.utc)
    finished_at = finished_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    duration_seconds = round(time.monotonic() - start_monotonic, 3)

    report = {
        "status": determine_status(metrics),
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_seconds": duration_seconds,
        "pages_fetched": metrics.pages_fetched,
        "cache_hits": metrics.cache_hits,
        "retries": metrics.retries,
        "records_extracted": metrics.records_extracted,
        "valid_records": metrics.valid_records,
        "invalid_records": metrics.invalid_records,
        "failed_pages": metrics.failed_pages,
    }

    write_outputs(books, errors, report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()