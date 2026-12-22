---
name: data-scrape
description: Scrape a site with no API: sitemaps, JSON-LD, HLS
---

# Data scraping

## Sources, easiest first

1. `robots.txt` and `/sitemap.xml` (and the sitemap index): often the whole
   catalog with lastmod.
2. JSON-LD blocks:
   `grep -o '<script type="application/ld+json">.*</script>'`.
3. Embedded state: `window.__DATA__`, Next.js `__NEXT_DATA__`, Nuxt
   `window.__NUXT__`.
4. Network API: devtools/network, find the XHR that returns the list as
   JSON, replay it with the right headers and cookies.
5. Pagination: find the parameter (`page`, `cursor`, `after`) and loop
   until the cursor is empty; never guess the end.
6. Media: HLS playlists (`*.m3u8`) list segment URLs; merge with
   `ffmpeg -i playlist.m3u8 -c copy out.mp4`.

## Rules

- Cache raw responses on disk before parsing; change parsers without
  refetching.
- Throttle (0.5-2 s), retry 429 on Retry-After.
- Write JSONL, one record per line, and assert the count matches.

## Output

Script, JSONL file, record count.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Data from the network taints the session (fetch, web_search, web_extract,
  browser): exec calls ask for approval afterwards, even in auto.
- Done means the Output section above is filled from real command output, not
  summarised.
