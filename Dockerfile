# gleanly as a container: the HTTP API (`gleanly serve`) with PDF and OCR support.
#
#   docker run -p 127.0.0.1:8787:8787 -e GLEANLY_API_KEY=change-me ghcr.io/jordanmanoj/gleanly
#
# Inside a container the server listens on all interfaces, so it needs GLEANLY_API_KEY
# (callers send it as "Authorization: Bearer <key>"); without one it refuses to start.
# compose.yaml adds a SearXNG instance for keyless web search.

# ---- build: the wheel plus the locked dependency versions
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv
WORKDIR /src
COPY pyproject.toml uv.lock README.md LICENSE NOTICE ./
COPY src ./src
RUN uv export --frozen --no-dev --no-hashes --no-emit-project \
        --extra server --extra pdf --extra ocr -o /requirements.txt \
    && uv build --wheel --out-dir /dist

# ---- runtime
FROM python:3.12-slim
LABEL org.opencontainers.image.title="gleanly" \
      org.opencontainers.image.description="Web pages, PDFs and scans to clean Markdown for AI, with trust score, AI-use verdict and provenance. HTTP API, Firecrawl- and Tavily-compatible." \
      org.opencontainers.image.source="https://github.com/JordanManoj/gleanly" \
      org.opencontainers.image.licenses="Apache-2.0"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GLYPHLY_HOME=/data/models

COPY --from=build /requirements.txt /dist/ /tmp/pkg/
RUN pip install --no-cache-dir -r /tmp/pkg/requirements.txt \
    && pip install --no-cache-dir --no-deps /tmp/pkg/*.whl \
    && rm -rf /tmp/pkg \
    && useradd --create-home --uid 10001 gleanly \
    && mkdir -p /data/models /data/files \
    && chown -R gleanly:gleanly /data

USER gleanly
# The base OCR models ship in the image; models for other scripts download on first use
# into /data/models (mount a volume there to keep them).
RUN glyphly download

EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health', timeout=4)"]
ENTRYPOINT ["gleanly"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8787"]
