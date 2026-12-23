# The Polite Scraper - BE-05

## Target classification

- **Target site:** `https://books.toscrape.com/`
- **Purpose:** Public scraping sandbox built specifically for practice scraping exercises.
- **Scope:** First 3 catalogue pages only (60 book detail pages maximum).
- **Data collected:** Title (`title`), canonical product URL (`product_url`), raw/normalized price (`price_text`, later normalized to `price_gbp` in Stage 4), availability (`availability_text`), rating (`rating_text`), description (`description`, `null` when missing), source catalogue page (`source_page`), and UTC fetch timestamp (`fetched_at`).
- **Appropriateness:** It is a dedicated sandbox designed for scraping practice, so collecting a small 3-page sample is appropriate. Confirmed on `toscrape.com`.
- **robots.txt check:** `HTTP/1.1 404 Not Found` — no robots file found (checked once on 2026-12-23).

```powershell
curl.exe -i -s https://books.toscrape.com/robots.txt | Select-Object -First 15
```

```Plaintext
HTTP/1.1 404 Not Found
Date: Wed, 23 Dec 2026 07:47:19 GMT
Content-Type: text/html
Content-Length: 153
Connection: keep-alive
Strict-Transport-Security: max-age=0; includeSubDomains; preload

<html>
<head><title>404 Not Found</title></head>
<body>
<center><h1>404 Not Found</h1></center>
<hr><center>nginx/1.21.6</center>
</body>
</html>
```

I will not reuse this code on another site without checking its rules and terms first.