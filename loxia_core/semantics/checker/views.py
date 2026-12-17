# SPDX-License-Identifier: MIT OR Apache-2.0
"""Alias/cast views, write effects and invalidation/provenance."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

from loxia_core.diagnostics.codes import Code
from loxia_core.execution.prelude import BUILTIN_NAMES
from loxia_core.frontend.destructuring import (
    DestructurePattern,
    NamePattern,
    first_token,
)
from loxia_core.frontend.expr import (
    As,
    Assign,
    Call,
    Conditional,
    Expr,
    Get,
    Grouping,
    Index,
    Lambda,
    ListLiteral,
    Logical,
    MapLiteral,
    Match,
    This,
    TupleLiteral,
    Variable,
)
from loxia_core.frontend.stmt import (
    Function,
)
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    ERROR,
    NIL,
    CastViewTy,
    ClassObjectTy,
    ClassTy,
    EnumObjectTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    NativeFnTy,
    NativeModuleTy,
    TupleTy,
    Ty,
    UnionTy,
    display,
)
from loxia_core.semantics.checker.contract import CheckerContract
from loxia_core.semantics.checker.model import (
    THIS_ROOT,
    DroppedRefinement,
    _EffectSummary,
    _HeapEffectFrame,
    _PatternSource,
    _ReturnProvenance,
)
from loxia_core.semantics.flow import (
    Invalidation,
    RefinementKey,
    RefinementState,
    write_affects,
)

_UNKNOWN_EFFECT = _EffectSummary(heap=True, containers=True)


class ViewsMixin(CheckerContract):
    """Alias/cast views, write effects and invalidation/provenance."""

    def _direct_function_callees(self, callee: Variable) -> list[Function] | None:
        """Funções top-level/nomeadas que o binding atual de `callee` referencia.

        Um local/top-level `val f = ...` que sombreia uma função homônima não é a
        função direta: devolve `None` para o chamador tratar como valor de função
        desconhecido (conservador).
        """
        name = callee.name.lexeme
        functions = self._functions_by_name.get(name)
        if not functions:
            return None
        site = self._key_of_expr(callee)
        if site is None:
            if name in self._predeclared_by_name:
                return functions
            return None
        token = self._declaration_token(site)
        direct = [fn for fn in functions if fn.name is token]
        return direct or None

    def _direct_class_init(self, callee: Variable) -> Function | None:
        name = callee.name.lexeme
        init = self._class_inits.get(name)
        if init is None:
            return None
        site = self._key_of_expr(callee)
        if site is not None:
            ty = self._declared_type(site)
            if not (isinstance(ty, ClassObjectTy) and ty.name == name):
                return None
        return init

    def _is_builtin_callee(self, callee: Variable) -> bool:
        name = callee.name.lexeme
        if name not in BUILTIN_NAMES:
            return False
        site = self._key_of_expr(callee)
        return site is None or site[0] == 0

    def _record_field_view(self, token: Token, ty: Ty, *, stale: bool) -> None:
        """Registra a view de um campo por declaração, valendo além do binding local."""
        existing = self._field_view_states.get(token)
        if existing is not None and existing.stale:
            return
        self._field_view_states[token] = CastViewTy(ty, stale=stale)

    def _field_view_state(self, obj: Ty | None, name: str) -> CastViewTy | None:
        if obj is None or obj in (ERROR, ANY):
            return None
        members = (
            [member for member in obj.members if member != NIL]
            if isinstance(obj, UnionTy)
            else [obj]
        )
        states: list[CastViewTy] = []
        for member in members:
            if not isinstance(member, ClassTy):
                continue
            field = self._find_field(member.name, name)
            if field is None:
                continue
            state = self._field_view_states.get(field.token)
            if state is not None:
                states.append(state)
        if not states:
            return None
        return next((state for state in states if state.stale), states[0])

    def _class_has_field_view(self, class_name: str) -> bool:
        name: str | None = class_name
        while name is not None:
            info = self._classes.get(name)
            if info is None:
                return False
            if any(field.token in self._field_view_states for field in info.fields.values()):
                return True
            name = info.superclass
        return False

    def _type_has_view_field(self, ty: Ty) -> bool:
        if isinstance(ty, ClassTy):
            return self._class_has_field_view(ty.name)
        if isinstance(ty, UnionTy):
            return any(self._type_has_view_field(member) for member in ty.members)
        return False

    def _stale_field_state_for_type(self, ty: Ty | None) -> CastViewTy | None:
        if ty is None or ty in (ERROR, ANY):
            return None
        members = (
            [member for member in ty.members if member != NIL] if isinstance(ty, UnionTy) else [ty]
        )
        for member in members:
            if not isinstance(member, ClassTy):
                continue
            name: str | None = member.name
            while name is not None:
                info = self._classes.get(name)
                if info is None:
                    break
                for field in info.fields.values():
                    state = self._field_view_states.get(field.token)
                    if state is not None and state.stale:
                        return state
                name = info.superclass
        return None

    def _arg_can_alias_view(self, arg: Expr, ty: Ty | None) -> bool:
        if self._is_view_expr(arg) or self._is_view_alias_expr(arg):
            return True
        if ty == ERROR:
            return False
        if ty == ANY:
            return True
        if self._is_alias_carrier_expr(arg):
            return True
        if self._expr_alias_keys(arg) & self._view_aliases:
            return True
        if ty is not None and self._type_has_view_field(ty):
            return True
        if ty is not None and self._type_may_carry_alias(ty):
            return True
        if isinstance(arg, (ListLiteral, MapLiteral, TupleLiteral)):
            return self._fresh_literal_reaches_view(arg)
        return False

    @staticmethod
    def _type_may_carry_alias(ty: Ty) -> bool:
        """O tipo pode esconder uma view/alias em `Any` ou callback?"""
        if ty == ANY:
            return True
        if isinstance(ty, (FnTy, GenericFnTy, NativeFnTy)):
            return True
        if isinstance(ty, TupleTy):
            return any(ViewsMixin._type_may_carry_alias(item) for item in ty.items)
        if isinstance(ty, UnionTy):
            return any(ViewsMixin._type_may_carry_alias(member) for member in ty.members)
        return False

    def _literal_element_reaches_view(self, expr: Expr) -> bool:
        if self._is_view_expr(expr) or self._is_alias_carrier_expr(expr):
            return True
        ty = self.types.get(expr)
        if ty == ERROR:
            return False
        if ty == ANY:
            return True
        if isinstance(ty, (ListTy, MapTy, FnTy, GenericFnTy, NativeFnTy)):
            return True
        if isinstance(ty, TupleTy):
            return (
                isinstance(expr, TupleLiteral) and self._fresh_literal_reaches_view(expr)
            ) or self._type_may_carry_alias(ty)
        if isinstance(ty, UnionTy):
            return any(
                member == ANY
                or (
                    member != ERROR
                    and isinstance(member, (ListTy, MapTy, FnTy, GenericFnTy, NativeFnTy))
                )
                or self._type_may_carry_alias(member)
                for member in ty.members
            )
        return False

    def _fresh_literal_reaches_view(self, arg: Expr) -> bool:
        while isinstance(arg, Grouping):
            arg = arg.expression
        if isinstance(arg, ListLiteral):
            return any(self._literal_element_reaches_view(element) for element in arg.elements)
        if isinstance(arg, TupleLiteral):
            return any(self._literal_element_reaches_view(element) for element in arg.elements)
        if isinstance(arg, MapLiteral):
            return any(
                self._literal_element_reaches_view(key) or self._literal_element_reaches_view(value)
                for key, value in arg.entries
            )
        return False

    def _call_return_provenance(self, expr: Call) -> _ReturnProvenance:
        callee = expr.callee
        if isinstance(callee, Variable):
            direct = self._direct_function_callees(callee)
            if direct:
                result = _ReturnProvenance()
                for fn in direct:
                    result = result.merge(self._return_provenance.get(fn, _ReturnProvenance()))
                return result
            if self._direct_class_init(callee) is not None:
                return _ReturnProvenance()
            if self._is_builtin_callee(callee):
                return _ReturnProvenance()
            return _ReturnProvenance(external=True)
        if isinstance(callee, Get):
            receiver_ty = self.types.get(callee.object)
            method = callee.name.lexeme
            if isinstance(receiver_ty, (ListTy, MapTy)):
                if method in ("push", "remove", "has", "keys"):
                    return _ReturnProvenance()
                if method in ("pop", "get", "values"):
                    return _ReturnProvenance(external=True)
                return _ReturnProvenance(external=True)
            if isinstance(receiver_ty, (ClassTy, InterfaceTy)):
                methods = self._dispatch_methods(receiver_ty, method)
                if methods:
                    result = _ReturnProvenance()
                    for fn in methods:
                        result = result.merge(self._return_provenance.get(fn, _ReturnProvenance()))
                    return result
            return _ReturnProvenance(external=True)
        return _ReturnProvenance(external=True)

    def _call_param_alias_keys(self, expr: Call, prov: _ReturnProvenance) -> set[RefinementKey]:
        keys: set[RefinementKey] = set()
        for index in prov.params:
            if index < len(expr.arguments):
                keys.update(self._expr_alias_keys(expr.arguments[index]))
        return keys

    def _call_param_carries_carrier(self, expr: Call, prov: _ReturnProvenance) -> bool:
        for index in prov.params:
            if index < len(expr.arguments):
                argument = expr.arguments[index]
                if (
                    self._is_view_expr(argument)
                    or self._is_view_alias_expr(argument)
                    or self._is_alias_carrier_expr(argument)
                    or bool(self._expr_alias_keys(argument) & self._view_aliases)
                ):
                    return True
        return False

    def _mark_call_result(self, expr: Call, result: Ty | None) -> None:
        if result is None or result == ERROR:
            return
        if isinstance(result, (ClassTy, InterfaceTy)):
            carries = any(
                self._arg_can_alias_view(arg, self.types.get(arg)) for arg in expr.arguments
            )
            if not carries and isinstance(expr.callee, Get):
                carries = self._is_alias_carrier_expr(expr.callee.object)
            if carries:
                self._alias_carrier_nodes.add(expr)
            return
        if not (
            self._is_mutable_container(result)
            or result == ANY
            or isinstance(result, (TupleTy, UnionTy))
        ):
            return
        prov = self._call_return_provenance(expr)
        keys = self._call_param_alias_keys(expr, prov)
        carries = self._call_param_carries_carrier(expr, prov)
        if result == ANY:
            if prov.view or prov.external or prov.params:
                self._alias_carrier_nodes.add(expr)
            return
        if not self._is_mutable_container(result):
            if prov.fresh:
                if self._return_provenance_may_alias(prov):
                    self._alias_carrier_nodes.add(expr)
                return
            if prov.view or carries or prov.external or prov.params or keys:
                if prov.view or carries:
                    self._cast_view_nodes.add(expr)
                    self._cast_view_aliases[expr] = keys
                self._alias_carrier_nodes.add(expr)
            return
        view_result = prov.view or carries
        if prov.fresh and not view_result:
            if self._return_provenance_may_alias(prov.element):
                self._alias_carrier_nodes.add(expr)
                if prov.element is not None and prov.element.view:
                    self._element_view_nodes.add(expr)
            return
        if view_result:
            self._cast_view_nodes.add(expr)
            self._cast_view_aliases[expr] = keys
        if view_result or prov.external or carries or bool(keys & self._view_aliases):
            self._alias_carrier_nodes.add(expr)

    def _return_provenance_may_alias(self, prov: _ReturnProvenance | None) -> bool:
        """A proveniência de retorno (inclusive aninhada) pode carregar view/alias?"""
        if prov is None:
            return False
        if prov.view or prov.params or prov.external:
            return True
        if self._return_provenance_may_alias(prov.element):
            return True
        if prov.children is not None:
            return any(self._return_provenance_may_alias(child) for child in prov.children)
        return False

    def _return_provenance_params(self, prov: _ReturnProvenance) -> set[int]:
        params = set(prov.params)
        if prov.element is not None:
            params.update(self._return_provenance_params(prov.element))
        if prov.children is not None:
            for child in prov.children:
                params.update(self._return_provenance_params(child))
        return params

    def _call_reaches_all_views(self, expr: Call) -> bool:
        """A chamada pode alcançar qualquer view viva (alias/closure/valor)?"""
        callee = expr.callee
        if isinstance(callee, Get):
            receiver_ty = self.types.get(callee.object)
            return not isinstance(receiver_ty, (ListTy, MapTy))
        if isinstance(callee, Variable):
            if self._is_builtin_callee(callee):
                return False
            direct = self._direct_function_callees(callee)
            init = self._direct_class_init(callee)
            if direct is None and init is None:
                return True
            if direct is not None and any(fn in self._nested_functions for fn in direct):
                return True
        else:
            return True
        if not expr.arguments:
            return True
        for arg in expr.arguments:
            if isinstance(arg, (TupleLiteral, ListLiteral, MapLiteral)):
                # Container novo não guarda alias de uma view existente, mas elementos
                # podem guardar um container concreto/view/callback.
                if self._fresh_literal_reaches_view(arg):
                    return True
                continue
            if self._arg_can_alias_view(arg, self.types.get(arg)):
                return True
        return False

    def _record_invalidation(self, entry: Invalidation) -> None:
        """Grava a invalidação em todos os `finally` em análise (ADR-0141)."""
        for journal in self._journals:
            journal.append(entry)

    def _drop(self, key: RefinementKey, reason: str, token: Token | None = None) -> None:
        """Derruba um refino guardando por que — a mensagem cita a proveniência."""
        ty = self._narrowings.pop(key, None)
        if ty is not None:
            self._dropped[key] = DroppedRefinement(reason, token, ty)

    def _invalidate(self, name: str, index: int, *, token: Token | None = None) -> None:
        """Atribuir à raiz invalida o caminho inteiro (`p`, `p.nome`, `p[0]`)."""
        self._record_invalidation(Invalidation("root", index=index, name=name))
        for key in list(self._narrowings):
            if key[0] == index and key[1] == name:
                self._drop(key, "assign", token)
        for key in [key for key in self._tuple_provenance if key[0] == index and key[1] == name]:
            del self._tuple_provenance[key]

    def _call_may_run_user_code(self, expr: Call) -> bool:
        """A chamada pode escrever estado observável pelo chamador?

        Nativas puras atuais, membros de módulos nativos e métodos de `List`/`Map` mantêm
        o comportamento anterior; para chamadas de usuário, consulta o resumo conservador
        `escreve_heap` (#519). Só alvos diretos já checados e provadamente puros preservam
        refinos; escritor, construtor, valor de função/lambda/callback/`Any`, dispatch com
        override ou função desconhecida/ainda não checada ainda invalidam.
        """
        callee = self.types.get(expr.callee)
        if isinstance(callee, NativeFnTy):
            return False
        if isinstance(expr.callee, Get):
            receiver = self.types.get(expr.callee.object)
            if isinstance(receiver, (ListTy, MapTy)):
                return False
        return self._call_writes_heap(expr, callee)

    def _effect_summary(self, fn: Function | Lambda) -> _EffectSummary:
        return self._effects.get(fn, _UNKNOWN_EFFECT)

    def _call_writes_containers(self, expr: Call) -> bool:
        """A chamada pode mutar um container (invalida views de cast)?

        Usa a projeção `containers` do mesmo resumo checado (#616).
        """
        callee = self.types.get(expr.callee)
        if isinstance(callee, NativeFnTy):
            return False
        node = expr.callee
        if isinstance(node, Variable):
            if self._is_builtin_callee(node):
                return False
            direct = self._direct_function_callees(node)
            if direct is not None:
                return any(self._effect_summary(fn).containers for fn in direct)
            init = self._direct_class_init(node)
            if init is not None:
                return self._effect_summary(init).containers
            return True
        if isinstance(node, Get):
            method = node.name.lexeme
            if method in ("push", "pop", "remove"):
                return True
            receiver = self.types.get(node.object)
            if isinstance(receiver, (ListTy, MapTy)):
                return False
            if isinstance(receiver, NativeModuleTy):
                return False
            if isinstance(receiver, EnumObjectTy):
                return False
            if isinstance(receiver, (ClassTy, InterfaceTy)):
                dispatched = self._dispatch_methods(receiver, method)
                concrete = [fn for fn in dispatched if not getattr(fn, "abstract", False)]
                if not concrete:
                    # Campo chamável/método não despachado: conservador (o nome do
                    # campo não herda pureza de outro método nem de `get`/`has`).
                    return True
                return any(self._effect_summary(fn).containers for fn in concrete)
            methods_by_name = self._methods_by_name.get(method)
            if methods_by_name:
                return any(self._effect_summary(fn).containers for fn in methods_by_name)
            return True
        return True

    def _call_writes_heap(self, expr: Call, callee: Ty | None = None) -> bool:
        """A chamada pode escrever estado observável (`escreve_heap`, #519)?

        O resumo é consultado só para alvos diretos de usuário já checados; alvo
        desconhecido, valor de função/lambda/callback, construtor, dispatch virtual
        com implementação ausente/escritora e função ainda não checada contam como
        escritores. Nativas puras atuais (`NativeFnTy`), membros de módulos nativos
        (`NativeModuleTy`, #617) e métodos não mutadores de `List`/`Map` continuam sem
        efeito; `push`/`pop`/`remove` são escritores.
        """
        if callee is None:
            callee = self.types.get(expr.callee)
        if isinstance(callee, NativeFnTy):
            return False
        node = expr.callee
        if isinstance(node, Variable):
            if self._is_builtin_callee(node):
                return False
            if self._direct_class_init(node) is not None:
                return True
            direct = self._direct_function_callees(node)
            if direct is None:
                return True
            return any(self._effect_summary(fn).heap for fn in direct)
        if isinstance(node, Get):
            receiver = self.types.get(node.object)
            method = node.name.lexeme
            if isinstance(receiver, (ListTy, MapTy)):
                return method in ("push", "pop", "remove")
            if isinstance(receiver, NativeModuleTy):
                return False
            if isinstance(receiver, EnumObjectTy):
                return False
            if isinstance(receiver, (ClassTy, InterfaceTy)):
                dispatched = self._dispatch_methods(receiver, method)
                concrete = [fn for fn in dispatched if not getattr(fn, "abstract", False)]
                if not concrete:
                    return True
                return any(self._effect_summary(fn).heap for fn in concrete)
            return True
        return True

    def _record_call_heap_effect(self, expr: Call, callee: Ty) -> None:
        """Acumula o efeito da chamada no corpo corrente, sem trabalho se já escreve."""
        if not self._heap_frames:
            return
        frame = self._heap_frames[-1]
        if not frame.writes and self._call_writes_heap(expr, callee):
            frame.writes = True
        if not frame.containers and self._call_writes_containers(expr):
            frame.containers = True

    def _mark_heap_effect(self) -> None:
        if self._heap_frames:
            self._heap_frames[-1].writes = True

    def _mark_container_effect(self) -> None:
        if self._heap_frames:
            self._heap_frames[-1].writes = True
            self._heap_frames[-1].containers = True

    def _push_heap_frame(
        self,
        function: Function | Lambda,
        *,
        scope_floor: int,
    ) -> _HeapEffectFrame:
        frame = _HeapEffectFrame(function, scope_floor)
        self._heap_frames.append(frame)
        return frame

    def _pop_heap_frame(self, frame: _HeapEffectFrame) -> None:
        if self._heap_frames and self._heap_frames[-1] is frame:
            self._heap_frames.pop()
        else:
            self._heap_frames.remove(frame)
        # O resumo só é publicado quando o corpo termina: durante a checagem o alvo
        # ainda é desconhecido (dependência para frente/recursiva ⇒ `true`).
        previous = self._effects.get(frame.function, _EffectSummary())
        self._effects[frame.function] = _EffectSummary(
            heap=previous.heap or frame.writes,
            containers=previous.containers or frame.containers,
        )

    def _invalidate_captured(self, *, token: Token | None = None) -> None:
        """Chamadas podem executar closures que mutam `var` capturado (P2).

        Refinos de campo/índice já caem em `_invalidate_members`; aqui só os de
        variável. Globo é identificado pelo nome (o resolver não resolve globais).
        """
        if not self._captured_mutables and not self._captured_globals:
            return
        self._record_invalidation(Invalidation("captured"))
        for key in [key for key in self._narrowings if self._is_captured_key(key)]:
            self._drop(key, "capture", token)

    def _is_captured_key(self, key: RefinementKey) -> bool:
        """O refino é de uma variável que uma closure pode reatribuir?"""
        if key[2]:
            return False
        index = key[0]
        if index == 0 and key[1] in self._captured_globals:
            return True
        token = self._declaration_token((index, key[1]))
        return token in self._captured_mutables

    def _invalidate_captured_state(self, state: RefinementState) -> None:
        """Aplica a invalidação de captura a um estado (usado no replay do `finally`)."""
        for key in list(state):
            if self._is_captured_key(key):
                del state[key]

    def _invalidate_shape(self, path: RefinementKey, *, token: Token | None = None) -> None:
        """Escrita num caminho derruba o que ela pode ter mudado (ADR-0141).

        Escrever em `p.x.n` não derruba o refino de tipo de `p.x` (a classe do objeto não
        muda) nem um caminho com outro campo no fim (`p.outro`), mas derruba `p.x.n`, os
        caminhos abaixo dele e o mesmo slot alcançado por outra raiz — `write_affects`
        explica a regra.
        """
        self._record_invalidation(Invalidation("shape", key=path))
        for key in list(self._narrowings):
            if write_affects(key, path):
                self._drop(key, "write", token)
        for key in [key for key in self._tuple_provenance if write_affects(key, path)]:
            del self._tuple_provenance[key]

    def _invalidate_members(self, *, reason: str = "call", token: Token | None = None) -> None:
        """Chamada que pode rodar código do usuário derruba todo refino de campo/índice.

        Sem aliasing não dá para saber o que ela mutou; refinos de variáveis continuam
        (ADR-0045, ADR-0141)."""
        self._record_invalidation(Invalidation("members"))
        for key in [key for key in self._narrowings if key[2]]:
            value = self._narrowings.get(key)
            if isinstance(value, CastViewTy):
                if not value.stale:
                    self._narrowings[key] = CastViewTy(value.base, stale=True)
                continue
            self._drop(key, reason, token)

    def _apply_invalidations(self, state: RefinementState, entries: list[Invalidation]) -> None:
        """Replay das invalidações de um `finally` sobre o estado de um salto."""
        for entry in entries:
            if entry.kind == "root":
                for key in [
                    candidate
                    for candidate in state
                    if candidate[0] == entry.index and candidate[1] == entry.name
                ]:
                    del state[key]
            elif entry.kind == "shape" and entry.key is not None:
                written = entry.key
                for key in [
                    candidate
                    for candidate in state
                    if candidate[2] and write_affects(candidate, written)
                ]:
                    del state[key]
            elif entry.kind == "members":
                for key in [candidate for candidate in state if candidate[2]]:
                    value = state[key]
                    if isinstance(value, CastViewTy):
                        if not value.stale:
                            state[key] = CastViewTy(value.base, stale=True)
                    else:
                        del state[key]
            elif entry.kind == "captured":
                self._invalidate_captured_state(state)
            elif entry.kind == "views":
                for key, value in list(state.items()):
                    if not isinstance(value, CastViewTy) or value.stale:
                        continue
                    if self._view_affected(value.base, entry.keep_ty):
                        state[key] = CastViewTy(value.base, stale=True)

    @staticmethod
    def _is_mutable_container(ty: Ty) -> bool:
        return isinstance(ty, (ListTy, MapTy))

    @staticmethod
    def _is_tracked_container(ty: Ty) -> bool:
        """Container mutável com promessa além de `Any` (leitura sensível a mutação)."""
        if isinstance(ty, ListTy):
            return ty.element != ANY
        if isinstance(ty, MapTy):
            return ty.key != ANY or ty.value != ANY
        return False

    @classmethod
    def _is_view_storage(cls, ty: Ty) -> bool:
        """O slot promete um container concreto, inclusive wrapper opcional/união?"""
        if cls._is_mutable_container(ty):
            return True
        if isinstance(ty, UnionTy):
            return any(cls._is_view_storage(member) for member in ty.members)
        return False

    @classmethod
    def _view_kinds(cls, ty: Ty) -> set[str]:
        kinds: set[str] = set()
        if isinstance(ty, ListTy) and cls._is_tracked_container(ty):
            kinds.add("list")
        elif isinstance(ty, MapTy) and cls._is_tracked_container(ty):
            kinds.add("map")
        elif isinstance(ty, UnionTy):
            for member in ty.members:
                kinds.update(cls._view_kinds(member))
        return kinds

    @classmethod
    def _is_view_binding_type(cls, ty: Ty) -> bool:
        """O binding pode guardar a view (container mutável direto ou opcional/união)."""
        return cls._is_mutable_container(ty) or cls._is_view_storage(ty)

    def _is_view_expr(self, expr: Expr) -> bool:
        """A expressão carrega a confiança provisória de um cast de `Any`?"""
        while isinstance(expr, Grouping):
            expr = expr.expression
        if isinstance(expr, As):
            return expr in self._cast_view_nodes
        if isinstance(expr, Index):
            return expr in self._cast_view_nodes
        if isinstance(expr, Call):
            return expr in self._cast_view_nodes
        if isinstance(expr, Variable):
            site = self._key_of_expr(expr)
            if site is None:
                return False
            value = self._narrowings.get((site[0], expr.name.lexeme, ()))
            return isinstance(value, CastViewTy) and not value.stale
        if isinstance(expr, Get):
            key = self._refinement_path(expr)
            if key is not None:
                value = self._narrowings.get(key)
                if isinstance(value, CastViewTy):
                    return not value.stale
            obj_ty = self.types.get(expr.object) or self._peek_type(expr.object)
            state = self._field_view_state(obj_ty, expr.name.lexeme)
            if state is not None:
                return not state.stale
            return False
        if isinstance(expr, Conditional):
            return self._is_view_expr(expr.then_branch) or self._is_view_expr(expr.else_branch)
        if isinstance(expr, Logical):
            return self._is_view_expr(expr.left) or self._is_view_expr(expr.right)
        if isinstance(expr, Match):
            return any(self._is_view_expr(arm.body) for arm in expr.arms)
        return False

    def _expr_alias_keys(self, expr: Expr) -> set[RefinementKey]:
        while isinstance(expr, Grouping):
            expr = expr.expression
        if isinstance(expr, Variable):
            site = self._key_of_expr(expr)
            if site is None:
                return set()
            key = (site[0], expr.name.lexeme, ())
            result = set(self._alias_sets.get(key, set()))
            declared = self._declared_type(site)
            if declared is not None and (self._is_mutable_container(declared) or declared == ANY):
                result.add(key)
            return result
        if isinstance(expr, As):
            if expr in self._cast_view_aliases:
                return set(self._cast_view_aliases[expr])
            return self._expr_alias_keys(expr.left)
        if isinstance(expr, Conditional):
            return self._expr_alias_keys(expr.then_branch) | self._expr_alias_keys(expr.else_branch)
        if isinstance(expr, Logical):
            return self._expr_alias_keys(expr.left) | self._expr_alias_keys(expr.right)
        if isinstance(expr, Match):
            matched: set[RefinementKey] = set()
            for arm in expr.arms:
                matched.update(self._expr_alias_keys(arm.body))
            return matched
        if isinstance(expr, Assign):
            return self._expr_alias_keys(expr.value)
        if isinstance(expr, ListLiteral):
            elements: set[RefinementKey] = set()
            for element in expr.elements:
                elements.update(self._expr_alias_keys(element))
            return elements
        if isinstance(expr, MapLiteral):
            entries: set[RefinementKey] = set()
            for key_expr, value_expr in expr.entries:
                entries.update(self._expr_alias_keys(key_expr))
                entries.update(self._expr_alias_keys(value_expr))
            return entries
        if isinstance(expr, TupleLiteral):
            items: set[RefinementKey] = set()
            for element in expr.elements:
                items.update(self._expr_alias_keys(element))
            return items
        if isinstance(expr, Call):
            prov = self._call_return_provenance(expr)
            keys = self._call_param_alias_keys(expr, prov)
            for index in self._return_provenance_params(prov):
                if index < len(expr.arguments):
                    keys.update(self._expr_alias_keys(expr.arguments[index]))
            return keys
        if isinstance(expr, Index):
            obj_ty = self.types.get(expr.object)
            if isinstance(obj_ty, TupleTy):
                source = self._tuple_source_for_expr(expr.object, obj_ty)
                if source is not None and source.children is not None:
                    literal = self._literal_int(expr.index)
                    if literal is not None and 0 <= literal < len(source.children):
                        return set(source.children[literal].aliases)
                    return set().union(*(child.aliases for child in source.children))
            if isinstance(obj_ty, (ListTy, MapTy)):
                return self._expr_alias_keys(expr.object)
            return set()
        return set()

    def _tuple_source_for_expr(self, expr: Expr, ty: Ty) -> _PatternSource | None:
        while isinstance(expr, Grouping):
            expr = expr.expression
        if isinstance(expr, Variable):
            site = self._key_of_expr(expr)
            if site is None:
                return None
            found_key = (site[0], expr.name.lexeme, ())
            stored = self._tuple_provenance.get(found_key)
            return self._refresh_source(found_key, stored, ty) if stored is not None else None
        if isinstance(expr, Get):
            get_key = self._refinement_path(expr)
            if get_key is None:
                return None
            stored = self._tuple_provenance.get(get_key)
            return self._refresh_source(get_key, stored, ty) if stored is not None else None
        shape = self._shape_ty(ty)
        if isinstance(expr, Call) and isinstance(shape, TupleTy):
            return self._expr_provenance(expr, ty)
        if isinstance(expr, Index) and isinstance(shape, TupleTy):
            return self._expr_provenance(expr, ty)
        if isinstance(expr, TupleLiteral) and isinstance(shape, TupleTy):
            return self._expr_provenance(expr, ty)
        return None

    def _mark_tuple_index_view(self, expr: Index, tuple_ty: TupleTy, result: Ty) -> None:
        if not self._is_mutable_container(result):
            return
        source = self._tuple_source_for_expr(expr.object, tuple_ty)
        if source is None or source.children is None:
            return
        literal = self._literal_int(expr.index)
        if literal is not None and 0 <= literal < len(source.children):
            selected: tuple[_PatternSource, ...] = (source.children[literal],)
        elif literal is None:
            selected = source.children
        else:
            return
        view = any(child.view for child in selected)
        aliases: set[RefinementKey] = set()
        for child in selected:
            aliases.update(child.aliases)
        if any(child.view and child.stale for child in selected):
            self._stale_view_error(expr.bracket, result)
        if view:
            self._cast_view_nodes.add(expr)
            self._cast_view_aliases[expr] = aliases
        if view or any(child.aliases for child in selected):
            self._alias_carrier_nodes.add(expr)

    @staticmethod
    def _shape_ty(ty: Ty | None) -> Ty | None:
        """Desembrulha `T?` (união com um único membro não-nil) para o container interno."""
        if isinstance(ty, UnionTy):
            members = [member for member in ty.members if member != NIL]
            if len(members) == 1:
                return ViewsMixin._shape_ty(members[0])
        return ty

    @staticmethod
    def _nested_view_key(key: RefinementKey, path: tuple[tuple[str, object], ...]) -> RefinementKey:
        return (key[0], key[1], key[2] + (("field", "@view"),) + path)

    def _walk_source_nodes(
        self,
        source: _PatternSource,
        ty: Ty | None,
        path: tuple[tuple[str, object], ...] = (),
    ) -> Iterator[tuple[tuple[tuple[str, object], ...], Ty | None, _PatternSource]]:
        shape = self._shape_ty(ty)
        yield path, shape, source
        child_types = shape.items if isinstance(shape, TupleTy) else None
        if source.children is not None:
            for index, child in enumerate(source.children):
                child_ty = (
                    child_types[index]
                    if child_types is not None and index < len(child_types)
                    else ANY
                )
                yield from self._walk_source_nodes(
                    child,
                    child_ty,
                    (*path, ("field", f"@tuple{index}")),
                )
        if source.element is not None:
            element_ty: Ty = ANY
            if isinstance(shape, ListTy):
                element_ty = shape.element
            elif isinstance(shape, MapTy):
                element_ty = shape.value
            yield from self._walk_source_nodes(
                source.element, element_ty, (*path, ("field", "@element"))
            )

    def _register_nested_views(
        self, key: RefinementKey, ty: Ty | None, source: _PatternSource
    ) -> None:
        """Materializa views escondidas em agregados frescos como chaves internas."""
        for path, node_ty, node in self._walk_source_nodes(source, ty):
            if not path or not node.view:
                continue
            base = node_ty if node_ty is not None and node_ty != ERROR else ANY
            self._narrowings[self._nested_view_key(key, path)] = CastViewTy(base, stale=node.stale)

    def _refresh_source(
        self, key: RefinementKey, source: _PatternSource, ty: Ty | None
    ) -> _PatternSource:
        root_state = self._narrowings.get(key)
        root_stale = source.stale or (isinstance(root_state, CastViewTy) and root_state.stale)
        return self._refresh_source_node(key, source, self._shape_ty(ty), (), stale=root_stale)

    def _refresh_source_node(
        self,
        key: RefinementKey,
        source: _PatternSource,
        shape: Ty | None,
        path: tuple[tuple[str, object], ...],
        *,
        stale: bool,
    ) -> _PatternSource:
        if path:
            hidden = self._narrowings.get(self._nested_view_key(key, path))
            if isinstance(hidden, CastViewTy) and hidden.stale:
                stale = True
        children: tuple[_PatternSource, ...] | None = None
        if source.children is not None:
            child_types = shape.items if isinstance(shape, TupleTy) else None
            children = tuple(
                self._refresh_source_node(
                    key,
                    child,
                    child_types[index]
                    if child_types is not None and index < len(child_types)
                    else None,
                    (*path, ("field", f"@tuple{index}")),
                    stale=False,
                )
                for index, child in enumerate(source.children)
            )
        element: _PatternSource | None = None
        if source.element is not None:
            element_ty: Ty | None = None
            if isinstance(shape, ListTy):
                element_ty = shape.element
            elif isinstance(shape, MapTy):
                element_ty = shape.value
            element = self._refresh_source_node(
                key,
                source.element,
                self._shape_ty(element_ty),
                (*path, ("field", "@element")),
                stale=False,
            )
        return _PatternSource(
            view=source.view,
            aliases=source.aliases,
            children=children,
            element=element,
            stale=source.stale or stale,
        )

    def _merge_sources(self, sources: tuple[_PatternSource, ...]) -> _PatternSource:
        if not sources:
            return _PatternSource(view=False)
        aliases: set[RefinementKey] = set()
        for source in sources:
            aliases.update(source.aliases)
        children: tuple[_PatternSource, ...] | None = None
        if all(source.children is not None for source in sources):
            lengths = {len(source.children or ()) for source in sources}
            if len(lengths) == 1:
                length = lengths.pop()
                children = tuple(
                    self._merge_sources(
                        tuple(source.children[index] for source in sources if source.children)
                    )
                    for index in range(length)
                )
        elements = tuple(source.element for source in sources if source.element is not None)
        return _PatternSource(
            view=any(source.view for source in sources),
            aliases=frozenset(aliases),
            children=children,
            element=self._merge_sources(elements) if elements else None,
            stale=any(source.stale for source in sources),
        )

    def _return_source(
        self,
        expr: Call,
        prov: _ReturnProvenance | None,
        ty: Ty | None,
        *,
        aliases: frozenset[RefinementKey] = frozenset(),
    ) -> _PatternSource:
        if prov is None:
            return _PatternSource(view=False, aliases=aliases)
        merged_aliases = set(aliases)
        for index in prov.params:
            if index < len(expr.arguments):
                merged_aliases.update(self._expr_alias_keys(expr.arguments[index]))
        shape = self._shape_ty(ty)
        children: tuple[_PatternSource, ...] | None = None
        if prov.children is not None:
            child_types = shape.items if isinstance(shape, TupleTy) else None
            children = tuple(
                self._return_source(
                    expr,
                    child,
                    child_types[index]
                    if child_types is not None and index < len(child_types)
                    else None,
                )
                for index, child in enumerate(prov.children)
            )
        element: _PatternSource | None = None
        if prov.element is not None:
            element_ty: Ty | None = None
            if isinstance(shape, ListTy):
                element_ty = shape.element
            elif isinstance(shape, MapTy):
                element_ty = shape.value
            element = self._return_source(expr, prov.element, element_ty)
        return _PatternSource(
            view=prov.view,
            aliases=frozenset(merged_aliases),
            children=children,
            element=element,
        )

    def _expr_provenance(self, expr: Expr, ty: Ty | None) -> _PatternSource:
        while isinstance(expr, Grouping):
            expr = expr.expression
        if isinstance(expr, Variable):
            site = self._key_of_expr(expr)
            if site is not None:
                found_key = (site[0], expr.name.lexeme, ())
                stored = self._tuple_provenance.get(found_key)
                if stored is not None:
                    return self._refresh_source(found_key, stored, ty)
        if isinstance(expr, Get):
            get_key = self._refinement_path(expr)
            if get_key is not None:
                stored = self._tuple_provenance.get(get_key)
                if stored is not None:
                    return self._refresh_source(get_key, stored, ty)
        aliases = frozenset(self._expr_alias_keys(expr))
        shape = self._shape_ty(ty)
        view = shape is not None and self._is_mutable_container(shape) and self._is_view_expr(expr)
        if isinstance(expr, TupleLiteral) and isinstance(shape, TupleTy):
            children = tuple(
                self._expr_provenance(element, item)
                for element, item in zip(expr.elements, shape.items, strict=False)
            )
            return _PatternSource(view=False, aliases=aliases, children=children)
        if isinstance(expr, ListLiteral) and isinstance(shape, ListTy):
            elements = tuple(
                self._expr_provenance(element, shape.element) for element in expr.elements
            )
            return _PatternSource(
                view=False,
                aliases=aliases,
                element=self._merge_sources(elements) if elements else None,
            )
        if isinstance(expr, MapLiteral) and isinstance(shape, MapTy):
            values = tuple(
                self._expr_provenance(value, shape.value) for _key, value in expr.entries
            )
            return _PatternSource(
                view=False,
                aliases=aliases,
                element=self._merge_sources(values) if values else None,
            )
        if isinstance(expr, Call):
            prov = self._call_return_provenance(expr)
            if isinstance(shape, TupleTy) and prov.children is not None:
                return replace(self._return_source(expr, prov, ty), aliases=aliases)
            if isinstance(shape, (ListTy, MapTy)) and prov.fresh and prov.element is not None:
                return replace(self._return_source(expr, prov, ty), aliases=aliases)
        if isinstance(expr, Index) and isinstance(shape, TupleTy):
            obj_ty = self.types.get(expr.object)
            source = (
                self._tuple_source_for_expr(expr.object, obj_ty) if obj_ty is not None else None
            )
            literal = self._literal_int(expr.index)
            if (
                source is not None
                and source.children is not None
                and literal is not None
                and 0 <= literal < len(source.children)
            ):
                child = source.children[literal]
                return _PatternSource(
                    view=False,
                    aliases=child.aliases,
                    children=child.children,
                    element=child.element,
                    stale=child.stale,
                )
            return _PatternSource(view=False, aliases=aliases)
        return _PatternSource(view=view, aliases=aliases)

    def _destructure_provenance(
        self,
        pattern: DestructurePattern,
        ty: Ty,
        source: _PatternSource | None,
    ) -> dict[str, _PatternSource]:
        if isinstance(pattern, NamePattern):
            return {pattern.name.lexeme: source} if source is not None else {}
        token = first_token(pattern)
        items = self._destructure_items(ty, token)
        if items is None or len(items) != len(pattern.elements):
            return {}
        children = source.children if source is not None else None
        result: dict[str, _PatternSource] = {}
        for index, (element, item) in enumerate(zip(pattern.elements, items, strict=True)):
            child = children[index] if children is not None and index < len(children) else None
            result.update(self._destructure_provenance(element, item, child))
        return result

    def _bind_provenance(self, key: RefinementKey, ty: Ty, source: _PatternSource) -> None:
        if source.view and self._is_mutable_container(ty):
            self._narrowings[key] = CastViewTy(ty, stale=source.stale)
        if source.aliases:
            self._alias_sets[key] = set(source.aliases)
            self._alias_carrier_keys.add(key)
            if source.view:
                self._view_aliases.update(source.aliases)
        if source.children is not None or source.element is not None:
            self._tuple_provenance[key] = source
        self._register_nested_views(key, ty, source)

    def _record_alias_set(self, key: RefinementKey, expr: Expr, *, is_view: bool) -> None:
        aliases = self._expr_alias_keys(expr)
        if aliases:
            self._alias_sets[key] = aliases
            if is_view:
                self._view_aliases.update(aliases)
        else:
            self._alias_sets.pop(key, None)

    def _is_view_alias_expr(self, expr: Expr) -> bool:
        while isinstance(expr, Grouping):
            expr = expr.expression
        if not isinstance(expr, Variable):
            return False
        site = self._key_of_expr(expr)
        if site is None:
            return False
        return (site[0], expr.name.lexeme, ()) in self._view_aliases

    def _is_alias_carrier_expr(self, expr: Expr) -> bool:
        while isinstance(expr, Grouping):
            expr = expr.expression
        if self._is_view_expr(expr):
            return True
        if isinstance(expr, Variable):
            site = self._key_of_expr(expr)
            if site is None:
                return False
            found_key = (site[0], expr.name.lexeme, ())
            return (
                found_key in self._view_aliases
                or found_key in self._alias_carrier_keys
                or bool(self._alias_sets.get(found_key))
            )
        if isinstance(expr, Get):
            if self._is_alias_carrier_expr(expr.object):
                return True
            path_key = self._refinement_path(expr)
            return path_key is not None and path_key in self._alias_carrier_keys
        if isinstance(expr, This):
            return (THIS_ROOT, "this", ()) in self._alias_carrier_keys
        if isinstance(expr, Call):
            return expr in self._alias_carrier_nodes or expr in self._cast_view_nodes
        if isinstance(expr, Index):
            return expr in self._alias_carrier_nodes or expr in self._cast_view_nodes
        if isinstance(expr, Conditional):
            return self._is_alias_carrier_expr(expr.then_branch) or self._is_alias_carrier_expr(
                expr.else_branch
            )
        if isinstance(expr, Logical):
            return self._is_alias_carrier_expr(expr.left) or self._is_alias_carrier_expr(expr.right)
        if isinstance(expr, Match):
            return any(self._is_alias_carrier_expr(arm.body) for arm in expr.arms)
        return False

    def _mark_alias_carrier_binding(self, key: RefinementKey, ty: Ty, expr: Expr) -> None:
        if ty == ANY:
            self._alias_carrier_keys.add(key)
            return
        if (
            self._is_mutable_container(ty)
            or isinstance(ty, (ClassTy, InterfaceTy, TupleTy, UnionTy))
        ) and (self._is_alias_carrier_expr(expr) or bool(self._expr_alias_keys(expr))):
            self._alias_carrier_keys.add(key)

    def _mark_view_binding(self, key: RefinementKey, ty: Ty) -> None:
        if self._is_view_binding_type(ty):
            self._narrowings[key] = CastViewTy(ty)

    def _view_affected(self, base: Ty, keep_ty: Ty | None) -> bool:
        """Uma escrita no tipo `keep_ty` pode invalidar uma view de `base`?"""
        if isinstance(base, UnionTy):
            return any(self._view_affected(member, keep_ty) for member in base.members)
        if not self._is_tracked_container(base):
            return False
        if keep_ty is None or keep_ty == base:
            return keep_ty != base
        if isinstance(keep_ty, ListTy):
            return isinstance(base, ListTy)
        if isinstance(keep_ty, MapTy):
            return isinstance(base, MapTy)
        return True

    def _stale_views(
        self,
        *,
        keep_ty: Ty | None = None,
        token: Token | None = None,
    ) -> None:
        """Invalida a confiança de casts de `Any` após uma escrita que pode dar alias.

        Views do mesmo tipo do receptor sobrevivem: a escrita é checada contra esse tipo
        (container é invariante), então a promessa do mesmo container continua valendo.
        O resto vira `stale` e a primeira leitura reporta `E3025` pedindo um novo cast.
        """
        self._record_invalidation(Invalidation("views", keep_ty=keep_ty))
        for key, value in list(self._narrowings.items()):
            if not isinstance(value, CastViewTy) or value.stale:
                continue
            if self._view_affected(value.base, keep_ty):
                self._narrowings[key] = CastViewTy(value.base, stale=True)
        for token, field_state in list(self._field_view_states.items()):
            if field_state.stale:
                continue
            if self._view_affected(field_state.base, keep_ty):
                self._field_view_states[token] = CastViewTy(field_state.base, stale=True)

    def _stale_call_views(self, expr: Call, *, all_views: bool) -> None:
        """Invalida views que uma chamada de usuário que escreve pode alcançar.

        Argumentos passados como view (e variáveis globais/capturadas) podem ser
        mutados pelo corpo chamado; uma view local que não escapou não é tocada. Em
        chamadas de método sobre objeto, o receptor é tratado conservadoramente como
        alcance de todas as views.
        """
        kinds: set[str] = set()
        if all_views:
            kinds = {"list", "map"}
        else:
            for arg in expr.arguments:
                if not self._is_view_expr(arg):
                    continue
                arg_ty = self.types.get(arg)
                if isinstance(arg_ty, ListTy):
                    kinds.add("list")
                elif isinstance(arg_ty, MapTy):
                    kinds.add("map")
                else:
                    kinds = {"list", "map"}
            for key, value in self._narrowings.items():
                if not isinstance(value, CastViewTy) or value.stale:
                    continue
                if key[0] == 0 or self._is_captured_key(key):
                    kinds.update(self._view_kinds(value.base))
        self._record_invalidation(Invalidation("views"))
        for key, value in list(self._narrowings.items()):
            if not isinstance(value, CastViewTy) or value.stale:
                continue
            view_kinds = self._view_kinds(value.base)
            if not view_kinds:
                continue
            reachable = bool(view_kinds & kinds) or key[0] == 0 or self._is_captured_key(key)
            if reachable:
                self._narrowings[key] = CastViewTy(value.base, stale=True)
        for token, field_state in list(self._field_view_states.items()):
            if field_state.stale:
                continue
            if self._view_kinds(field_state.base) & kinds:
                self._field_view_states[token] = CastViewTy(field_state.base, stale=True)

    def _view_mutation_error(self, token: Token, ty: Ty) -> None:
        self._error(
            token,
            f"Can't mutate a container obtained by casting from `Any` to {display(ty)}; "
            "copy it into a fresh container first.",
            code=Code.ANY_ACCESS,
            lowerable=False,
        )

    def _stale_view_error(self, token: Token, ty: Ty) -> None:
        self._error(
            token,
            f"The cast from `Any` to {display(ty)} is stale after a mutation; "
            "cast again with `as` before using it.",
            code=Code.ANY_ACCESS,
            lowerable=False,
        )

    def _store_binding_source(
        self, key: RefinementKey, ty: Ty | None, source: _PatternSource
    ) -> None:
        """Guarda a proveniência aninhada do binding e suas views internas."""
        if source.children is not None or source.element is not None:
            self._tuple_provenance[key] = source
        self._register_nested_views(key, ty, source)

    def _after_call_effects(self, expr: Call, token: Token, result: Ty | None = None) -> None:
        """Efeitos de escrita observáveis após uma chamada (invalidação de flow)."""
        self._mark_call_result(expr, result)
        callee = expr.callee
        callee_ty = self.types.get(callee)
        skip_field_check = (
            isinstance(callee, Variable) and self._is_builtin_callee(callee)
        ) or isinstance(callee_ty, (NativeFnTy, NativeModuleTy))
        if isinstance(callee, Get) and isinstance(self.types.get(callee.object), (ListTy, MapTy)):
            skip_field_check = True
        if not skip_field_check:
            stale_field = (
                self._stale_field_state_for_type(self.types.get(callee.object))
                if isinstance(callee, Get)
                else None
            )
            if stale_field is None:
                for argument in expr.arguments:
                    stale_field = self._stale_field_state_for_type(self.types.get(argument))
                    if stale_field is not None:
                        break
            if stale_field is not None:
                self._stale_view_error(token, stale_field.base)
        if isinstance(callee, Get):
            receiver = callee.object
            receiver_ty = self.types.get(receiver)
            method = callee.name.lexeme
            mutates = (isinstance(receiver_ty, ListTy) and method in ("push", "pop")) or (
                isinstance(receiver_ty, MapTy) and method == "remove"
            )
            if mutates:
                assert receiver_ty is not None
                if self._is_view_expr(receiver):
                    self._view_mutation_error(callee.name, receiver_ty)
                else:
                    self._stale_views(keep_ty=receiver_ty, token=token)
                return
        if self._call_may_run_user_code(expr):
            self._invalidate_members(reason="call", token=token)
            self._invalidate_captured(token=token)
            if self._call_writes_containers(expr):
                self._stale_call_views(expr, all_views=self._call_reaches_all_views(expr))

    def _apply_refinements(self, refinements: dict[RefinementKey, Ty]) -> None:
        for key, refined in refinements.items():
            previous = self._narrowings.get(key)
            if isinstance(previous, CastViewTy) and self._is_view_binding_type(refined):
                self._narrowings[key] = CastViewTy(refined, stale=previous.stale)
            else:
                self._narrowings[key] = refined
            self._dropped.pop(key, None)

    def _stale_alias_view(self, key: RefinementKey, current: Ty) -> CastViewTy | None:
        """Leitura de um alias/opcional de view já invalidada (ADR-0179)."""
        if not self._is_promise_type(current):
            return None
        aliases = self._alias_sets.get(key)
        if not aliases:
            return None
        for view_key, value in self._narrowings.items():
            if not isinstance(value, CastViewTy) or not value.stale:
                continue
            if view_key in aliases or bool(self._alias_sets.get(view_key, set()) & aliases):
                return value
        return None
