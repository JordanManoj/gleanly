# Dependencies and licenses

The project is Apache-2.0. Only permissively licensed dependencies are allowed in the core;
no GPL/AGPL. Check the license **before** adding a dependency and record it here.

## Core (`pip install gleanly`)

| Package | License | Why |
| --- | --- | --- |
| [httpx](https://github.com/encode/httpx) | BSD-3-Clause | Async/sync HTTP client (rung 1, robots.txt, TDMRep) |
| [pydantic](https://github.com/pydantic/pydantic) | MIT | Typed public output models |
| [lxml](https://github.com/lxml/lxml) | BSD-3-Clause | HTML parsing, XPath provenance |
| [protego](https://github.com/scrapy/protego) | BSD-3-Clause | RFC 9309 robots.txt parsing |

Transitive: anyio (MIT), httpcore (BSD-3-Clause), h11 (MIT), idna (BSD-3-Clause),
pydantic-core (MIT), annotated-types (MIT), typing-inspection (MIT),
typing-extensions (PSF-2.0), **certifi (MPL-2.0)**.

> certifi is MPL-2.0, a weak, file-level copyleft. We use it unmodified as a separate
> package (via httpx), which is compatible with distributing this project under Apache-2.0.

## Optional extras

| Extra | Package | License |
| --- | --- | --- |
| `browser` | [playwright](https://github.com/microsoft/playwright-python) | Apache-2.0 |
| `browser` | greenlet (transitive) | MIT / PSF-2.0 |
| `pdf`, `ocr` | [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) | BSD-3-Clause / Apache-2.0 (bundles PDFium: BSD-3-Clause) |
| `ocr` | [Pillow](https://github.com/python-pillow/Pillow) | MIT-CMU |
| `ocr` | [glyphly](https://github.com/JordanManoj/glyphly) | Apache-2.0 (models: PaddleOCR, Apache-2.0) |
| `ocr` | numpy, onnxruntime (via glyphly) | BSD-3-Clause, MIT |
| `mcp` | [mcp](https://github.com/modelcontextprotocol/python-sdk) (official MCP Python SDK) | MIT |
| `mcp` | starlette, uvicorn, sse-starlette, click, pycparser (transitive) | BSD-3-Clause |
| `mcp` | anyio, httpx-sse, pydantic-settings, jsonschema, pyjwt, h11, attrs, referencing, rpds-py, typing-inspection (transitive) | MIT |
| `mcp` | cryptography (via pyjwt), python-multipart (transitive) | Apache-2.0 OR BSD-3-Clause, Apache-2.0 |
| `mcp` | cffi (transitive) | MIT-0 |
| `mcp` | pywin32 (Windows only, transitive) | PSF-2.0 |
| `server` | [fastapi](https://github.com/fastapi/fastapi) | MIT |
| `server` | [uvicorn](https://github.com/encode/uvicorn) | BSD-3-Clause |
| `server` | starlette, click (transitive) | BSD-3-Clause |
| `server` | annotated-doc, h11, typing-inspection (transitive) | MIT |
| `server` | opentelemetry-api (transitive, via fastapi; an interface only: sends nothing unless an OpenTelemetry SDK is set up) | Apache-2.0 |
| `server` | colorama (Windows only, via click) | BSD-3-Clause |
| `langchain` | [langchain-core](https://github.com/langchain-ai/langchain) | MIT |
| `langchain` | langsmith, langchain-protocol, pyyaml, truststore, sniffio (transitive) | MIT (sniffio: MIT OR Apache-2.0) |
| `langchain` | jsonpatch, jsonpointer, httpx2, httpcore2, websockets, zstandard, uuid-utils, xxhash (transitive) | BSD-3-Clause (xxhash: BSD-2-Clause) |
| `langchain` | tenacity, distro, requests-toolbelt (transitive) | Apache-2.0 |
| `llamaindex` | [llama-index-core](https://github.com/run-llama/llama_index), llama-index-workflows, llama-index-instrumentation | MIT |
| `llamaindex` | aiosqlite, banks, dataclasses-json, deprecated, dirtyjson, filetype, marshmallow, mypy-extensions, platformdirs, setuptools, sqlalchemy, tiktoken, tinytag, typing-inspect (transitive) | MIT |
| `llamaindex` | cloudpickle, fsspec, jinja2, joblib, markupsafe, networkx, nest-asyncio, wrapt (transitive) | BSD-3-Clause (wrapt: BSD-2-Clause) |
| `llamaindex` | nltk, aiohttp, aiosignal, frozenlist, multidict, propcache, yarl, regex (transitive) | Apache-2.0 (aiohttp: Apache-2.0 AND MIT; regex: Apache-2.0 AND CNRI-Python) |
| `llamaindex` | griffe, griffecli, griffelib (transitive) | ISC |
| `llamaindex` | aiohappyeyeballs, defusedxml (transitive) | PSF-2.0 |
| `llamaindex` | tqdm (transitive) | MPL-2.0 AND MIT; used unmodified as a separate package, like certifi below |
| `langchain` | meteorjson (transitive, via langsmith) | MPL-2.0 AND (Apache-2.0 OR MIT); used unmodified as a separate package, like certifi below |

The [Tesseract](https://github.com/tesseract-ocr/tesseract) program (Apache-2.0) is
optional: with `ocr_engine="tesseract"` (or when glyphly is missing) gleanly calls it
directly (no Python binding) and reads per-word confidences and boxes from its TSV output.
`search` and `llm` extras arrive in later phases.

## Container image (`ghcr.io/jordanmanoj/gleanly`)

The image installs gleanly with the `server`, `pdf` and `ocr` extras (versions from
`uv.lock`, listed above) on the official `python:3.12-slim` image (Debian packages under
their own licenses, Python under PSF-2.0), plus glyphly's base OCR models (PaddleOCR,
Apache-2.0) and glyphly's own script identifier (Apache-2.0). No other software is added.

`compose.yaml` also starts the official [SearXNG](https://github.com/searxng/searxng)
image as a **separate service** that gleanly calls over HTTP. SearXNG is AGPL-3.0; it is
neither part of gleanly nor of gleanly's image: gleanly only calls it over HTTP and
includes none of its code, and it runs unmodified (its settings file only turns on the
JSON output). Anyone who offers that SearXNG to other people over a network should read
its license.

The n8n examples in `examples/n8n/` use other programs as separate services, chosen and
run by the user, none of them part of gleanly: n8n (Sustainable Use License),
Qdrant (Apache-2.0), Ollama (MIT) with the nomic-embed-text model (Apache-2.0).

## Development only (not shipped)

| Package | License |
| --- | --- |
| pytest | MIT |
| pytest-asyncio | Apache-2.0 |
| respx | BSD-3-Clause |
| ruff | MIT |
| pyright | MIT |

## Benchmark only (`uv sync --group bench`, not shipped)

Baseline extractors we compare against in `bench/`. They are never imported by the
`gleanly` package.

| Package | License |
| --- | --- |
| trafilatura | Apache-2.0 |
| readability-lxml | Apache-2.0 |

Transitive: courlan, htmldate, tzdata (Apache-2.0); justext (BSD-2-Clause); dateparser,
lxml-html-clean, python-dateutil, cssselect (BSD); charset-normalizer, urllib3, pytz,
tzlocal (MIT); regex (Apache-2.0 AND CNRI-Python); **chardet (LGPL-2.1+)**.

> chardet is LGPL and arrives via readability-lxml. That is acceptable only because the
> `bench` group is a local development tool that is never distributed with gleanly. Do not
> add readability-lxml (or chardet) to the core or to any extra.

Benchmark data: the Zyte/Scrapinghub article-extraction-benchmark (MIT annotations). The
pages themselves are third-party content: downloaded into `bench/data/` on demand and
never committed.

Also the Web Content Extraction Benchmark (chatnoir-eu/web-content-extraction-benchmark;
code Apache-2.0, no separate data license stated): downloaded into `bench/data/wceb/` for
local evaluation only, never committed or redistributed.

Search benchmark data: SimpleQA (openai/simple-evals, MIT): questions and answers
downloaded into `bench/data/search/` on first use, with every engine's cached answers;
never committed.

## Website only (`uv sync --group docs`, not shipped)

Builds the project website from `website/` (`mkdocs build`). Never imported by the
`gleanly` package and not part of any install.

| Package | License |
| --- | --- |
| mkdocs | BSD-2-Clause |
| mkdocs-material, mkdocs-material-extensions | MIT |

Transitive: babel, markdown, python-dateutil, jinja2 (BSD); backrefs, mergedeep,
mkdocs-get-deps, paginate, pymdown-extensions, pyyaml-env-tag (MIT); ghp-import, watchdog,
tzdata (Apache-2.0); **pathspec (MPL-2.0)**, used unmodified as a build tool only, like
certifi in the core.

Landing pages (`web/`): Tailwind CSS 4 (`@tailwindcss/cli`, `tailwindcss`, MIT) compiles
`web/src/site.css` into the committed `web/assets/site.css` (`cd web && npm run build`).
Build tool only, never shipped or loaded by visitors. Its npm dependencies are MIT, ISC,
0BSD, BSD-3-Clause, Apache-2.0 and BlueOak-1.0.0, plus **lightningcss (MPL-2.0)**, used
unmodified as a build tool. The pages' own CSS and JavaScript are written for this project.

Last checked: 2026-12-17 (landing pages); 2026-12-16 (website group); 2026-11-20 (the rest).
