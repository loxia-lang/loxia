# SPDX-License-Identifier: MIT OR Apache-2.0
"""Representação de máquina e teste de tipo de função em runtime (ADR-0147)."""

from __future__ import annotations

from types import SimpleNamespace

from loxia_core.execution.type_test import matches_type
from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    BYTES,
    FLOAT,
    INT,
    NIL,
    RANGE,
    STRING,
    ClassObjectTy,
    ClassTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    NativeFnTy,
    NativeModuleTy,
    TupleTy,
    TyVar,
    UnionTy,
)
from loxia_core.representation import _fn_abi_compatible, _rep_code, same_rep


def test_rep_code_covers_scalars_pointers_and_unions() -> None:
    assert _rep_code(ANY) == 0
    assert _rep_code(INT) == 1
    assert _rep_code(FLOAT) == 2
    assert _rep_code(BOOL) == 3
    assert _rep_code(NIL) == 4
    for ty in (
        STRING,
        BYTES,
        RANGE,
        ListTy(INT),
        MapTy(STRING, INT),
        TupleTy((INT,)),
        ClassTy("C"),
        ClassObjectTy("C"),
        InterfaceTy("I"),
        EnumTy("E"),
        FnTy((INT,), INT, 1),
    ):
        assert _rep_code(ty) == 5
    assert _rep_code(UnionTy((INT, NIL))) == 101
    assert _rep_code(UnionTy((STRING, NIL))) == 5
    assert _rep_code(UnionTy((INT, STRING))) == 0
    assert _rep_code(UnionTy((INT, NIL, STRING))) == 0


def test_same_rep_compares_scalars_optionals_and_pointers() -> None:
    assert same_rep(INT, INT)
    assert not same_rep(INT, FLOAT)
    assert same_rep(STRING, ListTy(INT))
    assert same_rep(UnionTy((INT, NIL)), UnionTy((INT, NIL)))
    assert not same_rep(UnionTy((INT, NIL)), UnionTy((FLOAT, NIL)))
    assert same_rep(UnionTy((STRING, NIL)), UnionTy((ListTy(INT), NIL)))
    assert same_rep(ClassObjectTy("C"), ClassTy("C"))
    assert not same_rep(ClassObjectTy("C"), ANY)
    assert not same_rep(ANY, INT)


def test_compile_time_only_types_have_no_runtime_rep() -> None:
    """`NativeFnTy`/`NativeModuleTy`/`GenericFnTy` never reach runtime.

    They are not runtime values, so they get no pointer code of their own; they stay
    at the `Any` fallback (0). `ClassObjectTy`, by contrast, is a class *value* and is
    pointer code 5.
    """
    variable = TyVar("T", 1)
    generic = GenericFnTy("id", (variable,), FnTy((variable,), variable, 1))
    assert _rep_code(NativeFnTy("len")) == 0
    assert _rep_code(NativeModuleTy("math")) == 0
    assert _rep_code(generic) == 0


def test_same_rep_function_signatures_are_abi_compatible() -> None:
    int_fn = FnTy((INT,), INT, 1)
    any_fn = FnTy((ANY,), INT, 1)
    assert same_rep(int_fn, int_fn)
    assert not same_rep(any_fn, int_fn)
    assert same_rep(FnTy((INT,), INT, 0), int_fn)
    assert not same_rep(FnTy((INT,), INT, 1, True), int_fn)
    assert not same_rep(FnTy((INT,), FLOAT, 1), int_fn)


def test_fn_abi_compatible_rejects_arity_mismatch() -> None:
    two = FnTy((INT, INT), INT, 2)
    one = FnTy((INT,), INT, 1)
    assert not _fn_abi_compatible(two, one)
    assert not _fn_abi_compatible(one, two)


def test_matches_type_function_value() -> None:
    fn = FnTy((INT,), INT, 1)
    value = SimpleNamespace(fn_type=fn)
    assign = lambda expected, actual: expected == actual  # noqa: E731
    assert matches_type(value, fn, None, assign, same_rep)
    assert not matches_type(value, FnTy((STRING,), INT, 1), None, assign, same_rep)
    assert not matches_type(value, fn, None, lambda e, a: False, same_rep)
    assert not matches_type(value, fn, None, assign, lambda left, right: False)
    assert not matches_type(object(), fn, None, assign, same_rep)
    assert not matches_type(value, fn, None, None, None)


def test_same_rep_defaults_require_every_parameter() -> None:
    defaults = FnTy((INT, INT), INT, 1)
    full = FnTy((INT, INT), INT, 2)
    one = FnTy((INT,), INT, 1)
    assert same_rep(defaults, full)
    assert not same_rep(defaults, one)
    assert not same_rep(one, defaults)


def test_same_rep_nested_function_uses_recursive_abi() -> None:
    outer = FnTy((FnTy((INT,), INT, 1),), INT, 1)
    outer_any = FnTy((FnTy((ANY,), INT, 1),), INT, 1)
    assert same_rep(outer, outer)
    assert not same_rep(outer, outer_any)
