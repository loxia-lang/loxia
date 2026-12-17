# SPDX-License-Identifier: MIT OR Apache-2.0
"""Verificador do THIR (CHK-HRD.4/#531): corpus aceito, corrupções e registro de tipos."""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import fields, is_dataclass, replace
from pathlib import Path
from typing import Any, cast

import pytest

from loxia.engine import Loxia
from loxia_core.frontend.ty import (
    ERROR,
    INT,
    INTERNAL_TY_NAMES,
    STRING,
    CastViewTy,
    FnTy,
    GenericFnTy,
    ListTy,
    LiteralSetTy,
    Prim,
    Ty,
    TyVar,
)
from loxia_core.semantics.check_mode import CheckMode
from loxia_core.thir import model as m
from loxia_core.thir.verify import (
    INTERNAL_TY_CLASSES,
    KNOWN_TY_CLASSES,
    ThirVerificationError,
    collect_problems,
    verify_thir,
)
from tests.corpus_manifest import LEVELS
from tests.thir_support import ROOT, module_for, module_for_case, module_for_source

Transform = Callable[[object], object]

LEVEL_CASES = sorted({case for level in LEVELS.values() for case in level})
STD_FILES = sorted((ROOT / "std").glob("*.lx"))
EXAMPLE_FILES = sorted((ROOT / "examples").rglob("*.lx"))


def _module(source: str) -> m.TModule:
    return module_for_source(source, source_path="case.lx")


def _rebuild(value: object, change: Transform) -> object:
    """Reconstrói dataclasses/containers aplicando `change` a cada nó (de baixo para cima)."""
    if isinstance(value, tuple):
        rebuilt: object = tuple(_rebuild(item, change) for item in value)
    elif isinstance(value, list):
        rebuilt = [_rebuild(item, change) for item in value]
    elif is_dataclass(value) and not isinstance(value, type):
        constructor = cast(Any, type(value))
        rebuilt = constructor(
            **{item.name: _rebuild(getattr(value, item.name), change) for item in fields(value)}
        )
    else:
        rebuilt = value
    return change(rebuilt)


def _corrupt(module: m.TModule, change: Transform) -> m.TModule:
    result = _rebuild(module, change)
    assert isinstance(result, m.TModule)
    return result


def _codes(module: m.TModule) -> list[str]:
    return [problem.code for problem in collect_problems(module)]


def _std_module_thir(path: Path) -> m.TModule:
    key = path.relative_to(ROOT).as_posix()
    module_name = key.removesuffix(".lx").replace("/", ".")
    lox = Loxia(max_errors=0)
    lox.use_file(f"<verify:{key}>", module_root=ROOT)
    statements = lox.prepare(f"import {module_name} as _verify_module\n")
    assert statements is not None, f"{key}: module context failed to parse"
    module = lox.prepare_thir(statements, command="build", mode=CheckMode.STRICT)
    assert module is not None, f"{key}: module context did not produce THIR"
    return module


def _example_thir(path: Path) -> m.TModule:
    key = path.relative_to(ROOT).as_posix()
    lox = Loxia(max_errors=0)
    lox.use_file(key, module_root=path.parent)
    exit_code = lox.check(path.read_text(encoding="utf-8"), emit=False)
    assert exit_code == 0, f"{key}: accepted example failed the strict check"
    assert lox.last_statements is not None
    assert lox.last_checker is not None
    return module_for(lox.last_statements, lox.last_checker, source_path=key)


# --- corpus e builds reais -----------------------------------------------------


def test_corpus_walk_is_not_vacuous() -> None:
    assert len(LEVEL_CASES) >= 300
    assert len(STD_FILES) >= 25
    assert len(EXAMPLE_FILES) >= 8


@pytest.mark.parametrize("case", LEVEL_CASES, ids=lambda case: Path(case).stem)
def test_accepted_corpus_verifies(case: str) -> None:
    verify_thir(module_for_case(case))


@pytest.mark.parametrize("path", STD_FILES, ids=lambda path: path.name)
def test_std_modules_verify(path: Path) -> None:
    verify_thir(_std_module_thir(path))


@pytest.mark.parametrize("path", EXAMPLE_FILES, ids=lambda path: path.as_posix())
def test_examples_verify(path: Path) -> None:
    verify_thir(_example_thir(path))


def test_valid_module_has_no_problems() -> None:
    module = _module("val x: Int = 1\nprint(x + 1)\n")
    assert collect_problems(module) == ()
    verify_thir(module)


# --- corrupções: diagnóstico interno com contexto ------------------------------


def test_dangling_decl_id_is_reported() -> None:
    module = _module("val x = 1\nprint(x)\n")

    def change(value: object) -> object:
        if isinstance(value, m.TVar) and value.ref.decl is not None:
            return replace(value, ref=replace(value.ref, decl=9999))
        return value

    corrupt = _corrupt(module, change)
    problems = collect_problems(corrupt)
    assert any(
        problem.code == "dangling-decl"
        and "9999" in problem.message
        and "statements[" in problem.where
        for problem in problems
    ), problems


def test_dangling_fn_id_is_reported() -> None:
    module = _module("fn f() -> Int { return 1 }\nprint(f())\n")

    def change(value: object) -> object:
        if isinstance(value, m.TFunction) and value.name == "f":
            return replace(value, id=9999)
        return value

    corrupt = _corrupt(module, change)
    problems = collect_problems(corrupt)
    assert any(
        problem.code == "dangling-decl" and ".fn.id" in problem.where for problem in problems
    ), problems
    assert any(problem.code == "function-decl-without-body" for problem in problems), problems


def test_entry_must_point_to_the_top_level_main_function() -> None:
    module = _module(
        """
        fn main() -> Result[Nil, String] {
          return Result.Ok(nil)
        }
        """
    )
    assert module.entry is not None

    dangling = _corrupt(
        module, lambda value: replace(value, entry=9999) if isinstance(value, m.TModule) else value
    )
    assert any(
        problem.code == "dangling-decl" and problem.where == "module.entry"
        for problem in collect_problems(dangling)
    )

    def point_to_other(value: object) -> object:
        if isinstance(value, m.TModule):
            assert value.entry is not None
            entry_decl = next(decl for decl in value.decls if decl.id == value.entry)
            other = next(
                decl
                for decl in value.decls
                if decl.kind is m.DeclKind.FUNCTION and decl.id != entry_decl.id
            )
            return replace(value, entry=other.id)
        return value

    module_with_helper = _module(
        """
        fn helper() -> Int { return 1 }
        fn main() -> Result[Nil, String] {
          return Result.Ok(nil)
        }
        """
    )
    wrong = _corrupt(module_with_helper, point_to_other)
    assert any(
        problem.code == "decl-name-mismatch" and problem.where == "module.entry"
        for problem in collect_problems(wrong)
    )


def test_tyvar_in_storage_and_declaration_types_is_rejected() -> None:
    module = _module("val x: Int = 1\nprint(x)\n")

    def bad_decl(value: object) -> object:
        if isinstance(value, m.Decl) and value.name == "x":
            return replace(value, ty=TyVar("T", 7))
        return value

    decl_problems = collect_problems(_corrupt(module, bad_decl))
    assert any(
        problem.code == "non-closed-type"
        and problem.where.endswith(".ty")
        and "not closed" in problem.message
        for problem in decl_problems
    ), decl_problems

    def bad_storage(value: object) -> object:
        if isinstance(value, m.TConst) and value.value == 1 and value.storage_ty == INT:
            return replace(value, storage_ty=TyVar("T", 8))
        return value

    storage_problems = collect_problems(_corrupt(module, bad_storage))
    assert any(
        problem.code == "free-type-var"
        and problem.where.endswith(".storage_ty")
        and "T" in problem.message
        for problem in storage_problems
    ), storage_problems


def test_error_and_internal_types_are_rejected() -> None:
    module = _module("val x: Int = 1\nprint(x)\n")

    def bad_error(value: object) -> object:
        if isinstance(value, m.TConst) and value.value == 1:
            return replace(value, storage_ty=ERROR)
        return value

    error_problems = collect_problems(_corrupt(module, bad_error))
    assert any(
        problem.code == "error-type"
        and problem.where.endswith(".storage_ty")
        and "<error>" in problem.message
        for problem in error_problems
    ), error_problems

    for internal in (LiteralSetTy(INT, (1,)), CastViewTy(INT)):

        def bad_internal(value: object, leaked: Ty = internal) -> object:
            if isinstance(value, m.TConst) and value.value == 1:
                return replace(value, ty=leaked)
            return value

        internal_problems = collect_problems(_corrupt(module, bad_internal))
        assert any(
            problem.code == "internal-type"
            and problem.where.endswith(".ty")
            and type(internal).__name__ in problem.message
            for problem in internal_problems
        ), internal_problems


def test_missing_capture_is_reported() -> None:
    module = _module(
        """
        fn outer() -> Nil {
          var total = 1
          val inner = fn(x: Int) -> Int { return x + total }
          total = inner(1)
          return nil
        }
        """
    )

    def drop_captures(value: object) -> object:
        if isinstance(value, m.TFunction) and value.name is None and value.captures:
            return replace(value, captures=())
        return value

    problems = collect_problems(_corrupt(module, drop_captures))
    assert any(
        problem.code == "capture-not-in-function" and "'total'" in problem.message
        for problem in problems
    ), problems
    assert any(problem.code == "cell-not-captured" for problem in problems), problems


def test_non_ground_instantiation_is_reported() -> None:
    module = _module(
        """
        fn id[T](x: T) -> T { return x }
        print(id(1))
        """
    )

    def make_non_ground(value: object) -> object:
        if isinstance(value, m.TInstance) and value.name == "id" and value.type_args == (INT,):
            return replace(value, type_args=(TyVar("T", 77),))
        return value

    problems = collect_problems(_corrupt(module, make_non_ground))
    assert any(
        problem.code == "non-ground-instance"
        and "non-ground" in problem.message
        and ".type_args[0]" in problem.where
        for problem in problems
    ), problems


def test_instance_must_be_in_module_table() -> None:
    module = _module(
        """
        fn id[T](x: T) -> T { return x }
        print(id(1))
        """
    )

    def replace_instance(value: object) -> object:
        if isinstance(value, m.TCall) and value.instance is not None:
            return replace(
                value,
                instance=m.TInstance("id", (STRING,)),
            )
        return value

    problems = collect_problems(_corrupt(module, replace_instance))
    assert any(
        problem.code == "instance-not-in-table" and "id" in problem.message for problem in problems
    ), problems


def test_instance_table_must_be_unique_and_canonical() -> None:
    module = _module(
        """
        fn id[T](x: T) -> T { return x }
        print(id(1))
        print(id("a"))
        """
    )
    assert len(module.instances) >= 2

    def duplicate(value: object) -> object:
        if isinstance(value, m.TModule):
            return replace(
                value,
                instances=(value.instances[0], *value.instances),
            )
        return value

    duplicate_problems = collect_problems(_corrupt(module, duplicate))
    assert any(problem.code == "duplicate-instance" for problem in duplicate_problems), (
        duplicate_problems
    )

    def reverse(value: object) -> object:
        if isinstance(value, m.TModule):
            return replace(value, instances=tuple(reversed(value.instances)))
        return value

    order_problems = collect_problems(_corrupt(module, reverse))
    assert any(problem.code == "instance-order" for problem in order_problems), order_problems


def test_unreferenced_type_variable_instance_is_reported() -> None:
    module = _module(
        """
        fn id[T](x: T) -> T { return x }
        print(id(1))
        """
    )
    witness = _first_tyvar(module)
    assert witness is not None

    def add_unreferenced(value: object) -> object:
        if isinstance(value, m.TModule):
            return replace(
                value,
                instances=(*value.instances, m.TInstance("id", (witness,))),
            )
        return value

    problems = collect_problems(_corrupt(module, add_unreferenced))
    assert any(
        problem.code == "non-ground-instance" and "no TCall" in problem.message
        for problem in problems
    ), problems


def test_schema_version_and_verification_error_carry_context() -> None:
    module = _module("val x = 1\nprint(x)\n")

    def wrong_version(value: object) -> object:
        if isinstance(value, m.TModule):
            return replace(value, schema_version=999)
        return value

    assert any(
        problem.code == "schema-version"
        for problem in collect_problems(_corrupt(module, wrong_version))
    )

    def dangling(value: object) -> object:
        if isinstance(value, m.TVar) and value.ref.decl is not None:
            return replace(value, ref=replace(value.ref, decl=9999))
        return value

    with pytest.raises(ThirVerificationError) as caught:
        verify_thir(_corrupt(module, dangling))
    assert caught.value.problems
    rendered = str(caught.value)
    assert "dangling-decl" in rendered
    assert "statements[" in rendered
    assert "9999" in rendered


CLOSURE_SOURCE = """
fn outer() -> Int {
  var a = 1
  var b = 2
  val inner = fn() -> Int { return a + b }
  return inner()
}
print(outer())
"""

SIMPLE_SOURCE = """
val g = 1
fn f() -> Int { return g }
print(f())
"""


def test_generic_destructuring_inferred_is_valid() -> None:
    """Um pattern inferido dentro de função genérica carrega TyVar ligado ao escopo."""
    module = module_for_source(
        """
        fn first[T](pair: (T, T)) -> T {
          val (a, b) = pair
          return a
        }
        print(first((1, 2)))
        """
    )
    assert collect_problems(module) == ()


def test_generic_destructuring_with_free_tyvar_is_rejected() -> None:
    module = module_for_source(
        """
        fn first[T](pair: (T, T)) -> T {
          val (a, b) = pair
          return a
        }
        print(first((1, 2)))
        """
    )
    assert module.decls
    stale = TyVar("Z", 999)

    def mismatch(value: object) -> object:
        if isinstance(value, m.Decl) and value.name == "a":
            return replace(value, ty=stale)
        return value

    problems = collect_problems(_corrupt(module, mismatch))
    assert any(problem.code == "non-closed-type" for problem in problems), problems


def test_generic_body_tyvar_must_match_declaration_witness() -> None:
    module = _module(
        """
        fn id[T](x: T) -> T { return x }
        print(id(1))
        """
    )
    fn = next(
        statement.fn
        for statement in module.statements
        if isinstance(statement, m.TFnDecl) and statement.fn.name == "id"
    )
    assert len(fn.type_params) == 1
    witness = fn.type_params[0]
    assert isinstance(witness, TyVar)

    def swapped_id(value: object) -> object:
        if isinstance(value, m.TVar) and value.ty == witness:
            return replace(
                value,
                ty=TyVar(witness.name, witness.id + 1000, witness.bounds),
            )
        return value

    problems = collect_problems(_corrupt(module, swapped_id))
    assert any(
        problem.code == "type-param-mismatch"
        and problem.where.endswith(".ty")
        and f"expected id={witness.id}" in problem.message
        and f"found id={witness.id + 1000}" in problem.message
        for problem in problems
    ), problems

    bounded = _module(
        """
        fn keep[T: Ord](x: T) -> T { return x }
        print(keep(1))
        """
    )
    bounded_fn = next(
        statement.fn
        for statement in bounded.statements
        if isinstance(statement, m.TFnDecl) and statement.fn.name == "keep"
    )
    bounded_witness = bounded_fn.type_params[0]
    assert isinstance(bounded_witness, TyVar)
    assert bounded_witness.bounds == ("Ord",)

    def changed_bounds(value: object) -> object:
        if isinstance(value, m.TVar) and value.ty == bounded_witness:
            return replace(
                value,
                ty=TyVar(bounded_witness.name, bounded_witness.id, ()),
            )
        return value

    transfer_problems = collect_problems(_corrupt(bounded, changed_bounds))
    assert any(
        problem.code == "type-param-mismatch" and "bounds" in problem.message
        for problem in transfer_problems
    ), transfer_problems


def test_generic_signature_witness_identity_is_rejected() -> None:
    class_module = _module(
        """
        class Box[T] {
          val value: T
          fn init(value: T) { this.value = value }
          fn get() -> T { return this.value }
        }
        print(Box(1).get())
        """
    )

    def swapped_method_ret(value: object) -> object:
        if (
            isinstance(value, m.TFunction)
            and value.name == "get"
            and isinstance(value.fn_ty, FnTy)
            and isinstance(value.fn_ty.ret, TyVar)
        ):
            old = value.fn_ty.ret
            return replace(
                value,
                fn_ty=replace(value.fn_ty, ret=TyVar(old.name, old.id + 1000, old.bounds)),
            )
        return value

    method_problems = collect_problems(_corrupt(class_module, swapped_method_ret))
    assert any(
        problem.code == "type-param-mismatch" and ".fn_ty" in problem.where
        for problem in method_problems
    ), method_problems

    generic_fn_module = _module(
        """
        fn id[T](x: T) -> T { return x }
        print(id(1))
        """
    )

    def swapped_generic_fn_ret(value: object) -> object:
        if (
            isinstance(value, GenericFnTy)
            and isinstance(value.fn, FnTy)
            and isinstance(value.fn.ret, TyVar)
        ):
            old = value.fn.ret
            return replace(
                value,
                fn=replace(value.fn, ret=TyVar(old.name, old.id + 1000, old.bounds)),
            )
        return value

    generic_problems = collect_problems(_corrupt(generic_fn_module, swapped_generic_fn_ret))
    assert any(
        problem.code == "type-param-mismatch" and ".fn.ret" in problem.where
        for problem in generic_problems
    ), generic_problems


def test_generic_call_and_instance_table_witness_identity_is_rejected() -> None:
    module = _module(
        """
        fn id[T](x: T) -> T { return x }
        fn wrap[T](x: T) -> T { return id(x) }
        print(wrap(1))
        """
    )

    def swapped_call(value: object) -> object:
        if (
            isinstance(value, m.TCall)
            and value.instance is not None
            and value.instance.name == "id"
            and len(value.instance.type_args) == 1
            and isinstance(value.instance.type_args[0], TyVar)
        ):
            old = value.instance.type_args[0]
            return replace(
                value,
                instance=replace(
                    value.instance,
                    type_args=(TyVar(old.name, old.id + 1000, old.bounds),),
                ),
            )
        return value

    call_problems = collect_problems(_corrupt(module, swapped_call))
    assert any(
        problem.code == "type-param-mismatch" and ".instance.type_args[0]" in problem.where
        for problem in call_problems
    ), call_problems

    def swapped_table(value: object) -> object:
        if isinstance(value, m.TModule):
            instances = []
            for instance in value.instances:
                if (
                    instance.name == "id"
                    and len(instance.type_args) == 1
                    and isinstance(instance.type_args[0], TyVar)
                ):
                    old = instance.type_args[0]
                    instance = replace(
                        instance,
                        type_args=(TyVar(old.name, old.id + 1000, old.bounds),),
                    )
                instances.append(instance)
            return replace(value, instances=tuple(instances))
        return value

    table_problems = collect_problems(_corrupt(module, swapped_table))
    assert any(
        problem.code == "type-param-mismatch" and problem.where.startswith("module.instances")
        for problem in table_problems
    ), table_problems


def test_class_and_enum_type_param_witnesses_are_rejected() -> None:
    class_module = _module(
        """
        class Box[T] {
          val value: T
          fn init(value: T) { this.value = value }
          fn get() -> T { return this.value }
        }
        print(Box(1).get())
        """
    )

    def swapped_class_witness(value: object) -> object:
        if (
            isinstance(value, m.TClass)
            and value.name == "Box"
            and len(value.type_params) == 1
            and isinstance(value.type_params[0], TyVar)
        ):
            old = value.type_params[0]
            return replace(
                value,
                type_params=(TyVar(old.name, old.id + 1000, old.bounds),),
            )
        return value

    class_problems = collect_problems(_corrupt(class_module, swapped_class_witness))
    assert any(
        problem.code == "type-param-mismatch" and ".methods[" in problem.where
        for problem in class_problems
    ), class_problems

    enum_module = _module(
        """
        enum Maybe[T] { Some(T), None }
        print(Maybe.Some(1))
        """
    )
    enum_decl = next(
        statement.enum for statement in enum_module.statements if isinstance(statement, m.TEnumDecl)
    )
    enum_witness = enum_decl.type_params[0]
    assert isinstance(enum_witness, TyVar)

    def payload_with(value: object, witness: TyVar) -> object:
        if isinstance(value, m.TEnumVariant) and value.name == "Some":
            return replace(value, payload=(witness,))
        return value

    valid_payload = _corrupt(enum_module, lambda value: payload_with(value, enum_witness))
    assert collect_problems(valid_payload) == ()
    wrong_payload = _corrupt(
        enum_module,
        lambda value: payload_with(
            value,
            TyVar(enum_witness.name, enum_witness.id + 1000, enum_witness.bounds),
        ),
    )
    payload_problems = collect_problems(wrong_payload)
    assert any(
        problem.code == "type-param-mismatch" and ".payload[0]" in problem.where
        for problem in payload_problems
    ), payload_problems

    def swapped_enum_witness(value: object) -> object:
        if (
            isinstance(value, m.TEnum)
            and value.name == "Maybe"
            and len(value.type_params) == 1
            and isinstance(value.type_params[0], TyVar)
        ):
            old = value.type_params[0]
            return replace(
                value,
                type_params=(TyVar(old.name, old.id + 1000, old.bounds),),
            )
        return value

    enum_problems = collect_problems(_corrupt(enum_module, swapped_enum_witness))
    assert any(
        problem.code == "type-param-mismatch" and "enum declaration" in problem.message
        for problem in enum_problems
    ), enum_problems


def test_var_bound_generic_lambda_call_witness_identity_is_rejected() -> None:
    module = _module("val f = fn(x) => x\nprint(f(1))\n")

    def swapped_id(ty: Ty) -> Ty:
        if not isinstance(ty, GenericFnTy):
            return ty
        old = ty.type_params[0]
        assert isinstance(old, TyVar)
        new = TyVar(old.name, old.id + 1000, old.bounds)
        return replace(
            ty,
            type_params=(new,),
            fn=replace(
                ty.fn,
                params=tuple(new if param == old else param for param in ty.fn.params),
                ret=new if ty.fn.ret == old else ty.fn.ret,
            ),
        )

    def swapped_call_callee(value: object) -> object:
        if isinstance(value, m.TCall) and isinstance(value.callee, m.TVar):
            callee = value.callee
            return replace(
                value,
                callee=replace(
                    callee,
                    ty=swapped_id(callee.ty) if callee.ty is not None else None,
                    storage_ty=(
                        swapped_id(callee.storage_ty) if callee.storage_ty is not None else None
                    ),
                ),
            )
        return value

    problems = collect_problems(_corrupt(module, swapped_call_callee))
    assert any(
        problem.code == "type-param-mismatch" and "binding scheme" in problem.message
        for problem in problems
    ), problems


@pytest.mark.parametrize(
    ("source", "change", "code"),
    [
        (
            "print(1 is Int)\n",
            lambda value: (
                replace(value, test_type=cast(Any, None)) if isinstance(value, m.TIs) else value
            ),
            "missing-type",
        ),
        (
            "print(1 as Int)\n",
            lambda value: (
                replace(value, target_type=cast(Any, None)) if isinstance(value, m.TAs) else value
            ),
            "missing-type",
        ),
        (
            "type N = Int\nval x: N = 1\nprint(x)\n",
            lambda value: (
                replace(value, target=cast(Any, None)) if isinstance(value, m.TTypeAlias) else value
            ),
            "missing-type",
        ),
        (
            "type N = Int\nval x: N = 1\nprint(x)\n",
            lambda value: (
                replace(value, type_aliases=(("N", cast(Any, None)),))
                if isinstance(value, m.TModule)
                else value
            ),
            "missing-type",
        ),
        (
            "val x = 1\nprint(x)\n",
            lambda value: (
                replace(value, ty=ListTy(cast(Any, None)))
                if isinstance(value, m.TConst) and value.value == 1
                else value
            ),
            "missing-type",
        ),
        (
            "val x = 1\nprint(x)\n",
            lambda value: (
                replace(value, ty=FnTy((), cast(Any, None), 0))
                if isinstance(value, m.TConst) and value.value == 1
                else value
            ),
            "missing-type",
        ),
        (
            "fn id[T](x: T) -> T { return x }\nprint(id(1))\n",
            lambda value: (
                replace(value, instance=m.TInstance("id", (cast(Any, None),)))
                if isinstance(value, m.TCall) and value.instance is not None
                else value
            ),
            "missing-type",
        ),
    ],
    ids=[
        "is-test-type",
        "as-target-type",
        "type-alias-target",
        "module-alias-target",
        "list-element",
        "fn-ret",
        "instance-arg",
    ],
)
def test_required_type_fields_reject_none(
    source: str,
    change: Transform,
    code: str,
) -> None:
    module = _module(source)
    problems = collect_problems(_corrupt(module, change))
    assert any(problem.code == code for problem in problems), problems


@pytest.mark.parametrize(
    "change",
    [
        lambda value: (
            replace(value, decls=cast(Any, (1,))) if isinstance(value, m.TModule) else value
        ),
        lambda value: (
            replace(value, instances=cast(Any, (None,))) if isinstance(value, m.TModule) else value
        ),
        lambda value: (
            replace(value, statements=cast(Any, None)) if isinstance(value, m.TModule) else value
        ),
        lambda value: (
            replace(value, source_path=cast(Any, None)) if isinstance(value, m.TModule) else value
        ),
        lambda value: (
            replace(value, type_aliases=cast(Any, (("N",),)))
            if isinstance(value, m.TModule)
            else value
        ),
        lambda value: (
            replace(value, params=cast(Any, None)) if isinstance(value, m.TFunction) else value
        ),
        lambda value: replace(value, fn=cast(Any, None)) if isinstance(value, m.TLambda) else value,
        lambda value: (
            replace(value, instance=cast(Any, "x")) if isinstance(value, m.TCall) else value
        ),
        lambda value: (
            replace(value, storage=cast(Any, "LOCAL")) if isinstance(value, m.Ref) else value
        ),
        lambda value: replace(value, kind=cast(Any, None)) if isinstance(value, m.Decl) else value,
    ],
    ids=[
        "decls-shape",
        "instances-shape",
        "statements-shape",
        "source-path-shape",
        "type-alias-shape",
        "function-params-shape",
        "lambda-fn-shape",
        "call-instance-shape",
        "ref-storage-shape",
        "decl-kind-shape",
    ],
)
def test_malformed_thir_reports_problems_without_crashing(change: Transform) -> None:
    module = _module(
        """
        val g = 1
        fn f(x: Int) -> Int {
          val h = fn() -> Int { return x + g }
          return h()
        }
        print(f(1))
        """
    )
    problems = collect_problems(_corrupt(module, change))
    assert problems


def test_capture_table_rules_are_policed() -> None:
    module = _module(CLOSURE_SOURCE)

    def duplicate(value: object) -> object:
        if isinstance(value, m.TFunction) and value.captures:
            return replace(value, captures=(value.captures[0], *value.captures))
        return value

    assert "capture-duplicate" in _codes(_corrupt(module, duplicate))

    def reversed_captures(value: object) -> object:
        if isinstance(value, m.TFunction) and len(value.captures) > 1:
            return replace(value, captures=tuple(reversed(value.captures)))
        return value

    assert "capture-order" in _codes(_corrupt(module, reversed_captures))

    def rename(value: object) -> object:
        if isinstance(value, m.TCapture):
            return replace(value, name="zzz")
        return value

    assert "capture-name-mismatch" in _codes(_corrupt(module, rename))

    def unmark_cell(value: object) -> object:
        if isinstance(value, m.Decl) and value.name == "a":
            return replace(value, cell=False)
        return value

    assert "capture-decl-not-cell" in _codes(_corrupt(module, unmark_cell))

    def outside(value: object) -> object:
        if isinstance(value, m.Ref) and value.storage is m.Storage.GLOBAL:
            return replace(value, storage=m.Storage.CAPTURE)
        return value

    top_level = _module("val x = 1\nprint(x)\n")
    assert "capture-outside-function" in _codes(_corrupt(top_level, outside))


def test_ref_and_decl_rules_are_policed() -> None:
    module = _module(SIMPLE_SOURCE)

    def missing_decl(value: object) -> object:
        if isinstance(value, m.Ref) and value.storage is m.Storage.GLOBAL and value.name == "g":
            return replace(value, decl=None)
        return value

    assert "ref-decl-missing" in _codes(_corrupt(module, missing_decl))

    def builtin_with_decl(value: object) -> object:
        if isinstance(value, m.Ref) and value.storage is m.Storage.BUILTIN:
            return replace(value, decl=1)
        return value

    assert "ref-decl-not-none" in _codes(_corrupt(module, builtin_with_decl))

    def rename_ref(value: object) -> object:
        if isinstance(value, m.Ref) and value.name == "g":
            return replace(value, name="zzz")
        return value

    assert "ref-name-mismatch" in _codes(_corrupt(module, rename_ref))

    def wrong_storage(value: object) -> object:
        if isinstance(value, m.Ref) and value.storage is m.Storage.CAPTURE:
            return replace(value, storage=m.Storage.LOCAL)
        return value

    assert "ref-storage-mismatch" in _codes(_corrupt(_module(CLOSURE_SOURCE), wrong_storage))

    def duplicate_decl(value: object) -> object:
        if isinstance(value, m.TModule) and value.decls:
            return replace(value, decls=(value.decls[0], *value.decls))
        return value

    assert "decl-duplicate" in _codes(_corrupt(module, duplicate_decl))

    def sequence_gap(value: object) -> object:
        if isinstance(value, m.TModule) and len(value.decls) >= 2:
            broken = value.decls[1]
            return replace(value, decls=(value.decls[0], replace(broken, id=99), *value.decls[2:]))
        return value

    assert "decl-sequence" in _codes(_corrupt(module, sequence_gap))

    def wrong_kind(value: object) -> object:
        if isinstance(value, m.Decl) and value.name == "x":
            return replace(value, kind=m.DeclKind.VAR)
        return value

    param_module = _module("fn f(x: Int) -> Int { return x }\nprint(f(1))\n")
    assert "decl-kind-mismatch" in _codes(_corrupt(param_module, wrong_kind))


def test_function_binding_rules_are_policed() -> None:
    module = _module("fn a() -> Int { return 1 }\nfn b() -> Int { return 2 }\nprint(a() + b())\n")

    def duplicate_function(value: object) -> object:
        if isinstance(value, m.TFunction) and value.name == "b":
            return replace(value, id=1)
        return value

    assert "duplicate-function" in _codes(_corrupt(module, duplicate_function))

    def name_mismatch(value: object) -> object:
        if isinstance(value, m.TFunction) and value.name == "a":
            return replace(value, name="zzz")
        return value

    assert "decl-name-mismatch" in _codes(_corrupt(module, name_mismatch))

    def method_flag(value: object) -> object:
        if isinstance(value, m.TFunction) and value.name == "a":
            return replace(value, is_method=True)
        return value

    assert "function-this-mismatch" in _codes(_corrupt(module, method_flag))

    entry_module = _module(
        """
        fn helper() -> Int { return 1 }
        fn main() -> Result[Nil, String] { return Result.Ok(nil) }
        """
    )
    assert entry_module.entry is not None

    def remove_entry_function(value: object) -> object:
        if isinstance(value, m.TModule):
            return replace(
                value,
                statements=tuple(
                    statement
                    for statement in value.statements
                    if not (isinstance(statement, m.TFnDecl) and statement.fn.name == "main")
                ),
            )
        return value

    assert "entry-not-function" in _codes(_corrupt(entry_module, remove_entry_function))


def test_type_param_and_type_shape_rules_are_policed() -> None:
    module = _module("val x = 1\nprint(x)\n")

    def garbage_type_params(value: object) -> object:
        if isinstance(value, m.TFunction):
            return replace(value, type_params=(cast(Any, 1),))
        return value

    assert "malformed-type-params" in _codes(_corrupt(_module(SIMPLE_SOURCE), garbage_type_params))

    def duplicate_type_params(value: object) -> object:
        if isinstance(value, m.TFunction):
            return replace(value, type_params=(TyVar("T", 1), TyVar("T", 2)))
        return value

    assert "duplicate-type-param" in _codes(_corrupt(_module(SIMPLE_SOURCE), duplicate_type_params))

    def malformed_tyvar_params(value: object) -> object:
        if isinstance(value, m.TFunction):
            return replace(value, type_params=(TyVar("T", True),))
        return value

    assert "malformed-type-params" in _codes(
        _corrupt(_module(SIMPLE_SOURCE), malformed_tyvar_params)
    )

    def unknown_primitive(value: object) -> object:
        if isinstance(value, m.TConst) and value.value == 1:
            return replace(value, ty=Prim("Bogus"))
        return value

    assert "unknown-primitive" in _codes(_corrupt(module, unknown_primitive))

    def invalid_generic_param(value: object) -> object:
        if isinstance(value, m.TConst) and value.value == 1:
            return replace(
                value,
                ty=GenericFnTy("id", (cast(Any, STRING),), FnTy((), INT, 0)),
            )
        return value

    assert "invalid-generic-param" in _codes(_corrupt(module, invalid_generic_param))

    def missing_generic_fn(value: object) -> object:
        if isinstance(value, m.TConst):
            return replace(
                value,
                ty=GenericFnTy("id", (TyVar("T", 1),), cast(Any, None)),
            )
        return value

    assert "missing-type" in _codes(_corrupt(module, missing_generic_fn))

    def non_fn_fn_ty(value: object) -> object:
        if isinstance(value, m.TFunction):
            return replace(value, fn_ty=cast(Any, INT))
        return value

    assert "invalid-function" in _codes(_corrupt(_module(SIMPLE_SOURCE), non_fn_fn_ty))

    def unknown_type(value: object) -> object:
        if isinstance(value, m.TConst) and value.value == 1:
            return replace(value, ty=cast(Any, object()))
        return value

    assert "unknown-type" in _codes(_corrupt(module, unknown_type))


def test_capture_chain_through_intermediate_function_is_policed() -> None:
    module = module_for_source(
        """
        fn make() -> fn() -> Int {
          var total = 1
          val mid = fn() -> fn() -> Int {
            return fn() -> Int { return total }
          }
          return mid()
        }
        print(make()())
        """
    )
    assert collect_problems(module) == ()

    def has_lambda(value: object) -> bool:
        if isinstance(value, m.TLambda):
            return True
        if isinstance(value, (tuple, list)):
            return any(has_lambda(item) for item in value)
        if is_dataclass(value) and not isinstance(value, type):
            return any(has_lambda(getattr(value, item.name)) for item in fields(value))
        return False

    def drop_mid(value: object) -> object:
        if isinstance(value, m.TFunction) and value.name is None and has_lambda(value.body):
            return replace(value, captures=())
        return value

    problems = collect_problems(_corrupt(module, drop_mid))
    assert any(problem.code == "capture-chain" for problem in problems), problems


def test_unknown_pattern_variants_are_not_silently_ignored() -> None:
    class UnknownPattern(m.TPattern):
        pass

    class UnknownDestructurePattern(m.TDestructurePattern):
        pass

    match_module = _module("val m = match (1) { _ => 2 }\nprint(m)\n")

    def unknown_pattern(value: object) -> object:
        if isinstance(value, m.TMatchArm):
            return replace(value, pattern=UnknownPattern(span=None))
        return value

    assert "unknown-pattern" in _codes(_corrupt(match_module, unknown_pattern))

    destructure_module = _module("val (a, b) = (1, 2)\nprint(a)\n")

    def unknown_destructure(value: object) -> object:
        if isinstance(value, m.TDestructureStmt):
            return replace(value, pattern=UnknownDestructurePattern(span=None))
        return value

    assert "unknown-destructure-pattern" in _codes(
        _corrupt(destructure_module, unknown_destructure)
    )


# --- registro de tipos e ausência em produção ----------------------------------


def _first_tyvar(value: object) -> TyVar | None:
    if isinstance(value, TyVar):
        return value
    if isinstance(value, (tuple, list)):
        for item in value:
            found = _first_tyvar(item)
            if found is not None:
                return found
        return None
    if is_dataclass(value) and not isinstance(value, type):
        for item in fields(value):
            found = _first_tyvar(getattr(value, item.name))
            if found is not None:
                return found
    return None


def test_type_registry_covers_every_ty_class() -> None:
    concrete: set[type] = set()
    pending: list[type] = [Ty]
    while pending:
        children = cast(list[type], pending.pop().__subclasses__())
        for child in children:
            if child not in concrete:
                concrete.add(child)
                pending.append(child)
    assert concrete == set(KNOWN_TY_CLASSES)
    assert {cls.__name__ for cls in INTERNAL_TY_CLASSES} == set(INTERNAL_TY_NAMES)


def _verifier_import(node: ast.AST) -> str | None:
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        names = {alias.name for alias in node.names}
        if node.level > 0:
            parts = module.split(".") if module else []
            if module == "" and "verify" in names:
                return f"relative import {'.' * node.level}verify"
            if parts and parts[-1] == "verify":
                return f"relative import {'.' * node.level}{module}"
            if "verify" in names and (module == "thir" or module.endswith(".thir")):
                return f"relative import {'.' * node.level}{module}.verify"
        if module == "loxia_core.thir.verify" or module.startswith("loxia_core.thir.verify."):
            return module
        if module == "loxia_core.thir" and "verify" in names:
            return "loxia_core.thir.verify"
    elif isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name == "loxia_core.thir.verify" or alias.name.startswith(
                "loxia_core.thir.verify."
            ):
                return alias.name
    elif isinstance(node, ast.Call):
        func = node.func
        is_dynamic = (isinstance(func, ast.Name) and func.id == "__import__") or (
            isinstance(func, ast.Attribute) and func.attr == "import_module"
        )
        if is_dynamic and node.args and isinstance(node.args[0], ast.Constant):
            target = node.args[0].value
            if isinstance(target, str) and (
                target == "loxia_core.thir.verify" or target.startswith("loxia_core.thir.verify.")
            ):
                return target
    return None


def test_verifier_import_detection_covers_relative_and_dynamic_forms() -> None:
    samples = (
        "from loxia_core.thir.verify import verify_thir",
        "from loxia_core.thir import verify",
        "import loxia_core.thir.verify",
        "from ..thir.verify import verify_thir",
        "from .verify import verify_thir",
        "from . import verify",
        "from ..thir import verify",
        "importlib.import_module('loxia_core.thir.verify')",
        "__import__('loxia_core.thir.verify')",
    )
    for source in samples:
        parsed = ast.parse(source).body[0]
        node = parsed.value if isinstance(parsed, ast.Expr) else parsed
        assert _verifier_import(node) is not None, source


def test_verifier_is_not_imported_by_production() -> None:
    offenders: list[str] = []
    for root in (ROOT / "loxia_core", ROOT / "loxia"):
        for path in sorted(root.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                module = _verifier_import(node)
                if module is not None:
                    offenders.append(f"{path.relative_to(ROOT)} imports {module}")
    assert not offenders, (
        "o verificador THIR é de teste/debug e não pode entrar no caminho de produção:\n"
        + "\n".join(offenders)
    )
