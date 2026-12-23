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

## Website to vector database (Qdrant)

[gleanly-website-to-qdrant.json](https://github.com/JordanManoj/gleanly/blob/main/examples/n8n/gleanly-website-to-qdrant.json)
turns a website into a searchable knowledge base for an AI chatbot, all on your machine:

1. **Site settings**: the start URL, how many pages, how deep, the lowest quality score.
2. **Start crawl** / **Wait 5 s** / **Crawl status** / **Still running?**: starts a gleanly
   crawl (robots.txt respected, at most 100 pages) and checks it every 5 seconds until it
   is done; **Crawl failed?** stops the workflow with gleanly's reason.
3. **One item per page** and **Keep usable pages**: pages whose AI-use verdict is
   `disallowed` or whose quality score is too low are left out.
4. **Qdrant: store pages**: each page is split into chunks of about 1,500 characters,
   turned into vectors by a local embedding model (Ollama, `nomic-embed-text`), and stored
   in the Qdrant collection `gleanly_site`, with the page's URL, title, quality score and
   AI-use verdict on every chunk, so answers can cite their source.

It needs two more services in the same Docker Compose setup:

```yaml
  qdrant:
    image: docker.io/qdrant/qdrant
    volumes:
      - qdrant_data:/qdrant/storage
  ollama:
    image: docker.io/ollama/ollama
    volumes:
      - ollama_data:/root/.ollama
# and under volumes:  qdrant_data:  ollama_data:
```

Then download the embedding model once with
`docker compose exec ollama ollama pull nomic-embed-text`, and add two n8n credentials:
**Qdrant API** (URL `http://qdrant:6333`, API key empty) and **Ollama** (base URL
`http://ollama:11434`). To use a hosted embedding model instead, replace the
**Embeddings (Ollama)** node; the rest stays the same.

Run on gleanly's own documentation (20 pages, depth 2), it took about a minute and a half on
a laptop: 20 pages loaded, none failed, quality scores 0.68 to 1.00, 48 chunks stored.
Asking "How do I run gleanly with Docker and SearXNG?" returned the server guide first;
"Which OCR languages does glyphly beat Tesseract in?" returned the glyphly and benchmark
pages. To chat with the result, connect n8n's **AI Agent** node with a chat model and the
Qdrant Vector Store node in "retrieve as tool" mode on the same collection.

## Scan or PDF to a Notion page

[gleanly-scan-to-notion.json](https://github.com/JordanManoj/gleanly/blob/main/examples/n8n/gleanly-scan-to-notion.json)
gives you a small web form: upload a scan, a photo of a page or a PDF, and it becomes a
new Notion page with the text, read by gleanly (OCR by glyphly for scans and photos, no
Tesseract needed).

1. **Upload a scan**: n8n's form (open the form URL shown in this node).
2. **gleanly: read the file**: sends the file to `POST /v1/load-file`.
3. **Settings**: the Notion page the new pages go under.
4. **Notion blocks**: turns the Markdown into Notion headings, paragraphs and list items,
   with a note on top: file name, words, quality score, AI-use verdict and how it was read.
5. **Notion: create page** and **Notion: add blocks**: creates the page; long documents are
   added in batches of 100 blocks, as Notion requires.

Setup in Notion: create an internal integration at
[notion.so/profile/integrations](https://www.notion.so/profile/integrations), copy its
token, and share the page that should hold the scans with the integration (page menu →
Connections). In n8n add a **Header Auth** credential named `Notion integration token` with
Name `Authorization` and Value `Bearer <token>`, and paste the page's ID (the last part of
its URL) into **Settings**.

The form is one way in: any n8n node that outputs a file (Gmail attachments, Google Drive,
Dropbox, a folder watcher) can feed the **gleanly: read the file** node instead.

Checked by sending files through the form in n8n to a stand-in for Notion's API that
enforces its limits: a photographed paragraph (read by OCR) became a page of two blocks,
and a 14-page PDF a page of 100 blocks plus two more batches (100 and 67).

## Other calls

Use the same HTTP Request node (method POST, the credential above, a JSON body):

| URL | Body | Returns |
| --- | --- | --- |
| `http://gleanly:8787/v1/load` | `{"source": "https://example.com/article"}` | One page or PDF as Markdown with quality and AI-use verdict |
| `http://gleanly:8787/v1/load-file?filename=report.pdf` | The file itself (body content type "n8n Binary File") | The file as Markdown with quality and AI-use verdict |
| `http://gleanly:8787/v1/map` | `{"url": "https://docs.example.com"}` | A site's page URLs |
| `http://gleanly:8787/v1/crawl` | `{"url": "https://docs.example.com/guide/", "limit": 20}` | A job id; `GET /v1/crawl/<id>` until `status` is `completed` |
| `http://gleanly:8787/tavily/search` | `{"query": "...", "max_results": 5}` | Results in Tavily's format |

The full list of endpoints and options is in [Run as a server](server.md).
