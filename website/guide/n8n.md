# Use gleanly in n8n

[n8n](https://n8n.io) workflows can call gleanly's HTTP API with the built-in
**HTTP Request** node: web pages, PDFs and search results come back as clean Markdown,
each with its quality score and AI-use verdict, so a workflow can keep only what it may
use. Everything runs on your machine; no paid scraping or search service is needed.

## 1. Run gleanly next to n8n

Add gleanly (and SearXNG, for web search without an API key) to the same Docker Compose
setup as n8n, as shown in [Run it with Docker](server.md#with-web-search-docker-compose).
n8n then reaches gleanly at `http://gleanly:8787`.

## 2. Add the API key as an n8n credential

In n8n: **Credentials → Add credential → Header Auth**, named `gleanly API key`, with

- Name: `Authorization`
- Value: `Bearer <your GLEANLY_API_KEY>`

## 3. Import the example workflow

Download
[gleanly-search-to-markdown.json](https://github.com/JordanManoj/gleanly/blob/main/examples/n8n/gleanly-search-to-markdown.json)
and import it in n8n (**Workflows → Import from file**). Open the **gleanly search** node
once and pick the `gleanly API key` credential.

What it does:

1. **Search settings**: the question, how many results, and the lowest quality score
   to keep.
2. **gleanly search**: `POST /v1/search`; gleanly finds the pages and loads every one.
3. **One item per result**: one n8n item per page.
4. **Keep usable pages**: drops pages that could not be loaded, pages whose AI-use
   verdict is `disallowed`, and pages below the quality score you set.
5. **Clean Markdown**: title, URL, quality score, AI-use verdict with its evidence, and
   the page as Markdown, ready for an AI node, a vector store or a file.

Run with the question "how do tide pools form", it returned five pages (Wikipedia, Ocean
Conservancy, a university marine institute, ...) with quality scores between 0.96 and
0.98; raising the lowest score to 0.97 kept three of them.

## Other calls

Use the same HTTP Request node (method POST, the credential above, a JSON body):

| URL | Body | Returns |
| --- | --- | --- |
| `http://gleanly:8787/v1/load` | `{"source": "https://example.com/article"}` | One page or PDF as Markdown with quality and AI-use verdict |
| `http://gleanly:8787/v1/map` | `{"url": "https://docs.example.com"}` | A site's page URLs |
| `http://gleanly:8787/v1/crawl` | `{"url": "https://docs.example.com/guide/", "limit": 20}` | A job id; `GET /v1/crawl/<id>` until `status` is `completed` |
| `http://gleanly:8787/tavily/search` | `{"query": "...", "max_results": 5}` | Results in Tavily's format |

The full list of endpoints and options is in [Run as a server](server.md).
