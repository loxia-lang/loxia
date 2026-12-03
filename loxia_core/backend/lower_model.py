# SPDX-License-Identifier: MIT OR Apache-2.0
"""Modelo de tipos, valores e layouts do lowering (sem emissão de IR).

Este módulo é a fronteira estável entre o lowering e o emissor: as ABI/representações
documentadas no ADR-0048 vivem aqui, longe das decisões de fluxo de código.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from loxia_core.backend import llvm_ir
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import Span
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.ty import FnTy, Ty
from loxia_core.thir import (
    DeclId,
    TExpr,
    TFunction,
)
from loxia_core.thir import (
    TParam as Param,
)

_INT = llvm_ir.int_type(64)
_BOOL = llvm_ir.int_type(1)
_I32 = llvm_ir.int_type(32)
_FLOAT = llvm_ir.float_type()
_VOID = llvm_ir.void_type()
_I8_PTR = llvm_ir.pointer_type()


@dataclass(frozen=True)
class AbiField:
    """Um campo de uma struct do ABI: nome, tipo C exato e tipo LLVM."""

    name: str
    c_type: str
    llvm: Any


@dataclass(frozen=True)
class AbiStruct:
    """Struct C que o lowering espelha; o header é a fonte única (ADR-0171).

    `llvm_type` é derivado dos campos; o gate `tests/test_abi.py` compara o layout
    que o LLVM calcula daqui com o `sizeof`/`offsetof` que o `cc` calcula do header.
    """

    c_name: str
    fields: tuple[AbiField, ...]
    llvm_type: Any


def _abi_struct(c_name: str, *fields: tuple[str, str, Any]) -> AbiStruct:
    items = tuple(AbiField(name, c_type, llvm) for name, c_type, llvm in fields)
    return AbiStruct(c_name, items, llvm_ir.literal_struct([field.llvm for field in items]))


# Mirrors `LoxStr` in runtime/lox_runtime.h: byte_len, cp_len, flat, cp_offsets, hash,
# left, right. `flat == NULL` marks a rope node; `hash` caches FNV-1a.
LOX_STR = _abi_struct(
    "LoxStr",
    ("byte_len", "int64_t", _INT),
    ("cp_len", "int64_t", _INT),
    ("flat", "const char *", _I8_PTR),
    ("cp_offsets", "int32_t *", _I8_PTR),
    ("hash", "uint64_t", _INT),
    ("left", "struct LoxStr *", _I8_PTR),
    ("right", "struct LoxStr *", _I8_PTR),
)
# Mirrors `LoxClosure`: fn, env, display, min_arity, max_arity, signature.
LOX_CLOSURE = _abi_struct(
    "LoxClosure",
    ("fn", "void *", _I8_PTR),
    ("env", "void *", _I8_PTR),
    ("display", "const char *", _I8_PTR),
    ("min_arity", "int64_t", _INT),
    ("max_arity", "int64_t", _INT),
    ("signature", "LoxFnSig *", _I8_PTR),
)
# Mirrors `LoxClassDescRuntime`: super, id, name, vtable, field_count, init,
# init_min, init_max, interface_count, interfaces.
LOX_CLASS_DESC = _abi_struct(
    "LoxClassDescRuntime",
    ("super", "void *", _I8_PTR),
    ("id", "int64_t", _INT),
    ("name", "void *", _I8_PTR),
    ("vtable", "void *", _I8_PTR),
    ("field_count", "int64_t", _INT),
    ("init", "void *", _I8_PTR),
    ("init_min", "int64_t", _INT),
    ("init_max", "int64_t", _INT),
    ("interface_count", "int64_t", _INT),
    ("interfaces", "void *", _I8_PTR),
)
# Mirrors `LoxInterfaceEntryRuntime`: interface_id, itab.
LOX_INTERFACE_ENTRY = _abi_struct(
    "LoxInterfaceEntryRuntime",
    ("interface_id", "int64_t", _INT),
    ("itab", "void *", _I8_PTR),
)
# Mirrors `LoxValue`: tag, payload.
LOX_VALUE = _abi_struct(
    "LoxValue",
    ("tag", "int64_t", _INT),
    ("payload", "int64_t", _INT),
)

ABI_STRUCTS = (LOX_STR, LOX_CLOSURE, LOX_CLASS_DESC, LOX_INTERFACE_ENTRY, LOX_VALUE)

_CLOSURE = LOX_CLOSURE.llvm_type
_CLASS_DESC = LOX_CLASS_DESC.llvm_type
_INTERFACE_ENTRY = LOX_INTERFACE_ENTRY.llvm_type
_ANY = LOX_VALUE.llvm_type

# `LoxList.kind`: 0 é o armazenamento boxeado; 1..4 são os tags escalares.
LIST_KIND_BOXED = 0

# Header da instância: descritor da classe + bitmap, em palavras de 8 bytes.
INSTANCE_HEADER_WORDS = 2
WORD_BYTES = 8
INSTANCE_HEADER_BYTES = INSTANCE_HEADER_WORDS * WORD_BYTES

ANY_TAG_NIL = 0
ANY_TAG_INT = 1
ANY_TAG_FLOAT = 2
ANY_TAG_BOOL = 3
ANY_TAG_STRING = 4
ANY_TAG_CLASS = 5
ANY_TAG_INSTANCE = 6
ANY_TAG_FUNCTION = 7
ANY_TAG_RANGE = 8
ANY_TAG_LIST = 9
ANY_TAG_MAP = 10
ANY_TAG_TUPLE = 11
ANY_TAG_ENUM = 12
ANY_TAG_BYTES = 13

# Opcodes de `lox_any_binary`/`lox_any_compare`/`lox_shift` (runtime/numeric.c).
BINARY_OP_PLUS = 0
BINARY_OP_MINUS = 1
BINARY_OP_STAR = 2
BINARY_OP_SLASH = 3
BINARY_OP_SLASH_SLASH = 4
BINARY_OP_PERCENT = 5
BINARY_OP_STAR_STAR = 6
BINARY_OP_AMPERSAND = 7
BINARY_OP_PIPE = 8
BINARY_OP_CARET = 9
BINARY_OP_LESS_LESS = 10
BINARY_OP_GREATER_GREATER = 11
BINARY_OP_GREATER_GREATER_GREATER = 12
COMPARE_OP_LESS = 0
COMPARE_OP_LESS_EQUAL = 1
COMPARE_OP_GREATER = 2
COMPARE_OP_GREATER_EQUAL = 3
SHIFT_OP_LEFT = 0
SHIFT_OP_RIGHT = 1
SHIFT_OP_RIGHT_LOGICAL = 2

# Macro C → valor. O gate de ABI imprime cada macro e compara com este mapa; é a
# única lista que precisa crescer quando uma tag/opcode novo entra.
ABI_CONSTANTS: dict[str, int] = {
    "LOX_TAG_NIL": ANY_TAG_NIL,
    "LOX_TAG_INT": ANY_TAG_INT,
    "LOX_TAG_FLOAT": ANY_TAG_FLOAT,
    "LOX_TAG_BOOL": ANY_TAG_BOOL,
    "LOX_TAG_STRING": ANY_TAG_STRING,
    "LOX_TAG_CLASS": ANY_TAG_CLASS,
    "LOX_TAG_INSTANCE": ANY_TAG_INSTANCE,
    "LOX_TAG_FUNCTION": ANY_TAG_FUNCTION,
    "LOX_TAG_RANGE": ANY_TAG_RANGE,
    "LOX_TAG_LIST": ANY_TAG_LIST,
    "LOX_TAG_MAP": ANY_TAG_MAP,
    "LOX_TAG_TUPLE": ANY_TAG_TUPLE,
    "LOX_TAG_ENUM": ANY_TAG_ENUM,
    "LOX_TAG_BYTES": ANY_TAG_BYTES,
    "LOX_OP_PLUS": BINARY_OP_PLUS,
    "LOX_OP_MINUS": BINARY_OP_MINUS,
    "LOX_OP_STAR": BINARY_OP_STAR,
    "LOX_OP_SLASH": BINARY_OP_SLASH,
    "LOX_OP_SLASH_SLASH": BINARY_OP_SLASH_SLASH,
    "LOX_OP_PERCENT": BINARY_OP_PERCENT,
    "LOX_OP_STAR_STAR": BINARY_OP_STAR_STAR,
    "LOX_OP_AMPERSAND": BINARY_OP_AMPERSAND,
    "LOX_OP_PIPE": BINARY_OP_PIPE,
    "LOX_OP_CARET": BINARY_OP_CARET,
    "LOX_OP_LESS_LESS": BINARY_OP_LESS_LESS,
    "LOX_OP_GREATER_GREATER": BINARY_OP_GREATER_GREATER,
    "LOX_OP_GREATER_GREATER_GREATER": BINARY_OP_GREATER_GREATER_GREATER,
    "LOX_CMP_LESS": COMPARE_OP_LESS,
    "LOX_CMP_LESS_EQUAL": COMPARE_OP_LESS_EQUAL,
    "LOX_CMP_GREATER": COMPARE_OP_GREATER,
    "LOX_CMP_GREATER_EQUAL": COMPARE_OP_GREATER_EQUAL,
    "LOX_SHIFT_LEFT": SHIFT_OP_LEFT,
    "LOX_SHIFT_RIGHT": SHIFT_OP_RIGHT,
    "LOX_SHIFT_RIGHT_LOGICAL": SHIFT_OP_RIGHT_LOGICAL,
}


def instance_struct(word_count: int) -> Any:
    """Struct de instância: header (`class`, bitmap) + `word_count` slots i64."""
    return llvm_ir.literal_struct([_I8_PTR, _INT, *([_INT] * word_count)])


def instance_bytes(word_count: int) -> int:
    """Tamanho alocado da instância (header + slots), em bytes."""
    return INSTANCE_HEADER_BYTES + WORD_BYTES * word_count


def bound_method_type() -> Any:
    """Env de um bound method: `{closure, this}`."""
    return llvm_ir.literal_struct([_I8_PTR, _I8_PTR])


def closure_env_type(capture_count: int) -> Any:
    """Env de closure/célula: um ponteiro por captura."""
    return llvm_ir.literal_struct([_I8_PTR] * capture_count)


def optional_scalar_type(payload: Any) -> Any:
    """`T?` escalar: `{presente, payload}` (ADR-0047)."""
    return llvm_ir.literal_struct([_BOOL, payload])


# Mensagens que o interpretador usa em runtime para operando de tipo errado.
# O checker também reporta esses casos; o backend rebaixa para panic site (ADR-0031).
_OPERAND_MESSAGES: dict[TokenType, str] = {
    TokenType.PLUS: "Operands must be two numbers or two strings.",
    TokenType.MINUS: "Operands must be numbers.",
    TokenType.STAR: "Operands must be numbers.",
    TokenType.PERCENT: "Operands must be numbers.",
    TokenType.SLASH: "Operands must be numbers.",
    TokenType.SLASH_SLASH: "Operands must be integers.",
    TokenType.LESS: "Operands must be numbers.",
    TokenType.LESS_EQUAL: "Operands must be numbers.",
    TokenType.GREATER: "Operands must be numbers.",
    TokenType.GREATER_EQUAL: "Operands must be numbers.",
}


class BackendError(Exception):
    """Erro de compilação do backend (exit 65). `line` é `None` quando o nó não tem."""

    INTERNAL_PREFIX = "internal lowering error: "

    def __init__(
        self,
        message: str,
        line: int | None = None,
        *,
        code: Code = Code.BACKEND_INTERNAL,
    ) -> None:
        if code is Code.BACKEND_INTERNAL and not message.startswith("internal "):
            message = f"{self.INTERNAL_PREFIX}{message}"
        super().__init__(message)
        self.message = message
        self.line = line
        self.code = code


class ValueType(Enum):
    INT = auto()
    FLOAT = auto()
    BOOL = auto()
    STRING = auto()
    BYTES = auto()
    NIL = auto()
    FUNCTION = auto()
    CLASS = auto()
    INSTANCE = auto()
    RANGE = auto()
    LIST = auto()
    MAP = auto()
    TUPLE = auto()
    ENUM = auto()
    ANY = auto()


NUMERIC = (ValueType.INT, ValueType.FLOAT)


@dataclass(frozen=True)
class FnSig:
    """Assinatura de um valor de função, derivada do `FnTy` do checker.

    Em variádicos, o último item de `params` é a `List` do rest e
    `vararg_element` guarda o descritor do elemento.
    """

    params: tuple[TypeDesc, ...]
    ret: TypeDesc
    min_params: int
    variadic: bool = False
    vararg_element: TypeDesc | None = None


@dataclass(frozen=True)
class TypeDesc:
    """Tipo representável no backend; `fn` só existe para `ValueType.FUNCTION`."""

    ty: ValueType
    fn: FnSig | None = None
    optional: bool = False
    class_name: str | None = None
    interface_name: str | None = None

    def same_as(self, other: TypeDesc) -> bool:
        enum_name_ok = (
            self.ty is ValueType.ENUM
            and other.ty is ValueType.ENUM
            and (
                self.class_name is None
                or other.class_name is None
                or self.class_name == other.class_name
            )
        )
        return (
            self.ty is other.ty
            and self.fn == other.fn
            and self.optional == other.optional
            and (enum_name_ok or self.class_name == other.class_name)
            and self.interface_name == other.interface_name
        )


_VALUE_TYPE_NAMES: dict[ValueType, str] = {
    ValueType.INT: "Int",
    ValueType.FLOAT: "Float",
    ValueType.BOOL: "Bool",
    ValueType.STRING: "String",
    ValueType.BYTES: "Bytes",
    ValueType.NIL: "Nil",
    ValueType.ANY: "Any",
    ValueType.RANGE: "Range",
    ValueType.LIST: "List",
    ValueType.MAP: "Map",
    ValueType.TUPLE: "Tuple",
}


def desc_name(desc: TypeDesc) -> str:
    """Nome da linguagem para uma representação (nunca o nome interno da `ValueType`).

    Mensagens de diagnóstico e de lacuna do backend usam a mesma grafia da fonte
    (`Int`, `Float`, `Int?`, `fn(Int) -> Int`, nome curto da classe); `ValueType.name`
    vaza `INT`/`FLOAT` e diverge do checker.
    """
    name = _base_desc_name(desc)
    return f"{name}?" if desc.optional else name


def _base_desc_name(desc: TypeDesc) -> str:
    if desc.ty in (ValueType.CLASS, ValueType.INSTANCE, ValueType.ENUM):
        if desc.class_name is not None:
            return desc.class_name.rsplit("$", 1)[-1]
        return desc.ty.name.lower()
    if desc.ty is ValueType.FUNCTION:
        return _fn_desc_name(desc.fn)
    return _VALUE_TYPE_NAMES[desc.ty]


def _fn_desc_name(sig: FnSig | None) -> str:
    if sig is None:
        return "fn"
    params = [desc_name(param) for param in sig.params]
    if sig.variadic and sig.vararg_element is not None and params:
        params[-1] = f"...{desc_name(sig.vararg_element)}"
    return f"fn({', '.join(params)}) -> {desc_name(sig.ret)}"


@dataclass(frozen=True)
class Binding:
    """Variável: slot de memória (`alloca`/global) ou célula, e seu tipo."""

    storage: Any
    ty: ValueType
    sig: FnSig | None = None
    optional: bool = False
    cell: bool = False
    function: FunctionInfo | None = None
    class_name: str | None = None
    layout_key: str | None = None
    generic: Any = None
    generic_node: Any = None
    interface_name: str | None = None
    mutable: bool = True
    # Tipo da linguagem da última declaração do nome (não a representação do slot).
    # Uma redeclaração global só pode reusar um slot `Any` quando este tipo não muda.
    lang_ty: Ty | None = None
    # Slot `Any` de uma declaração anotada sem inicializador: a leitura pode ser nil.
    # Coerções para um tipo não-opcional não têm representação (E4001 declarado).
    uninitialized_any: bool = False

    @property
    def desc(self) -> TypeDesc:
        return TypeDesc(
            self.ty,
            self.sig,
            self.optional,
            self.class_name,
            self.interface_name,
        )


@dataclass(frozen=True)
class FunctionInfo:
    """Assinatura já emitida: função LLVM e assinatura do checker."""

    ir: Any
    params: list[Param]
    fn_sig: FnSig
    this_class: str | None = None
    # Classe léxica para `super` em funções locais/lambdas: não implica ABI de `this`.
    method_class: str | None = None
    is_init: bool = False
    type_subst: dict[str, Any] | None = None
    this_interface: str | None = None
    # Stack trace (ADR-0089): nome exibível e posição da declaração (R1015).
    trace_name: str = ""
    decl_file: str = ""
    decl_line: int = 0
    decl_column: int = 1
    fn_ty: FnTy | None = None


@dataclass(frozen=True)
class Value:
    """Valor no IR. `NIL` não tem representação em LLVM: `llvm` fica `None`."""

    ty: ValueType
    llvm: Any = None
    sig: FnSig | None = None
    optional: bool = False
    class_name: str | None = None
    function: FunctionInfo | None = None
    generic: Any = None
    generic_node: Any = None
    interface_name: str | None = None
    # `True` quando o valor é um zero de recheio depois de um panic site: a
    # avaliação já emitiu o `Rxxxx` e o código é inalcançável. A coerção troca
    # esse lixo por um zero do tipo esperado em vez de estourar (I1/#244).
    error: bool = False
    # `True` quando o `Any` veio de um slot que pode estar nil (ver `Binding`).
    uninitialized_any: bool = False

    @property
    def desc(self) -> TypeDesc:
        return TypeDesc(
            self.ty,
            self.sig,
            self.optional,
            self.class_name,
            self.interface_name,
        )


def merge_callable_metadata(left: Value, right: Value) -> tuple[Any, Any, Any]:
    """Metadados de chamada comuns aos dois ramos de um `phi`.

    Um ramo `nil` não tem metadados: o valor não-nulo é o único que pode ser
    chamado. Dois valores de função só compartilham metadados quando são a
    **mesma** função (ou a mesma lambda genérica); caso contrário o resultado
    fica sem `FunctionInfo` e a chamada indireta precisa recusar defaults.
    """
    if left.ty is ValueType.NIL:
        return (right.function, right.generic, right.generic_node)
    if right.ty is ValueType.NIL:
        return (left.function, left.generic, left.generic_node)
    if left.function is not None and left.function is right.function:
        return (left.function, None, None)
    if (
        left.generic is not None
        and left.generic is right.generic
        and left.generic_node is right.generic_node
    ):
        return (None, left.generic, left.generic_node)
    return (None, None, None)


@dataclass(frozen=True)
class CaptureBinding:
    """Uma captura já resolvida: decl, nome e binding (célula) do escopo externo."""

    decl: DeclId
    name: str
    binding: Binding


@dataclass(frozen=True)
class FieldLayout:
    name: str
    ty: TypeDesc
    mutable: bool
    initializer: TExpr | None
    index: int
    line: int
    column: int = 0
    # Anotação declarada (não achatada em `TypeDesc`), para propagar `List[T]`/
    # `Map[K, V]` ao lowering de literais em campos.
    annotation: Ty | None = None
    # Offset absoluto em palavras de 8 bytes, já contando o header da instância
    # (`class` + bitmap). Um campo `Any` ocupa duas palavras (ADR-0145).
    slot: int = 0


def field_words(fields: list[FieldLayout]) -> int:
    """Palavras de 8 bytes ocupadas pelos campos: 2 para `Any`, 1 para o resto."""
    return sum(2 if field.ty.ty is ValueType.ANY else 1 for field in fields)


@dataclass
class MethodLayout:
    name: str
    info: FunctionInfo
    index: int
    node: TFunction | None = None
    thunk: Any = None


@dataclass
class ClassLayout:
    name: str
    id: int
    fields: list[FieldLayout]
    methods: list[MethodLayout]
    init: FunctionInfo | None
    init_node: TFunction | None = None
    super_name: str | None = None
    super_layout: ClassLayout | None = None
    local: bool = False
    ir_name: str | None = None
    display_name: str | None = None
    generic: bool = False
    init_method: MethodLayout | None = None
    vtable_size: int = 0
    interfaces: tuple[str, ...] = ()
    ctor: Any = None
    instance_type: Any = None
    # Declaração da classe: nome exibível nos frames e posição do R1015 no ctor.
    decl_token: Span | None = None
    # `DeclId` da classe-fonte; `None` em classes sintéticas (`Exception`/`RuntimeError`).
    decl: DeclId | None = None
    # `Exception`/`RuntimeError`: ctor sintético de 1 argumento (`message`),
    # sem `init` no AST. Ver `_ctor_body`/`_call_class`.
    synthetic_exception: bool = False

    @property
    def display(self) -> str:
        return self.display_name or self.name

    def field(self, name: str) -> FieldLayout | None:
        for field in self.fields:
            if field.name == name:
                return field
        if self.super_layout is not None:
            return self.super_layout.field(name)
        return None

    def method(self, name: str) -> MethodLayout | None:
        for method in self.methods:
            if method.name == name:
                return method
        if self.super_layout is not None:
            return self.super_layout.method(name)
        return None

    def effective_init(self) -> FunctionInfo | None:
        if self.init is not None:
            return self.init
        if self.super_layout is not None:
            return self.super_layout.effective_init()
        return None

    def field_count(self) -> int:
        base = 0 if self.super_layout is None else self.super_layout.field_count()
        return base + len(self.fields)

    def word_count(self) -> int:
        """Palavras de payload (sem o header) dos campos, incluindo a base."""
        base = 0 if self.super_layout is None else self.super_layout.word_count()
        return base + field_words(self.fields)

    def all_fields(self) -> list[FieldLayout]:
        base = [] if self.super_layout is None else self.super_layout.all_fields()
        return [*base, *self.fields]

    def effective_interfaces(self) -> list[str]:
        """Interfaces próprias + herdadas, sem duplicata e da derivada para a base."""
        names = list(self.interfaces)
        if self.super_layout is not None:
            for name in self.super_layout.effective_interfaces():
                if name not in names:
                    names.append(name)
        return names


def _unsupported(what: str, line: int | None) -> BackendError:
    return BackendError(
        f"{what} is not supported by the backend yet.",
        line,
        code=Code.BACKEND_UNSUPPORTED,
    )
