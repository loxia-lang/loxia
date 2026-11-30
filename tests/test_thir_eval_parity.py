# SPDX-License-Identifier: MIT OR Apache-2.0
"""Wrapper pytest do harness de paridade do THIR eval (ADR-0159, F3/#284).

Os testes rápidos (manifesto, recortes, relatório) rodam no `make check`; o teste
parametrizado por caso carrega o marker `thir_eval`, fica fora do gate e roda no alvo
próprio (`make thir-eval-pytest`) com xdist.
"""

from __future__ import annotations

import json

import pytest

from tests.corpus_manifest import COMPILE_ERRORS, LEVELS, NEGATIVE, PENDING
from tests.thir_eval_parity import (
    BLOCK_EVALUATOR,
    BLOCK_REFUSALS,
    EXIT_DIVERGENCE,
    EXIT_GAP,
    EXIT_INTERNAL,
    EXIT_OK,
    ROOT,
    Case,
    CaseResult,
    Outcome,
    Report,
    _classify,
    all_cases,
    run_case,
    select_cases,
)

CASES = all_cases()


def _report(*outcomes: Outcome) -> Report:
    results = tuple(
        CaseResult(
            case=Case(path=f"tests/cases/case{i}.lx", block=BLOCK_EVALUATOR, level="l0"),
            outcome=outcome,
        )
        for i, outcome in enumerate(outcomes)
    )
    return Report(
        commit="0" * 40,
        dirty=False,
        corpus_hash="a" * 64,
        engine_hash="b" * 64,
        required_llvm=False,
        results=results,
    )


def test_blocos_cobrem_o_manifesto() -> None:
    expected: set[str] = set()
    for paths in LEVELS.values():
        expected.update(paths)
    expected.update(PENDING)
    expected.update(NEGATIVE)
    expected.update(COMPILE_ERRORS)

    assert {case.path for case in CASES} == expected


def test_manifesto_sem_duplicatas() -> None:
    paths = [case.path for case in CASES]

    assert len(paths) == len(set(paths))


def test_recortes_nao_se_sobrepoem() -> None:
    evaluator = {case.path for case in select_cases(BLOCK_EVALUATOR)}
    refusals = {case.path for case in select_cases(BLOCK_REFUSALS)}

    assert not evaluator & refusals
    assert evaluator | refusals == {case.path for case in CASES}


def test_relatorio_e_deterministico() -> None:
    report = _report(Outcome.PASS)
    first = json.dumps(report.to_json(), ensure_ascii=False, sort_keys=True, indent=2)
    second = json.dumps(report.to_json(), ensure_ascii=False, sort_keys=True, indent=2)

    assert first == second
    markdown = report.to_markdown()
    assert str(ROOT) not in markdown
    assert "2026-" not in markdown


def test_exit_code_por_categoria() -> None:
    assert _report(Outcome.PASS, Outcome.SKIP).exit_code() == EXIT_OK
    assert _report(Outcome.PASS, Outcome.GAP).exit_code() == EXIT_GAP
    assert _report(Outcome.GAP, Outcome.DIVERGENCE).exit_code() == EXIT_DIVERGENCE
    assert _report(Outcome.DIVERGENCE, Outcome.INTERNAL).exit_code() == EXIT_INTERNAL


def test_soak_exige_corrida_limpa() -> None:
    assert _report(Outcome.PASS).is_clean_full()
    assert not _report(Outcome.PASS, Outcome.SKIP).is_clean_full()
    assert not _report(Outcome.PASS, Outcome.DIVERGENCE).is_clean_full()


def test_recusa_65_diferente_e_divergencia() -> None:
    case = Case(path="tests/cases/errors/x.lx", block=BLOCK_REFUSALS, level=BLOCK_REFUSALS)

    result = _classify(
        case,
        (65, "", "error[E4001]: x"),
        (65, "", "error[E1001]: y"),
        reference="build --emit=thir",
        subkind="refusal",
        allow_gap=False,
    )

    assert result.outcome is Outcome.DIVERGENCE


def test_avaliador_com_e4001_continua_gap() -> None:
    case = Case(path="tests/cases/x.lx", block=BLOCK_EVALUATOR, level="l0")

    result = _classify(
        case,
        (65, "", "error[E4001]: x"),
        (0, "", ""),
        reference="oracle",
        subkind="",
    )

    assert result.outcome is Outcome.GAP


def test_avaliador_sem_toolchain_vira_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOX_REQUIRE_LLVM", raising=False)
    case = Case(path="tests/cases/literals.lx", block=BLOCK_EVALUATOR, level="l3")

    result = run_case(case, toolchain_missing=True)

    assert result.outcome is Outcome.SKIP


def test_avaliador_sem_toolchain_falha_com_require(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOX_REQUIRE_LLVM", "1")
    case = Case(path="tests/cases/literals.lx", block=BLOCK_EVALUATOR, level="l3")

    result = run_case(case, toolchain_missing=True)

    assert result.outcome is Outcome.INTERNAL


@pytest.mark.thir_eval
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.path)
def test_paridade_do_caso(case: Case) -> None:
    result = run_case(case)
    if result.outcome is Outcome.SKIP:
        pytest.skip(result.detail)
    assert result.outcome is Outcome.PASS, result.message()
