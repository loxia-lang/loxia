# SPDX-License-Identifier: MIT OR Apache-2.0
"""Tipos da linguagem e operações estruturais básicas.

Tipos são apagados em runtime; este módulo é usado pelo parser (anotações) e pelo
checker (inferência/checagem). O tree-walk continua dinâmico.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from loxia_core.frontend.tokens import Token


class Ty:
    """Base de todos os tipos."""


@dataclass(frozen=True)
class Prim(Ty):
    name: str

    def __str__(self) -> str:
        return self.name


ANY = Prim("Any")
ERROR = Prim("<error>")
NEVER = Prim("Never")
NIL = Prim("Nil")
BOOL = Prim("Bool")
INT = Prim("Int")
FLOAT = Prim("Float")
STRING = Prim("String")
BYTES = Prim("Bytes")
RANGE = Prim("Range")

PRIMITIVES: dict[str, Ty] = {
    "Any": ANY,
    "Never": NEVER,
    "Nil": NIL,
    "Bool": BOOL,
    "Int": INT,
    "Float": FLOAT,
    "String": STRING,
    "Bytes": BYTES,
    "Range": RANGE,
}
_CANONICAL_PRIMITIVES: dict[str, Ty] = {**PRIMITIVES, "<error>": ERROR}


def prim(name: str) -> Ty:
    """Devolve a testemunha canônica do primitivo `name` (CHK-ARQ.7).

    Nomes conhecidos (inclusive o interno `<error>`) reutilizam o singleton;
    nomes desconhecidos continuam sendo um `Prim` novo e devem ser comparados
    por `==`, nunca por `is`.
    """
    known = _CANONICAL_PRIMITIVES.get(name)
    if known is not None:
        return known
    return Prim(name)


@dataclass(frozen=True)
class TyVar(Ty):
    """Parâmetro de tipo de uma função genérica.

    `id` é único por instanciação para não confundir `T` de funções diferentes; o `name`
    serve só para diagnóstico.
    """

    name: str
    id: int
    bounds: tuple[str, ...] = ()

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True)
class ListTy(Ty):
    element: Ty


@dataclass(frozen=True)
class MapTy(Ty):
    key: Ty
    value: Ty


@dataclass(frozen=True)
class TupleTy(Ty):
    """Tupla imutável de aridade fixa; covariante por elemento."""

    items: tuple[Ty, ...]


@dataclass(frozen=True)
class ClassTy(Ty):
    """Instância de uma classe; `args` vazio para classe não genérica.

    `token` é metadado opcional do parser (posição do nome na anotação), usado pelo
    rename do LSP. Fora de comparação/hash para não mudar igualdade de tipos.
    """

    name: str
    args: tuple[Ty, ...] = ()
    token: Token | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class EnumTy(Ty):
    name: str
    args: tuple[Ty, ...] = ()


@dataclass(frozen=True)
class EnumObjectTy(Ty):
    """O enum como namespace de variantes (`Cor`, `Result`)."""

    name: str


@dataclass(frozen=True)
class ClassObjectTy(Ty):
    """A classe como valor (chamável, base de `super`)."""

    name: str


@dataclass(frozen=True)
class InterfaceTy(Ty):
    """Tipo de uma interface nominal (ADR-0080); não é valor nem construtor."""

    name: str


@dataclass(frozen=True)
class NativeModuleTy(Ty):
    """Namespace nativo somente leitura (`Int`, `Float`, `math`)."""

    name: str


@dataclass(frozen=True)
class UnionTy(Ty):
    members: tuple[Ty, ...]


@dataclass(frozen=True)
class FnTy(Ty):
    params: tuple[Ty, ...]
    ret: Ty
    min_params: int
    variadic: bool = False

    @property
    def fixed_params(self) -> int:
        return len(self.params) - 1 if self.variadic else len(self.params)

    def __str__(self) -> str:
        rendered = [display(param) for param in self.params]
        if self.variadic and rendered:
            rendered[-1] = f"...{rendered[-1]}"
        params = ", ".join(rendered)
        return f"fn({params}) -> {display(self.ret)}"


@dataclass(frozen=True)
class GenericFnTy(Ty):
    """Função genérica ainda não instanciada.

    Só é válida como callee de uma chamada; o checker instancia os parâmetros de tipo e
    unifica com os argumentos/contexto.
    """

    name: str
    type_params: tuple[TyVar, ...]
    fn: FnTy


@dataclass(frozen=True)
class NativeFnTy(Ty):
    """Função nativa cuja assinatura o checker valida caso a caso (ex.: `len`)."""

    name: str


@dataclass(frozen=True)
class LiteralSetTy(Ty):
    """Domínio finito de literais conhecido para uma expressão (interno do checker).

    Não é tipo de superfície: o usuário nunca escreve nem vê um literal como tipo. Ele
    vive **apenas** no mapa de narrowing do checker (`Checker._narrowings`) para decidir
    a exaustividade de `match` e o narrowing por igualdade literal; toda fronteira
    (`erase_literals`, `display`, `union`, `intersect_types`, `_lookup`, `_publish`)
    amplia para `base`, então o THIR/backend nunca vê um literal. `values` guarda
    valores Python da linguagem (`bool`, `int`, `str`, `None` para `nil`).
    """

    base: Ty
    values: tuple[object, ...]


def _literal_value_key(value: object) -> tuple[int, object]:
    """Chave total e determinística para valores literais (I3)."""
    if value is None:
        return (0, 0)
    if isinstance(value, bool):
        return (1, int(value))
    if isinstance(value, int):
        return (2, value)

    return (3, value)


def literal_set(base: Ty, values: Iterable[object]) -> LiteralSetTy:
    """Forma canônica de um domínio literal: sem duplicatas e ordenado."""
    unique: dict[tuple[str, object], object] = {}
    for value in values:
        unique[(type(value).__name__, value)] = value
    ordered = tuple(sorted(unique.values(), key=_literal_value_key))
    return LiteralSetTy(base, ordered)


@dataclass(frozen=True)
class CastViewTy(Ty):
    """Valor de container mutável obtido por `as` a partir de `Any` (interno do checker).

    Vive apenas no mapa de narrowing: o tipo publicado é `base`, mas o checker lembra que
    a confiança do cast pode ser invalidada por uma mutação/alias. `stale` marca uma view
    cuja confiança já caiu; uma leitura posterior dela precisa de novo `as`/`is`.
    """

    base: Ty
    stale: bool = False


_KNOWN_TY_CLASSES: tuple[type[Ty], ...] = (
    Prim,
    TyVar,
    ListTy,
    MapTy,
    TupleTy,
    ClassTy,
    EnumTy,
    EnumObjectTy,
    ClassObjectTy,
    InterfaceTy,
    NativeModuleTy,
    UnionTy,
    FnTy,
    GenericFnTy,
    NativeFnTy,
    LiteralSetTy,
    CastViewTy,
)
"""Todas as subclasses concretas de `Ty` (CHK-HRD.10); um `Ty` novo precisa entrar aqui
e em cada despacho da álgebra, senão `_unhandled` denuncia o buraco."""

_LEAF_TY_CLASSES: tuple[type[Ty], ...] = (
    Prim,
    EnumObjectTy,
    ClassObjectTy,
    InterfaceTy,
    NativeModuleTy,
    GenericFnTy,
    NativeFnTy,
    LiteralSetTy,
    CastViewTy,
)
"""Subtipos sem filhos de `Ty` para as recursões da álgebra (não descem neles)."""


def _unhandled(ty: Ty) -> NoReturn:
    """Erro interno: subtipo de `Ty` sem despacho na álgebra/checker (CHK-HRD.10)."""
    raise TypeError(f"unhandled Ty subclass: {type(ty).__name__}")


def _require_known_ty(ty: Ty) -> None:
    if not isinstance(ty, _KNOWN_TY_CLASSES):
        _unhandled(ty)


def erase_literals(ty: Ty) -> Ty:
    """Amplia um domínio literal/valor interno para o tipo base (fronteira do THIR)."""
    if isinstance(ty, LiteralSetTy):
        return ty.base
    if isinstance(ty, CastViewTy):
        return ty.base
    if isinstance(ty, _KNOWN_TY_CLASSES):
        return ty

    _unhandled(ty)


# Tipos que existem só dentro do checker e **nunca** cruzam a fronteira do THIR: o
# serializador recusa `Ty` desconhecido, então um vazamento é erro de contrato. O teste
# do schema usa este conjunto para não exigir um `kind` serializável para eles.
INTERNAL_TY_NAMES: frozenset[str] = frozenset({LiteralSetTy.__name__, CastViewTy.__name__})


def _short_name(name: str) -> str:
    """Nome local de uma declaração: o loader separa módulos com `$` (ADR-0073)."""
    return name.rsplit("$", 1)[-1]


def display(ty: Ty) -> str:
    if isinstance(ty, TyVar):
        if ty.bounds:
            return f"{ty.name}: {' + '.join(ty.bounds)}"
        return ty.name
    if isinstance(ty, (Prim, ClassObjectTy, InterfaceTy, NativeModuleTy)):
        return _short_name(ty.name)
    if isinstance(ty, ClassTy):
        if ty.args:
            return f"{_short_name(ty.name)}[" + ", ".join(display(arg) for arg in ty.args) + "]"
        return _short_name(ty.name)
    if isinstance(ty, EnumTy):
        if ty.args:
            return f"{_short_name(ty.name)}[" + ", ".join(display(arg) for arg in ty.args) + "]"
        return _short_name(ty.name)
    if isinstance(ty, ListTy):
        return f"List[{display(ty.element)}]"
    if isinstance(ty, MapTy):
        return f"Map[{display(ty.key)}, {display(ty.value)}]"
    if isinstance(ty, TupleTy):
        return "(" + ", ".join(display(item) for item in ty.items) + ")"
    if isinstance(ty, GenericFnTy):
        params = ", ".join(display(var) for var in ty.type_params)
        args = ", ".join(display(param) for param in ty.fn.params)
        return f"fn[{params}]({args}) -> {display(ty.fn.ret)}"
    if isinstance(ty, UnionTy):
        return " | ".join(
            f"({display(member)})" if isinstance(member, FnTy) else display(member)
            for member in ty.members
        )
    if isinstance(ty, FnTy):
        return str(ty)
    if isinstance(ty, NativeFnTy):
        return f"fn {ty.name}"
    if isinstance(ty, LiteralSetTy):
        return display(ty.base)
    if isinstance(ty, CastViewTy):
        return display(ty.base)
    if isinstance(ty, EnumObjectTy):
        return str(ty)

    _unhandled(ty)


# Rank fixo por variante de `Ty`: a chave de ordenação nunca compara campos de
# variantes diferentes (o rank vem primeiro) e não depende de `id()` nem da ordem
# de criação, então é estável entre processos (I3).
_PRIM_RANK: dict[str, int] = {
    "Any": 0,
    "Never": 1,
    "<error>": 2,
    "Bool": 3,
    "Int": 4,
    "Float": 5,
    "String": 6,
    "Bytes": 7,
    "Range": 8,
    "Nil": 9,
}


def _ty_sort_key(ty: Ty) -> tuple[object, ...]:
    """Chave total e determinística para `Ty` (sem `id()` e sem o `token` do `ClassTy`)."""
    if isinstance(ty, Prim):
        return (0, _PRIM_RANK.get(ty.name, len(_PRIM_RANK)), ty.name)
    if isinstance(ty, TyVar):
        return (1, ty.name, ty.id)
    if isinstance(ty, ListTy):
        return (2, _ty_sort_key(ty.element))
    if isinstance(ty, MapTy):
        return (3, _ty_sort_key(ty.key), _ty_sort_key(ty.value))
    if isinstance(ty, TupleTy):
        return (4, tuple(_ty_sort_key(item) for item in ty.items))
    if isinstance(ty, ClassTy):
        # `token` é metadado do parser (LSP): não participa da ordenação.
        return (5, ty.name, tuple(_ty_sort_key(arg) for arg in ty.args))
    if isinstance(ty, EnumTy):
        return (6, ty.name, tuple(_ty_sort_key(arg) for arg in ty.args))
    if isinstance(ty, EnumObjectTy):
        return (7, ty.name)
    if isinstance(ty, ClassObjectTy):
        return (8, ty.name)
    if isinstance(ty, InterfaceTy):
        return (9, ty.name)
    if isinstance(ty, NativeModuleTy):
        return (10, ty.name)
    if isinstance(ty, NativeFnTy):
        return (11, ty.name)
    if isinstance(ty, FnTy):
        return (
            12,
            tuple(_ty_sort_key(param) for param in ty.params),
            _ty_sort_key(ty.ret),
            ty.min_params,
            ty.variadic,
        )
    if isinstance(ty, GenericFnTy):
        return (
            13,
            ty.name,
            tuple(_ty_sort_key(param) for param in ty.type_params),
            _ty_sort_key(ty.fn),
        )
    if isinstance(ty, UnionTy):
        # Defensivo: `union()` achata, mas um `UnionTy` externo ainda precisa de chave.
        return (14, tuple(sorted(_ty_sort_key(member) for member in ty.members)))
    if isinstance(ty, LiteralSetTy):
        # Defensivo: `union()` amplia antes; a chave mantém a ordenação determinística.
        return (
            15,
            _ty_sort_key(ty.base),
            tuple(_literal_value_key(value) for value in ty.values),
        )
    if isinstance(ty, CastViewTy):
        # Defensivo: o estado de fluxo nunca o entrega a `union()`.
        return (16, _ty_sort_key(ty.base), ty.stale)

    _unhandled(ty)


def ty_sort_key(ty: Ty) -> tuple[object, ...]:
    """Chave pública de ordenação total e determinística para publicar `Ty` (I3)."""
    return _ty_sort_key(ty)


def _is_nil_prim(ty: Ty) -> bool:
    return ty is NIL or (isinstance(ty, Prim) and ty.name == "Nil")


def _union_sort_key(ty: Ty) -> tuple[object, ...]:
    """`Nil` por último (o opcional se lê `T | Nil`, nunca `Nil | T`)."""
    return (_is_nil_prim(ty), _ty_sort_key(ty))


def _flatten_union(ty: Ty) -> Iterator[Ty]:
    """Membros de `ty` sem os `UnionTy` aninhados e sem `Never` (identidade da união)."""
    ty = erase_literals(ty)
    if isinstance(ty, UnionTy):
        for member in ty.members:
            yield from _flatten_union(member)
    elif ty is not NEVER:
        if not isinstance(ty, _KNOWN_TY_CLASSES):
            _unhandled(ty)
        yield ty


def union(*types: Ty) -> Ty:
    """Forma canônica da união: achatada, sem duplicatas e ordenada.

    É o único ponto de normalização; `_resolve_type`, `TypeOps.substitute` e
    `TypeOps.intersect_types` passam por aqui.
    """
    members: dict[Ty, None] = {}
    for ty in types:
        for candidate in _flatten_union(ty):
            if candidate is ERROR:
                return ERROR
            if candidate is ANY:
                return ANY
            members.setdefault(candidate, None)

    if not members:
        return NEVER
    if len(members) == 1:
        return next(iter(members))

    return UnionTy(tuple(sorted(members, key=_union_sort_key)))


def is_nilable(ty: Ty) -> bool:
    if ty is ANY or ty is NIL:
        return True
    if isinstance(ty, UnionTy):
        return any(member is NIL for member in ty.members)
    if isinstance(ty, _KNOWN_TY_CLASSES):
        return False

    _unhandled(ty)


def non_nil(ty: Ty) -> Ty:
    """Remove `Nil` de `ty`; `nil ?? b` sempre cai em `b`."""
    if ty is NIL:
        return NEVER
    if ty is ANY:
        return ANY
    if isinstance(ty, UnionTy):
        return union(*(member for member in ty.members if member is not NIL))
    if isinstance(ty, _KNOWN_TY_CLASSES):
        return ty

    _unhandled(ty)


def truthy(ty: Ty) -> Ty:
    """Remove de `ty` as partes que nunca são truthy (só `Nil` hoje)."""
    if ty is NIL:
        return NEVER
    if ty is ANY:
        return ANY
    if isinstance(ty, UnionTy):
        return union(*(truthy(member) for member in ty.members))
    if isinstance(ty, _KNOWN_TY_CLASSES):
        return ty

    _unhandled(ty)


def falsy(ty: Ty) -> Ty:
    """Mantém de `ty` só as partes que podem ser falsy (`Nil` e `Bool`)."""
    if ty is NIL:
        return NIL
    if ty is BOOL:
        return BOOL
    if ty is ANY:
        return ANY
    if isinstance(ty, UnionTy):
        return union(*(falsy(member) for member in ty.members))
    if isinstance(ty, _KNOWN_TY_CLASSES):
        return NEVER

    _unhandled(ty)
