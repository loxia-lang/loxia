# SPDX-License-Identifier: MIT OR Apache-2.0
"""Testes do mutador/minimizador e do modo `--jobs` do fuzz (ADR-0159 §8)."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from tests import thir_eval_fuzz
from tests.thir_eval_fuzz import (
    _base_cases,
    _mutate,
    main,
    minimize,
    resolve_seed,
    run_candidate,
    shard_seed,
    split_max_cases,
    timeout_budget,
)
from tests.thir_eval_parity import EXIT_OK, Case, CaseResult, Outcome
from tests.thir_support import missing_toolchain


def test_mutacao_deterministica() -> None:
    source = "val a = 1\nprint(a + 2)\n"

    first = _mutate(source, random.Random(7))
    second = _mutate(source, random.Random(7))

    assert first is not None and second is not None
    assert first == second
    assert first[0] != source


def test_minimize_preserva_falha() -> None:
    source = "val a = 1\nval b = 2\nprint(boom)\n"

    minimized = minimize(source, lambda text: "boom" in text, max_attempts=20)

    assert "boom" in minimized
    assert "val a" not in minimized
    assert "val b" not in minimized


def test_shard_seed_e_divisao_de_max_cases() -> None:
    assert shard_seed(0, 0) == 0
    assert shard_seed(0, 2) == 200_006
    assert split_max_cases(0, 4) == 0
    assert split_max_cases(4, 4) == 1
    assert split_max_cases(10, 4) == 3


def test_jobs_zero_e_erro_de_uso() -> None:
    with pytest.raises(SystemExit):
        main(["--jobs", "0"])


def test_seed_default_vem_do_relogio(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sem `--seed`, cada campanha visita uma vizinhança diferente (#363/owner)."""
    monkeypatch.setattr("tests.thir_eval_fuzz.time.time", lambda: 1_764_000_000.7)

    assert resolve_seed(None) == 1_764_000_000
    assert resolve_seed(0) == 0
    assert resolve_seed(7) == 7


def test_bases_do_fuzz_nao_incluem_casos_com_requirements() -> None:
    """O base rust paga o build nativo e domina o orçamento: fora do fuzz (#363)."""
    bases = _base_cases("")

    assert bases
    assert "tests/cases/std_regex/limits.lx" not in bases


def test_minimize_respeita_o_orcamento_de_tempo() -> None:
    calls: list[str] = []

    def fails(text: str) -> bool:
        calls.append(text)
        return True

    result = minimize("val a = 1\nval b = 2\n", fails, max_attempts=200, max_seconds=0.0)

    assert calls == []
    assert result == "val a = 1\nval b = 2\n"


def test_orcamento_do_retry_do_timeout() -> None:
    assert timeout_budget(3) == 30
    assert timeout_budget(10) == 40


def _case_result(outcome: Outcome, *, detail: str = "") -> CaseResult:
    return CaseResult(
        Case(path="candidate.lx", block="avaliador", level="fuzz"), outcome, detail=detail
    )


def _stub(monkeypatch: pytest.MonkeyPatch, results: list[CaseResult]) -> list[int]:
    """Substitui o harness por resultados roteirizados e devolve os orçamentos usados."""
    budgets: list[int] = []

    def fake(case: Case, *, timeout: int) -> CaseResult:
        budgets.append(timeout)
        return results[len(budgets) - 1]

    monkeypatch.setattr(thir_eval_fuzz, "run_case", fake)
    return budgets


def test_timeout_transitorio_nao_vira_achado(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Contenção (shards, cache frio) não pode entrar no ledger como divergência."""
    candidate = tmp_path / "candidate.lx"
    candidate.write_text("print(1)\n", encoding="utf-8")
    budgets = _stub(
        monkeypatch,
        [
            _case_result(Outcome.INTERNAL, detail="timeout after 3s"),
            _case_result(Outcome.PASS),
        ],
    )

    result, retried = run_candidate(candidate, timeout=3)

    assert result.outcome is Outcome.PASS
    assert retried is True
    assert budgets == [3, 30]


def test_timeout_confirmado_continua_achado(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Travamento real sobrevive ao orçamento generoso e é registrado como internal."""
    candidate = tmp_path / "candidate.lx"
    candidate.write_text("print(1)\n", encoding="utf-8")
    budgets = _stub(
        monkeypatch,
        [
            _case_result(Outcome.INTERNAL, detail="timeout after 3s"),
            _case_result(Outcome.INTERNAL, detail="timeout after 30s"),
        ],
    )

    result, retried = run_candidate(candidate, timeout=3)

    assert result.outcome is Outcome.INTERNAL
    assert result.detail == "timeout after 30s"
    assert retried is True
    assert budgets == [3, 30]


def test_divergencia_nao_consome_o_retry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    candidate = tmp_path / "candidate.lx"
    candidate.write_text("print(1)\n", encoding="utf-8")
    budgets = _stub(monkeypatch, [_case_result(Outcome.DIVERGENCE, detail="three channels differ")])

    result, retried = run_candidate(candidate, timeout=3)

    assert result.outcome is Outcome.DIVERGENCE
    assert retried is False
    assert budgets == [3]


@pytest.mark.slow
def test_jobs_agrega_shards_e_ledger(tmp_path: Path) -> None:
    if missing_toolchain() is not None:
        pytest.skip("no native toolchain")
    ledger = tmp_path / "ledger.json"
    code = main(
        [
            "--jobs",
            "2",
            "--max-cases",
            "2",
            "--duration",
            "1",
            "--timeout",
            "5",
            "--progress",
            "0",
            "--out",
            str(tmp_path / "out"),
            "--ledger",
            str(ledger),
        ]
    )

    assert code == EXIT_OK
    entry = json.loads(ledger.read_text(encoding="utf-8"))["entries"][-1]
    assert entry["jobs"] == 2
    assert entry["timeout"] == 5
    assert isinstance(entry["ref"], str) and entry["ref"]
    assert entry["cases"] >= 2
    assert entry["divergences"] == []
