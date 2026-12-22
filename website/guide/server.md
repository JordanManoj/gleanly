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
