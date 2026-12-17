# SPDX-License-Identifier: MIT OR Apache-2.0
"""Invariantes do checker em debug (CHK-HRD.6, issue #515)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from loxia.engine import Loxia
from loxia_core.frontend import expr as ast_expr
from loxia_core.frontend.stmt import Stmt
from loxia_core.frontend.ty import (
    ERROR,
    INT,
    STRING,
    FnTy,
    GenericFnTy,
    ListTy,
    MapTy,
    TupleTy,
    TyVar,
    union,
)
from loxia_core.semantics.checker import Checker
from loxia_core.semantics.invariants import (
    assert_closed_substitution,
    assert_no_error_type,
    assert_published,
    assert_refinement_join,
    assert_refinement_key,
    assert_refinement_state,
    assert_substitution_closed,
    assert_unify_binding,
    iter_statements,
    missing_type_nodes,
)
from loxia_core.semantics.resolver import Resolver

PROGRAM = """
fn id[T](x: T) -> T { return x; }
fn take(xs: List[Int]) -> Nil {}
val n = id(1);
val s = id("x");
val l = [1, 2];
val t = (1, "a");
val f = fn(x: Int) -> Int => x + 1;
val m = match (n) { 1 => "um", _ => "outro" };
take(l);
print(f(n));
"""


@dataclass(frozen=True)
class Checked:
    statements: list[Stmt]
    checker: Checker


def check(source: str) -> Checked:
    """Resolve e checa a árvore parseada uma única vez (identidade dos nós)."""
    lox = Loxia(max_errors=0)
    lox.use_file("invariants.lx")
    parsed = lox.parse_file(source)
    assert parsed is not None
    statements = parsed[1]
    resolver = Resolver(lox.interpreter, lox.reporter)
    resolver.resolve(statements)
    assert not lox.reporter.had_error
    checker = Checker(
        captured_mutables=resolver.captured_mutables,
        captured_globals=resolver.captured_global_names,
        scope_environment=resolver.scope_environment,
        source_index=lox.last_source_index,
        source_file="invariants.lx",
        entry_file="invariants.lx",
    )
    result = checker.check(statements)
    assert not result.diagnostics
    return Checked(statements, checker)


def test_valid_program_is_total_and_passes_the_helpers() -> None:
    checked = check(PROGRAM)
    missing = missing_type_nodes(
        checked.statements,
        checked.checker.types,
        checked.checker.storage_types,
    )
    assert missing == []
    for expression in checked.checker.types:
        assert_published(expression, checked.checker.types, checked.checker.storage_types)
    statements = list(iter_statements(checked.statements))
    assert checked.statements[0] in statements
    assert len(statements) > len(checked.statements)


@pytest.mark.parametrize(
    "key",
    [
        0,
        (0, "x"),
        ("0", "x", ()),
        (0, "", ()),
        (0, "x", []),
        (0, "x", (("bogus", "n"),)),
        (0, "x", (("field", 1),)),
        (0, "x", (("field", ""),)),
        (0, "x", (("index", "nope"),)),
        (0, "x", (("index", (1, 2)),)),
    ],
)
def test_malformed_refinement_key_is_rejected(key: object) -> None:
    with pytest.raises(AssertionError):
        assert_refinement_key(key)


def test_well_formed_refinement_state_is_accepted() -> None:
    assert_refinement_state(
        {
            (0, "x", ()): INT,
            (0, "m", (("index", ("int", 1)),)): STRING,
            (-1, "this", (("field", "n"),)): INT,
        }
    )


def test_refinement_state_rejects_bad_key_or_value() -> None:
    with pytest.raises(AssertionError):
        assert_refinement_state({(0, "x", (("field", 1),)): INT})
    with pytest.raises(AssertionError, match="must be a Ty"):
        assert_refinement_state({(0, "x", ()): object()})


def test_join_result_must_come_from_both_inputs() -> None:
    key = (0, "x", ())
    other = (0, "y", ())
    left = {key: INT, other: INT}
    right = {key: INT}
    assert_refinement_join(left, right, {key: INT})
    with pytest.raises(AssertionError, match="keys absent from an input"):
        assert_refinement_join(left, right, {other: INT})


def test_unbound_type_var_is_rejected() -> None:
    variable = TyVar("T", 1)
    assert_closed_substitution(INT)
    assert_closed_substitution(ListTy(variable), bound=(variable,))
    generic = GenericFnTy("id", (variable,), FnTy((variable,), variable, 1))
    assert_closed_substitution(generic, bound=(variable,))
    with pytest.raises(AssertionError, match="unbound type variable"):
        assert_closed_substitution(ListTy(variable))
    with pytest.raises(AssertionError, match="unbound type variable"):
        assert_closed_substitution(FnTy((variable,), INT, 1))
    with pytest.raises(AssertionError, match="unbound type variable"):
        assert_closed_substitution(generic)


def test_error_type_is_rejected_where_it_is_illegal() -> None:
    assert_no_error_type(INT)
    with pytest.raises(AssertionError, match="<error>"):
        assert_no_error_type(ERROR)
    with pytest.raises(AssertionError, match="<error>"):
        assert_no_error_type(ListTy(ERROR))
    with pytest.raises(AssertionError, match="<error>"):
        assert_no_error_type(FnTy((ERROR,), INT, 1))
    with pytest.raises(AssertionError, match="<error>"):
        assert_no_error_type(TupleTy((INT, ERROR)))
    with pytest.raises(AssertionError, match="<error>"):
        assert_no_error_type(MapTy(INT, ERROR))
    with pytest.raises(AssertionError, match="<error>"):
        assert_no_error_type(union(INT, ERROR))


def test_substitution_must_close_the_bound_variables() -> None:
    variable = TyVar("T", 2)
    assert_substitution_closed(ListTy(variable), {variable: INT}, ListTy(INT))
    with pytest.raises(AssertionError, match="bound type variable"):
        assert_substitution_closed(ListTy(variable), {variable: INT}, ListTy(variable))


def test_unify_binding_is_not_recursive() -> None:
    variable = TyVar("T", 3)
    assert_unify_binding(variable, INT)
    with pytest.raises(AssertionError, match="itself"):
        assert_unify_binding(variable, variable)
    with pytest.raises(AssertionError, match="containing it"):
        assert_unify_binding(variable, ListTy(variable))


def test_published_requires_both_maps() -> None:
    expression = ast_expr.Literal(1)
    with pytest.raises(AssertionError, match="missing from types"):
        assert_published(expression, {}, {})
    with pytest.raises(AssertionError, match="missing from storage_types"):
        assert_published(expression, {expression: INT}, {})


def test_list_and_map_literals_in_expected_position_are_published() -> None:
    """#516: `_check` publica o literal mesmo sem passar por `_infer`."""
    checked = check(
        """
        fn take(xs: List[Int], m: Map[String, Int]) -> Nil {}
        take([1, 2], {"a": 1});
        val inferred = [[1], [2, 3]];
        """
    )
    missing = missing_type_nodes(
        checked.statements,
        checked.checker.types,
        checked.checker.storage_types,
    )
    assert missing == []
    literals = [
        expression
        for expression in checked.checker.types
        if isinstance(expression, (ast_expr.ListLiteral, ast_expr.MapLiteral))
    ]
    assert len(literals) == 5


def test_missing_type_nodes_reports_a_forgotten_publication() -> None:
    """Um `_check` que esquece de publicar é pego pela varredura, não pelo THIR."""
    checked = check(
        """
        fn take(xs: List[Int]) -> Nil {}
        take([1, 2]);
        """
    )
    literal = next(
        expression
        for expression in checked.checker.types
        if isinstance(expression, ast_expr.ListLiteral)
    )
    types = dict(checked.checker.types)
    del types[literal]
    missing = missing_type_nodes(checked.statements, types, checked.checker.storage_types)
    assert missing == [literal]
