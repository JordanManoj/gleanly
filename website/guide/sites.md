# Whole sites: crawl and map

```python
from gleanly import crawl, map_site

site = crawl("https://docs.example.com/guide/", limit=50, max_depth=3)
for doc in site.documents:  # every page is a full Document
    print(doc.url, doc.quality.score, doc.compliance.ai_use)
print(site.failed)  # pages that could not be loaded, with the reason

urls = map_site("https://docs.example.com").urls  # list pages without loading them
```

```bash
gleanly crawl https://docs.example.com/guide/ -n 50 -o guide/        # one .md per page + index.jsonl
gleanly crawl https://docs.example.com/ --entire-site -o site.jsonl  # one Document per line
gleanly map https://docs.example.com --search install
```

## How a crawl moves

- Follows links and the site's sitemaps (`sitemap="include"`, `"skip"` or `"only"`).
- Stays inside the start URL's section unless `entire_site=True`;
  `include_subdomains=True` adds `blog.`-style hosts.
- `include` / `exclude` take path regexes; `limit` and `max_depth` bound the crawl.
- `aiter_crawl()` yields pages as they arrive.

## Polite by default

robots.txt is checked for every URL before it counts toward the limit, requests to one
host are spaced by the per-host delay and the site's `Crawl-delay`, and pages that fail
are listed with their reason rather than retried around a block.
