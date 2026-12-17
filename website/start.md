# Get started

!!! note "Alpha"
    gleanly works and every headline number is measured, but the API may still change
    between 0.x releases. Bug reports and feedback are very welcome on
    [GitHub](https://github.com/JordanManoj/gleanly/issues).

## Install

```bash
pip install gleanly              # web pages
pip install "gleanly[pdf,ocr]"   # + PDFs, scans and images (nothing else to install)
```

| Extra | Adds |
| --- | --- |
| `pdf` | native PDFs |
| `ocr` | OCR with glyphly for scans and images (Tesseract optional) |
| `browser` | a local browser (Playwright) for JavaScript-only pages |
| `mcp` | the MCP server for AI assistants |
| `langchain`, `llamaindex` | framework loaders |

Python 3.10 or later on Windows, macOS and Linux.

## Load something

```python
from gleanly import load

doc = load("https://example.com/article")
print(doc.markdown)
print(doc.quality.score, doc.compliance.ai_use)
```

Async: `doc = await aload(url)`. For many pages, share connections and per-site rate
limits with a client:

```python
from gleanly import Client

async with Client() as client:
    docs = [await client.aload(u) for u in urls]
```

## From the command line

```bash
gleanly load https://example.com/article -o article.md
gleanly load https://example.com/article -o article.json   # the full Document
gleanly load report.pdf -o report.md
gleanly crawl https://docs.example.com/guide/ -n 50 -o guide/
gleanly map https://docs.example.com
gleanly search "tide pool animals" -n 5
```

If `gleanly` is "not recognized", pip's Scripts folder is not on your PATH: use
`python -m gleanly ...` instead.

## Next

- [Web pages](guide/web.md): what a `Document` holds, the fetch ladder, full-page mode
- [Whole sites](guide/sites.md): crawl and map
- [PDFs and scans](guide/pdf-ocr.md)
- [AI assistants and frameworks](guide/ai.md): MCP, agent skill, LangChain, LlamaIndex
