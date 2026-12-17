# SPDX-License-Identifier: MIT OR Apache-2.0
"""Domínios literais internos: exaustividade, narrowing e apagamento (ADR-0177, #520)."""

from __future__ import annotations

import json
from itertools import chain

import pytest

from loxia.engine import Loxia
from loxia_core.frontend.ty import (
    BOOL,
    INT,
    NIL,
    LiteralSetTy,
    UnionTy,
    display,
    erase_literals,
    literal_set,
    union,
)
from loxia_core.thir.serialize import dumps, to_payload
from tests.inprocess import run_cli
from tests.thir_support import analyze_source, module_for


def check(source: str) -> Loxia:
    lox = Loxia()
    lox.check(source)
    return lox


def test_literal_set_is_canonical_and_erased() -> None:
    domain = literal_set(INT, (2, 1, 2))

    assert domain.values == (1, 2)
    assert display(domain) == "Int"
    assert erase_literals(domain) == INT
    assert union(domain, literal_set(INT, (3,))) == INT
    assert isinstance(union(domain, literal_set(BOOL, (True,))), UnionTy)


def test_bool_match_is_exhaustive_without_wildcard() -> None:
    lox = check(
        """
        fn f(b: Bool) -> Int {
          return match b {
            true => 1
            false => 0
          }
        }
        print(f(true))
        """
    )

    assert lox.reporter.had_error is False


def test_literal_scrutinee_is_exhaustive_without_wildcard() -> None:
    lox = check(
        """
        val i = match 1 { 1 => "a" }
        val s = match "x" { "x" => "b" }
        val n = match nil { nil => "c" }
        print(i)
        print(s)
        print(n)
        """
    )

    assert lox.reporter.had_error is False


def test_equality_literal_narrowing_feeds_exhaustiveness() -> None:
    lox = check(
        """
        fn f(x: Int) -> String {
          if (x == 1) {
            return match x {
              1 => "one"
            }
          }
          return "other"
        }
        print(f(1))
        """
    )

    assert lox.reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("print(match true { true => 1 })", "Non-exhaustive match; missing false."),
        ("print(match 1 { 2 => 1 })", "Non-exhaustive match; missing 1."),
        (
            "fn f(x: Int) -> Int { if (x == 1) { return match x { 2 => 1 } } return 0 }",
            "Non-exhaustive match; missing 1.",
        ),
        (
            "var x = 1\nprint(match x { 1 => 1 })",
            "Non-exhaustive match; add a '_' arm.",
        ),
    ],
)
def test_literal_domain_negative_cases(
    source: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err
    assert "LiteralSet" not in captured.err


def test_diagnostics_show_the_base_type_not_the_literal(capsys: pytest.CaptureFixture[str]) -> None:
    lox = check(
        """
        val x: Int = 1
        if (x == 1) {
          val s: String = x
        }
        """
    )
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert "Expected String, found Int." in captured.err
    assert "LiteralSet" not in captured.err


def test_thir_never_sees_a_literal_domain() -> None:
    source = """
        fn flag(b: Bool) -> Int {
          return match b {
            true => 1
            false => 0
          }
        }
        fn narrow(n: Int) -> String {
          if (n == 1) {
            return match n { 1 => "one" }
          }
          return "other"
        }
        val literal = 7
        val text = match literal { 7 => "seven" }
        print(flag(true))
        print(narrow(1))
        print(text)
    """
    statements, checker = analyze_source(source)

    for ty in chain(checker.types.values(), checker.storage_types.values()):
        assert not isinstance(ty, LiteralSetTy)

    module = module_for(statements, checker, source_path="literal_domains.lx")
    payload = to_payload(module)
    encoded = dumps(module)

    assert "LiteralSet" not in encoded
    assert "LiteralSet" not in json.dumps(payload)
    # A serialização recusa `Ty` desconhecido: chegar aqui já prova o apagamento.
    assert payload["k"] == "TModule"


def test_nil_domain_is_finite() -> None:
    assert literal_set(NIL, (None,)).values == (None,)
    assert display(literal_set(NIL, (None,))) == "Nil"


def test_cli_emit_thir_erases_literal_domains() -> None:
    result = run_cli("build", "tests/cases/match_literal_domains.lx", "--emit=thir")

    assert result.returncode == 0, result.stderr
    assert "LiteralSet" not in result.stdout
    payload = json.loads(result.stdout)
    assert payload["k"] == "TModule"


def test_cli_check_diagnostic_has_no_literal_type() -> None:
    result = run_cli("check", "tests/cases/errors/match_literal_missing.lx")

    assert result.returncode == 65
    assert "Non-exhaustive match; missing false." in result.stderr
    assert "LiteralSet" not in result.stderr
