# SPDX-License-Identifier: MIT OR Apache-2.0
"""Wrapper pytest do harness de paridade do THIR eval (ADR-0159, F3/#284).

Os testes rápidos (manifesto, recortes, relatório) rodam no `make check`; o teste
parametrizado por caso carrega o marker `thir_eval`, fica fora do gate e roda no alvo
próprio (`make thir-eval-pytest`) com xdist.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests import thir_eval_parity
from tests.corpus_manifest import COMPILE_ERRORS, LEVELS, NEGATIVE, PENDING
from tests.inprocess import run_cli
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
    main,
    parity_ledger_entry,
    run_case,
    select_cases,
    smoke_cases,
    status_ledger_path,
    summarize_entries,
)
from tests.thir_support import missing_toolchain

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


def test_smoke_cobre_um_caso_por_nivel() -> None:
    cases = smoke_cases()
    levels = {case.level for case in cases if case.block == BLOCK_EVALUATOR}

    assert levels == set(LEVELS)
    assert sum(1 for case in cases if case.block == BLOCK_REFUSALS) == 2
    assert len({case.path for case in cases}) == len(cases)


@pytest.mark.slow
def test_smoke_tem_um_refusal_e_um_deferred() -> None:
    """O smoke do PR tem que exercitar os dois sub-blocos das recusas (#348)."""
    if missing_toolchain() is not None:
        pytest.skip("no native toolchain")
    refusals = [case for case in smoke_cases() if case.block == BLOCK_REFUSALS]

    results = [run_case(case, toolchain_missing=False) for case in refusals]

    assert {result.subkind for result in results} == {"refusal", "deferred"}


def test_status_ledger_path_prefere_a_branch_soak(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """O status lê o ledger da soak antes do dev (#343)."""
    worktree = tmp_path / "soak-worktree"
    ledger = worktree / "tests/thir_eval/soak.json"
    ledger.parent.mkdir(parents=True)
    ledger.write_text('{"schema_version": 1, "entries": []}', encoding="utf-8")

    monkeypatch.delenv("SOAK_LEDGER", raising=False)
    monkeypatch.setenv("SOAK_WORKTREE", str(worktree))
    assert status_ledger_path() == ledger

    explicit = tmp_path / "explicit.json"
    monkeypatch.setenv("SOAK_LEDGER", str(explicit))
    assert status_ledger_path() == explicit


def test_status_ledger_path_cai_no_ledger_do_repo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("SOAK_LEDGER", raising=False)
    monkeypatch.setenv("SOAK_WORKTREE", str(tmp_path / "sem-worktree"))

    assert status_ledger_path() == ROOT / "tests/thir_eval/soak.json"


def test_status_imprime_o_ledger_lido(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ledger = tmp_path / "soak.json"
    ledger.write_text('{"schema_version": 1, "entries": []}', encoding="utf-8")

    assert main(["--status", "--ledger", str(ledger)]) == EXIT_OK
    assert f"ledger: {ledger}" in capsys.readouterr().out


def test_status_do_ledger_conta_soak_e_fuzz() -> None:
    counts = {"total": 2, "by_outcome": {"pass": 2, "skip": 0}}
    base = {
        "kind": "parity",
        "soak": True,
        "corpus_hash": "a" * 64,
        "engine_hash": "b" * 64,
        "divergences": [],
        "counts": counts,
    }
    entries = [
        {**base, "date": "2026-01-01"},
        {**base, "date": "2026-01-02"},
        {"kind": "fuzz", "duration_s": 120},
    ]

    status = summarize_entries(entries)

    assert status.soak_days == 2
    assert status.fuzz_seconds == 120
    assert status.entries == 3


def test_status_do_ledger_reseta_com_hash_novo() -> None:
    base = {
        "kind": "parity",
        "soak": True,
        "corpus_hash": "a" * 64,
        "engine_hash": "b" * 64,
        "divergences": [],
        "counts": {"total": 2, "by_outcome": {"pass": 2, "skip": 0}},
    }
    entries = [
        {**base, "date": "2026-01-01"},
        {**base, "date": "2026-01-02"},
        {**base, "date": "2026-01-03", "corpus_hash": "c" * 64},
    ]

    assert summarize_entries(entries).soak_days == 1


def test_oracle_timeout_vira_skip(tmp_path: Path) -> None:
    source = tmp_path / "hang.lx"
    source.write_text("while true {\n}\n", encoding="utf-8")
    case = Case(path=str(source), block=BLOCK_EVALUATOR, level="fuzz")

    result = run_case(case, timeout=1, toolchain_missing=False)

    assert result.outcome is Outcome.SKIP
    assert "timeout" in result.detail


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


def test_entrada_do_ledger_tem_ref() -> None:
    """A entrada deixa de ser órfã: grava o ref que rodou a corrida (#345)."""
    report = _report(Outcome.PASS)

    entry = parity_ledger_entry(report, soak=False)

    assert isinstance(entry["ref"], str) and entry["ref"]


def _fake_skip(
    case: Case,
    *,
    timeout: int = 0,
    toolchain_missing: bool | None = None,
    engine: str = "thir",
) -> CaseResult:
    return CaseResult(case, Outcome.SKIP, detail="requires: rust")


def test_soak_com_skip_sai_interno(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Dia de soak com skip não é dia verde (#344)."""
    monkeypatch.setattr(thir_eval_parity, "run_case", _fake_skip)

    code = main(["--soak", "--ledger", str(tmp_path / "soak.json")])

    assert code == EXIT_INTERNAL


def test_smoke_com_skip_sai_interno(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(thir_eval_parity, "run_case", _fake_skip)

    assert main(["--smoke"]) == EXIT_INTERNAL


def test_stdin_do_oraculo_e_binario_e_vazio(tmp_path: Path) -> None:
    """O oráculo in-process vê um stdin binário vazio, como o subprocesso do motor.

    Sem `.buffer` (StringIO), `io.readUtf8` respondia "requires binary standard input"
    enquanto o avaliador subprocesso herdava o tty e travava; um caso mutado do fuzz
    que lê stdin virava `internal`/timeout sem nenhum canal divergir (fuzz 2026-12-01).
    """
    source = tmp_path / "stdin.lx"
    source.write_text("print(io.readUtf8(1))\n", encoding="utf-8")

    result = run_cli("--engine=tree", str(source))

    assert (result.returncode, result.stdout, result.stderr) == (0, "nil\n", "")


@pytest.mark.slow
def test_caso_que_le_stdin_compara_deterministico(tmp_path: Path) -> None:
    if missing_toolchain() is not None:
        pytest.skip("no native toolchain")
    source = tmp_path / "stdin.lx"
    source.write_text("print(io.readUtf8(1))\n", encoding="utf-8")

    result = run_case(Case(path=str(source), block=BLOCK_EVALUATOR, level="fuzz"), timeout=30)

    assert result.outcome is Outcome.PASS


@pytest.mark.thir_eval
def test_recusa_estrita_por_e3004_compara_com_o_oraculo() -> None:
    """O `run` é gradual: E3004 no build estrito não é recusa do avaliador (ADR-0169)."""
    if missing_toolchain() is not None:
        pytest.skip("no native toolchain")
    case = next(item for item in CASES if item.path == "tests/cases/errors/arity.lx")

    result = run_case(case)

    assert result.outcome is Outcome.PASS, result.message()
