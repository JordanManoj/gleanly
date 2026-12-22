# Run gleanly as a server

`gleanly serve` puts gleanly behind a small local HTTP API, so workflow tools (n8n, Dify,
Flowise, Langflow) and programs in any language can use it. It needs no API key and has
no per-page cost: it runs on your machine.

```bash
pip install "gleanly[server,pdf,ocr]"
gleanly serve                          # http://127.0.0.1:8787
gleanly serve --allow-dir ~/papers     # also lets callers read files in ~/papers
```

The interactive API description is at <http://127.0.0.1:8787/docs> (OpenAPI at
`/openapi.json`).

## Endpoints

| Endpoint | What it does |
| --- | --- |
| `POST /v1/load` | One URL or allowed file as Markdown, with quality score, AI-use verdict + evidence (`include_blocks` adds every block's source location) |
| `POST /v1/map` | A site's page URLs (sitemaps + links), without content |
| `POST /v1/search` | Web search; every result is loaded and scored |
| `POST /v1/crawl` | Starts a crawl of a site section (at most 100 pages) and returns a job id |
| `GET /v1/crawl/{id}` | The job's status (`running`, `completed`, `failed`) and, when done, its pages |
| `GET /health` | `{"status": "ok", "version": ...}` |

```bash
curl -s localhost:8787/v1/load -H "content-type: application/json" \
  -d '{"source": "https://example.com/article"}'

curl -s localhost:8787/v1/crawl -H "content-type: application/json" \
  -d '{"url": "https://docs.example.com/guide/", "limit": 20}'
# {"id": "3f2a...", "status": "running", ...}
curl -s localhost:8787/v1/crawl/3f2a...
```

Errors come back as `{"error": name, "detail": text}`: 400 for a source the server will
not load, 403 when robots.txt disallows it, 422 when the page could not be read (the
detail says why), 429 when four crawls are already running.

## Safety

The same rules as the [MCP server](ai.md#mcp-server): robots.txt is always respected
(there is no switch to ignore it), only http(s) URLs are fetched, local files only inside
`--allow-dir` folders, and answers are size-capped. Finished crawl jobs are kept for an
hour.

The server listens on 127.0.0.1, so only programs on the same machine can reach it. To
serve other machines (a Docker network, a home server), set an API key first; the server
refuses to listen beyond this machine without one:

```bash
export GLEANLY_API_KEY="a long random string"
gleanly serve --host 0.0.0.0
curl -s http://server:8787/v1/load -H "Authorization: Bearer $GLEANLY_API_KEY" ...
```

`X-API-Key: <key>` works too. `/health` stays open for health checks.

## Use gleanly in place of Firecrawl

Tools with a Firecrawl option built in (n8n, Dify, Flowise, Langflow, LangChain's
`FireCrawlLoader`, Firecrawl's own SDKs) can use gleanly instead: start the server in
Firecrawl mode and set the tool's Firecrawl API URL to it. The API key can be any text
unless you set `GLEANLY_API_KEY`.

```bash
gleanly serve --firecrawl              # http://127.0.0.1:8787, Firecrawl's /v1 and /v2 paths
```

```python
from firecrawl import Firecrawl  # Firecrawl's own client (MIT), unchanged

fc = Firecrawl(api_key="local", api_url="http://127.0.0.1:8787")
doc = fc.scrape("https://example.com/article", formats=["markdown"])
```

In this mode the server answers Firecrawl's endpoints, in both API versions: scrape,
crawl (start, status, cancel), map and search. gleanly's own `/v1/load` API is not served
at the same time, because the paths overlap; run a second server on another port if you
need both. Every answer also carries a `gleanly` object (quality score, AI-use verdict,
evidence), which Firecrawl clients ignore.

| Firecrawl option | In gleanly |
| --- | --- |
| `formats`: `markdown`, `links` | Supported |
| `onlyMainContent`, crawl `limit` (at most 100), `maxDiscoveryDepth` / `maxDepth`, `includePaths` / `excludePaths` (regexes on the URL path), `crawlEntireDomain`, `allowSubdomains`, `sitemap`, map `search`, search `limit` (at most 20) | Supported |
| `waitFor`, `mobile`, `proxy`, `location`, `maxAge`, `blockAds`, `timeout` and other options about Firecrawl's hosted fetching | Accepted and ignored: gleanly fetches honestly from your machine, without proxies |
| Other `formats` (`html`, `rawHtml`, `screenshot`, `json`, `summary`, ...), `actions`, `includeTags` / `excludeTags`, `headers`, `webhook`, `prompt`, `allowExternalLinks`, `ignoreRobotsTxt` | Refused with a 400 that names the option, never silently ignored |

Search returns web results only (`sources` must include `web`). This is our own code,
written from Firecrawl's public API reference; it is checked with Firecrawl's Python
client.
