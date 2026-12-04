# SPDX-License-Identifier: MIT OR Apache-2.0
"""Listas (L6): runtime boxeado, literais, índice, métodos, `len` e igualdade."""

from __future__ import annotations

from typing import Any

from loxia_core.backend import llvm_ir
from loxia_core.backend.lower_base import LoweringBase
from loxia_core.backend.lower_model import (
    _ANY,
    _FLOAT,
    _I8_PTR,
    _I32,
    _INT,
    _VOID,
    ANY_TAG_BOOL,
    ANY_TAG_FLOAT,
    ANY_TAG_INT,
    ANY_TAG_NIL,
    ANY_TAG_STRING,
    LIST_KIND_BOXED,
    BackendError,
    TypeDesc,
    Value,
    ValueType,
    _unsupported,
    desc_name,
)
from loxia_core.diagnostics.codes import Code
from loxia_core.frontend.ty import ListTy, MapTy
from loxia_core.thir import (
    TCall as Call,
)
from loxia_core.thir import (
    TConst as Literal,
)
from loxia_core.thir import (
    TExpr,
)
from loxia_core.thir import (
    TGet as Get,
)
from loxia_core.thir import (
    TIndex as Index,
)
from loxia_core.thir import (
    TIndexSet as IndexSet,
)
from loxia_core.thir import (
    TList as ListLiteral,
)
from loxia_core.thir import (
    TMap as MapLiteral,
)


class ContainerLowering(LoweringBase):
    def _element_desc(self, expr: TExpr, line: int | None) -> TypeDesc:
        # O narrowing pode mudar `Any` para `List[T]`; o fluxo manda na descrição
        # do elemento, a representação continua a do slot.
        ty = expr.ty
        if not isinstance(ty, ListTy):
            ty = expr.storage_ty
        if isinstance(ty, ListTy):
            return self._type_desc(self._subst_ty(ty.element), line)
        if self._list_expected_element is not None:
            return self._type_desc(self._subst_ty(self._list_expected_element), line)
        raise _unsupported("List element type", line)

    def _list_storage_kind(self, expr: ListLiteral, line: int | None) -> int:
        """Typed storage for a literal whose element type is a scalar.

        Optional, union, class and function elements stay boxed (`LIST_KIND_BOXED`); the
        runtime promotes a typed list on the first mismatching push, so the
        choice is an optimization, never a semantic one.
        """
        try:
            desc = self._element_desc(expr, line)
        except BackendError:
            return LIST_KIND_BOXED
        if (
            desc.optional
            or desc.fn is not None
            or desc.class_name is not None
            or desc.interface_name is not None
        ):
            return LIST_KIND_BOXED
        if desc.ty is ValueType.INT:
            return ANY_TAG_INT
        if desc.ty is ValueType.FLOAT:
            return ANY_TAG_FLOAT
        if desc.ty is ValueType.BOOL:
            return ANY_TAG_BOOL
        if desc.ty is ValueType.STRING:
            return ANY_TAG_STRING
        return LIST_KIND_BOXED

    def _list_literal(self, expr: ListLiteral) -> Value:
        kind = self._list_storage_kind(expr, self._line(expr.span))
        if kind != LIST_KIND_BOXED:
            raw = self.builder.call(
                self._function("lox_list_new_typed", _I8_PTR, [_I32]),
                [llvm_ir.constant(_I32, kind)],
            )
        else:
            raw = self.builder.call(self._function("lox_list_new", _I8_PTR, []), [])
        for item in expr.items:
            value = self._expr(item)
            boxed = self._box_value(value, None)
            self.builder.call(
                self._function("lox_list_push", _VOID, [_I8_PTR, _INT, _INT]),
                [
                    raw,
                    self.builder.extract_value(boxed.llvm, 0),
                    self.builder.extract_value(boxed.llvm, 1),
                ],
            )
        return Value(ValueType.LIST, raw)

    def _map_types(self, expr: TExpr, line: int | None) -> tuple[TypeDesc, TypeDesc]:
        ty = expr.ty
        if not isinstance(ty, MapTy):
            ty = expr.storage_ty
        if isinstance(ty, MapTy):
            return (
                self._type_desc(self._subst_ty(ty.key), line),
                self._type_desc(self._subst_ty(ty.value), line),
            )
        if self._map_expected_key is not None and self._map_expected_value is not None:
            return (
                self._type_desc(self._subst_ty(self._map_expected_key), line),
                self._type_desc(self._subst_ty(self._map_expected_value), line),
            )
        if isinstance(expr, MapLiteral) and not expr.entries:
            return TypeDesc(ValueType.ANY), TypeDesc(ValueType.ANY)
        if isinstance(expr, MapLiteral) and expr.entries:
            key_ty = expr.entries[0][0].storage_ty
            value_ty = expr.entries[0][1].storage_ty
            key_desc = (
                self._type_desc(key_ty, line)
                if key_ty is not None
                else self._literal_desc(expr.entries[0][0])
            )
            value_desc = (
                self._type_desc(value_ty, line)
                if value_ty is not None
                else self._literal_desc(expr.entries[0][1])
            )
            return key_desc, value_desc
        raise _unsupported("Map key/value type", line)

    def _literal_desc(self, expr: TExpr) -> TypeDesc:
        if isinstance(expr, Literal):
            value = expr.value
            if value is None:
                return TypeDesc(ValueType.NIL)
            if isinstance(value, bool):
                return TypeDesc(ValueType.BOOL)
            if isinstance(value, int):
                return TypeDesc(ValueType.INT)
            if isinstance(value, float):
                return TypeDesc(ValueType.FLOAT)
            if isinstance(value, str):
                return TypeDesc(ValueType.STRING)
        if isinstance(expr, ListLiteral):
            return TypeDesc(ValueType.LIST)
        if isinstance(expr, MapLiteral):
            return TypeDesc(ValueType.MAP)
        return TypeDesc(ValueType.ANY)

    def _map_literal(self, expr: MapLiteral) -> Value:
        raw = self.builder.call(self._function("lox_map_new", _I8_PTR, []), [])
        for key_expr, value_expr in expr.entries:
            key = self._box_value(self._expr(key_expr), None)
            value = self._box_value(self._expr(value_expr), None)
            self.builder.call(
                self._function(
                    "lox_map_set_literal",
                    _VOID,
                    [_I8_PTR, _INT, _INT, _INT, _INT, _I32, _I32],
                ),
                [
                    raw,
                    self.builder.extract_value(key.llvm, 0),
                    self.builder.extract_value(key.llvm, 1),
                    self.builder.extract_value(value.llvm, 0),
                    self.builder.extract_value(value.llvm, 1),
                    llvm_ir.constant(_I32, self._line(expr.span)),
                    llvm_ir.constant(_I32, self._column(expr.span)),
                ],
            )
        return Value(ValueType.MAP, raw)

    def _list_get(self, expr: Index) -> Value:
        obj = self._narrowed(
            expr.receiver,
            self._expr(expr.receiver),
            self._line(expr.bracket_span),
            failure=(
                expr.bracket_span,
                "Only lists and maps can be indexed.",
                Code.RUNTIME_OPERANDS,
            ),
        )
        if obj.ty is ValueType.TUPLE:
            return self._tuple_get(expr, obj)
        if obj.ty is ValueType.BYTES:
            index = self._coerce(
                self._expr(expr.index), TypeDesc(ValueType.INT), self._line(expr.bracket_span)
            )
            call = self.builder.call(
                self._function(
                    "lox_bytes_at",
                    _INT,
                    [_I8_PTR, _INT, _I32, _I32],
                ),
                [
                    obj.llvm,
                    index.llvm,
                    llvm_ir.constant(_I32, self._line(expr.bracket_span)),
                    llvm_ir.constant(_I32, self._column(expr.bracket_span)),
                ],
            )
            return Value(ValueType.INT, call)
        if obj.ty is ValueType.MAP:
            _key_desc, value_desc = self._map_types(expr.receiver, self._line(expr.bracket_span))
            key = self._box_value(self._expr(expr.index), None)
            raw = self.builder.call(
                self._function(
                    "lox_map_get_checked",
                    _ANY,
                    [_I8_PTR, _INT, _INT, _I32, _I32],
                ),
                [
                    obj.llvm,
                    self.builder.extract_value(key.llvm, 0),
                    self.builder.extract_value(key.llvm, 1),
                    llvm_ir.constant(_I32, self._line(expr.bracket_span)),
                    llvm_ir.constant(_I32, self._column(expr.bracket_span)),
                ],
            )
            return self._unbox_value(raw, value_desc, self._line(expr.bracket_span))
        if obj.ty is not ValueType.LIST:
            raise _unsupported("Indexing this value", self._line(expr.bracket_span))
        index = self._coerce(
            self._expr(expr.index), TypeDesc(ValueType.INT), self._line(expr.bracket_span)
        )
        raw = self.builder.call(
            self._function("lox_list_get", _ANY, [_I8_PTR, _INT, _I32, _I32]),
            [
                obj.llvm,
                index.llvm,
                llvm_ir.constant(_I32, self._line(expr.bracket_span)),
                llvm_ir.constant(_I32, self._column(expr.bracket_span)),
            ],
        )
        return self._unbox_value(
            raw,
            self._element_desc(expr.receiver, self._line(expr.bracket_span)),
            self._line(expr.bracket_span),
        )

    def _list_set(self, expr: IndexSet) -> Value:
        obj = self._narrowed(
            expr.receiver,
            self._expr(expr.receiver),
            self._line(expr.bracket_span),
            failure=(
                expr.bracket_span,
                "Only lists and maps can be indexed.",
                Code.RUNTIME_OPERANDS,
            ),
        )
        if obj.ty is ValueType.MAP:
            _key_desc, value_desc = self._map_types(expr.receiver, self._line(expr.bracket_span))
            key = self._box_value(self._expr(expr.index), None)
            value = self._coerce(self._expr(expr.value), value_desc, self._line(expr.bracket_span))
            boxed = self._box_value(value, None)
            self.builder.call(
                self._function(
                    "lox_map_set",
                    _VOID,
                    [_I8_PTR, _INT, _INT, _INT, _INT, _I32, _I32],
                ),
                [
                    obj.llvm,
                    self.builder.extract_value(key.llvm, 0),
                    self.builder.extract_value(key.llvm, 1),
                    self.builder.extract_value(boxed.llvm, 0),
                    self.builder.extract_value(boxed.llvm, 1),
                    llvm_ir.constant(_I32, self._line(expr.bracket_span)),
                    llvm_ir.constant(_I32, self._column(expr.bracket_span)),
                ],
            )
            return value
        if obj.ty is not ValueType.LIST:
            raise _unsupported("Indexed assignment", self._line(expr.bracket_span))
        index = self._coerce(
            self._expr(expr.index), TypeDesc(ValueType.INT), self._line(expr.bracket_span)
        )
        element = self._element_desc(expr.receiver, self._line(expr.bracket_span))
        value = self._coerce(self._expr(expr.value), element, self._line(expr.bracket_span))
        boxed = self._box_value(value, None)
        self.builder.call(
            self._function("lox_list_set", _VOID, [_I8_PTR, _INT, _INT, _INT, _I32, _I32]),
            [
                obj.llvm,
                index.llvm,
                self.builder.extract_value(boxed.llvm, 0),
                self.builder.extract_value(boxed.llvm, 1),
                llvm_ir.constant(_I32, self._line(expr.bracket_span)),
                llvm_ir.constant(_I32, self._column(expr.bracket_span)),
            ],
        )
        return value

    def _call_list_method(self, expr: Call, obj: Value) -> Value:
        assert isinstance(expr.callee, Get)
        name = expr.callee.name
        line = self._line(expr.callee.name_span)
        column = self._column(expr.callee.name_span)
        list_ty = expr.callee.receiver.ty
        if not isinstance(list_ty, ListTy):
            list_ty = expr.callee.receiver.storage_ty
        if not isinstance(list_ty, ListTy):
            raise _unsupported("List method receiver", line)
        element = self._type_desc(self._subst_ty(list_ty.element), line)
        if name == "push":
            if len(expr.arguments) != 1:
                self._poison(
                    expr.paren_span,
                    "Expected 1 arguments but got 0.",
                    code=Code.RUNTIME_ARITY,
                )
                return Value(ValueType.NIL)
            value = self._expr(expr.arguments[0])
            boxed = self._box_value(value, None)
            self.builder.call(
                self._function("lox_list_push", _VOID, [_I8_PTR, _INT, _INT]),
                [
                    obj.llvm,
                    self.builder.extract_value(boxed.llvm, 0),
                    self.builder.extract_value(boxed.llvm, 1),
                ],
            )
            return Value(ValueType.NIL)
        if name == "pop":
            raw = self.builder.call(
                self._function("lox_list_pop", _ANY, [_I8_PTR, _I32, _I32]),
                [
                    obj.llvm,
                    llvm_ir.constant(_I32, line),
                    llvm_ir.constant(_I32, column),
                ],
            )
            return self._unbox_value(raw, element, line)
        raise _unsupported(f"List method '{name}'", line)

    def _call_map_method(self, expr: Call, obj: Value) -> Value:
        assert isinstance(expr.callee, Get)
        name = expr.callee.name
        line = self._line(expr.callee.name_span)
        column = self._column(expr.callee.name_span)
        _key_desc, value_desc = self._map_types(expr.callee.receiver, line)
        if name in {"get", "has", "remove"}:
            if len(expr.arguments) != 1:
                self._poison(
                    expr.paren_span,
                    "Expected 1 arguments but got 0.",
                    code=Code.RUNTIME_ARITY,
                )
                return Value(ValueType.NIL)
            key = self._box_value(self._expr(expr.arguments[0]), None)
            tag = self.builder.extract_value(key.llvm, 0)
            payload = self.builder.extract_value(key.llvm, 1)
            if name == "has":
                call = self.builder.call(
                    self._function("lox_map_has", _I32, [_I8_PTR, _INT, _INT, _I32, _I32]),
                    [
                        obj.llvm,
                        tag,
                        payload,
                        llvm_ir.constant(_I32, line),
                        llvm_ir.constant(_I32, column),
                    ],
                )
                return Value(
                    ValueType.BOOL,
                    self.builder.icmp_signed("!=", call, llvm_ir.constant(_I32, 0)),
                )
            if name == "remove":
                raw = self.builder.call(
                    self._function("lox_map_remove", _ANY, [_I8_PTR, _INT, _INT, _I32, _I32]),
                    [
                        obj.llvm,
                        tag,
                        payload,
                        llvm_ir.constant(_I32, line),
                        llvm_ir.constant(_I32, column),
                    ],
                )
                return self._unbox_value(raw, value_desc, line)
            optional = TypeDesc(value_desc.ty, value_desc.fn, True, value_desc.class_name)
            raw = self.builder.call(
                self._function("lox_map_get", _ANY, [_I8_PTR, _INT, _INT, _I32, _I32]),
                [
                    obj.llvm,
                    tag,
                    payload,
                    llvm_ir.constant(_I32, line),
                    llvm_ir.constant(_I32, column),
                ],
            )
            return self._unbox_value(raw, optional, line)
        if name in {"keys", "values"}:
            function = "lox_map_keys" if name == "keys" else "lox_map_values"
            raw = self.builder.call(self._function(function, _I8_PTR, [_I8_PTR]), [obj.llvm])
            return Value(ValueType.LIST, raw)
        raise _unsupported(f"Map method '{name}'", line)

    def _map_len(self, value: Value) -> Value:
        return Value(
            ValueType.INT,
            self.builder.call(self._function("lox_map_len", _INT, [_I8_PTR]), [value.llvm]),
        )

    def _map_equal(self, left: Value, right: Value) -> Value:
        call = self.builder.call(
            self._function("lox_map_equal", _I32, [_I8_PTR, _I8_PTR]),
            [left.llvm, right.llvm],
        )
        return Value(
            ValueType.BOOL,
            self.builder.icmp_signed("!=", call, llvm_ir.constant(_I32, 0)),
        )

    def _chars(self, expr: Call) -> Value:
        arguments = [self._expr(argument) for argument in expr.arguments]
        if len(arguments) != 1 or arguments[0].ty is not ValueType.STRING:
            self._poison(expr.paren_span, "chars() expects a string.")
            return Value(ValueType.LIST, llvm_ir.null_pointer())
        return Value(
            ValueType.LIST,
            self.builder.call(
                self._function("lox_chars", _I8_PTR, [_I8_PTR]),
                [arguments[0].llvm],
            ),
        )

    def _list_len(self, value: Value) -> Value:
        call = self.builder.call(self._function("lox_list_len", _INT, [_I8_PTR]), [value.llvm])
        return Value(ValueType.INT, call)

    def _list_equal(self, left: Value, right: Value) -> Value:
        call = self.builder.call(
            self._function("lox_list_equal", _I32, [_I8_PTR, _I8_PTR]),
            [left.llvm, right.llvm],
        )
        result = self.builder.icmp_signed("!=", call, llvm_ir.constant(_I32, 0))
        return Value(ValueType.BOOL, result)

    def _unbox_any(self, value: Value, desc: TypeDesc, line: int | None) -> Value:
        return self._unbox_value(value.llvm, desc, line)

    def _unbox_value(self, raw: Any, desc: TypeDesc, line: int | None) -> Value:
        tag = self.builder.extract_value(raw, 0)
        payload = self.builder.extract_value(raw, 1)

        def convert(inner: TypeDesc) -> Value:
            match inner.ty:
                case ValueType.INT:
                    return Value(ValueType.INT, payload)
                case ValueType.FLOAT:
                    return Value(ValueType.FLOAT, self.builder.bitcast(payload, _FLOAT))
                case ValueType.BOOL:
                    return Value(
                        ValueType.BOOL,
                        self.builder.icmp_signed("!=", payload, llvm_ir.constant(_INT, 0)),
                    )
                case ValueType.STRING:
                    return Value(
                        ValueType.STRING,
                        self.builder.inttoptr(payload, _I8_PTR),
                    )
                case (
                    ValueType.LIST
                    | ValueType.MAP
                    | ValueType.RANGE
                    | ValueType.TUPLE
                    | ValueType.BYTES
                ):
                    return Value(inner.ty, self.builder.inttoptr(payload, _I8_PTR))
                case ValueType.CLASS | ValueType.INSTANCE:
                    return Value(
                        inner.ty,
                        self.builder.inttoptr(payload, _I8_PTR),
                        class_name=inner.class_name,
                        interface_name=inner.interface_name,
                    )
                case ValueType.ENUM:
                    return Value(
                        ValueType.ENUM,
                        self.builder.inttoptr(payload, _I8_PTR),
                    )
                case ValueType.FUNCTION:
                    return Value(
                        ValueType.FUNCTION,
                        self.builder.inttoptr(payload, _I8_PTR),
                        inner.fn,
                    )
                case ValueType.ANY:
                    return Value(ValueType.ANY, raw)
                case ValueType.NIL:
                    return Value(ValueType.NIL)
                case _:
                    raise _unsupported(f"List element type '{desc_name(inner)}'", line)

        if desc.ty is ValueType.NIL:
            return Value(ValueType.NIL)

        if desc.optional:
            some = self._control.new_block(self._function_ir, "list.some")
            nothing = self._control.new_block(self._function_ir, "list.nil")
            end = self._control.new_block(self._function_ir, "list.end")
            present = self.builder.icmp_signed("!=", tag, llvm_ir.constant(_INT, ANY_TAG_NIL))
            self.builder.cbranch(present, some, nothing)
            self.builder = llvm_ir.builder(nothing)
            zero = self._zero_desc(desc)
            self.builder.branch(end)
            none_end = self.builder.block
            self.builder = llvm_ir.builder(some)
            inner = convert(
                TypeDesc(
                    desc.ty,
                    desc.fn,
                    False,
                    desc.class_name,
                    desc.interface_name,
                )
            )
            value = self._some(desc, inner)
            self.builder.branch(end)
            some_end = self.builder.block
            self.builder = llvm_ir.builder(end)
            merged = self.builder.phi(self._storage_llvm_type(desc), "list.optional")
            merged.add_incoming(zero.llvm, none_end)
            merged.add_incoming(value.llvm, some_end)
            return Value(
                desc.ty,
                merged,
                desc.fn,
                True,
                desc.class_name,
            )

        return convert(desc)
