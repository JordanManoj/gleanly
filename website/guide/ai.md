# AI assistants and frameworks

## MCP server

gleanly runs as an [MCP](https://modelcontextprotocol.io) server, so desktop assistants,
IDEs and coding agents can call it as a tool on your machine: no API key, no per-page cost.

```bash
pip install "gleanly[mcp,pdf,ocr]"
gleanly mcp                        # web only
gleanly mcp --allow-dir ~/papers   # also lets the assistant read files in ~/papers
```

Most MCP clients take a config entry like this (with [uv](https://docs.astral.sh/uv/),
nothing to install first):

```json
{
  "mcpServers": {
    "gleanly": {
      "command": "uvx",
      "args": ["--from", "gleanly[mcp,pdf,ocr]", "gleanly", "mcp"]
    }
  }
}
```

A few clients use their own key for the same entry:

=== "VS Code (`.vscode/mcp.json`)"

    ```json
    {
      "servers": {
        "gleanly": {
          "type": "stdio",
          "command": "uvx",
          "args": ["--from", "gleanly[mcp,pdf,ocr]", "gleanly", "mcp"]
        }
      }
    }
    ```

    Or from a terminal:
    `code --add-mcp '{"name":"gleanly","type":"stdio","command":"uvx","args":["--from","gleanly[mcp,pdf,ocr]","gleanly","mcp"]}'`

=== "Zed (`settings.json`)"

    ```json
    "context_servers": {
      "gleanly": {
        "command": "uvx",
        "args": ["--from", "gleanly[mcp,pdf,ocr]", "gleanly", "mcp"],
        "env": {}
      }
    }
    ```

To let the assistant read local files, add `"--allow-dir", "/path/to/folder"` after
`"mcp"` in `args`. gleanly is also listed in the official
[MCP Registry](https://registry.modelcontextprotocol.io) as `io.github.JordanManoj/gleanly`.

| Tool | What the assistant gets |
| --- | --- |
| `load` | one URL or allowed file as Markdown, with quality score and AI-use verdict; scans and photos are read with OCR (glyphly) |
| `crawl` | a site section, up to 100 pages |
| `map_site` | a site's page URLs, without content |
| `search` | web search results, each loaded and scored |

All four are read-only. robots.txt is always respected, local files are only readable
inside `--allow-dir` folders, and answers are size-capped.

## Agent skill

```bash
gleanly skill ~/.agents/skills     # writes ~/.agents/skills/gleanly/SKILL.md
```

The skill tells a coding or research agent when to use gleanly, how to read the trust
score and AI-use verdict, and what to do when a site refuses.

## LangChain

```bash
pip install "gleanly[langchain,pdf,ocr]"
```

```python
from gleanly.integrations.langchain import GleanlyCrawlLoader, GleanlyLoader

docs = GleanlyLoader(["https://example.com/article", "report.pdf"]).load()
docs = GleanlyCrawlLoader("https://docs.example.com/guide/", limit=30).load()
docs = GleanlyLoader(url, mode="blocks", min_quality=0.6, skip_disallowed=True).load()
```

## LlamaIndex

```bash
pip install "gleanly[llamaindex,pdf,ocr]"
```

```python
from gleanly.integrations.llamaindex import GleanlyReader

reader = GleanlyReader(min_quality=0.6, skip_disallowed=True)
docs = reader.load_data(["https://example.com/article", "report.pdf"])
docs = reader.crawl_data("https://docs.example.com/guide/", limit=30)
```

Both carry flat metadata a vector store can filter on: `source`, `title`, `language`,
`quality_score`, `ai_use`, `license`. `mode="blocks"` gives one document per heading,
paragraph, table or list with its source location. In LlamaIndex the trust signals are
kept out of the text that is embedded or sent to the model.
