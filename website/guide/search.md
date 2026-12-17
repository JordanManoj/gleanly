# Search

```python
from gleanly import search

resp = search("tide pool animals")
for r in resp.results:
    print(r.score, r.hit.url, r.hit.engines)  # which engines found it
    print(r.document.quality.score, r.document.compliance.ai_use)
```

```bash
gleanly search "tide pool animals" -n 5 --exclude-disallowed
```

## Backends

Official APIs only, never scraped result pages:

| Backend | Needs |
| --- | --- |
| Wikipedia | nothing (default) |
| Brave Search | your `BRAVE_API_KEY` |
| SearXNG | your own instance, `SEARXNG_URL` |

Results from several engines are merged with reciprocal rank fusion. Every hit is then
loaded through `load()`, so it gets the same robots.txt checks, rate limits, trust score,
AI-use verdict and provenance as any page. Ranking combines relevance to the query, the
fused rank and the page's trust score. `exclude_disallowed=True` drops pages whose site
opts out of AI use.

Wikipedia's search needs almost every word of a query to match, so a question is sent as
its names and numbers ("Nepal Tourism Board" for "Which year was the Nepal Tourism Board
established?"). On fact questions this doubled how often the answer is in the top 5: see
[Benchmarks](../benchmarks.md#search).

## Source agreement (experimental)

`resp.agreement` lists numeric and date facts that two or more results agree on
(`corroborated`) or contradict (`conflicts`), quoting every source with its location. It
is strict on purpose and reports candidates to check, not verdicts.
