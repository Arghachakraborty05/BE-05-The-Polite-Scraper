"""BE-05 / The polite scraper — Stage 1: fetch and cache HTML."""

from pathlib import Path
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "cache"
PAGE_1_URL = "https://books.toscrape.com/catalogue/page-1.html"
USER_AGENT = (
    "FlyRankInternshipA9/1.0 "
    "(+https://github.com/Arghachakraborty05/BE-05-The-Polite-Scraper)"
)
TIMEOUT_SECONDS = 10


def fetch_cached(url: str, cache_path: Path) -> bytes:
    if cache_path.exists():
        data = cache_path.read_bytes()
        print(f"CACHE HIT size={len(data)} file={cache_path.name}")
        return data

    headers = {"User-Agent": USER_AGENT}
    response = requests.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to fetch {url}: HTTP {response.status_code}")

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    data = response.content
    cache_path.write_bytes(data)
    print(f"FETCH size={len(data)} file={cache_path.name}")
    return data


def main() -> None:
    fetch_cached(PAGE_1_URL, CACHE_DIR / "catalogue-page-1.html")


if __name__ == "__main__":
    main()