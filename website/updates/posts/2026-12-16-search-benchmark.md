---
date: 2026-12-16 18:00:00
slug: search-benchmark
---

# Keyless search finds the answer twice as often

gleanly's `search()` now has a benchmark, and the first improvement it found doubles how
often the answer is in the results.

<!-- more -->

**The benchmark.** 4,326 short fact questions with one indisputable answer, from
SimpleQA (MIT licence). A question counts as answered when the answer appears in one of
the top results. Choices are made on one part of the questions and the score is reported
on a held-out part.

**What it found.** Wikipedia's search, gleanly's keyless backend, needs almost every word
of a query to match. Sent a whole question, it returned few and off-target pages: the
answer was in the top 5 for only 31% of questions. Sending only the question's names and
numbers ("Nepal Tourism Board" rather than "Which date, month, and year was the Nepal
Tourism Board established?") was the best of four rewrites tried.

| 100 held-out questions | Top 1 | Top 3 | Top 5 |
| --- | --- | --- | --- |
| before | 22% | 29% | 31% |
| **now** | **46%** | **60%** | **65%** |

Arrives in the next gleanly release. Next: the same benchmark against paid search APIs,
then tuned ranking. Details: [Benchmarks](../../benchmarks.md#search).
