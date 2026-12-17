# SPDX-License-Identifier: MIT OR Apache-2.0
"""Enums, `Result` e `match` (L6i, ADR-0061)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from loxia_core.backend import llvm_ir
from loxia_core.backend.lower_base import LoweringBase
from loxia_core.backend.lower_model import (
    _ANY,
    _BOOL,
    _I8_PTR,
    _I32,
    _INT,
    _VOID,
    Binding,
    TypeDesc,
    Value,
    ValueType,
    _unsupported,
)
from loxia_core.diagnostics.codes import Code
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.ty import STRING as TY_STRING
from loxia_core.frontend.ty import EnumTy, Ty, TyVar
from loxia_core.thir import (
    TCall as Call,
)
from loxia_core.thir import TEnum as Enum
from loxia_core.thir import TEnumDecl as EnumDecl
from loxia_core.thir import (
    TGet as Get,
)
from loxia_core.thir import (
    TLiteralPattern as LiteralPattern,
)
from loxia_core.thir import (
    TMatch as Match,
)
from loxia_core.thir import (
    TVariantPattern as VariantPattern,
)
from loxia_core.thir import (
    TWildcardPattern as WildcardPattern,
)


@dataclass(frozen=True)
class EnumVariantLayout:
    name: str
    payload: tuple[Ty, ...]


@dataclass(frozen=True)
class EnumLayout:
    name: str
    enum_id: int
    type_params: tuple[str, ...]
    variants: tuple[EnumVariantLayout, ...]

    def variant(self, name: str) -> EnumVariantLayout | None:
        for variant in self.variants:
            if variant.name == name:
                return variant
        return None


class EnumLowering(LoweringBase):
    def _prepare_enums(self, statements: tuple[Any, ...]) -> None:
        layouts: dict[str, EnumLayout] = {}
        # Result é embutido e sempre o id 0.
        layouts["Result"] = EnumLayout(
            "Result",
            0,
            ("T", "E"),
            (
                EnumVariantLayout("Ok", (TyVar("T", -1),)),
                EnumVariantLayout("Err", (TyVar("E", -2),)),
            ),
        )
        layouts["BytesError"] = EnumLayout(
            "BytesError",
            -1,
            (),
            (
                EnumVariantLayout("InvalidHex", (TY_STRING,)),
                EnumVariantLayout("InvalidBase64", (TY_STRING,)),
                EnumVariantLayout("InvalidUtf8", (TY_STRING,)),
            ),
        )
        next_id = 1
        for stmt in statements:
            if not isinstance(stmt, EnumDecl):
                continue
            enum = stmt.enum
            variants = tuple(
                EnumVariantLayout(
                    variant.name,
                    tuple(variant.payload),
                )
                for variant in enum.variants
            )
            layouts[enum.name] = EnumLayout(
                enum.display_name,
                next_id,
                tuple(parameter.name for parameter in enum.type_params),
                variants,
            )
            next_id += 1
        self._enum_layouts = layouts
        self._enum_names = {
            stmt.enum.name: stmt.enum for stmt in statements if isinstance(stmt, EnumDecl)
        }

    def _cstring_ptr(self, message: str) -> Any:
        return llvm_ir.cstring_pointer(self.builder, self._cstring(message))

    def _enum_decl(self, stmt: Enum) -> None:
        # O layout já foi registrado; a declaração não aloca valor em runtime.
        return

    def _enum_of(self, expr: Any) -> EnumTy | None:
        ty = expr.storage_ty
        return ty if isinstance(ty, EnumTy) else None

    def _enum_payload_descs(
        self, layout: EnumLayout, enum_ty: EnumTy
    ) -> dict[str, tuple[TypeDesc, ...]]:
        mapping = {
            name: arg
            for name, arg in zip(layout.type_params, enum_ty.args, strict=False)
            if not (isinstance(arg, TyVar) and arg.name == name)
        }
        saved = self._type_subst
        try:
            self._type_subst = {**saved, **mapping}
            return {
                variant.name: tuple(
                    self._type_desc(self._subst_ty(item), None) for item in variant.payload
                )
                for variant in layout.variants
            }
        finally:
            self._type_subst = saved

    def _enum_build(
        self,
        layout: EnumLayout,
        variant: EnumVariantLayout,
        expr: Call,
        payload: list[Value],
    ) -> Value:
        count = len(payload)
        raw = self.builder.call(
            self._function("lox_enum_new", _I8_PTR, [_INT, _I8_PTR, _I8_PTR, _INT]),
            [
                llvm_ir.constant(_INT, layout.enum_id),
                self._cstring_ptr(layout.name),
                self._cstring_ptr(variant.name),
                llvm_ir.constant(_INT, count),
            ],
        )
        for index, argument in enumerate(payload):
            boxed = self._box_value(argument, None)
            self.builder.call(
                self._function("lox_enum_set", _VOID, [_I8_PTR, _INT, _INT, _INT]),
                [
                    raw,
                    llvm_ir.constant(_INT, index),
                    self.builder.extract_value(boxed.llvm, 0),
                    self.builder.extract_value(boxed.llvm, 1),
                ],
            )
        return Value(ValueType.ENUM, raw)

    def _enum_value(self, layout: EnumLayout, variant: EnumVariantLayout, expr: Any) -> Value:
        enum_ty = self._enum_of(expr)
        payload: list[Value] = []
        for index, argument in enumerate(expr.arguments):
            if index >= len(variant.payload):
                break
            value = self._expr(argument)
            expected: TypeDesc | None = None
            if enum_ty is not None:
                try:
                    descs = self._enum_payload_descs(layout, enum_ty)
                    expected = descs[variant.name][index]
                except Exception:
                    expected = None
            payload.append(
                self._coerce(value, expected, self._line(expr.paren_span))
                if expected is not None
                else value
            )
        return self._enum_build(layout, variant, expr, payload)

    def _enum_construct(self, expr: Call) -> Value:
        assert isinstance(expr.callee, Get)
        receiver = expr.callee.receiver
        assert hasattr(receiver, "ref")
        enum_name = receiver.ref.name
        layout = self._enum_layouts.get(enum_name)
        if layout is None:
            raise _unsupported(f"Enum '{enum_name}'", self._line(expr.paren_span))
        variant = layout.variant(expr.callee.name)
        if variant is None:
            raise _unsupported(
                f"Variant '{enum_name}.{expr.callee.name}'",
                self._line(expr.paren_span),
            )
        if len(expr.arguments) != len(variant.payload):
            # O tree avalia os argumentos antes de o `LoxEnumVariant.call` checar a
            # aridade; os efeitos colaterais fazem parte de I1.
            for argument in expr.arguments:
                self._expr(argument)
            self._poison(
                expr.paren_span,
                f"Expected {len(variant.payload)} arguments but got {len(expr.arguments)}.",
                code=Code.RUNTIME_ARITY,
            )
            return Value(ValueType.ENUM, llvm_ir.null_pointer())
        return self._enum_value(layout, variant, expr)

    def _enum_get(self, expr: Get) -> Value:
        receiver = expr.receiver
        assert hasattr(receiver, "ref")
        enum_name = receiver.ref.name
        line = self._line(expr.name_span)
        layout = self._enum_layouts.get(enum_name)
        if layout is None:
            raise _unsupported(f"Enum '{enum_name}'", line)
        variant = layout.variant(expr.name)
        if variant is None:
            raise _unsupported(f"Enum variant '{expr.name}'", line)
        if variant.payload:
            raise _unsupported("Enum variant with payload as a value", line)
        return self._enum_build(layout, variant, None, [])  # type: ignore[arg-type]

    def _match(self, expr: Match) -> Value:
        if not any(isinstance(arm.pattern, VariantPattern) for arm in expr.arms):
            return self._match_literal(expr)

        scrutinee = self._expr(expr.scrutinee)
        # O checker só aceita enum/Int/String/Bool/nil como scrutinee (#512,
        # ADR-0174): um `Any` estático não chega mais aqui. O ramo dinâmico fica
        # no lowering congelado (ADR-0173) como defesa, não como caminho vivo.
        if scrutinee.ty is ValueType.ANY:  # pragma: no cover - recusado pelo checker
            self._require_any_tag(
                scrutinee,
                ValueType.ENUM,
                expr.span,
                "match requires an enum value.",
                Code.INVALID_VALUE,
            )
            scrutinee = self._unbox_any(scrutinee, TypeDesc(ValueType.ENUM), self._line(expr.span))
        if scrutinee.ty is not ValueType.ENUM:
            raise _unsupported("match on non-enum", self._line(expr.span))
        enum_ty = self._enum_of(expr.scrutinee)
        if enum_ty is None:
            raise _unsupported("match enum type", self._line(expr.span))
        layout = self._enum_layouts.get(enum_ty.name)
        if layout is None:
            raise _unsupported(f"Enum '{enum_ty.name}'", self._line(expr.span))

        result_desc = self._result_desc(expr)
        end = self._control.new_block(self._function_ir, "match.end")
        incoming: list[tuple[Any, Any]] = []

        for arm in expr.arms:
            pattern = arm.pattern
            body = self._control.new_block(self._function_ir, "match.arm")
            next_block = self._control.new_block(self._function_ir, "match.next")
            if isinstance(pattern, WildcardPattern):
                self.builder.branch(body)
            else:
                assert isinstance(pattern, VariantPattern)
                variant = layout.variant(pattern.variant)
                if variant is None:
                    raise _unsupported(f"Variant '{pattern.variant}'", self._line(pattern.span))
                check = self.builder.call(
                    self._function(
                        "lox_enum_variant_index",
                        _INT,
                        [_I8_PTR, _I8_PTR],
                    ),
                    [scrutinee.llvm, self._cstring_ptr(variant.name)],
                )
                matched = self.builder.icmp_signed("!=", check, llvm_ir.constant(_INT, 0))
                self.builder.cbranch(matched, body, next_block)

            self.builder = llvm_ir.builder(body)
            self._scopes.append({})
            try:
                if isinstance(pattern, VariantPattern):
                    descs = self._enum_payload_descs(layout, enum_ty)
                    for index, (binding_id, desc) in enumerate(
                        zip(pattern.bindings, descs[variant.name], strict=False)
                    ):
                        binding = self._decl_name(binding_id)
                        binding_span = self._decl_span(binding_id)
                        if desc.ty is ValueType.NIL:
                            # `Nil` has no value representation: keep a dummy slot so the
                            # arm can name the binding, and load it as `Value(NIL)`.
                            if self._decl(binding_id).cell:
                                cell = self._alloc_cell()
                                self._scopes[-1][binding_id] = Binding(
                                    cell,
                                    desc.ty,
                                    desc.fn,
                                    desc.optional,
                                    cell=True,
                                    class_name=desc.class_name,
                                    interface_name=desc.interface_name,
                                )
                            else:
                                slot = self.builder.alloca(_I32, name=binding)
                                self.builder.store(llvm_ir.constant(_I32, 0), slot)
                                self._scopes[-1][binding_id] = Binding(
                                    slot,
                                    desc.ty,
                                    desc.fn,
                                    desc.optional,
                                    class_name=desc.class_name,
                                    interface_name=desc.interface_name,
                                )
                            continue
                        raw = self.builder.call(
                            self._function(
                                "lox_enum_payload",
                                _ANY,
                                [_I8_PTR, _INT, _I32, _I32],
                            ),
                            [
                                scrutinee.llvm,
                                llvm_ir.constant(_INT, index),
                                llvm_ir.constant(_I32, self._line(binding_span)),
                                llvm_ir.constant(_I32, self._column(binding_span)),
                            ],
                        )
                        value = self._unbox_value(raw, desc, self._line(binding_span))
                        if self._decl(binding_id).cell:
                            cell = self._alloc_cell()
                            typed = self._cell_pointer(cell, desc)
                            self.builder.store(value.llvm, typed)
                            self._scopes[-1][binding_id] = Binding(
                                cell,
                                desc.ty,
                                desc.fn,
                                desc.optional,
                                cell=True,
                                class_name=desc.class_name,
                                interface_name=desc.interface_name,
                            )
                            continue
                        slot = self.builder.alloca(self._storage_llvm_type(desc), name=binding)
                        self.builder.store(value.llvm, slot)
                        self._scopes[-1][binding_id] = Binding(
                            slot,
                            desc.ty,
                            desc.fn,
                            desc.optional,
                            class_name=desc.class_name,
                            interface_name=desc.interface_name,
                        )
                value = self._coerce(self._expr(arm.body), result_desc, self._line(expr.span))
            finally:
                self._scopes.pop()
            if not self.builder.block.is_terminated:
                self.builder.branch(end)
                incoming.append((value, self.builder.block))
            self.builder = llvm_ir.builder(next_block)

        # O checker garante exaustividade; o bloco final é só uma salvaguarda.
        if not self.builder.block.is_terminated:
            self.builder.branch(end)
            incoming.append(
                (
                    self._zero_desc(result_desc),
                    self.builder.block,
                )
            )
        self.builder = llvm_ir.builder(end)
        if not incoming:
            return self._zero_desc(result_desc)
        if result_desc.ty is ValueType.NIL:
            return Value(ValueType.NIL)
        merged = self.builder.phi(self._storage_llvm_type(result_desc), "match.value")
        for value, block in incoming:
            merged.add_incoming(value.llvm, block)
        return Value(
            result_desc.ty,
            merged,
            result_desc.fn,
            result_desc.optional,
            result_desc.class_name,
            interface_name=result_desc.interface_name,
        )

    def _match_literal(self, expr: Match) -> Value:
        scrutinee = self._expr(expr.scrutinee)
        result_desc = self._result_desc(expr)
        end = self._control.new_block(self._function_ir, "match.end")
        incoming: list[tuple[Any, Any]] = []

        for arm in expr.arms:
            pattern = arm.pattern
            body = self._control.new_block(self._function_ir, "match.arm")
            next_block = self._control.new_block(self._function_ir, "match.next")
            if isinstance(pattern, WildcardPattern):
                self.builder.branch(body)
            else:
                assert isinstance(pattern, LiteralPattern)
                self.builder.cbranch(
                    self._literal_condition(scrutinee, pattern.value, self._line(pattern.span)),
                    body,
                    next_block,
                )

            self.builder = llvm_ir.builder(body)
            value = self._coerce(self._expr(arm.body), result_desc, self._line(expr.span))
            if not self.builder.block.is_terminated:
                self.builder.branch(end)
                incoming.append((value, self.builder.block))
            self.builder = llvm_ir.builder(next_block)

        if not self.builder.block.is_terminated:
            self.builder.branch(end)
            incoming.append((self._zero_desc(result_desc), self.builder.block))
        self.builder = llvm_ir.builder(end)
        if not incoming:
            return self._zero_desc(result_desc)
        if result_desc.ty is ValueType.NIL:
            return Value(ValueType.NIL)
        merged = self.builder.phi(self._storage_llvm_type(result_desc), "match.value")
        for value, block in incoming:
            merged.add_incoming(value.llvm, block)
        return Value(
            result_desc.ty,
            merged,
            result_desc.fn,
            result_desc.optional,
            result_desc.class_name,
            interface_name=result_desc.interface_name,
        )

    def _result_desc(self, expr: Match) -> TypeDesc:
        if expr.storage_ty is None:
            raise _unsupported("match result type", self._line(expr.span))
        return self._type_desc(expr.storage_ty, self._line(expr.span))

    def _literal_condition(self, scrutinee: Value, value: object, line: int) -> Any:
        # Mesma razão do `_match`: `match` literal sobre `Any` é recusado antes
        # do lowering desde #512/ADR-0174.
        if scrutinee.ty is ValueType.ANY:  # pragma: no cover - recusado pelo checker
            # Comparação dinâmica: o slot `Any` pode carregar nil ou uma tag
            # diferente da estática, e o tree-walk compara pelo valor em runtime.
            literal = self._literal_value(value, line)
            equal = self._plain_equality(scrutinee, literal, TokenType.EQUAL_EQUAL)
            return equal.llvm
        if value is None:
            if scrutinee.ty is not ValueType.NIL:
                raise _unsupported("nil pattern on a non-Nil scrutinee", line)
            return llvm_ir.constant(_BOOL, 1)
        if isinstance(value, bool):
            return self.builder.icmp_signed(
                "==", scrutinee.llvm, llvm_ir.constant(_BOOL, int(value))
            )
        if isinstance(value, int):
            return self.builder.icmp_signed("==", scrutinee.llvm, llvm_ir.constant(_INT, value))
        if isinstance(value, str):
            literal = self._string_literal(value)
            compared = self.builder.call(
                self._function("lox_str_equal", _I32, [_I8_PTR, _I8_PTR]),
                [scrutinee.llvm, literal.llvm],
            )
            return self.builder.icmp_signed("!=", compared, llvm_ir.constant(_I32, 0))
        raise _unsupported("match literal", line)

    # Só o ramo `Any` acima chama este helper; sem ele o corpo é inalcançável no
    # lowering congelado (ADR-0173).
    def _literal_value(self, value: object, line: int) -> Value:  # pragma: no cover
        if value is None:
            return Value(ValueType.NIL)
        if isinstance(value, bool):
            return Value(ValueType.BOOL, llvm_ir.constant(_BOOL, int(value)))
        if isinstance(value, int):
            return Value(ValueType.INT, llvm_ir.constant(_INT, value))
        if isinstance(value, str):
            return cast("Value", self._string_literal(value))
        raise _unsupported("match literal", line)
