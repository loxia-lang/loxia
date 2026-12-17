# SPDX-License-Identifier: MIT OR Apache-2.0
"""Single lexical-scope authority shared by resolver and checker (CHK-ARQ.6, #529)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.execution.interpreter import Interpreter
from loxia_core.frontend.expr import Variable
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import BOOL, INT, STRING
from loxia_core.semantics.check_result import CheckDiagnostic
from loxia_core.semantics.checker import Checker
from loxia_core.semantics.resolver import Resolver
from loxia_core.semantics.scope_environment import GLOBAL_SCOPE, ScopeEnvironment

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "loxia_core" / "semantics" / "checker"


def test_checker_has_no_parallel_scope_stack() -> None:
    """The checker owns no `_scopes`/`_decl_tokens` stack and no `_find_decl` walk."""
    offenders: list[str] = []
    for path in sorted(CHECKER.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in {"_scopes", "_decl_tokens"}:
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}: .{node.attr}")
            if isinstance(node, ast.FunctionDef) and node.name == "_find_decl":
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}: def _find_decl")
    assert not offenders, "checker kept a parallel scope stack:\n" + "\n".join(offenders)


def test_engine_passes_the_resolved_scope_environment_to_every_checker() -> None:
    tree = ast.parse((ROOT / "loxia" / "engine.py").read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "Checker"
    ]
    assert calls
    for call in calls:
        keywords = {keyword.arg: ast.unparse(keyword.value) for keyword in call.keywords}
        assert keywords.get("scope_environment") == "resolver.scope_environment", ast.unparse(call)


def test_scope_environment_keys_declarations_by_token_identity() -> None:
    """Structurally equal tokens re-parsed from modules are distinct declaration sites."""
    environment = ScopeEnvironment()
    first = environment.new_scope(0, "first")
    second = environment.new_scope(0, "second")
    token_one = Token(TokenType.IDENTIFIER, "e", None, 4, 11, 61, file="m.lx")
    token_two = Token(TokenType.IDENTIFIER, "e", None, 4, 11, 61, file="m.lx")
    assert token_one == token_two

    environment.record_declaration(token_one, first, "e")
    environment.record_declaration(token_two, second, "e")

    assert environment.declaration_key(token_one) == (first, "e")
    assert environment.declaration_key(token_two) == (second, "e")


def test_scope_environment_rejects_unanchored_scopes_and_tracks_activation() -> None:
    environment = ScopeEnvironment()
    marker = object()
    scope_id = environment.new_scope(0, marker)

    with pytest.raises(LookupError):
        environment.enter_scope(object())
    assert environment.enter_scope(marker) == scope_id
    assert environment.in_local_scope()
    environment.set_local_type((scope_id, "x"), INT)
    assert environment.declared_type((scope_id, "x")) == INT

    assert environment.leave_scope() == scope_id
    assert not environment.in_local_scope()
    assert not environment.is_scope_active(scope_id)
    assert "x" not in environment.active_local_names()
    assert environment.declared_type((scope_id, "x")) == INT
    with pytest.raises(LookupError):
        environment.leave_scope()


def test_scope_environment_lookup_visible_uses_the_resolver_scope_chain() -> None:
    environment = ScopeEnvironment()
    outer = environment.new_scope(GLOBAL_SCOPE, "outer")
    inner = environment.new_scope(outer, "inner")
    environment.define_global("g", INT)
    environment.set_local_type((outer, "x"), STRING)

    assert environment.lookup_visible(inner, "x") == (outer, "x")
    assert environment.lookup_visible(inner, "g") == (GLOBAL_SCOPE, "g")
    assert environment.lookup_visible(inner, "missing") is None

    environment.set_local_type((inner, "x"), INT)
    assert environment.lookup_visible(inner, "x") == (inner, "x")


def test_scope_environment_active_names_include_implicit_ancestor_names() -> None:
    environment = ScopeEnvironment()
    outer = environment.new_scope(GLOBAL_SCOPE, "method")
    inner = environment.new_scope(outer, "block")
    environment.record_scope_name(outer, "this")
    environment.set_local_type((inner, "x"), INT)

    assert environment.enter_scope("block") == inner
    assert environment.active_local_names() == {"this", "x"}
    environment.leave_scope()
    assert environment.active_local_names() == set()


def _check(source: str) -> tuple[Interpreter, Resolver, Checker]:
    reporter = ErrorReporter()
    interpreter = Interpreter(reporter)
    statements = Parser(Scanner(source, reporter).scan_tokens(), reporter=reporter).parse()
    assert statements is not None
    assert not reporter.had_error
    resolver = Resolver(interpreter, reporter)
    resolver.resolve(statements)
    assert not reporter.had_error
    checker = Checker(
        source_file="scopes.lx",
        scope_environment=resolver.scope_environment,
    )
    result = checker.check(statements)
    assert not result.diagnostics, result.diagnostics
    return interpreter, resolver, checker


def test_checker_types_follow_the_resolver_binding_sites_and_depths() -> None:
    source = """\
val x: Int = 1
fn f() -> String {
  val x: String = "a"
  {
    val x: Bool = true
    print(x)
  }
  print(x)
  return x
}
fn g() -> Int {
  val y: Int = 2
  {
    {
      print(y)
    }
  }
  return y
}
print(x + 1)
"""
    interpreter, resolver, checker = _check(source)
    environment = resolver.scope_environment
    assert checker._scope_environment is environment

    variables = [node for node in checker.types if isinstance(node, Variable)]
    by_site: dict[tuple[int, str], list[Variable]] = {}
    for variable in variables:
        by_site.setdefault((variable.name.line, variable.name.lexeme), []).append(variable)

    def only(line: int, name: str = "x") -> Variable:
        (variable,) = by_site[(line, name)]
        return variable

    expected_types = {6: BOOL, 8: STRING, 9: STRING, 20: INT}
    for line, expected in expected_types.items():
        variable = only(line)
        assert checker.types[variable] == expected
        assert checker.storage_types[variable] == expected

    inner_x = only(6)
    outer_x = only(8)
    returned_x = only(9)
    global_x = only(20)
    assert environment.binding(inner_x) != environment.binding(outer_x)
    assert environment.binding(outer_x) == environment.binding(returned_x)
    assert environment.binding(global_x) is None
    for variable, expected in (
        (inner_x, BOOL),
        (outer_x, STRING),
        (returned_x, STRING),
    ):
        key = environment.binding(variable)
        assert key is not None
        assert environment.declared_type(key) == expected

    deep_y = only(15, "y")
    returned_y = only(18, "y")
    assert interpreter.locals[deep_y] == 2
    assert interpreter.locals[returned_y] == 0
    key = environment.binding(deep_y)
    assert key is not None and environment.binding(returned_y) == key
    assert environment.declared_type(key) == INT
    assert checker.types[deep_y] == INT
    assert checker.types[returned_y] == INT


def _check_diagnostics(source: str) -> tuple[CheckDiagnostic, ...]:
    reporter = ErrorReporter()
    interpreter = Interpreter(reporter)
    statements = Parser(Scanner(source, reporter).scan_tokens(), reporter=reporter).parse()
    assert statements is not None
    assert not reporter.had_error
    resolver = Resolver(interpreter, reporter)
    resolver.resolve(statements)
    assert not reporter.had_error
    checker = Checker(
        source_file="scopes.lx",
        scope_environment=resolver.scope_environment,
    )
    return checker.check(statements).diagnostics


def test_initializer_sees_enclosing_local_when_same_name_is_being_declared() -> None:
    source = """\
fn f() -> Nil {
  var x: String = "outer"
  {
    var x: String = (x = "new")
    print(x)
  }
  return nil
}
print(f())
"""
    diagnostics = _check_diagnostics(source)
    assert [diagnostic.code for diagnostic in diagnostics] == []


def test_lambda_initializer_sees_enclosing_local_for_shadowed_name() -> None:
    source = """\
fn h() -> Int {
  val x: String = "outer"
  {
    val x: Int = fn() => x
    return 1
  }
}
print(h())
"""
    diagnostics = _check_diagnostics(source)
    assert [diagnostic.code for diagnostic in diagnostics] == [Code.TYPE_MISMATCH]
    assert "fn() -> String" in diagnostics[0].message


def _undefined_diagnostic(source: str) -> CheckDiagnostic:
    diagnostics = [
        diagnostic
        for diagnostic in _check_diagnostics(source)
        if diagnostic.code is Code.UNDEFINED_NAME
    ]
    assert len(diagnostics) == 1, diagnostics
    return diagnostics[0]


def test_suggestions_include_this_super_only_when_the_scope_has_them() -> None:
    no_super = """\
class A {
  fn f() -> Nil {
    val s: Int = supr
    return nil
  }
}
"""
    assert _undefined_diagnostic(no_super).help is None

    with_super = """\
class B {}
class A(B) {
  fn f() -> Nil {
    val s: Int = supr
    return nil
  }
}
"""
    assert _undefined_diagnostic(with_super).help == "did you mean 'super'?"

    interface = """\
interface I {
  fn f() -> Int { return supr }
}
"""
    assert _undefined_diagnostic(interface).help is None

    method = """\
class A {
  fn f() -> Nil {
    val s: Int = thi
    return nil
  }
}
"""
    assert _undefined_diagnostic(method).help == "did you mean 'this'?"
