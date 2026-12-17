# SPDX-License-Identifier: MIT OR Apache-2.0
"""Emissão de classes, construtores, vtable, bound methods, `super` e `is`/`as`."""

from __future__ import annotations

from typing import Any

from loxia_core.backend import llvm_ir
from loxia_core.backend.lower_base import LoweringBase
from loxia_core.backend.lower_model import (
    _BOOL,
    _CLASS_DESC,
    _CLOSURE,
    _FLOAT,
    _I8_PTR,
    _I32,
    _INT,
    _INTERFACE_ENTRY,
    _VOID,
    ANY_TAG_FLOAT,
    ANY_TAG_INT,
    BackendError,
    Binding,
    ClassLayout,
    FnSig,
    FunctionInfo,
    MethodLayout,
    TypeDesc,
    Value,
    ValueType,
    _unsupported,
    bound_method_type,
    desc_name,
    field_words,
    instance_bytes,
    instance_struct,
)
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import Span
from loxia_core.frontend.ty import ANY as TY_ANY
from loxia_core.frontend.ty import (
    BOOL as TY_BOOL,
)
from loxia_core.frontend.ty import BYTES as TY_BYTES
from loxia_core.frontend.ty import (
    FLOAT as TY_FLOAT,
)
from loxia_core.frontend.ty import (
    INT as TY_INT,
)
from loxia_core.frontend.ty import (
    NEVER as TY_NEVER,
)
from loxia_core.frontend.ty import (
    NIL as TY_NIL,
)
from loxia_core.frontend.ty import (
    RANGE as TY_RANGE,
)
from loxia_core.frontend.ty import (
    STRING as TY_STRING,
)
from loxia_core.frontend.ty import (
    ClassObjectTy,
    ClassTy,
    EnumTy,
    FnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    NativeFnTy,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    display,
)
from loxia_core.thir import (
    TAs as As,
)
from loxia_core.thir import (
    TClass,
    TStmt,
)
from loxia_core.thir import (
    TInterfaceDecl as Interface,
)
from loxia_core.thir import (
    TIs as Is,
)
from loxia_core.thir import (
    TSuper as Super,
)
from loxia_core.thir import (
    TThis as This,
)


class ClassCodegenLowering(LoweringBase):
    def _class_layout_for_type(self, name: str) -> ClassLayout | None:
        """Layout do nome no escopo atual: classe local/capturada ou por nome."""
        for scope in reversed(self._scopes):
            for binding in scope.values():
                if binding.class_name == name and binding.layout_key is not None:
                    layout = self._classes.get(binding.layout_key)
                    if layout is not None:
                        return layout
        for binding in self._captures.values():
            if binding.class_name == name and binding.layout_key is not None:
                layout = self._classes.get(binding.layout_key)
                if layout is not None:
                    return layout
        return self._classes.get(name)

    def _prepare_interface_ids(self, statements: tuple[TStmt, ...]) -> None:
        for stmt in statements:
            if not isinstance(stmt, Interface):
                continue
            interface = stmt.interface
            name = interface.name
            if name in self._interface_ids:
                continue
            self._interface_ids[name] = len(self._interface_ids) + 1
            self._interface_decls[name] = interface.decl
            self._interface_nodes[name] = interface
            self._interface_method_names[name] = tuple(
                method.name or "" for method in interface.methods
            )

    def _prepare_interface_signatures(self) -> None:
        for name, interface in self._interface_nodes.items():
            infos: dict[str, FunctionInfo] = {}
            for method in interface.methods:
                method_name = method.name or ""
                infos[method_name] = self._function_info(
                    method,
                    llvm_name=f"lox.iface.{name}.{method_name}",
                    this_interface=name,
                )
            self._interface_method_infos[name] = infos

    def _prepare_interface_defaults(self) -> None:
        """Materializa as closures dos defaults no bootstrap.

        O corpo só é emitido depois dos statements de topo
        (`_emit_interface_default_bodies`): assim ele enxerga os globais do módulo,
        que ainda não existem neste ponto (#558). A closure em si não depende do
        corpo — o símbolo da função já foi declarado em
        `_prepare_interface_signatures`.
        """
        for name, interface in self._interface_nodes.items():
            closures: dict[str, Value] = {}
            globals_: dict[str, Any] = {}
            infos = self._interface_method_infos[name]
            for method in interface.methods:
                # Assinatura de interface (`fn m()`) não tem default; o default de
                # corpo vazio (`fn m() {}`) tem, e emite um thunk no-op.
                if method.abstract:
                    continue
                method_name = method.name or ""
                info = infos[method_name]
                closure = self._build_closure(info, (), f"<fn {name}.{method_name}>")
                closures[method_name] = closure
                slot = llvm_ir.global_variable(
                    self.module, f"g.iface.{name}.{method_name}", _I8_PTR
                )
                self.builder.store(closure.llvm, slot)
                globals_[method_name] = slot
            self._interface_default_closures[name] = closures
            self._interface_default_globals[interface.decl] = globals_

    def _emit_interface_default_bodies(self) -> None:
        """Emite os corpos dos defaults depois dos statements de topo (#558)."""
        for name, interface in self._interface_nodes.items():
            infos = self._interface_method_infos[name]
            for method in interface.methods:
                if method.abstract:
                    continue
                self._emit_function(infos[method.name or ""], method, ())

    def _interface_has_method(self, interface: str, name: str) -> bool:
        return name in self._interface_method_infos.get(interface, {})

    def _interface_thunk(self, interface: str, method_name: str, sig: FnSig) -> Any:
        key = (interface, method_name)
        cached = self._interface_thunks.get(key)
        if cached is not None:
            return cached

        result = _VOID if sig.ret.ty is ValueType.NIL else self._storage_llvm_type(sig.ret)
        thunk = llvm_ir.declare(
            self.module,
            f"lox.bound.interface.{interface}.{method_name}",
            result,
            [_I8_PTR, *[self._param_llvm_type(param) for param in sig.params]],
        )
        saved = (
            self.builder,
            self._function_ir,
            self._return_type_desc,
            self._in_init,
            self._scopes,
            self._captures,
        )
        self._function_ir = thunk
        self._return_type_desc = sig.ret
        self._in_init = False
        self._scopes = [{}]
        self._captures = {}
        self.builder = llvm_ir.builder(self._control.new_block(thunk, "entry"))
        self._emit_thunk_call(thunk, sig, result)
        self._seal_blocks(thunk)
        (
            self.builder,
            self._function_ir,
            self._return_type_desc,
            self._in_init,
            self._scopes,
            self._captures,
        ) = saved
        self._interface_thunks[key] = thunk
        return thunk

    def _interface_bound_method(
        self, instance: Value, interface: str, name: str, span: Span | None
    ) -> Value:
        method_name = name
        info = self._interface_method_infos.get(interface, {}).get(method_name)
        if info is None:
            self._poison(span, f"Undefined property '{method_name}'.")
            return self._zero(ValueType.INT)

        names = self._interface_method_names[interface]
        index = names.index(method_name)
        interface_id = self._interface_ids[interface]
        closure_ptr = self.builder.call(
            self._function("lox_interface_method", _I8_PTR, [_I8_PTR, _INT, _INT]),
            [
                instance.llvm,
                llvm_ir.constant(_INT, interface_id),
                llvm_ir.constant(_INT, index),
            ],
        )
        thunk = self._interface_thunk(interface, method_name, info.fn_sig)
        return self._bind_closure(
            instance,
            method_name,
            info.fn_sig,
            thunk,
            closure_ptr,
            info,
        )

    def _class_declaration(self, klass: TClass) -> None:
        if not (self._function_ir is self.main and len(self._scopes) == 1):
            self._local_class_declaration(klass)
            return
        if klass.type_params:
            for layout in self._generic_class_by_source.get(klass.name, []):
                if layout.name in self._emitted_generic_classes:
                    continue
                self._emitted_generic_classes.add(layout.name)
                self._emit_top_level_class(layout)
            self._drain_pending_generic_classes()
            return
        self._emit_top_level_class(self._classes[klass.name])

    def _emit_top_level_class(self, layout: ClassLayout) -> None:
        raw, descriptor = self._new_class_descriptor()
        super_ptr = self._class_super_pointer(layout)
        vtable_raw = self._class_vtable(layout, super_ptr)
        init_closure = self._class_init_closure(layout, super_ptr)
        self._store_class_descriptor(
            layout,
            descriptor,
            super_ptr,
            vtable_raw,
            init_closure,
        )

        self.builder.store(raw, self._globals[self._class_key(layout)].storage)
        self.builder.call(self._function("lox_register_class", _VOID, [_I8_PTR]), [raw])
        self._emit_class_methods(layout)
        self._emit_ctor(layout)

    def _drain_pending_generic_classes(self) -> None:
        while self._pending_generic_classes:
            layout = self._pending_generic_classes.pop(0)
            if layout.name in self._emitted_generic_classes:
                continue
            self._emitted_generic_classes.add(layout.name)
            self._emit_top_level_class(layout)

    def _new_class_descriptor(self) -> tuple[Any, Any]:
        raw = self.builder.call(
            self._function("lox_alloc_bytes", _I8_PTR, [_INT]),
            [llvm_ir.constant(_INT, 80)],
        )
        return raw, self.builder.bitcast(raw, _CLASS_DESC.as_pointer())

    def _class_super_pointer(self, layout: ClassLayout) -> Any:
        if layout.super_name is None:
            return llvm_ir.null_pointer()
        if layout.super_layout is None:
            raise BackendError(
                f"Class '{layout.name}' has a superclass without a layout.",
                self._line(layout.decl_token),
                code=Code.BACKEND_INTERNAL,
            )
        return self.builder.load(self._globals[self._class_key(layout.super_layout)].storage)

    def _class_vtable(self, layout: ClassLayout, super_ptr: Any) -> Any:
        if not layout.vtable_size:
            return llvm_ir.null_pointer()

        raw = self.builder.call(
            self._function("lox_alloc_bytes", _I8_PTR, [_INT]),
            [llvm_ir.constant(_INT, 8 * layout.vtable_size)],
        )
        vtable = self.builder.bitcast(raw, _I8_PTR.as_pointer())
        if layout.super_layout is not None:
            self._copy_base_vtable(layout.super_layout, super_ptr, vtable)
        for method in layout.methods:
            assert method.node is not None
            closure = self._build_closure(
                method.info,
                self._make_captures(method.node),
                f"<fn {method.name}>",
            )
            slot = self.builder.gep(vtable, [llvm_ir.constant(_I32, method.index)])
            self.builder.store(closure.llvm, slot)
        return raw

    def _copy_base_vtable(self, super_layout: ClassLayout, super_ptr: Any, vtable: Any) -> None:
        base_desc = self.builder.bitcast(super_ptr, _CLASS_DESC.as_pointer())
        base_vtable = self.builder.bitcast(
            self.builder.load(
                self.builder.gep(
                    base_desc,
                    [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 3)],
                )
            ),
            _I8_PTR.as_pointer(),
        )
        for slot_index in range(super_layout.vtable_size):
            slot = self.builder.gep(vtable, [llvm_ir.constant(_I32, slot_index)])
            self.builder.store(
                self.builder.load(
                    self.builder.gep(
                        base_vtable,
                        [llvm_ir.constant(_I32, slot_index)],
                    )
                ),
                slot,
            )

    def _class_init_closure(self, layout: ClassLayout, super_ptr: Any) -> Any:
        if layout.init is not None:
            assert layout.init_node is not None
            return self._build_closure(
                layout.init,
                self._make_captures(layout.init_node),
                "<fn init>",
            ).llvm
        if layout.super_name is None:
            return llvm_ir.null_pointer()
        base_desc = self.builder.bitcast(super_ptr, _CLASS_DESC.as_pointer())
        return self.builder.load(
            self.builder.gep(
                base_desc,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 5)],
            )
        )

    def _store_class_descriptor(
        self,
        layout: ClassLayout,
        descriptor: Any,
        super_ptr: Any,
        vtable_raw: Any,
        init_closure: Any,
    ) -> None:
        effective = layout.effective_init()
        name_value = self._string_literal(layout.display)
        init_min = 0 if effective is None else effective.fn_sig.min_params
        init_max = 0 if effective is None else len(effective.fn_sig.params)
        interface_count, interface_table = self._class_interface_table(layout, vtable_raw)
        values = [
            super_ptr,
            llvm_ir.constant(_INT, layout.id),
            name_value.llvm,
            vtable_raw,
            llvm_ir.constant(_INT, layout.field_count()),
            init_closure,
            llvm_ir.constant(_INT, init_min),
            llvm_ir.constant(_INT, init_max),
            llvm_ir.constant(_INT, interface_count),
            interface_table,
        ]
        for index, value in enumerate(values):
            slot = self.builder.gep(
                descriptor,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, index)],
            )
            self.builder.store(value, slot)

    def _class_interface_table(self, layout: ClassLayout, vtable_raw: Any) -> tuple[int, Any]:
        interfaces = layout.effective_interfaces()
        if not interfaces:
            return 0, llvm_ir.null_pointer()

        itabs: list[tuple[int, Any]] = []
        for interface in interfaces:
            interface_id = self._interface_ids.get(interface)
            if interface_id is None:
                raise _unsupported(f"Interface '{interface}'", None)

            names = self._interface_method_names.get(interface, ())
            if not names:
                itabs.append((interface_id, llvm_ir.null_pointer()))
                continue

            raw = self.builder.call(
                self._function("lox_alloc_bytes", _I8_PTR, [_INT]),
                [llvm_ir.constant(_INT, 8 * len(names))],
            )
            itab = self.builder.bitcast(raw, _I8_PTR.as_pointer())
            for index, method_name in enumerate(names):
                closure = self._class_interface_closure(layout, vtable_raw, interface, method_name)
                slot = self.builder.gep(itab, [llvm_ir.constant(_I32, index)])
                self.builder.store(closure, slot)
            itabs.append((interface_id, raw))

        table_raw = self.builder.call(
            self._function("lox_alloc_bytes", _I8_PTR, [_INT]),
            [llvm_ir.constant(_INT, 16 * len(itabs))],
        )
        table = self.builder.bitcast(table_raw, _INTERFACE_ENTRY.as_pointer())
        for index, (interface_id, itab_raw) in enumerate(itabs):
            entry = self.builder.gep(table, [llvm_ir.constant(_I32, index)])
            self.builder.store(
                llvm_ir.constant(_INT, interface_id),
                self.builder.gep(
                    entry,
                    [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 0)],
                ),
            )
            self.builder.store(
                itab_raw,
                self.builder.gep(
                    entry,
                    [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 1)],
                ),
            )
        return len(itabs), table_raw

    def _class_interface_closure(
        self,
        layout: ClassLayout,
        vtable_raw: Any,
        interface: str,
        method_name: str,
    ) -> Any:
        method = layout.method(method_name)
        if method is not None:
            if layout.vtable_size == 0:
                raise BackendError(
                    f"Interface method '{interface}.{method_name}' has no vtable slot.",
                    None,
                    code=Code.BACKEND_INTERNAL,
                )
            vtable = self.builder.bitcast(vtable_raw, _I8_PTR.as_pointer())
            slot = self.builder.gep(vtable, [llvm_ir.constant(_I32, method.index)])
            return self.builder.load(slot)

        interface_decl = self._interface_decls.get(interface)
        slot = (
            None
            if interface_decl is None
            else self._interface_default_globals.get(interface_decl, {}).get(method_name)
        )
        if slot is None:
            raise BackendError(
                f"Interface method '{interface}.{method_name}' has no implementation.",
                None,
                code=Code.BACKEND_INTERNAL,
            )
        return self.builder.load(slot)

    def _emit_class_methods(self, layout: ClassLayout) -> None:
        for method in layout.methods:
            assert method.node is not None
            self._emit_function(
                method.info,
                method.node,
                self._make_captures(method.node),
            )
        if layout.init is not None and layout.init_node is not None:
            self._emit_function(
                layout.init,
                layout.init_node,
                self._make_captures(layout.init_node),
            )

    def _local_class_declaration(self, klass: TClass) -> None:
        line = self._decl_line(klass.decl)
        if klass.type_params:
            raise _unsupported("A generic local class", line)
        if klass.superclass is not None:
            raise _unsupported("Local class inheritance", line)

        name = klass.name
        if (klass.fields or klass.methods) and name in self._classes:
            raise _unsupported(
                "A local class shadowing another class with fields or methods",
                line,
            )

        self._local_class_counter += 1
        key = f"{name}@{self._local_class_counter}"
        fields = self._class_fields(klass, 0, 0)
        methods, init, init_method, new_methods = self._class_methods(
            klass, name, None, 0, ir_name=key
        )
        instance_type = instance_struct(field_words(fields))
        layout = ClassLayout(
            name,
            self._class_index(len(self._classes) + 1),
            fields,
            methods,
            init,
            init_node=next(
                (method for method in klass.methods if method.name == "init"),
                None,
            ),
            local=True,
            ir_name=key,
            init_method=init_method,
            vtable_size=new_methods,
            instance_type=instance_type,
            decl_token=self._decl_span(klass.decl),
            decl=klass.decl,
            interfaces=klass.interfaces,
        )
        effective = init
        ctor_params = (
            []
            if effective is None
            else [self._param_llvm_type(param) for param in effective.fn_sig.params]
        )
        layout.ctor = llvm_ir.declare(
            self.module,
            f"lox.ctor.{key}",
            _I8_PTR,
            [_I8_PTR, *ctor_params],
        )
        self._classes[key] = layout
        if name not in self._classes:
            self._classes[name] = layout

        raw, descriptor = self._new_class_descriptor()
        if self._decl(klass.decl).cell:
            cell = self._alloc_cell()
            self.builder.store(raw, self._cell_pointer(cell, TypeDesc(ValueType.CLASS)))
            self._scopes[-1][klass.decl] = Binding(
                cell,
                ValueType.CLASS,
                cell=True,
                class_name=name,
                layout_key=key,
            )
        else:
            slot = self.builder.alloca(_I8_PTR, name=name)
            self.builder.store(raw, slot)
            self._scopes[-1][klass.decl] = Binding(
                slot,
                ValueType.CLASS,
                class_name=name,
                layout_key=key,
            )

        vtable = self._class_vtable(layout, llvm_ir.null_pointer())
        init_closure = self._class_init_closure(layout, llvm_ir.null_pointer())
        self._store_class_descriptor(
            layout,
            descriptor,
            llvm_ir.null_pointer(),
            vtable,
            init_closure,
        )
        self.builder.call(self._function("lox_register_class", _VOID, [_I8_PTR]), [raw])

        self._emit_class_methods(layout)
        self._emit_ctor(layout)

    def _emit_ctor(self, layout: ClassLayout) -> None:
        ctor = layout.ctor
        assert ctor is not None
        assert layout.instance_type is not None

        saved = (
            self.builder,
            self._function_ir,
            self._return_type_desc,
            self._in_init,
            self._method_class,
            self._scopes,
            self._captures,
        )
        self._function_ir = ctor
        self._return_type_desc = TypeDesc(ValueType.NIL)
        self._in_init = True
        self._method_class = None
        self._scopes = [{}]
        self._captures = {}
        self.builder = llvm_ir.builder(self._control.new_block(ctor, "entry"))
        if not layout.synthetic_exception:
            self._stack_enter_class(layout)

        self._ctor_body(layout, ctor)
        self._seal_blocks(ctor)

        (
            self.builder,
            self._function_ir,
            self._return_type_desc,
            self._in_init,
            self._method_class,
            self._scopes,
            self._captures,
        ) = saved

    def _ctor_body(self, layout: ClassLayout, ctor: Any) -> None:
        descriptor = ctor.args[0] if layout.local else None
        instance = self._ctor_allocate(layout, descriptor)
        if layout.synthetic_exception:
            field = layout.field("message")
            assert field is not None
            self._store_field(instance, field, Value(ValueType.STRING, ctor.args[0]))
            site_field = layout.field("site")
            if site_field is not None:
                site = self.builder.call(
                    self._function("lox_exception_site", _I8_PTR, [_I32, _I32]),
                    [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 0)],
                )
                self._store_field(instance, site_field, Value(ValueType.STRING, site))
            self._ctor_require_fields(layout, instance)
            self.builder.ret(instance.llvm)
            return
        self._ctor_run_initializers(layout, instance)
        effective = layout.effective_init()
        if effective is not None:
            # Os inicializadores podem ter chamado funções e sobrescrito o call site
            # global; o init interno do ctor continua sendo o call site da classe.
            self._restore_call_site()
            offset = 1 if layout.local else 0
            env = llvm_ir.null_pointer()
            if layout.local and layout.init_node is not None and layout.init_node.captures:
                # O `init` de uma classe local pode capturar variáveis externas; o
                # descritor guarda a closure já construída com o env correto (campo 5).
                # Passar `null` aqui fazia o `init` carregar capturas de um env nulo.
                assert descriptor is not None
                desc_struct = self.builder.bitcast(descriptor, _CLASS_DESC.as_pointer())
                init_closure = self.builder.load(
                    self.builder.gep(
                        desc_struct,
                        [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 5)],
                    )
                )
                closure = self.builder.bitcast(init_closure, _CLOSURE.as_pointer())
                env = self.builder.load(
                    self.builder.gep(
                        closure,
                        [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 1)],
                    )
                )
            self.builder.call(
                effective.ir,
                [
                    env,
                    instance.llvm,
                    *[ctor.args[index] for index in range(offset, len(ctor.args))],
                ],
            )
        self._ctor_require_fields(layout, instance)
        if not layout.synthetic_exception:
            self._stack_leave()
        self.builder.ret(instance.llvm)

    def _ctor_allocate(self, layout: ClassLayout, descriptor: Any = None) -> Value:
        assert layout.instance_type is not None
        size = instance_bytes(layout.word_count())
        raw = self.builder.call(
            self._function("lox_alloc_bytes", _I8_PTR, [_INT]),
            [llvm_ir.constant(_INT, size)],
        )
        instance = Value(ValueType.INSTANCE, raw, class_name=layout.name)
        struct_ = self.builder.bitcast(raw, layout.instance_type.as_pointer())
        if descriptor is None:
            descriptor = self.builder.load(self._globals[self._class_key(layout)].storage)
        self.builder.store(
            descriptor,
            self.builder.gep(
                struct_,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 0)],
            ),
        )
        self.builder.store(
            llvm_ir.constant(_INT, 0),
            self.builder.gep(
                struct_,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 1)],
            ),
        )
        return instance

    def _ctor_run_initializers(self, layout: ClassLayout, instance: Value) -> None:
        for field in layout.all_fields():
            if field.initializer is None:
                continue
            value = self._coerce(
                self._expr_with_expected(field.initializer, field.annotation), field.ty, field.line
            )
            self._store_field(instance, field, value)

    def _ctor_require_fields(self, layout: ClassLayout, instance: Value) -> None:
        for field in layout.all_fields():
            bitmap = self.builder.load(self._bitmap_slot(instance, field.line))
            mask = llvm_ir.constant(_INT, 1 << field.index)
            present = self.builder.icmp_signed(
                "!=",
                self.builder.and_(bitmap, mask),
                llvm_ir.constant(_INT, 0),
            )
            ok = self._control.new_block(self._function_ir, "init.ok")
            bad = self._control.new_block(self._function_ir, "init.bad")
            self.builder.cbranch(present, ok, bad)

            self.builder = llvm_ir.builder(bad)
            self._poison(
                field.line,
                f"Field '{field.name}' must be initialized.",
                column=field.column,
                code=Code.FIELD_NOT_INITIALIZED,
            )
            self.builder = llvm_ir.builder(ok)

    def _target_class(self, ty: Ty, line: int) -> str:
        target = self._type_desc(ty, line)
        if target.ty is not ValueType.INSTANCE or target.class_name is None:
            raise _unsupported("'is'/'as' for non-class types", line)
        return target.class_name

    def _class_pointer(self, name: str, line: int, column: int = 0) -> Any:
        binding = self._class_binding(name)
        if binding is None:
            raise _unsupported(f"Class '{name}'", line)
        return self._guard_closure(self._load_binding(binding), name, line, column)

    def _is_instance(self, value: Value, class_name: str, line: int, column: int = 0) -> Value:
        if value.ty is ValueType.NIL:
            return Value(ValueType.BOOL, llvm_ir.constant(_BOOL, 0))
        if value.ty is not ValueType.INSTANCE:
            self._poison(
                line,
                f"Can't use 'is' on {desc_name(value.desc)}.",
                column=column,
            )
            return Value(ValueType.BOOL, llvm_ir.constant(_BOOL, 0))
        struct_ = self._instance_struct(value, line)
        descriptor = self.builder.load(
            self.builder.gep(
                struct_,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 0)],
            )
        )
        target = self._class_pointer(class_name, line)
        result = self.builder.call(
            self._function("lox_is_instance", _I32, [_I8_PTR, _I8_PTR]),
            [descriptor, target.llvm],
        )
        return Value(
            ValueType.BOOL,
            self.builder.icmp_signed("!=", result, llvm_ir.constant(_I32, 0)),
        )

    def _expand_alias(self, ty: Ty) -> Ty:
        if isinstance(ty, ClassTy):
            if ty.name in self.type_aliases:
                return self._expand_alias(self.type_aliases[ty.name])
            if not ty.args and ty.name in self._interface_ids:
                # O parser entrega `ClassTy(I)`; interface é identificada pelo id.
                return InterfaceTy(ty.name)
            return ty
        if isinstance(ty, ListTy):
            return ListTy(self._expand_alias(ty.element))
        if isinstance(ty, MapTy):
            return MapTy(self._expand_alias(ty.key), self._expand_alias(ty.value))
        if isinstance(ty, TupleTy):
            return TupleTy(tuple(self._expand_alias(item) for item in ty.items))
        if isinstance(ty, UnionTy):
            return UnionTy(tuple(self._expand_alias(member) for member in ty.members))
        if isinstance(ty, FnTy):
            return FnTy(
                tuple(self._expand_alias(param) for param in ty.params),
                self._expand_alias(ty.ret),
                ty.min_params,
                ty.variadic,
            )
        return ty

    def _is_expr(self, expr: Is) -> Value:
        line = self._line(expr.op_span)
        test_type = self._expand_alias(expr.test_type)
        target_desc = self._type_desc(test_type, line)
        value = self._expr(expr.operand)
        if isinstance(test_type, UnionTy):
            if any(member == TY_ANY for member in test_type.members):
                return Value(ValueType.BOOL, llvm_ir.constant(_BOOL, 1))
            boxed = self._box_value(value, line)
            result = llvm_ir.constant(_BOOL, 0)
            for member in test_type.members:
                member_desc = self._type_desc(member, line)
                check = self._is_any(boxed, member, member_desc, line)
                result = self.builder.or_(result, check.llvm)
            return Value(ValueType.BOOL, result)
        if value.ty is ValueType.ANY:
            return self._is_any(value, test_type, target_desc, line)
        boxed = self._box_value(value, line)
        return self._is_any(boxed, test_type, target_desc, line)

    def _type_text_desc(self, desc: TypeDesc) -> str:
        """Texto de tipo para uma assinatura de função (ADR-0147)."""
        if desc.optional:
            inner = TypeDesc(desc.ty, desc.fn, False, desc.class_name, desc.interface_name)
            return f"U<{self._type_text_desc(inner)},N>"
        if desc.ty is ValueType.ANY:
            return "A"
        if desc.ty is ValueType.NIL:
            return "N"
        if desc.ty is ValueType.BOOL:
            return "B"
        if desc.ty is ValueType.INT:
            return "I"
        if desc.ty is ValueType.FLOAT:
            return "F"
        if desc.ty is ValueType.STRING:
            return "S"
        if desc.ty is ValueType.BYTES:
            return "Y"
        if desc.ty is ValueType.RANGE:
            return "R"
        if desc.ty is ValueType.LIST:
            return "L<A>"
        if desc.ty is ValueType.MAP:
            return "M<A,A>"
        if desc.ty is ValueType.TUPLE:
            return "T<>"
        if desc.ty is ValueType.ENUM:
            layout = self._enum_layouts.get(desc.class_name or "")
            return f"E<{layout.enum_id}>" if layout is not None else "A"
        if desc.ty is ValueType.CLASS:
            layout = self._class_layout_for_type(desc.class_name or "")
            return f"O<{layout.id}>" if layout is not None else "A"
        if desc.ty is ValueType.INSTANCE:
            if desc.interface_name is not None:
                interface_id = self._interface_ids.get(desc.interface_name)
                return f"J<{interface_id}>" if interface_id is not None else "A"
            if desc.class_name is not None:
                layout = self._class_layout_for_type(desc.class_name)
                return f"C<{layout.id}>" if layout is not None else "A"
            return "A"
        if desc.ty is ValueType.FUNCTION:
            if desc.fn is None:
                return "A"
            return self._fn_sig_text(desc.fn)
        return "A"

    def _fn_sig_text(self, sig: FnSig) -> str:
        params = ",".join(self._type_text_desc(param) for param in sig.params)
        separator = "," if params else ""
        return (
            f"K<{sig.min_params},{1 if sig.variadic else 0},{len(sig.params)},"
            f"{params}{separator}{self._type_text_desc(sig.ret)}>"
        )

    def _fn_sig_pointer(self, sig: FnSig, text: str | None = None) -> Any:
        return self.builder.call(
            self._function("lox_fn_sig_cached", _I8_PTR, [_I8_PTR]),
            [self._cstring_pointer(text if text is not None else self._fn_sig_text(sig))],
        )

    def _closure_sig_fields(self, closure: Any, sig: FnSig, fn_ty: FnTy | None = None) -> None:
        text = self._fn_sig_text(sig)
        if fn_ty is not None:
            try:
                text = self._type_text(fn_ty, 0)
            except BackendError:
                text = self._fn_sig_text(sig)
        maximum = 2**63 - 1 if sig.variadic else len(sig.params)
        self.builder.store(
            llvm_ir.constant(_INT, sig.min_params),
            self.builder.gep(closure, [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 3)]),
        )
        self.builder.store(
            llvm_ir.constant(_INT, maximum),
            self.builder.gep(closure, [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 4)]),
        )
        self.builder.store(
            self._fn_sig_pointer(sig, text),
            self.builder.gep(closure, [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 5)]),
        )

    def _is_any(self, value: Value, test_type: Ty, target: TypeDesc, line: int) -> Value:
        """`Any is T` com checagem recursiva (listas, mapas, tuplas, enums).

        O tipo alvo é serializado (`_type_text`) e o matcher C percorre o valor;
        a checagem de tag sozinha deixava `["a"] is List[Int]` passar.
        """
        tag = self.builder.extract_value(value.llvm, 0)
        payload = self.builder.extract_value(value.llvm, 1)
        text = self._type_text(test_type, line)
        result = self.builder.call(
            self._function("lox_type_matches_str", _I32, [_INT, _INT, _I8_PTR]),
            [tag, payload, self._cstring_pointer(text)],
        )
        return Value(
            ValueType.BOOL,
            self.builder.icmp_signed("!=", result, llvm_ir.constant(_I32, 0)),
        )

    def _type_text(self, ty: Ty, line: int) -> str:
        if ty == TY_ANY:
            return "A"
        if ty == TY_NEVER:
            return "X"
        if ty == TY_NIL:
            return "N"
        if ty == TY_BOOL:
            return "B"
        if ty == TY_INT:
            return "I"
        if ty == TY_FLOAT:
            return "F"
        if ty == TY_STRING:
            return "S"
        if ty == TY_BYTES:
            return "Y"
        if ty == TY_RANGE:
            return "R"
        if isinstance(ty, ListTy):
            return f"L<{self._type_text(ty.element, line)}>"
        if isinstance(ty, MapTy):
            return f"M<{self._type_text(ty.key, line)},{self._type_text(ty.value, line)}>"
        if isinstance(ty, TupleTy):
            items = ",".join(self._type_text(item, line) for item in ty.items)
            return f"T<{items}>"
        if isinstance(ty, UnionTy):
            members = "|".join(self._type_text(member, line) for member in ty.members)
            return f"U<{members}>"
        if isinstance(ty, EnumTy):
            layout = self._enum_layouts.get(ty.name)
            if layout is None:
                raise _unsupported(f"Enum '{ty.name}'", line)
            return f"E<{layout.enum_id}>"
        if isinstance(ty, ClassTy):
            if ty.name in self.type_aliases:
                return self._type_text(self.type_aliases[ty.name], line)
            if ty.name in self._enum_layouts:
                return f"E<{self._enum_layouts[ty.name].enum_id}>"
            if ty.args:
                raise _unsupported("Class type arguments in is/as", line)
            layout = self._class_layout_for_type(ty.name)
            if layout is None:
                raise _unsupported(f"Class '{ty.name}'", line)
            return f"C<{layout.id}>"
        if isinstance(ty, TyVar):
            mapped = self._type_subst.get(ty.name)
            if mapped is None:
                raise _unsupported(f"Unbound type parameter '{ty.name}'", line)
            return self._type_text(mapped, line)
        if isinstance(ty, InterfaceTy):
            interface_id = self._interface_ids.get(ty.name)
            if interface_id is None:
                raise _unsupported(f"Interface '{ty.name}'", line)
            return f"J<{interface_id}>"
        if isinstance(ty, FnTy):
            params = ",".join(self._type_text(param, line) for param in ty.params)
            separator = "," if params else ""
            return (
                f"K<{ty.min_params},{1 if ty.variadic else 0},{len(ty.params)},"
                f"{params}{separator}{self._type_text(ty.ret, line)}>"
            )
        if isinstance(ty, ClassObjectTy):
            layout = self._class_layout_for_type(ty.name)
            if layout is None:
                raise _unsupported(f"Class '{ty.name}'", line)
            return f"O<{layout.id}>"
        if isinstance(ty, NativeFnTy):
            return "X"
        raise _unsupported(f"Type '{ty}'", line)

    def _as_any(
        self, expr: As, value: Value, target_desc: TypeDesc, target_ty: Ty | None = None
    ) -> Value:
        """`Any as T`: checa a tag antes de extrair o payload (ADR-0075).

        O tree-walk levanta `R1011` quando o valor não satisfaz `T`; sem a checagem o
        binário reinterpretava o payload e imprimia lixo. `Int`/`Float` aceitam a
        promoção numérica, como no interpretador.
        """
        if target_desc.ty is ValueType.ANY:
            return value
        line = self._line(expr.op_span)
        column = self._column(expr.op_span)
        if target_desc.ty is ValueType.INT:
            return self._as_any_int(expr, value, line, column)
        if target_desc.ty is ValueType.FLOAT:
            return self._as_any_float(expr, value, line, column)

        resolved = target_ty if target_ty is not None else expr.target_type
        matches = self._is_any(value, self._expand_alias(resolved), target_desc, line)
        ok = self._control.new_block(self._function_ir, "as.ok")
        bad = self._control.new_block(self._function_ir, "as.bad")
        self.builder.cbranch(matches.llvm, ok, bad)
        self.builder = llvm_ir.builder(bad)
        self._poison(
            expr.op_span,
            f"Can't cast value to {display(self._expand_alias(resolved))}.",
            code=Code.RUNTIME_CAST,
        )
        self.builder = llvm_ir.builder(ok)
        return self._unbox_any(value, target_desc, line)

    def _as_any_int(self, expr: As, value: Value, line: int, column: int) -> Value:
        tag = self.builder.extract_value(value.llvm, 0)
        payload = self.builder.extract_value(value.llvm, 1)
        is_int = self.builder.icmp_signed("==", tag, llvm_ir.constant(_INT, ANY_TAG_INT))
        is_float = self.builder.icmp_signed("==", tag, llvm_ir.constant(_INT, ANY_TAG_FLOAT))
        int_ok = self._control.new_block(self._function_ir, "as.int")
        float_check = self._control.new_block(self._function_ir, "as.float?")
        float_ok = self._control.new_block(self._function_ir, "as.float")
        bad = self._control.new_block(self._function_ir, "as.bad")
        end = self._control.new_block(self._function_ir, "as.end")

        self.builder.cbranch(is_int, int_ok, float_check)
        self.builder = llvm_ir.builder(float_check)
        self.builder.cbranch(is_float, float_ok, bad)

        self.builder = llvm_ir.builder(int_ok)
        int_value = Value(ValueType.INT, payload)
        self.builder.branch(end)

        self.builder = llvm_ir.builder(float_ok)
        converted = self.builder.call(
            self._function("lox_float_to_int", _INT, [_FLOAT, _I32, _I32]),
            [
                self.builder.bitcast(payload, _FLOAT),
                llvm_ir.constant(_I32, line),
                llvm_ir.constant(_I32, column),
            ],
        )
        self.builder.branch(end)

        self.builder = llvm_ir.builder(bad)
        self._poison(expr.op_span, "Can't cast value to Int.", code=Code.RUNTIME_CAST)

        self.builder = llvm_ir.builder(end)
        merged = self.builder.phi(_INT, "as.int")
        merged.add_incoming(int_value.llvm, int_ok)
        merged.add_incoming(converted, float_ok)
        return Value(ValueType.INT, merged)

    def _as_any_float(self, expr: As, value: Value, line: int, column: int) -> Value:
        tag = self.builder.extract_value(value.llvm, 0)
        payload = self.builder.extract_value(value.llvm, 1)
        is_int = self.builder.icmp_signed("==", tag, llvm_ir.constant(_INT, ANY_TAG_INT))
        is_float = self.builder.icmp_signed("==", tag, llvm_ir.constant(_INT, ANY_TAG_FLOAT))
        int_ok = self._control.new_block(self._function_ir, "as.int")
        float_check = self._control.new_block(self._function_ir, "as.float?")
        float_ok = self._control.new_block(self._function_ir, "as.float")
        bad = self._control.new_block(self._function_ir, "as.bad")
        end = self._control.new_block(self._function_ir, "as.end")

        self.builder.cbranch(is_int, int_ok, float_check)
        self.builder = llvm_ir.builder(float_check)
        self.builder.cbranch(is_float, float_ok, bad)

        self.builder = llvm_ir.builder(int_ok)
        promoted = self.builder.sitofp(payload, _FLOAT)
        self.builder.branch(end)

        self.builder = llvm_ir.builder(float_ok)
        converted = self.builder.bitcast(payload, _FLOAT)
        self.builder.branch(end)

        self.builder = llvm_ir.builder(bad)
        self._poison(expr.op_span, "Can't cast value to Float.", code=Code.RUNTIME_CAST)

        self.builder = llvm_ir.builder(end)
        merged = self.builder.phi(_FLOAT, "as.float")
        merged.add_incoming(promoted, int_ok)
        merged.add_incoming(converted, float_ok)
        return Value(ValueType.FLOAT, merged)

    def _as_expr(self, expr: As) -> Value:
        target_ty = self._expand_alias(self._subst_ty(expr.target_type))
        target_desc = self._type_desc(target_ty, self._line(expr.op_span))
        value = self._expr(expr.operand)
        if value.ty is ValueType.ANY:
            return self._as_any(expr, value, target_desc, target_ty)
        if isinstance(target_ty, FnTy):
            if value.optional:
                value = self._unwrap(
                    value,
                    self._line(expr.op_span),
                    f"Can't cast value to {display(target_ty)}.",
                    column=self._column(expr.op_span),
                    code=Code.RUNTIME_CAST,
                )
            # O checker já comparou assinatura e representação quando a origem é
            # um `FnTy` estático, mas o slot pode ser a sentinela de função não
            # inicializada (nil), então a checagem de runtime vale para todos.
            # União/`Any`: a assinatura real do closure é checada em runtime, como
            # no tree-walk (um default a menos no alvo falha R1011).
            boxed = self._box_value(value, self._line(expr.op_span))
            return self._as_any(expr, boxed, target_desc, target_ty)
        if isinstance(target_ty, InterfaceTy):
            # A interface é um ponteiro de instância; o matcher confere a tabela
            # de interfaces do descritor (ADR-0146).
            boxed = self._box_value(value, self._line(expr.op_span))
            return self._as_any(expr, boxed, target_desc, target_ty)
        if target_desc.ty in (ValueType.INT, ValueType.FLOAT):
            value = self._expr(expr.operand)
            target_name = "Float" if target_desc.ty is ValueType.FLOAT else "Int"
            if value.optional:
                value = self._unwrap(
                    value,
                    self._line(expr.op_span),
                    f"Can't cast value to {target_name}.",
                    column=self._column(expr.op_span),
                    code=Code.RUNTIME_CAST,
                )
            if target_desc.ty is ValueType.FLOAT:
                if value.ty is ValueType.FLOAT:
                    return value
                if value.ty is ValueType.INT:
                    return Value(ValueType.FLOAT, self.builder.sitofp(value.llvm, _FLOAT))
                self._poison(expr.op_span, "Can't cast value to Float.", code=Code.RUNTIME_CAST)
                return Value(ValueType.FLOAT, llvm_ir.float_constant(0.0))
            if value.ty is ValueType.INT:
                return value
            if value.ty is ValueType.FLOAT:
                call = self.builder.call(
                    self._function("lox_float_to_int", _INT, [_FLOAT, _I32, _I32]),
                    [
                        value.llvm,
                        llvm_ir.constant(_I32, self._line(expr.op_span)),
                        llvm_ir.constant(_I32, self._column(expr.op_span)),
                    ],
                )
                return Value(ValueType.INT, call)
            self._poison(expr.op_span, "Can't cast value to Int.", code=Code.RUNTIME_CAST)
            return Value(ValueType.INT, llvm_ir.constant(_INT, 0))

        if (
            target_desc.ty
            in (
                ValueType.BOOL,
                ValueType.STRING,
                ValueType.RANGE,
                ValueType.NIL,
                ValueType.LIST,
                ValueType.MAP,
                ValueType.TUPLE,
                ValueType.ENUM,
                ValueType.BYTES,
            )
            and value.ty is target_desc.ty
            and not value.optional
        ):
            return value

        target = self._target_class(target_ty, self._line(expr.op_span))
        target_display = display(target_ty)
        if value.optional:
            value = self._unwrap(
                value,
                self._line(expr.op_span),
                f"Can't cast value to {target_display}.",
                column=self._column(expr.op_span),
                code=Code.RUNTIME_CAST,
            )
        check = self._is_instance(
            value, target, self._line(expr.op_span), self._column(expr.op_span)
        )
        ok = self._control.new_block(self._function_ir, "as.ok")
        bad = self._control.new_block(self._function_ir, "as.bad")
        self.builder.cbranch(check.llvm, ok, bad)

        self.builder = llvm_ir.builder(bad)
        self._poison(
            expr.op_span,
            f"Can't cast value to {target_display}.",
            code=Code.RUNTIME_CAST,
        )

        self.builder = llvm_ir.builder(ok)
        return Value(
            ValueType.INSTANCE,
            value.llvm,
            class_name=value.class_name or target,
        )

    def _this(self, expr: This) -> Value:
        binding = self._lookup(expr.ref, self._line(expr.span))
        return self._load_binding(binding)

    def _make_raw_closure(
        self,
        fnptr: Any,
        env: Any,
        display: str,
        sig: FnSig,
        function: FunctionInfo | None = None,
        fn_ty: FnTy | None = None,
    ) -> Value:
        raw = self.builder.call(self._function("lox_alloc_closure", _I8_PTR, []), [])
        closure = self.builder.bitcast(raw, _CLOSURE.as_pointer())
        self.builder.store(
            self.builder.bitcast(fnptr, _I8_PTR),
            self.builder.gep(
                closure,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 0)],
            ),
        )
        self.builder.store(
            env,
            self.builder.gep(
                closure,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 1)],
            ),
        )
        self.builder.store(
            self._display_pointer(display),
            self.builder.gep(
                closure,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 2)],
            ),
        )
        self._closure_sig_fields(closure, sig, fn_ty)
        return Value(ValueType.FUNCTION, raw, sig, function=function)

    def _method_thunk(self, layout: ClassLayout, method: MethodLayout) -> Any:
        if method.thunk is not None:
            return method.thunk

        sig = method.info.fn_sig
        result = _VOID if sig.ret.ty is ValueType.NIL else self._storage_llvm_type(sig.ret)
        thunk = llvm_ir.declare(
            self.module,
            f"lox.bound.{layout.ir_name or layout.name}.{method.name}",
            result,
            [_I8_PTR, *[self._param_llvm_type(param) for param in sig.params]],
        )

        saved = (
            self.builder,
            self._function_ir,
            self._return_type_desc,
            self._in_init,
            self._scopes,
            self._captures,
        )
        self._function_ir = thunk
        self._return_type_desc = sig.ret
        self._in_init = False
        self._scopes = [{}]
        self._captures = {}
        self.builder = llvm_ir.builder(self._control.new_block(thunk, "entry"))

        self._emit_thunk_call(thunk, sig, result)
        self._seal_blocks(thunk)
        method.thunk = thunk

        (
            self.builder,
            self._function_ir,
            self._return_type_desc,
            self._in_init,
            self._scopes,
            self._captures,
        ) = saved
        return thunk

    def _emit_thunk_call(self, thunk: Any, sig: FnSig, result: Any) -> None:
        bound_type = bound_method_type()
        bound = self.builder.bitcast(thunk.args[0], bound_type.as_pointer())
        closure_ptr = self.builder.load(
            self.builder.gep(
                bound,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 0)],
            )
        )
        this_ptr = self.builder.load(
            self.builder.gep(
                bound,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 1)],
            )
        )
        closure = self.builder.bitcast(closure_ptr, _CLOSURE.as_pointer())
        fnptr = self.builder.load(
            self.builder.gep(
                closure,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 0)],
            )
        )
        method_env = self.builder.load(
            self.builder.gep(
                closure,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 1)],
            )
        )
        function_type = llvm_ir.function_pointer(
            result,
            [
                _I8_PTR,
                _I8_PTR,
                *[self._param_llvm_type(param) for param in sig.params],
            ],
        )
        args = [thunk.args[index + 1] for index in range(len(sig.params))]
        call = self.builder.call(
            self.builder.bitcast(fnptr, function_type),
            [method_env, this_ptr, *args],
        )
        if sig.ret.ty is ValueType.NIL:
            self.builder.ret_void()
        else:
            self.builder.ret(call)

    def _bind_method_closure(
        self,
        instance: Value,
        layout: ClassLayout,
        method: MethodLayout,
        method_closure: Any,
    ) -> Value:
        return self._bind_closure(
            instance,
            method.name,
            method.info.fn_sig,
            self._method_thunk(layout, method),
            method_closure,
            function=method.info,
        )

    def _bind_closure(
        self,
        instance: Value,
        name: str,
        sig: FnSig,
        thunk: Any,
        method_closure: Any,
        function: FunctionInfo | None = None,
    ) -> Value:
        raw_env = self.builder.call(
            self._function("lox_alloc_env", _I8_PTR, [_INT]),
            [llvm_ir.constant(_INT, 2)],
        )
        bound_type = bound_method_type()
        bound = self.builder.bitcast(raw_env, bound_type.as_pointer())
        self.builder.store(
            method_closure,
            self.builder.gep(
                bound,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 0)],
            ),
        )
        self.builder.store(
            instance.llvm,
            self.builder.gep(
                bound,
                [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 1)],
            ),
        )
        return self._make_raw_closure(
            thunk,
            raw_env,
            f"<fn {name}>",
            sig,
            function,
            fn_ty=function.fn_ty if function is not None else None,
        )

    def _bound_method(self, instance: Value, layout: ClassLayout, method: MethodLayout) -> Value:
        struct_ = self._instance_struct(instance, 0)
        descriptor_slot = self.builder.gep(
            struct_,
            [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 0)],
        )
        descriptor = self.builder.load(descriptor_slot)
        desc_struct = self.builder.bitcast(descriptor, _CLASS_DESC.as_pointer())
        vtable_slot = self.builder.gep(
            desc_struct,
            [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 3)],
        )
        vtable = self.builder.bitcast(self.builder.load(vtable_slot), _I8_PTR.as_pointer())
        method_slot = self.builder.gep(vtable, [llvm_ir.constant(_I32, method.index)])
        method_closure = self.builder.load(method_slot)
        return self._bind_method_closure(instance, layout, method, method_closure)

    def _super_method(self, expr: Super) -> Value:
        line = self._line(expr.span)
        if self._method_class is None:
            raise BackendError("'super' outside a method.", line)
        layout = self._classes[self._method_class]
        base = layout.super_layout
        if base is None:
            raise BackendError("'super' without a superclass.", line)

        instance = self._load_binding(self._lookup(expr.receiver, line))
        name = expr.method
        descriptor = self.builder.load(self._globals[self._class_key(base)].storage)
        desc_struct = self.builder.bitcast(descriptor, _CLASS_DESC.as_pointer())

        if name == "init":
            method = base.init_method
            if method is None:
                # `Exception`/`RuntimeError` são sintéticas e não têm `init`;
                # o tree-walk falha em runtime, então o lowering não pode
                # recusar no compile (I4). Mesmo ponto e mensagem do oráculo.
                self._poison(
                    expr.method_span,
                    "Undefined property 'init'.",
                    code=Code.UNDEFINED_PROPERTY,
                )
                return self._zero(ValueType.FUNCTION)
            closure = self.builder.load(
                self.builder.gep(
                    desc_struct,
                    [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 5)],
                )
            )
        else:
            method = base.method(name)
            if method is None:
                # `super.m()` onde `m` só existe como default de interface da base:
                # o tree (`LoxClass.find_method`) procura método de classe na cadeia e
                # depois os defaults das interfaces da base; a instância continua sendo
                # o `this` derivado. Não há override de classe (senão `base.method` acima
                # teria achado), então a closure é a do próprio default.
                for interface in base.effective_interfaces():
                    info = self._interface_method_infos.get(interface, {}).get(name)
                    if info is None:
                        continue
                    # A closure default é construída no prelúdio de `main`; o SSA dela
                    # não vale em outra função. Lê o slot global, como
                    # `_class_interface_closure` já faz para o itab.
                    interface_decl = self._interface_decls.get(interface)
                    slot = (
                        None
                        if interface_decl is None
                        else self._interface_default_globals.get(interface_decl, {}).get(name)
                    )
                    if slot is None:
                        continue
                    closure = self.builder.load(slot)
                    thunk = self._interface_thunk(interface, name, info.fn_sig)
                    return self._bind_closure(
                        instance,
                        name,
                        info.fn_sig,
                        thunk,
                        closure,
                        info,
                    )
                self._poison(
                    expr.method_span,
                    f"Undefined property '{name}'.",
                    code=Code.UNDEFINED_PROPERTY,
                )
                return self._zero(ValueType.FUNCTION)
            vtable = self.builder.bitcast(
                self.builder.load(
                    self.builder.gep(
                        desc_struct,
                        [llvm_ir.constant(_I32, 0), llvm_ir.constant(_I32, 3)],
                    )
                ),
                _I8_PTR.as_pointer(),
            )
            closure = self.builder.load(
                self.builder.gep(vtable, [llvm_ir.constant(_I32, method.index)])
            )

        return self._bind_method_closure(instance, base, method, closure)
