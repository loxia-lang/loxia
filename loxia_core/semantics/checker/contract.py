# SPDX-License-Identifier: MIT OR Apache-2.0
"""Typing contract shared by the checker judgment mixins."""

from __future__ import annotations

from abc import ABC, abstractmethod

from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import (
    Fix,
    Span,
)
from loxia_core.frontend.destructuring import (
    DestructurePattern,
)
from loxia_core.frontend.expr import (
    Assign,
    Call,
    Expr,
    Index,
    IndexSet,
    Lambda,
    Match,
    Pattern,
    Variable,
)
from loxia_core.frontend.expr import Visitor as ExprVisitor
from loxia_core.frontend.source_index import SourceIndex
from loxia_core.frontend.stmt import (
    Class,
    EnumDecl,
    Field,
    Function,
    Param,
    Stmt,
)
from loxia_core.frontend.stmt import Visitor as StmtVisitor
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    CastViewTy,
    ClassObjectTy,
    ClassTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    LiteralSetTy,
    MapTy,
    NativeFnTy,
    TupleTy,
    Ty,
    TyVar,
)
from loxia_core.semantics.check_artifacts import CheckArtifacts
from loxia_core.semantics.check_mode import CheckMode
from loxia_core.semantics.check_result import (
    CheckDiagnostic,
    CheckDiagnosticPolicy,
    CheckResult,
)
from loxia_core.semantics.checker.model import (
    DroppedRefinement,
    GenericFnInstance,
    _EffectSummary,
    _HeapEffectFrame,
    _PatternSource,
    _ReturnProvenance,
)
from loxia_core.semantics.decl_table import (
    ClassInfo,
    DeclTable,
    EnumInfo,
    FieldBinding,
    FunctionSignature,
    InterfaceInfo,
)
from loxia_core.semantics.flow import (
    Invalidation,
    LoopContext,
    RefinementKey,
    RefinementState,
)
from loxia_core.semantics.scope_environment import (
    ScopeEnvironment,
    ScopeKey,
)
from loxia_core.semantics.type_instrumentation import (
    TypeInstrumentation,
)
from loxia_core.semantics.type_ops import TypeOps


class CheckerContract(ExprVisitor[Ty], StmtVisitor[None], ABC):
    """Shared state and cross-module operations of the checker kernel."""

    _alias_carrier_keys: set[RefinementKey]
    _alias_carrier_nodes: set[Expr]
    _alias_resolved: dict[str, Ty]
    _alias_resolving: set[str]
    _alias_sets: dict[RefinementKey, set[RefinementKey]]
    _alias_targets: dict[str, Ty]
    _alias_tokens: dict[str, Token]
    _all_functions: list[Function]
    _captured_globals: set[str]
    _captured_mutables: set[Token]
    _cast_view_aliases: dict[Expr, set[RefinementKey]]
    _cast_view_nodes: set[Expr]
    _class_implements: dict[str, tuple[str, ...]]
    _class_inits: dict[str, Function]
    _class_supers: dict[str, str | None]
    _current_class: ClassInfo | None
    _current_function: Function | None
    _current_function_params: tuple[Token, ...]
    _current_interface: InterfaceInfo | None
    _current_return: Ty | None
    _decls: DeclTable
    _deferred_body: tuple[str, str | None] | None
    _diagnostic_keys: dict[tuple[Code, Span | None], int]
    _diagnostics: list[CheckDiagnostic]
    _dropped: dict[RefinementKey, DroppedRefinement]
    _element_view_nodes: set[Expr]
    _entry_file: str | None
    _enum_variants: set[str]
    _error_count: int
    _except_depth: int
    _field_view_states: dict[Token, CastViewTy]
    _function_depth: int
    _functions_by_name: dict[str, list[Function]]
    _generic_bindings: dict[TyVar, Ty] | None
    _generic_context: list[tuple[str, tuple[TyVar, ...]]]
    _generic_origins: dict[TyVar, int] | None
    _had_error: bool
    _effects: dict[Function | Lambda, _EffectSummary]
    _heap_frames: list[_HeapEffectFrame]
    _in_initializer: bool
    _instrumentation: TypeInstrumentation | None
    _journals: list[list[Invalidation]]
    _loops: list[LoopContext]
    _methods_by_class: dict[tuple[str, str], list[Function]]
    _methods_by_name: dict[str, list[Function]]
    _mode: CheckMode
    _module_globals: dict[str, Token]
    _narrowings: RefinementState
    _native_modules: dict[str, dict[str, Ty]]
    _nested_functions: set[Function]
    _next_type_var_id: int
    _policy: CheckDiagnosticPolicy
    _predeclared_by_name: dict[str, FunctionSignature]
    _predeclaring: bool
    _return_collector: list[Ty] | None
    _return_provenance: dict[Function, _ReturnProvenance]
    _scope_environment: ScopeEnvironment
    _signatures: dict[Function, FunctionSignature]
    _source_file: str
    _source_index: SourceIndex | None
    _top_level_value_names: set[str]
    _tuple_provenance: dict[RefinementKey, _PatternSource]
    _type_param_witnesses: dict[Function | Class | EnumDecl, tuple[TyVar, ...]]
    _type_param_scopes: list[dict[str, TyVar]]
    _types: TypeOps
    _view_aliases: set[RefinementKey]
    entry: Function | None
    function_types: dict[Function | Lambda, FnTy]
    generic_class_sites: dict[Call, ClassTy]
    generic_classes: set[ClassTy]
    generic_fn_instances: dict[Call, GenericFnInstance]
    storage_types: dict[Expr, Ty]
    types: dict[Expr, Ty]

    @abstractmethod
    def concrete_class_types(self) -> tuple[ClassTy, ...]: ...

    @property
    @abstractmethod
    def global_scope(self) -> dict[str, Ty]: ...

    @abstractmethod
    def artifacts(self) -> CheckArtifacts: ...

    @property
    @abstractmethod
    def alias_targets(self) -> dict[str, Ty]: ...

    @property
    @abstractmethod
    def alias_resolved(self) -> dict[str, Ty]: ...

    @property
    @abstractmethod
    def _classes(self) -> dict[str, ClassInfo]: ...

    @property
    @abstractmethod
    def _enums(self) -> dict[str, EnumInfo]: ...

    @property
    @abstractmethod
    def _interfaces(self) -> dict[str, InterfaceInfo]: ...

    @abstractmethod
    def check(self, statements: list[Stmt]) -> CheckResult: ...

    @abstractmethod
    def _define_builtins(self) -> None: ...

    @abstractmethod
    def _function_value_type(self, name: str, signature: FunctionSignature) -> Ty: ...

    @abstractmethod
    def _fresh_type_var(self, name: str, bounds: tuple[str, ...] = ()) -> TyVar: ...

    @abstractmethod
    def _declare_type_params(
        self, tokens: list[Token], bounds: list[tuple[Token, ...]] | None = None
    ) -> tuple[tuple[TyVar, ...], tuple[str, ...]]: ...

    @abstractmethod
    def _push_type_params(self, names: tuple[str, ...], variables: tuple[TyVar, ...]) -> None: ...

    @abstractmethod
    def _pop_type_params(self) -> None: ...

    @abstractmethod
    def _lookup_type_param(self, name: str) -> TyVar | None: ...

    @abstractmethod
    def _predeclare_classes(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _predeclare_interfaces(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _predeclare_enums(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _predeclare_aliases(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _resolve_alias(self, name: str, token: Token) -> Ty: ...

    @abstractmethod
    def type_aliases(self) -> dict[str, Ty]: ...

    @abstractmethod
    def _predeclare_functions(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _collect_program_metadata(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _compute_return_provenance(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _is_ancestor(self, ancestor: str, name: str) -> bool: ...

    @abstractmethod
    def _implemented_interfaces(self, class_name: str) -> set[str]: ...

    @abstractmethod
    def _dispatch_methods(
        self, receiver_ty: ClassTy | InterfaceTy, method: str
    ) -> list[Function]: ...

    @abstractmethod
    def _direct_function_callees(self, callee: Variable) -> list[Function] | None: ...

    @abstractmethod
    def _direct_class_init(self, callee: Variable) -> Function | None: ...

    @abstractmethod
    def _is_builtin_callee(self, callee: Variable) -> bool: ...

    @abstractmethod
    def _arg_can_alias_view(self, arg: Expr, ty: Ty | None) -> bool: ...

    @abstractmethod
    def _record_field_view(self, token: Token, ty: Ty, *, stale: bool) -> None: ...

    @abstractmethod
    def _field_view_state(self, obj: Ty | None, name: str) -> CastViewTy | None: ...

    @staticmethod
    @abstractmethod
    def _type_may_carry_alias(ty: Ty) -> bool: ...

    @abstractmethod
    def _literal_element_reaches_view(self, expr: Expr) -> bool: ...

    @abstractmethod
    def _fresh_literal_reaches_view(self, arg: Expr) -> bool: ...

    @abstractmethod
    def _call_return_provenance(self, expr: Call) -> _ReturnProvenance: ...

    @abstractmethod
    def _call_param_alias_keys(self, expr: Call, prov: _ReturnProvenance) -> set[RefinementKey]: ...

    @abstractmethod
    def _call_param_carries_carrier(self, expr: Call, prov: _ReturnProvenance) -> bool: ...

    @abstractmethod
    def _mark_call_result(self, expr: Call, result: Ty | None) -> None: ...

    @abstractmethod
    def _return_provenance_may_alias(self, prov: _ReturnProvenance | None) -> bool: ...

    @abstractmethod
    def _return_provenance_params(self, prov: _ReturnProvenance) -> set[int]: ...

    @abstractmethod
    def _call_reaches_all_views(self, expr: Call) -> bool: ...

    @abstractmethod
    def _check_duplicate_declarations(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _detect_entry(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _begin_scope(self, anchor: object) -> None: ...

    @abstractmethod
    def _end_scope(self) -> None: ...

    @abstractmethod
    def _define(self, name: Token, ty: Ty) -> None: ...

    @abstractmethod
    def _set_global_default(self, name: str, ty: Ty) -> None: ...

    @abstractmethod
    def _in_local_scope(self) -> bool: ...

    @abstractmethod
    def _current_scope_depth(self) -> int: ...

    @abstractmethod
    def _key_of_expr(self, expr: Expr) -> ScopeKey | None: ...

    @abstractmethod
    def _key_of_token(self, token: Token) -> ScopeKey | None: ...

    @abstractmethod
    def _declared_type(self, key: ScopeKey) -> Ty | None: ...

    @abstractmethod
    def _declaration_token(self, key: ScopeKey) -> Token | None: ...

    @abstractmethod
    def _scope_depth(self, key: ScopeKey) -> int: ...

    @abstractmethod
    def _is_scope_active(self, scope_id: int) -> bool: ...

    @abstractmethod
    def _suggest(self, name: str) -> str | None: ...

    @abstractmethod
    def _undefined_help(self, name: str) -> str | None: ...

    @abstractmethod
    def _undefined_fixes(self, token: Token) -> tuple[Fix, ...]: ...

    @abstractmethod
    def _later_global_in_deferred_body(self, name: Token) -> bool: ...

    @abstractmethod
    def _lookup(self, expr: Expr) -> Ty: ...

    @abstractmethod
    def _lookup_declared(self, expr: Assign) -> Ty: ...

    @abstractmethod
    def _record_invalidation(self, entry: Invalidation) -> None: ...

    @abstractmethod
    def _drop(self, key: RefinementKey, reason: str, token: Token | None = None) -> None: ...

    @abstractmethod
    def _invalidate(self, name: str, index: int, *, token: Token | None = None) -> None: ...

    @abstractmethod
    def _call_may_run_user_code(self, expr: Call) -> bool: ...

    @abstractmethod
    def _call_writes_heap(self, expr: Call, callee: Ty | None = None) -> bool: ...

    @abstractmethod
    def _call_writes_containers(self, expr: Call) -> bool: ...

    @abstractmethod
    def _record_call_heap_effect(self, expr: Call, callee: Ty) -> None: ...

    @abstractmethod
    def _mark_heap_effect(self) -> None: ...

    @abstractmethod
    def _mark_container_effect(self) -> None: ...

    @abstractmethod
    def _push_heap_frame(
        self, function: Function | Lambda, *, scope_floor: int
    ) -> _HeapEffectFrame: ...

    @abstractmethod
    def _pop_heap_frame(self, frame: _HeapEffectFrame) -> None: ...

    @abstractmethod
    def _invalidate_captured(self, *, token: Token | None = None) -> None: ...

    @abstractmethod
    def _is_captured_key(self, key: RefinementKey) -> bool: ...

    @abstractmethod
    def _invalidate_captured_state(self, state: RefinementState) -> None: ...

    @abstractmethod
    def _invalidate_shape(self, path: RefinementKey, *, token: Token | None = None) -> None: ...

    @abstractmethod
    def _invalidate_members(self, *, reason: str = "call", token: Token | None = None) -> None: ...

    @abstractmethod
    def _apply_invalidations(self, state: RefinementState, entries: list[Invalidation]) -> None: ...

    @staticmethod
    @abstractmethod
    def _is_mutable_container(ty: Ty) -> bool: ...

    @staticmethod
    @abstractmethod
    def _is_tracked_container(ty: Ty) -> bool: ...

    @classmethod
    @abstractmethod
    def _is_view_storage(cls, ty: Ty) -> bool: ...

    @classmethod
    @abstractmethod
    def _view_kinds(cls, ty: Ty) -> set[str]: ...

    @classmethod
    @abstractmethod
    def _is_view_binding_type(cls, ty: Ty) -> bool: ...

    @abstractmethod
    def _is_view_expr(self, expr: Expr) -> bool: ...

    @abstractmethod
    def _expr_alias_keys(self, expr: Expr) -> set[RefinementKey]: ...

    @abstractmethod
    def _tuple_source_for_expr(self, expr: Expr, ty: Ty) -> _PatternSource | None: ...

    @abstractmethod
    def _mark_tuple_index_view(self, expr: Index, tuple_ty: TupleTy, result: Ty) -> None: ...

    @abstractmethod
    def _expr_provenance(self, expr: Expr, ty: Ty | None) -> _PatternSource: ...

    @abstractmethod
    def _destructure_provenance(
        self, pattern: DestructurePattern, ty: Ty, source: _PatternSource | None
    ) -> dict[str, _PatternSource]: ...

    @abstractmethod
    def _bind_provenance(self, key: RefinementKey, ty: Ty, source: _PatternSource) -> None: ...

    @abstractmethod
    def _store_binding_source(
        self, key: RefinementKey, ty: Ty | None, source: _PatternSource
    ) -> None: ...

    @abstractmethod
    def _stale_view_error(self, token: Token, ty: Ty) -> None: ...

    @abstractmethod
    def _record_alias_set(self, key: RefinementKey, expr: Expr, *, is_view: bool) -> None: ...

    @abstractmethod
    def _is_view_alias_expr(self, expr: Expr) -> bool: ...

    @abstractmethod
    def _is_alias_carrier_expr(self, expr: Expr) -> bool: ...

    @abstractmethod
    def _mark_alias_carrier_binding(self, key: RefinementKey, ty: Ty, expr: Expr) -> None: ...

    @abstractmethod
    def _mark_view_binding(self, key: RefinementKey, ty: Ty) -> None: ...

    @abstractmethod
    def _view_affected(self, base: Ty, keep_ty: Ty | None) -> bool: ...

    @abstractmethod
    def _stale_views(self, *, keep_ty: Ty | None = None, token: Token | None = None) -> None: ...

    @abstractmethod
    def _stale_call_views(self, expr: Call, *, all_views: bool) -> None: ...

    @abstractmethod
    def _view_mutation_error(self, token: Token, ty: Ty) -> None: ...

    @abstractmethod
    def _after_call_effects(self, expr: Call, token: Token, result: Ty | None = None) -> None: ...

    @abstractmethod
    def _apply_refinements(self, refinements: dict[RefinementKey, Ty]) -> None: ...

    @abstractmethod
    def _error(
        self,
        token: Token,
        message: str,
        *,
        code: Code,
        lowerable: bool = False,
        notes: tuple[str, ...] = (),
        help: str | None = None,
        label_tokens: tuple[tuple[Token, str], ...] = (),
        fixes: tuple[Fix, ...] = (),
    ) -> None: ...

    @abstractmethod
    def _mismatch_message(self, expected: Ty, actual: Ty) -> str: ...

    @abstractmethod
    def _any_cast_help(self, expected: Ty, actual: Ty) -> str | None: ...

    @abstractmethod
    def _assignable_value(self, expected: Ty, actual: Ty, expr: Expr) -> bool: ...

    @abstractmethod
    def _is_class_object_cast(self, expr: Expr) -> bool: ...

    @abstractmethod
    def _provenance_notes(self, expression: Expr, token: Token) -> tuple[str, ...]: ...

    @abstractmethod
    def _is_named_value(self, expression: Expr) -> bool: ...

    @abstractmethod
    def _narrowing_notes(self, expression: Expr) -> tuple[str, ...]: ...

    @abstractmethod
    def _path_text(self, key: RefinementKey) -> str: ...

    @abstractmethod
    def _argument_notes(self, call: Call | None, index: int, token: Token) -> tuple[str, ...]: ...

    @abstractmethod
    def _argument_error(
        self,
        token: Token,
        index: int,
        expected: Ty,
        actual: Ty,
        *,
        call: Call | None = None,
        notes: tuple[str, ...] = (),
    ) -> None: ...

    @abstractmethod
    def _record_origins(
        self, bindings: dict[TyVar, Ty], before: set[TyVar], index: int
    ) -> None: ...

    @abstractmethod
    def _origin_notes(self, template: Ty | None) -> tuple[str, ...]: ...

    @abstractmethod
    def _check_stmt(self, stmt: Stmt) -> None: ...

    @abstractmethod
    def _infer(self, expr: Expr) -> Ty: ...

    @abstractmethod
    def _publish(self, expr: Expr, ty: Ty) -> None: ...

    @abstractmethod
    def _storage_type(self, expr: Expr, flow: Ty) -> Ty: ...

    @abstractmethod
    def _storage_object_type(self, expr: Expr) -> Ty | None: ...

    @abstractmethod
    def _record_probe(
        self, expr: Expr, expected: Ty, site: str, token: Token | None = None
    ) -> None: ...

    @abstractmethod
    def _record_argument_probe(
        self, expr: Call | None, index: int, expected: Ty, token: Token
    ) -> None: ...

    @abstractmethod
    def _check(
        self,
        expr: Expr,
        expected: Ty,
        token: Token,
        *,
        notes: tuple[str, ...] = (),
        probe_site: str | None = None,
    ) -> Ty: ...

    @abstractmethod
    def _expected_enum(self, expected: Ty, name: str | None = None) -> EnumTy | None: ...

    @abstractmethod
    def _enum_constructor_name(self, call: Call) -> str | None: ...

    @abstractmethod
    def _expected_element(self, expected: Ty) -> Ty | None: ...

    @abstractmethod
    def _expected_tuple(self, expected: Ty) -> tuple[Ty, ...] | None: ...

    @abstractmethod
    def _expected_map(self, expected: Ty) -> tuple[Ty, Ty] | None: ...

    @abstractmethod
    def _expected_fn(self, expected: Ty) -> FnTy | None: ...

    @abstractmethod
    def _resolve_type(self, ty: Ty, token: Token) -> Ty: ...

    @abstractmethod
    def _valid_map_key(self, ty: Ty) -> bool: ...

    @abstractmethod
    def _find_field(self, class_name: str, field_name: str) -> FieldBinding | None: ...

    @abstractmethod
    def _find_method(self, class_name: str, method_name: str) -> FnTy | None: ...

    @abstractmethod
    def _initializer(self, info: ClassInfo) -> FnTy | None: ...

    @abstractmethod
    def _find_class_method(self, class_name: str | None, method_name: str) -> FnTy | None: ...

    @abstractmethod
    def _is_subclass(self, actual: str, expected: str) -> bool: ...

    @abstractmethod
    def _implements_interface(self, class_name: str, interface: str) -> bool: ...

    @abstractmethod
    def _interface_names(self, info: ClassInfo) -> list[str]: ...

    @abstractmethod
    def _assignable(self, expected: Ty, actual: Ty) -> bool: ...

    @abstractmethod
    def _assignable_fn(self, expected: FnTy, actual: FnTy) -> bool: ...

    @abstractmethod
    def assignable_fn(self, expected: FnTy, actual: FnTy) -> bool: ...

    @abstractmethod
    def _unify(self, expected: Ty, actual: Ty, bindings: dict[TyVar, Ty], token: Token) -> bool: ...

    @abstractmethod
    def _substitute(self, ty: Ty, bindings: dict[TyVar, Ty]) -> Ty: ...

    @abstractmethod
    def _occurs(self, variable: TyVar, ty: Ty, bindings: dict[TyVar, Ty]) -> bool: ...

    @abstractmethod
    def _has_any_type_var(self, ty: Ty) -> bool: ...

    @abstractmethod
    def _unbound_type_vars(self, ty: Ty, variables: tuple[TyVar, ...]) -> list[TyVar]: ...

    @abstractmethod
    def _contains_type_var(self, ty: Ty) -> bool: ...

    @abstractmethod
    def _contains_any_type_var(self, ty: Ty, variables: tuple[TyVar, ...]) -> bool: ...

    @abstractmethod
    def _satisfies_bound(self, actual: Ty, bound: str) -> bool: ...

    @abstractmethod
    def _is_test_subtype(self, actual: Ty, expected: Ty) -> bool: ...

    @abstractmethod
    def _intersect_types(self, left: Ty, right: Ty) -> Ty: ...

    @abstractmethod
    def _numeric(self, ty: Ty, token: Token) -> Ty: ...

    @abstractmethod
    def _promote(self, left: Ty, right: Ty, token: Token) -> Ty: ...

    @abstractmethod
    def _check_sequence(self, statements: list[Stmt]) -> None: ...

    @abstractmethod
    def _check_interface_conformance(self, stmt: Class, info: ClassInfo) -> None: ...

    @abstractmethod
    def _check_overrides(self) -> None: ...

    @abstractmethod
    def _default_value(self, ty: Ty | None) -> str | None: ...

    @abstractmethod
    def _literal_type(self, expr: Expr) -> Ty | None: ...

    @abstractmethod
    def _return_literal_type(self, stmt: Function) -> Ty | None: ...

    @abstractmethod
    def _annotation_fix(
        self, token: Token | None, ty: Ty | None, *, prefix: str, public: bool
    ) -> tuple[Fix, ...]: ...

    @abstractmethod
    def _initialization_fixes(
        self,
        stmt: Class,
        info: ClassInfo,
        field: Field,
        *,
        initializer: Function | None,
        normal: set[str] | None,
        returns: list[set[str]],
    ) -> tuple[Fix, ...]: ...

    @abstractmethod
    def _class_indent(self, stmt: Class) -> int: ...

    @abstractmethod
    def _insertion_span(self, token: Token) -> Span: ...

    @abstractmethod
    def _param_end_span(self, param: Param) -> Span: ...

    @abstractmethod
    def _default_initialization_fix(self, field: Field, default: str) -> Fix: ...

    @abstractmethod
    def _wire_parameter_fix(self, stmt: Class, initializer: Function, name: str) -> Fix | None: ...

    @abstractmethod
    def _generate_init_fix(self, stmt: Class, name: str, field_ty: Ty) -> Fix | None: ...

    @abstractmethod
    def _add_parameter_fix(
        self, stmt: Class, initializer: Function, name: str, field_ty: Ty
    ) -> Fix | None: ...

    @abstractmethod
    def _param_assignable(
        self, info: ClassInfo, initializer: Function, param: Param, field_ty: Ty
    ) -> bool: ...

    @abstractmethod
    def _super_has_init(self, info: ClassInfo) -> bool: ...

    @abstractmethod
    def _has_top_level_binding(self, body: list[Stmt], name: str) -> bool: ...

    @abstractmethod
    def _ever_assigned(self, body: list[Stmt], name: str) -> bool: ...

    @abstractmethod
    def _param_reassigned(self, body: list[Stmt], name: str) -> bool: ...

    @abstractmethod
    def _check_field_initialization(self, stmt: Class, info: ClassInfo) -> None: ...

    @abstractmethod
    def _init_flow(
        self, statements: list[Stmt], assigned: set[str], returns: list[set[str]]
    ) -> set[str] | None: ...

    @abstractmethod
    def _init_stmt(
        self, stmt: Stmt, assigned: set[str], returns: list[set[str]]
    ) -> set[str] | None: ...

    @abstractmethod
    def _mark_field_assignments(self, expr: Expr | None, assigned: set[str]) -> None: ...

    @abstractmethod
    def element_type(self, iterable: Ty, token: Token) -> Ty: ...

    @abstractmethod
    def _method_on_type(self, ty: Ty, name: str) -> FnTy | None: ...

    @abstractmethod
    def _iterator_element(self, iterable: Ty, token: Token) -> Ty: ...

    @abstractmethod
    def _signature(
        self, stmt: Function, *, is_init: bool, allow_type_params: bool = True
    ) -> FunctionSignature: ...

    @abstractmethod
    def _implicit_type_param_name(self, taken: list[str]) -> str: ...

    @abstractmethod
    def _check_function_body(
        self,
        stmt: Function | Lambda,
        signature: FnTy,
        class_info: ClassInfo | None,
        *,
        is_init: bool,
        preserve_class: bool = False,
        collect_returns: bool = False,
        check_return_paths: bool = True,
        type_params: tuple[TyVar, ...] = (),
        type_param_names: tuple[str, ...] = (),
        interface_info: InterfaceInfo | None = None,
    ) -> list[Ty]: ...

    @abstractmethod
    def _validate_as_target(self, ty: Ty, token: Token) -> None: ...

    @abstractmethod
    def _validate_is_type(self, ty: Ty, token: Token) -> None: ...

    @abstractmethod
    def _polymorphic_lambda(self, expr: Lambda) -> Ty: ...

    @abstractmethod
    def _lambda_type(self, expr: Lambda, expected: FnTy | None) -> Ty: ...

    @abstractmethod
    def _infer_lambda_return(
        self, expr: Lambda, returns: list[Ty], all_paths_return: bool
    ) -> Ty: ...

    @abstractmethod
    def _check_branch(
        self, stmt: Stmt, refinements: dict[RefinementKey, Ty]
    ) -> tuple[dict[RefinementKey, Ty], bool]: ...

    @abstractmethod
    def _join_states(self, left: RefinementState, right: RefinementState) -> RefinementState: ...

    @abstractmethod
    def _refinements(self, expr: Expr, truth: bool) -> dict[RefinementKey, Ty]: ...

    @abstractmethod
    def _literal_equality_refinement(
        self, target_expr: Expr, literal_expr: Expr, truth: bool, *, equal: bool
    ) -> dict[RefinementKey, Ty] | None: ...

    @staticmethod
    @abstractmethod
    def _literal_operand(expr: Expr) -> tuple[object, Ty] | None: ...

    @abstractmethod
    def _narrowable(self, expr: Expr) -> tuple[RefinementKey, Ty] | None: ...

    @abstractmethod
    def _refinement_path(self, expr: Expr) -> RefinementKey | None: ...

    @abstractmethod
    def _literal_segment(self, expr: Expr) -> tuple[str, object] | None: ...

    @abstractmethod
    def _peek_type(self, expr: Expr) -> Ty | None: ...

    @abstractmethod
    def _peek_member(self, base: Ty | None, name: str) -> Ty | None: ...

    @abstractmethod
    def _narrowed_at(self, key: RefinementKey) -> Ty | None: ...

    @abstractmethod
    def _nil_refinement(
        self, key: RefinementKey, declared: Ty, truth: bool, *, equal: bool
    ) -> dict[RefinementKey, Ty]: ...

    @abstractmethod
    def _refine_state(
        self, state: RefinementState, condition: Expr, truth: bool
    ) -> RefinementState | None: ...

    @abstractmethod
    def _resolve_test_type(self, ty: Ty) -> Ty: ...

    @abstractmethod
    def _narrow_to(self, current: Ty, test: Ty) -> Ty | None: ...

    @abstractmethod
    def _narrow_away(self, current: Ty, test: Ty) -> Ty | None: ...

    @abstractmethod
    def _merge_refinements(
        self, left: dict[RefinementKey, Ty], right: dict[RefinementKey, Ty]
    ) -> dict[RefinementKey, Ty]: ...

    @abstractmethod
    def _is_nil_literal(self, expr: Expr) -> bool: ...

    @abstractmethod
    def _as_variable(self, expr: Expr) -> Variable | None: ...

    @abstractmethod
    def _always_returns(self, stmt: Stmt, *, jumps: bool = False) -> bool: ...

    @abstractmethod
    def _body_always_returns(self, body: list[Stmt], *, jumps: bool = False) -> bool: ...

    @abstractmethod
    def _always_raises(self, stmt: Stmt) -> bool: ...

    @abstractmethod
    def _body_always_raises(self, body: list[Stmt]) -> bool: ...

    @abstractmethod
    def _terminates(self, stmt: Stmt) -> bool: ...

    @abstractmethod
    def _resolve_exception_type(self, token: Token) -> Ty: ...

    @abstractmethod
    def _check_list_from(
        self, statements: list[Stmt], state: dict[RefinementKey, Ty], anchor: object
    ) -> dict[RefinementKey, Ty]: ...

    @abstractmethod
    def _expr_token(self, expr: Expr) -> Token | None: ...

    @abstractmethod
    def _record_return_provenance(self, expr: Expr) -> None: ...

    @abstractmethod
    def _storage_annotation(self, ty: Ty, token: Token, what: str) -> Ty: ...

    @abstractmethod
    def _seed_literal_domain(self, name: Token, declared: Ty, initializer: Expr) -> None: ...

    @abstractmethod
    def _literal_value_domain(self, expr: Expr) -> LiteralSetTy | None: ...

    @abstractmethod
    def _integer_result(self, left: Ty, right: Ty, operator: Token) -> Ty: ...

    @abstractmethod
    def _integer(self, ty: Ty, token: Token) -> None: ...

    @abstractmethod
    def _power_type(self, left: Ty, right: Ty, operator: Token) -> Ty: ...

    @abstractmethod
    def _is_string(self, ty: Ty) -> bool: ...

    @abstractmethod
    def _comparison(self, left: Ty, right: Ty, operator: Token) -> Ty: ...

    @abstractmethod
    def _infer_call(self, expr: Call, expected: Ty | None, token: Token) -> Ty: ...

    @abstractmethod
    def _native_signature(self, name: str) -> FnTy | None: ...

    @abstractmethod
    def _call_signature(self, callee: Ty, expr: Call) -> FnTy | None: ...

    @abstractmethod
    def _call_type(self, callee: Ty, expr: Call, arguments: list[Ty]) -> Ty: ...

    @abstractmethod
    def _call_native(self, callee: NativeFnTy, expr: Call, arguments: list[Ty]) -> Ty: ...

    @abstractmethod
    def _call_math(self, name: str, expr: Call, arguments: list[Ty]) -> Ty: ...

    @abstractmethod
    def _math_numeric_result(
        self, name: str, arguments: list[Ty], token: Token, expressions: list[Expr]
    ) -> Ty: ...

    @abstractmethod
    def _is_len_able(self, ty: Ty) -> bool: ...

    @abstractmethod
    def _check_call(
        self,
        token: Token,
        signature: FnTy,
        arguments: list[Ty],
        spread: bool = False,
        expr: Call | None = None,
    ) -> None: ...

    @abstractmethod
    def _instantiate_generic(self, callee: GenericFnTy) -> GenericFnTy: ...

    @abstractmethod
    def _infer_class_construction(
        self, expr: Call, callee: ClassObjectTy, expected: Ty | None, token: Token
    ) -> Ty: ...

    @abstractmethod
    def _infer_generic_call(
        self, expr: Call, callee: GenericFnTy, expected: Ty | None, token: Token
    ) -> Ty: ...

    @abstractmethod
    def _check_type_bounds(
        self, variables: tuple[TyVar, ...], bindings: dict[TyVar, Ty], token: Token
    ) -> None: ...

    @abstractmethod
    def _check_generic_argument(
        self,
        expr: Expr,
        expected: Ty,
        bindings: dict[TyVar, Ty],
        token: Token,
        index: int,
        template: Ty | None = None,
        *,
        probe_site: str | None = None,
    ) -> Ty: ...

    @abstractmethod
    def _generic_value_error(self, token: Token, name: str) -> Ty: ...

    @abstractmethod
    def _check_polymorphic_recursion(
        self, instance: GenericFnTy, bindings: dict[TyVar, Ty], token: Token
    ) -> None: ...

    @abstractmethod
    def _get_property_type(
        self, obj: Ty, name: Token, optional: bool, *, source: Expr | None = None
    ) -> Ty: ...

    @abstractmethod
    def _bytes_property(self, name: Token) -> Ty: ...

    @abstractmethod
    def _list_property(self, lists: list[ListTy], name: Token) -> Ty: ...

    @abstractmethod
    def _map_property(self, maps: list[MapTy], name: Token) -> Ty: ...

    @abstractmethod
    def _class_bindings(self, obj: ClassTy) -> dict[TyVar, Ty]: ...

    @abstractmethod
    def _instance_property(self, obj: ClassTy, name: Token, *, report: bool = True) -> Ty: ...

    @abstractmethod
    def _interface_property(self, obj: InterfaceTy, name: Token, *, report: bool = True) -> Ty: ...

    @abstractmethod
    def _join_element(self, left: Ty, right: Ty, token: Token) -> Ty: ...

    @abstractmethod
    def _join_map_key(self, left: Ty, right: Ty, token: Token) -> Ty: ...

    @abstractmethod
    def _join_map_value(self, left: Ty, right: Ty, token: Token) -> Ty: ...

    @abstractmethod
    def _tuple_index(self, tuple_ty: TupleTy, index: Ty, expr: Index) -> Ty: ...

    @abstractmethod
    def _literal_int(self, expr: Expr) -> int | None: ...

    @abstractmethod
    def _match(self, expr: Match, expected: Ty | None) -> Ty: ...

    @abstractmethod
    def _pattern_token(self, pattern: Pattern) -> Token: ...

    @abstractmethod
    def _check_match_arm(
        self,
        body: Expr,
        states: list[RefinementState],
        expected: Ty | None = None,
        token: Token | None = None,
    ) -> Ty: ...

    @abstractmethod
    def _merge_match_states(self, states: list[RefinementState]) -> RefinementState: ...

    @abstractmethod
    def _match_enum(self, expr: Match, scrutinee: EnumTy, expected: Ty | None = None) -> Ty: ...

    @abstractmethod
    def _match_literal(self, expr: Match, scrutinee: Ty, expected: Ty | None = None) -> Ty: ...

    @abstractmethod
    def _literal_domain(self, expr: Expr, scrutinee: Ty) -> LiteralSetTy | None: ...

    @staticmethod
    @abstractmethod
    def _singleton_domain(value: object) -> LiteralSetTy | None: ...

    @staticmethod
    @abstractmethod
    def _finite_domain(ty: Ty) -> LiteralSetTy | None: ...

    @staticmethod
    @abstractmethod
    def _literal_text(value: object) -> str: ...

    @staticmethod
    @abstractmethod
    def _literal_ty(value: object) -> Ty: ...

    @staticmethod
    @abstractmethod
    def _literal_key(value: object) -> tuple[str, object]: ...

    @abstractmethod
    def _bind_pattern(
        self, pattern: DestructurePattern, ty: Ty, provenance: dict[str, _PatternSource]
    ) -> None: ...

    @abstractmethod
    def _destructure_items(self, ty: Ty, token: Token) -> tuple[Ty, ...] | None: ...

    @abstractmethod
    def _index_set(self, expr: IndexSet) -> Ty: ...

    @abstractmethod
    def _check_index_type(
        self,
        index: Ty,
        expr: Index | IndexSet,
        index_expr: Expr | None = None,
        *,
        owner: str = "List",
    ) -> None: ...

    @abstractmethod
    def _this_type(self) -> Ty: ...

    @abstractmethod
    def _is_promise_type(self, ty: Ty) -> bool: ...

    @abstractmethod
    def _stale_alias_view(self, key: RefinementKey, current: Ty) -> CastViewTy | None: ...
