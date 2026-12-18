# SPDX-License-Identifier: MIT OR Apache-2.0
"""Branches de diagnóstico do checker que o corpus não exercita."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from loxia.engine import Loxia
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.diagnostics.source import SourceMap
from loxia_core.execution.interpreter import Interpreter
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from loxia_core.frontend.source_index import SourceIndex
from loxia_core.frontend.ty import (
    INT,
    STRING,
    ClassTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    MapTy,
    TupleTy,
    Ty,
    UnionTy,
)
from loxia_core.semantics.check_mode import CheckMode
from loxia_core.semantics.check_result import CheckDiagnosticPolicy, CheckResult
from loxia_core.semantics.checker import Checker
from loxia_core.semantics.checker.base import _fn_arity_note
from loxia_core.semantics.resolver import Resolver
from tests.inprocess import ENTRYPOINT, run_cli


def check(source: str) -> Loxia:
    lox = Loxia(max_errors=0)
    lox.use_file("diag.lx")
    lox.check(source)
    return lox


def check_result(
    source: str,
    *,
    mode: CheckMode = CheckMode.STRICT,
    defer_lowerable: bool = False,
) -> tuple[Checker, CheckResult]:
    """Roda só o kernel (parse + resolve + checker), sem passar pelo reporter."""
    reporter = ErrorReporter()
    reporter.file = "diag.lx"
    statements = Parser(Scanner(source, reporter).scan_tokens(), reporter=reporter).parse()
    assert statements is not None
    assert not reporter.had_error
    resolver = Resolver(Interpreter(reporter), reporter)
    resolver.resolve(statements)
    assert not reporter.had_error
    sources = SourceMap()
    sources.add("diag.lx", source)
    checker = Checker(
        scope_environment=resolver.scope_environment,
        source_index=SourceIndex(
            statements,
            source,
            sources=sources,
            navigation_file="diag.lx",
            lazy=True,
        ),
        source_file="diag.lx",
        mode=mode,
        diagnostic_policy=CheckDiagnosticPolicy(mode=mode, defer_lowerable=defer_lowerable),
    )
    return checker, checker.check(statements)


def test_checker_dedupes_duplicate_diagnostic_in_result() -> None:
    """#536: o destructuring aninhado emitia o mesmo E3001 duas vezes no kernel."""
    checker, result = check_result("val (a, (b, c)) = (1, 2)\n")

    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code is Code.TYPE_MISMATCH
    assert diagnostic.message == "Can only destructure tuples, found Int."
    assert checker._had_error is True
    assert checker._error_count == 1


def test_checker_dedupe_merges_notes_from_duplicate_diagnostics() -> None:
    """A primeira ocorrência vence, mas notas distintas das duplicatas não se perdem."""
    source = "val a: Int = 1\nval b: Int = 2\nval xs: List[Bool] = [a, b]\n"
    checker, result = check_result(source)

    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code is Code.TYPE_MISMATCH
    assert diagnostic.message == "Expected Bool, found Int."
    assert diagnostic.notes == (
        "the value comes from `a` (line 3)",
        "the value comes from `b` (line 3)",
    )
    assert checker._error_count == 1


@pytest.mark.parametrize(
    "source",
    (
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        'print(s[0] + "!")\n',
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        "print(-s[0])\n",
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        "val t = s[0].x\n",
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        "val r = s[0]..5\n",
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        'print((s[0] if true else "x") + "!")\n',
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        'print(((s[0] == 1) or "x") + "!")\n',
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        'print((match 1 { 1 => s[0], _ => "x" }) + "!")\n',
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        "var x: Int = 0\n"
        'print((x = s[0]) + "!")\n',
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        "for x in s { print(x) }\n",
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        'print((s[0] as String) + "!")\n',
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        'print((not s[0]) + "!")\n',
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        "s[0].f = 1\n",
    ),
)
def test_stale_view_error_does_not_cascade_into_derived_diagnostics(source: str) -> None:
    """#618: o nó com a view stale devolve ERROR e o pai não deriva outro diagnóstico."""
    checker, result = check_result(source)

    assert [item.code for item in result.diagnostics] == [Code.ANY_ACCESS]
    assert checker._error_count == 1


def test_independent_errors_are_still_reported_after_error_recovery() -> None:
    """#618: erros independentes no mesmo statement/em statements diferentes continuam."""
    _, statements = check_result('val a: Int = "x"\nval b: String = 1\n')
    assert [item.code for item in statements.diagnostics] == [
        Code.TYPE_MISMATCH,
        Code.TYPE_MISMATCH,
    ]

    _, single_statement = check_result(
        "val a: List[Any] = []\n"
        "val ba: Any = a\n"
        "val sa = ba as List[String]\n"
        "val b: List[Any] = []\n"
        "val bb: Any = b\n"
        "val sb = bb as List[String]\n"
        "a.push(1)\n"
        "b.push(1)\n"
        "fn f(x: String, y: String) -> Nil {}\n"
        'f(sa[0] + "!", sb[0] + "!")\n'
    )
    assert [item.code for item in single_statement.diagnostics] == [
        Code.ANY_ACCESS,
        Code.ANY_ACCESS,
    ]

    for source in (
        "fn pick[T](a: T, b: T) -> T { return a }\n"
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        "pick(s[0] == 1, missing_name)\n",
        "class Pair[T] {\n"
        "  var a: T\n"
        "  var b: T\n"
        "  init(a: T, b: T) { this.a = a; this.b = b }\n"
        "}\n"
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        "Pair(s[0] == 1, missing_other)\n",
        "fn consume[T](xs: List[T]) -> Nil {}\n"
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        "consume([s[0] == 1, missing_list])\n",
    ):
        _, generic = check_result(source)
        assert [item.code for item in generic.diagnostics] == [
            Code.ANY_ACCESS,
            Code.UNDEFINED_NAME,
        ], source

    _, match_arms = check_result(
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        'val r = match (s as String) {\n  1 => "a" + 1\n  _ => 0\n}\n'
    )
    assert [item.code for item in match_arms.diagnostics] == [
        Code.ANY_ACCESS,
        Code.INVALID_OPERANDS,
    ]

    _, field_write = check_result(
        "val original: List[Any] = []\n"
        "val boxed: Any = original\n"
        "val s = boxed as List[String]\n"
        "original.push(1)\n"
        's[0].f = 1 + "x"\n'
    )
    assert [item.code for item in field_write.diagnostics] == [
        Code.ANY_ACCESS,
        Code.INVALID_OPERANDS,
    ]

    _, range_any = check_result('val a: Any = 1\nval r = a.."b"\n')
    assert [item.code for item in range_any.diagnostics] == [Code.INVALID_OPERANDS]

    _, range_bad = check_result('val r = "a".."b"\n')
    assert [item.code for item in range_bad.diagnostics] == [Code.INVALID_OPERANDS]


def test_check_json_dedupes_and_preserves_merged_notes(tmp_path: Path) -> None:
    """O caminho `--json` recebe o diagnóstico único com todas as notas."""
    case = tmp_path / "dup.lx"
    case.write_text(
        "val a: Int = 1\nval b: Int = 2\nval xs: List[Bool] = [a, b]\n",
        encoding="utf-8",
    )

    result = run_cli("--check", "--error-format=json", str(case))

    assert result.returncode == 65
    payload = json.loads(result.stdout)
    diagnostics = payload["diagnostics"]
    assert len(diagnostics) == 1
    assert diagnostics[0]["code"] == "E3001"
    assert diagnostics[0]["notes"] == [
        "the value comes from `a` (line 3)",
        "the value comes from `b` (line 3)",
    ]


def test_check_function_arity_mismatch_explains_ranges(tmp_path: Path) -> None:
    """#604: E3001 entre FnTy de display igual revela defaults/aridade dos dois lados."""
    case = tmp_path / "arity.lx"
    case.write_text(
        "fn opt(a: Int, b: Int = 1) -> Int { return a + b }\n"
        "fn req(a: Int, b: Int) -> Int { return a + b }\n"
        "var f = opt\n"
        "f = req\n",
        encoding="utf-8",
    )
    message = (
        "Expected fn(Int, Int) -> Int, found fn(Int, Int) -> Int. "
        "The expected type accepts 1 to 2 arguments; the found type requires 2 arguments."
    )

    result = run_cli("check", str(case))

    assert result.returncode == 65
    assert f"error[E3001]: {message}" in result.stderr

    json_result = run_cli("check", "--error-format=json", str(case))

    assert json_result.returncode == 65
    diagnostics = json.loads(json_result.stdout)["diagnostics"]
    assert [diagnostic["code"] for diagnostic in diagnostics] == ["E3001"]
    assert diagnostics[0]["message"] == message


@pytest.mark.parametrize(
    "source",
    [
        (
            "fn opt(a: Int, b: Int = 1) -> Int { return a + b }\n"
            "fn req(a: Int, b: Int) -> Int { return a + b }\n"
            "var fns = [opt]\n"
            "fns[0] = req\n"
        ),
        (
            "fn opt(a: Int, b: Int = 1) -> Int { return a + b }\n"
            "fn req(a: Int, b: Int) -> Int { return a + b }\n"
            'var m = {"x": opt}\n'
            'm["x"] = req\n'
        ),
    ],
    ids=["list-index-set", "map-index-set"],
)
def test_check_function_arity_mismatch_explains_ranges_in_container_assignment(
    tmp_path: Path, source: str
) -> None:
    case = tmp_path / "container_arity.lx"
    case.write_text(source, encoding="utf-8")

    result = run_cli("check", str(case))

    assert result.returncode == 65
    assert (
        "error[E3001]: Expected fn(Int, Int) -> Int, found fn(Int, Int) -> Int. "
        "The expected type accepts 1 to 2 arguments; the found type requires 2 arguments."
    ) in result.stderr


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            "fn opt(a: Int, b: Int = 1) -> Int { return a + b }\n"
            "fn req(a: Int, b: Int) -> Int { return a + b }\n"
            "var a = [opt]\n"
            "var b = [req]\n"
            "a = b\n",
            "Expected List[fn(Int, Int) -> Int], found List[fn(Int, Int) -> Int]. "
            "The expected element type accepts 1 to 2 arguments; "
            "the found element type requires 2 arguments.",
        ),
        (
            "fn opt(a: Int, b: Int = 1) -> Int { return a + b }\n"
            "fn req(a: Int, b: Int) -> Int { return a + b }\n"
            'var a = {"x": opt}\n'
            'var b = {"x": req}\n'
            "a = b\n",
            "Expected Map[String, fn(Int, Int) -> Int], "
            "found Map[String, fn(Int, Int) -> Int]. "
            "The expected value type accepts 1 to 2 arguments; "
            "the found value type requires 2 arguments.",
        ),
        (
            "fn opt(a: Int, b: Int = 1) -> Int { return a + b }\n"
            "fn req(a: Int, b: Int) -> Int { return a + b }\n"
            "var a = (opt, 1)\n"
            "var b = (req, 1)\n"
            "a = b\n",
            "Expected (fn(Int, Int) -> Int, Int), found (fn(Int, Int) -> Int, Int). "
            "The expected item 1 type accepts 1 to 2 arguments; "
            "the found item 1 type requires 2 arguments.",
        ),
    ],
    ids=["list-type", "map-type", "tuple-type"],
)
def test_check_function_arity_mismatch_explains_ranges_in_container_types(
    tmp_path: Path, source: str, expected: str
) -> None:
    case = tmp_path / "container_type_arity.lx"
    case.write_text(source, encoding="utf-8")

    result = run_cli("check", str(case))

    assert result.returncode == 65
    assert f"error[E3001]: {expected}" in result.stderr


def test_fn_arity_note_covers_nested_container_branches() -> None:
    optional = FnTy((INT, INT), INT, 1)
    required = FnTy((INT, INT), INT, 2)

    def note(expected: Ty, actual: Ty) -> str | None:
        return _fn_arity_note(expected, actual)

    assert note(optional, required) == (
        "The expected type accepts 1 to 2 arguments; the found type requires 2 arguments."
    )
    assert note(FnTy((optional,), INT, 1), FnTy((required,), INT, 1)) == (
        "The expected parameter 1 type accepts 1 to 2 arguments; the found parameter 1 "
        "type requires 2 arguments."
    )
    assert note(MapTy(optional, INT), MapTy(required, INT)) == (
        "The expected key type accepts 1 to 2 arguments; the found key type requires 2 arguments."
    )
    assert note(TupleTy((optional,)), TupleTy((required,))) == (
        "The expected item 1 type accepts 1 to 2 arguments; the found item 1 type "
        "requires 2 arguments."
    )
    assert note(TupleTy((INT,)), TupleTy((INT,))) is None
    assert note(UnionTy((optional, INT)), UnionTy((required, INT))) == (
        "The expected union member 1 type accepts 1 to 2 arguments; the found union "
        "member 1 type requires 2 arguments."
    )
    assert note(UnionTy((INT, STRING)), UnionTy((INT, STRING))) is None
    assert note(GenericFnTy("g", (), optional), GenericFnTy("g", (), required)) == (
        "The expected function signature accepts 1 to 2 arguments; the found function "
        "signature requires 2 arguments."
    )
    assert note(ClassTy("Box", (optional,)), ClassTy("Box", (required,))) == (
        "The expected type argument 1 accepts 1 to 2 arguments; the found type argument "
        "1 requires 2 arguments."
    )
    assert note(ClassTy("Box", (INT,)), ClassTy("Box", (INT,))) is None
    assert note(EnumTy("E", (optional,)), EnumTy("E", (required,))) == (
        "The expected type argument 1 accepts 1 to 2 arguments; the found type argument "
        "1 requires 2 arguments."
    )
    assert note(EnumTy("E", (INT,)), EnumTy("E", (INT,))) is None
    assert note(INT, STRING) is None


def test_checker_dedupe_keeps_a_fatal_duplicate_fatal() -> None:
    """#536: uma duplicata fatal não pode ser engolida por uma rebaixável de mesma chave."""
    source = 'fn f[T](x: T, s: String) -> T { return s + x }\nprint(f("a", "b"))\n'
    checker, result = check_result(source, mode=CheckMode.RUN, defer_lowerable=True)

    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.code is Code.INVALID_OPERANDS
    assert diagnostic.message == "Operands must be numbers."
    assert diagnostic.lowerable is False
    assert checker._error_count == 1
    policy = CheckDiagnosticPolicy(mode=CheckMode.RUN, defer_lowerable=True)
    assert policy.is_fatal(diagnostic) is True


def test_run_does_not_hide_fatal_constraint_behind_deferrable_duplicate(tmp_path: Path) -> None:
    """#536: `run --engine=tree` deve continuar bloqueando o erro fatal de restrição."""
    case = tmp_path / "constraint.lx"
    case.write_text(
        'fn f[T](x: T, s: String) -> T { return s + x }\nprint(f("a", "b"))\n',
        encoding="utf-8",
    )

    result = run_cli("--engine=tree", str(case))

    assert result.returncode == 65
    assert "error[E3007]: Operands must be numbers." in result.stderr


@pytest.mark.parametrize(
    ("source", "message", "code"),
    [
        (
            "type A = A\nval x: A = 1\n",
            "Type alias 'A' is recursive.",
            Code.INVALID_TYPE_ANNOTATION,
        ),
        (
            "type A = Int\ntype A = String\n",
            "Type alias 'A' is already declared.",
            Code.INVALID_CHECKER_DECLARATION,
        ),
        (
            "type A = Int\nfn f[T: A](x: T) -> T { return x }\n",
            "Type alias 'A' isn't an interface.",
            Code.INVALID_TYPE_ANNOTATION,
        ),
        (
            "fn f[T](x: T[Int]) -> T { return x }\n",
            "Type parameter 'T' can't take type arguments.",
            Code.TYPE_ARGUMENTS,
        ),
        ("type A = Int\nval x: A[Int] = 1\n", "Type alias 'A' isn't generic.", Code.TYPE_ARGUMENTS),
        (
            "enum E[T] { A(T) }\nval e: E = E.A(1)\n",
            "Enum 'E' needs 1 type argument(s).",
            Code.TYPE_ARGUMENTS,
        ),
        (
            "enum E[T] { A(T) }\nval e: E[Int, String] = E.A(1)\n",
            "E expects 1 type argument(s), got 2.",
            Code.TYPE_ARGUMENTS,
        ),
        (
            "interface I {}\nval x: I[Int] = 1\n",
            "Interface 'I' isn't generic.",
            Code.TYPE_ARGUMENTS,
        ),
        (
            "class A {}\nfn f(a: A) -> Nil { return nil }\nf(A)\n",
            "Expected an instance of A, found the class A.",
            Code.TYPE_MISMATCH,
        ),
        (
            "class A {}\nval f: fn() -> Int = A\n",
            "Expected a function fn() -> Int, found the class A.",
            Code.TYPE_MISMATCH,
        ),
        (
            "fn opt(a: Int, b: Int = 1, c: Int = 2) -> Int { return a + b + c }\n"
            "fn req(a: Int, b: Int, c: Int = 1) -> Int { return a + b + c }\n"
            "var f = opt\n"
            "f = req\n",
            "Expected fn(Int, Int, Int) -> Int, found fn(Int, Int, Int) -> Int. "
            "The expected type accepts 1 to 3 arguments; "
            "the found type accepts 2 to 3 arguments.",
            Code.TYPE_MISMATCH,
        ),
        (
            "fn opt(a: Int = 1, ...xs: Int) -> Int { return a }\n"
            "fn req(a: Int, ...xs: Int) -> Int { return a }\n"
            "var f = opt\n"
            "f = req\n",
            "Expected fn(Int, ...Int) -> Int, found fn(Int, ...Int) -> Int. "
            "The expected type accepts any number of arguments; "
            "the found type accepts at least 1 argument.",
            Code.TYPE_MISMATCH,
        ),
        (
            "fn opt(a: Int = 1) -> Int { return a }\n"
            "fn req(a: Int) -> Int { return a }\n"
            "var f = opt\n"
            "f = req\n",
            "Expected fn(Int) -> Int, found fn(Int) -> Int. "
            "The expected type accepts at most 1 argument; "
            "the found type requires 1 argument.",
            Code.TYPE_MISMATCH,
        ),
        (
            "fn opt(a: Int, b: Int = 1) -> Int { return a + b }\n"
            "fn req(a: Int, b: Int) -> Int { return a + b }\n"
            "var g = fn() => opt\n"
            "var h = fn() => req\n"
            "g = h\n",
            "Expected fn() -> fn(Int, Int) -> Int, found fn() -> fn(Int, Int) -> Int. "
            "The expected return type accepts 1 to 2 arguments; "
            "the found return type requires 2 arguments.",
            Code.TYPE_MISMATCH,
        ),
        (
            "val f = fn(...xs) => 1\n",
            "Variadic parameter 'xs' needs a type annotation.",
            Code.MISSING_ANNOTATION,
        ),
        (
            "val f = fn(...xs: Int, y: Int) => 1\n",
            "Variadic parameter must be last.",
            Code.INVALID_DECLARATION,
        ),
        (
            "val f = fn(...xs: Int = 1) => 1\n",
            "Lambda parameters can't have defaults.",
            Code.INVALID_DECLARATION,
        ),
        (
            "fn f[T](a: T, b: T) -> T { return a ** b }\n",
            "Operands must be numbers.",
            Code.INVALID_OPERANDS,
        ),
        ("print(true ** 2)\n", "Operands must be numbers.", Code.INVALID_OPERANDS),
        (
            "val t: (Int, Int) = (1, 2, 3)\n",
            "Expected a tuple of 2 elements, found 3.",
            Code.TYPE_MISMATCH,
        ),
    ],
)
def test_checker_diagnostic_branches(
    source: str,
    message: str,
    code: Code,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(source)
    captured = capsys.readouterr()

    assert lox.reporter.had_error is True
    assert message in captured.err
    assert any(item.code is code for item in lox.reporter.batch().diagnostics)


@pytest.mark.parametrize(
    "source",
    [
        "fn f(xs: List[Int] | Nil) -> Int { return 0 }\nf([1])\n",
        'fn f(m: Map[String, Int] | Nil) -> Int { return 0 }\nf({"a": 1})\n',
        "fn f(g: (fn(Int) -> Int) | Nil) -> Int { return 0 }\nf(fn(x) => x)\n",
        "val a: Any = 1\nval b: Any = 2\nprint(a ** b)\n",
        "val a: Any = 1\nprint(a & 2)\n",
        "fn f[T: Num](a: T, b: T) -> T { return a ** b }\nprint(f(2, 3))\n",
    ],
)
def test_union_and_any_contexts_are_clean(source: str) -> None:
    assert check(source).reporter.had_error is False


@pytest.mark.parametrize(
    ("source", "message", "code", "line", "column"),
    [
        (
            'fn f(x: Int) -> Int { return x }\nprint(f("a"))\n',
            "Argument 1: Expected Int, found String.",
            Code.TYPE_MISMATCH,
            2,
            12,
        ),
        (
            "val x = 1\nprint(x.foo)\n",
            "Only instances have properties.",
            Code.TYPE_MISMATCH,
            2,
            9,
        ),
        (
            "val x = 1\nprint(x[0])\n",
            "Only lists and maps can be indexed.",
            Code.INVALID_LIST,
            2,
            8,
        ),
        (
            'raise "boom"\n',
            "Can only raise Exception instances, found String.",
            Code.TYPE_MISMATCH,
            1,
            1,
        ),
        (
            "enum E { A, B }\nfn f(e: E) -> Int {\n  match e { E.A => 1 }\n}\n",
            "Non-exhaustive match; missing E.B.",
            Code.MATCH_EXHAUSTIVENESS,
            3,
            3,
        ),
        (
            "enum E { A }\nfn f(e: E) -> Int {\n  return match e { E.A => 1, E.A => 2 }\n}\n",
            "Unreachable match arm.",
            Code.UNREACHABLE_MATCH,
            3,
            32,
        ),
        (
            "val (a, b) = (1, 2, 3)\n",
            "Destructuring expects 2 values, found 3.",
            Code.ARITY_MISMATCH,
            1,
            6,
        ),
        (
            'val f: fn() -> Int = fn() => "a"\n',
            "Expected Int, found String.",
            Code.TYPE_MISMATCH,
            1,
            27,
        ),
        (
            "var x\n",
            "Can't infer type of 'x'; add an annotation.",
            Code.MISSING_ANNOTATION,
            1,
            5,
        ),
        (
            "for i in 0.0..2 { print(i) }\n",
            "Range bounds must be integers.",
            Code.INVALID_OPERANDS,
            1,
            13,
        ),
        (
            "val t: (Int, Int) = (1, 2)\nprint(t[2])\n",
            "Tuple index 2 out of bounds for length 2.",
            Code.INVALID_LIST,
            2,
            8,
        ),
        (
            "class A[T] {}\nval x: Any = 1\nprint(x is A[Int])\n",
            "is doesn't support type arguments on classes yet.",
            Code.TYPE_ARGUMENTS,
            3,
            9,
        ),
        (
            "val x: Int | String = 1\nprint(x as Bool)\n",
            "Can't cast Int | String to Bool.",
            Code.INVALID_CAST,
            2,
            9,
        ),
        (
            "interface I { fn f() -> Nil { print(g) } }\nvar g = 1\n",
            "Variable 'g' is declared after interface 'I'; declare it before the "
            "interface so the default body can read it.",
            Code.UNDEFINED_NAME,
            1,
            37,
        ),
    ],
)
def test_checker_diagnostic_codes_and_spans(
    source: str,
    message: str,
    code: Code,
    line: int,
    column: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    lox = check(source)
    capsys.readouterr()

    matches = [item for item in lox.reporter.batch().diagnostics if item.code is code]
    assert matches, f"missing {code} in {[item.code for item in lox.reporter.batch().diagnostics]}"
    diagnostic = matches[0]
    assert diagnostic.message == message
    span = diagnostic.span
    assert span is not None
    assert (span.start.line, span.start.column) == (line, column)


def test_later_global_in_interface_default_refuses_in_all_engines(tmp_path: Path) -> None:
    """#564: os quatro canais recusam o default que lê um global declarado depois."""
    case = tmp_path / "iface_global.lx"
    case.write_text(
        "interface I { fn f() -> Nil { print(g) } }\n"
        "var g = 1\n"
        "class C implements I { init() {} }\n"
        "C().f()\n",
        encoding="utf-8",
    )
    message = "Variable 'g' is declared after interface 'I'"
    for args in (
        ("--check", str(case)),
        ("run", str(case)),
        ("run", "--engine=tree", str(case)),
        ("run", "--engine=thir", str(case)),
    ):
        result = run_cli(*args)
        assert result.returncode == 65, (args, result.stderr)
        assert message in result.stderr, (args, result.stderr)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "fn f() -> Int { return g }\nvar g = 7\nprint(f())\n",
            "Variable 'g' is declared after function 'f'; declare it before the "
            "function so the body can read it.",
        ),
        (
            "class C { fn m() -> Int { return g } }\nvar g = 7\nprint(C().m())\n",
            "Variable 'g' is declared after method 'm'; declare it before the method "
            "so the body can read it.",
        ),
        (
            "val f = fn() => g\nvar g = 7\nprint(f())\n",
            "Variable 'g' is declared after the lambda; declare it before the lambda "
            "so its body can read it.",
        ),
        (
            "fn outer() -> Int {\n"
            "  fn inner() -> Int { return g }\n"
            "  return inner()\n"
            "}\n"
            "var g = 7\n"
            "print(outer())\n",
            "Variable 'g' is declared after function 'inner'; declare it before the "
            "function so the body can read it.",
        ),
        (
            "fn f() -> Nil { g = 1 }\nvar g = 0\nf()\nprint(g)\n",
            "Variable 'g' is declared after function 'f'; declare it before the "
            "function so the body can read it.",
        ),
        (
            "fn f() -> Int {\n  var t = (a, b)\n  return t[0]\n}\n"
            "var (a, b) = (7, 8)\nprint(f())\n",
            "Variable 'a' is declared after function 'f'; declare it before the "
            "function so the body can read it.",
        ),
        (
            "val f = fn() -> Any => f\nprint(f())\n",
            "Variable 'f' is not visible to the lambda that reads it; a deferred body "
            "only sees top-level globals declared before the declaration that contains "
            "it.",
        ),
        (
            "val (g, f) = (1, fn() -> Any => g)\nprint(f())\n",
            "Variable 'g' is not visible to the lambda that reads it; a deferred body "
            "only sees top-level globals declared before the declaration that contains "
            "it.",
        ),
    ],
)
def test_unavailable_global_in_deferred_body_refuses_in_all_engines(
    tmp_path: Path, source: str, message: str
) -> None:
    """#574: corpo diferido só lê globais anteriores; posterior ou da própria declaração é fatal."""
    case = tmp_path / "deferred_global.lx"
    case.write_text(source, encoding="utf-8")
    for args in (
        ("--check", str(case)),
        ("run", str(case)),
        ("run", "--engine=tree", str(case)),
        ("run", "--engine=thir", str(case)),
    ):
        result = run_cli(*args)
        assert result.returncode == 65, (args, result.stderr)
        assert message in result.stderr, (args, result.stderr)


def test_later_global_read_accepts_declaration_before_body(tmp_path: Path) -> None:
    """O vizinho válido continua aceito: global declarado antes do corpo diferido."""
    case = tmp_path / "declared_before.lx"
    case.write_text(
        "var g = 7\n"
        "fn f() -> Int { return g }\n"
        "class C { fn m() -> Int { return g } }\n"
        "print(f())\n"
        "print(C().m())\n",
        encoding="utf-8",
    )
    for args in (
        ("--check", str(case)),
        ("run", "--engine=tree", str(case)),
    ):
        result = run_cli(*args)
        assert result.returncode == 0, (args, result.stderr)


def test_top_level_early_global_read_keeps_runtime_channel(tmp_path: Path) -> None:
    """Leitura direta no topo antes da declaração continua rebaixável."""
    case = tmp_path / "top_early.lx"
    case.write_text("print(g)\nvar g = 7\n", encoding="utf-8")
    checked = run_cli("--check", str(case))
    assert checked.returncode == 65, checked.stderr
    assert "Undefined variable 'g'." in checked.stderr, checked.stderr
    runtime = run_cli("run", "--engine=tree", str(case))
    assert runtime.returncode == 70, runtime.stderr
    assert "Undefined variable 'g'." in runtime.stderr, runtime.stderr


@pytest.mark.backend
def test_early_global_and_declared_before_body_in_native_and_thir(tmp_path: Path) -> None:
    """O caminho rebaixável e o vizinho válido se mantêm no nativo e no THIR."""

    def run_process(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ENTRYPOINT), *args],
            cwd=ENTRYPOINT.parent,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    early = tmp_path / "top_early.lx"
    early.write_text("print(g)\nvar g = 7\n", encoding="utf-8")
    for args in (
        ("run", str(early)),
        ("run", "--engine=thir", str(early)),
    ):
        result = run_process(*args)
        assert result.returncode == 70, (args, result.stderr)
        assert "Undefined variable 'g'." in result.stderr, (args, result.stderr)

    accepted = tmp_path / "declared_before.lx"
    accepted.write_text(
        "var g = 7\n"
        "fn f() -> Int { return g }\n"
        "class C { fn m() -> Int { return g } }\n"
        "print(f())\n"
        "print(C().m())\n",
        encoding="utf-8",
    )
    for args in (
        ("run", str(accepted)),
        ("run", "--engine=thir", str(accepted)),
    ):
        result = run_process(*args)
        assert result.returncode == 0, (args, result.stderr)
        assert result.stdout == "7\n7\n", (args, result.stdout, result.stderr)


def test_interface_intersection_meet_is_partial(capsys: pytest.CaptureFixture[str]) -> None:
    """ADR-0176/#567: `is A and is B` não refina para os dois; o meet é `Never`."""
    lox = check(
        "interface A { fn a() -> String }\n"
        "interface B { fn b() -> String }\n"
        "fn f(x: A | B) -> String {\n"
        "  if x is A and x is B {\n"
        "    return x.a()\n"
        "  }\n"
        '  return ""\n'
        "}\n"
    )
    capsys.readouterr()
    messages = [item.message for item in lox.reporter.batch().diagnostics]
    assert messages.count("Only instances have properties.") == 1


@pytest.mark.parametrize(
    ("source", "name", "column"),
    [
        ("class digest {}\n", "digest", 7),
        ("enum process { A }\n", "process", 6),
        ("interface regex_engine {}\n", "regex_engine", 11),
    ],
)
def test_reserved_native_module_name_in_type_declaration(
    source: str,
    name: str,
    column: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Class/enum/interface também são declarações globais reservadas (#403)."""
    lox = check(source)
    capsys.readouterr()

    matches = [item for item in lox.reporter.batch().diagnostics if item.code is Code.RESERVED_NAME]
    assert len(matches) == 1, [item.message for item in matches]
    assert matches[0].message == f"Can't redefine builtin '{name}'."
    span = matches[0].span
    assert span is not None
    assert (span.start.line, span.start.column) == (1, column)


@pytest.mark.parametrize(
    ("source", "message", "line", "column"),
    [
        (
            "fn boom() -> Never {\n  print(1)\n}\n",
            "Function 'boom' returns Never; every path must raise.",
            1,
            4,
        ),
        (
            "class C {\n  fn boom() -> Never {\n    print(1)\n  }\n}\n",
            "Method 'boom' returns Never; every path must raise.",
            2,
            6,
        ),
        (
            "val f = fn() -> Never { 1 }\n",
            "Lambda returns Never; every path must raise.",
            1,
            9,
        ),
    ],
)
def test_never_annotation_requires_raise_on_every_path(
    source: str,
    message: str,
    line: int,
    column: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`Never` segue interno, mas a superfície da anotação é raise-only (#513)."""
    lox = check(source)
    capsys.readouterr()

    items = [item for item in lox.reporter.batch().diagnostics if item.code is Code.RETURN_PATH]
    assert [item.message for item in items] == [message]
    span = items[0].span
    assert span is not None
    assert (span.start.line, span.start.column) == (line, column)


@pytest.mark.parametrize("statement", ["return;", "return 1"])
def test_never_annotation_rejects_return_without_cascade(
    statement: str, capsys: pytest.CaptureFixture[str]
) -> None:
    lox = check(f"fn boom() -> Never {{\n  {statement}\n}}\n")
    capsys.readouterr()

    messages = [item.message for item in lox.reporter.batch().diagnostics]
    assert "Function returning Never can't return." in messages
    assert not any(message.startswith("Expected Never") for message in messages), messages


def test_checker_never_uses_the_semantic_error_fallback() -> None:
    root = Path(__file__).resolve().parents[1]
    package = root / "loxia_core/semantics/checker"
    uses: list[str] = []
    for path in sorted(package.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        uses.extend(
            f"{path.name}:{node.lineno}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr == "SEMANTIC_ERROR"
        )
    assert uses == []


def test_generic_argument_reports_where_the_type_argument_was_bound() -> None:
    """`pair(1, 2.0)`: a nota diz que `T` virou `Int` no argumento 1 (#514)."""
    lox = check("fn pair[T](a: T, b: T) -> Nil { return nil }\npair(1, 2.0)\n")

    errors = [
        item
        for item in lox.reporter.batch().diagnostics
        if item.message == "Expected Int, found Float."
    ]
    assert len(errors) == 1
    origin = [note for note in errors[0].notes if "argument 1" in note]
    assert len(origin) == 1, errors[0].notes
    assert "Type parameter 'T'" in origin[0]
    assert "inferred as Int" in origin[0]


def test_context_bound_type_argument_has_no_argument_origin_note() -> None:
    """O contexto (`val y: String = ...`) liga `T`; ele não é origem de argumento."""
    lox = check("fn id[T](x: T) -> T { return x }\nval y: String = id(1)\n")

    errors = [
        item
        for item in lox.reporter.batch().diagnostics
        if item.message == "Expected String, found Int."
    ]
    assert len(errors) == 1
    assert not any("argument" in note for note in errors[0].notes), errors[0].notes
