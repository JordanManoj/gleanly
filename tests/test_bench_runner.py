from __future__ import annotations

import pytest

bench_main = pytest.importorskip("bench.__main__")


def test_list_names_every_benchmark(capsys: pytest.CaptureFixture[str]) -> None:
    assert bench_main.main(["list"]) == 0
    out = capsys.readouterr().out
    for name in ("extraction", "confidence", "ocr", "search", "firecrawl"):
        assert name in out


def test_missing_requirement_is_skipped_not_run(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(bench_main.subprocess, "call", lambda cmd: calls.append(cmd) or 0)
    monkeypatch.setattr(
        bench_main, "BENCHES", [bench_main.Bench("x", ["bench.x"], "", "a key", lambda: False)]
    )
    assert bench_main.main(["all"]) == 0
    assert calls == []


def test_failure_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench_main.subprocess, "call", lambda cmd: 1)
    monkeypatch.setattr(bench_main, "BENCHES", [bench_main.Bench("x", ["bench.x"], "")])
    assert bench_main.main(["all"]) == 1
