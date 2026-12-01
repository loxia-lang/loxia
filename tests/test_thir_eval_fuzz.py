# SPDX-License-Identifier: MIT OR Apache-2.0
"""Testes do mutador/minimizador e do modo `--jobs` do fuzz (ADR-0159 §8)."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import pytest

from tests import thir_eval_ast_mutator, thir_eval_fuzz
from tests.corpus_manifest import PENDING
from tests.thir_eval_fuzz import (
    _base_cases,
    _mutate,
    _roots,
    _signature,
    main,
    minimize,
    resolve_seed,
    run_candidate,
    shard_seed,
    split_max_cases,
    timeout_budget,
)
from tests.thir_eval_parity import EXIT_DIVERGENCE, EXIT_OK, Case, CaseResult, Outcome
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

    def fake(case: Case, *, timeout: int, engine: str = "thir") -> CaseResult:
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
    assert entry["mutator"] == "text"
    assert entry["roots"] == 0
    assert entry["engine"] == "thir"
    assert entry["gaps"] == 0
    assert isinstance(entry["ref"], str) and entry["ref"]
    assert entry["cases"] >= 2
    assert entry["divergences"] == []


# --- mutador estrutural (AST) ------------------------------------------------

_SNIPPET = """if true {
  print(1)
}
try {
  raise RuntimeError("x")
} except RuntimeError as error {
  print(error.message)
}
val x: Any = 1
if x is Int {
  print("int")
}
"""


def test_mutacao_ast_nega_a_condicao() -> None:
    picked = thir_eval_ast_mutator.negate_condition("if true {\n  print(1)\n}\n", random.Random(0))

    assert picked is not None
    text, detail = picked
    assert text == "if not (true) {\n  print(1)\n}\n"
    assert detail.startswith("if line 1: not (true)")


def test_mutacao_ast_desmonta_o_try() -> None:
    picked = thir_eval_ast_mutator.unwrap_try(_SNIPPET, random.Random(0))

    assert picked is not None
    text, _detail = picked
    assert "except" not in text
    assert 'raise RuntimeError("x")' in text
    assert "{\n  raise RuntimeError" in text


def test_mutacao_ast_faz_rethrow_no_handler() -> None:
    picked = thir_eval_ast_mutator.rethrow_handler(_SNIPPET, random.Random(0))

    assert picked is not None
    text, detail = picked
    assert "except RuntimeError as error { raise error;" in text
    assert "raise error" in detail


def test_mutacao_ast_troca_is_por_as() -> None:
    picked = thir_eval_ast_mutator.swap_is_as(_SNIPPET, random.Random(0))

    assert picked is not None
    text, detail = picked
    assert "if x as Int {" in text
    assert "is -> as" in detail


_RICH = (
    "class Contador {\n"
    "  val base: Int\n"
    "  fn soma(x: Int) -> Int {\n"
    "    return this.base + x\n"
    "  }\n"
    "}\n"
    "val c = Contador(10)\n"
    "val x: Any = c.base\n"
    "val ok = c is Contador\n"
    "try {\n"
    "  print(c.soma(1))\n"
    "} except RuntimeError as error {\n"
    "  print(error.message)\n"
    "}\n"
    "if c.base > 0 {\n"
    '  print("positivo")\n'
    "}\n"
)


def test_mutacao_ast_preserva_o_resto_e_parseia() -> None:
    rng = random.Random(11)

    for kind in thir_eval_ast_mutator.KINDS:
        picked = thir_eval_ast_mutator._MUTATORS[kind](_RICH, random.Random(rng.randrange(1000)))
        assert picked is not None, kind
        text, _detail = picked
        assert text != _RICH, kind
        assert 'print("positivo")' in text, kind
        assert thir_eval_ast_mutator._statements(text) is not None, kind


def test_mutacao_ast_troca_o_tipo_do_handler() -> None:
    source = "try {\n  print(1)\n} except RuntimeError as error {\n  print(error.message)\n}\n"

    picked = thir_eval_ast_mutator.change_handler_type(source, random.Random(0))

    assert picked is not None
    text, detail = picked
    assert "except Exception as error" in text
    assert "RuntimeError -> Exception" in detail


def test_mutacao_ast_troca_nome_de_membro() -> None:
    source = "val c = Contador(1)\nprint(c.base)\nprint(c.soma)\n"

    picked = thir_eval_ast_mutator.rename_member(source, random.Random(0))

    assert picked is not None
    text, detail = picked
    assert text != source
    assert detail.startswith(".")


def test_mutacao_ast_duplica_declaracao() -> None:
    picked = thir_eval_ast_mutator.duplicate_statement("val x = 1\n", random.Random(0))

    assert picked is not None
    text, detail = picked
    assert text == "val x = 1\nval x = 1\n"
    assert "duplicate statement" in detail


def test_mutacao_ast_troca_anotacao_para_tipo_largo() -> None:
    picked = thir_eval_ast_mutator.swap_type_annotation("val x: Int = 1\n", random.Random(0))

    assert picked is not None
    text, _detail = picked
    assert text in ("val x: Any = 1\n", "val x: Float = 1\n")


def test_mutacao_ast_compõe_duas_edições() -> None:
    composed = [
        picked[1]
        for seed in range(40)
        if (picked := thir_eval_ast_mutator.mutate(_RICH, random.Random(seed), depth=2))
        and "; " in picked[1]
    ]

    assert composed, "nenhuma composição de 2 edições em 40 seeds"


def test_mutador_ast_entra_na_campanha() -> None:
    mutated = _mutate(_SNIPPET, random.Random(5), mutator="ast")

    assert mutated is not None
    text, mutations = mutated
    assert text != _SNIPPET
    assert len(mutations) == 1
    assert mutations[0].kind == "ast"


def test_mutador_texto_continua_o_default() -> None:
    mutated = _mutate("val a = 1\nprint(a + 2)\n", random.Random(7))

    assert mutated is not None
    _text, mutations = mutated
    assert mutations[0].kind != "ast"


def _result(
    outcome: Outcome,
    *,
    expected: tuple[int, str, str] | None = None,
    actual: tuple[int, str, str] | None = None,
    detail: str = "",
) -> CaseResult:
    return CaseResult(
        Case(path="case.lx", block="avaliador", level="fuzz"),
        outcome,
        detail=detail,
        expected=expected,
        actual=actual,
    )


def test_assinatura_distingue_canal_e_exit() -> None:
    case = "fuzz-out/shard-0/fuzz_123.lx"
    stdout_diff = _result(Outcome.DIVERGENCE, expected=(0, "a\n", ""), actual=(0, "b\n", ""))
    exit_diff = _result(Outcome.DIVERGENCE, expected=(0, "a\n", ""), actual=(1, "a\n", ""))
    internal = _result(Outcome.INTERNAL, detail="timeout after 5s")

    assert _signature(stdout_diff, case) == "stdout: a != b"
    assert _signature(exit_diff, case) == "exit: 0 != 1"
    assert _signature(internal, case) == "internal: timeout after 5s"


def test_roots_conta_assinaturas() -> None:
    divergences: list[dict[str, object]] = [
        {"sha256": "a", "signature": "stdout: x != y"},
        {"sha256": "b", "signature": "stdout: x != y"},
        {"sha256": "c", "signature": "exit: 0 != 1"},
    ]

    assert _roots(divergences) == 2


def test_replay_roda_os_artefatos_sem_mutar(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("bom.lx", "ruim.lx"):
        (tmp_path / name).write_text("print(1)\n", encoding="utf-8")

    def fake(path: Path, *, timeout: int, engine: str = "thir") -> tuple[CaseResult, bool]:
        case = Case(path=str(path), block="avaliador", level="fuzz")
        if path.name == "ruim.lx":
            return (
                CaseResult(
                    case,
                    Outcome.DIVERGENCE,
                    expected=(0, "1\n", ""),
                    actual=(0, "2\n", ""),
                ),
                False,
            )
        return CaseResult(case, Outcome.PASS), False

    monkeypatch.setattr(thir_eval_fuzz, "run_candidate", fake)
    args = argparse.Namespace(
        replay=tmp_path, timeout=5, ledger=None, mutator="text", engine="thir"
    )

    code = thir_eval_fuzz._replay(args)

    assert code == EXIT_DIVERGENCE
    assert "cases=2 checked=2 divergences=1 roots=1" in capsys.readouterr().out


def test_replay_sem_arquivos_e_erro_de_uso(tmp_path: Path) -> None:
    args = argparse.Namespace(
        replay=tmp_path, timeout=5, ledger=None, mutator="text", engine="thir"
    )

    assert thir_eval_fuzz._replay(args) == 2


def test_bases_nativas_excluem_as_pendentes() -> None:
    assert not set(PENDING) & set(_base_cases("", engine="native"))
    assert set(PENDING) <= set(_base_cases("", engine="thir"))
