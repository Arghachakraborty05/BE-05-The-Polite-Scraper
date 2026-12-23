"""Entry point for BE-05 / Assignment A9: The polite scraper."""

from pathlib import Path


def main() -> None:
    scraper_root = Path(__file__).resolve().parent.parent
    print(f"Polite scraper initialized at: {scraper_root}")


if __name__ == "__main__":
    main()