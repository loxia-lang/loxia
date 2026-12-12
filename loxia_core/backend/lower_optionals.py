# SPDX-License-Identifier: MIT OR Apache-2.0
"""Tipos de representação, optionais e coerções do lowering (ADR-0045/0047)."""

from __future__ import annotations

from typing import Any

from loxia_core.backend import llvm_ir
from loxia_core.backend.lower_base import LoweringBase
from loxia_core.backend.lower_model import (
    _ANY,
    _BOOL,
    _CLOSURE,
    _FLOAT,
    _I8_PTR,
    _I32,
    _INT,
    ANY_TAG_BOOL,
    ANY_TAG_BYTES,
    ANY_TAG_CLASS,
    ANY_TAG_ENUM,
    ANY_TAG_FLOAT,
    ANY_TAG_FUNCTION,
    ANY_TAG_INSTANCE,
    ANY_TAG_INT,
    ANY_TAG_LIST,
    ANY_TAG_MAP,
    ANY_TAG_NIL,
    ANY_TAG_RANGE,
    ANY_TAG_STRING,
    ANY_TAG_TUPLE,
    NUMERIC,
    BackendError,
    FnSig,
    TypeDesc,
    Value,
    ValueType,
    _unsupported,
    desc_name,
    optional_scalar_type,
)
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import Span
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.ty import ANY as TY_ANY
from loxia_core.frontend.ty import BOOL as TY_BOOL
from loxia_core.frontend.ty import BYTES as TY_BYTES
from loxia_core.frontend.ty import ERROR as TY_ERROR
from loxia_core.frontend.ty import FLOAT as TY_FLOAT
from loxia_core.frontend.ty import INT as TY_INT
from loxia_core.frontend.ty import NIL as TY_NIL
from loxia_core.frontend.ty import (
    RANGE,
    ClassObjectTy,
    ClassTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
)
from loxia_core.frontend.ty import STRING as TY_STRING
from loxia_core.thir import TExpr


class OptionalLowering(LoweringBase):
    def _type_desc(self, ty: Ty, line: int | None) -> TypeDesc:
        if ty is TY_INT:
            return TypeDesc(ValueType.INT)
        if ty is TY_FLOAT:
            return TypeDesc(ValueType.FLOAT)
        if ty is TY_BOOL:
            return TypeDesc(ValueType.BOOL)
        if ty is TY_STRING:
            return TypeDesc(ValueType.STRING)
        if ty is TY_BYTES:
            return TypeDesc(ValueType.BYTES)
        if ty is TY_NIL:
            return TypeDesc(ValueType.NIL)
        if ty is TY_ANY:
            return TypeDesc(ValueType.ANY)
        if ty is RANGE:
            return TypeDesc(ValueType.RANGE)
        if isinstance(ty, ListTy):
            return TypeDesc(ValueType.LIST)
        if isinstance(ty, MapTy):
            return TypeDesc(ValueType.MAP)
        if isinstance(ty, TupleTy):
            return TypeDesc(ValueType.TUPLE)
        if isinstance(ty, EnumTy):
            return TypeDesc(ValueType.ENUM, class_name=ty.name)
        if isinstance(ty, TyVar):
            mapped = self._type_subst.get(ty.name)
            if mapped is None:
                raise _unsupported(f"Unbound type parameter '{ty.name}'", line)
            if isinstance(mapped, TyVar) and mapped.name == ty.name:
                # Um mapeamento `T -> T` é lacuna declarada, não erro interno: sem esta
                # guarda `_type_desc` recursa até `RecursionError` (família do #409).
                raise _unsupported(f"Recursive type parameter '{ty.name}'", line)
            return self._type_desc(mapped, line)
        if isinstance(ty, UnionTy):
            members = ty.members
            non_nil = [member for member in members if member is not TY_NIL]
            if len(members) == 2 and len(non_nil) == 1:
                inner = self._type_desc(non_nil[0], line)
                if inner.ty is ValueType.NIL or inner.optional:
                    raise _unsupported("Nested optionals", line)
                return TypeDesc(
                    inner.ty,
                    inner.fn,
                    True,
                    inner.class_name,
                    inner.interface_name,
                )

            descs = [self._type_desc(member, line) for member in non_nil]
            if all(
                desc.ty in (ValueType.INT, ValueType.FLOAT, ValueType.BOOL, ValueType.STRING)
                for desc in descs
            ):
                return TypeDesc(ValueType.ANY)
            raise _unsupported("Union of non-scalar values", line)

        if isinstance(ty, ClassTy):
            if ty.name in self.type_aliases:
                return self._type_desc(self.type_aliases[ty.name], line)
            if ty.name in self._interface_ids:
                return TypeDesc(ValueType.INSTANCE, interface_name=ty.name)
            if ty.name in self._enum_layouts:
                return TypeDesc(ValueType.ENUM, class_name=ty.name)
            if ty.name in self._type_subst:
                return self._type_desc(self._type_subst[ty.name], line)
            if ty.args:
                return self._instantiate_class(
                    ty.name,
                    tuple(self._subst_ty(arg) for arg in ty.args),
                    line,
                )
            if self._class_layout_for_type(ty.name) is None and ty.name not in self._class_names:
                raise _unsupported(f"Class '{ty.name}'", line)
            return TypeDesc(ValueType.INSTANCE, class_name=ty.name)
        if isinstance(ty, ClassObjectTy):
            if ty.name not in self._class_names:
                raise _unsupported(f"Class '{ty.name}'", line)
            return TypeDesc(ValueType.CLASS, class_name=ty.name)
        if isinstance(ty, InterfaceTy):
            return TypeDesc(ValueType.INSTANCE, interface_name=ty.name)

        if isinstance(ty, FnTy):
            param_descs: list[TypeDesc] = []
            vararg: TypeDesc | None = None
            for index, param in enumerate(ty.params):
                if ty.variadic and index == len(ty.params) - 1:
                    vararg = self._type_desc(param, line)
                    if vararg.ty is ValueType.NIL:
                        raise _unsupported("A Nil parameter", line)
                    param_descs.append(TypeDesc(ValueType.LIST))
                else:
                    desc = self._type_desc(param, line)
                    param_descs.append(desc)
            ret = self._type_desc(ty.ret, line)
            return TypeDesc(
                ValueType.FUNCTION,
                FnSig(
                    tuple(param_descs),
                    ret,
                    ty.min_params,
                    ty.variadic,
                    vararg,
                ),
            )
        if isinstance(ty, GenericFnTy):
            raise _unsupported("Generic function value", line)

        raise _unsupported(f"Type '{ty}'", line)

    def _llvm_type(self, ty: ValueType) -> Any:
        match ty:
            case ValueType.INT:
                return _INT
            case ValueType.FLOAT:
                return _FLOAT
            case ValueType.BOOL:
                return _BOOL
            case ValueType.STRING:
                return _I8_PTR
            case ValueType.BYTES:
                return _I8_PTR
            case ValueType.FUNCTION:
                return _I8_PTR
            case (
                ValueType.CLASS
                | ValueType.INSTANCE
                | ValueType.RANGE
                | ValueType.LIST
                | ValueType.MAP
                | ValueType.TUPLE
                | ValueType.ENUM
                | ValueType.BYTES
            ):
                return _I8_PTR
            case ValueType.ANY:
                return _ANY
            case ValueType.NIL:
                # `nil` não tem payload, mas precisa de um slot concreto para
                # parâmetros, locais e phis. O valor lógico continua `NIL`.
                return _I32

    def _expr_type_desc(self, expr: TExpr, line: int | None) -> TypeDesc:
        ty = expr.storage_ty
        if ty is None:
            raise _unsupported("Type information for an expression", line)
        return self._type_desc(ty, line)

    def _narrowed(
        self,
        expr: TExpr,
        value: Value,
        line: int | None,
        *,
        failure: tuple[Span | None, str, Code] | None = None,
    ) -> Value:
        """Desembrulha `Any` quando o checker publicou um tipo estreitado.

        O checker refina `a is C`/`a != nil`, mas o slot continua guardando o box de
        `Any`; o tipo estreitado só existe no ponto de uso. Sem o unbox, um programa
        check-limpo (`if (a is C) { a.m() }`) emitiria R1014 no binário (I1).

        `failure` existe porque a leitura de um slot `Any` também pode carregar `nil`
        (variável anotada sem inicializador) ou uma tag diferente da estática: o
        caminho tipado não pode desreferenciar o payload antes de checar a tag. Quando
        a tag não casa, o binário emite a mesma mensagem/código que o tree-walk no
        ponto do erro, em vez de segfaultar.
        """
        if value.ty is not ValueType.ANY:
            return value
        narrowed = expr.ty
        if narrowed is None:
            return value
        desc = self._type_desc(narrowed, line)
        if desc.ty is ValueType.ANY:
            return value
        if (
            failure is not None
            and not desc.optional
            and expr.storage_ty is not None
            and expr.storage_ty != TY_ANY
            and expr.storage_ty == narrowed
        ):
            # Só o tipo estático igual ao de armazenamento indica uma leitura direta
            # de um slot `Any` (anotado sem inicializador): aí o valor pode ser nil.
            # Um tipo estreitado (`is`/`as`) já teve a tag verificada no runtime.
            span, message, code = failure
            self._require_any_tag(value, desc.ty, span, message, code)
        return self._unbox_any(value, desc, line)

    def _require_any_tag(
        self,
        value: Value,
        ty: ValueType,
        span: Span | None,
        message: str,
        code: Code,
    ) -> None:
        """Ramifica para `_poison` quando a tag do box não é a esperada."""
        tag = self.builder.extract_value(value.llvm, 0)
        expected = llvm_ir.constant(_INT, self._any_tag(ty, self._line(span)))
        ok = self._control.new_block(self._function_ir, "any.ok")
        bad = self._control.new_block(self._function_ir, "any.bad")
        self.builder.cbranch(self.builder.icmp_signed("==", tag, expected), ok, bad)

        self.builder = llvm_ir.builder(bad)
        self._poison(span, message, code=code)

        self.builder = llvm_ir.builder(ok)

    def _storage_llvm_type(self, desc: TypeDesc) -> Any:
        if not desc.optional:
            return self._llvm_type(desc.ty)
        if desc.ty in (ValueType.INT, ValueType.FLOAT, ValueType.BOOL):
            return optional_scalar_type(self._llvm_type(desc.ty))
        # Referências opcionais são ponteiro nulo; o L2.5 só habilita escalares.
        return self._llvm_type(desc.ty)

    def _zero_desc(self, desc: TypeDesc) -> Value:
        if not desc.optional:
            zero = self._zero(desc.ty)
            return Value(
                zero.ty,
                zero.llvm,
                zero.sig,
                zero.optional,
                zero.class_name,
                zero.function,
                zero.generic,
                zero.generic_node,
                desc.interface_name,
            )
        if desc.ty in (ValueType.INT, ValueType.FLOAT, ValueType.BOOL):
            ty = self._storage_llvm_type(desc)
            return Value(
                desc.ty,
                llvm_ir.zero_value(ty),
                desc.fn,
                True,
                interface_name=desc.interface_name,
            )
        if desc.ty is ValueType.ANY:
            # `Any` inclui nil na tag; o zero é o agregado, não um ponteiro nulo.
            return Value(ValueType.ANY, llvm_ir.zero_value(_ANY))
        return Value(
            desc.ty,
            llvm_ir.null_pointer(),
            desc.fn,
            True,
            interface_name=desc.interface_name,
        )

    def _uninitialized_function(self) -> Value:
        """Slot de função ainda sem valor: sentinela que imprime/compara como nil."""
        global_ = self._extern_values.get("lox_uninitialized_function")
        if global_ is None:
            global_ = llvm_ir.extern_global(self.module, "lox_uninitialized_function", _CLOSURE)
            self._extern_values["lox_uninitialized_function"] = global_
        return Value(ValueType.FUNCTION, global_.bitcast(_I8_PTR))

    def _zero(self, ty: ValueType) -> Value:
        match ty:
            case ValueType.INT:
                return Value(ValueType.INT, llvm_ir.constant(_INT, 0))
            case ValueType.FLOAT:
                return Value(ValueType.FLOAT, llvm_ir.float_constant(0.0))
            case ValueType.BOOL:
                return Value(ValueType.BOOL, llvm_ir.constant(_BOOL, 0))
            case ValueType.STRING:
                return Value(ValueType.STRING, llvm_ir.null_pointer())
            case ValueType.BYTES:
                return Value(ValueType.BYTES, llvm_ir.null_pointer())
            case ValueType.FUNCTION:
                return self._uninitialized_function()
            case (
                ValueType.CLASS
                | ValueType.INSTANCE
                | ValueType.RANGE
                | ValueType.LIST
                | ValueType.MAP
                | ValueType.TUPLE
                | ValueType.ENUM
            ):
                return Value(ty, llvm_ir.null_pointer())
            case ValueType.ANY:
                return Value(ValueType.ANY, llvm_ir.zero_value(_ANY))
            case ValueType.NIL:
                return Value(ValueType.NIL)

    def _some(self, desc: TypeDesc, value: Value) -> Value:
        """Constrói `{1, payload}` (escalar) ou devolve o ponteiro não nulo."""
        if not desc.optional:
            raise BackendError("Invalid optional construction.", None)
        if desc.ty is ValueType.FUNCTION:
            # A sentinela de função não inicializada é `nil`: envolvê-la num `T?`
            # precisa produzir a tag nil, não um "presente" com display "nil".
            is_nil = self.builder.call(
                self._function("lox_function_is_nil", _I32, [_I8_PTR]),
                [value.llvm],
            )
            uninitialized = self.builder.icmp_signed("!=", is_nil, llvm_ir.constant(_I32, 0))
            some = self._control.new_block(self._function_ir, "fn.some")
            nothing = self._control.new_block(self._function_ir, "fn.nil")
            end = self._control.new_block(self._function_ir, "fn.optional")
            self.builder.cbranch(uninitialized, nothing, some)

            self.builder = llvm_ir.builder(nothing)
            zero = self._zero_desc(desc)
            self.builder.branch(end)
            nothing_end = self.builder.block

            self.builder = llvm_ir.builder(some)
            self.builder.branch(end)
            some_end = self.builder.block

            self.builder = llvm_ir.builder(end)
            merged = self.builder.phi(self._storage_llvm_type(desc), "fn.optional.value")
            merged.add_incoming(zero.llvm, nothing_end)
            merged.add_incoming(value.llvm, some_end)
            return Value(
                desc.ty,
                merged,
                desc.fn,
                True,
                desc.class_name,
                value.function,
                value.generic,
                value.generic_node,
                interface_name=desc.interface_name,
            )
        if desc.ty not in (ValueType.INT, ValueType.FLOAT, ValueType.BOOL):
            return Value(
                desc.ty,
                value.llvm,
                desc.fn,
                True,
                desc.class_name,
                value.function,
                value.generic,
                value.generic_node,
                interface_name=desc.interface_name,
            )

        aggregate = llvm_ir.zero_value(self._storage_llvm_type(desc))
        tagged = self.builder.insert_value(aggregate, llvm_ir.constant(_BOOL, 1), 0)
        return Value(
            desc.ty,
            self.builder.insert_value(tagged, value.llvm, 1),
            desc.fn,
            True,
            desc.class_name,
            value.function,
            value.generic,
            value.generic_node,
            interface_name=desc.interface_name,
        )

    def _optional_tag(self, value: Value) -> Any:
        if value.ty in (ValueType.INT, ValueType.FLOAT, ValueType.BOOL):
            return self.builder.extract_value(value.llvm, 0)
        return self.builder.icmp_signed("!=", value.llvm, llvm_ir.null_pointer())

    def _optional_payload(self, value: Value) -> Value:
        if value.ty in (ValueType.INT, ValueType.FLOAT, ValueType.BOOL):
            return Value(
                value.ty,
                self.builder.extract_value(value.llvm, 1),
                value.sig,
                False,
                value.class_name,
                value.function,
                value.generic,
                value.generic_node,
                interface_name=value.interface_name,
            )
        return Value(
            value.ty,
            value.llvm,
            value.sig,
            False,
            value.class_name,
            value.function,
            value.generic,
            value.generic_node,
            interface_name=value.interface_name,
        )

    def _any_tag(self, ty: ValueType, line: int | None) -> int:
        tag = {
            ValueType.NIL: ANY_TAG_NIL,
            ValueType.INT: ANY_TAG_INT,
            ValueType.FLOAT: ANY_TAG_FLOAT,
            ValueType.BOOL: ANY_TAG_BOOL,
            ValueType.STRING: ANY_TAG_STRING,
            ValueType.CLASS: ANY_TAG_CLASS,
            ValueType.INSTANCE: ANY_TAG_INSTANCE,
            ValueType.FUNCTION: ANY_TAG_FUNCTION,
            ValueType.RANGE: ANY_TAG_RANGE,
            ValueType.LIST: ANY_TAG_LIST,
            ValueType.MAP: ANY_TAG_MAP,
            ValueType.TUPLE: ANY_TAG_TUPLE,
            ValueType.ENUM: ANY_TAG_ENUM,
            ValueType.BYTES: ANY_TAG_BYTES,
        }.get(ty)
        if tag is None:
            raise _unsupported(f"Boxing {desc_name(TypeDesc(ty))}", line)
        return tag

    def _box_optional(self, value: Value, line: int | None) -> Value:
        """`T?` boxeado: `{0, 0}` para nil, `{tag, payload}` quando presente.

        Escalares usam `{i1, T}`; referências usam ponteiro nulo. Os dois viram
        o mesmo `Any` que o matcher de `is`/`as` entende.
        """
        if value.ty in (ValueType.INT, ValueType.FLOAT, ValueType.BOOL):
            present = self.builder.extract_value(value.llvm, 0)
            payload = self.builder.extract_value(value.llvm, 1)
            if value.ty is ValueType.FLOAT:
                payload = self.builder.bitcast(payload, _INT)
            elif value.ty is ValueType.BOOL:
                payload = self.builder.zext(payload, _INT)
        else:
            present = self.builder.icmp_signed("!=", value.llvm, llvm_ir.null_pointer())
            payload = self.builder.ptrtoint(value.llvm, _INT)
        tag = self.builder.select(
            present,
            llvm_ir.constant(_INT, self._any_tag(value.ty, line)),
            llvm_ir.constant(_INT, ANY_TAG_NIL),
        )
        payload = self.builder.select(present, payload, llvm_ir.constant(_INT, 0))
        aggregate = llvm_ir.zero_value(_ANY)
        aggregate = self.builder.insert_value(aggregate, tag, 0)
        aggregate = self.builder.insert_value(aggregate, payload, 1)
        return Value(ValueType.ANY, aggregate)

    def _box_value(self, value: Value, line: int | None) -> Value:
        if value.ty is ValueType.ANY:
            return value
        if value.optional:
            return self._box_optional(value, line)

        if value.ty is ValueType.FUNCTION:
            # A sentinela de função não inicializada boxa como a tag nil, não
            # como uma função "presente" com display nil (ADR-0147).
            is_nil = self.builder.call(
                self._function("lox_function_is_nil", _I32, [_I8_PTR]),
                [value.llvm],
            )
            uninitialized = self.builder.icmp_signed("!=", is_nil, llvm_ir.constant(_I32, 0))
            nothing = self._control.new_block(self._function_ir, "box.fn.nil")
            some = self._control.new_block(self._function_ir, "box.fn.some")
            end = self._control.new_block(self._function_ir, "box.fn.end")
            self.builder.cbranch(uninitialized, nothing, some)

            self.builder = llvm_ir.builder(nothing)
            nil_box = llvm_ir.zero_value(_ANY)
            self.builder.branch(end)
            nothing_end = self.builder.block

            self.builder = llvm_ir.builder(some)
            aggregate = llvm_ir.zero_value(_ANY)
            aggregate = self.builder.insert_value(
                aggregate, llvm_ir.constant(_INT, ANY_TAG_FUNCTION), 0
            )
            aggregate = self.builder.insert_value(
                aggregate, self.builder.ptrtoint(value.llvm, _INT), 1
            )
            self.builder.branch(end)
            some_end = self.builder.block

            self.builder = llvm_ir.builder(end)
            merged = self.builder.phi(_ANY, "box.fn.value")
            merged.add_incoming(nil_box, nothing_end)
            merged.add_incoming(aggregate, some_end)
            return Value(ValueType.ANY, merged)

        tag = self._any_tag(value.ty, line)

        if value.ty is ValueType.NIL:
            payload = llvm_ir.constant(_INT, 0)
        elif value.ty is ValueType.FLOAT:
            payload = self.builder.bitcast(value.llvm, _INT)
        elif value.ty is ValueType.BOOL:
            payload = self.builder.zext(value.llvm, _INT)
        elif value.ty is ValueType.INT:
            payload = value.llvm
        else:
            payload = self.builder.ptrtoint(value.llvm, _INT)

        aggregate = llvm_ir.zero_value(_ANY)
        aggregate = self.builder.insert_value(aggregate, llvm_ir.constant(_INT, tag), 0)
        aggregate = self.builder.insert_value(aggregate, payload, 1)
        return Value(ValueType.ANY, aggregate)

    def _unwrap(
        self,
        value: Value,
        line: int,
        message: str,
        *,
        column: int = 0,
        code: Code = Code.RUNTIME_ERROR,
    ) -> Value:
        """Extrai o payload de um `T?`; tag 0 vira `lox_panic` no ponto."""
        if not value.optional:
            return value

        tag = self._optional_tag(value)
        ok = self._control.new_block(self._function_ir, "opt.ok")
        bad = self._control.new_block(self._function_ir, "opt.nil")
        self.builder.cbranch(tag, ok, bad)

        self.builder = llvm_ir.builder(bad)
        self._poison(line, message, column=column, code=code)

        self.builder = llvm_ir.builder(ok)
        return self._optional_payload(value)

    def _unwrap_operand(
        self,
        value: Value,
        line: int,
        message: str,
        *,
        column: int = 0,
        code: Code = Code.RUNTIME_ERROR,
    ) -> Value:
        if value.optional:
            return self._unwrap(value, line, message, column=column, code=code)
        if value.ty is ValueType.NIL:
            self._poison(line, message, column=column, code=code)
            return Value(ValueType.INT, llvm_ir.constant(_INT, 0))
        return value

    def _coerce(
        self,
        value: Value,
        expected: TypeDesc,
        line: int | None,
        *,
        source: TExpr | None = None,
    ) -> Value:
        """Converte `nil`/`T` para `T?` e faz unwrap checado de `T?` para `T`.

        `source` é a expressão que produziu `value`. Quando o checker a marcou como
        `<error>`, a avaliação já emitiu o panic site (`Rxxxx`) e o código é
        inalcançável: devolver o zero do tipo esperado evita que a coerção transforme
        um erro estático adiado em `internal lowering error` — o binário precisa do
        mesmo `Rxxxx` do tree-walk (I1).
        """
        if value.error or (source is not None and source.storage_ty is TY_ERROR):
            return self._zero_desc(expected)

        if (
            value.ty is ValueType.ANY
            and value.uninitialized_any
            and expected.ty is not ValueType.ANY
            and not expected.optional
        ):
            # `uninitialized_any` só marca slots fora da atribuição definitiva:
            # globais e locais de bloco de topo, que o passe não analisa (#512b).
            # O tree-walk deixa o nil desse slot fluir para argumento/retorno
            # tipado e o binário não tem representação para isso. Recusar é a
            # lacuna declarada, não adivinhar. Locais de função/método/lambda já
            # chegam com a atribuição provada pelo checker (#512/ADR-0174) e não
            # entram nesta recusa.
            raise _unsupported(
                f"Using a possibly uninitialized value as {desc_name(expected)}", line
            )

        if expected.interface_name is not None:
            return self._coerce_interface(value, expected, line)

        if expected.ty is ValueType.NIL:
            if value.ty is ValueType.NIL:
                return value
            raise BackendError(f"Can't use {desc_name(value.desc)} where Nil is expected.", line)

        if expected.ty is ValueType.ANY:
            return self._box_value(value, line)

        if value.ty is ValueType.ANY:
            return self._unbox_any(value, expected, line)

        if expected.optional:
            if value.ty is ValueType.NIL:
                return self._zero_desc(expected)
            if value.optional:
                inner = TypeDesc(
                    value.ty,
                    value.sig,
                    False,
                    value.class_name,
                    value.interface_name,
                )
                if not self._compatible(
                    inner,
                    TypeDesc(
                        expected.ty,
                        expected.fn,
                        False,
                        expected.class_name,
                        expected.interface_name,
                    ),
                ):
                    raise BackendError(
                        f"Can't use {desc_name(value.desc)} where {desc_name(expected)} is expected.",
                        line,
                    )
                return value

            actual = value.desc
            if not self._compatible(
                actual,
                TypeDesc(
                    expected.ty,
                    expected.fn,
                    False,
                    expected.class_name,
                    expected.interface_name,
                ),
            ):
                raise BackendError(
                    f"Can't use {desc_name(value.desc)} where {desc_name(expected)} is expected.",
                    line,
                )
            return self._some(expected, value)

        if value.ty is ValueType.NIL:
            raise BackendError(f"Can't use nil where {desc_name(expected)} is expected.", line)

        if value.optional:
            inner = TypeDesc(
                value.ty,
                value.sig,
                False,
                value.class_name,
                value.interface_name,
            )
            if not self._compatible(inner, expected):
                raise BackendError(
                    f"Can't use {desc_name(value.desc)} where {desc_name(expected)} is expected.",
                    line,
                )
            return self._unwrap(value, line or 0, "Can't use nil value.")

        if (
            expected.ty is ValueType.INSTANCE
            and expected.class_name is None
            and expected.interface_name is None
            and value.ty is ValueType.INSTANCE
            and not value.optional
        ):
            return Value(ValueType.INSTANCE, value.llvm, expected.fn, False)

        if not self._compatible(value.desc, expected):
            if value.ty is ValueType.FUNCTION or expected.ty is ValueType.FUNCTION:
                raise _unsupported("Function type variance", line)
            raise BackendError(
                f"Can't use {desc_name(value.desc)} where {desc_name(expected)} is expected.",
                line,
            )
        return value

    def _compatible(self, actual: TypeDesc, expected: TypeDesc) -> bool:
        """`same_as` + covariância nominal de classe (subclasse onde cabe base)."""
        if actual.same_as(expected):
            return True
        if (
            actual.ty is expected.ty
            and actual.ty in (ValueType.INSTANCE, ValueType.CLASS)
            and expected.class_name is not None
            and actual.class_name is not None
        ):
            return self._is_subclass_name(actual.class_name, expected.class_name)
        if (
            actual.ty is ValueType.FUNCTION
            and expected.ty is ValueType.FUNCTION
            and actual.fn is not None
            and expected.fn is not None
        ):
            return self._compatible_fn(expected.fn, actual.fn)
        return False

    def _compatible_fn(self, expected: FnSig, actual: FnSig) -> bool:
        """Variância de tipo-função com representação idêntica (ADR-0021)."""
        if expected.variadic != actual.variadic:
            return False
        if expected.min_params != actual.min_params:
            return False
        if len(expected.params) != len(actual.params):
            return False
        for expected_param, actual_param in zip(expected.params, actual.params, strict=True):
            if not self._compatible(expected_param, actual_param):
                return False
        return self._compatible(actual.ret, expected.ret)

    def _is_subclass_name(self, actual: str, expected: str) -> bool:
        name: str | None = actual
        while name is not None:
            if name == expected:
                return True
            layout = self._classes.get(name)
            if layout is None:
                return False
            name = layout.super_name
        return False

    def _coerce_interface(self, value: Value, expected: TypeDesc, line: int | None) -> Value:
        """Converte classe/interface/`Any` para um tipo interface (ponteiro)."""
        inner = TypeDesc(ValueType.INSTANCE, interface_name=expected.interface_name)

        if expected.optional:
            if value.ty is ValueType.NIL:
                return self._zero_desc(expected)
            if value.ty is ValueType.ANY:
                return self._unbox_value(value.llvm, expected, line)
            if value.optional:
                if value.ty is not ValueType.INSTANCE:
                    raise BackendError(
                        f"Can't use {desc_name(value.desc)} where {desc_name(expected)} is expected.",
                        line,
                    )
                return Value(
                    ValueType.INSTANCE,
                    value.llvm,
                    expected.fn,
                    True,
                    value.class_name,
                    interface_name=expected.interface_name,
                )
            if value.ty is not ValueType.INSTANCE:
                raise BackendError(
                    f"Can't use {desc_name(value.desc)} where {desc_name(expected)} is expected.",
                    line,
                )
            return self._some(
                expected,
                Value(
                    ValueType.INSTANCE,
                    value.llvm,
                    interface_name=expected.interface_name,
                ),
            )

        if value.ty is ValueType.NIL:
            raise BackendError(f"Can't use nil where {desc_name(expected)} is expected.", line)
        if value.optional:
            unwrapped = self._unwrap(value, line or 0, "Can't use nil value.")
            return self._coerce_interface(unwrapped, expected, line)
        if value.ty is ValueType.ANY:
            return self._unbox_value(value.llvm, inner, line)
        if value.ty is not ValueType.INSTANCE:
            raise BackendError(
                f"Can't use {desc_name(value.desc)} where {desc_name(expected)} is expected.",
                line,
            )
        return Value(
            ValueType.INSTANCE,
            value.llvm,
            expected.fn,
            False,
            value.class_name,
            interface_name=expected.interface_name,
        )

    def _optional_equality(self, left: Value, right: Value, operator: TokenType) -> Value:
        equal = operator is TokenType.EQUAL_EQUAL
        if left.ty is ValueType.NIL or right.ty is ValueType.NIL:
            return self._equality_with_nil(left, right, equal)
        if left.optional and right.optional:
            return self._equality_both_optional(left, right, equal)
        if left.optional or right.optional:
            return self._equality_one_optional(left, right, equal)
        return self._plain_equality(left, right, operator)

    def _equality_with_nil(self, left: Value, right: Value, equal: bool) -> Value:
        true = llvm_ir.constant(_BOOL, 1)
        false = llvm_ir.constant(_BOOL, 0)
        if left.ty is ValueType.NIL and right.ty is ValueType.NIL:
            return Value(ValueType.BOOL, true if equal else false)
        optional = right if left.ty is ValueType.NIL else left
        if not optional.optional:
            return Value(ValueType.BOOL, false if equal else true)
        tag = self._optional_tag(optional)
        is_nil = self.builder.icmp_signed("==", tag, llvm_ir.constant(_BOOL, 0))
        return Value(
            ValueType.BOOL,
            is_nil if equal else self.builder.not_(is_nil),
        )

    def _equality_both_optional(self, left: Value, right: Value, equal: bool) -> Value:
        if not left.desc.same_as(right.desc) and not (left.ty in NUMERIC and right.ty in NUMERIC):
            return Value(
                ValueType.BOOL,
                llvm_ir.constant(_BOOL, 0 if equal else 1),
            )

        left_tag = self._optional_tag(left)
        right_tag = self._optional_tag(right)
        both_nil = self.builder.and_(self.builder.not_(left_tag), self.builder.not_(right_tag))
        both_some = self.builder.and_(left_tag, right_tag)
        payload_equal = self._plain_equality(
            self._optional_payload(left),
            self._optional_payload(right),
            TokenType.EQUAL_EQUAL,
        ).llvm
        result = self.builder.or_(both_nil, self.builder.and_(both_some, payload_equal))
        return Value(
            ValueType.BOOL,
            result if equal else self.builder.not_(result),
        )

    def _equality_one_optional(self, left: Value, right: Value, equal: bool) -> Value:
        optional = left if left.optional else right
        other = right if left.optional else left
        inner = TypeDesc(
            optional.ty,
            optional.sig,
            False,
            optional.class_name,
            optional.interface_name,
        )
        if not inner.same_as(other.desc) and not (optional.ty in NUMERIC and other.ty in NUMERIC):
            return Value(
                ValueType.BOOL,
                llvm_ir.constant(_BOOL, 0 if equal else 1),
            )

        tag = self._optional_tag(optional)
        payload = self._optional_payload(optional)
        if left.optional:
            payload_equal = self._plain_equality(payload, other, TokenType.EQUAL_EQUAL).llvm
        else:
            payload_equal = self._plain_equality(other, payload, TokenType.EQUAL_EQUAL).llvm

        result = self.builder.and_(tag, payload_equal)
        return Value(
            ValueType.BOOL,
            result if equal else self.builder.not_(result),
        )
