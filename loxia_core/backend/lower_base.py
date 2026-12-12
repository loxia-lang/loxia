# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contexto compartilhado pelos módulos do lowering.

O lowering é dividido por responsabilidade: funções, variáveis, tipos/optionais,
classes, chamadas e strings. Cada mixin acessa o mesmo `Lowerer`; este módulo declara
os atributos do contexto e deixa a resolução de métodos cruzados para o MRO/`__getattr__`.
Nenhuma ABI é definida aqui: as representações ficam em `lower_model.py` e seguem o
ADR-0048.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loxia_core.backend import llvm_ir
from loxia_core.backend.control_ir import ControlIR, ControlIRBuilder
from loxia_core.backend.lower_model import (
    _I32,
    Binding,
    ClassLayout,
    FieldLayout,
    FunctionInfo,
    MethodLayout,
    TypeDesc,
    Value,
    ValueType,
)
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import Span
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import ListTy, MapTy, Ty
from loxia_core.thir import (
    Decl,
    DeclId,
    FnId,
    Storage,
    TClass,
    TExpr,
    TFunction,
    TModule,
    TStmt,
)
from loxia_core.thir import (
    TCall as Call,
)
from loxia_core.thir import (
    TGet as Get,
)
from loxia_core.thir import (
    TRange as Range,
)
from loxia_core.thir import (
    TVar as Variable,
)


@dataclass
class CleanupContext:
    """Cleanup ativo do lowering: frame de `try` e/ou `finally` pendente.

    `frame is None` significa que o frame já foi desempilhado (corpo de `except` ou
    `finally`); `finally_body is None` significa que o `try` não tem `finally`.
    """

    frame: Any | None
    finally_body: tuple[TStmt, ...] | None
    scopes_depth: int
    unwound: bool = False
    handler: Any | None = None
    # Verdadeiro enquanto o próprio `finally` deste contexto está sendo emitido:
    # um `break`/`return` dentro dele não pode reemitir o mesmo `finally`.
    emitting: bool = False


@dataclass
class LoopContext:
    """Alvos de `break`/`continue` do laço mais interno.

    `cleanup_depth` é o tamanho da pilha de `try` na entrada do laço: ao sair por
    `break`/`continue`, só os `finally` abertos dentro do laço precisam rodar.
    """

    break_block: Any
    continue_block: Any
    cleanup_depth: int


@dataclass(frozen=True)
class SyntheticKey:
    """Chave de binding sem `Decl` de origem (classe sintética ou instanciação genérica)."""

    kind: str
    name: str


type BindingKey = DeclId | SyntheticKey


class LoweringBase:
    """Atributos e escape hatch para chamadas entre os mixins do lowering."""

    module: Any
    # O THIR é a árvore de entrada (ADR-0149/ADR-0154): o lowering não lê o AST
    # nem as tabelas por identidade do checker. `decls` é o índice id → declaração.
    thir: TModule
    decls: dict[DeclId, Decl]
    source_path: str
    debug: bool
    main: Any
    _builder: Any = None
    _control: ControlIR
    _runtime: Any
    _extern_values: dict[str, Any]
    _messages: Any
    _displays: Any
    _poison_count: int
    _string_count: int
    _function_counter: int
    _scopes: list[dict[DeclId, Binding]]
    _captures: dict[DeclId, Binding]
    _globals: dict[BindingKey, Binding]
    _class_keys: dict[str, BindingKey]
    _interface_decls: dict[str, DeclId]

    def _class_key(self, layout: ClassLayout) -> BindingKey:
        """Chave do valor de classe: decl da fonte, sintética ou decl local."""
        key = self._class_keys.get(layout.name)
        if key is not None:
            return key
        if layout.synthetic_exception:
            return SyntheticKey("exception", layout.name)
        if layout.generic:
            return SyntheticKey("generic", layout.name)
        if layout.decl is not None:
            return layout.decl
        return SyntheticKey("class", layout.name)

    def _class_index(self, index: int) -> int:
        """Id de classe do usuário; 900/901 são reservados pelas sintéticas.

        `Exception`/`RuntimeError` usam 900/901 (contrato do runtime: `instance_display`
        lê o id 900 e a cadeia de descritores) e nenhuma classe do usuário pode colidir
        (#477). O deslocamento de 2 mantém o mapa injetivo e não muda nenhum id < 900,
        então o corpus congelado e o `.ll` continuam byte a byte.
        """
        if index < 900:
            return index
        return index + 2

    def _class_binding(self, name: str) -> Binding | None:
        """Valor da classe no escopo mais interno: binding de classe local ou
        capturada (pelo `class_name`/`layout_key` do próprio binding), senão o
        slot global/sintético de `_class_keys`."""
        for scope in reversed(self._scopes):
            for binding in scope.values():
                if binding.class_name == name and binding.layout_key is not None:
                    return binding
        for binding in self._captures.values():
            if binding.class_name == name and binding.layout_key is not None:
                return binding
        key = self._class_keys.get(name)
        if key is None:
            return None
        return self._globals.get(key)

    _top_level: dict[FnId, FunctionInfo]
    _class_names: set[str]
    _classes: dict[str, ClassLayout]
    _local_class_counter: int
    _function_ir: Any
    _return_type_desc: TypeDesc
    _in_init: bool
    _in_interface_default: bool
    _method_class: str | None
    _type_subst: dict[str, Ty]
    _enum_layouts: dict[str, Any]
    _cleanup_stack: list[CleanupContext]
    _loop_stack: list[LoopContext]
    _handler_exception: Any | None
    _enum_names: dict[str, Any]
    _list_expected_element: Ty | None
    _map_expected_key: Ty | None
    _map_expected_value: Ty | None
    _generic_fns: dict[DeclId, TFunction]
    # Chave estável: (FnId, tuple[Ty] estrutural). `FnId` de função e o `Decl`
    # sintético de lambda saem do mesmo contador do THIR; `Ty` é frozen/hashável.
    _generic_fn_cache: dict[tuple[FnId, tuple[Ty, ...]], FunctionInfo]
    _generic_symbols: dict[str, DeclId]
    _generic_class_layouts: dict[str, ClassLayout]
    _generic_class_by_source: dict[str, list[ClassLayout]]
    _generic_class_nodes: dict[str, TClass]
    _generic_descriptors: Any
    _interface_method_infos: dict[str, dict[str, FunctionInfo]]
    _emitted_generic_classes: set[str]
    _pending_generic_classes: list[ClassLayout]
    type_aliases: dict[str, Ty]

    @property
    def builder(self) -> Any:
        """Target builder, wrapped by the control IR (ADR-0153)."""
        return self._builder

    @builder.setter
    def builder(self, value: Any) -> None:
        if value is not None and not isinstance(value, ControlIRBuilder):
            control = getattr(self, "_control", None)
            if control is not None:
                value = ControlIRBuilder(value, control)
        self._builder = value
        control = getattr(self, "_control", None)
        if control is not None and value is not None:
            control.observe(value)

    # Métodos compartilhados entre mixins. O MRO resolve para a implementação real.
    def _expr(self, expr: TExpr) -> Value:
        raise NotImplementedError

    def _decl(self, decl: DeclId) -> Decl:
        return self.decls[decl]

    def _global_ref_name(self, expr: TExpr) -> str | None:
        """Nome de uma variável resolvida fora do escopo local (global/builtin)."""
        if isinstance(expr, Variable) and expr.ref.storage in (
            Storage.GLOBAL,
            Storage.BUILTIN,
            Storage.UNRESOLVED,
        ):
            return expr.ref.name
        return None

    def _decl_name(self, decl: DeclId) -> str:
        return self.decls[decl].name

    def _decl_span(self, decl: DeclId) -> Span | None:
        return self.decls[decl].span

    def _decl_line(self, decl: DeclId) -> int:
        span = self.decls[decl].span
        return 0 if span is None else span.start.line

    @staticmethod
    def _line(span: Span | None) -> int:
        return 0 if span is None else span.start.line

    @staticmethod
    def _column(span: Span | None) -> int:
        if span is None or span.start.column is None:
            return 0
        return span.start.column

    def _function_info(
        self,
        fn: TFunction,
        *,
        llvm_name: str | None = None,
        this_class: str | None = None,
        this_interface: str | None = None,
        is_init: bool = False,
        allow_generic: bool = False,
    ) -> FunctionInfo:
        raise NotImplementedError

    def _emit_function(self, info: FunctionInfo, fn: TFunction, captures: Any) -> None:
        raise NotImplementedError

    def _stack_enter(self, info: FunctionInfo) -> None:
        raise NotImplementedError

    def _stack_leave(self) -> None:
        raise NotImplementedError

    def _arity_message(self, minimum: int, maximum: int, count: int) -> str:
        raise NotImplementedError

    def _call_generic(self, fn: TFunction, expr: Call) -> Value:
        raise NotImplementedError

    def _range_expr(self, expr: Range) -> Value:
        raise NotImplementedError

    def _range_call(self, expr: Call) -> Value:
        raise NotImplementedError

    def _call_generic_class(self, name: str, expr: Call) -> Value:
        raise NotImplementedError

    def _call_list_method(self, expr: Call, obj: Value) -> Value:
        raise NotImplementedError

    def _list_len(self, value: Value) -> Value:
        raise NotImplementedError

    def _call_map_method(self, expr: Call, obj: Value) -> Value:
        raise NotImplementedError

    def _map_len(self, value: Value) -> Value:
        raise NotImplementedError

    def _map_equal(self, left: Value, right: Value) -> Value:
        raise NotImplementedError

    def _unbox_value(self, raw: Any, desc: TypeDesc, line: int | None) -> Value:
        raise NotImplementedError

    def _tuple_get(self, expr: Any, obj: Value) -> Value:
        raise NotImplementedError

    def _tuple_len(self, value: Value) -> Value:
        raise NotImplementedError

    def _chars(self, expr: Call) -> Value:
        raise NotImplementedError

    def _enum_construct(self, expr: Call) -> Value:
        raise NotImplementedError

    def _enum_get(self, expr: Get) -> Value:
        raise NotImplementedError

    def _primitive_call(self, primitive: Any, expr: Call) -> Value:
        raise NotImplementedError

    def _call_generic_lambda(self, callee: Value, expr: Call) -> Value:
        raise NotImplementedError

    def _build_closure(self, info: Any, captures: Any, display: str) -> Value:
        raise NotImplementedError

    def _unbox_any(self, value: Value, desc: TypeDesc, line: int | None) -> Value:
        raise NotImplementedError

    def _math_call(self, expr: Call) -> Value:
        raise NotImplementedError

    def _parse_call(self, expr: Call, desc: TypeDesc) -> Value:
        raise NotImplementedError

    def _instantiate_class(self, name: str, args: tuple[Ty, ...], line: int | None) -> TypeDesc:
        raise NotImplementedError

    def _subst_ty(self, ty: Ty) -> Ty:
        raise NotImplementedError

    def _class_display(self, class_name: str) -> str:
        raise NotImplementedError

    def _type_desc(self, ty: Ty, line: int | None) -> TypeDesc:
        raise NotImplementedError

    def _storage_llvm_type(self, desc: TypeDesc) -> Any:
        raise NotImplementedError

    def _param_llvm_type(self, desc: TypeDesc) -> Any:
        """Tipo LLVM de um parâmetro; `Nil` vira um `i32` dummy.

        `Nil` não tem representação de valor: como parâmetro, ele precisa de um
        slot concreto para o ABI e para a captura em célula. O valor em si continua
        sendo `ValueType.NIL` (sem payload).
        """
        if desc.ty is ValueType.NIL:
            return _I32
        return self._storage_llvm_type(desc)

    def _arg_llvm(self, value: Value, desc: TypeDesc) -> Any:
        """Valor LLVM de um argumento; `nil` vira `0` no slot dummy."""
        if desc.ty is ValueType.NIL:
            return llvm_ir.constant(_I32, 0)
        return value.llvm

    def _zero_desc(self, desc: TypeDesc) -> Value:
        raise NotImplementedError

    def _zero(self, ty: ValueType) -> Value:
        raise NotImplementedError

    def _plain_equality(self, left: Value, right: Value, operator: TokenType) -> Value:
        raise NotImplementedError

    def _class_layout_for_type(self, name: str) -> ClassLayout | None:
        raise NotImplementedError

    def _bound_method(self, instance: Value, layout: ClassLayout, method: MethodLayout) -> Value:
        raise NotImplementedError

    def _interface_has_method(self, interface: str, name: str) -> bool:
        raise NotImplementedError

    def _interface_bound_method(
        self, instance: Value, interface: str, name: str, span: Span | None
    ) -> Value:
        raise NotImplementedError

    def _len(self, expr: Call) -> Value:
        raise NotImplementedError

    def _str(self, expr: Call) -> Value:
        raise NotImplementedError

    def _repr(self, expr: Call) -> Value:
        raise NotImplementedError

    def _load_binding(self, binding: Binding) -> Value:
        raise NotImplementedError

    def _some(self, desc: TypeDesc, value: Value) -> Value:
        raise NotImplementedError

    def _box_value(self, value: Value, line: int | None) -> Value:
        raise NotImplementedError

    def _unwrap(
        self,
        value: Value,
        line: int,
        message: str,
        *,
        column: int = 0,
        code: Code = Code.RUNTIME_ERROR,
    ) -> Value:
        raise NotImplementedError

    def _coerce(
        self,
        value: Value,
        expected: TypeDesc,
        line: int | None,
        *,
        source: TExpr | None = None,
    ) -> Value:
        raise NotImplementedError

    def _expr_with_expected(self, expr: TExpr, ty: Ty | None) -> Value:
        """Lowers `expr` with `ty` as the expected annotation.

        Mirrors the variable-declaration path: `[]`/`{}` inside a field
        assignment or initializer pick the declared element/key type, which is
        what lets the literal choose typed storage.
        """
        if ty is not None:
            ty = self._subst_ty(ty)
        saved_element = self._list_expected_element
        saved_key = self._map_expected_key
        saved_value = self._map_expected_value
        if isinstance(ty, ListTy):
            self._list_expected_element = ty.element
        if isinstance(ty, MapTy):
            self._map_expected_key = ty.key
            self._map_expected_value = ty.value
        try:
            return self._expr(expr)
        finally:
            self._list_expected_element = saved_element
            self._map_expected_key = saved_key
            self._map_expected_value = saved_value

    def _field_slot(self, value: Value, field: FieldLayout) -> Any:
        raise NotImplementedError

    def _cstring_pointer(self, text: str) -> Any:
        raise NotImplementedError

    def _poison(
        self,
        target: Token | int | Span | None,
        message: str,
        *,
        column: int = 0,
        code: Code = Code.RUNTIME_ERROR,
    ) -> None:
        raise NotImplementedError

    def _push_cleanup(
        self,
        frame: Any | None,
        finally_body: tuple[TStmt, ...] | None,
        *,
        scopes_depth: int,
    ) -> CleanupContext:
        """Registra um `try` ativo para o `return` desempilhar frame/finally."""
        context = CleanupContext(frame, finally_body, scopes_depth)
        self._cleanup_stack.append(context)
        self._control.push_cleanup()
        return context

    def _pop_cleanup(self, context: CleanupContext) -> None:
        """Remove o contexto no fim léxico do `try`.

        Um `return` pode já ter consumido o contexto (e os de fora) ao desenrolar a
        pilha; nesse caso o pop léxico é no-op, não erro.
        """
        if self._cleanup_stack and self._cleanup_stack[-1] is context:
            self._cleanup_stack.pop()
            if not context.unwound:
                self._control.pop_cleanup()

    def __getattr__(self, name: str) -> Any:
        # Demais métodos definidos em outro mixin são resolvidos pelo MRO em runtime.
        raise AttributeError(name)
