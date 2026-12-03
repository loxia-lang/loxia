# SPDX-License-Identifier: MIT OR Apache-2.0
"""Strings, interpolação, `str`/`repr`/`len` e display de valores."""

from __future__ import annotations

from typing import Any

from loxia_core.backend import llvm_ir
from loxia_core.backend.lower_base import LoweringBase
from loxia_core.backend.lower_model import (
    _FLOAT,
    _I8_PTR,
    _I32,
    _INT,
    LOX_STR,
    Value,
    ValueType,
    _unsupported,
    desc_name,
)
from loxia_core.diagnostics.codes import Code
from loxia_core.thir import (
    TCall as Call,
)
from loxia_core.thir import (
    TInterp as InterpolatedString,
)


def _string_constant(module: Any, value: str, index: int) -> Any:
    """Global de `LoxStr` constante: header + bytes UTF-8 + NUL (layout em `lower_model`)."""
    encoded = value.encode("utf-8")
    data = llvm_ir.cstring(module, value, f"str.data.{index}")
    null = llvm_ir.null_pointer()
    header = llvm_ir.constant_of(
        LOX_STR.llvm_type,
        [
            llvm_ir.constant(_INT, len(encoded)),
            llvm_ir.constant(_INT, len(value)),
            data,
            null,
            llvm_ir.constant(_INT, 0),
            null,
            null,
        ],
    )
    # Não é `constant`: o header tem relocação e em .rodata geraria DT_TEXTREL.
    return llvm_ir.private_global(module, LOX_STR.llvm_type, f"str.{index}", header)


class StringLowering(LoweringBase):
    def _display_pointer(self, display: str) -> Any:
        global_ = self._displays.get(display)
        if global_ is None:
            global_ = llvm_ir.cstring(self.module, display, f"display.{len(self._displays)}")
            self._displays[display] = global_

        return llvm_ir.cstring_pointer(self.builder, global_)

    def _string_literal(self, value: str) -> Value:
        global_ = _string_constant(self.module, value, self._string_count)
        self._string_count += 1
        return Value(ValueType.STRING, self.builder.bitcast(global_, _I8_PTR))

    def _interpolated(self, expr: InterpolatedString) -> Value:
        pieces: list[Value] = []
        for part in expr.parts:
            if isinstance(part, str):
                if part:
                    pieces.append(self._string_literal(part))
            else:
                pieces.append(self._to_string(self._expr(part)))

        if not pieces:
            return self._string_literal("")

        result = pieces[0]
        for piece in pieces[1:]:
            result = self._concat(result, piece)

        return result

    def _to_string(self, value: Value) -> Value:
        if value.optional:
            return self._to_string_optional(value)

        match value.ty:
            case ValueType.STRING:
                return value
            case ValueType.BYTES:
                function = self._function("lox_bytes_str", _I8_PTR, [_I8_PTR])
                return Value(ValueType.STRING, self.builder.call(function, [value.llvm]))
            case ValueType.INT:
                function = self._function("lox_str_from_int", _I8_PTR, [_INT])
                return Value(ValueType.STRING, self.builder.call(function, [value.llvm]))
            case ValueType.FLOAT:
                function = self._function("lox_str_from_double", _I8_PTR, [_FLOAT])
                return Value(ValueType.STRING, self.builder.call(function, [value.llvm]))
            case ValueType.BOOL:
                function = self._function("lox_str_from_bool", _I8_PTR, [_I32])
                widened = self.builder.zext(value.llvm, _I32)
                return Value(ValueType.STRING, self.builder.call(function, [widened]))
            case ValueType.FUNCTION:
                function = self._function("lox_str_from_function", _I8_PTR, [_I8_PTR])
                return Value(ValueType.STRING, self.builder.call(function, [value.llvm]))
            case ValueType.INSTANCE:
                function = self._function("lox_str_from_instance", _I8_PTR, [_I8_PTR])
                return Value(ValueType.STRING, self.builder.call(function, [value.llvm]))
            case ValueType.CLASS:
                display = self._class_display(value.class_name or "?")
                return self._string_literal(display)
            case ValueType.ANY:
                tag = self.builder.extract_value(value.llvm, 0)
                payload = self.builder.extract_value(value.llvm, 1)
                function = self._function("lox_str_from_any", _I8_PTR, [_INT, _INT])
                return Value(
                    ValueType.STRING,
                    self.builder.call(function, [tag, payload]),
                )
            case ValueType.RANGE:
                function = self._function("lox_str_from_range", _I8_PTR, [_I8_PTR])
                return Value(
                    ValueType.STRING,
                    self.builder.call(function, [value.llvm]),
                )
            case ValueType.LIST:
                function = self._function("lox_str_from_list", _I8_PTR, [_I8_PTR])
                return Value(
                    ValueType.STRING,
                    self.builder.call(function, [value.llvm]),
                )
            case ValueType.MAP:
                function = self._function("lox_str_from_map", _I8_PTR, [_I8_PTR])
                return Value(
                    ValueType.STRING,
                    self.builder.call(function, [value.llvm]),
                )
            case ValueType.ENUM:
                function = self._function("lox_str_from_enum", _I8_PTR, [_I8_PTR])
                return Value(
                    ValueType.STRING,
                    self.builder.call(function, [value.llvm]),
                )
            case ValueType.TUPLE:
                function = self._function("lox_str_from_tuple", _I8_PTR, [_I8_PTR])
                return Value(
                    ValueType.STRING,
                    self.builder.call(function, [value.llvm]),
                )
            case ValueType.NIL:
                function = self._function("lox_str_nil", _I8_PTR, [])
                return Value(ValueType.STRING, self.builder.call(function, []))
            case _:
                raise _unsupported(f"String conversion for {desc_name(value.desc)}", None)

    def _to_string_optional(self, value: Value) -> Value:
        tag = self._optional_tag(value)
        some = self._control.new_block(self._function_ir, "opt.str.some")
        nothing = self._control.new_block(self._function_ir, "opt.str.nil")
        end = self._control.new_block(self._function_ir, "opt.str.end")
        self.builder.cbranch(tag, some, nothing)

        self.builder = llvm_ir.builder(nothing)
        nothing_value = self.builder.call(self._function("lox_str_nil", _I8_PTR, []), [])
        nothing_end = self.builder.block
        self.builder.branch(end)

        self.builder = llvm_ir.builder(some)
        some_value = self._to_string(self._optional_payload(value)).llvm
        some_end = self.builder.block
        self.builder.branch(end)

        self.builder = llvm_ir.builder(end)
        merged = self.builder.phi(_I8_PTR, "opt.str")
        merged.add_incoming(nothing_value, nothing_end)
        merged.add_incoming(some_value, some_end)
        return Value(ValueType.STRING, merged)

    def _concat(self, left: Value, right: Value) -> Value:
        function = self._function("lox_str_concat", _I8_PTR, [_I8_PTR, _I8_PTR])
        return Value(ValueType.STRING, self.builder.call(function, [left.llvm, right.llvm]))

    def _repr(self, expr: Call) -> Value:
        arguments = [self._expr(argument) for argument in expr.arguments]
        if len(arguments) != 1:
            self._poison(
                expr.paren_span,
                f"Expected 1 arguments but got {len(arguments)}.",
                code=Code.RUNTIME_ARITY,
            )
            return self._zero(ValueType.STRING)

        argument = arguments[0]
        if argument.optional:
            if argument.ty is not ValueType.STRING:
                # `repr` de não-string é igual a `str`, inclusive nil.
                return self._to_string(argument)
            tag = self._optional_tag(argument)
            some = self._control.new_block(self._function_ir, "repr.some")
            nothing = self._control.new_block(self._function_ir, "repr.nil")
            end = self._control.new_block(self._function_ir, "repr.end")
            self.builder.cbranch(tag, some, nothing)

            self.builder = llvm_ir.builder(nothing)
            nil_value = self.builder.call(self._function("lox_str_nil", _I8_PTR, []), [])
            nothing_end = self.builder.block
            self.builder.branch(end)

            self.builder = llvm_ir.builder(some)
            quote = self._function("lox_str_quote", _I8_PTR, [_I8_PTR])
            some_value = self.builder.call(quote, [self._optional_payload(argument).llvm])
            some_end = self.builder.block
            self.builder.branch(end)

            self.builder = llvm_ir.builder(end)
            merged = self.builder.phi(_I8_PTR, "repr.optional")
            merged.add_incoming(nil_value, nothing_end)
            merged.add_incoming(some_value, some_end)
            return Value(ValueType.STRING, merged)

        if argument.ty is ValueType.ANY:
            tag = self.builder.extract_value(argument.llvm, 0)
            payload = self.builder.extract_value(argument.llvm, 1)
            function = self._function("lox_repr_from_any", _I8_PTR, [_INT, _INT])
            return Value(
                ValueType.STRING,
                self.builder.call(function, [tag, payload]),
            )

        if argument.ty is not ValueType.STRING:
            return self._to_string(argument)

        function = self._function("lox_str_quote", _I8_PTR, [_I8_PTR])
        return Value(ValueType.STRING, self.builder.call(function, [argument.llvm]))

    def _str(self, expr: Call) -> Value:
        arguments = [self._expr(argument) for argument in expr.arguments]
        if len(arguments) != 1:
            self._poison(
                expr.paren_span,
                f"Expected 1 arguments but got {len(arguments)}.",
                code=Code.RUNTIME_ARITY,
            )
            return self._zero(ValueType.STRING)

        return self._to_string(arguments[0])

    def _len(self, expr: Call) -> Value:
        arguments = [
            self._narrowed(
                argument,
                self._expr(argument),
                self._line(expr.paren_span),
                failure=(
                    expr.paren_span,
                    "len() expects a string, a list or a map.",
                    Code.RUNTIME_ERROR,
                ),
            )
            for argument in expr.arguments
        ]
        if len(arguments) != 1:
            self._poison(
                expr.paren_span,
                f"Expected 1 arguments but got {len(arguments)}.",
                code=Code.RUNTIME_ARITY,
            )
            return self._zero(ValueType.INT)

        argument = arguments[0]
        if argument.ty is ValueType.LIST:
            return self._list_len(argument)
        if argument.ty is ValueType.MAP:
            return self._map_len(argument)
        if argument.ty is ValueType.TUPLE:
            return self._tuple_len(argument)
        if argument.ty is ValueType.BYTES:
            function = self._function("lox_bytes_len", _INT, [_I8_PTR])
            return Value(ValueType.INT, self.builder.call(function, [argument.llvm]))
        if argument.ty is ValueType.ENUM:
            raise _unsupported("len of Enum", self._line(expr.paren_span))
        if argument.ty is not ValueType.STRING:
            raise _unsupported("len of non-String", self._line(expr.paren_span))

        function = self._function("lox_str_len", _INT, [_I8_PTR])
        return Value(ValueType.INT, self.builder.call(function, [argument.llvm]))
