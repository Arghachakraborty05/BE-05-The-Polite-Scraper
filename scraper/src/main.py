"""BE-05 / The polite scraper — Stage 2: discover three catalogue pages."""

import time
from pathlib import Path
from urllib.parse import urljoin
from bs4 import BeautifulSoup
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "cache"
PAGE_1_URL = "https://books.toscrape.com/catalogue/page-1.html"
MAX_CATALOGUE_PAGES = 3
POLITE_DELAY_SECONDS = 0.75
TIMEOUT_SECONDS = 10
USER_AGENT = (
    "FlyRankInternshipA9/1.0 "
    "(+https://github.com/Arghachakraborty05/BE-05-The-Polite-Scraper)"
)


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


def discover_catalogue_pages(max_pages: int = MAX_CATALOGUE_PAGES) -> tuple[int, int, list[str]]:
    current_url: str | None = PAGE_1_URL
    catalogue_pages = 0
    discovered_urls: list[str] = []

    for page_num in range(1, max_pages + 1):
        if not current_url:
            break
        cache_file = CACHE_DIR / f"catalogue-page-{page_num}.html"
        html_bytes, _ = fetch_cached(current_url, cache_file)
        catalogue_pages += 1

        page_books, next_url = parse_catalogue_page(html_bytes, current_url)
        discovered_urls.extend(page_books)
        current_url = next_url

    unique_urls = list(dict.fromkeys(discovered_urls))
    return catalogue_pages, len(discovered_urls), unique_urls


def main() -> None:
    catalogue_pages, discovered, unique_urls = discover_catalogue_pages(
        MAX_CATALOGUE_PAGES
    )
    print(
        f"catalogue_pages={catalogue_pages} "
        f"discovered={discovered} "
        f"unique_urls={len(unique_urls)}"
    )


if __name__ == "__main__":
    main()