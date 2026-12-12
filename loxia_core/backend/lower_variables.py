# SPDX-License-Identifier: MIT OR Apache-2.0
"""Variáveis, células, atribuição e escopo do lowering."""

from __future__ import annotations

from loxia_core.backend import llvm_ir
from loxia_core.backend.lower_base import LoweringBase, SyntheticKey
from loxia_core.backend.lower_model import (
    _INT,
    BackendError,
    Binding,
    TypeDesc,
    Value,
    ValueType,
    _unsupported,
    desc_name,
)
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.errors import (
    immutable_assignment_message,
    immutable_redeclare_message,
)
from loxia_core.frontend.ty import ANY as TY_ANY
from loxia_core.frontend.ty import (
    ListTy,
    MapTy,
    NativeFnTy,
    NativeModuleTy,
    Ty,
    display,
)
from loxia_core.thir import (
    Decl,
    DeclId,
    Ref,
    Storage,
)
from loxia_core.thir import (
    TAssign as Assign,
)
from loxia_core.thir import (
    TVar as Variable,
)
from loxia_core.thir import (
    TVarStmt as Var,
)


class VariableLowering(LoweringBase):
    def _lookup_decl(self, decl: DeclId) -> Binding | None:
        for scope in reversed(self._scopes):
            binding = scope.get(decl)
            if binding is not None:
                return binding

        return self._captures.get(decl)

    def _load_binding(self, binding: Binding) -> Value:
        if binding.ty is ValueType.NIL:
            # `Nil` has no value representation: the slot only exists so the name exists.
            return Value(ValueType.NIL)
        if binding.cell:
            pointer = self._cell_pointer(binding.storage, binding.desc)
            loaded = self.builder.load(pointer)
        else:
            loaded = self.builder.load(binding.storage)

        return Value(
            binding.ty,
            loaded,
            binding.sig,
            binding.optional,
            binding.class_name,
            binding.function,
            binding.generic,
            binding.generic_node,
            binding.interface_name,
            uninitialized_any=binding.uninitialized_any,
        )

    def _store_binding(self, binding: Binding, value: Value) -> None:
        if binding.cell:
            pointer = self._cell_pointer(binding.storage, binding.desc)
            self.builder.store(self._arg_llvm(value, binding.desc), pointer)
        else:
            self.builder.store(self._arg_llvm(value, binding.desc), binding.storage)

    def _guard_closure(self, value: Value, name: str, line: int, column: int = 0) -> Value:
        is_null = self.builder.icmp_signed("==", value.llvm, llvm_ir.null_pointer())
        ok = self._control.new_block(self._function_ir, "fn.ok")
        bad = self._control.new_block(self._function_ir, "fn.null")
        self.builder.cbranch(is_null, bad, ok)

        self.builder = llvm_ir.builder(bad)
        self._poison(
            line, f"Undefined variable '{name}'.", column=column, code=Code.UNDEFINED_VARIABLE
        )

        self.builder = llvm_ir.builder(ok)
        return value

    def _var(self, stmt: Var) -> None:
        value: Value
        decl = self._decl(stmt.decl)
        name_span = decl.span
        annotation = decl.ty
        # Slot `Any` que pode carregar `nil` porque a declaração anotada não tem
        # inicializador (`var g: Int`). Uma leitura desse slot em posição tipada
        # (argumento, retorno, campo) não tem representação no binário.
        #
        # Em corpo de função/método/lambda o checker prova a atribuição definitiva
        # (#512/ADR-0174, `E3029`) antes de a leitura tipada chegar ao lowering:
        # o `nil` já não alcança essa leitura e o slot pode ser desembalado. Em
        # statement de topo (global ou local de bloco de topo) e em default de
        # interface — que o passe também não visita — a recusa conservadora
        # continua até #512b.
        tracked_by_checker = self._function_ir is not self.main and not (self._in_interface_default)
        uninitialized_any = False
        if stmt.initializer is None:
            if annotation is None:
                raise BackendError(
                    "Uninitialized variables need a type annotation for the backend.",
                    self._line(name_span),
                    code=Code.BACKEND_UNSUPPORTED,
                )
            declared = self._type_desc(annotation, self._line(name_span))
            if not declared.optional and declared.ty is not ValueType.FUNCTION:
                # A variável anotada começa nil; até a representação unificada,
                # usa-se `Any` para preservar o comportamento do interpretador.
                declared = TypeDesc(ValueType.ANY)
                uninitialized_any = not tracked_by_checker
            value = self._zero_desc(declared)
        else:
            saved_element = self._list_expected_element
            saved_key = self._map_expected_key
            saved_value = self._map_expected_value
            if isinstance(annotation, ListTy):
                self._list_expected_element = annotation.element
            if isinstance(annotation, MapTy):
                self._map_expected_key = annotation.key
                self._map_expected_value = annotation.value
            try:
                value = self._expr(stmt.initializer)
            finally:
                self._list_expected_element = saved_element
                self._map_expected_key = saved_key
                self._map_expected_value = saved_value
            if annotation is not None:
                annotated = self._type_desc(annotation, self._line(name_span))
                if annotated.interface_name is not None:
                    declared = annotated
                    value = self._coerce(value, annotated, self._line(name_span))
                elif annotated.optional:
                    if value.ty is ValueType.NIL:
                        declared = annotated
                        value = self._zero_desc(annotated)
                    elif value.optional:
                        if not TypeDesc(value.ty, value.sig).same_as(
                            TypeDesc(annotated.ty, annotated.fn)
                        ):
                            raise BackendError(
                                f"Can't initialize {desc_name(annotated)} with "
                                f"{desc_name(value.desc)}.",
                                self._line(name_span),
                            )
                        declared = value.desc
                    else:
                        # Como no L2, o tipo do slot é o do valor em runtime:
                        # `var b: Float? = 2` guarda `Int?` e imprime `2`.
                        declared = TypeDesc(value.ty, value.sig, True, value.class_name)
                        value = self._some(declared, value)
                elif value.optional or value.ty is ValueType.NIL:
                    declared = annotated
                    value = self._coerce(value, annotated, self._line(name_span))
                elif annotated.ty is ValueType.ANY:
                    declared = annotated
                    value = self._box_value(value, self._line(name_span))
                else:
                    # Anotação não converte em runtime (L2): `val f: Float = 2`
                    # guarda `Int` e imprime `2`.
                    declared = value.desc
            else:
                declared = value.desc
            uninitialized_any = declared.ty is ValueType.ANY and value.uninitialized_any

        if self._function_ir is self.main and len(self._scopes) == 1:
            existing = self._globals.get(decl.id)
            if existing is not None:
                # Redeclaração de global (`var x = 1; var x = 2)`): o interpretador
                # mantém um único binding e sobrescreve o valor; reusar o slot é o
                # que preserva a leitura dinâmica em funções já compiladas.
                if not existing.mutable:
                    self._poison(
                        name_span,
                        immutable_redeclare_message(decl.name),
                        code=Code.RUNTIME_IMMUTABLE,
                    )
                    return
                declared, value, lang_ty = self._redeclared_global(
                    stmt, decl, existing, declared, value
                )
                # `var f = ...` depois de `fn f` deixa de ser uma chamada direta.
                binding = Binding(
                    existing.storage,
                    declared.ty,
                    declared.fn,
                    declared.optional,
                    class_name=declared.class_name,
                    interface_name=declared.interface_name,
                    function=value.function,
                    generic=value.generic,
                    generic_node=value.generic_node,
                    mutable=decl.mutable,
                    lang_ty=lang_ty,
                    uninitialized_any=existing.uninitialized_any,
                )
                self._globals[decl.id] = binding
                self.builder.store(self._arg_llvm(value, declared), binding.storage)
                return

            name = f"g.{decl.name}"
            global_ = llvm_ir.global_variable(self.module, name, self._storage_llvm_type(declared))
            binding = Binding(
                global_,
                declared.ty,
                declared.fn,
                declared.optional,
                class_name=declared.class_name,
                interface_name=declared.interface_name,
                function=value.function,
                generic=value.generic,
                generic_node=value.generic_node,
                mutable=decl.mutable,
                lang_ty=self._fresh_lang_ty(stmt, decl),
                uninitialized_any=uninitialized_any,
            )
            self._globals[decl.id] = binding
            self.builder.store(self._arg_llvm(value, declared), global_)
            return

        if decl.cell:
            cell = self._alloc_cell()
            cell_pointer = self._cell_pointer(cell, declared)
            self.builder.store(self._arg_llvm(value, declared), cell_pointer)
            self._scopes[-1][decl.id] = Binding(
                cell,
                declared.ty,
                declared.fn,
                declared.optional,
                cell=True,
                class_name=declared.class_name,
                interface_name=declared.interface_name,
                function=value.function,
                generic=value.generic,
                generic_node=value.generic_node,
                mutable=decl.mutable,
                uninitialized_any=uninitialized_any,
            )
            return

        slot = self.builder.alloca(self._storage_llvm_type(declared), name=decl.name)
        self.builder.store(self._arg_llvm(value, declared), slot)
        self._scopes[-1][decl.id] = Binding(
            slot,
            declared.ty,
            declared.fn,
            declared.optional,
            class_name=declared.class_name,
            interface_name=declared.interface_name,
            function=value.function,
            generic=value.generic,
            generic_node=value.generic_node,
            mutable=decl.mutable,
            uninitialized_any=uninitialized_any,
        )

    def _fresh_lang_ty(self, stmt: Var, decl: Decl) -> Ty | None:
        """Tipo da linguagem do nome na primeira declaração.

        A anotação vence (`var g: Any = 1` é `Any`, não `Int`); sem anotação, o
        inicializador é o tipo inferido. A ausência dos dois já foi recusada antes.
        """
        if decl.ty is not None:
            return decl.ty
        if stmt.initializer is not None:
            return stmt.initializer.ty
        return None

    def _redeclared_global(
        self,
        stmt: Var,
        decl: Decl,
        existing: Binding,
        declared: TypeDesc,
        value: Value,
    ) -> tuple[TypeDesc, Value, Ty | None]:
        """Valida e ajusta a redeclaração de um global já existente.

        O binding é único por nome (o interpretador sobrescreve o valor), então o
        slot é reusado. Trocar a representação do slot não é possível depois que há
        código baixado; mudar o tipo do nome quebraria leituras já compiladas.
        """
        line = self._line(decl.span)
        if existing.desc.ty is ValueType.ANY:
            # Slot `Any` (variável anotada sem inicializador ou nome dinâmico).
            # Sem inicializador o valor é o nil do slot: qualquer leitura tipada
            # posterior é recusada em `_coerce`, e as dinâmicas já batem com o tree.
            if stmt.initializer is None:
                return declared, value, decl.ty
            new_lang = stmt.initializer.ty
            # Um nome cujas leituras são todas `Any` é dinâmico: qualquer valor
            # cabe no slot (o checker nunca o usa numa posição tipada). Sem isso,
            # `var a: Any = 1; var a: Any = "x"; var a: Any = 2.0` regrediria.
            dynamic = self._global_reads_all_any.get(decl.id, False)
            if not dynamic and existing.lang_ty != TY_ANY and existing.lang_ty != new_lang:
                raise BackendError(
                    f"Global '{decl.name}' was already declared as "
                    f"{self._lang_name(existing.lang_ty, existing.desc)}; redeclaring "
                    f"it as {self._lang_name(new_lang, declared)} is not supported by "
                    "the backend yet.",
                    line,
                    code=Code.BACKEND_UNSUPPORTED,
                )
            if declared.ty is not ValueType.ANY:
                # O valor entra boxeado no slot `Any`; a leitura dinâmica continua
                # valendo para código já baixado (lambda, método, função local).
                declared = existing.desc
                value = self._box_value(value, line)
            return declared, value, TY_ANY if dynamic else new_lang

        if not existing.desc.same_as(declared):
            new_lang = stmt.initializer.ty if stmt.initializer is not None else decl.ty
            raise BackendError(
                f"Global '{decl.name}' was already declared as "
                f"{self._lang_name(existing.lang_ty, existing.desc)}; redeclaring it "
                f"as {self._lang_name(new_lang, declared)} is not supported by the "
                "backend yet.",
                line,
                code=Code.BACKEND_UNSUPPORTED,
            )
        new_lang = stmt.initializer.ty if stmt.initializer is not None else decl.ty
        return declared, value, new_lang

    @staticmethod
    def _lang_name(ty: Ty | None, desc: TypeDesc) -> str:
        return display(ty) if ty is not None else desc_name(desc)

    def _variable(self, expr: Variable) -> Value:
        ref = expr.ref
        line = self._line(expr.span)
        if ref.storage in (Storage.GLOBAL, Storage.BUILTIN, Storage.UNRESOLVED) and (
            ref.decl is None or ref.name in self._enum_layouts
        ):
            if ref.name in self._enum_layouts:
                raise _unsupported("Enum object as value", line)
            if isinstance(expr.ty, (NativeModuleTy, NativeFnTy)):
                raise _unsupported(f"Native value '{ref.name}'", line)
            self._poison(
                expr.span,
                f"Undefined variable '{ref.name}'.",
                code=Code.UNDEFINED_VARIABLE,
            )
            return Value(ValueType.INT, llvm_ir.constant(_INT, 0), error=True)

        binding = self._lookup(ref, line)
        value = self._load_binding(binding)
        if value.generic is not None:
            return value
        if value.ty in (ValueType.FUNCTION, ValueType.CLASS) and not value.optional:
            # Só um slot obrigatório sem valor é "indefinido": num opcional o
            # ponteiro nulo é o próprio `nil`, valor legítimo.
            return self._guard_closure(
                value,
                ref.name,
                line,
                self._column(expr.span),
            )
        return value

    def _assign(self, expr: Assign) -> Value:
        value = self._expr(expr.value)
        ref = expr.ref
        line = self._line(expr.name_span)
        if ref.storage in (Storage.GLOBAL, Storage.BUILTIN, Storage.UNRESOLVED) and (
            ref.decl is None or ref.name in self._enum_layouts
        ):
            self._poison(
                expr.name_span,
                f"Undefined variable '{ref.name}'.",
                code=Code.UNDEFINED_VARIABLE,
            )
            return value

        binding = self._lookup(ref, line)
        if not binding.mutable:
            self._poison(
                expr.name_span,
                immutable_assignment_message(ref.name),
                code=Code.RUNTIME_IMMUTABLE,
            )
            return value
        value = self._coerce(value, binding.desc, line, source=expr.value)
        self._store_binding(binding, value)

        if value.uninitialized_any and not binding.uninitialized_any:
            if ref.storage is Storage.CAPTURE:
                # A captura é uma cópia do binding; escalar a flag aqui não alcança
                # a leitura no corpo que criou a closure, e o `nil` de um
                # global/topo (#512b) vazaria para uma leitura tipada fora dela.
                # Recusar é a lacuna declarada, não deixar o slot mentir.
                raise _unsupported(
                    "Assigning a possibly uninitialized value to a captured variable", line
                )
            # O valor veio de um slot fora da atribuição definitiva (global/topo,
            # #512b): o local passa a carregar a mesma possibilidade de nil. Só
            # escala, nunca limpa — o lowering é linear e um clear léxico seria
            # unsound (#412), porque a atribuição pode não dominar a leitura.
            binding = Binding(
                binding.storage,
                binding.ty,
                binding.sig,
                binding.optional,
                binding.cell,
                function=binding.function,
                class_name=binding.class_name,
                layout_key=binding.layout_key,
                generic=binding.generic,
                generic_node=binding.generic_node,
                interface_name=binding.interface_name,
                mutable=binding.mutable,
                lang_ty=binding.lang_ty,
                uninitialized_any=True,
            )
            self._replace_binding(ref, binding)

        if binding.function is not None:
            # O binding agora aponta para outra função: chamadas seguintes são
            # indiretas (o corpo pode ter mudado).
            replacement = Binding(
                binding.storage,
                value.ty,
                value.sig,
                value.optional,
                binding.cell,
                class_name=value.class_name,
                interface_name=value.interface_name,
                lang_ty=binding.lang_ty,
                uninitialized_any=binding.uninitialized_any,
            )
            self._replace_binding(ref, replacement)

        return value

    def _replace_binding(self, ref: Ref, binding: Binding) -> None:
        if ref.storage is Storage.CAPTURE:
            if ref.decl is None:
                return
            self._captures[ref.decl] = binding
            return
        if ref.storage is Storage.LOCAL:
            if ref.decl is None:
                return
            for scope in reversed(self._scopes):
                if ref.decl in scope:
                    scope[ref.decl] = binding
                    return
            return
        key = self._binding_key(ref)
        if key is not None:
            self._globals[key] = binding

    def _binding_key(self, ref: Ref) -> DeclId | SyntheticKey | None:
        if ref.decl is not None:
            return ref.decl
        if ref.storage in (Storage.GLOBAL, Storage.BUILTIN):
            return self._class_keys.get(ref.name)
        return None

    def _lookup(self, ref: Ref, line: int) -> Binding:
        if ref.storage is Storage.CAPTURE:
            if ref.decl is None:
                raise BackendError(f"Undefined variable '{ref.name}'.", line)
            binding = self._captures.get(ref.decl)
            if binding is None:
                layout = self._classes.get(self._method_class or "")
                if layout is not None and layout.local:
                    raise _unsupported("Captures in local class methods", line)
                raise BackendError(f"Undefined variable '{ref.name}'.", line)
            return binding

        if ref.storage is Storage.LOCAL:
            if ref.decl is None:
                raise BackendError(f"Undefined variable '{ref.name}'.", line)
            binding = self._lookup_decl(ref.decl)
            if binding is not None:
                return binding
            raise BackendError(f"Undefined variable '{ref.name}'.", line)

        key = self._binding_key(ref)
        if key is None:
            raise BackendError(f"Undefined variable '{ref.name}'.", line)
        binding = self._globals.get(key)
        if binding is None:
            raise BackendError(f"Undefined variable '{ref.name}'.", line)
        return binding
