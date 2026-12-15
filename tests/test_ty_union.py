# SPDX-License-Identifier: MIT OR Apache-2.0
"""CHK-P0.1 (#510): forma canônica de `UnionTy`.

`union()` achata, deduplica e ordena os membros por uma chave total estável, com `Nil`
por último. A equivalência de tipos passa a ser uma congruência: `List[String | Int]` é
igual a `List[Int | String]`, então a ordem da anotação não vaza para `display`, para o
diagnóstico nem para a chave de monomorfização.
"""

from __future__ import annotations

import itertools

import pytest

from loxia.engine import Loxia
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    FLOAT,
    INT,
    NEVER,
    NIL,
    STRING,
    ClassObjectTy,
    ClassTy,
    EnumObjectTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    NativeFnTy,
    NativeModuleTy,
    Prim,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    display,
    union,
)
from loxia_core.semantics.decl_table import DeclTable
from loxia_core.semantics.type_ops import TypeOps

# Um exemplar de cada variante de `Ty` (a chave de ordenação precisa cobrir todas).
FIXTURE: tuple[Ty, ...] = (
    INT,
    STRING,
    NIL,
    BOOL,
    FLOAT,
    ListTy(INT),
    MapTy(STRING, INT),
    TupleTy((INT, STRING)),
    ClassTy("A"),
    ClassTy("Box", (INT,)),
    EnumTy("E"),
    EnumObjectTy("E"),
    ClassObjectTy("A"),
    InterfaceTy("I"),
    NativeModuleTy("Int"),
    NativeFnTy("len"),
    FnTy((INT,), STRING, 1),
    TyVar("T", 1),
    GenericFnTy("f", (TyVar("T", 2),), FnTy((TyVar("T", 2),), TyVar("T", 2), 1)),
    Prim("Unknown"),
)

# Subconjunto pequeno para exaustão por permutação.
PERMUTATION_FIXTURE: tuple[Ty, ...] = (
    INT,
    STRING,
    NIL,
    BOOL,
    ListTy(INT),
    ClassTy("A"),
)


def _type_ops() -> TypeOps:
    return TypeOps(
        DeclTable(),
        any_consistent=False,
        error=lambda *args, **kwargs: None,
        native_signature=lambda name: None,
    )


def _check(source: str) -> Loxia:
    lox = Loxia(max_errors=0)
    lox.use_file("union.lx")
    lox.check(source, emit=False)
    return lox


def _diagnostics(source: str) -> tuple[tuple[str, str, tuple[int, int, int, int]], ...]:
    lox = _check(source)
    rows: list[tuple[str, str, tuple[int, int, int, int]]] = []
    for item in lox.reporter.batch().diagnostics:
        span = item.span
        assert span is not None
        start, end = span.start, span.end
        assert start.line is not None and start.column is not None
        assert end.line is not None and end.column is not None
        rows.append(
            (
                item.code.name,
                item.message,
                (start.line, start.column, end.line, end.column),
            )
        )
    return tuple(rows)


# --- congruência: List/Map comparam elementos com `==` -------------------------


def test_list_union_equality_is_order_independent() -> None:
    left = ListTy(union(STRING, INT))
    right = ListTy(union(INT, STRING))

    assert left == right
    assert display(left) == display(right) == "List[Int | String]"


def test_list_union_is_assignable_both_ways() -> None:
    ops = _type_ops()
    left = ListTy(union(STRING, INT))
    right = ListTy(union(INT, STRING))

    assert ops.assignable(right, left)
    assert ops.assignable(left, right)


@pytest.mark.parametrize(
    "source",
    [
        'val a: List[String | Int] = ["x", 1]\nval b: List[Int | String] = a\n',
        'val a: List[Int | String] = [1, "x"]\nval b: List[String | Int] = a\n',
        "val a: List[String | Int] = []\nval b: List[Int | String] = a\n",
    ],
)
def test_checker_accepts_permuted_list_union(source: str) -> None:
    assert _check(source).reporter.batch().diagnostics == ()
    assert _check(source).last_checker is not None


def test_map_union_equality_is_order_independent() -> None:
    left = MapTy(STRING, union(INT, NIL))
    right = MapTy(STRING, union(NIL, INT))

    assert left == right
    assert _type_ops().assignable(left, right)


# --- ordem total, `Nil` por último e invariância por permutação ----------------


def test_every_permutation_produces_the_same_union() -> None:
    expected = union(*PERMUTATION_FIXTURE)

    assert isinstance(expected, UnionTy)
    assert display(expected) == "Bool | Int | String | List[Int] | A | Nil"
    for permutation in itertools.permutations(PERMUTATION_FIXTURE):
        actual = union(*permutation)
        assert actual == expected
        assert display(actual) == display(expected)


def test_nil_is_always_last() -> None:
    assert union(NIL, INT) == union(INT, NIL)
    assert display(union(NIL, INT)) == "Int | Nil"
    assert display(union(ClassTy("A"), NIL)) == "A | Nil"
    assert display(union(NIL, INT, STRING)) == "Int | String | Nil"
    assert display(union(STRING, NIL)) == "String | Nil"


def test_every_variant_has_a_total_order() -> None:
    # Se alguma variante não tiver chave, `union` levanta `TypeError` aqui.
    canonical = union(*FIXTURE)
    assert isinstance(canonical, UnionTy)
    assert len(canonical.members) == len(FIXTURE)
    for permutation in itertools.permutations(FIXTURE, 2):
        left, right = permutation
        assert union(left, right) == union(right, left)
        assert display(union(left, right)) == display(union(right, left))


def test_class_token_metadata_does_not_affect_order() -> None:
    token = Token(TokenType.IDENTIFIER, "A", None, 1)
    with_token = ClassTy("A", (), token)
    without_token = ClassTy("A")

    assert with_token == without_token
    assert union(with_token, INT) == union(INT, without_token)


# --- achatamento, dedupe e idempotência ---------------------------------------


def test_union_flattens_nested_unions() -> None:
    nested = UnionTy((BOOL, UnionTy((INT, UnionTy((STRING,)))), INT))

    assert union(nested) == union(INT, STRING, BOOL)
    assert display(union(nested)) == "Bool | Int | String"


def test_union_is_idempotent_and_dedupes() -> None:
    canonical = union(INT, STRING, NIL)
    assert isinstance(canonical, UnionTy)

    assert union(canonical) == canonical
    assert union(*canonical.members) == canonical
    assert union(INT, INT, STRING, INT) == union(INT, STRING)
    only_three = union(INT, STRING, NIL)
    assert isinstance(only_three, UnionTy)
    assert len(only_three.members) == 3


def test_union_is_commutative_and_associative() -> None:
    sample = (INT, STRING, NIL, ListTy(INT), ClassTy("A"), FnTy((INT,), STRING, 1))

    for left, middle, right in itertools.product(sample, repeat=3):
        assert union(left, middle) == union(middle, left)
        assert union(union(left, middle), right) == union(left, union(middle, right))
        assert union(left, middle, right) == union(union(left, middle), right)


# --- `Any` absorve e `Never` é identidade -------------------------------------


def test_any_absorbs_the_union() -> None:
    assert union(ANY, INT) is ANY
    assert union(INT, ANY) is ANY
    assert union(UnionTy((INT, ANY))) is ANY
    assert union(NIL, UnionTy((ANY, STRING))) is ANY


def test_never_is_skipped() -> None:
    assert union(NEVER) is NEVER
    assert union(NEVER, INT) == INT
    assert union(INT, NEVER, STRING) == union(INT, STRING)
    assert union(UnionTy((NEVER, INT))) == INT
    assert union(UnionTy((INT, NEVER)), UnionTy((STRING, NEVER))) == union(INT, STRING)


# --- o único ponto de normalização --------------------------------------------


def test_substitute_returns_a_canonical_union() -> None:
    variable = TyVar("T", 1)
    source = UnionTy((variable, STRING))

    result = _type_ops().substitute(source, {variable: INT})

    assert result == union(STRING, INT)
    assert display(result) == "Int | String"


def test_intersect_returns_a_canonical_union() -> None:
    ops = _type_ops()

    result = ops.intersect_types(UnionTy((STRING, INT)), union(INT, STRING))

    assert isinstance(result, UnionTy)
    assert result.members == (INT, STRING)
    assert display(result) == "Int | String"


# --- diagnóstico idêntico ao permutar a anotação ------------------------------


def test_permuted_annotation_yields_identical_diagnostics() -> None:
    sources = [
        f"val a: {' | '.join(members)} = true\n"
        for members in itertools.permutations(("String", "Int", "Nil"))
    ]
    diagnostics = [_diagnostics(source) for source in sources]

    assert diagnostics[0]
    assert all(item == diagnostics[0] for item in diagnostics)
    code, message, span = diagnostics[0][0]
    assert code == "TYPE_MISMATCH"
    assert message == "Expected Int | String | Nil, found Bool."
    assert span == (1, 5, 1, 6)
