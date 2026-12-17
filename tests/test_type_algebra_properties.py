# SPDX-License-Identifier: MIT OR Apache-2.0
"""CHK-HRD.12 (#537): property-based laws of the checker's type algebra.

The strategies generate well-formed `Ty` values across the surface variants. Two
internal variants are excluded: `LiteralSetTy`/`CastViewTy` are erased by `union`
and refused by the THIR serializer. `UnionTy` is built only through `union()` so the
input is canonical; a raw non-canonical union is not a well-formed type.

The strict policy (`any_consistent=False`) is the one whose `assignable` is a
preorder. `Any` and `<error>` are bidirectional compatibility wildcards (error
recovery, class-object rebinding, tuple destructuring from `Any`), not elements of
that preorder, so the transitivity law excludes them and documents the escapes
explicitly. The gradual policy (`any_consistent=True`) intentionally makes `Any`
consistent in both directions and is therefore not transitive; that is asserted as
documented behavior, not silently folded into the strict law.

The pure algebra is exercised with synthetic nominal names (`Box`, `E`, `Prim("Unknown")`)
and without a full checker symbol table; those shapes are structurally valid for the
laws and are not claimed to be checker-reachable programs.
"""

from __future__ import annotations

import json

from hypothesis import given, settings
from hypothesis import strategies as st

from loxia.engine import Loxia
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    BYTES,
    ERROR,
    FLOAT,
    INT,
    NEVER,
    NIL,
    RANGE,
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
    union,
)
from loxia_core.representation import rep_code, same_rep
from loxia_core.semantics.decl_table import ClassInfo, DeclTable, InterfaceInfo
from loxia_core.semantics.invariants import type_vars
from loxia_core.semantics.type_ops import TypeOps
from loxia_core.thir.serialize import _decode_ty, _encode_ty

N_SAMPLES = 150
ALGEBRA = settings(
    max_examples=N_SAMPLES,
    deadline=None,
    derandomize=True,
    print_blob=True,
)

TOKEN = Token(TokenType.IDENTIFIER, "x", None, 1)

# Finite witnesses for type variables: the ids are deliberately disjoint from
# the closed generic functions below, which own their locally bound variable.
TYPE_VARS = (TyVar("T", 0), TyVar("U", 1), TyVar("B", 2, ("I",)))
_GENERIC_VAR = TyVar("G", 1000)
_GENERICS = (
    GenericFnTy("id", (_GENERIC_VAR,), FnTy((_GENERIC_VAR,), _GENERIC_VAR, 1)),
    GenericFnTy("map", (_GENERIC_VAR,), FnTy((ListTy(_GENERIC_VAR),), ListTy(_GENERIC_VAR), 1)),
    GenericFnTy("opt", (_GENERIC_VAR,), FnTy((), union(_GENERIC_VAR, NIL), 0)),
)

_LEAF_OBJECTS: tuple[Ty, ...] = (
    EnumObjectTy("E"),
    ClassObjectTy("A"),
    ClassObjectTy("B"),
    InterfaceTy("I"),
    InterfaceTy("J"),
    NativeModuleTy("math"),
    NativeFnTy("len"),
    ClassTy("A"),
    ClassTy("B"),
    ClassTy("C"),
    ClassTy("D"),
    ClassTy("Box"),
    *_GENERICS,
)


def _make_ops(
    *,
    any_consistent: bool = False,
    errors: list[str] | None = None,
) -> TypeOps:
    """`TypeOps` over a fixed nominal table so transitivity has a real hierarchy.

    `B <: A`, `C <: A` implements `I`, `D <: C` implements `J`; interfaces `I`/`J`
    are nominal. The table never changes, only the policy differs.
    """
    decls = DeclTable()
    decls.classes["A"] = ClassInfo("A", None)
    decls.classes["B"] = ClassInfo("B", "A")
    decls.classes["C"] = ClassInfo("C", "A", interfaces=("I",))
    decls.classes["D"] = ClassInfo("D", "C", interfaces=("J",))
    decls.classes["Box"] = ClassInfo("Box", None)
    decls.interfaces["I"] = InterfaceInfo("I")
    decls.interfaces["J"] = InterfaceInfo("J")

    def report(_token: object, message: str, **_: object) -> None:
        if errors is not None:
            errors.append(message)

    return TypeOps(
        decls,
        any_consistent=any_consistent,
        error=report,
        native_signature=lambda _name: None,
    )


STRICT = _make_ops(any_consistent=False)


def _map_key(allow_wild: bool) -> st.SearchStrategy[Ty]:
    """Well-formed map keys: `String | Int | Bool` (or `Any`, and their union)."""
    keys: list[Ty] = [STRING, INT, BOOL, union(INT, STRING)]
    if allow_wild:
        keys.append(ANY)

    return st.sampled_from(keys)


def _atoms(allow_wild: bool) -> st.SearchStrategy[Ty]:
    prims: list[Ty] = [NEVER, NIL, BOOL, INT, FLOAT, STRING, BYTES, RANGE, Prim("Unknown")]
    if allow_wild:
        prims += [ANY, ERROR]

    return st.one_of(
        st.sampled_from(prims),
        st.sampled_from(TYPE_VARS),
        st.sampled_from(_LEAF_OBJECTS),
    )


def _tuple_ty(items: list[Ty]) -> Ty:
    return TupleTy(tuple(items))


def _box_ty(args: list[Ty]) -> Ty:
    return ClassTy("Box", tuple(args))


def _enum_ty(name: str, args: list[Ty]) -> Ty:
    return EnumTy(name, tuple(args))


def _union_of(members: list[Ty]) -> Ty:
    return union(*members)


def _fn_ty(children: st.SearchStrategy[Ty]) -> st.SearchStrategy[Ty]:
    """Valid `FnTy`: `0 <= min_params <= fixed_params` for both arities."""

    def build(params: tuple[Ty, ...]) -> st.SearchStrategy[Ty]:
        if not params:
            return st.builds(FnTy, st.just(params), children, st.just(0), st.just(False))

        variadic = st.builds(
            FnTy,
            st.just(params),
            children,
            st.integers(min_value=0, max_value=len(params) - 1),
            st.just(True),
        )
        fixed = st.builds(
            FnTy,
            st.just(params),
            children,
            st.integers(min_value=0, max_value=len(params)),
            st.just(False),
        )
        return st.one_of(variadic, fixed)

    return st.lists(children, max_size=2).map(tuple).flatmap(build)


def _ty_strategy(
    *,
    allow_wild: bool,
    include_functions: bool = True,
    max_leaves: int = 4,
) -> st.SearchStrategy[Ty]:
    """Generate well-formed types; `allow_wild=False` drops `Any` and `<error>`."""

    def extend(children: st.SearchStrategy[Ty]) -> st.SearchStrategy[Ty]:
        options: list[st.SearchStrategy[Ty]] = [
            st.builds(ListTy, children),
            st.builds(MapTy, _map_key(allow_wild), children),
            st.builds(_tuple_ty, st.lists(children, max_size=2)),
            st.builds(_box_ty, st.lists(children, max_size=2)),
            st.builds(
                _enum_ty,
                st.sampled_from(["E", "R"]),
                st.lists(children, max_size=2),
            ),
            st.builds(
                _union_of,
                st.lists(children, min_size=1, max_size=2),
            ),
        ]
        if include_functions:
            options.append(_fn_ty(children))

        return st.one_of(options)

    return st.recursive(_atoms(allow_wild), extend, max_leaves=max_leaves)


ALL_TY = _ty_strategy(allow_wild=True, max_leaves=4)
NO_WILD_TY = _ty_strategy(allow_wild=False, max_leaves=4)
UNIFY_TY = _ty_strategy(allow_wild=True, max_leaves=4)
SERIALIZABLE_TY = _ty_strategy(allow_wild=True, max_leaves=4)


# --- union ---------------------------------------------------------------------


@ALGEBRA
@given(ALL_TY, ALL_TY, ALL_TY)
def test_union_is_commutative_and_associative(left: Ty, middle: Ty, right: Ty) -> None:
    assert union(left, middle) == union(middle, left)
    assert union(union(left, middle), right) == union(left, union(middle, right))
    assert union(left, middle, right) == union(union(left, middle), right)


@ALGEBRA
@given(ALL_TY, ALL_TY)
def test_union_is_idempotent_and_deduplicates(left: Ty, right: Ty) -> None:
    canonical = union(left, right)

    assert union(canonical) == canonical
    assert union(canonical, canonical) == canonical
    assert union(left, right, left, right) == canonical


@ALGEBRA
@given(ALL_TY, ALL_TY)
def test_union_canonical_form_has_no_nested_unions_or_duplicates(left: Ty, right: Ty) -> None:
    result = union(left, right)

    if isinstance(result, UnionTy):
        assert all(not isinstance(member, UnionTy) for member in result.members)
        assert len(result.members) == len(set(result.members))
        assert union(*result.members) == result


@ALGEBRA
@given(ALL_TY, ALL_TY)
def test_union_keeps_nil_last_and_order_is_stable(left: Ty, right: Ty) -> None:
    result = union(left, right)

    assert result == union(right, left)
    if isinstance(result, UnionTy):
        if NIL in result.members:
            assert result.members[-1] == NIL
        reversed_result = union(*reversed(result.members))
        assert isinstance(reversed_result, UnionTy)
        assert reversed_result.members == result.members


@ALGEBRA
@given(ALL_TY, ALL_TY)
def test_union_never_is_identity_and_any_absorbs(left: Ty, right: Ty) -> None:
    assert union(NEVER, left) == left
    assert union(left, NEVER) == left
    assert union(ANY, left) == ANY
    assert union(left, ANY) == ANY
    assert union(ANY, union(left, right)) == ANY


# --- assignable (strict algebra) ------------------------------------------------


@ALGEBRA
@given(ALL_TY)
def test_assignable_is_reflexive_in_strict_mode(ty: Ty) -> None:
    assert STRICT.assignable(ty, ty)


@ALGEBRA
@given(NO_WILD_TY, NO_WILD_TY, NO_WILD_TY)
def test_assignable_is_transitive_without_any_or_error(
    expected: Ty, middle: Ty, actual: Ty
) -> None:
    # `Any`/`<error>` are compatibility wildcards, not order elements; see the
    # module docstring and the deterministic wildcard test below.
    if STRICT.assignable(expected, middle) and STRICT.assignable(middle, actual):
        assert STRICT.assignable(expected, actual), (expected, middle, actual)


@ALGEBRA
@given(ALL_TY)
def test_never_is_bottom_and_any_is_top(ty: Ty) -> None:
    assert STRICT.assignable(ANY, ty)
    assert STRICT.assignable(ty, NEVER)
    if ty not in (NEVER, ERROR):
        assert not STRICT.assignable(NEVER, ty)


def test_strict_assignability_rejects_implicit_any_but_gradual_accepts_it() -> None:
    strict = _make_ops(any_consistent=False)
    gradual = _make_ops(any_consistent=True)

    assert strict.assignable(ANY, INT)
    assert not strict.assignable(INT, ANY)
    assert gradual.assignable(INT, ANY)

    # Gradual `Any` consistency is bidirectional by design, so transitivity is
    # deliberately not a law of that policy: Int <- Any <- String, but not Int <- String.
    assert gradual.assignable(INT, ANY)
    assert gradual.assignable(ANY, STRING)
    assert not gradual.assignable(INT, STRING)


def test_strict_any_and_error_are_compatibility_wildcards_not_order_elements() -> None:
    ops = _make_ops(any_consistent=False)
    tuple_ty = TupleTy((INT,))
    class_object = ClassObjectTy("A")

    assert ops.assignable(ANY, INT)
    assert ops.assignable(tuple_ty, ANY)
    assert ops.assignable(class_object, ANY)
    assert not ops.assignable(INT, ANY)

    # `<error>` is compatible in both directions for error recovery.
    assert ops.assignable(ERROR, INT)
    assert ops.assignable(INT, ERROR)

    # Wildcards in the middle break transitivity; the property law excludes them.
    assert ops.assignable(tuple_ty, ANY)
    assert ops.assignable(ANY, INT)
    assert not ops.assignable(tuple_ty, INT)


def test_function_assignability_with_defaults_is_transitive() -> None:
    """Regression: the target's minimum arity must be covered by the source."""
    ops = _make_ops(any_consistent=False)
    one_arg = FnTy((INT,), INT, 1)
    optional_second = FnTy((INT, INT), INT, 0)
    required_second = FnTy((INT, INT), INT, 2)

    assert ops.assignable(one_arg, optional_second)
    assert not ops.assignable(optional_second, required_second)
    assert not ops.assignable(one_arg, required_second)


# --- unify / substitute ---------------------------------------------------------


@ALGEBRA
@given(UNIFY_TY, UNIFY_TY)
def test_unify_success_yields_assignable_substitution(expected: Ty, actual: Ty) -> None:
    bindings: dict[TyVar, Ty] = {}
    if STRICT.unify(expected, actual, bindings, TOKEN):
        substituted_expected = STRICT.substitute(expected, bindings)
        substituted_actual = STRICT.substitute(actual, bindings)
        assert STRICT.assignable(substituted_expected, substituted_actual), (
            expected,
            actual,
            bindings,
            substituted_expected,
            substituted_actual,
        )


@ALGEBRA
@given(UNIFY_TY, UNIFY_TY)
def test_unify_is_deterministic_and_idempotent(expected: Ty, actual: Ty) -> None:
    first: dict[TyVar, Ty] = {}
    second: dict[TyVar, Ty] = {}
    ok = STRICT.unify(expected, actual, first, TOKEN)
    assert STRICT.unify(expected, actual, second, TOKEN) is ok
    assert second == first

    if ok:
        substituted_expected = STRICT.substitute(expected, first)
        substituted_actual = STRICT.substitute(actual, first)
        stable = dict(first)
        assert STRICT.unify(substituted_expected, substituted_actual, stable, TOKEN)
        assert stable == first


@ALGEBRA
@given(UNIFY_TY, UNIFY_TY)
def test_unify_failure_does_not_mutate_bindings(expected: Ty, actual: Ty) -> None:
    initial: dict[TyVar, Ty] = {TYPE_VARS[0]: INT}
    before = dict(initial)
    bindings = dict(initial)

    if not STRICT.unify(expected, actual, bindings, TOKEN):
        assert bindings == before


@ALGEBRA
@given(UNIFY_TY, UNIFY_TY)
def test_unify_bindings_are_closed_and_acyclic(expected: Ty, actual: Ty) -> None:
    bindings: dict[TyVar, Ty] = {}
    if not STRICT.unify(expected, actual, bindings, TOKEN):
        return

    for variable in bindings:
        assert variable not in type_vars(STRICT.substitute(variable, bindings))

    bound = set(bindings)
    substituted_expected = STRICT.substitute(expected, bindings)
    substituted_actual = STRICT.substitute(actual, bindings)
    assert not (bound & set(type_vars(substituted_expected)))
    assert not (bound & set(type_vars(substituted_actual)))


@ALGEBRA
@given(UNIFY_TY)
def test_substitute_without_bindings_is_identity(ty: Ty) -> None:
    assert STRICT.substitute(ty, {}) == ty


def test_occurs_check_rejects_recursive_binding_and_reports_error() -> None:
    errors: list[str] = []
    ops = _make_ops(any_consistent=False, errors=errors)
    variable = TyVar("T", 7)
    bindings: dict[TyVar, Ty] = {}

    assert not ops.unify(variable, ListTy(variable), bindings, TOKEN)
    assert bindings == {}
    assert errors == ["Recursive type inferred for 'T'."]

    assert ops.unify(variable, INT, bindings, TOKEN)
    assert bindings == {variable: INT}
    assert ops.substitute(ListTy(variable), bindings) == ListTy(INT)


def test_unify_failure_rolls_back_partial_bindings() -> None:
    """Regression: a failed retry must not keep the first parameter's binding."""
    ops = _make_ops(any_consistent=False)
    variable = TyVar("T", 8)
    bindings: dict[TyVar, Ty] = {}

    expected = FnTy((variable,), INT, 1)
    actual = FnTy((INT,), STRING, 1)

    assert not ops.unify(expected, actual, bindings, TOKEN)
    assert bindings == {}


def test_unify_rejects_substitution_that_is_not_assignable() -> None:
    """Regression: contravariance in function parameters is not covariant."""
    ops = _make_ops(any_consistent=False)
    variable = TyVar("T", 9)
    bindings: dict[TyVar, Ty] = {}

    expected = FnTy((union(INT, STRING),), variable, 1)
    actual = FnTy((INT,), INT, 1)

    assert not ops.unify(expected, actual, bindings, TOKEN)
    assert bindings == {}


# --- representation / THIR ------------------------------------------------------


@ALGEBRA
@given(SERIALIZABLE_TY, SERIALIZABLE_TY)
def test_same_rep_is_reflexive_symmetric_and_implies_equal_rep_code(left: Ty, right: Ty) -> None:
    assert same_rep(left, left)
    assert same_rep(left, right) == same_rep(right, left)
    if same_rep(left, right):
        assert rep_code(left) == rep_code(right)


@ALGEBRA
@given(SERIALIZABLE_TY, SERIALIZABLE_TY)
def test_same_rep_agrees_with_rep_code_outside_function_pairs(left: Ty, right: Ty) -> None:
    # Function pairs compare their recursive ABI (`fn_abi_compatible`) instead of
    # only the common pointer code; every other pair is literally rep_code equality.
    if not (isinstance(left, FnTy) and isinstance(right, FnTy)):
        assert same_rep(left, right) == (rep_code(left) == rep_code(right))


@ALGEBRA
@given(SERIALIZABLE_TY)
def test_thir_roundtrip_preserves_type_and_representation(ty: Ty) -> None:
    encoded = _encode_ty(ty)
    decoded = _decode_ty(json.loads(json.dumps(encoded)))

    assert decoded == ty, (ty, encoded, decoded)
    assert _encode_ty(decoded) == encoded
    assert rep_code(decoded) == rep_code(ty)
    assert same_rep(decoded, ty)


@ALGEBRA
@given(SERIALIZABLE_TY, SERIALIZABLE_TY)
def test_same_rep_is_coherent_with_thir_roundtrip(left: Ty, right: Ty) -> None:
    decoded_left = _decode_ty(json.loads(json.dumps(_encode_ty(left))))
    decoded_right = _decode_ty(json.loads(json.dumps(_encode_ty(right))))

    assert rep_code(decoded_left) == rep_code(left)
    assert rep_code(decoded_right) == rep_code(right)
    assert same_rep(decoded_left, decoded_right) == same_rep(left, right)


def test_class_token_metadata_is_ignored_by_representation_and_thir() -> None:
    # `ClassTy.token` is parser/LSP metadata (compare=False): equality, machine
    # representation and the THIR contract must not depend on it.
    token = Token(TokenType.IDENTIFIER, "A", None, 1)
    with_token = ClassTy("A", (), token)
    without_token = ClassTy("A")

    assert with_token == without_token
    assert rep_code(with_token) == rep_code(without_token)
    assert same_rep(with_token, without_token)
    assert _encode_ty(with_token) == _encode_ty(without_token)
    decoded = _decode_ty(json.loads(json.dumps(_encode_ty(with_token))))
    assert decoded == with_token


def _check_codes(source: str) -> list[str]:
    lox = Loxia(max_errors=0)
    lox.use_file("case.lx")
    lox.check(source, emit=False)
    return [diagnostic.code.value for diagnostic in lox.reporter.batch().diagnostics]


def test_checker_rejects_default_arity_mismatch_in_function_assignment() -> None:
    source = """
    fn opt(a: Int, b: Int = 1) -> Int { return a + b }
    fn req(a: Int, b: Int) -> Int { return a + b }
    var f = opt
    f = req
    print(f(1, 2))
    """
    lox = Loxia(max_errors=0)
    lox.use_file("case.lx")
    lox.check(source, emit=False)
    diagnostics = lox.reporter.batch().diagnostics

    assert [diagnostic.code.value for diagnostic in diagnostics] == ["E3001"]
    assert diagnostics[0].message == (
        "Expected fn(Int, Int) -> Int, found fn(Int, Int) -> Int. "
        "The expected type accepts 1 to 2 arguments; the found type requires 2 arguments."
    )


def test_checker_rejects_non_assignable_unification_result() -> None:
    source = """
    fn ignore[T](f: fn(Int | String) -> T) -> Nil { return nil }
    fn g(x: Int) -> Int { return x }
    ignore(g)
    """
    assert "E3001" in _check_codes(source)
