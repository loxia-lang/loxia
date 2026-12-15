# SPDX-License-Identifier: MIT OR Apache-2.0
"""Benchmark local de `--check`: caso determinístico, ratchet e baseline (CHK-HRD.8)."""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import pytest

from bench import check as bench_check
from tests.inprocess import run_cli
from tests.test_makefile_regen import NAO_DERIVADOS

ROOT = Path(__file__).resolve().parents[1]


def test_generate_source_is_deterministic_and_counts_functions() -> None:
    first = bench_check.generate_source()
    second = bench_check.generate_source()

    assert first == second
    functions = re.findall(r"^fn (bench_\w+)", first, re.MULTILINE)
    assert len(functions) == bench_check.DEFAULT_FUNCTIONS == 1500
    assert len(set(functions)) == len(functions)
    assert first.count("class BenchRecord") == bench_check.DEFAULT_CLASSES
    assert "Int | String" in first
    assert "List[Int]" in first
    assert "Map[String, Int]" in first
    assert "val " in first
    assert "var " in first
    assert "if " in first
    assert "else" in first

    small = bench_check.generate_source(10)
    assert small == bench_check.generate_source(10)
    assert len(re.findall(r"^fn bench_", small, re.MULTILINE)) == 10
    with pytest.raises(ValueError):
        bench_check.generate_source(0)


def test_small_generated_source_passes_strict_check(tmp_path: Path) -> None:
    path = tmp_path / "synthetic_small.lx"
    path.write_text(bench_check.generate_source(10), encoding="utf-8")

    result = run_cli("--check", str(path))

    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_ratio_and_classify_tolerance() -> None:
    assert bench_check.ratio(135.0, 100.0) == pytest.approx(1.35)
    assert bench_check.classify(1.0, 1.35) == "ok"
    assert bench_check.classify(1.35, 1.35) == "ok"
    assert bench_check.classify(1.3501, 1.35) == "REGRESSÃO"
    assert bench_check.classify(0.74, 1.35) == "mais rápido"
    assert bench_check.classify(1.5, 2.0) == "ok"

    with pytest.raises(ValueError):
        bench_check.ratio(1.0, 0.0)
    with pytest.raises(ValueError):
        bench_check.classify(1.0, 0.0)


def test_report_fails_above_tolerance(capsys: pytest.CaptureFixture[str]) -> None:
    baseline = {bench_check.CASE_NAME: 100.0}

    ok = bench_check.Measurement(bench_check.CASE_NAME, 135.0, 120.0)
    assert bench_check.print_report([ok], baseline, 1.35) == 0
    out = capsys.readouterr().out
    assert bench_check.CASE_NAME in out
    assert "1.35x" in out
    assert "ok" in out

    bad = bench_check.Measurement(bench_check.CASE_NAME, 136.0, 130.0)
    assert bench_check.print_report([bad], baseline, 1.35) == 1
    out = capsys.readouterr().out
    assert "1.36x" in out
    assert "REGRESSÃO" in out


def test_cli_update_json_and_tolerance_with_injected_runner(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = bench_check.generate_source(4)
    baseline_path = tmp_path / "check_baseline.json"
    seen: list[str] = []

    def runner(path: Path) -> float:
        seen.append(path.read_text(encoding="utf-8"))
        return 110.0

    rc = bench_check.main(
        ["--update", "--json", "--repeat", "2"],
        baseline_path=baseline_path,
        source_factory=lambda: source,
        runner=runner,
    )
    assert rc == 0
    assert seen == [source] * 3  # aquecimento + 2 amostras
    data = json.loads(baseline_path.read_text(encoding="utf-8"))
    assert data["schema"] == 1
    assert data["caso"] == bench_check.CASE_NAME
    assert data["cases"] == {bench_check.CASE_NAME: 110.0}
    update_payload = json.loads(capsys.readouterr().out)
    assert update_payload == [
        {
            "caso": bench_check.CASE_NAME,
            "mediana_ms": 110.0,
            "minimo_ms": 110.0,
            "baseline_ms": 110.0,
            "razao": 1.0,
            "tolerancia": bench_check.DEFAULT_TOLERANCE,
            "status": "baseline atualizado",
        }
    ]

    baseline_path.write_text(
        json.dumps({"schema": 1, "cases": {bench_check.CASE_NAME: 100.0}}) + "\n",
        encoding="utf-8",
    )

    def slow_runner(_path: Path) -> float:
        return 140.0

    rc = bench_check.main(
        ["--repeat", "2", "--tolerance", "1.35", "--json"],
        baseline_path=baseline_path,
        source_factory=lambda: source,
        runner=slow_runner,
    )
    assert rc == 1
    payload = json.loads(capsys.readouterr().out)[0]
    assert payload["mediana_ms"] == 140.0
    assert payload["minimo_ms"] == 140.0
    assert payload["baseline_ms"] == 100.0
    assert payload["razao"] == 1.4
    assert payload["status"] == "REGRESSÃO"

    rc = bench_check.main(
        ["--repeat", "1", "--tolerance", "1.5", "--json"],
        baseline_path=baseline_path,
        source_factory=lambda: source,
        runner=slow_runner,
    )
    assert rc == 0
    assert json.loads(capsys.readouterr().out)[0]["status"] == "ok"


def test_committed_baseline_schema() -> None:
    data = json.loads(bench_check.BASELINE_PATH.read_text(encoding="utf-8"))

    assert set(data) == {
        "schema",
        "gerado_em",
        "python",
        "plataforma",
        "caso",
        "funcoes",
        "tolerancia",
        "cases",
    }
    assert data["schema"] == 1
    assert isinstance(data["gerado_em"], str) and data["gerado_em"]
    assert isinstance(data["python"], str) and data["python"]
    assert isinstance(data["plataforma"], str) and data["plataforma"]
    assert data["caso"] == bench_check.CASE_NAME
    assert data["funcoes"] == bench_check.DEFAULT_FUNCTIONS == 1500
    assert data["tolerancia"] == bench_check.DEFAULT_TOLERANCE == 1.35
    assert set(data["cases"]) == {bench_check.CASE_NAME}
    value = data["cases"][bench_check.CASE_NAME]
    assert type(value) in (int, float)
    assert math.isfinite(value)
    assert value > 0


def test_missing_or_malformed_baseline_is_structured_and_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = bench_check.generate_source(4)

    def runner(_path: Path) -> float:
        return 100.0

    missing = tmp_path / "missing.json"
    rc = bench_check.main(
        ["--repeat", "1", "--json"],
        baseline_path=missing,
        source_factory=lambda: source,
        runner=runner,
    )
    assert rc == 1
    captured = capsys.readouterr()
    assert "sem baseline" in captured.err
    assert json.loads(captured.out) == [
        {
            "caso": bench_check.CASE_NAME,
            "mediana_ms": 100.0,
            "minimo_ms": 100.0,
            "baseline_ms": None,
            "razao": None,
            "tolerancia": bench_check.DEFAULT_TOLERANCE,
            "status": "sem baseline",
        }
    ]

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not json", encoding="utf-8")
    with pytest.raises(SystemExit, match="baseline inválido"):
        bench_check.main(
            ["--repeat", "1"],
            baseline_path=malformed,
            source_factory=lambda: source,
            runner=runner,
        )
    binary = tmp_path / "binary.json"
    binary.write_bytes(b"\xff\xfe")
    with pytest.raises(SystemExit, match="baseline inválido"):
        bench_check.main(
            ["--repeat", "1"],
            baseline_path=binary,
            source_factory=lambda: source,
            runner=runner,
        )


def test_update_records_the_requested_tolerance(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = bench_check.generate_source(4)
    baseline_path = tmp_path / "baseline.json"

    def runner(_path: Path) -> float:
        return 100.0

    rc = bench_check.main(
        ["--update", "--json", "--repeat", "1", "--tolerance", "2.0"],
        baseline_path=baseline_path,
        source_factory=lambda: source,
        runner=runner,
    )

    assert rc == 0
    data = json.loads(baseline_path.read_text(encoding="utf-8"))
    assert data["tolerancia"] == 2.0
    assert json.loads(capsys.readouterr().out)[0]["tolerancia"] == 2.0


def test_run_timed_rejects_nonzero_exit_and_diagnostics() -> None:
    with pytest.raises(SystemExit, match="falhou"):
        bench_check._run_timed(
            [sys.executable, "-c", "import sys; sys.exit(3)"],
            "caso exit",
        )
    with pytest.raises(SystemExit, match="emitiu diagnóstico"):
        bench_check._run_timed(
            [sys.executable, "-c", "print('warning')"],
            "caso diagnóstico",
        )


def test_makefile_targets_and_regen_allowlist() -> None:
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    phony = next(line for line in makefile.splitlines() if line.startswith(".PHONY:"))

    assert " bench-check " in f"{phony} "
    assert " bench-check-baseline " in f"{phony} "
    assert re.search(
        r"^bench-check:\n\tuv run python bench/check\.py$",
        makefile,
        re.MULTILINE,
    )
    assert re.search(
        r"^bench-check-baseline:\n\tuv run python bench/check\.py --update$",
        makefile,
        re.MULTILINE,
    )
    assert "make bench-check " in makefile
    assert "make bench-check-baseline " in makefile
    assert "bench-check-baseline" in NAO_DERIVADOS
    assert NAO_DERIVADOS["bench-check-baseline"]
