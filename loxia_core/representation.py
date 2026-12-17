# SPDX-License-Identifier: MIT OR Apache-2.0
"""Representação de máquina dos tipos usada por `is`/`as fn` (ADR-0147, CHK-ARQ.5).

Este leaf top-level é a única definição do código de representação de máquina:

- `0` — `Any`/caixa de duas palavras;
- `1` — `Int` (`i64`);
- `2` — `Float` (`f64`);
- `3` — `Bool` (`i1`/`i32`);
- `4` — `Nil`;
- `5` — referências/ponteiros (classes, interfaces, containers e funções);
- `100 + código` — opcional escalar `{presente, payload}`.

O runtime C e o avaliador THIR em Loxia consomem tabelas geradas deste módulo por
`runtime/gen_representation.py` (`make representation`, incluído em `make regen`).
Não mantenha outra cópia manual desta tabela.
"""

from __future__ import annotations

from loxia_core.frontend.ty import (
    ClassObjectTy,
    ClassTy,
    EnumTy,
    FnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    Prim,
    TupleTy,
    Ty,
    UnionTy,
)

REP_ANY = 0
REP_INT = 1
REP_FLOAT = 2
REP_BOOL = 3
REP_NIL = 4
REP_POINTER = 5

# Nome do primitivo -> código de representação. `Never`/`<error>` são tipos de
# compile-time; mantêm o fallback `0` como os demais tipos sem representação própria.
PRIM_REP: dict[str, int] = {
    "Any": REP_ANY,
    "<error>": REP_ANY,
    "Never": REP_ANY,
    "Nil": REP_NIL,
    "Bool": REP_BOOL,
    "Int": REP_INT,
    "Float": REP_FLOAT,
    "String": REP_POINTER,
    "Bytes": REP_POINTER,
    "Range": REP_POINTER,
}

# Classes `Ty` que o runtime representa como um ponteiro. Os nomes em string são a
# forma serializada no THIR (`k`) e alimentam o gerador das tabelas C/Loxia.
POINTER_TYPE_NAMES: tuple[str, ...] = (
    "list",
    "map",
    "tuple",
    "class",
    "class_object",
    "interface",
    "enum",
    "fn",
)
_POINTER_TYPES = (
    ListTy,
    MapTy,
    TupleTy,
    ClassTy,
    ClassObjectTy,
    InterfaceTy,
    EnumTy,
    FnTy,
)

# Opcional `T?`: só `Int`/`Float`/`Bool` mantêm o payload escalar (100 + código);
# ponteiros (inclusive `String`/`Bytes`/`Range`) continuam no código 5.
OPTIONAL_SCALAR_REPS: dict[str, int] = {
    "Int": 100 + REP_INT,
    "Float": 100 + REP_FLOAT,
    "Bool": 100 + REP_BOOL,
}
OPTIONAL_POINTER_PRIMS: tuple[str, ...] = ("String", "Bytes", "Range")


def rep_code(ty: Ty) -> int:
    """Código de representação de máquina do tipo (ADR-0147)."""
    if isinstance(ty, Prim):
        return PRIM_REP.get(ty.name, REP_ANY)
    if isinstance(ty, UnionTy):
        if len(ty.members) != 2:
            return REP_ANY
        nil_members = [
            member for member in ty.members if isinstance(member, Prim) and member.name == "Nil"
        ]
        other_members = [
            member
            for member in ty.members
            if not (isinstance(member, Prim) and member.name == "Nil")
        ]
        if len(nil_members) != 1 or len(other_members) != 1:
            return REP_ANY
        payload = other_members[0]
        if isinstance(payload, Prim):
            scalar = OPTIONAL_SCALAR_REPS.get(payload.name)
            if scalar is not None:
                return scalar
            if payload.name in OPTIONAL_POINTER_PRIMS:
                return REP_POINTER
            return REP_ANY
        if isinstance(payload, _POINTER_TYPES):
            return REP_POINTER
        return REP_ANY
    if isinstance(ty, _POINTER_TYPES):
        return REP_POINTER
    return REP_ANY


def fn_abi_compatible(target: FnTy, actual: FnTy) -> bool:
    """Compatibilidade ABI recursiva de assinaturas de função (ADR-0147)."""
    if target.variadic != actual.variadic:
        return False
    count = len(target.params)
    if actual.variadic:
        if len(actual.params) != count:
            return False
    elif count != len(actual.params):
        # O alvo tem que passar todos os parâmetros do callee; defaults só são
        # preenchidos em chamada estática (o lowering não os inventa no dinâmico).
        return False
    for target_param, actual_param in zip(target.params, actual.params, strict=False):
        if not same_rep(target_param, actual_param):
            return False
    return same_rep(target.ret, actual.ret)


def same_rep(left: Ty, right: Ty) -> bool:
    if isinstance(left, FnTy) and isinstance(right, FnTy):
        return fn_abi_compatible(left, right)
    return rep_code(left) == rep_code(right)


# Nomes históricos usados por testes/ADA internos; a implementação é a mesma.
_rep_code = rep_code
_fn_abi_compatible = fn_abi_compatible
