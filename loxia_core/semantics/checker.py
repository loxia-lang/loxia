# SPDX-License-Identifier: MIT OR Apache-2.0
"""Type checker estático (gradual) — roda depois do resolver, antes de executar.

Anotações são opcionais no runtime; em `--check` as funções precisam de parâmetros e
retorno anotados. Tipos são apagados: o interpretador continua dinâmico.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, fields, is_dataclass, replace

from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import (
    Applicability,
    Edit,
    Fix,
    Position,
    Span,
)
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.execution.bytes_api import BYTES_METHODS, BYTES_STATICS
from loxia_core.execution.prelude import BUILTIN_NAMES
from loxia_core.execution.primitives import PRIMITIVES
from loxia_core.execution.type_test import same_rep
from loxia_core.frontend.destructuring import (
    DestructurePattern,
    NamePattern,
    first_token,
    pattern_names,
)
from loxia_core.frontend.expr import (
    As,
    Assign,
    Binary,
    Call,
    Conditional,
    ErrorExpr,
    Expr,
    Get,
    Grouping,
    Index,
    IndexSet,
    InterpolatedString,
    Is,
    Lambda,
    ListLiteral,
    Literal,
    LiteralPattern,
    Logical,
    MapLiteral,
    Match,
    Pattern,
    Range,
    Set,
    Super,
    This,
    TupleLiteral,
    Unary,
    Variable,
    VariantPattern,
    WildcardPattern,
)
from loxia_core.frontend.expr import Visitor as ExprVisitor
from loxia_core.frontend.source_index import SourceIndex
from loxia_core.frontend.spans import span_of_token
from loxia_core.frontend.stmt import (
    Block,
    Break,
    Class,
    Continue,
    Destructure,
    EnumDecl,
    ErrorStmt,
    ExceptClause,
    Expression,
    Field,
    ForIn,
    Function,
    If,
    Import,
    Interface,
    Param,
    Raise,
    Return,
    Stmt,
    Try,
    TypeAlias,
    Var,
    While,
)
from loxia_core.frontend.stmt import Visitor as StmtVisitor
from loxia_core.frontend.token_type import TokenType
from loxia_core.frontend.tokens import Token
from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    BYTES,
    ERROR,
    FLOAT,
    INT,
    NEVER,
    NIL,
    RANGE,
    STRING,
    CastViewTy,
    ClassObjectTy,
    ClassTy,
    EnumObjectTy,
    EnumTy,
    FnTy,
    GenericFnTy,
    InterfaceTy,
    ListTy,
    LiteralSetTy,
    MapTy,
    NativeFnTy,
    NativeModuleTy,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    display,
    erase_literals,
    falsy,
    is_nilable,
    literal_set,
    non_nil,
    truthy,
    union,
)
from loxia_core.semantics.check_artifacts import CheckArtifacts
from loxia_core.semantics.decl_table import (
    ClassInfo,
    DeclTable,
    EnumInfo,
    EnumVariantInfo,
    FieldBinding,
    FunctionSignature,
    InterfaceInfo,
)
from loxia_core.semantics.definite_assignment import check_definite_assignment
from loxia_core.semantics.flow import (
    Invalidation,
    LoopContext,
    RefinementKey,
    RefinementState,
    join_exits,
    join_states,
    write_affects,
)
from loxia_core.semantics.invariants import assert_published, type_vars
from loxia_core.semantics.type_instrumentation import (
    SITE_ARGUMENT,
    SITE_BINDING,
    SITE_FIELD_WRITE,
    SITE_INDEX_WRITE,
    SITE_RETURN,
    TypeInstrumentation,
)
from loxia_core.semantics.type_ops import TypeOps

RESERVED_TYPE_PARAM_NAMES = frozenset(
    {
        "Any",
        "Bool",
        "Float",
        "Int",
        "List",
        "Map",
        "Bytes",
        "BytesError",
        "Never",
        "Nil",
        "Num",
        "Ord",
        "Range",
        "String",
    }
)

BUILTIN_CONSTRAINTS = frozenset({"Ord", "Num"})

THIS_ROOT = -1
"""Índice de escopo sentinela da raiz `this` (nunca colide com escopos reais)."""

DROP_REASON_TEXT = {
    "call": "call",
    "write": "field/index write",
    "assign": "assignment",
    "capture": "call that may reassign a captured variable",
    "iteration": "iteration over a user type",
}
"""Como a nota de proveniência nomeia quem derrubou o refino."""


def _index_literal_text(segment: object) -> str:
    """Literal de um segmento de índice, na grafia da linguagem."""
    if isinstance(segment, tuple) and len(segment) == 2:
        literal = segment[1]
        if isinstance(literal, bool):
            return "true" if literal else "false"
        if isinstance(literal, str):
            return f'"{literal}"'
        return str(literal)
    return str(segment)


@dataclass(frozen=True)
class DroppedRefinement:
    """Por que um refino de caminho sumiu — usado só no diagnóstico (ADR-0141).

    Não influencia tipagem: é a proveniência que a mensagem de `E3025`/`E3007` cita para
    explicar por que o `is`/`!= nil` de três linhas antes não vale mais aqui.
    """

    reason: str
    token: Token | None
    ty: Ty


@dataclass(frozen=True)
class GenericFnInstance:
    """Uma chamada genérica já inferida: nome e argumentos de tipo concretos."""

    name: str
    type_args: tuple[Ty, ...]


@dataclass(frozen=True)
class _ReturnProvenance:
    """Origem conservadora do container retornado por uma função."""

    view: bool = False
    params: frozenset[int] = frozenset()
    external: bool = False
    # Literal de container/tupla novo: o container em si não é view/alias, mas seus
    # elementos podem carregar uma. O nível do container fica separado dos filhos.
    fresh: bool = False
    element: _ReturnProvenance | None = None
    children: tuple[_ReturnProvenance, ...] | None = None

    def merge(self, other: _ReturnProvenance) -> _ReturnProvenance:
        if self.is_empty():
            return other
        if other.is_empty():
            return self
        children: tuple[_ReturnProvenance, ...] | None = None
        if (
            self.children is not None
            and other.children is not None
            and len(self.children) == len(other.children)
        ):
            children = tuple(
                left.merge(right) for left, right in zip(self.children, other.children, strict=True)
            )
        element: _ReturnProvenance | None
        if self.element is not None and other.element is not None:
            element = self.element.merge(other.element)
        else:
            element = self.element if self.element is not None else other.element
        return _ReturnProvenance(
            view=self.view or other.view,
            params=self.params | other.params,
            external=self.external or other.external,
            fresh=self.fresh and other.fresh,
            element=element,
            children=children,
        )

    def is_empty(self) -> bool:
        return (
            not self.view
            and not self.params
            and not self.external
            and not self.fresh
            and self.element is None
            and self.children is None
        )


@dataclass(frozen=True)
class _PatternSource:
    """Proveniência de view/alias para um valor ou uma tupla destruturada."""

    view: bool
    aliases: frozenset[RefinementKey] = frozenset()
    children: tuple[_PatternSource, ...] | None = None


@dataclass
class _HeapEffectFrame:
    """Acúmulo do resumo de escrita de heap enquanto o corpo é checado (#519).

    O efeito é monotônico no reticulado de dois pontos: começa em `false` e vira
    `true` no primeiro `Set`/`IndexSet`, escrita em capturada/global, método mutador,
    iteração de tipo de usuário ou chamada não provadamente pura. Dependência para
    frente (função ainda não checada) é tratada como escritora pelo chamador.
    """

    function: Function | Lambda
    scope_floor: int
    writes: bool = False


class Checker(ExprVisitor[Ty], StmtVisitor[None]):
    def __init__(
        self,
        reporter: ErrorReporter,
        *,
        captured_mutables: set[Token] | None = None,
        captured_globals: set[str] | None = None,
        source_index: SourceIndex | None = None,
        gradual: bool = False,
        warn_missing: bool = True,
        warn_only: bool = False,
        decls: DeclTable | None = None,
        seed_globals: dict[str, Ty] | None = None,
        alias_targets: dict[str, Ty] | None = None,
        alias_resolved: dict[str, Ty] | None = None,
        entry_file: str | None = None,
        instrumentation: TypeInstrumentation | None = None,
    ) -> None:
        self._reporter = reporter
        # CHK-HRD.3 (#518): instrumentação de debug, independente do veredito.
        self._instrumentation = instrumentation
        # Arquivo de entrada do `run`/`build`: só o `main` de topo dele é o entry
        # point (ADR-0148). `None` no REPL e em quem checa uma árvore solta.
        self._entry_file = entry_file
        self.entry: Function | None = None
        self._source_index = source_index
        self._predeclaring = False
        # Modo gradual (ADR-0142): anotação ausente vira aviso e o tipo é `Any`.
        # `warn_missing=False` deixa o `run` silencioso; `warn_only` transforma todo
        # diagnóstico em aviso (REPL, que nunca bloqueia).
        self._gradual = gradual
        self._warn_missing = warn_missing
        self._warn_only = warn_only
        self._scopes: list[dict[str, Ty]] = [{}]
        self._decl_tokens: list[dict[str, Token]] = [{}]
        self._captured_mutables: set[Token] = set(captured_mutables or ())
        self._captured_globals: set[str] = set(captured_globals or ())
        self._narrowings: RefinementState = {}
        # Nós de expressão que produzem container mutável a partir de um `as` de `Any`.
        self._cast_view_nodes: set[Expr] = set()
        # Chamadas que devolvem container novo cujos elementos carregam view/alias.
        self._element_view_nodes: set[Expr] = set()
        # Resumo sintático conservador de efeitos de escrita em container (para não
        # invalidar views de cast em chamadas sabidamente puras, como `len`/`field`).
        self._write_effects: dict[Function, bool] = {}
        # Resumo de `escreve_heap` (#519) acumulado no passe do corpo e publicado em
        # `CheckArtifacts.write_effects`. `_write_effects` acima continua sendo o
        # resumo de containers que o #579 usa para views de cast.
        self._heap_effects: dict[Function | Lambda, bool] = {}
        self._heap_frames: list[_HeapEffectFrame] = []
        self._functions_by_name: dict[str, list[Function]] = {}
        self._class_inits: dict[str, Function] = {}
        self._methods_by_name: dict[str, list[Function]] = {}
        self._methods_by_class: dict[tuple[str, str], list[Function]] = {}
        self._enum_variants: set[str] = set()
        self._nested_functions: set[Function] = set()
        self._class_supers: dict[str, str | None] = {}
        self._class_implements: dict[str, tuple[str, ...]] = {}
        # Alias de containers: `val boxed: Any = xs` guarda xs no conjunto de `boxed`;
        # um cast de `boxed` marca xs como container aliado de uma view. Serve para
        # saber que passar `xs` a uma chamada escritora pode alcançar a view.
        self._alias_sets: dict[RefinementKey, set[RefinementKey]] = {}
        self._top_level_value_names: set[str] = set()
        self._view_aliases: set[RefinementKey] = set()
        self._cast_view_aliases: dict[Expr, set[RefinementKey]] = {}
        self._alias_carrier_nodes: set[Expr] = set()
        self._alias_carrier_keys: set[RefinementKey] = set()
        self._return_provenance: dict[Function, _ReturnProvenance] = {}
        self._tuple_provenance: dict[RefinementKey, _PatternSource] = {}
        self._current_function: Function | None = None
        self._current_function_params: tuple[Token, ...] = ()
        # Proveniência dos refinos derrubados: só alimenta a mensagem (ADR-0141).
        self._dropped: dict[RefinementKey, DroppedRefinement] = {}
        self._loops: list[LoopContext] = []
        self._journals: list[list[Invalidation]] = []
        self._decls = decls if decls is not None else DeclTable()
        self._types = TypeOps(
            self._decls,
            gradual=gradual,
            error=self._error,
            native_signature=self._native_signature,
        )
        self._current_class: ClassInfo | None = None
        self._current_interface: InterfaceInfo | None = None
        # #564/#574: globais de topo declarados por `val`/`var`/destructuring
        # (nome -> token). Corpos diferidos só leem os que já estão no escopo.
        self._module_globals: dict[str, Token] = {}
        self._current_return: Ty | None = None
        self._in_initializer = False
        # Corpo diferido corrente (função/método/lambda/default de interface) para
        # diagnosticar leitura de global declarado depois (#564/#574).
        self._deferred_body: tuple[str, str | None] | None = None
        self._signatures: dict[Function, FunctionSignature] = {}
        self.function_types: dict[Function | Lambda, FnTy] = {}
        self._predeclared_by_name: dict[str, FunctionSignature] = {}
        self._type_param_scopes: list[dict[str, TyVar]] = []
        self._next_type_var_id = 0
        self._generic_context: list[tuple[str, tuple[TyVar, ...]]] = []
        # Proveniência da inferência genérica (CHK-P0.4): qual argumento (1-based)
        # ligou cada `TyVar`. Fora de uma inferência os dois são `None`; uma chamada
        # genérica aninhada salva e restaura o contexto externo. Só alimenta nota de
        # diagnóstico — não muda nenhum vínculo.
        self._generic_bindings: dict[TyVar, Ty] | None = None
        self._generic_origins: dict[TyVar, int] | None = None
        self._alias_targets: dict[str, Ty] = dict(alias_targets or {})
        self._alias_tokens: dict[str, Token] = {}
        self._alias_resolved: dict[str, Ty] = dict(alias_resolved or {})
        self._alias_resolving: set[str] = set()
        self._native_modules: dict[str, dict[str, Ty]] = {}
        self._except_depth = 0
        # Tipos inferidos por nó, consumidos pelo backend (ADR-0031, decisão 7).
        # `types` é o tipo de fluxo (com narrowing); `storage_types` é o tipo de
        # representação (declarado, sem narrowing) — ADR-0045.
        self.types: dict[Expr, Ty] = {}
        self.storage_types: dict[Expr, Ty] = {}
        self.generic_fn_instances: dict[Call, GenericFnInstance] = {}
        self.generic_classes: set[ClassTy] = set()
        self.generic_class_sites: dict[Call, ClassTy] = {}
        self._function_depth = 0
        self._return_collector: list[Ty] | None = None
        self._define_builtins()
        # Sessões (REPL) enxergam os nomes declarados em snippets anteriores.
        self._scopes[0].update(seed_globals or {})

    def concrete_class_types(self) -> set[ClassTy]:
        """Todas as instanciações de classe concretas vistas pelo checker."""
        result = {ty for ty in self.generic_classes if not self._contains_type_var(ty)}
        for ty in self.storage_types.values():
            if isinstance(ty, ClassTy) and ty.args and not self._contains_type_var(ty):
                result.add(ty)
        return result

    @property
    def global_scope(self) -> dict[str, Ty]:
        return dict(self._scopes[0])

    def artifacts(self) -> CheckArtifacts:
        """Publica as tabelas do checker como um contrato único (#517)."""
        return CheckArtifacts(
            storage_types=self.storage_types,
            flow_types=self.types,
            generic_instances=self.generic_fn_instances,
            generic_classes=tuple(self.concrete_class_types()),
            generic_class_sites=self.generic_class_sites,
            type_aliases=self.type_aliases(),
            function_types=self.function_types,
            write_effects=self._heap_effects,
            entry=self.entry,
            globals_scope=self.global_scope,
        )

    @property
    def alias_targets(self) -> dict[str, Ty]:
        return dict(self._alias_targets)

    @property
    def alias_resolved(self) -> dict[str, Ty]:
        return dict(self._alias_resolved)

    @property
    def _classes(self) -> dict[str, ClassInfo]:
        return self._decls.classes

    @property
    def _enums(self) -> dict[str, EnumInfo]:
        return self._decls.enums

    @property
    def _interfaces(self) -> dict[str, InterfaceInfo]:
        return self._decls.interfaces

    def check(self, statements: list[Stmt]) -> None:
        self._module_globals = {}
        for statement in statements:
            if isinstance(statement, Var):
                self._module_globals[statement.name.lexeme] = statement.name
            elif isinstance(statement, Destructure):
                for token in pattern_names(statement.pattern):
                    self._module_globals[token.lexeme] = token
        self._predeclare_classes(statements)
        self._predeclare_interfaces(statements)
        self._predeclare_enums(statements)
        self._predeclare_aliases(statements)
        self._check_duplicate_declarations(statements)
        self._predeclare_functions(statements)
        self._compute_write_effects(statements)
        self._compute_return_provenance(statements)
        self._detect_entry(statements)
        for statement in statements:
            self._check_stmt(statement)

        self._check_overrides()

        # CHK-P0.2 (#512): leitura de local antes da atribuição. Roda depois do
        # type check e só com a árvore limpa — um programa que já tem erro de
        # tipo não precisa de um segundo diagnóstico em cascata. Em modo
        # advisory (REPL) `_error` já rebaixa para warning; nos demais é erro.
        if not self._reporter.had_error:
            check_definite_assignment(
                statements,
                lambda token, message: self._error(
                    token,
                    message,
                    code=Code.USE_BEFORE_ASSIGNMENT,
                ),
                self.type_aliases(),
            )

    # --- infraestrutura ---

    def _define_builtins(self) -> None:
        self._scopes[0]["chars"] = NativeFnTy("chars")
        self._scopes[0]["len"] = NativeFnTy("len")
        self._scopes[0]["print"] = NativeFnTy("print")
        self._scopes[0]["range"] = FnTy((INT, INT, INT), RANGE, 3)
        self._scopes[0]["repr"] = NativeFnTy("repr")
        self._scopes[0]["str"] = NativeFnTy("str")
        result_t = self._fresh_type_var("T")
        result_e = self._fresh_type_var("E")
        self._enums["Result"] = EnumInfo(
            "Result",
            (result_t, result_e),
            ("T", "E"),
            {
                "Ok": EnumVariantInfo("Ok", (result_t,)),
                "Err": EnumVariantInfo("Err", (result_e,)),
            },
        )
        self._scopes[0]["Result"] = EnumObjectTy("Result")

        message_token = Token(TokenType.IDENTIFIER, "message", None, 0)
        site_token = Token(TokenType.IDENTIFIER, "site", None, 0)
        self._classes["Exception"] = ClassInfo(
            "Exception",
            None,
            fields={
                "message": FieldBinding(STRING, False, message_token),
                "site": FieldBinding(STRING, False, site_token),
            },
            init=FnTy((STRING,), ClassTy("Exception"), 1),
            declared=True,
        )
        self._classes["RuntimeError"] = ClassInfo(
            "RuntimeError",
            "Exception",
            init=FnTy((STRING,), ClassTy("RuntimeError"), 1),
            declared=True,
        )
        self._scopes[0]["Exception"] = ClassObjectTy("Exception")
        self._scopes[0]["RuntimeError"] = ClassObjectTy("RuntimeError")

        self._enums["BytesError"] = EnumInfo(
            "BytesError",
            (),
            (),
            {
                "InvalidHex": EnumVariantInfo("InvalidHex", (STRING,)),
                "InvalidBase64": EnumVariantInfo("InvalidBase64", (STRING,)),
                "InvalidUtf8": EnumVariantInfo("InvalidUtf8", (STRING,)),
            },
        )
        self._scopes[0]["BytesError"] = EnumObjectTy("BytesError")

        self._native_modules = {
            "Bytes": dict(BYTES_STATICS),
            "Int": {
                "parse": FnTy((STRING,), union(INT, NIL), 1),
            },
            "Float": {
                "parse": FnTy((STRING,), union(FLOAT, NIL), 1),
            },
            "math": {
                "abs": NativeFnTy("math.abs"),
                "min": NativeFnTy("math.min"),
                "max": NativeFnTy("math.max"),
                "clamp": NativeFnTy("math.clamp"),
                "floor": FnTy((FLOAT,), INT, 1),
                "ceil": FnTy((FLOAT,), INT, 1),
                "round": FnTy((FLOAT,), INT, 1),
                "trunc": FnTy((FLOAT,), INT, 1),
                "sqrt": FnTy((FLOAT,), FLOAT, 1),
            },
        }
        for primitive in PRIMITIVES:
            signature = FnTy(
                primitive.params,
                primitive.result,
                len(primitive.params),
            )
            if "." in primitive.lox:
                module, member = primitive.lox.split(".", 1)
                self._native_modules.setdefault(module, {})[member] = signature
            else:
                self._scopes[0][primitive.lox] = signature
        for name in self._native_modules:
            self._scopes[0][name] = NativeModuleTy(name)

    def _function_value_type(self, name: str, signature: FunctionSignature) -> Ty:
        if signature.type_params:
            return GenericFnTy(name, signature.type_params, signature.fn)
        return signature.fn

    def _fresh_type_var(self, name: str, bounds: tuple[str, ...] = ()) -> TyVar:
        self._next_type_var_id += 1
        return TyVar(name, self._next_type_var_id, bounds)

    def _declare_type_params(
        self,
        tokens: list[Token],
        bounds: list[tuple[Token, ...]] | None = None,
    ) -> tuple[tuple[TyVar, ...], tuple[str, ...]]:
        names: list[str] = []
        variables: list[TyVar] = []
        for index, token in enumerate(tokens):
            if token.lexeme in RESERVED_TYPE_PARAM_NAMES:
                self._error(
                    token,
                    f"Type parameter can't be named '{token.lexeme}'.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            if token.lexeme in names:
                self._error(
                    token,
                    f"Type parameter '{token.lexeme}' is already declared.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue

            declared: list[str] = []
            if bounds is not None and index < len(bounds):
                for bound in bounds[index]:
                    name = bound.lexeme
                    if name in declared:
                        self._error(
                            bound,
                            f"Constraint '{name}' is already declared.",
                            code=Code.INVALID_CHECKER_DECLARATION,
                        )
                        continue
                    if name not in BUILTIN_CONSTRAINTS and name not in self._interfaces:
                        if name in self._alias_targets:
                            resolved_bound = self._resolve_alias(name, bound)
                            if isinstance(resolved_bound, InterfaceTy):
                                name = resolved_bound.name
                            else:
                                self._error(
                                    bound,
                                    f"Type alias '{name}' isn't an interface.",
                                    code=Code.INVALID_TYPE_ANNOTATION,
                                )
                                continue
                        else:
                            self._error(
                                bound,
                                f"Unknown constraint '{name}'.",
                                code=Code.UNKNOWN_TYPE,
                            )
                            continue
                    declared.append(name)

            names.append(token.lexeme)
            variables.append(self._fresh_type_var(token.lexeme, tuple(declared)))

        return tuple(variables), tuple(names)

    def _push_type_params(self, names: tuple[str, ...], variables: tuple[TyVar, ...]) -> None:
        self._type_param_scopes.append(dict(zip(names, variables, strict=True)))

    def _pop_type_params(self) -> None:
        self._type_param_scopes.pop()

    def _lookup_type_param(self, name: str) -> TyVar | None:
        for scope in reversed(self._type_param_scopes):
            found = scope.get(name)
            if found is not None:
                return found

        return None

    def _predeclare_classes(self, statements: list[Stmt]) -> None:
        for statement in statements:
            if not isinstance(statement, Class):
                continue

            superclass = (
                statement.superclass.name.lexeme if statement.superclass is not None else None
            )
            params, names = self._declare_type_params(statement.type_params)
            info = self._classes.setdefault(
                statement.name.lexeme,
                ClassInfo(
                    statement.name.lexeme,
                    superclass,
                    type_params=params,
                    type_param_names=names,
                ),
            )
            self._scopes[0].setdefault(statement.name.lexeme, ClassObjectTy(statement.name.lexeme))
            if params:
                continue
            # Forward reference: uma função checada antes da classe precisa das
            # assinaturas dos métodos. A passagem real refaz e reporta os erros.
            enclosing = self._current_class
            self._current_class = info
            self._predeclaring = True
            try:
                for method in statement.methods:
                    is_init = method.name.lexeme == "init"
                    signature = self._signature(method, is_init=is_init, allow_type_params=False).fn
                    self.function_types[method] = signature
                    if signature.ret is ERROR or any(param is ERROR for param in signature.params):
                        # A assinatura depende de um tipo declarado depois (enum/alias):
                        # não pré-declara; o uso antes da classe é recusado (conservador).
                        continue
                    if is_init:
                        info.init = signature
                    else:
                        info.methods[method.name.lexeme] = signature
                        info.method_tokens[method.name.lexeme] = method.name
            finally:
                self._predeclaring = False
                self._current_class = enclosing

    def _predeclare_interfaces(self, statements: list[Stmt]) -> None:
        for statement in statements:
            if not isinstance(statement, Interface):
                continue
            self._interfaces.setdefault(statement.name.lexeme, InterfaceInfo(statement.name.lexeme))

    def _predeclare_enums(self, statements: list[Stmt]) -> None:
        for statement in statements:
            if not isinstance(statement, EnumDecl):
                continue
            if statement.name.lexeme in BUILTIN_NAMES:
                continue

            params, names = self._declare_type_params(statement.type_params)
            self._enums.setdefault(
                statement.name.lexeme,
                EnumInfo(statement.name.lexeme, params, names),
            )
            self._scopes[0].setdefault(statement.name.lexeme, EnumObjectTy(statement.name.lexeme))

    def _predeclare_aliases(self, statements: list[Stmt]) -> None:
        for statement in statements:
            if not isinstance(statement, TypeAlias):
                continue
            name = statement.name.lexeme
            if (
                name in self._classes
                or name in self._interfaces
                or name in self._enums
                or name in BUILTIN_NAMES
                or name in RESERVED_TYPE_PARAM_NAMES
            ):
                self._error(
                    statement.name,
                    f"Name '{name}' is already declared.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            if name in self._alias_targets:
                self._error(
                    statement.name,
                    f"Type alias '{name}' is already declared.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            self._alias_targets[name] = statement.target
            self._alias_tokens[name] = statement.name

        for name, token in self._alias_tokens.items():
            self._resolve_alias(name, token)

    def _resolve_alias(self, name: str, token: Token) -> Ty:
        cached = self._alias_resolved.get(name)
        if cached is not None:
            return cached
        target = self._alias_targets.get(name)
        if target is None:
            return ERROR
        if name in self._alias_resolving:
            self._error(
                token,
                f"Type alias '{name}' is recursive.",
                code=Code.INVALID_TYPE_ANNOTATION,
            )
            return ERROR
        self._alias_resolving.add(name)
        try:
            resolved = self._resolve_type(target, token)
        finally:
            self._alias_resolving.discard(name)
        self._alias_resolved[name] = resolved
        return resolved

    def type_aliases(self) -> dict[str, Ty]:
        return dict(self._alias_resolved)

    def visit_type_alias_stmt(self, stmt: TypeAlias) -> None:
        if self._function_depth > 0 or len(self._scopes) > 1:
            self._error(
                stmt.keyword,
                "Type aliases must be declared at the top level.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

    def _predeclare_functions(self, statements: list[Stmt]) -> None:
        """Calcula assinaturas de topo antes dos corpos.

        A assinatura é o contrato: um corpo de função pode chamar outra função mesmo que
        ela apareça depois. A ordem das declarações continua valendo para o código de topo
        (o runtime executa os statements na ordem em que estão escritos).
        """
        for statement in statements:
            if not isinstance(statement, Function):
                continue

            signature = self._signature(statement, is_init=False)
            self._signatures[statement] = signature
            self._predeclared_by_name[statement.name.lexeme] = signature

    def _compute_write_effects(self, statements: list[Stmt]) -> None:
        """Resumo conservador: uma função chama algo que pode mutar um container?

        O resumo é sintático e só decide se uma chamada de usuário **invalida views de
        cast**. Um falso positivo é seguro (invalida mais); um falso negativo não pode:
        chamada desconhecida/variável/função de primeira classe conta como escrita.
        """
        functions: list[Function] = []

        def collect(node: object, class_name: str | None = None, in_function: bool = False) -> None:
            if isinstance(node, Function):
                functions.append(node)
                if in_function:
                    self._nested_functions.add(node)
                if class_name is not None and node.name.lexeme == "init":
                    self._class_inits[class_name] = node
                    return
                if class_name is not None:
                    self._methods_by_name.setdefault(node.name.lexeme, []).append(node)
                    self._methods_by_class.setdefault((class_name, node.name.lexeme), []).append(
                        node
                    )
                else:
                    self._functions_by_name.setdefault(node.name.lexeme, []).append(node)
                for child in _ast_children(node):
                    collect(child, class_name, True)
                return
            if isinstance(node, Class):
                superclass = node.superclass.name.lexeme if node.superclass is not None else None
                self._class_supers[node.name.lexeme] = superclass
                self._class_implements[node.name.lexeme] = tuple(
                    token.lexeme for token in node.implements
                )
                for child in _ast_children(node):
                    collect(child, node.name.lexeme, in_function)
                return
            if isinstance(node, Interface):
                for child in _ast_children(node):
                    collect(child, node.name.lexeme, in_function)
                return
            if isinstance(node, EnumDecl):
                self._enum_variants.update(variant.name.lexeme for variant in node.variants)
            if isinstance(node, (list, tuple)):
                for child in node:
                    collect(child, class_name, in_function)
                return
            if is_dataclass(node) and not isinstance(node, (Token, Ty, type)):
                for child in _ast_children(node):
                    collect(child, class_name, in_function)

        for statement in statements:
            collect(statement)
            if isinstance(statement, Var):
                self._top_level_value_names.add(statement.name.lexeme)
            elif isinstance(statement, Destructure):
                self._top_level_value_names.update(
                    token.lexeme for token in pattern_names(statement.pattern)
                )
        self._all_functions = functions

        native_pure_methods = {"get", "has", "keys", "values"}
        for module in self._native_modules.values():
            native_pure_methods.update(module)
        pure_calls = native_pure_methods | self._enum_variants | set(BUILTIN_NAMES)
        direct: dict[Function, bool] = {}
        edges: dict[Function, set[Function]] = {}
        dependents: dict[Function, list[Function]] = {fn: [] for fn in functions}

        for fn in functions:
            write = False
            targets: set[Function] = set()
            local_names: set[str] = set()
            nodes = _ast_nodes(fn)
            for node in nodes:
                if node is fn:
                    continue
                if isinstance(node, (Param, Var, ForIn, Function, Class, Interface)):
                    local_names.add(node.name.lexeme)
                elif isinstance(node, Destructure):
                    local_names.update(token.lexeme for token in pattern_names(node.pattern))
                elif isinstance(node, ExceptClause):
                    local_names.add(node.binding.lexeme)
            for node in nodes:
                if isinstance(node, IndexSet):
                    write = True
                    continue
                if not isinstance(node, Call):
                    continue
                callee = node.callee
                if isinstance(callee, Variable):
                    name = callee.name.lexeme
                    if name in local_names or name in self._top_level_value_names:
                        write = True
                    elif name in self._functions_by_name:
                        targets.update(self._functions_by_name[name])
                    elif name in self._class_inits:
                        targets.add(self._class_inits[name])
                    elif name not in BUILTIN_NAMES:
                        write = True
                elif isinstance(callee, Get):
                    method = callee.name.lexeme
                    if method in ("push", "pop", "remove"):
                        write = True
                    elif method in self._methods_by_name:
                        targets.update(self._methods_by_name[method])
                    elif method not in pure_calls:
                        write = True
                else:
                    write = True
            direct[fn] = write
            edges[fn] = targets
            for target in targets:
                dependents.setdefault(target, []).append(fn)

        effects = dict(direct)
        queue = [fn for fn, flag in effects.items() if flag]
        while queue:
            current = queue.pop()
            for caller in dependents.get(current, []):
                if not effects.get(caller, False):
                    effects[caller] = True
                    queue.append(caller)
        self._write_effects = effects

    def _compute_return_provenance(self, statements: list[Stmt]) -> None:
        """Resumo sintático conservador do que uma função pode retornar.

        Uma chamada que devolve view/alias de argumento/global/container derivado de cast
        precisa continuar carregando a proveniência para quem chama. O resumo é monotônico
        (view/params/external só crescem) e roda em ponto fixo pelas chamadas entre funções;
        não substitui a checagem de corpo, apenas evita que o resultado de um helper abra um
        buraco de alias.
        """
        functions: list[Function] = list(getattr(self, "_all_functions", ()))
        if not functions:
            for statement in statements:
                for node in _ast_nodes(statement):
                    if isinstance(node, Function):
                        functions.append(node)
        self._return_provenance = {fn: _ReturnProvenance() for fn in functions}

        def summarize_expr(
            expr: Expr,
            env: dict[str, _ReturnProvenance],
            local_names: set[str],
            maybe_any: set[str],
        ) -> _ReturnProvenance:
            while isinstance(expr, Grouping):
                expr = expr.expression
            if isinstance(expr, Variable):
                name = expr.name.lexeme
                if name in env:
                    return env[name]
                return _ReturnProvenance(external=True)
            if isinstance(expr, As):
                source = summarize_expr(expr.left, env, local_names, maybe_any)
                if isinstance(expr.target_type, (ListTy, MapTy)) and _expr_maybe_any(
                    expr.left, maybe_any
                ):
                    return _ReturnProvenance(
                        view=True, params=source.params, external=source.external
                    )
                return _ReturnProvenance()
            if isinstance(expr, Conditional):
                return summarize_expr(expr.then_branch, env, local_names, maybe_any).merge(
                    summarize_expr(expr.else_branch, env, local_names, maybe_any)
                )
            if isinstance(expr, Logical):
                return summarize_expr(expr.left, env, local_names, maybe_any).merge(
                    summarize_expr(expr.right, env, local_names, maybe_any)
                )
            if isinstance(expr, Match):
                result = _ReturnProvenance()
                for arm in expr.arms:
                    result = result.merge(summarize_expr(arm.body, env, local_names, maybe_any))
                return result
            if isinstance(expr, Assign):
                return summarize_expr(expr.value, env, local_names, maybe_any)
            if isinstance(expr, Call):
                callee = expr.callee
                if isinstance(callee, Variable):
                    name = callee.name.lexeme
                    if name in local_names or name in self._top_level_value_names:
                        return _ReturnProvenance(view=True, external=True)
                    if name in self._functions_by_name:
                        result = _ReturnProvenance()
                        for fn in self._functions_by_name[name]:
                            result = result.merge(
                                self._return_provenance.get(fn, _ReturnProvenance())
                            )
                        return result
                    if (
                        name in self._class_inits
                        or name in BUILTIN_NAMES
                        or name in self._enum_variants
                    ):
                        return _ReturnProvenance()
                    return _ReturnProvenance(external=True)
                if isinstance(callee, Get):
                    method = callee.name.lexeme
                    user_methods = self._methods_by_name.get(method, [])
                    if user_methods:
                        result = _ReturnProvenance()
                        for fn in user_methods:
                            result = result.merge(
                                self._return_provenance.get(fn, _ReturnProvenance())
                            )
                        return result
                    if method in ("push", "remove", "has", "keys", "values"):
                        return _ReturnProvenance()
                    if method in ("pop", "get"):
                        return _ReturnProvenance(view=True, external=True)
                    return _ReturnProvenance(view=True, external=True)
                return _ReturnProvenance(view=True, external=True)
            if isinstance(expr, Literal):
                return _ReturnProvenance()
            if isinstance(expr, ListLiteral):
                element: _ReturnProvenance | None = None
                for item in expr.elements:
                    part = summarize_expr(item, env, local_names, maybe_any)
                    element = part if element is None else element.merge(part)
                return _ReturnProvenance(fresh=True, element=element)
            if isinstance(expr, MapLiteral):
                element = None
                for key_expr, value_expr in expr.entries:
                    for item in (key_expr, value_expr):
                        part = summarize_expr(item, env, local_names, maybe_any)
                        element = part if element is None else element.merge(part)
                return _ReturnProvenance(fresh=True, element=element)
            if isinstance(expr, TupleLiteral):
                return _ReturnProvenance(
                    fresh=True,
                    children=tuple(
                        summarize_expr(item, env, local_names, maybe_any) for item in expr.elements
                    ),
                )
            if isinstance(expr, (Unary, Binary, Is, Range, InterpolatedString)):
                return _ReturnProvenance()
            if isinstance(expr, (Lambda, This, Super)):
                return _ReturnProvenance()
            if isinstance(expr, (Index, Get)):
                return _ReturnProvenance(external=True)
            return _ReturnProvenance(external=True)

        def collect_function(
            fn: Function,
        ) -> tuple[
            list[Return],
            dict[str, list[Expr]],
            dict[str, list[Expr | None]],
            set[str],
        ]:
            returns: list[Return] = []
            assignments: dict[str, list[Expr]] = {}
            declarations: dict[str, list[Expr | None]] = {}
            declared_any: set[str] = set()

            def walk(node: object) -> None:
                if node is not fn and isinstance(node, (Function, Lambda)):
                    return
                if isinstance(node, (Token, Ty, type)):
                    return
                if isinstance(node, Return):
                    returns.append(node)
                elif isinstance(node, Var):
                    declarations.setdefault(node.name.lexeme, []).append(node.initializer)
                    if node.type_annotation is ANY:
                        declared_any.add(node.name.lexeme)
                    if node.initializer is not None:
                        assignments.setdefault(node.name.lexeme, []).append(node.initializer)
                elif isinstance(node, Assign):
                    assignments.setdefault(node.name.lexeme, []).append(node.value)
                elif isinstance(node, Destructure):
                    return
                if is_dataclass(node):
                    for child in _ast_children(node):
                        walk(child)

            walk(fn)
            return returns, assignments, declarations, declared_any

        analyzed: dict[
            Function,
            tuple[
                list[Return],
                dict[str, list[Expr]],
                dict[str, _ReturnProvenance],
                set[str],
                set[str],
            ],
        ] = {}
        for fn in functions:
            returns, assignments, declarations, declared_any = collect_function(fn)
            env = {
                param.name.lexeme: _ReturnProvenance(params=frozenset({index}))
                for index, param in enumerate(fn.params)
            }
            local_names = set(env) | set(assignments)
            maybe_any = {
                param.name.lexeme
                for param in fn.params
                if param.type_annotation is None or param.type_annotation is ANY
            }
            maybe_any.update(declared_any)
            changed_any = True
            while changed_any:
                changed_any = False
                for name, decl_exprs in declarations.items():
                    if name in maybe_any:
                        continue
                    for expr in decl_exprs:
                        if expr is not None and _expr_maybe_any(expr, maybe_any):
                            maybe_any.add(name)
                            changed_any = True
                            break
                for name, assigned in assignments.items():
                    if name in maybe_any:
                        continue
                    if any(_expr_maybe_any(expr, maybe_any) for expr in assigned):
                        maybe_any.add(name)
                        changed_any = True
            analyzed[fn] = (returns, assignments, env, local_names, maybe_any)

        changed = True
        while changed:
            changed = False
            for fn in functions:
                returns, assignments, env, local_names, maybe_any = analyzed[fn]
                for _ in range(len(assignments) + 1):
                    env_changed = False
                    for name, assigned in assignments.items():
                        merged = env.get(name, _ReturnProvenance())
                        for expr in assigned:
                            merged = merged.merge(summarize_expr(expr, env, local_names, maybe_any))
                        if merged != env.get(name):
                            env[name] = merged
                            env_changed = True
                    if not env_changed:
                        break
                result = _ReturnProvenance()
                for stmt in returns:
                    if stmt.value is None:
                        continue
                    result = result.merge(summarize_expr(stmt.value, env, local_names, maybe_any))
                previous = self._return_provenance[fn]
                if result != previous:
                    self._return_provenance[fn] = previous.merge(result)
                    changed = True

    def _is_ancestor(self, ancestor: str, name: str) -> bool:
        current: str | None = name
        seen: set[str] = set()
        while current is not None and current not in seen:
            if current == ancestor:
                return True
            seen.add(current)
            current = self._class_supers.get(current)
        return False

    def _implemented_interfaces(self, class_name: str) -> set[str]:
        found: set[str] = set()
        current: str | None = class_name
        seen: set[str] = set()
        while current is not None and current not in seen:
            seen.add(current)
            found.update(self._class_implements.get(current, ()))
            current = self._class_supers.get(current)
        return found

    def _dispatch_methods(self, receiver_ty: ClassTy | InterfaceTy, method: str) -> list[Function]:
        """Métodos que podem executar no dispatch virtual do receptor.

        Conservador: inclui a hierarquia (ancestrais e subclasses) e, para interface,
        todas as classes que a implementam e os defaults das interfaces envolvidas.
        """
        related: set[str] = {receiver_ty.name}
        if isinstance(receiver_ty, InterfaceTy):
            for cls in self._class_supers:
                if receiver_ty.name in self._implemented_interfaces(cls):
                    related.add(cls)
            for cls in list(related):
                related.update(self._implemented_interfaces(cls))
        else:
            for cls in self._class_supers:
                if (
                    cls == receiver_ty.name
                    or self._is_ancestor(receiver_ty.name, cls)
                    or self._is_ancestor(cls, receiver_ty.name)
                ):
                    related.add(cls)
            for cls in list(related):
                related.update(self._implemented_interfaces(cls))
        found: list[Function] = []
        for owner in sorted(related):
            found.extend(self._methods_by_class.get((owner, method), ()))
        return found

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
        found = self._find_decl(name)
        if found is None:
            if name in self._predeclared_by_name:
                return functions
            return None
        token = self._decl_tokens[found[0]].get(name)
        direct = [fn for fn in functions if fn.name is token]
        return direct or None

    def _direct_class_init(self, callee: Variable) -> Function | None:
        name = callee.name.lexeme
        init = self._class_inits.get(name)
        if init is None:
            return None
        found = self._find_decl(name)
        if found is not None:
            ty = found[1]
            if not (isinstance(ty, ClassObjectTy) and ty.name == name):
                return None
        return init

    def _is_builtin_callee(self, callee: Variable) -> bool:
        name = callee.name.lexeme
        if name not in BUILTIN_NAMES:
            return False
        found = self._find_decl(name)
        return found is None or found[0] == 0

    def _arg_can_alias_view(self, arg: Expr, ty: Ty | None) -> bool:
        if self._is_view_expr(arg) or self._is_view_alias_expr(arg):
            return True
        if ty is ERROR:
            return False
        if ty is ANY:
            return True
        if self._is_alias_carrier_expr(arg):
            return True
        if self._expr_alias_keys(arg) & self._view_aliases:
            return True
        if ty is not None and self._type_may_carry_alias(ty):
            return True
        if isinstance(arg, (ListLiteral, MapLiteral, TupleLiteral)):
            return self._fresh_literal_reaches_view(arg)
        return False

    @staticmethod
    def _type_may_carry_alias(ty: Ty) -> bool:
        """O tipo pode esconder uma view/alias em `Any` ou callback?"""
        if ty is ANY:
            return True
        if isinstance(ty, (FnTy, GenericFnTy, NativeFnTy)):
            return True
        if isinstance(ty, TupleTy):
            return any(Checker._type_may_carry_alias(item) for item in ty.items)
        if isinstance(ty, UnionTy):
            return any(Checker._type_may_carry_alias(member) for member in ty.members)
        return False

    def _literal_element_reaches_view(self, expr: Expr) -> bool:
        if self._is_view_expr(expr) or self._is_alias_carrier_expr(expr):
            return True
        ty = self.types.get(expr)
        if ty is ERROR:
            return False
        if ty is ANY:
            return True
        if isinstance(ty, (ListTy, MapTy, FnTy, GenericFnTy, NativeFnTy)):
            return True
        if isinstance(ty, TupleTy):
            return (
                isinstance(expr, TupleLiteral) and self._fresh_literal_reaches_view(expr)
            ) or self._type_may_carry_alias(ty)
        if isinstance(ty, UnionTy):
            return any(
                member is ANY
                or (
                    member is not ERROR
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
        if result is None or result is ERROR:
            return
        if not (
            self._is_mutable_container(result)
            or result is ANY
            or isinstance(result, (TupleTy, UnionTy))
        ):
            return
        prov = self._call_return_provenance(expr)
        keys = self._call_param_alias_keys(expr, prov)
        carries = self._call_param_carries_carrier(expr, prov)
        if result is ANY:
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

    def _call_writes_containers(self, expr: Call) -> bool:
        """A chamada pode mutar um container (invalida views de cast)?"""
        callee = expr.callee
        if isinstance(callee, Variable):
            if self._is_builtin_callee(callee):
                return False
            direct = self._direct_function_callees(callee)
            if direct is not None:
                return any(self._write_effects.get(fn, True) for fn in direct)
            init = self._direct_class_init(callee)
            if init is not None:
                return self._write_effects.get(init, True)
            return True
        if isinstance(callee, Get):
            method = callee.name.lexeme
            if method in ("push", "pop", "remove"):
                return True
            receiver_ty = self.types.get(callee.object)
            if isinstance(receiver_ty, (ListTy, MapTy)):
                return False
            if isinstance(receiver_ty, NativeModuleTy):
                return False
            if isinstance(receiver_ty, EnumObjectTy):
                return False
            if isinstance(receiver_ty, (ClassTy, InterfaceTy)):
                dispatched = self._dispatch_methods(receiver_ty, method)
                if dispatched:
                    return any(self._write_effects.get(fn, True) for fn in dispatched)
            methods_by_name = self._methods_by_name.get(method)
            if methods_by_name:
                return any(self._write_effects.get(fn, True) for fn in methods_by_name)
            return method not in ("get", "has", "keys", "values")
        return True

    def _check_duplicate_declarations(self, statements: list[Stmt]) -> None:
        """Rejeita duas declarações de topo com valor e o mesmo nome (`E3027`).

        Função, classe e enum ocupam o mesmo slot global. O tree-walk deixaria a última
        valer em cada ponto e o checker usa a última assinatura para todas as chamadas;
        com assinaturas diferentes os dois divergem antes do backend, e o lowering não
        representa dois slots `g.<nome>` (`E4002`). Uma declaração por nome mantém I1/I4
        e evita a borda ambígua de `main`. `var`/`val` seguem a regra normal de
        redefinição global; interface e alias são tipos e não entram aqui.
        """
        seen: dict[str, Token] = {}
        for statement in statements:
            if not isinstance(statement, (Function, Class, EnumDecl)):
                continue
            name = statement.name.lexeme
            first = seen.get(name)
            if first is None:
                seen[name] = statement.name
                continue
            # O loader manga nomes de módulo (`lib$f`); a chave é o símbolo, mas o
            # diagnóstico mostra o nome-fonte para não vazar o mangling ao usuário.
            source_name = name.rsplit("$", 1)[-1]
            self._error(
                statement.name,
                f"Declaration '{source_name}' is declared more than once.",
                code=Code.DUPLICATE_DECLARATION,
                label_tokens=((first, "first declared here"),),
            )

    def _detect_entry(self, statements: list[Stmt]) -> None:
        """Reconhece o ponto de entrada: `fn main() -> Result[T, String]` (ADR-0148).

        O entry é **opt-in pela assinatura**: um `main` que não devolve `Result` continua
        uma função comum (o idioma `fn main() -> Nil` + `main()` explícito segue válido).
        Só o `main` de topo do arquivo de entrada conta; módulos e o REPL nunca têm entry.
        O tipo de retorno vem da assinatura já resolvida, então aliases valem. Um `main`
        duplicado já é `E3027` em `_check_duplicate_functions`, então aqui não há entry.
        """
        self.entry = None
        if self._entry_file is None:
            return

        candidates = [
            statement
            for statement in statements
            if isinstance(statement, Function)
            and statement.name.lexeme == "main"
            and statement.name.file == self._entry_file
        ]
        if len(candidates) != 1:
            return

        candidate = candidates[0]
        signature = self._signatures.get(candidate)
        if signature is None:
            return
        ret = signature.fn.ret
        if not (isinstance(ret, EnumTy) and ret.name == "Result"):
            return

        if candidate.params:
            self._error(
                candidate.name,
                "Entry point 'main' must take no parameters.",
                code=Code.INVALID_ENTRY_POINT,
            )
            return
        if candidate.type_params:
            self._error(
                candidate.name,
                "Entry point 'main' must not be generic.",
                code=Code.INVALID_ENTRY_POINT,
            )
            return
        if len(ret.args) != 2 or ret.args[1] is not STRING:
            self._error(
                candidate.name,
                f"Entry point 'main' must return Result[T, String], found {display(ret)}.",
                code=Code.INVALID_ENTRY_POINT,
            )
            return

        self.entry = candidate

    def _begin_scope(self) -> None:
        self._scopes.append({})
        self._decl_tokens.append({})

    def _end_scope(self) -> None:
        index = len(self._scopes) - 1
        for key in [key for key in self._narrowings if key[0] == index]:
            del self._narrowings[key]
        for key in [key for key in self._dropped if key[0] == index]:
            del self._dropped[key]
        for key in [key for key in self._alias_sets if key[0] == index]:
            del self._alias_sets[key]
        for key in [key for key in self._tuple_provenance if key[0] == index]:
            del self._tuple_provenance[key]
        self._alias_carrier_keys = {key for key in self._alias_carrier_keys if key[0] != index}
        self._view_aliases = {key for key in self._view_aliases if key[0] != index}
        self._scopes.pop()
        self._decl_tokens.pop()

    def _define(self, name: Token, ty: Ty) -> None:
        if len(self._scopes) == 1 and name.lexeme in BUILTIN_NAMES:
            self._error(
                name,
                f"Can't redefine builtin '{name.lexeme}'.",
                code=Code.RESERVED_NAME,
            )

        self._scopes[-1][name.lexeme] = ty
        self._decl_tokens[-1][name.lexeme] = name
        index = len(self._scopes) - 1
        for key in [key for key in self._narrowings if key[0] == index and key[1] == name.lexeme]:
            del self._narrowings[key]
        for key in [key for key in self._dropped if key[0] == index and key[1] == name.lexeme]:
            del self._dropped[key]
        for key in [key for key in self._alias_sets if key[0] == index and key[1] == name.lexeme]:
            del self._alias_sets[key]
        for key in [
            key for key in self._tuple_provenance if key[0] == index and key[1] == name.lexeme
        ]:
            del self._tuple_provenance[key]
        self._alias_carrier_keys = {
            key
            for key in self._alias_carrier_keys
            if not (key[0] == index and key[1] == name.lexeme)
        }
        self._view_aliases = {
            key for key in self._view_aliases if not (key[0] == index and key[1] == name.lexeme)
        }

    def _find_decl(self, name: str) -> tuple[int, Ty] | None:
        for index in range(len(self._scopes) - 1, -1, -1):
            ty = self._scopes[index].get(name)
            if ty is not None:
                return index, ty

        return None

    def _suggest(self, name: str) -> str | None:
        """Nome visível mais próximo, determinístico (candidatos ordenados).

        Nomes mangled de módulo (`std$strings$trim`) ficam de fora: sugerir o símbolo
        interno seria pior do que não sugerir.
        """
        candidates: set[str] = set()
        for scope in self._scopes:
            candidates.update(key for key in scope if "$" not in key)
        candidates.update(key for key in self._predeclared_by_name if "$" not in key)
        matches = difflib.get_close_matches(name, sorted(candidates), n=1, cutoff=0.7)
        return matches[0] if matches else None

    def _undefined_help(self, name: str) -> str | None:
        suggestion = self._suggest(name)
        return f"did you mean '{suggestion}'?" if suggestion else None

    def _undefined_fixes(self, token: Token) -> tuple[Fix, ...]:
        suggestion = self._suggest(token.lexeme)
        if suggestion is None:
            return ()
        return (
            Fix(
                Applicability.UNSAFE,
                f"Replace with '{suggestion}'.",
                (
                    Edit(
                        span_of_token(token, self._reporter.file),
                        suggestion,
                    ),
                ),
            ),
        )

    def _later_global_in_deferred_body(self, name: Token) -> bool:
        """Recusa fatal: corpo diferido lendo global de topo declarado depois (#564/#574).

        Um corpo de função/método/lambda/default pode executar depois da declaração,
        mas o checker e o THIR não têm o slot quando analisam o corpo; o `E3003`
        rebaixável compilava um panic `R1003` divergente do tree. Aceitar exige
        análise de ordem de chamada/efeitos (CHK-P1.1, ADR-0175), então o erro é
        fatal em todo corpo diferido.
        """
        body = self._deferred_body
        if body is None:
            return False
        declaration = self._module_globals.get(name.lexeme)
        if declaration is None or name.lexeme in self._scopes[0]:
            return False
        kind, body_name = body
        if declaration.file == name.file and declaration.offset < name.offset:
            label = {
                "interface": f"interface '{body_name}'",
                "method": f"method '{body_name}'",
                "lambda": "lambda",
                "function": f"function '{body_name}'",
            }[kind]
            message = (
                f"Variable '{name.lexeme}' is not visible to the {label} that reads it; "
                "a deferred body only sees top-level globals declared before the "
                "declaration that contains it."
            )
            help_text = "Declare the global before the body (or its containing declaration)."
        elif kind == "interface":
            after = f"interface '{body_name}'"
            advice = "declare it before the interface so the default body can read it."
            message = f"Variable '{name.lexeme}' is declared after {after}; {advice}"
            help_text = "A deferred body can run after a later top-level declaration."
        elif kind == "method":
            after = f"method '{body_name}'"
            advice = "declare it before the method so the body can read it."
            message = f"Variable '{name.lexeme}' is declared after {after}; {advice}"
            help_text = "A deferred body can run after a later top-level declaration."
        elif kind == "lambda":
            after = "the lambda"
            advice = "declare it before the lambda so its body can read it."
            message = f"Variable '{name.lexeme}' is declared after {after}; {advice}"
            help_text = "A deferred body can run after a later top-level declaration."
        else:
            after = f"function '{body_name}'"
            advice = "declare it before the function so the body can read it."
            message = f"Variable '{name.lexeme}' is declared after {after}; {advice}"
            help_text = "A deferred body can run after a later top-level declaration."
        self._error(
            name,
            message,
            code=Code.UNDEFINED_NAME,
            help=help_text,
            label_tokens=((declaration, "declared here"),),
        )
        return True

    def _lookup(self, name: Token) -> Ty:
        found = self._find_decl(name.lexeme)
        if found is None:
            predeclared = self._predeclared_by_name.get(name.lexeme)
            if predeclared is not None and self._function_depth > 0:
                return self._function_value_type(name.lexeme, predeclared)

            if self._later_global_in_deferred_body(name):
                return ERROR
            self._error(
                name,
                f"Undefined variable '{name.lexeme}'.",
                code=Code.UNDEFINED_NAME,
                lowerable=True,
                help=self._undefined_help(name.lexeme),
                fixes=self._undefined_fixes(name),
            )
            return ERROR

        index, declared = found
        narrowed = self._narrowings.get((index, name.lexeme, ()))
        # O domínio literal é interno: a leitura de expressão sempre enxerga o base.
        return erase_literals(narrowed) if narrowed is not None else declared

    def _lookup_declared(self, name: Token) -> Ty:
        found = self._find_decl(name.lexeme)
        if found is None:
            if self._later_global_in_deferred_body(name):
                return ERROR
            self._error(
                name,
                f"Undefined variable '{name.lexeme}'.",
                code=Code.UNDEFINED_NAME,
                lowerable=True,
                help=self._undefined_help(name.lexeme),
                fixes=self._undefined_fixes(name),
            )
            return ERROR

        return found[1]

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

    def _call_may_run_user_code(self, expr: Call) -> bool:
        """A chamada pode escrever estado observável pelo chamador?

        Nativas puras atuais e métodos de `List`/`Map` mantêm o comportamento anterior;
        para chamadas de usuário, consulta o resumo conservador `escreve_heap` (#519).
        Só alvos diretos já checados e provadamente puros preservam refinos; escritor,
        construtor, valor de função/lambda/callback/`Any`, dispatch com override ou
        função desconhecida/ainda não checada ainda invalidam.
        """
        callee = self.types.get(expr.callee)
        if isinstance(callee, NativeFnTy):
            return False
        if isinstance(expr.callee, Get):
            receiver = self.types.get(expr.callee.object)
            if isinstance(receiver, (ListTy, MapTy)):
                return False
        return self._call_writes_heap(expr, callee)

    def _call_writes_heap(self, expr: Call, callee: Ty | None = None) -> bool:
        """A chamada pode escrever estado observável (`escreve_heap`, #519)?

        O resumo é consultado só para alvos diretos de usuário já checados; alvo
        desconhecido, valor de função/lambda/callback, construtor, dispatch virtual
        com implementação ausente/escritora e função ainda não checada contam como
        escritores. Nativas puras atuais (`NativeFnTy`) e métodos não mutadores de
        `List`/`Map` continuam sem efeito; `push`/`pop`/`remove` são escritores.
        """
        if callee is None:
            callee = self.types.get(expr.callee)
        if isinstance(callee, NativeFnTy):
            return False
        node = expr.callee
        if isinstance(node, Variable):
            if self._direct_class_init(node) is not None:
                return True
            direct = self._direct_function_callees(node)
            if direct is None:
                return True
            return any(self._heap_effects.get(fn, True) for fn in direct)
        if isinstance(node, Get):
            receiver = self.types.get(node.object)
            method = node.name.lexeme
            if isinstance(receiver, (ListTy, MapTy)):
                return method in ("push", "pop", "remove")
            if isinstance(receiver, (ClassTy, InterfaceTy)):
                dispatched = self._dispatch_methods(receiver, method)
                concrete = [fn for fn in dispatched if not getattr(fn, "abstract", False)]
                if not concrete:
                    return True
                return any(self._heap_effects.get(fn, True) for fn in concrete)
            return True
        return True

    def _record_call_heap_effect(self, expr: Call, callee: Ty) -> None:
        """Acumula o efeito da chamada no corpo corrente, sem trabalho se já escreve."""
        if not self._heap_frames:
            return
        frame = self._heap_frames[-1]
        if frame.writes:
            return
        if self._call_writes_heap(expr, callee):
            frame.writes = True

    def _mark_heap_effect(self) -> None:
        if self._heap_frames:
            self._heap_frames[-1].writes = True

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
        self._heap_effects[frame.function] = (
            self._heap_effects.get(frame.function, False) or frame.writes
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
        if not 0 <= index < len(self._decl_tokens):
            return False
        tokens = self._decl_tokens[index]
        return tokens.get(key[1]) in self._captured_mutables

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

    def _invalidate_members(self, *, reason: str = "call", token: Token | None = None) -> None:
        """Chamada que pode rodar código do usuário derruba todo refino de campo/índice.

        Sem aliasing não dá para saber o que ela mutou; refinos de variáveis continuam
        (ADR-0045, ADR-0141)."""
        self._record_invalidation(Invalidation("members"))
        for key in [key for key in self._narrowings if key[2]]:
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
            return ty.element is not ANY
        if isinstance(ty, MapTy):
            return ty.key is not ANY or ty.value is not ANY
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
            found = self._find_decl(expr.name.lexeme)
            if found is None:
                return False
            value = self._narrowings.get((found[0], expr.name.lexeme, ()))
            return isinstance(value, CastViewTy) and not value.stale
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
            found = self._find_decl(expr.name.lexeme)
            if found is None:
                return set()
            key = (found[0], expr.name.lexeme, ())
            result = set(self._alias_sets.get(key, set()))
            if self._is_mutable_container(found[1]) or found[1] is ANY:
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
            found = self._find_decl(expr.name.lexeme)
            if found is None:
                return None
            return self._tuple_provenance.get((found[0], expr.name.lexeme, ()))
        if isinstance(expr, Call) and isinstance(ty, TupleTy):
            return self._expr_provenance(expr, ty)
        if isinstance(expr, Index) and isinstance(ty, TupleTy):
            return self._expr_provenance(expr, ty)
        if isinstance(expr, TupleLiteral) and isinstance(ty, TupleTy):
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
        if view:
            self._cast_view_nodes.add(expr)
            self._cast_view_aliases[expr] = aliases
        if view or any(child.aliases for child in selected):
            self._alias_carrier_nodes.add(expr)

    def _expr_provenance(self, expr: Expr, ty: Ty | None) -> _PatternSource:
        while isinstance(expr, Grouping):
            expr = expr.expression
        if isinstance(expr, Variable):
            found = self._find_decl(expr.name.lexeme)
            if found is not None:
                key = (found[0], expr.name.lexeme, ())
                stored = self._tuple_provenance.get(key)
                if stored is not None:
                    return stored
        aliases = frozenset(self._expr_alias_keys(expr))
        view = ty is not None and self._is_mutable_container(ty) and self._is_view_expr(expr)
        if isinstance(expr, TupleLiteral) and isinstance(ty, TupleTy):
            children = tuple(
                self._expr_provenance(element, item)
                for element, item in zip(expr.elements, ty.items, strict=False)
            )
            return _PatternSource(view=False, aliases=aliases, children=children)
        if isinstance(expr, Call) and isinstance(ty, TupleTy):
            prov = self._call_return_provenance(expr)
            if prov.children is not None:
                children = tuple(self._return_child_source(expr, child) for child in prov.children)
                return _PatternSource(view=False, aliases=aliases, children=children)
        if isinstance(expr, Index) and isinstance(ty, TupleTy):
            obj_ty = self.types.get(expr.object)
            source = (
                self._tuple_source_for_expr(expr.object, obj_ty)
                if isinstance(obj_ty, TupleTy)
                else None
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
                )
            return _PatternSource(view=False, aliases=aliases)
        return _PatternSource(view=view, aliases=aliases)

    def _return_child_source(self, expr: Call, child: _ReturnProvenance) -> _PatternSource:
        """Converte a proveniência de um filho de tupla retornada em `_PatternSource`."""
        aliases: set[RefinementKey] = set()
        for index in child.params:
            if index < len(expr.arguments):
                aliases.update(self._expr_alias_keys(expr.arguments[index]))
        children: tuple[_PatternSource, ...] | None = None
        if child.children is not None:
            children = tuple(self._return_child_source(expr, sub) for sub in child.children)
        return _PatternSource(
            view=child.view,
            aliases=frozenset(aliases),
            children=children,
        )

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
            self._mark_view_binding(key, ty)
        if source.aliases:
            self._alias_sets[key] = set(source.aliases)
            self._alias_carrier_keys.add(key)
            if source.view:
                self._view_aliases.update(source.aliases)
        if source.children is not None:
            self._tuple_provenance[key] = source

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
        found = self._find_decl(expr.name.lexeme)
        if found is None:
            return False
        return (found[0], expr.name.lexeme, ()) in self._view_aliases

    def _is_alias_carrier_expr(self, expr: Expr) -> bool:
        while isinstance(expr, Grouping):
            expr = expr.expression
        if self._is_view_expr(expr):
            return True
        if isinstance(expr, Variable):
            found = self._find_decl(expr.name.lexeme)
            if found is None:
                return False
            key = (found[0], expr.name.lexeme, ())
            return (
                key in self._view_aliases
                or key in self._alias_carrier_keys
                or bool(self._alias_sets.get(key))
            )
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
        if ty is ANY:
            self._alias_carrier_keys.add(key)
            return
        if (self._is_mutable_container(ty) or isinstance(ty, (TupleTy, UnionTy))) and (
            self._is_alias_carrier_expr(expr) or bool(self._expr_alias_keys(expr))
        ):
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

    def _view_mutation_error(self, token: Token, ty: Ty) -> None:
        self._error(
            token,
            f"Can't mutate a container obtained by casting from `Any` to {display(ty)}; "
            "copy it into a fresh container first.",
            code=Code.ANY_ACCESS,
            lowerable=False,
        )

    def _after_call_effects(self, expr: Call, token: Token, result: Ty | None = None) -> None:
        """Efeitos de escrita observáveis após uma chamada (invalidação de flow)."""
        self._mark_call_result(expr, result)
        callee = expr.callee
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
    ) -> None:
        """Reporta erro de tipo.

        `lowerable=True` para os erros que o interpretador também levantaria em runtime
        (operandos de tipo errado): o backend os rebaixa a panic site (ADR-0031). No modo
        gradual, anotação ausente vira aviso: o tipo já caiu para `Any` e o programa roda.
        """
        if self._predeclaring:
            # Assinaturas são pré-declaradas sem diagnóstico: a passagem real reporta.
            return
        if self._warn_only:
            self._reporter.warning(
                token,
                message,
                code=code,
                notes=notes,
                help=help,
                label_tokens=label_tokens,
                fixes=fixes,
            )
            return
        if self._gradual and code is Code.MISSING_ANNOTATION:
            if self._warn_missing:
                self._reporter.warning(
                    token,
                    message,
                    code=code,
                    notes=notes,
                    help=help,
                    label_tokens=label_tokens,
                    fixes=fixes,
                )
            return
        self._reporter.error(
            token,
            message,
            code=code,
            lowerable=lowerable,
            notes=notes,
            help=help,
            label_tokens=label_tokens,
            fixes=fixes,
        )

    def _mismatch_message(self, expected: Ty, actual: Ty) -> str:
        if (
            isinstance(expected, ClassTy)
            and isinstance(actual, ClassObjectTy)
            and expected.name == actual.name
        ):
            return f"Expected an instance of {expected.name}, found the class {actual.name}."
        if isinstance(expected, FnTy) and isinstance(actual, ClassObjectTy):
            # ADR-0150: objeto de classe não é valor de função; não há coerção
            # implícita nem `Type[C]` para recuperar a forma chamável.
            return (
                f"Expected a function {display(expected)}, found the class {actual.name}. "
                f"Class objects aren't function values; drop the annotation or wrap the "
                f"construction in a function."
            )
        if isinstance(expected, ClassObjectTy) and actual is ANY:
            return f"Expected the class object {expected.name}, found `Any`."
        if expected is FLOAT and actual is INT:
            return "Expected Float, found Int. Write `2.0` or use `2 as Float`."

        return f"Expected {display(expected)}, found {display(actual)}."

    def _any_cast_help(self, expected: Ty, actual: Ty) -> str | None:
        if isinstance(expected, ClassObjectTy) and actual is ANY:
            # ADR-0044/0150: o rebinding só aceita um objeto de classe convertido
            # explicitamente; não existe `as` para recuperar classe de um `Any`
            # arbitrário (#247).
            return (
                "A class slot can only be rebound from a class object cast to `Any` "
                "(`Base = OtherBase as Any`)."
            )
        if actual is ANY and expected is not ANY and expected is not ERROR:
            return "Use an explicit `as` cast to narrow `Any` before using it here."
        return None

    def _assignable_value(self, expected: Ty, actual: Ty, expr: Expr) -> bool:
        """`assignable` com a exceção de rebinding de classe (ADR-0044/0150).

        Um slot de objeto de classe aceita `Any` apenas quando o valor é um objeto de
        classe convertido explicitamente (`Base = OtherBase as Any`, ADR-0044). Um
        `Any` arbitrário faria o binário guardar num slot `CLASS` um payload que não é
        descritor — o tree-walk guardava o valor e os motores divergiam (#247).
        """
        if (
            isinstance(expected, ClassObjectTy)
            and actual is ANY
            and not self._is_class_object_cast(expr)
        ):
            return False
        return self._assignable(expected, actual)

    def _is_class_object_cast(self, expr: Expr) -> bool:
        """`X as Any` com `X` de tipo objeto de classe (o escape do ADR-0044)."""
        while isinstance(expr, Grouping):
            expr = expr.expression
        if not isinstance(expr, As) or self.types.get(expr) is not ANY:
            return False
        left = self.types.get(expr.left)
        return isinstance(left, ClassObjectTy) or (
            isinstance(left, UnionTy)
            and all(isinstance(member, ClassObjectTy) for member in left.members)
        )

    def _provenance_notes(self, expression: Expr, token: Token) -> tuple[str, ...]:
        """Nota de proveniência do valor, se a expressão tem nome/caminho.

        O diagnóstico costuma apontar o *destino* (nome da variável, parêntese da
        chamada); a nota aponta de onde o valor veio (ADR-0099). Literais e
        expressões compostas ficam de fora: para eles a nota só repetiria o caret.
        """
        if self._source_index is None:
            return ()
        if not self._is_named_value(expression):
            return ()
        span = self._source_index.span_of(expression)
        if span is None:
            return ()
        if (token.offset or 0) == span.start:
            return ()
        text = self._source_index.text_of(span)
        line = self._source_index.line_of(span)
        if text is None or line is None:
            return ()
        snippet = " ".join(text.split())
        if not snippet:
            return ()
        if len(snippet) > 80:
            snippet = snippet[:77] + "..."
        return (f"the value comes from `{snippet}` (line {line})",)

    def _is_named_value(self, expression: Expr) -> bool:
        if isinstance(expression, Grouping):
            return self._is_named_value(expression.expression)
        return isinstance(expression, (Variable, Get, Index, Call))

    def _narrowing_notes(self, expression: Expr) -> tuple[str, ...]:
        """Explica por que o refino de um caminho não vale mais neste uso (ADR-0141).

        Quando o usuário estreita um caminho e um uso posterior volta ao tipo declarado,
        `E3025`/`E3007` sozinho não conta o que aconteceu. A nota nomeia a chamada/escrita
        que derrubou o refino, o tipo que ele tinha e a saída barata (`is`/`as` ou ligar o
        valor a um local).
        """
        key = self._refinement_path(expression)
        if key is None:
            return ()
        dropped = self._dropped.get(key)
        if dropped is None:
            return ()
        path = self._path_text(key)
        ty = display(dropped.ty)
        reason = DROP_REASON_TEXT.get(dropped.reason, DROP_REASON_TEXT["call"])
        where = f" on line {dropped.token.line}" if dropped.token is not None else ""
        if key[2]:
            fix = f"re-narrow with `is`/`as` or bind it to a local: `val v = {path} as {ty}`"
        else:
            fix = "re-check it (`is`/`!= nil`) or copy it to a local inside the guard"
        return (
            f"the refinement of `{path}` (was `{ty}`) was dropped by the {reason}{where}; {fix}",
        )

    def _path_text(self, key: RefinementKey) -> str:
        """Caminho legível da chave de refinamento (`h.x`, `xs[0]`, `m["k"]`)."""
        text = key[1]
        for kind, value in key[2]:
            if kind == "field":
                text += f".{value}"
            else:
                text += f"[{_index_literal_text(value)}]"
        return text

    def _argument_notes(self, call: Call | None, index: int, token: Token) -> tuple[str, ...]:
        if call is None or not 1 <= index <= len(call.arguments):
            return ()
        argument = call.arguments[index - 1]
        return self._provenance_notes(argument, token) + self._narrowing_notes(argument)

    def _argument_error(
        self,
        token: Token,
        index: int,
        expected: Ty,
        actual: Ty,
        *,
        call: Call | None = None,
        notes: tuple[str, ...] = (),
    ) -> None:
        """Um único ponto para argumento de tipo errado (código e proveniência)."""
        self._error(
            token,
            f"Argument {index}: {self._mismatch_message(expected, actual)}",
            code=Code.TYPE_MISMATCH,
            notes=self._argument_notes(call, index, token) + notes,
            help=self._any_cast_help(expected, actual),
        )

    def _record_origins(self, bindings: dict[TyVar, Ty], before: set[TyVar], index: int) -> None:
        """Marca como originário do argumento `index` cada `TyVar` ligado agora.

        `before` é o conjunto de vínculos no início da checagem do argumento; o que
        apareceu desde então nasceu dele. Vínculos de contexto (retorno esperado) já
        existiam e por isso nunca ganham origem de argumento.
        """
        if self._generic_bindings is not bindings or self._generic_origins is None:
            return
        for variable in bindings:
            if variable not in before and variable not in self._generic_origins:
                self._generic_origins[variable] = index

    def _origin_notes(self, template: Ty | None) -> tuple[str, ...]:
        """Explica de qual argumento veio o vínculo de um `TyVar` do template.

        `template` é o parâmetro **não substituído** (ex.: `T` mesmo quando o
        argumento é checado contra `Int`). Variáveis ligadas pelo contexto esperado
        não têm origem de argumento e ficam de fora — a nota apontaria o lugar errado.
        """
        if template is None or self._generic_bindings is None or self._generic_origins is None:
            return ()
        notes: list[str] = []
        seen: set[TyVar] = set()
        for variable in type_vars(template):
            if variable in seen:
                continue
            seen.add(variable)
            origin = self._generic_origins.get(variable)
            bound = self._generic_bindings.get(variable)
            if origin is None or bound is None:
                continue
            notes.append(
                f"Type parameter '{variable.name}' was inferred as {display(bound)} "
                f"from argument {origin}."
            )
        return tuple(notes)

    def _check_stmt(self, stmt: Stmt) -> None:
        stmt.accept(self)

    def _infer(self, expr: Expr) -> Ty:
        ty = expr.accept(self)
        self._publish(expr, ty)
        return ty

    def _publish(self, expr: Expr, ty: Ty) -> None:
        """Único ponto de publicação: `types` (fluxo) e `storage_types` (declarado).

        O THIR lê os dois mapas; um nó aceito sem entrada vira `ty=None` no contrato.
        Em `__debug__`, o assert pega a publicação esquecida na origem (issue #516).
        """
        # Fronteira de saída do checker: `types`/`storage_types` alimentam o THIR e não
        # podem carregar um domínio literal (ADR-0177).
        ty = erase_literals(ty)
        self.types[expr] = ty
        self.storage_types[expr] = self._storage_type(expr, ty)
        if __debug__:
            assert_published(expr, self.types, self.storage_types)

    def _storage_type(self, expr: Expr, flow: Ty) -> Ty:
        """Tipo declarado/representação, sem narrowing (ADR-0045)."""
        if isinstance(expr, Variable):
            found = self._find_decl(expr.name.lexeme)
            return found[1] if found is not None else flow
        if isinstance(expr, Get) and not expr.optional:
            obj = self._storage_object_type(expr.object)
            if isinstance(obj, ClassTy):
                field = self._find_field(obj.name, expr.name.lexeme)
                if field is not None:
                    return self._substitute(field.ty, self._class_bindings(obj))
        if isinstance(expr, Index):
            obj = self._storage_object_type(expr.object)
            if isinstance(obj, ListTy):
                return obj.element
            if isinstance(obj, MapTy):
                return obj.value
        return flow

    def _storage_object_type(self, expr: Expr) -> Ty | None:
        """Tipo declarado da expressão-base, mesmo quando o nó foi estreitado.

        `visit_get_expr` no caminho estreitado não infere o objeto; para a
        representação usamos a declaração da raiz. `visit_index_expr` publica o
        receptor e o índice porque o backend precisa do tipo do mapa/lista para
        baixar a leitura (issue #236)."""
        known = self.types.get(expr) or self.storage_types.get(expr)
        if known is not None:
            return non_nil(known)
        if isinstance(expr, Variable):
            found = self._find_decl(expr.name.lexeme)
            if found is not None:
                return non_nil(found[1])
        if isinstance(expr, This) and self._current_class is not None:
            return ClassTy(self._current_class.name, self._current_class.type_params)
        return None

    def _record_probe(
        self,
        expr: Expr,
        expected: Ty,
        site: str,
        token: Token | None = None,
    ) -> None:
        """Registra o tipo esperado no ponto de checagem (só com a env var ligada)."""
        instrumentation = self._instrumentation
        if instrumentation is None:
            return
        anchor = token if token is not None else self._expr_token(expr)
        instrumentation.record(expr, expected, site, anchor, self._reporter.file)

    def _record_argument_probe(
        self,
        expr: Call | None,
        index: int,
        expected: Ty,
        token: Token,
    ) -> None:
        if expr is None or self._instrumentation is None or index - 1 >= len(expr.arguments):
            return
        argument = expr.arguments[index - 1]
        anchor = self._expr_token(argument) or token
        self._record_probe(argument, expected, SITE_ARGUMENT, anchor)

    def _check(
        self,
        expr: Expr,
        expected: Ty,
        token: Token,
        *,
        notes: tuple[str, ...] = (),
        probe_site: str | None = None,
    ) -> Ty:
        if probe_site is not None:
            self._record_probe(expr, expected, probe_site, token)
        if isinstance(expr, Call):
            actual = self._infer_call(expr, expected, token)
            # A mesma regra de `visit_call_expr`: nativa pura não derruba refino de campo
            # (ADR-0144). Antes esta passagem invalidava mesmo `len(...)` em contexto
            # esperado, divergindo do caminho de `_infer`.
            self._after_call_effects(expr, expr.paren, result=actual)
            if actual is ERROR:
                return ERROR
            # `_check` não passa por `_infer`; o lowering lê o tipo de chamadas
            # esperadas (ex.: `return math.sqrt(x)`) daqui.
            self._publish(expr, actual)
            if not self._assignable_value(expected, actual, expr):
                self._error(
                    token,
                    self._mismatch_message(expected, actual),
                    code=Code.TYPE_MISMATCH,
                    notes=self._provenance_notes(expr, token) + self._narrowing_notes(expr),
                    help=self._any_cast_help(expected, actual),
                )
            return actual

        if isinstance(expr, Match):
            errors_before = self._reporter.error_count
            actual = self._match(expr, expected)
            self._publish(expr, actual)
            if actual is ERROR:
                return ERROR
            if (
                not self._assignable_value(expected, actual, expr)
                and self._reporter.error_count == errors_before
            ):
                self._error(
                    token,
                    self._mismatch_message(expected, actual),
                    code=Code.TYPE_MISMATCH,
                    notes=self._provenance_notes(expr, token) + self._narrowing_notes(expr),
                    help=self._any_cast_help(expected, actual),
                )
            return actual

        if isinstance(expr, ListLiteral):
            element = self._expected_element(expected)
            if element is not None:
                for item in expr.elements:
                    self._check(item, element, expr.bracket)

                # `_check` não passa por `_infer`; o lowering lê o tipo do literal
                # (inclusive o aninhado) daqui — sem isso a ausência vira erro interno
                # no THIR (issue #516).
                result: Ty = ListTy(element)
                self._publish(expr, result)
                return result

        if isinstance(expr, MapLiteral):
            entry_types = self._expected_map(expected)
            if entry_types is not None:
                key_ty, value_ty = entry_types
                for key, value in expr.entries:
                    self._check(key, key_ty, expr.brace)
                    self._check(value, value_ty, expr.brace)

                # Mesmo motivo do `ListLiteral`: o literal de mapa esperado também
                # precisa estar publicado para o THIR (issue #516).
                result = MapTy(key_ty, value_ty)
                self._publish(expr, result)
                return result

        if isinstance(expr, TupleLiteral):
            items = self._expected_tuple(expected)
            if items is not None:
                if len(items) != len(expr.elements):
                    self._error(
                        token,
                        f"Expected a tuple of {len(items)} elements, found {len(expr.elements)}.",
                        code=Code.TYPE_MISMATCH,
                    )
                    return ERROR

                for tuple_element, item_ty in zip(expr.elements, items, strict=True):
                    self._check(tuple_element, item_ty, expr.paren)

                # O lowering lê o tipo concreto da tupla (e do aninhamento) para
                # desestruturar; `_check` não passa por `_infer`, então publica aqui.
                result = TupleTy(items)
                self._publish(expr, result)
                return result

        if isinstance(expr, Lambda):
            actual = self._lambda_type(expr, self._expected_fn(expected))
            # O lowering precisa do tipo concreto da lambda contextual (ADR-0046);
            # `_check` não passa por `_infer`, então publica aqui.
            self._publish(expr, actual)
            if not self._assignable_value(expected, actual, expr):
                self._error(
                    token,
                    self._mismatch_message(expected, actual),
                    code=Code.TYPE_MISMATCH,
                    notes=self._provenance_notes(expr, token) + self._narrowing_notes(expr),
                    help=self._any_cast_help(expected, actual),
                )
                return ERROR

            return actual

        actual = self._infer(expr)
        if isinstance(actual, GenericFnTy):
            self._error(
                token,
                f"Generic function '{actual.name}' can't be used as a value yet; "
                "call it so its type arguments can be inferred.",
                code=Code.GENERIC_INFERENCE,
            )
            return ERROR
        if not self._assignable_value(expected, actual, expr):
            self._error(
                token,
                self._mismatch_message(expected, actual),
                code=Code.TYPE_MISMATCH,
                notes=self._provenance_notes(expr, token) + self._narrowing_notes(expr) + notes,
                help=self._any_cast_help(expected, actual),
            )

        return actual

    def _expected_enum(self, expected: Ty, name: str | None = None) -> EnumTy | None:
        """Enum esperado, direto ou como membro de uma união com o nome do construtor."""
        if isinstance(expected, EnumTy):
            return expected if name is None or expected.name == name else None
        if isinstance(expected, UnionTy):
            members = [
                member
                for member in expected.members
                if isinstance(member, EnumTy) and (name is None or member.name == name)
            ]
            if len(members) == 1:
                return members[0]
        return None

    def _enum_constructor_name(self, call: Call) -> str | None:
        """Nome do enum se `call` é `Enum.Variant(...)` e o base não está sombreado."""
        callee = call.callee
        if not isinstance(callee, Get) or not isinstance(callee.object, Variable):
            return None
        base = callee.object
        resolved = self._peek_type(base)
        if not isinstance(resolved, EnumObjectTy):
            return None
        info = self._enums.get(resolved.name)
        if info is None or callee.name.lexeme not in info.variants:
            return None
        return resolved.name

    def _expected_element(self, expected: Ty) -> Ty | None:
        if expected is ANY:
            return ANY
        if isinstance(expected, ListTy):
            return expected.element

        if isinstance(expected, UnionTy):
            lists = [member for member in expected.members if isinstance(member, ListTy)]
            if len(lists) == 1:
                return lists[0].element

        return None

    def _expected_tuple(self, expected: Ty) -> tuple[Ty, ...] | None:
        if isinstance(expected, TupleTy):
            return expected.items

        return None

    def _expected_map(self, expected: Ty) -> tuple[Ty, Ty] | None:
        if expected is ANY:
            return (ANY, ANY)
        if isinstance(expected, MapTy):
            return (expected.key, expected.value)

        if isinstance(expected, UnionTy):
            maps = [member for member in expected.members if isinstance(member, MapTy)]
            if len(maps) == 1:
                return (maps[0].key, maps[0].value)

        return None

    def _expected_fn(self, expected: Ty) -> FnTy | None:
        if isinstance(expected, FnTy):
            return expected
        if isinstance(expected, UnionTy):
            functions = [member for member in expected.members if isinstance(member, FnTy)]
            if len(functions) == 1:
                return functions[0]

        return None

    def _resolve_type(self, ty: Ty, token: Token) -> Ty:
        if isinstance(ty, ClassTy):
            parameter = self._lookup_type_param(ty.name)
            if parameter is not None:
                if ty.args:
                    self._error(
                        token,
                        f"Type parameter '{ty.name}' can't take type arguments.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                return parameter

            if ty.name in self._alias_targets:
                if ty.args:
                    self._error(
                        token,
                        f"Type alias '{ty.name}' isn't generic.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                return self._resolve_alias(ty.name, token)

            enum_info = self._enums.get(ty.name)
            if enum_info is not None:
                if enum_info.type_params:
                    if not ty.args:
                        self._error(
                            token,
                            f"Enum '{ty.name}' needs "
                            f"{len(enum_info.type_params)} type argument(s).",
                            code=Code.TYPE_ARGUMENTS,
                        )
                        return ERROR
                    if len(ty.args) != len(enum_info.type_params):
                        self._error(
                            token,
                            f"{ty.name} expects "
                            f"{len(enum_info.type_params)} type argument(s), "
                            f"got {len(ty.args)}.",
                            code=Code.TYPE_ARGUMENTS,
                        )
                        return ERROR
                    args = tuple(self._resolve_type(arg, token) for arg in ty.args)
                    if any(arg is ERROR for arg in args):
                        return ERROR
                    return EnumTy(ty.name, args)
                if ty.args:
                    self._error(
                        token,
                        f"Enum '{ty.name}' isn't generic.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                return EnumTy(ty.name)

            interface_info = self._interfaces.get(ty.name)
            if interface_info is not None:
                if ty.args:
                    self._error(
                        token,
                        f"Interface '{ty.name}' isn't generic.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                return InterfaceTy(ty.name)

            info = self._classes.get(ty.name)
            if info is None:
                self._error(token, f"Unknown type '{ty.name}'.", code=Code.UNKNOWN_TYPE)
                return ERROR

            if info.type_params:
                if not ty.args:
                    self._error(
                        token,
                        f"Class '{ty.name}' needs {len(info.type_params)} type "
                        "argument(s); annotate it as "
                        f"{ty.name}[...].",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR
                if len(ty.args) != len(info.type_params):
                    self._error(
                        token,
                        f"{ty.name} expects {len(info.type_params)} type "
                        f"argument(s), got {len(ty.args)}.",
                        code=Code.TYPE_ARGUMENTS,
                    )
                    return ERROR

                args = tuple(self._resolve_type(arg, token) for arg in ty.args)
                if any(arg is ERROR for arg in args):
                    return ERROR
                return ClassTy(ty.name, args)

            if ty.args:
                self._error(
                    token,
                    f"Class '{ty.name}' isn't generic.",
                    code=Code.TYPE_ARGUMENTS,
                )
                return ERROR

            return ty
        if isinstance(ty, ListTy):
            return ListTy(self._resolve_type(ty.element, token))
        if isinstance(ty, MapTy):
            key = self._resolve_type(ty.key, token)
            value = self._resolve_type(ty.value, token)
            if not self._valid_map_key(key):
                self._error(
                    token,
                    "Map keys must be String, Int or Bool.",
                    code=Code.INVALID_MAP,
                )
                key = ERROR
            return MapTy(key, value)
        if isinstance(ty, TupleTy):
            return TupleTy(tuple(self._resolve_type(item, token) for item in ty.items))
        if isinstance(ty, FnTy):
            return FnTy(
                tuple(self._resolve_type(param, token) for param in ty.params),
                self._resolve_type(ty.ret, token),
                ty.min_params,
                ty.variadic,
            )
        if isinstance(ty, UnionTy):
            return union(*(self._resolve_type(member, token) for member in ty.members))

        return ty

    def _valid_map_key(self, ty: Ty) -> bool:
        if ty is ANY or ty is ERROR or ty is STRING or ty is INT or ty is BOOL:
            return True
        if isinstance(ty, UnionTy):
            return all(self._valid_map_key(member) for member in ty.members)

        return False

    def _find_field(self, class_name: str, field_name: str) -> FieldBinding | None:
        return self._decls.find_field(class_name, field_name)

    def _find_method(self, class_name: str, method_name: str) -> FnTy | None:
        return self._decls.find_method(class_name, method_name)

    def _initializer(self, info: ClassInfo) -> FnTy | None:
        return self._decls.initializer(info)

    def _find_class_method(self, class_name: str | None, method_name: str) -> FnTy | None:
        return self._decls.find_class_method(class_name, method_name)

    def _is_subclass(self, actual: str, expected: str) -> bool:
        return self._decls.is_subclass(actual, expected)

    def _implements_interface(self, class_name: str, interface: str) -> bool:
        return self._decls.implements_interface(class_name, interface)

    def _interface_names(self, info: ClassInfo) -> list[str]:
        return self._decls.interface_names(info)

    def _assignable(self, expected: Ty, actual: Ty) -> bool:
        return self._types.assignable(expected, actual)

    def _assignable_fn(self, expected: FnTy, actual: FnTy) -> bool:
        return self._types.assignable_fn(expected, actual)

    def assignable_fn(self, expected: FnTy, actual: FnTy) -> bool:
        """Relação de função exposta ao tree-walk (ADR-0147)."""
        return self._types.assignable_fn(expected, actual)

    def _unify(self, expected: Ty, actual: Ty, bindings: dict[TyVar, Ty], token: Token) -> bool:
        return self._types.unify(expected, actual, bindings, token)

    def _substitute(self, ty: Ty, bindings: dict[TyVar, Ty]) -> Ty:
        return self._types.substitute(ty, bindings)

    def _occurs(self, variable: TyVar, ty: Ty, bindings: dict[TyVar, Ty]) -> bool:
        return self._types.occurs(variable, ty, bindings)

    def _has_any_type_var(self, ty: Ty) -> bool:
        return self._types.has_any_type_var(ty)

    def _unbound_type_vars(self, ty: Ty, variables: tuple[TyVar, ...]) -> list[TyVar]:
        return self._types.unbound_type_vars(ty, variables)

    def _contains_type_var(self, ty: Ty) -> bool:
        return self._types.contains_type_var(ty)

    def _contains_any_type_var(self, ty: Ty, variables: tuple[TyVar, ...]) -> bool:
        return self._types.contains_any_type_var(ty, variables)

    def _satisfies_bound(self, actual: Ty, bound: str) -> bool:
        return self._types.satisfies_bound(actual, bound)

    def _is_test_subtype(self, actual: Ty, expected: Ty) -> bool:
        return self._types.is_test_subtype(actual, expected)

    def _intersect_types(self, left: Ty, right: Ty) -> Ty:
        return self._types.intersect_types(left, right)

    def _numeric(self, ty: Ty, token: Token) -> Ty:
        if ty is ANY:
            return ANY
        if ty is INT or ty is FLOAT:
            return ty
        if isinstance(ty, TyVar):
            if "Num" in ty.bounds:
                return ty
            if ty.bounds:
                self._error(
                    token,
                    f"Type parameter '{ty.name}' needs a 'Num' constraint.",
                    code=Code.INVALID_OPERANDS,
                )
                return ERROR
            self._error(
                token,
                "Operands must be numbers.",
                code=Code.INVALID_OPERANDS,
                lowerable=True,
            )
            return ERROR

        self._error(
            token,
            "Operands must be numbers.",
            code=Code.INVALID_OPERANDS,
            lowerable=True,
        )
        return ERROR

    def _promote(self, left: Ty, right: Ty, token: Token) -> Ty:
        if left is ANY or right is ANY:
            return ANY
        if left is ERROR or right is ERROR:
            return ERROR
        if isinstance(left, TyVar) or isinstance(right, TyVar):
            if (
                isinstance(left, TyVar)
                and isinstance(right, TyVar)
                and left == right
                and "Num" in left.bounds
            ):
                return left
            self._error(
                token,
                "Operands must be the same type parameter constrained by 'Num'.",
                code=Code.INVALID_OPERANDS,
            )
            return ERROR
        if left is FLOAT or right is FLOAT:
            return FLOAT

        return INT

    # --- statements ---

    def visit_block_stmt(self, stmt: Block) -> None:
        self._begin_scope()
        try:
            self._check_sequence(stmt.statements)
        finally:
            self._end_scope()

    def _check_sequence(self, statements: list[Stmt]) -> None:
        """Checa uma sequência; depois de um terminador o código não muda o estado.

        O código inalcançável continua sendo checado (diagnósticos permanecem), mas não
        contribui para o estado de saída (ADR-0141).
        """
        terminated = False
        for statement in statements:
            if terminated:
                saved = dict(self._narrowings)
                self._check_stmt(statement)
                self._narrowings = saved
                continue
            self._check_stmt(statement)
            terminated = self._terminates(statement)

    def visit_import_stmt(self, stmt: Import) -> None:
        return

    def visit_enum_stmt(self, stmt: EnumDecl) -> None:
        name = stmt.name.lexeme
        if name in BUILTIN_NAMES:
            self._error(
                stmt.name,
                f"Can't redefine builtin '{name}'.",
                code=Code.RESERVED_NAME,
            )
        if name in BUILTIN_CONSTRAINTS:
            self._error(
                stmt.name,
                f"Can't redefine builtin constraint '{name}'.",
                code=Code.RESERVED_NAME,
            )

        info = self._enums.get(name)
        if info is None:
            params, param_names = self._declare_type_params(stmt.type_params)
            info = EnumInfo(name, params, param_names)
            self._enums[name] = info

        if len(self._scopes) > 1 or self._function_depth > 0:
            self._error(
                stmt.name,
                "Enums must be declared at top level.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

        info.variants.clear()
        self._define(stmt.name, EnumObjectTy(name))
        self._push_type_params(info.type_param_names, info.type_params)
        try:
            seen: set[str] = set()
            for variant in stmt.variants:
                variant_name = variant.name.lexeme
                if variant_name in seen:
                    self._error(
                        variant.name,
                        f"Variant '{variant_name}' is already declared.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                    continue
                seen.add(variant_name)

                payload = tuple(self._resolve_type(item, variant.name) for item in variant.payload)
                info.variants[variant_name] = EnumVariantInfo(variant_name, payload, variant.name)
        finally:
            self._pop_type_params()

    def visit_interface_stmt(self, stmt: Interface) -> None:
        name = stmt.name.lexeme
        if name in BUILTIN_NAMES:
            self._error(
                stmt.name,
                f"Can't redefine builtin '{name}'.",
                code=Code.RESERVED_NAME,
            )
        if name in BUILTIN_CONSTRAINTS:
            self._error(
                stmt.name,
                f"Can't redefine builtin constraint '{name}'.",
                code=Code.RESERVED_NAME,
            )

        if name in self._classes or name in self._enums:
            self._error(
                stmt.name,
                f"Name '{name}' is already declared as a class or enum.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

        if len(self._scopes) > 1 or self._function_depth > 0:
            self._error(
                stmt.name,
                "Interfaces must be declared at top level.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

        info = self._interfaces.get(name)
        if info is None:
            info = InterfaceInfo(name)
            self._interfaces[name] = info

        info.declared = True
        info.methods.clear()
        info.method_tokens.clear()
        info.defaults.clear()

        for method in stmt.methods:
            method_name = method.name.lexeme
            if method_name == "init":
                self._error(
                    method.name,
                    "Interfaces can't declare 'init'.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            if method_name in info.methods:
                self._error(
                    method.name,
                    f"Method '{method_name}' is already declared in interface '{name}'.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue

            signature = self._signature(method, is_init=False, allow_type_params=False).fn
            self.function_types[method] = signature
            info.methods[method_name] = signature
            info.method_tokens[method_name] = method.name
            info.defaults[method_name] = not method.abstract

        enclosing = self._current_interface
        self._current_interface = info
        try:
            for method in stmt.methods:
                if method.abstract:
                    continue
                body_signature: FnTy | None = info.methods.get(method.name.lexeme)
                if body_signature is None:
                    continue
                self._check_function_body(
                    method,
                    body_signature,
                    None,
                    is_init=False,
                    interface_info=info,
                )
        finally:
            self._current_interface = enclosing

    def visit_class_stmt(self, stmt: Class) -> None:
        name = stmt.name.lexeme
        if name in BUILTIN_NAMES:
            self._error(
                stmt.name,
                f"Can't redefine builtin '{name}'.",
                code=Code.RESERVED_NAME,
            )
        if name in BUILTIN_CONSTRAINTS:
            self._error(
                stmt.name,
                f"Can't redefine builtin constraint '{name}'.",
                code=Code.RESERVED_NAME,
            )

        superclass_token = stmt.superclass.name if stmt.superclass is not None else None
        superclass = superclass_token.lexeme if superclass_token is not None else None

        if superclass_token is not None and superclass not in self._classes:
            self._error(
                superclass_token,
                f"Unknown superclass '{superclass}'.",
                code=Code.UNKNOWN_TYPE,
            )
        if stmt.superclass is not None and superclass in self._classes:
            # A leitura da superclasse é um `Variable` e vale um objeto de classe; o
            # checker só consumia o lexema e deixava o nó fora dos mapas (#557).
            assert superclass is not None
            self._publish(stmt.superclass, ClassObjectTy(superclass))
        # A class declared inside a function is created when the function runs, not in
        # the flattened order, so its superclass is not constrained by that order.
        if (
            superclass_token is not None
            and superclass is not None
            and superclass != name
            and self._function_depth == 0
        ):
            declared_superclass = self._classes.get(superclass)
            if declared_superclass is not None and not declared_superclass.declared:
                self._error(
                    _short_token(superclass_token),
                    f"Superclass '{_short_name(superclass)}' must be declared before "
                    f"class '{_short_name(name)}'.",
                    code=Code.DECLARATION_ORDER,
                )

        info = self._classes.get(name)
        if info is None:
            params, param_names = self._declare_type_params(stmt.type_params)
            info = ClassInfo(
                name,
                superclass,
                type_params=params,
                type_param_names=param_names,
            )
            self._classes[name] = info
            self._define(stmt.name, ClassObjectTy(name))

        info.superclass = superclass
        if superclass is not None:
            super_info = self._classes.get(superclass)
            if super_info is not None and super_info.type_params:
                assert superclass_token is not None
                self._error(
                    superclass_token,
                    "Generic superclasses aren't supported yet; inherit from a non-generic class.",
                    code=Code.GENERIC_UNSUPPORTED,
                )

        interfaces: list[str] = []
        for token in stmt.implements:
            interface = self._interfaces.get(token.lexeme)
            if interface is None:
                self._error(
                    token,
                    f"Unknown interface '{token.lexeme}'.",
                    code=Code.UNKNOWN_TYPE,
                )
                continue
            if not interface.declared:
                self._error(
                    _short_token(token),
                    f"Interface '{_short_name(token.lexeme)}' must be declared before "
                    f"class '{_short_name(name)}'.",
                    code=Code.DECLARATION_ORDER,
                )
                continue
            if token.lexeme in interfaces:
                self._error(
                    token,
                    f"Interface '{token.lexeme}' is already implemented.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
                continue
            interfaces.append(token.lexeme)
        info.interfaces = tuple(interfaces)

        own_interface_methods: set[str] = set()
        for interface_name in interfaces:
            interface = self._interfaces.get(interface_name)
            if interface is not None:
                own_interface_methods.update(interface.methods)

        enclosing = self._current_class
        self._current_class = info
        self._push_type_params(info.type_param_names, info.type_params)
        try:
            for field_decl in stmt.fields:
                field_name = field_decl.name.lexeme
                # Duplicata (mesma classe/herdada) é reportada pelo resolver.
                if superclass is not None and self._find_method(superclass, field_name) is not None:
                    self._error(
                        field_decl.name,
                        f"Field '{field_name}' conflicts with a method.",
                        code=Code.INVALID_OVERRIDE,
                    )
                elif field_name in own_interface_methods:
                    self._error(
                        field_decl.name,
                        f"Field '{field_name}' conflicts with an interface method.",
                        code=Code.INVALID_OVERRIDE,
                    )

                if field_decl.type_annotation is not None:
                    field_ty = self._storage_annotation(
                        self._resolve_type(field_decl.type_annotation, field_decl.name),
                        field_decl.name,
                        "Fields",
                    )
                elif field_decl.initializer is not None:
                    field_ty = self._infer(field_decl.initializer)
                    if field_decl.mutable and field_ty is NIL:
                        self._error(
                            field_decl.name,
                            f"Field '{field_decl.name.lexeme}' initialized with nil "
                            "needs a type annotation.",
                            code=Code.MISSING_ANNOTATION,
                        )
                        field_ty = ANY
                else:
                    self._error(
                        field_decl.name,
                        f"Field '{field_decl.name.lexeme}' needs a type annotation.",
                        code=Code.MISSING_ANNOTATION,
                    )
                    field_ty = ANY

                if field_decl.initializer is not None:
                    self._check(
                        field_decl.initializer,
                        field_ty,
                        field_decl.name,
                        probe_site=SITE_BINDING,
                    )

                info.fields[field_decl.name.lexeme] = FieldBinding(
                    field_ty, field_decl.mutable, field_decl.name
                )

            for method in stmt.methods:
                is_init = method.name.lexeme == "init"
                if (
                    superclass is not None
                    and self._find_field(superclass, method.name.lexeme) is not None
                ):
                    self._error(
                        method.name,
                        f"Method '{method.name.lexeme}' conflicts with a field.",
                        code=Code.INVALID_OVERRIDE,
                    )
                signature = self._signature(method, is_init=is_init, allow_type_params=False).fn
                self.function_types[method] = signature
                if is_init:
                    info.init = signature
                else:
                    info.methods[method.name.lexeme] = signature
                    info.method_tokens[method.name.lexeme] = method.name

            # From here on the class is part of the flattened program: its fields and
            # method signatures are known, so code that follows may use it.
            info.declared = True
            for method in stmt.methods:
                is_init = method.name.lexeme == "init"
                body_signature = info.init if is_init else info.methods.get(method.name.lexeme)
                assert body_signature is not None
                self._check_function_body(method, body_signature, info, is_init=is_init)

            self._check_field_initialization(stmt, info)
            self._check_interface_conformance(stmt, info)
        finally:
            self._pop_type_params()
            self._current_class = enclosing

    def _check_interface_conformance(self, stmt: Class, info: ClassInfo) -> None:
        if not info.interfaces:
            return

        providers: dict[str, list[str]] = {}
        for interface_name in self._interface_names(info):
            interface = self._interfaces.get(interface_name)
            if interface is None:
                continue
            for method_name in interface.methods:
                providers.setdefault(method_name, []).append(interface_name)

        for method_name, interface_names in providers.items():
            own = info.methods.get(method_name)
            inherited = (
                self._find_class_method(info.superclass, method_name) if own is None else None
            )

            if own is None and inherited is None and len(interface_names) > 1:
                self._error(
                    stmt.name,
                    f"Class '{info.name}' must override '{method_name}': "
                    f"interfaces {', '.join(repr(name) for name in interface_names)} "
                    "declare it.",
                    code=Code.INVALID_OVERRIDE,
                )
                continue

            for interface_name in info.interfaces:
                interface = self._interfaces.get(interface_name)
                if interface is None:
                    continue
                required = interface.methods.get(method_name)
                if required is None:
                    continue

                implementation = own if own is not None else inherited
                if implementation is not None:
                    # Interface exige assinatura exata na v1: a ABI do itab é a da
                    # interface, então covariância/contravariância de representação
                    # diferente não é segura no backend (ADR-0080).
                    if required != implementation:
                        token = info.method_tokens[method_name] if own is not None else stmt.name
                        self._error(
                            token,
                            f"Method '{method_name}' is incompatible with "
                            f"interface '{interface_name}': expected "
                            f"{display(required)}, found {display(implementation)}.",
                            code=Code.INVALID_OVERRIDE,
                        )
                    continue

                if interface.defaults.get(method_name):
                    continue

                self._error(
                    stmt.name,
                    f"Class '{info.name}' must implement method '{method_name}' "
                    f"of interface '{interface_name}'.",
                    code=Code.INVALID_OVERRIDE,
                )

    def _check_overrides(self) -> None:
        for info in self._classes.values():
            if info.superclass is None:
                continue

            for name, signature in info.methods.items():
                superclass_signature = self._find_method(info.superclass, name)
                if superclass_signature is None:
                    continue
                if not self._assignable(superclass_signature, signature):
                    token = info.method_tokens[name]
                    replacement = f"{name}_impl"
                    fix = Fix(
                        Applicability.UNSAFE,
                        f"Rename the method to '{replacement}'.",
                        (
                            Edit(
                                span_of_token(token, self._reporter.file),
                                replacement,
                            ),
                        ),
                    )
                    self._error(
                        token,
                        f"Method '{name}' is incompatible with the superclass "
                        f"method: expected {display(superclass_signature)}, "
                        f"found {display(signature)}.",
                        code=Code.INVALID_OVERRIDE,
                        fixes=(fix,),
                    )

    def _default_value(self, ty: Ty | None) -> str | None:
        if ty is None:
            return None
        if is_nilable(ty):
            return "nil"
        if ty is INT:
            return "0"
        if ty is FLOAT:
            return "0.0"
        if ty is BOOL:
            return "false"
        if ty is STRING:
            return '""'
        if isinstance(ty, ListTy):
            return "[]"
        if isinstance(ty, MapTy):
            return "{}"
        return None

    def _literal_type(self, expr: Expr) -> Ty | None:
        """Tipo exato de um default constante (literal/`-literal`), sem inferência."""
        if isinstance(expr, Grouping):
            return self._literal_type(expr.expression)
        if isinstance(expr, Literal):
            value = expr.value
            if isinstance(value, bool):
                return BOOL
            if isinstance(value, int):
                return INT
            if isinstance(value, float):
                return FLOAT
            if isinstance(value, str):
                return STRING
            return None
        if isinstance(expr, Unary) and expr.operator.type is TokenType.MINUS:
            inner = self._literal_type(expr.right)
            if inner is INT or inner is FLOAT:
                return inner
        return None

    def _return_literal_type(self, stmt: Function) -> Ty | None:
        """Tipo exato dos `return` do corpo, só quando todos são literais iguais.

        Funções aninhadas, classes e lambdas não contam: os `return` delas pertencem a
        outra assinatura. Sem `return`, o corpo cai em `nil`.
        """
        types: list[Ty] = []
        unsupported = False

        def walk(value: object) -> None:
            nonlocal unsupported
            if isinstance(value, Token):
                return
            if isinstance(value, (Function, Class, Lambda)):
                return
            if isinstance(value, Return):
                if value.value is None:
                    types.append(NIL)
                else:
                    ty = self._literal_type(value.value)
                    if ty is None:
                        unsupported = True
                    else:
                        types.append(ty)
                return
            if is_dataclass(value) and not isinstance(value, type):
                for item in fields(value):
                    walk(getattr(value, item.name))
                return
            if isinstance(value, (list, tuple)):
                for item in value:
                    walk(item)

        for inner in stmt.body:
            walk(inner)
        if unsupported or not types:
            return None if unsupported else NIL
        if any(ty != types[0] for ty in types):
            return None
        if types[0] is not NIL and not self._body_always_returns(stmt.body):
            return None
        return types[0]

    def _annotation_fix(
        self,
        token: Token | None,
        ty: Ty | None,
        *,
        prefix: str,
        public: bool,
    ) -> tuple[Fix, ...]:
        """Fix de anotação só quando o tipo é exato; nunca com `Any`/type var."""
        if token is None or ty is None or ty in (ANY, ERROR):
            return ()
        if isinstance(ty, TyVar) or self._has_any_type_var(ty):
            return ()
        span = span_of_token(token, self._reporter.file)
        point = Span(span.file, span.end, span.end)
        rendered = display(ty)
        message = (
            f"Add return type '{rendered}'."
            if prefix.strip().startswith("->")
            else f"Annotate as '{rendered}'."
        )
        return (
            Fix(
                Applicability.UNSAFE if public else Applicability.SAFE,
                message,
                (Edit(point, prefix + rendered),),
            ),
        )

    def _initialization_fixes(
        self,
        stmt: Class,
        info: ClassInfo,
        field: Field,
        *,
        initializer: Function | None,
        normal: set[str] | None,
        returns: list[set[str]],
    ) -> tuple[Fix, ...]:
        name = field.name.lexeme
        binding = info.fields.get(name)
        field_ty = None if binding is None else binding.ty
        fixes: list[Fix] = []
        normal_missing = normal is not None and name not in normal
        return_missing = any(name not in state for state in returns)
        if normal_missing and not return_missing and field_ty is not None and field_ty is not ERROR:
            if initializer is None:
                if not self._super_has_init(info):
                    fix = self._generate_init_fix(stmt, name, field_ty)
                    if fix is not None:
                        fixes.append(fix)
            elif not self._has_top_level_binding(initializer.body, name):
                param = next(
                    (
                        candidate
                        for candidate in initializer.params
                        if candidate.name.lexeme == name
                    ),
                    None,
                )
                ever_assigned = self._ever_assigned(initializer.body, name)
                if param is not None:
                    if (
                        not ever_assigned
                        and not self._param_reassigned(initializer.body, name)
                        and self._param_assignable(info, initializer, param, field_ty)
                    ):
                        fix = self._wire_parameter_fix(stmt, initializer, name)
                        if fix is not None:
                            fixes.append(fix)
                elif not ever_assigned:
                    fix = self._add_parameter_fix(stmt, initializer, name, field_ty)
                    if fix is not None:
                        fixes.append(fix)
        default = self._default_value(field.type_annotation)
        if default is not None and field.end is not None:
            fixes.append(self._default_initialization_fix(field, default))
        return tuple(fixes)

    def _class_indent(self, stmt: Class) -> int:
        token = stmt.keyword if stmt.keyword is not None else stmt.name
        return max(0, (token.column or 1) - 1)

    def _insertion_span(self, token: Token) -> Span:
        span = span_of_token(token, self._reporter.file)
        return Span(span.file, span.start, span.start)

    def _param_end_span(self, param: Param) -> Span:
        # Called only for the last parameter of a signature without optional
        # parameters, so the default branch is unreachable here.
        file = self._reporter.file
        name_span = span_of_token(param.name, file)
        end = Position(
            name_span.start.line,
            (name_span.start.column or 1) + len(param.name.lexeme),
            (name_span.start.offset or 0) + len(param.name.lexeme),
        )
        if param.type_span is not None and (param.type_span.end.offset or 0) > (end.offset or 0):
            end = param.type_span.end
        return Span(file, end, end)

    def _default_initialization_fix(self, field: Field, default: str) -> Fix:
        assert field.end is not None
        span = span_of_token(field.end, self._reporter.file)
        point = span.start if field.end.lexeme == ";" else span.end
        at = Span(span.file, point, point)
        return Fix(
            Applicability.UNSAFE,
            f"Initialize with '{default}'.",
            (Edit(at, f" = {default}"),),
        )

    def _wire_parameter_fix(self, stmt: Class, initializer: Function, name: str) -> Fix | None:
        if initializer.end is None:
            return None
        at = self._insertion_span(initializer.end)
        base = self._class_indent(stmt)
        closing = base + 2
        if (initializer.end.column or 0) == closing + 1:
            # The brace starts its own line: the insertion point already sits after
            # the closing indent, so only the body line and the brace indent are new.
            text = " " * 2 + f"this.{name} = {name}" + "\n" + " " * closing
        else:
            # Empty `{}` or a statement sharing the brace line: start on a new line.
            text = "\n" + " " * (base + 4) + f"this.{name} = {name}" + "\n" + " " * closing
        return Fix(Applicability.SAFE, f"Wire parameter '{name}'.", (Edit(at, text),))

    def _generate_init_fix(self, stmt: Class, name: str, field_ty: Ty) -> Fix | None:
        if stmt.end is None:
            return None
        base = self._class_indent(stmt)
        text = (
            "\n"
            + " " * (base + 2)
            + f"fn init({name}: {display(field_ty)}) {{\n"
            + " " * (base + 4)
            + f"this.{name} = {name}\n"
            + " " * (base + 2)
            + "}\n"
            + " " * base
        )
        if (stmt.end.column or 0) == base + 1:
            span = span_of_token(stmt.end, self._reporter.file)
            start = Position(span.start.line, 1, (span.start.offset or 0) - base)
            at = Span(span.file, start, span.start)
        else:
            at = self._insertion_span(stmt.end)
        return Fix(Applicability.UNSAFE, f"Generate 'init' with '{name}'.", (Edit(at, text),))

    def _add_parameter_fix(
        self, stmt: Class, initializer: Function, name: str, field_ty: Ty
    ) -> Fix | None:
        if initializer.params_end is None:
            return None
        params = initializer.params
        if any(param.variadic for param in params):
            # A variadic init is already refused (E3012); inserting before `...`
            # would move the ellipsis and turn one error into two.
            return None
        first_optional = next(
            (index for index, param in enumerate(params) if param.default is not None),
            len(params),
        )
        rendered = display(field_ty)
        if first_optional < len(params):
            at = self._insertion_span(params[first_optional].name)
            text = f"{name}: {rendered}, "
        elif params:
            at = self._param_end_span(params[-1])
            text = f", {name}: {rendered}"
        else:
            at = self._insertion_span(initializer.params_end)
            text = f"{name}: {rendered}"
        wire = self._wire_parameter_fix(stmt, initializer, name)
        if wire is None:
            return None
        return Fix(
            Applicability.UNSAFE,
            f"Add parameter '{name}' and wire it.",
            (Edit(at, text), *wire.edits),
        )

    def _param_assignable(
        self, info: ClassInfo, initializer: Function, param: Param, field_ty: Ty
    ) -> bool:
        signature = info.init
        if signature is None:
            return False
        index = next(
            (
                position
                for position, candidate in enumerate(initializer.params)
                if candidate is param
            ),
            None,
        )
        if index is None or index >= len(signature.params):
            return False
        param_ty = signature.params[index]
        if param_ty is None or param_ty is ERROR:
            return False
        return self._assignable(field_ty, param_ty)

    def _super_has_init(self, info: ClassInfo) -> bool:
        seen: set[str] = set()
        name = info.superclass
        while name is not None and name not in seen:
            seen.add(name)
            parent = self._classes.get(name)
            if parent is None:
                return False
            if parent.init is not None:
                return True
            name = parent.superclass
        return False

    def _has_top_level_binding(self, body: list[Stmt], name: str) -> bool:
        for statement in body:
            if isinstance(statement, Var) and statement.name.lexeme == name:
                return True
            if isinstance(statement, Destructure) and any(
                token.lexeme == name for token in pattern_names(statement.pattern)
            ):
                return True
            if (
                isinstance(statement, (Function, Class, EnumDecl, Interface, TypeAlias))
                and statement.name.lexeme == name
            ):
                return True
        return False

    def _ever_assigned(self, body: list[Stmt], name: str) -> bool:
        found = False

        def walk(value: object) -> None:
            nonlocal found
            if found or isinstance(value, (Class, Token)):
                return
            if (
                isinstance(value, Set)
                and isinstance(value.object, This)
                and value.name.lexeme == name
            ):
                found = True
                return
            if is_dataclass(value) and not isinstance(value, type):
                for item in fields(value):
                    walk(getattr(value, item.name))
            elif isinstance(value, (list, tuple)):
                for item in value:
                    walk(item)

        walk(body)
        return found

    def _param_reassigned(self, body: list[Stmt], name: str) -> bool:
        found = False

        def walk(value: object) -> None:
            nonlocal found
            if found or isinstance(value, (Class, Token)):
                return
            if isinstance(value, Assign) and value.name.lexeme == name:
                found = True
                return
            if is_dataclass(value) and not isinstance(value, type):
                for item in fields(value):
                    walk(getattr(value, item.name))
            elif isinstance(value, (list, tuple)):
                for item in value:
                    walk(item)

        walk(body)
        return found

    def _check_field_initialization(self, stmt: Class, info: ClassInfo) -> None:
        required = {field.name.lexeme: field for field in stmt.fields if field.initializer is None}
        if not required:
            return

        initializer = next(
            (method for method in stmt.methods if method.name.lexeme == "init"),
            None,
        )
        assigned = {field.name.lexeme for field in stmt.fields if field.initializer is not None}
        if initializer is None:
            initial = set(assigned)
            returns: list[set[str]] = []
            for field in stmt.fields:
                if field.name.lexeme in required:
                    self._error(
                        field.name,
                        f"Field '{field.name.lexeme}' must be initialized.",
                        code=Code.MISSING_INITIALIZATION,
                        fixes=self._initialization_fixes(
                            stmt,
                            info,
                            field,
                            initializer=None,
                            normal=initial,
                            returns=returns,
                        ),
                    )
            return

        returns = []
        normal: set[str] | None = self._init_flow(initializer.body, set(assigned), returns)

        states = list(returns)
        if normal is not None:
            states.append(normal)

        missing: set[str] = set()
        for state in states:
            missing.update(name for name in required if name not in state)

        for field in stmt.fields:
            if field.name.lexeme in missing:
                self._error(
                    field.name,
                    f"Field '{field.name.lexeme}' must be initialized.",
                    code=Code.MISSING_INITIALIZATION,
                    fixes=self._initialization_fixes(
                        stmt,
                        info,
                        field,
                        initializer=initializer,
                        normal=normal,
                        returns=returns,
                    ),
                )

    def _init_flow(
        self, statements: list[Stmt], assigned: set[str], returns: list[set[str]]
    ) -> set[str] | None:
        current: set[str] | None = set(assigned)
        for statement in statements:
            if current is None:
                break
            current = self._init_stmt(statement, current, returns)

        return current

    def _init_stmt(
        self, stmt: Stmt, assigned: set[str], returns: list[set[str]]
    ) -> set[str] | None:
        if isinstance(stmt, Expression):
            self._mark_field_assignments(stmt.expression, assigned)
            return assigned
        if isinstance(stmt, Block):
            return self._init_flow(stmt.statements, set(assigned), returns)
        if isinstance(stmt, If):
            self._mark_field_assignments(stmt.condition, assigned)
            then_state = self._init_flow([stmt.then_branch], set(assigned), returns)
            if stmt.else_branch is None:
                else_state: set[str] | None = set(assigned)
            else:
                else_state = self._init_flow([stmt.else_branch], set(assigned), returns)

            if then_state is None:
                return else_state
            if else_state is None:
                return then_state
            return then_state & else_state
        if isinstance(stmt, While):
            self._mark_field_assignments(stmt.condition, assigned)
            self._init_flow([stmt.body], set(assigned), returns)
            return assigned
        if isinstance(stmt, ForIn):
            self._mark_field_assignments(stmt.iterable, assigned)
            self._init_flow([stmt.body], set(assigned), returns)
            return assigned
        if isinstance(stmt, Return):
            if stmt.value is not None:
                self._mark_field_assignments(stmt.value, assigned)
            returns.append(set(assigned))
            return None
        if isinstance(stmt, Var):
            if stmt.initializer is not None:
                self._mark_field_assignments(stmt.initializer, assigned)
            return assigned
        return assigned

    def _mark_field_assignments(self, expr: Expr | None, assigned: set[str]) -> None:
        if expr is None:
            return
        if isinstance(expr, Grouping):
            self._mark_field_assignments(expr.expression, assigned)
            return
        if isinstance(expr, Set) and isinstance(expr.object, This):
            assigned.add(expr.name.lexeme)
            self._mark_field_assignments(expr.value, assigned)

    def visit_expression_stmt(self, stmt: Expression) -> None:
        self._infer(stmt.expression)

    def visit_for_in_stmt(self, stmt: ForIn) -> None:
        iterable = self._infer(stmt.iterable)
        if not (
            iterable is RANGE
            or iterable is STRING
            or iterable is BYTES
            or isinstance(iterable, (ListTy, MapTy, TupleTy))
        ):
            # `iter`/`next` de tipo de usuário (ou `Any`/desconhecido) podem escrever.
            self._mark_heap_effect()
        element = self.element_type(iterable, stmt.name)

        if isinstance(iterable, (ClassTy, InterfaceTy)) or iterable is ANY:
            # Iterador de usuário pode mutar o que quiser: invalidação conservadora.
            self._invalidate_members(reason="iteration", token=stmt.name)
            self._invalidate_captured(token=stmt.name)
            self._stale_views(token=stmt.name)
        base = dict(self._narrowings)
        body_state: RefinementState = dict(base)
        context = LoopContext()
        self._loops.append(context)
        self._begin_scope()
        self._define(stmt.name, element)
        if self._is_mutable_container(element) and self._is_view_expr(stmt.iterable):
            self._mark_view_binding((len(self._scopes) - 1, stmt.name.lexeme, ()), element)
        try:
            self._check_stmt(stmt.body)
            body_state = dict(self._narrowings)
        finally:
            self._loops.pop()
            self._end_scope()
        # O corpo pode executar zero vezes; `break` concorre à saída (ADR-0141).
        self._narrowings = join_exits(base, body_state, *context.breaks)

    def element_type(self, iterable: Ty, token: Token) -> Ty:
        """Tipo do elemento de um iterável; checker e LSP (inlay hints) compartilham."""
        if iterable is ANY:
            return ANY
        if iterable is RANGE:
            return INT
        if iterable is STRING:
            return STRING
        if iterable is BYTES:
            return INT
        if isinstance(iterable, ListTy):
            return iterable.element
        if isinstance(iterable, MapTy):
            return iterable.key
        if isinstance(iterable, TupleTy):
            return union(*iterable.items)
        if isinstance(iterable, (ClassTy, InterfaceTy)):
            return self._iterator_element(iterable, token)

        self._error(
            token,
            "Can only iterate over a range, a list, a map or a string.",
            code=Code.INVALID_ITERATION,
        )
        return ERROR

    def _method_on_type(self, ty: Ty, name: str) -> FnTy | None:
        if isinstance(ty, ClassTy):
            method = self._find_method(ty.name, name)
            info = self._classes.get(ty.name)
            if method is not None and ty.args and info is not None and info.type_params:
                substituted = self._substitute(
                    method,
                    dict(zip(info.type_params, ty.args, strict=True)),
                )
                assert isinstance(substituted, FnTy)
                return substituted
            return method
        if isinstance(ty, InterfaceTy):
            interface_info = self._interfaces.get(ty.name)
            if interface_info is None:
                return None
            return interface_info.methods.get(name)

        return None

    def _iterator_element(self, iterable: Ty, token: Token) -> Ty:
        iter_method = self._method_on_type(iterable, "iter")
        if iter_method is None:
            self._error(
                token,
                f"'{display(iterable)}' is not iterable: define "
                "iter() returning an iterator with next() -> T?.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR
        if len(iter_method.params) != 0 or iter_method.min_params != 0:
            self._error(
                token,
                "iter() must take no arguments.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR

        iterator = iter_method.ret
        next_method = self._method_on_type(iterator, "next")
        if next_method is None:
            self._error(
                token,
                f"iter() must return an iterator with next() -> T?, found '{display(iterator)}'.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR
        if len(next_method.params) != 0 or next_method.min_params != 0:
            self._error(
                token,
                "next() must take no arguments.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR

        result = next_method.ret
        if not is_nilable(result):
            self._error(
                token,
                f"next() must return T?, found '{display(result)}'.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR
        element = non_nil(result)
        if element is ANY or element is NEVER:
            self._error(
                token,
                "next() must return T? with a concrete T.",
                code=Code.INVALID_ITERATION,
            )
            return ERROR
        return element

    def visit_function_stmt(self, stmt: Function) -> None:
        signature = self._signatures.get(stmt)
        if signature is None:
            signature = self._signature(stmt, is_init=False)

        if not signature.type_params:
            self.function_types[stmt] = signature.fn
        self._define(stmt.name, self._function_value_type(stmt.name.lexeme, signature))
        self._check_function_body(
            stmt,
            signature.fn,
            self._current_class,
            is_init=False,
            preserve_class=True,
            type_params=signature.type_params,
            type_param_names=signature.type_param_names,
        )

    def _signature(
        self, stmt: Function, *, is_init: bool, allow_type_params: bool = True
    ) -> FunctionSignature:
        names: tuple[str, ...] = ()
        variables: tuple[TyVar, ...] = ()

        if stmt.type_params and not allow_type_params:
            self._error(
                stmt.type_params[0],
                "Generic methods aren't supported yet.",
                code=Code.GENERIC_UNSUPPORTED,
            )
        elif stmt.type_params:
            variables, names = self._declare_type_params(stmt.type_params, stmt.type_param_bounds)

        type_params = variables
        type_param_names = names
        public = self._function_depth == 0
        self._push_type_params(type_param_names, type_params)
        try:
            param_types: list[Ty] = []
            minimum = 0
            variadic = False

            for index, param in enumerate(stmt.params):
                if param.variadic:
                    variadic = True
                    if index != len(stmt.params) - 1:
                        self._error(
                            param.name,
                            "Variadic parameter must be last.",
                            code=Code.INVALID_CHECKER_DECLARATION,
                        )
                    if param.default is not None:
                        self._error(
                            param.name,
                            "Variadic parameter can't have a default value.",
                            code=Code.INVALID_CHECKER_DECLARATION,
                        )
                    if param.type_annotation is None:
                        self._error(
                            param.name,
                            f"Variadic parameter '{param.name.lexeme}' needs a type annotation.",
                            code=Code.MISSING_ANNOTATION,
                        )
                        param_ty: Ty = ANY
                    else:
                        param_ty = self._storage_annotation(
                            self._resolve_type(param.type_annotation, param.name),
                            param.name,
                            "Parameters",
                        )
                    param_types.append(param_ty)
                    continue

                if param.type_annotation is None:
                    suggested = (
                        self._literal_type(param.default) if param.default is not None else None
                    )
                    self._error(
                        param.name,
                        f"Parameter '{param.name.lexeme}' needs a type annotation.",
                        code=Code.MISSING_ANNOTATION,
                        fixes=self._annotation_fix(
                            param.name,
                            suggested,
                            prefix=": ",
                            public=public,
                        ),
                    )
                    param_ty = ANY
                else:
                    param_ty = self._storage_annotation(
                        self._resolve_type(param.type_annotation, param.name),
                        param.name,
                        "Parameters",
                    )

                if param.default is not None:
                    self._check(param.default, param_ty, param.name)
                else:
                    minimum += 1

                param_types.append(param_ty)

            if is_init and variadic:
                self._error(
                    stmt.name,
                    "Variadic parameters aren't supported in 'init' yet.",
                    code=Code.GENERIC_UNSUPPORTED,
                )

            if is_init:
                if stmt.return_type is not None:
                    self._error(
                        stmt.name,
                        "Initializer can't declare a return type.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                assert self._current_class is not None
                return_ty: Ty = ClassTy(self._current_class.name, self._current_class.type_params)
            elif stmt.return_type is None:
                self._error(
                    stmt.name,
                    f"Function '{stmt.name.lexeme}' needs a return type annotation.",
                    code=Code.MISSING_ANNOTATION,
                    fixes=self._annotation_fix(
                        stmt.params_end,
                        self._return_literal_type(stmt),
                        prefix=" -> ",
                        public=public,
                    ),
                )
                return_ty = ANY
            else:
                return_ty = self._resolve_type(stmt.return_type, stmt.name)
        finally:
            self._pop_type_params()

        return FunctionSignature(
            type_params,
            type_param_names,
            FnTy(tuple(param_types), return_ty, minimum, variadic),
        )

    def _implicit_type_param_name(self, taken: list[str]) -> str:
        """Nome determinístico para um parâmetro sem anotação (`T`, `T2`, ...)."""
        index = 1
        while True:
            name = "T" if index == 1 else f"T{index}"
            if name not in taken:
                return name
            index += 1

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
    ) -> list[Ty]:
        enclosing_class = self._current_class
        enclosing_interface = self._current_interface
        enclosing_return = self._current_return
        enclosing_init = self._in_initializer
        enclosing_collector = self._return_collector
        enclosing_narrowings = dict(self._narrowings)
        enclosing_dropped = dict(self._dropped)
        enclosing_loops = self._loops
        enclosing_function = self._current_function
        enclosing_function_params = self._current_function_params
        enclosing_deferred_body = self._deferred_body
        # Corpo de função/lambda tem fluxo próprio: não herda refinos nem laços do
        # chamador (ADR-0086; `break`/`continue` não atravessam a fronteira, ADR-0139).
        # A proveniência de cast de `Any` é exceção: um global/capturado continua sendo
        # uma view (com a mesma confiança) dentro do corpo.
        self._narrowings = {
            key: value
            for key, value in enclosing_narrowings.items()
            if isinstance(value, CastViewTy)
        }
        self._dropped = {}
        self._loops = []

        if not preserve_class:
            self._current_class = class_info
            if interface_info is not None:
                self._current_interface = interface_info
                self._current_class = None
        self._current_return = NIL if is_init else signature.ret
        self._in_initializer = is_init
        self._return_collector = [] if collect_returns else None
        self._current_function = stmt if isinstance(stmt, Function) else None
        self._current_function_params = tuple(param.name for param in stmt.params)
        if interface_info is not None:
            self._deferred_body = ("interface", interface_info.name)
        elif isinstance(stmt, Lambda):
            self._deferred_body = ("lambda", None)
        elif class_info is not None and not preserve_class:
            self._deferred_body = ("method", stmt.name.lexeme)
        else:
            self._deferred_body = ("function", stmt.name.lexeme)

        generic = bool(type_params)
        if generic:
            self._push_type_params(type_param_names, type_params)
            assert isinstance(stmt, Function)
            self._generic_context.append((stmt.name.lexeme, type_params))

        self._function_depth += 1
        try:
            self._begin_scope()
            if not preserve_class and class_info is not None:
                self._scopes[-1]["this"] = ClassTy(class_info.name, class_info.type_params)
                if class_info.superclass is not None:
                    self._scopes[-1]["super"] = ClassObjectTy(class_info.superclass)
            elif not preserve_class and interface_info is not None:
                self._scopes[-1]["this"] = InterfaceTy(interface_info.name)

            for param, param_ty in zip(stmt.params, signature.params, strict=True):
                self._define(
                    param.name,
                    ListTy(param_ty) if param.variadic else param_ty,
                )

            frame = self._push_heap_frame(stmt, scope_floor=len(self._scopes) - 1)
            try:
                self._check_sequence(stmt.body)
            finally:
                self._pop_heap_frame(frame)

            if check_return_paths and isinstance(stmt, Function) and not is_init:
                kind = (
                    "Method" if class_info is not None or interface_info is not None else "Function"
                )
                if signature.ret is NEVER:
                    # `Never` continua interno e útil: a chamada que diverge é atribuível
                    # a qualquer tipo. A anotação é raise-only para o programa não passar
                    # no check e cair no `nil` do oráculo (#513).
                    if not self._body_always_raises(stmt.body):
                        self._error(
                            stmt.name,
                            f"{kind} '{stmt.name.lexeme}' returns Never; every path must raise.",
                            code=Code.RETURN_PATH,
                        )
                elif (
                    signature.ret not in (ANY, ERROR)
                    and not is_nilable(signature.ret)
                    and not self._body_always_returns(stmt.body)
                ):
                    default = self._default_value(signature.ret)
                    fixes: tuple[Fix, ...] = ()
                    if default is not None and stmt.end is not None:
                        span = span_of_token(stmt.end, self._reporter.file)
                        at = Span(span.file, span.start, span.start)
                        fixes = (
                            Fix(
                                Applicability.UNSAFE,
                                f"Add 'return {default}' at the end.",
                                (Edit(at, f"\n  return {default}\n"),),
                            ),
                        )
                    self._error(
                        stmt.name,
                        f"{kind} '{stmt.name.lexeme}' must return "
                        f"{display(signature.ret)} on all paths.",
                        code=Code.RETURN_PATH,
                        fixes=fixes,
                    )

            self._end_scope()
        finally:
            self._function_depth -= 1
            self._current_class = enclosing_class
            self._current_interface = enclosing_interface
            self._current_return = enclosing_return
            self._in_initializer = enclosing_init
            collected = self._return_collector or []
            self._current_function = enclosing_function
            self._current_function_params = enclosing_function_params
            self._deferred_body = enclosing_deferred_body
            self._return_collector = enclosing_collector
            self._narrowings = enclosing_narrowings
            self._dropped = enclosing_dropped
            self._loops = enclosing_loops
            if generic:
                self._generic_context.pop()
                self._pop_type_params()

        return collected

    def visit_lambda_expr(self, expr: Lambda) -> Ty:
        result = self._lambda_type(expr, None)
        if isinstance(result, FnTy) and not self._has_any_type_var(result):
            self.function_types[expr] = result
        return result

    def visit_is_expr(self, expr: Is) -> Ty:
        test_type = self._resolve_type(expr.test_type, expr.operator)
        self._validate_is_type(test_type, expr.operator)

        if isinstance(expr.left, ListLiteral) and not expr.left.elements:
            element = self._expected_element(test_type)
            if element is not None:
                self._check(expr.left, ListTy(element), expr.left.bracket)
            else:
                self._infer(expr.left)
        elif isinstance(expr.left, MapLiteral) and not expr.left.entries:
            entry_types = self._expected_map(test_type)
            if entry_types is not None:
                key_ty, value_ty = entry_types
                self._check(expr.left, MapTy(key_ty, value_ty), expr.left.brace)
            else:
                self._infer(expr.left)
        else:
            self._infer(expr.left)

        return BOOL

    def visit_as_expr(self, expr: As) -> Ty:
        target = self._resolve_type(expr.target_type, expr.operator)
        self._validate_as_target(target, expr.operator)
        source = self._infer(expr.left)

        if target is ERROR or source is ERROR:
            return target if target is not ERROR else ERROR
        if target is ANY:
            return ANY
        if source is ANY or source is target:
            if source is ANY and self._is_mutable_container(target):
                self._cast_view_nodes.add(expr)
                self._cast_view_aliases[expr] = self._expr_alias_keys(expr.left)
            return target
        if isinstance(target, FnTy):
            if isinstance(source, FnTy):
                if self._assignable_fn(target, source) and same_rep(target, source):
                    return target
            elif isinstance(source, (UnionTy, TyVar)):
                return target
            self._error(
                expr.operator,
                f"Can't cast {display(source)} to {display(target)}.",
                code=Code.INVALID_CAST,
            )
            return ERROR
        if isinstance(target, InterfaceTy):
            if isinstance(source, InterfaceTy):
                return target
            if isinstance(source, ClassTy) and self._implements_interface(source.name, target.name):
                return target
            if isinstance(source, UnionTy):
                return target
            if isinstance(source, TyVar) and target.name in source.bounds:
                return target
            self._error(
                expr.operator,
                f"Can't cast {display(source)} to {display(target)}.",
                code=Code.INVALID_CAST,
            )
            return ERROR
        if isinstance(source, UnionTy) and any(member == target for member in source.members):
            # `T | Nil as T` é o estreitamento explícito: o runtime confere e falha
            # com R1011 se o valor não for do tipo pedido.
            return target
        if isinstance(target, TupleTy):
            if source == target:
                return target
            self._error(
                expr.operator,
                f"Can't cast {display(source)} to {display(target)}.",
                code=Code.INVALID_CAST,
            )
            return ERROR
        if target in (INT, FLOAT):
            if source in (INT, FLOAT):
                return target
        elif isinstance(target, ClassTy):
            if isinstance(source, ClassTy):
                return target
        elif source == target and (
            isinstance(target, (ListTy, MapTy)) or target in (BOOL, STRING, NIL, RANGE)
        ):
            return target

        self._error(
            expr.operator,
            f"Can't cast {display(source)} to {display(target)}.",
            code=Code.INVALID_CAST,
        )
        return ERROR

    def _validate_as_target(self, ty: Ty, token: Token) -> None:
        if ty is ERROR or ty is ANY:
            return
        if isinstance(ty, TyVar):
            # `x as T` é o cast dinâmico explícito de `Any` para um parâmetro
            # de tipo; a monomorfização resolve T para um tipo concreto.
            return
        if isinstance(ty, FnTy):
            for param in ty.params:
                self._validate_is_type(param, token)
            self._validate_is_type(ty.ret, token)
            return
        if isinstance(ty, InterfaceTy):
            return
        if ty in (NIL, BOOL, INT, FLOAT, STRING, BYTES, RANGE):
            return
        if isinstance(ty, ClassTy):
            if ty.args:
                self._error(
                    token,
                    "as doesn't support type arguments on classes yet.",
                    code=Code.INVALID_CAST,
                )
            return
        if isinstance(ty, EnumTy):
            if ty.args:
                self._error(
                    token,
                    "as doesn't support type arguments on enums yet.",
                    code=Code.INVALID_CAST,
                )
            return
        if isinstance(ty, ListTy):
            self._validate_is_type(ty.element, token)
            return
        if isinstance(ty, MapTy):
            self._validate_is_type(ty.key, token)
            self._validate_is_type(ty.value, token)
            return
        if isinstance(ty, TupleTy):
            for item in ty.items:
                self._validate_is_type(item, token)
            return
        if isinstance(ty, UnionTy):
            self._error(
                token, "as doesn't support union types yet; narrow first.", code=Code.INVALID_CAST
            )
            return

        self._error(token, "as doesn't support this type yet.", code=Code.INVALID_CAST)

    def _validate_is_type(self, ty: Ty, token: Token) -> None:
        if ty is ERROR or ty is ANY or ty is NEVER:
            return
        if isinstance(ty, FnTy):
            for param in ty.params:
                self._validate_is_type(param, token)
            self._validate_is_type(ty.ret, token)
            return
        if isinstance(ty, InterfaceTy):
            return
        if ty in (NIL, BOOL, INT, FLOAT, STRING, BYTES, RANGE):
            return
        if isinstance(ty, ClassTy):
            if ty.args:
                self._error(
                    token,
                    "is doesn't support type arguments on classes yet.",
                    code=Code.TYPE_ARGUMENTS,
                )
            return
        if isinstance(ty, EnumTy):
            if ty.args:
                self._error(
                    token,
                    "is doesn't support type arguments on enums yet.",
                    code=Code.TYPE_ARGUMENTS,
                )
            return
        if isinstance(ty, ListTy):
            self._validate_is_type(ty.element, token)
            return
        if isinstance(ty, MapTy):
            self._validate_is_type(ty.key, token)
            self._validate_is_type(ty.value, token)
            return
        if isinstance(ty, TupleTy):
            for item in ty.items:
                self._validate_is_type(item, token)
            return
        if isinstance(ty, UnionTy):
            for member in ty.members:
                self._validate_is_type(member, token)
            return

        self._error(token, "is doesn't support this type yet.", code=Code.INVALID_OPERANDS)

    def _polymorphic_lambda(self, expr: Lambda) -> Ty:
        """Inferência + generalização de lambda em `val` (let-polymorphism, T4).

        Parâmetros sem anotação viram `TyVar`; o retorno é inferido; as variáveis que
        continuam livres no tipo final formam o esquema (`GenericFnTy`). Só vale para
        `val`: com `var` a mutação quebraria o esquema.
        """
        names: list[str] = []
        variables: list[TyVar] = []
        param_types: list[Ty] = []
        minimum = 0
        variadic = False

        for index, param in enumerate(expr.params):
            if param.variadic:
                variadic = True
                if index != len(expr.params) - 1:
                    self._error(
                        param.name,
                        "Variadic parameter must be last.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                if param.default is not None:
                    self._error(
                        param.name,
                        "Variadic parameter can't have a default value.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                if param.type_annotation is None:
                    self._error(
                        param.name,
                        f"Variadic parameter '{param.name.lexeme}' needs a type annotation.",
                        code=Code.MISSING_ANNOTATION,
                    )
                    param_ty: Ty = ANY
                else:
                    param_ty = self._resolve_type(param.type_annotation, param.name)
                param_types.append(param_ty)
                continue

            if param.type_annotation is not None:
                param_ty = self._resolve_type(param.type_annotation, param.name)
            else:
                name = self._implicit_type_param_name(names)
                variable = self._fresh_type_var(name)
                names.append(name)
                variables.append(variable)
                param_ty = variable

            if param.default is not None:
                self._check(param.default, param_ty, param.name)
            else:
                minimum += 1

            param_types.append(param_ty)

        declared_return: Ty | None = None
        if expr.return_type is not None:
            declared_return = self._resolve_type(expr.return_type, expr.keyword)

        signature = FnTy(
            tuple(param_types),
            declared_return if declared_return is not None else ANY,
            minimum,
            variadic,
        )
        returns = self._check_function_body(
            expr,
            signature,
            None,
            is_init=False,
            preserve_class=True,
            collect_returns=True,
            check_return_paths=False,
        )
        all_paths_return = self._body_always_returns(expr.body)
        if declared_return is not None:
            if declared_return is NEVER:
                if not self._body_always_raises(expr.body):
                    self._error(
                        expr.keyword,
                        "Lambda returns Never; every path must raise.",
                        code=Code.RETURN_PATH,
                    )
            elif (
                not all_paths_return
                and not is_nilable(declared_return)
                and declared_return not in (ANY, NEVER)
            ):
                self._error(
                    expr.keyword,
                    f"Lambda body must return {display(declared_return)}.",
                    code=Code.TYPE_MISMATCH,
                )
            return_ty = declared_return
        else:
            return_ty = self._infer_lambda_return(expr, returns, all_paths_return)
        fn = FnTy(tuple(param_types), return_ty, minimum, variadic)

        free = [variable for variable in variables if self._contains_any_type_var(fn, (variable,))]
        if not free:
            if not self._has_any_type_var(fn):
                self.function_types[expr] = fn
            return fn

        return GenericFnTy("lambda", tuple(free), fn)

    def _lambda_type(self, expr: Lambda, expected: FnTy | None) -> Ty:
        param_types: list[Ty] = []
        variadic = False

        for index, param in enumerate(expr.params):
            if param.variadic:
                variadic = True
                if index != len(expr.params) - 1:
                    self._error(
                        param.name,
                        "Variadic parameter must be last.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                if param.default is not None:
                    self._error(
                        param.name,
                        "Variadic parameter can't have a default value.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                if param.type_annotation is not None:
                    param_ty = self._resolve_type(param.type_annotation, param.name)
                elif (
                    expected is not None and expected.variadic and index == len(expected.params) - 1
                ):
                    param_ty = expected.params[index]
                else:
                    self._error(
                        param.name,
                        f"Variadic parameter '{param.name.lexeme}' needs a type annotation.",
                        code=Code.MISSING_ANNOTATION,
                    )
                    param_ty = ANY
                param_types.append(param_ty)
                continue

            if param.type_annotation is not None:
                param_ty = self._resolve_type(param.type_annotation, param.name)
            elif expected is not None and index < len(expected.params):
                param_ty = expected.params[index]
            else:
                suggested = self._literal_type(param.default) if param.default is not None else None
                self._error(
                    param.name,
                    f"Parameter '{param.name.lexeme}' needs a type annotation; "
                    "use the lambda where a function type is expected.",
                    code=Code.MISSING_ANNOTATION,
                    fixes=self._annotation_fix(
                        param.name,
                        suggested,
                        prefix=": ",
                        public=False,
                    ),
                )
                param_ty = ANY

            if param.default is not None:
                self._check(param.default, param_ty, param.name)

            param_types.append(param_ty)

        declared_return: Ty | None = None
        if expr.return_type is not None:
            declared_return = self._resolve_type(expr.return_type, expr.keyword)
        elif expected is not None and not self._has_any_type_var(expected.ret):
            declared_return = expected.ret

        minimum = sum(1 for param in expr.params if param.default is None and not param.variadic)
        signature = FnTy(
            tuple(param_types),
            declared_return if declared_return is not None else ANY,
            minimum,
            variadic,
        )
        returns = self._check_function_body(
            expr,
            signature,
            None,
            is_init=False,
            preserve_class=True,
            collect_returns=True,
            check_return_paths=False,
        )

        all_paths_return = self._body_always_returns(expr.body)
        if declared_return is not None:
            if declared_return is NEVER:
                if not self._body_always_raises(expr.body):
                    self._error(
                        expr.keyword,
                        "Lambda returns Never; every path must raise.",
                        code=Code.RETURN_PATH,
                    )
            elif (
                not all_paths_return
                and not is_nilable(declared_return)
                and declared_return not in (ANY, NEVER)
            ):
                self._error(
                    expr.keyword,
                    f"Lambda body must return {display(declared_return)}.",
                    code=Code.TYPE_MISMATCH,
                )
            return_ty = declared_return
        else:
            return_ty = self._infer_lambda_return(expr, returns, all_paths_return)

        result = FnTy(tuple(param_types), return_ty, minimum, variadic)
        if not self._has_any_type_var(result):
            self.function_types[expr] = result
        return result

    def _infer_lambda_return(self, expr: Lambda, returns: list[Ty], all_paths_return: bool) -> Ty:
        if not returns:
            return NIL

        inferred = union(*returns)
        if not all_paths_return:
            inferred = union(inferred, NIL)

        if isinstance(inferred, UnionTy):
            non_nil = [member for member in inferred.members if member is not NIL]
            if len(non_nil) > 1 and len(returns) > 1:
                self._error(
                    expr.keyword,
                    f"Lambda returns {display(inferred)}; annotate the return type.",
                    code=Code.MISSING_ANNOTATION,
                )
                return ANY

        return inferred

    def visit_if_stmt(self, stmt: If) -> None:
        self._infer(stmt.condition)
        then_refinements = self._refinements(stmt.condition, True)
        else_refinements = self._refinements(stmt.condition, False)
        base = dict(self._narrowings)

        then_state, then_returns = self._check_branch(stmt.then_branch, then_refinements)
        if stmt.else_branch is not None:
            else_state, else_returns = self._check_branch(stmt.else_branch, else_refinements)
        else:
            else_state = dict(base)
            else_state.update(else_refinements)
            else_returns = False

        # Junta o estado dos caminhos que chegam ao fim do `if`.
        if then_returns and else_returns:
            self._narrowings = base
        elif then_returns:
            self._narrowings = dict(else_state)
        elif else_returns:
            self._narrowings = dict(then_state)
        else:
            self._narrowings = self._join_states(then_state, else_state)

    def _check_branch(
        self, stmt: Stmt, refinements: dict[RefinementKey, Ty]
    ) -> tuple[dict[RefinementKey, Ty], bool]:
        base = dict(self._narrowings)
        try:
            self._apply_refinements(refinements)
            self._check_stmt(stmt)
            state = dict(self._narrowings)
            returns = self._always_returns(stmt)
        finally:
            self._narrowings = base
        return state, returns

    def _join_states(
        self,
        left: RefinementState,
        right: RefinementState,
    ) -> RefinementState:
        return join_states(left, right)

    def _refinements(self, expr: Expr, truth: bool) -> dict[RefinementKey, Ty]:
        if isinstance(expr, Grouping):
            return self._refinements(expr.expression, truth)

        if isinstance(expr, Unary) and expr.operator.type is TokenType.NOT:
            return self._refinements(expr.right, not truth)

        if isinstance(expr, Binary) and expr.operator.type in (
            TokenType.EQUAL_EQUAL,
            TokenType.NOT_EQUAL,
        ):
            left, right = expr.left, expr.right
            equal = expr.operator.type is TokenType.EQUAL_EQUAL
            if self._is_nil_literal(right):
                target = self._narrowable(left)
                if target is not None:
                    return self._nil_refinement(*target, truth, equal=equal)

            if self._is_nil_literal(left):
                target = self._narrowable(right)
                if target is not None:
                    return self._nil_refinement(*target, truth, equal=equal)

            # `x == <literal>` no ramo verdadeiro e `x != <literal>` no ramo falso fixam
            # o valor: o domínio singleton permite a exaustividade de `match` sem `_`.
            for target_expr, literal_expr in ((left, right), (right, left)):
                equality_refinement = self._literal_equality_refinement(
                    target_expr, literal_expr, truth, equal=equal
                )
                if equality_refinement is not None:
                    return equality_refinement

        if isinstance(expr, Is):
            target = self._narrowable(expr.left)
            if target is None:
                return {}

            key, current = target
            test_type = self._resolve_test_type(expr.test_type)
            narrowed = (
                self._narrow_to(current, test_type)
                if truth
                else self._narrow_away(current, test_type)
            )
            if narrowed is None or narrowed == current:
                return {}

            return {key: narrowed}

        if isinstance(expr, Logical) and (
            (expr.operator.type is TokenType.AND and truth)
            or (expr.operator.type is TokenType.OR and not truth)
        ):
            return self._merge_refinements(
                self._refinements(expr.left, truth),
                self._refinements(expr.right, truth),
            )

        target = self._narrowable(expr)
        if target is not None:
            key, current = target
            ty = truthy(current) if truth else falsy(current)
            return {key: ty} if ty != current else {}

        return {}

    def _literal_equality_refinement(
        self,
        target_expr: Expr,
        literal_expr: Expr,
        truth: bool,
        *,
        equal: bool,
    ) -> dict[RefinementKey, Ty] | None:
        """Estreita `x == literal` (verdadeiro) / `x != literal` (falso) para o valor.

        Só o mesmo tipo base estreita: `Int` com `Int`, `String` com `String`, `Bool`
        com `Bool`. Nada de `Int` x `Float` (não há promoção implícita no narrowing).
        O complemento (`x != literal` verdadeiro, `x == literal` falso) não é um
        conjunto finito e fica sem refino — a direção conservadora.
        """
        literal = self._literal_operand(literal_expr)
        if literal is None:
            return None
        value, base = literal
        target = self._narrowable(target_expr)
        if target is None:
            return None
        key, current = target
        if current != base:
            return None
        if (equal and truth) or (not equal and not truth):
            return {key: literal_set(base, (value,))}

        return None

    @staticmethod
    def _literal_operand(expr: Expr) -> tuple[object, Ty] | None:
        """Valor literal `Int`/`String`/`Bool` da expressão (nil tem refino próprio)."""
        if isinstance(expr, Grouping):
            return Checker._literal_operand(expr.expression)
        if not isinstance(expr, Literal):
            return None
        value = expr.value
        if value is None:
            return None
        if isinstance(value, bool):
            return value, BOOL
        if isinstance(value, int):
            return value, INT
        if isinstance(value, str):
            return value, STRING

        return None

    def _narrowable(self, expr: Expr) -> tuple[RefinementKey, Ty] | None:
        key = self._refinement_path(expr)
        if key is None:
            return None
        current = self._peek_type(expr)
        if current is None or current is ERROR:
            return None
        return key, current

    def _refinement_path(self, expr: Expr) -> RefinementKey | None:
        """Caminho refinável: variável, `this` ou campos/índices literais encadeados."""
        if isinstance(expr, Variable):
            found = self._find_decl(expr.name.lexeme)
            if found is None:
                return None
            return found[0], expr.name.lexeme, ()

        if isinstance(expr, This):
            # `this` nunca é reatribuído; o índice sentinela não colide com escopos.
            if self._current_class is None and self._current_interface is None:
                return None
            return THIS_ROOT, "this", ()

        if isinstance(expr, Get):
            base = self._refinement_path(expr.object)
            if base is None:
                return None
            return base[0], base[1], base[2] + (("field", expr.name.lexeme),)

        if isinstance(expr, Index):
            base = self._refinement_path(expr.object)
            segment = self._literal_segment(expr.index)
            if base is None or segment is None:
                return None
            return base[0], base[1], base[2] + (segment,)

        return None

    def _literal_segment(self, expr: Expr) -> tuple[str, object] | None:
        if isinstance(expr, Grouping):
            return self._literal_segment(expr.expression)
        if not isinstance(expr, Literal):
            return None
        value = expr.value
        if value is None:
            return None
        return "index", (type(value).__name__, value)

    def _peek_type(self, expr: Expr) -> Ty | None:
        """Tipo atual sem reportar erro: usado só para calcular refinamentos."""
        if isinstance(expr, Variable):
            if self._find_decl(expr.name.lexeme) is None:
                return None
            return self._lookup(expr.name)

        if isinstance(expr, This):
            return self._this_type()

        if isinstance(expr, Get):
            return self._peek_member(self._peek_type(expr.object), expr.name.lexeme)

        if isinstance(expr, Index):
            base = self._peek_type(expr.object)
            if base is None or base is ANY or base is ERROR:
                return None
            if isinstance(base, UnionTy):
                members = [member for member in base.members if member is not NIL]
                if len(members) != 1:
                    return None
                base = members[0]
            if isinstance(base, ListTy):
                return base.element
            if isinstance(base, MapTy):
                return base.value
            return None

        return None

    def _peek_member(self, base: Ty | None, name: str) -> Ty | None:
        if base is None or base is ANY or base is ERROR:
            return None
        if isinstance(base, UnionTy):
            members = [member for member in base.members if member is not NIL]
            if len(members) != 1:
                return None
            base = members[0]
        if not isinstance(base, ClassTy):
            return None
        field = self._find_field(base.name, name)
        return field.ty if field is not None else None

    def _narrowed_at(self, key: RefinementKey) -> Ty | None:
        narrowed = self._narrowings.get(key)
        return erase_literals(narrowed) if narrowed is not None else None

    def _nil_refinement(
        self, key: RefinementKey, declared: Ty, truth: bool, *, equal: bool
    ) -> dict[RefinementKey, Ty]:
        if equal:
            # x == nil
            narrowed = (NIL if is_nilable(declared) else NEVER) if truth else non_nil(declared)
        else:
            # x != nil
            narrowed = non_nil(declared) if truth else (NIL if is_nilable(declared) else NEVER)

        return {key: narrowed} if narrowed != declared else {}

    def _refine_state(
        self, state: RefinementState, condition: Expr, truth: bool
    ) -> RefinementState | None:
        """Refina um estado pela condição; `None` quando o caminho é impossível.

        O teste nulo contraditório (ex.: `x == nil` com `x: String`) refina para `NEVER`;
        nesse caso a saída inteira é descartada em vez de virar um refino inventado.
        """
        saved = self._narrowings
        self._narrowings = dict(state)
        try:
            refinements = self._refinements(condition, truth)
            if any(ty is NEVER for ty in refinements.values()):
                return None
            self._apply_refinements(refinements)
            return dict(self._narrowings)
        finally:
            self._narrowings = saved

    def _resolve_test_type(self, ty: Ty) -> Ty:
        """Alvo do `is` para narrowing, sem emitir diagnóstico (já validado)."""
        if isinstance(ty, ClassTy):
            if ty.name in self._alias_resolved:
                return self._alias_resolved[ty.name]
            if not ty.args and ty.name in self._interfaces:
                return InterfaceTy(ty.name)
        return ty

    def _narrow_to(self, current: Ty, test: Ty) -> Ty | None:
        narrowed = self._intersect_types(current, test)
        if narrowed is NEVER or narrowed == current:
            return None

        return narrowed

    def _narrow_away(self, current: Ty, test: Ty) -> Ty | None:
        if current is ANY or current is ERROR:
            return None
        if self._is_test_subtype(current, test):
            return None
        if isinstance(current, UnionTy):
            remaining = [
                member for member in current.members if not self._is_test_subtype(member, test)
            ]
            if not remaining:
                return None
            narrowed = union(*remaining)
            return narrowed if narrowed != current else None

        return None

    def _merge_refinements(
        self, left: dict[RefinementKey, Ty], right: dict[RefinementKey, Ty]
    ) -> dict[RefinementKey, Ty]:
        result = dict(left)
        for name, ty in right.items():
            if name not in result:
                result[name] = ty
                continue

            merged = self._intersect_types(result[name], ty)
            if merged is NEVER:
                result.pop(name)
            else:
                result[name] = merged

        return result

    def _is_nil_literal(self, expr: Expr) -> bool:
        return isinstance(expr, Literal) and expr.value is None

    def _as_variable(self, expr: Expr) -> Variable | None:
        if isinstance(expr, Grouping):
            return self._as_variable(expr.expression)
        if isinstance(expr, Variable):
            return expr

        return None

    def _always_returns(self, stmt: Stmt, *, jumps: bool = False) -> bool:
        """O nó sempre sai do bloco? Com `jumps`, `break`/`continue` também contam."""
        if isinstance(stmt, (Break, Continue)):
            return jumps
        if isinstance(stmt, (Return, Raise)):
            return True
        if isinstance(stmt, Try):
            if stmt.finally_body is not None and self._body_always_returns(
                stmt.finally_body, jumps=jumps
            ):
                return True
            if not self._body_always_returns(stmt.body, jumps=jumps):
                return False
            return all(
                self._body_always_returns(clause.body, jumps=jumps) for clause in stmt.handlers
            )
        if isinstance(stmt, Block):
            return any(self._always_returns(inner, jumps=jumps) for inner in stmt.statements)
        if isinstance(stmt, If):
            return (
                stmt.else_branch is not None
                and self._always_returns(stmt.then_branch, jumps=jumps)
                and self._always_returns(stmt.else_branch, jumps=jumps)
            )

        return False

    def _body_always_returns(self, body: list[Stmt], *, jumps: bool = False) -> bool:
        return any(self._always_returns(stmt, jumps=jumps) for stmt in body)

    def _always_raises(self, stmt: Stmt) -> bool:
        """O nó sempre termina em `raise`? (contrato da anotação `-> Never`, #513)

        Espelha `_always_returns`, mas só `Raise` conta: `return`/`break`/`continue`
        saem do bloco sem divergir e não satisfazem `Never`. Laços e `match` ficam de
        fora por serem conservadores: um `while` pode não executar, e `match` é uma
        expressão cujos braços não podem conter `raise` (só expressões).
        """
        if isinstance(stmt, Raise):
            return True
        if isinstance(stmt, Try):
            if stmt.finally_body is not None and self._body_always_raises(stmt.finally_body):
                return True
            if not self._body_always_raises(stmt.body):
                return False
            return all(self._body_always_raises(clause.body) for clause in stmt.handlers)
        if isinstance(stmt, Block):
            return any(self._always_raises(inner) for inner in stmt.statements)
        if isinstance(stmt, If):
            return (
                stmt.else_branch is not None
                and self._always_raises(stmt.then_branch)
                and self._always_raises(stmt.else_branch)
            )

        return False

    def _body_always_raises(self, body: list[Stmt]) -> bool:
        return any(self._always_raises(stmt) for stmt in body)

    def _terminates(self, stmt: Stmt) -> bool:
        """`break`/`continue`/`return`/`raise`: o bloco não cai para a próxima instrução."""
        return self._always_returns(stmt, jumps=True)

    def _resolve_exception_type(self, token: Token) -> Ty:
        info = self._classes.get(token.lexeme)
        if info is None:
            self._error(token, f"Unknown exception type '{token.lexeme}'.", code=Code.UNKNOWN_TYPE)
            return ERROR
        if not self._is_subclass(token.lexeme, "Exception"):
            self._error(
                token,
                f"Type '{token.lexeme}' isn't an exception.",
                code=Code.TYPE_MISMATCH,
            )
            return ERROR

        return ClassTy(token.lexeme)

    def _check_list_from(
        self, statements: list[Stmt], state: dict[RefinementKey, Ty]
    ) -> dict[RefinementKey, Ty]:
        """Checa uma lista em escopo novo, partindo de `state`, e devolve a saída."""
        self._narrowings = dict(state)
        self._begin_scope()
        try:
            self._check_sequence(statements)
        finally:
            self._end_scope()
        return dict(self._narrowings)

    def visit_try_stmt(self, stmt: Try) -> None:
        base = dict(self._narrowings)
        # `break`/`continue` do corpo e dos handlers só concluem o salto depois do
        # `finally`; os estados gravados precisam receber as invalidações dele.
        break_marks = [(context, len(context.breaks)) for context in self._loops]
        body_state = self._check_list_from(stmt.body, base)
        body_returns = self._body_always_returns(stmt.body)

        handler_states: list[dict[RefinementKey, Ty]] = []
        handler_returns: list[bool] = []
        for index, clause in enumerate(stmt.handlers):
            exception_ty = self._resolve_exception_type(clause.type_name)
            if clause.type_name.lexeme == "Exception" and index != len(stmt.handlers) - 1:
                self._error(
                    clause.type_name,
                    "Catch-all 'Exception' must be the last handler.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )

            self._narrowings = dict(base)
            self._begin_scope()
            self._define(clause.binding, exception_ty)
            self._except_depth += 1
            try:
                for statement in clause.body:
                    self._check_stmt(statement)
            finally:
                self._except_depth -= 1
                self._end_scope()
            handler_states.append(dict(self._narrowings))
            handler_returns.append(self._body_always_returns(clause.body))

        continuing: list[dict[RefinementKey, Ty]] = []
        if not body_returns:
            continuing.append(body_state)
        for state, returns in zip(handler_states, handler_returns, strict=True):
            if not returns:
                continuing.append(state)
        if not continuing:
            continuing.append(base)
        merged = continuing[0]
        for state in continuing[1:]:
            merged = self._join_states(merged, state)
        self._narrowings = merged

        if stmt.finally_body is not None:
            pending = [
                (context, start, len(context.breaks))
                for context, start in break_marks
                if len(context.breaks) > start
            ]
            journal: list[Invalidation] = []
            self._journals.append(journal)
            try:
                self._narrowings = self._check_list_from(stmt.finally_body, merged)
            finally:
                self._journals.pop()
            for context, start, end in pending:
                for state in context.breaks[start:end]:
                    self._apply_invalidations(state, journal)

    def visit_raise_stmt(self, stmt: Raise) -> None:
        if stmt.value is None:
            if self._except_depth == 0:
                self._error(
                    stmt.keyword,
                    "Can't re-raise outside of an except block.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
            return

        raised = self._infer(stmt.value)
        if raised is ERROR:
            return
        if raised is ANY or not self._assignable(ClassTy("Exception"), raised):
            self._error(
                stmt.keyword,
                f"Can only raise Exception instances, found {display(raised)}.",
                notes=self._provenance_notes(stmt.value, stmt.keyword),
                code=Code.TYPE_MISMATCH,
            )

    def _expr_token(self, expr: Expr) -> Token | None:
        if isinstance(expr, Variable):
            return expr.name
        if isinstance(expr, Get):
            return expr.name
        if isinstance(expr, Index):
            return expr.bracket
        if isinstance(expr, Call):
            return expr.paren
        if isinstance(expr, Grouping):
            return self._expr_token(expr.expression)
        if isinstance(expr, Lambda):
            return expr.keyword

        return None

    def visit_break_stmt(self, stmt: Break) -> None:
        """`break` concorre ao merge pós-laço com o estado do ponto do salto (ADR-0141)."""
        if self._loops:
            self._loops[-1].breaks.append(dict(self._narrowings))

    def visit_continue_stmt(self, stmt: Continue) -> None:
        """`continue` volta ao topo do laço: não concorre à saída e não inventa refino.

        O estado do ponto já entrou no corpo; sem fixpoint de laço, o merge pós-laço é
        conservador (ADR-0141).
        """
        return

    def visit_return_stmt(self, stmt: Return) -> None:
        if self._current_return is NEVER:
            # `-> Never` é raise-only: nenhum `return` (com ou sem valor) diverge.
            # Continua inferindo o valor para os mapas do THIR, mas sem um segundo
            # erro de tipo para o mesmo `return` (#513).
            if stmt.value is not None and not self._in_initializer:
                actual = self._infer(stmt.value)
                if self._return_collector is not None:
                    self._return_collector.append(actual)
            elif self._return_collector is not None:
                self._return_collector.append(NIL)
            self._error(
                stmt.keyword,
                "Function returning Never can't return.",
                code=Code.RETURN_PATH,
            )
            return

        if stmt.value is None:
            if self._return_collector is not None:
                self._return_collector.append(NIL)

            if (
                self._current_return is not None
                and not is_nilable(self._current_return)
                and self._current_return not in (ANY, NEVER, ERROR)
            ):
                self._error(
                    stmt.keyword,
                    f"Expected {display(self._current_return)}, found Nil.",
                    code=Code.TYPE_MISMATCH,
                )
            return

        if self._in_initializer:
            self._error(
                stmt.keyword,
                "Can't return a value from an initializer.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )
            return

        if self._current_return is not None:
            actual = self._check(
                stmt.value,
                self._current_return,
                stmt.keyword,
                probe_site=SITE_RETURN,
            )
        else:
            actual = self._infer(stmt.value)

        self._record_return_provenance(stmt.value)
        if self._return_collector is not None:
            self._return_collector.append(actual)

    def _record_return_provenance(self, expr: Expr) -> None:
        fn = self._current_function
        if fn is None or not self._is_view_expr(expr):
            return
        current = self._return_provenance.get(fn, _ReturnProvenance())
        self._return_provenance[fn] = current.merge(_ReturnProvenance(view=True))

    def _storage_annotation(self, ty: Ty, token: Token, what: str) -> Ty:
        """`Nil` não tem representação de slot no backend; recusa no check."""
        if ty is NIL:
            self._error(
                token,
                f"{what} of type Nil are not supported; use `Any`.",
                code=Code.INVALID_TYPE_ANNOTATION,
            )
            return ANY
        return ty

    def visit_var_stmt(self, stmt: Var) -> None:
        if (
            stmt.type_annotation is None
            and not stmt.mutable
            and isinstance(stmt.initializer, Lambda)
        ):
            # T4: `val f = fn(x) => x` generaliza para um esquema polimórfico.
            scheme = self._polymorphic_lambda(stmt.initializer)
            self._publish(stmt.initializer, scheme)
            self._define(stmt.name, scheme)
            return

        if stmt.type_annotation is not None:
            annotated = self._storage_annotation(
                self._resolve_type(stmt.type_annotation, stmt.name), stmt.name, "Variables"
            )
            if stmt.initializer is not None:
                self._check(stmt.initializer, annotated, stmt.name, probe_site=SITE_BINDING)
            self._define(stmt.name, annotated)
            if stmt.initializer is not None:
                key = (len(self._scopes) - 1, stmt.name.lexeme, ())
                is_view = self._is_view_binding_type(annotated) and self._is_view_expr(
                    stmt.initializer
                )
                if is_view:
                    self._mark_view_binding(key, annotated)
                self._record_alias_set(key, stmt.initializer, is_view=is_view)
                self._mark_alias_carrier_binding(key, annotated, stmt.initializer)
                source = self._expr_provenance(stmt.initializer, annotated)
                if source.children is not None:
                    self._tuple_provenance[key] = source
            if not stmt.mutable and stmt.initializer is not None:
                self._seed_literal_domain(stmt.name, annotated, stmt.initializer)
            return

        if stmt.initializer is None:
            self._error(
                stmt.name,
                f"Can't infer type of '{stmt.name.lexeme}'; add an annotation.",
                code=Code.MISSING_ANNOTATION,
            )
            self._define(stmt.name, ANY)
            return

        inferred = self._infer(stmt.initializer)
        if isinstance(inferred, GenericFnTy):
            self._generic_value_error(stmt.name, inferred.name)
            self._define(stmt.name, ANY)
            return
        if stmt.mutable and inferred is NIL:
            self._error(
                stmt.name,
                f"Can't infer type of '{stmt.name.lexeme}' from nil; add an annotation.",
                code=Code.MISSING_ANNOTATION,
            )
            self._define(stmt.name, ANY)
            return

        self._define(stmt.name, inferred)
        key = (len(self._scopes) - 1, stmt.name.lexeme, ())
        is_view = self._is_view_binding_type(inferred) and self._is_view_expr(stmt.initializer)
        if is_view:
            self._mark_view_binding(key, inferred)
        self._record_alias_set(key, stmt.initializer, is_view=is_view)
        self._mark_alias_carrier_binding(key, inferred, stmt.initializer)
        source = self._expr_provenance(stmt.initializer, inferred)
        if source.children is not None:
            self._tuple_provenance[key] = source
        if not stmt.mutable:
            self._seed_literal_domain(stmt.name, inferred, stmt.initializer)

    def _seed_literal_domain(self, name: Token, declared: Ty, initializer: Expr) -> None:
        """`val` ligado a literal (direto/grouping/ternário) guarda o domínio para `match`.

        `var` fica de fora: o valor pode mudar depois da declaração e o domínio deixaria
        de valer. Só o mesmo tipo base registra (nada de `Int` promovido a `Float`), e a
        entrada é apagada como qualquer narrowing quando o escopo fecha.
        """
        domain = self._literal_value_domain(initializer)
        if domain is None or domain.base != declared:
            return
        found = self._find_decl(name.lexeme)
        if found is None:
            return
        self._narrowings[(found[0], name.lexeme, ())] = domain

    def _literal_value_domain(self, expr: Expr) -> LiteralSetTy | None:
        """Domínio verificável de um inicializador, sem olhar o fluxo."""
        if isinstance(expr, Grouping):
            return self._literal_value_domain(expr.expression)
        if isinstance(expr, Literal):
            return self._singleton_domain(expr.value)
        if isinstance(expr, Conditional):
            then = self._literal_value_domain(expr.then_branch)
            other = self._literal_value_domain(expr.else_branch)
            if then is None or other is None or then.base != other.base:
                return None
            return literal_set(then.base, then.values + other.values)

        return None

    def visit_error_stmt(self, stmt: ErrorStmt) -> None:
        return

    def visit_while_stmt(self, stmt: While) -> None:
        self._infer(stmt.condition)
        base = dict(self._narrowings)
        body_state: RefinementState = dict(base)
        context = LoopContext()
        self._loops.append(context)
        try:
            body_state, _ = self._check_branch(stmt.body, self._refinements(stmt.condition, True))
        finally:
            self._loops.pop()
        # A saída normal (zero iterações e fallthrough) satisfaz a condição falsa; o
        # `break` não. Refina cada saída normal em separado (descartando a impossível)
        # e só então junta os saltos (ADR-0141).
        exits = [
            state
            for state in (
                self._refine_state(base, stmt.condition, False),
                self._refine_state(body_state, stmt.condition, False),
            )
            if state is not None
        ]
        exits.extend(context.breaks)
        self._narrowings = join_exits(*exits) if exits else {}

    # --- expressões ---

    def visit_assign_expr(self, expr: Assign) -> Ty:
        expected = self._lookup_declared(expr.name)
        assigned = self._check(expr.value, expected, expr.name, probe_site=SITE_BINDING)
        found = self._find_decl(expr.name.lexeme)
        if self._heap_frames and not self._heap_frames[-1].writes:
            frame = self._heap_frames[-1]
            if found is None or found[0] < frame.scope_floor:
                # Escrita em capturada/global é observável pelo chamador.
                frame.writes = True
        if found is not None:
            index = found[0]
            self._invalidate(expr.name.lexeme, index, token=expr.name)
            if assigned is not ERROR:
                key = (index, expr.name.lexeme, ())
                is_view = self._is_view_binding_type(assigned) and self._is_view_expr(expr.value)
                view_ty = expected if self._is_view_binding_type(expected) else assigned
                if is_view:
                    self._narrowings[key] = CastViewTy(view_ty)
                    self._view_aliases.update(self._expr_alias_keys(expr.value))
                else:
                    self._narrowings[key] = assigned
                self._record_alias_set(key, expr.value, is_view=is_view)
                self._mark_alias_carrier_binding(key, assigned, expr.value)
        return expected

    def visit_binary_expr(self, expr: Binary) -> Ty:
        left = self._infer(expr.left)
        right = self._infer(expr.right)
        operator = expr.operator

        match operator.type:
            case TokenType.PLUS:
                if self._is_string(left) and self._is_string(right):
                    return STRING
                if left is ANY or right is ANY:
                    return ANY
                self._numeric(left, operator)
                self._numeric(right, operator)
                return self._promote(left, right, operator)
            case TokenType.MINUS | TokenType.STAR | TokenType.PERCENT:
                if left is ANY or right is ANY:
                    return ANY
                self._numeric(left, operator)
                self._numeric(right, operator)
                return self._promote(left, right, operator)
            case TokenType.SLASH:
                if left is ANY or right is ANY:
                    return ANY
                if isinstance(left, TyVar) or isinstance(right, TyVar):
                    self._error(
                        operator,
                        "Operator '/' always returns Float; it isn't "
                        "available on a type parameter.",
                        code=Code.INVALID_OPERANDS,
                    )
                    return ERROR
                self._numeric(left, operator)
                self._numeric(right, operator)
                return FLOAT
            case TokenType.SLASH_SLASH:
                return self._integer_result(left, right, operator)
            case TokenType.STAR_STAR:
                return self._power_type(left, right, operator)
            case (
                TokenType.AMPERSAND
                | TokenType.PIPE
                | TokenType.CARET
                | TokenType.LESS_LESS
                | TokenType.GREATER_GREATER
                | TokenType.GREATER_GREATER_GREATER
            ):
                return self._integer_result(left, right, operator)
            case TokenType.GREATER | TokenType.GREATER_EQUAL:
                return self._comparison(left, right, operator)
            case TokenType.LESS | TokenType.LESS_EQUAL:
                return self._comparison(left, right, operator)
            case TokenType.EQUAL_EQUAL | TokenType.NOT_EQUAL:
                return BOOL

        return ANY

    def _integer_result(self, left: Ty, right: Ty, operator: Token) -> Ty:
        if left is ANY or right is ANY:
            return ANY

        self._integer(left, operator)
        self._integer(right, operator)
        return INT

    def _integer(self, ty: Ty, token: Token) -> None:
        if ty is INT or ty is ANY:
            return

        self._error(token, "Operands must be integers.", lowerable=True, code=Code.INVALID_OPERANDS)

    def _power_type(self, left: Ty, right: Ty, operator: Token) -> Ty:
        if left is ANY or right is ANY:
            return ANY
        if isinstance(left, TyVar) or isinstance(right, TyVar):
            if (
                isinstance(left, TyVar)
                and isinstance(right, TyVar)
                and left == right
                and "Num" in left.bounds
            ):
                return left
            if (isinstance(left, TyVar) and left.bounds) or (
                isinstance(right, TyVar) and right.bounds
            ):
                self._error(
                    operator,
                    "Operands must be the same type parameter constrained by 'Num'.",
                    code=Code.INVALID_OPERANDS,
                )
            else:
                self._error(
                    operator,
                    "Operands must be numbers.",
                    code=Code.INVALID_OPERANDS,
                    lowerable=True,
                )
            return ERROR
        for ty in (left, right):
            if ty is INT or ty is FLOAT:
                continue
            self._error(
                operator, "Operands must be numbers.", lowerable=True, code=Code.INVALID_OPERANDS
            )
            return ERROR

        if left is FLOAT or right is FLOAT:
            return FLOAT

        return INT

    def _is_string(self, ty: Ty) -> bool:
        return ty is STRING

    def _comparison(self, left: Ty, right: Ty, operator: Token) -> Ty:
        if left is ANY or right is ANY:
            return BOOL
        if isinstance(left, TyVar) or isinstance(right, TyVar):
            if (
                isinstance(left, TyVar)
                and isinstance(right, TyVar)
                and left == right
                and "Ord" in left.bounds
            ):
                return BOOL
            if (isinstance(left, TyVar) and left.bounds) or (
                isinstance(right, TyVar) and right.bounds
            ):
                self._error(
                    operator,
                    "Comparisons need the same type parameter constrained by 'Ord'.",
                    code=Code.INVALID_OPERANDS,
                )
            else:
                self._error(
                    operator,
                    "Operands must be numbers.",
                    code=Code.INVALID_OPERANDS,
                    lowerable=True,
                )
            return BOOL
        if self._is_string(left) and self._is_string(right):
            return BOOL
        self._numeric(left, operator)
        self._numeric(right, operator)
        return BOOL

    def visit_call_expr(self, expr: Call) -> Ty:
        result = self._infer_call(expr, None, expr.paren)
        # Nativas puras (`print`, `len`, `str`, `chars`, `range`, métodos de
        # `List`/`Map`) não podem mutar campos; manter o refino evita um falso
        # `E3025` em `if (c.x is T) { print(c.x.n); c.x.n = 5 }`. Uma chamada de
        # usuário pode mutar containers por alias e invalida views de cast.
        self._after_call_effects(expr, expr.paren, result=result)
        callee = expr.callee
        if (
            isinstance(callee, Get)
            and self._is_view_expr(callee.object)
            and self._is_mutable_container(result)
        ):
            self._cast_view_nodes.add(expr)
        return result

    def _infer_call(self, expr: Call, expected: Ty | None, token: Token) -> Ty:
        callee = self._infer(expr.callee)
        self._record_call_heap_effect(expr, callee)
        if isinstance(callee, GenericFnTy):
            return self._infer_generic_call(expr, callee, expected, token)
        if isinstance(callee, ClassObjectTy):
            info = self._classes.get(callee.name)
            if info is not None and info.type_params:
                return self._infer_class_construction(expr, callee, expected, token)

        signature = self._call_signature(callee, expr)
        arguments: list[Ty] = []

        for index, argument in enumerate(expr.arguments):
            expected_ty: Ty | None = None
            if signature is not None:
                if signature.variadic and index >= signature.fixed_params:
                    expected_ty = signature.params[-1]
                elif index < len(signature.params):
                    expected_ty = signature.params[index]
            expected_param = (
                self._expected_element(expected_ty) if expected_ty is not None else None
            )
            if expected_ty is not None and not (expr.spread and index == len(expr.arguments) - 1):
                # Instrumentação (#518): o argumento normal é checado contra o
                # parâmetro em `_check_call`/`_call_native`, mas o valor só existe
                # no runtime. Registra aqui para cobrir também nativas e literais.
                self._record_probe(
                    argument,
                    expected_ty,
                    SITE_ARGUMENT,
                    self._expr_token(argument) or expr.paren,
                )

            if isinstance(argument, (Lambda, Match)) and expected_ty is not None:
                arguments.append(self._check(argument, expected_ty, expr.paren))
            elif (
                (isinstance(argument, ListLiteral) and expected_param is not None)
                or (
                    isinstance(argument, MapLiteral)
                    and expected_ty is not None
                    and self._expected_map(expected_ty) is not None
                )
                or (isinstance(argument, TupleLiteral) and isinstance(expected_ty, TupleTy))
            ):
                assert expected_ty is not None
                arguments.append(self._check(argument, expected_ty, expr.paren))
            elif isinstance(argument, Call) and expected_ty is not None:
                enum_name = self._enum_constructor_name(argument)
                expected_enum = (
                    self._expected_enum(expected_ty, enum_name) if enum_name is not None else None
                )
                if expected_enum is None:
                    arguments.append(self._infer(argument))
                else:
                    arguments.append(self._check(argument, expected_enum, expr.paren))
            else:
                arguments.append(self._infer(argument))

        return self._call_type(callee, expr, arguments)

    def _native_signature(self, name: str) -> FnTy | None:
        if name == "chars":
            return FnTy((STRING,), ListTy(STRING), 1)
        if name == "len":
            return FnTy((ANY,), INT, 1)
        if name in {"str", "repr"}:
            return FnTy((ANY,), STRING, 1)
        if name == "print":
            return FnTy((ANY,), NIL, 1)

        return None

    def _call_signature(self, callee: Ty, expr: Call) -> FnTy | None:
        if isinstance(callee, NativeFnTy):
            return self._native_signature(callee.name)
        if isinstance(callee, FnTy):
            return callee
        if isinstance(callee, ClassObjectTy):
            info = self._classes.get(callee.name)
            if info is None:
                return None
            return self._initializer(info) or FnTy((), ClassTy(callee.name), 0)
        if isinstance(callee, UnionTy):
            members = list(callee.members)
            if expr.optional:
                members = [member for member in members if member is not NIL]
            if len(members) != 1:
                return None

            member = members[0]
            if isinstance(member, FnTy):
                return member
            if isinstance(member, ClassObjectTy):
                info = self._classes.get(member.name)
                if info is None:
                    return None
                return self._initializer(info) or FnTy((), ClassTy(member.name), 0)

        return None

    def _call_type(self, callee: Ty, expr: Call, arguments: list[Ty]) -> Ty:
        if callee is ERROR:
            return ERROR
        if callee is ANY:
            self._error(
                expr.paren,
                "Can't call a value of type `Any`; cast it with `as` first.",
                code=Code.ANY_ACCESS,
                notes=self._narrowing_notes(expr.callee),
            )
            return ERROR

        nilable = callee is NIL or (
            isinstance(callee, UnionTy) and any(member is NIL for member in callee.members)
        )
        if nilable and not expr.optional:
            self._error(
                expr.paren,
                "Can only call functions and classes.",
                code=Code.NOT_CALLABLE,
            )
            return ERROR
        if callee is NIL:
            return NIL

        members = list(callee.members) if isinstance(callee, UnionTy) else [callee]
        if expr.optional:
            members = [member for member in members if member is not NIL]
        if not members:
            return NIL
        if any(member != members[0] for member in members):
            self._error(
                expr.paren,
                "Can only call functions and classes.",
                code=Code.NOT_CALLABLE,
            )
            return ERROR

        callable_ty = members[0]
        result: Ty

        if isinstance(callable_ty, ClassObjectTy):
            info = self._classes.get(callable_ty.name)
            if info is None:
                self._error(
                    expr.paren,
                    f"Unknown class '{callable_ty.name}'.",
                    code=Code.UNKNOWN_TYPE,
                )
                return ERROR

            signature = self._initializer(info) or FnTy((), ClassTy(callable_ty.name), 0)
            self._check_call(expr.paren, signature, arguments, expr.spread, expr)
            result = ClassTy(callable_ty.name)
        elif isinstance(callable_ty, FnTy):
            self._check_call(expr.paren, callable_ty, arguments, expr.spread, expr)
            result = callable_ty.ret
        elif isinstance(callable_ty, NativeFnTy):
            result = self._call_native(callable_ty, expr, arguments)
        else:
            self._error(
                expr.paren,
                "Can only call functions and classes.",
                code=Code.NOT_CALLABLE,
            )
            return ERROR

        return union(result, NIL) if expr.optional and nilable else result

    def _call_native(self, callee: NativeFnTy, expr: Call, arguments: list[Ty]) -> Ty:
        if expr.spread:
            self._error(
                expr.paren,
                "Spread arguments are only supported for variadic functions.",
                code=Code.ARITY_MISMATCH,
            )
            return ERROR
        for expression, argument in zip(expr.arguments, arguments, strict=True):
            if isinstance(argument, GenericFnTy):
                token = self._expr_token(expression) or expr.paren
                self._generic_value_error(token, argument.name)
                return ERROR
        if callee.name == "len":
            if len(arguments) != 1:
                self._error(
                    expr.paren,
                    f"Expected 1 arguments but got {len(arguments)}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR

            argument = arguments[0]
            if not self._is_len_able(argument):
                self._error(
                    expr.paren,
                    f"Expected a string, a list or a map, found {display(argument)}.",
                    code=Code.INVALID_OPERANDS,
                    notes=self._argument_notes(expr, 1, expr.paren),
                )
                return ERROR

            return INT

        if callee.name == "chars":
            if len(arguments) != 1:
                self._error(
                    expr.paren,
                    f"Expected 1 arguments but got {len(arguments)}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR

            argument = arguments[0]
            if argument is ERROR:
                return ERROR
            if argument is not ANY and not self._is_string(argument):
                self._error(
                    expr.paren,
                    f"chars() expects a string, found {display(argument)}.",
                    code=Code.INVALID_OPERANDS,
                    notes=self._argument_notes(expr, 1, expr.paren),
                )
                return ERROR

            return ListTy(STRING)

        if callee.name in {"str", "repr"}:
            if len(arguments) != 1:
                self._error(
                    expr.paren,
                    f"Expected 1 arguments but got {len(arguments)}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR

            if arguments[0] is ERROR:
                return ERROR

            return STRING

        if callee.name == "print":
            if len(arguments) != 1:
                self._error(
                    expr.paren,
                    f"Expected 1 arguments but got {len(arguments)}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR

            return NIL

        if callee.name.startswith("math."):
            return self._call_math(callee.name, expr, arguments)

        self._error(
            expr.paren,
            "Can only call functions and classes.",
            code=Code.NOT_CALLABLE,
        )
        return ERROR

    def _call_math(self, name: str, expr: Call, arguments: list[Ty]) -> Ty:
        expected = (
            3
            if name == "math.clamp"
            else 2
            if name
            in {
                "math.min",
                "math.max",
            }
            else 1
        )
        if len(arguments) != expected:
            self._error(
                expr.paren,
                f"Expected {expected} arguments but got {len(arguments)}.",
                code=Code.ARITY_MISMATCH,
            )
            return ERROR

        if any(argument is ERROR for argument in arguments):
            return ERROR
        if name == "math.abs":
            return self._math_numeric_result("math.abs", arguments, expr.paren, expr.arguments)
        if name in {"math.min", "math.max", "math.clamp"}:
            return self._math_numeric_result(name, arguments, expr.paren, expr.arguments)

        self._error(
            expr.paren,
            "Can only call functions and classes.",
            code=Code.NOT_CALLABLE,
        )
        return ERROR

    def _math_numeric_result(
        self,
        name: str,
        arguments: list[Ty],
        token: Token,
        expressions: list[Expr],
    ) -> Ty:
        for index, argument in enumerate(arguments):
            if index < len(expressions):
                self._record_probe(
                    expressions[index],
                    union(INT, FLOAT),
                    SITE_ARGUMENT,
                    self._expr_token(expressions[index]) or token,
                )
            if argument is ANY:
                continue
            if argument is INT or argument is FLOAT:
                continue
            notes = (
                self._provenance_notes(expressions[index], token)
                if index < len(expressions)
                else ()
            )
            self._error(
                token,
                f"{name}() expects numbers.",
                code=Code.MATH_ARGUMENT,
                notes=notes,
            )
            return ERROR

        if any(argument is FLOAT for argument in arguments):
            return FLOAT
        if all(argument is INT for argument in arguments):
            return INT
        return union(INT, FLOAT)

    def _is_len_able(self, ty: Ty) -> bool:
        if ty is ANY or ty is STRING or ty is BYTES or ty is ERROR or isinstance(ty, ListTy):
            return True
        if isinstance(ty, MapTy):
            return True
        if isinstance(ty, TupleTy):
            return True
        if isinstance(ty, UnionTy):
            return all(self._is_len_able(member) for member in ty.members)

        return False

    def _check_call(
        self,
        token: Token,
        signature: FnTy,
        arguments: list[Ty],
        spread: bool = False,
        expr: Call | None = None,
    ) -> None:
        fixed = signature.fixed_params
        minimum = signature.min_params
        count = len(arguments)

        if spread:
            if not signature.variadic:
                self._error(
                    token,
                    "Spread arguments are only supported for variadic functions.",
                    code=Code.ARITY_MISMATCH,
                )
                return
            if count != fixed + 1:
                self._error(
                    token,
                    "Spread arguments only fill the variadic parameter; "
                    "pass the fixed parameters explicitly.",
                    code=Code.ARITY_MISMATCH,
                )
                return
            for index, argument in enumerate(arguments[:-1], start=1):
                if isinstance(argument, GenericFnTy):
                    self._generic_value_error(token, argument.name)
                    continue
                self._record_argument_probe(expr, index, signature.params[index - 1], token)
                if not self._assignable(signature.params[index - 1], argument):
                    self._argument_error(
                        token, index, signature.params[index - 1], argument, call=expr
                    )
            expected_list = ListTy(signature.params[-1])
            self._record_argument_probe(expr, count, expected_list, token)
            if not self._assignable(expected_list, arguments[-1]):
                self._argument_error(token, count, expected_list, arguments[-1], call=expr)
            return

        if signature.variadic:
            if count < minimum:
                self._error(
                    token,
                    f"Expected at least {minimum} arguments but got {count}.",
                    code=Code.ARITY_MISMATCH,
                    lowerable=True,
                )
                return
            for index, argument in enumerate(arguments, start=1):
                if isinstance(argument, GenericFnTy):
                    self._generic_value_error(token, argument.name)
                    continue
                expected = (
                    signature.params[index - 1] if index - 1 < fixed else signature.params[-1]
                )
                self._record_argument_probe(expr, index, expected, token)
                if not self._assignable(expected, argument):
                    self._argument_error(token, index, expected, argument, call=expr)
            return

        maximum = len(signature.params)
        if not minimum <= count <= maximum:
            if minimum == maximum:
                message = f"Expected {minimum} arguments but got {count}."
            elif count < minimum:
                message = f"Expected at least {minimum} arguments but got {count}."
            else:
                message = f"Expected {minimum} to {maximum} arguments but got {count}."
            fixes: tuple[Fix, ...] = ()
            if (
                count > maximum
                and not spread
                and expr is not None
                and expr.arg_ends
                and maximum > 0
                and len(expr.commas) >= maximum
            ):
                start = expr.commas[maximum - 1]
                end = expr.arg_ends[-1]
                start_span = span_of_token(start, self._reporter.file)
                end_span = span_of_token(end, self._reporter.file)
                fixes = (
                    Fix(
                        Applicability.UNSAFE,
                        "Remove the extra arguments.",
                        (
                            Edit(
                                Span(
                                    start_span.file,
                                    start_span.start,
                                    end_span.end,
                                ),
                                "",
                            ),
                        ),
                    ),
                )
            self._error(
                token,
                message,
                code=Code.ARITY_MISMATCH,
                lowerable=True,
                fixes=fixes,
            )
            return

        for index, (argument, param) in enumerate(
            zip(arguments, signature.params, strict=False), start=1
        ):
            if isinstance(argument, GenericFnTy):
                self._generic_value_error(token, argument.name)
                continue
            self._record_argument_probe(expr, index, param, token)
            if not self._assignable(param, argument):
                self._argument_error(token, index, param, argument, call=expr)

    def _instantiate_generic(self, callee: GenericFnTy) -> GenericFnTy:
        fresh = [
            self._fresh_type_var(parameter.name, parameter.bounds)
            for parameter in callee.type_params
        ]
        mapping: dict[TyVar, Ty] = {
            parameter: variable
            for parameter, variable in zip(callee.type_params, fresh, strict=True)
        }
        fn = self._substitute(callee.fn, mapping)
        assert isinstance(fn, FnTy)
        return GenericFnTy(callee.name, tuple(fresh), fn)

    def _infer_class_construction(
        self,
        expr: Call,
        callee: ClassObjectTy,
        expected: Ty | None,
        token: Token,
    ) -> Ty:
        if expr.spread:
            self._error(
                expr.paren,
                "Spread arguments are only supported for variadic functions.",
                code=Code.ARITY_MISMATCH,
            )
            return ERROR
        info = self._classes[callee.name]
        fresh = tuple(self._fresh_type_var(type_param.name) for type_param in info.type_params)
        mapping: dict[TyVar, Ty] = dict(zip(info.type_params, fresh, strict=True))
        # `init` herdado: `B(A)` sem `init` chama o `init` de `A`, mas o resultado é
        # uma instância de `B`. O template é sempre a própria classe.
        initializer = self._initializer(info)
        result_template = self._substitute(ClassTy(info.name, info.type_params), mapping)
        base = initializer or FnTy((), result_template, 0)
        signature_ty = self._substitute(base, mapping)
        assert isinstance(signature_ty, FnTy)
        signature = signature_ty
        bindings: dict[TyVar, Ty] = {}

        if (
            isinstance(expected, ClassTy)
            and expected.name == info.name
            and len(expected.args) == len(fresh)
        ):
            for variable, expected_arg in zip(fresh, expected.args, strict=True):
                bindings[variable] = expected_arg
        elif expected is not None and expected not in (ANY, ERROR):
            self._unify(result_template, expected, bindings, token)

        maximum = len(signature.params)
        minimum = signature.min_params
        count = len(expr.arguments)
        if not minimum <= count <= maximum:
            if minimum == maximum:
                message = f"Expected {minimum} arguments but got {count}."
            elif count < minimum:
                message = f"Expected at least {minimum} arguments but got {count}."
            else:
                message = f"Expected {minimum} to {maximum} arguments but got {count}."
            self._error(token, message, code=Code.ARITY_MISMATCH)
            return ERROR

        previous = (self._generic_bindings, self._generic_origins)
        self._generic_bindings = bindings
        self._generic_origins = {}
        try:
            for index, argument in enumerate(expr.arguments):
                if index >= len(signature.params):
                    break
                template = signature.params[index]
                parameter_type = self._substitute(template, bindings)
                actual = self._check_generic_argument(
                    argument,
                    parameter_type,
                    bindings,
                    token,
                    index + 1,
                    template,
                    probe_site=SITE_ARGUMENT,
                )
                if actual is ERROR:
                    return ERROR
        finally:
            self._generic_bindings, self._generic_origins = previous

        result = self._substitute(result_template, bindings)
        unbound = self._unbound_type_vars(result, fresh)
        if unbound:
            if not self._gradual:
                names = ", ".join(f"'{member.name}'" for member in unbound)
                self._error(
                    token,
                    f"Can't infer type argument(s) {names} for '{info.name}'; annotate the value.",
                    code=Code.GENERIC_INFERENCE,
                )
                return ERROR
            # Gradual: sem anotação não há como inferir; instancia com `Any`.
            for variable in unbound:
                bindings[variable] = ANY
            result = self._substitute(result_template, bindings)

        if isinstance(result, ClassTy) and result.args:
            self.generic_classes.add(result)
            self.generic_class_sites[expr] = result
        return result

    def _infer_generic_call(
        self,
        expr: Call,
        callee: GenericFnTy,
        expected: Ty | None,
        token: Token,
    ) -> Ty:
        instance = self._instantiate_generic(callee)
        signature = instance.fn
        bindings: dict[TyVar, Ty] = {}

        if expected is not None and expected not in (ANY, ERROR):
            # O contexto pode ser opcional (`Result[Int, String]?`): unifica com o
            # único membro não-nil. Um valor opcional *passado* como argumento não
            # entra aqui e continua sendo recusado (não é contexto).
            context = expected
            if isinstance(expected, UnionTy):
                members = [member for member in expected.members if member is not NIL]
                if len(members) == 1:
                    context = members[0]
            self._unify(signature.ret, context, bindings, token)

        fixed = signature.fixed_params
        minimum = signature.min_params
        count = len(expr.arguments)
        if expr.spread:
            if not signature.variadic:
                self._error(
                    token,
                    "Spread arguments are only supported for variadic functions.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR
            if count != fixed + 1:
                self._error(
                    token,
                    "Spread arguments only fill the variadic parameter; "
                    "pass the fixed parameters explicitly.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR
        elif signature.variadic:
            if count < minimum:
                self._error(
                    token,
                    f"Expected at least {minimum} arguments but got {count}.",
                    code=Code.ARITY_MISMATCH,
                )
                return ERROR
        elif not minimum <= count <= len(signature.params):
            if minimum == len(signature.params):
                message = f"Expected {minimum} arguments but got {count}."
            elif count < minimum:
                message = f"Expected at least {minimum} arguments but got {count}."
            else:
                message = (
                    f"Expected {minimum} to {len(signature.params)} arguments but got {count}."
                )
            self._error(token, message, code=Code.ARITY_MISMATCH)
            return ERROR

        previous = (self._generic_bindings, self._generic_origins)
        self._generic_bindings = bindings
        self._generic_origins = {}
        try:
            for index, argument in enumerate(expr.arguments):
                if index >= len(signature.params) and not signature.variadic:
                    break
                template: Ty
                if expr.spread and index == len(expr.arguments) - 1:
                    template = ListTy(signature.params[-1])
                elif signature.variadic and index >= fixed:
                    template = signature.params[-1]
                else:
                    template = signature.params[index]
                parameter_type = self._substitute(template, bindings)
                actual = self._check_generic_argument(
                    argument,
                    parameter_type,
                    bindings,
                    token,
                    index + 1,
                    template,
                    probe_site=SITE_ARGUMENT,
                )
                if actual is ERROR:
                    return ERROR
        finally:
            self._generic_bindings, self._generic_origins = previous

        self._check_type_bounds(instance.type_params, bindings, token)

        result = self._substitute(signature.ret, bindings)
        unbound = self._unbound_type_vars(result, instance.type_params)
        if unbound:
            if not self._gradual:
                names = ", ".join(f"'{variable.name}'" for variable in unbound)
                self._error(
                    token,
                    f"Can't infer type argument(s) {names}.",
                    code=Code.GENERIC_INFERENCE,
                )
                return ERROR
            # Gradual: sem anotação não há como inferir; instancia com `Any`.
            for variable in unbound:
                bindings[variable] = ANY
            result = self._substitute(signature.ret, bindings)

        self._check_polymorphic_recursion(instance, bindings, token)
        if all(variable in bindings for variable in instance.type_params):
            self.generic_fn_instances[expr] = GenericFnInstance(
                callee.name,
                tuple(bindings[variable] for variable in instance.type_params),
            )
        return result

    def _check_type_bounds(
        self,
        variables: tuple[TyVar, ...],
        bindings: dict[TyVar, Ty],
        token: Token,
    ) -> None:
        for variable in variables:
            if not variable.bounds:
                continue
            actual = bindings.get(variable)
            if actual is None:
                continue
            for bound in variable.bounds:
                if self._satisfies_bound(actual, bound):
                    continue
                self._error(
                    token,
                    f"Type argument '{display(actual)}' for '{variable.name}' "
                    f"doesn't satisfy constraint '{bound}'.",
                    code=Code.TYPE_MISMATCH,
                )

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
    ) -> Ty:
        """Checa um argumento contra `expected` (já substituído).

        `template` é o parâmetro **não substituído** da assinatura: mesmo quando
        `expected` virou um tipo concreto (`Int`), ele permite explicar qual
        argumento ligou o `TyVar` que o originou (CHK-P0.4).
        """
        resolved = self._substitute(expected, bindings)
        # Vínculos existentes no início da checagem deste argumento; o que nascer
        # daqui em diante é originário deste índice.
        before = set(bindings)

        if isinstance(resolved, TyVar):
            actual = self._infer(expr)
            if isinstance(actual, GenericFnTy):
                return self._generic_value_error(token, actual.name)
            if not self._unify(resolved, actual, bindings, token):
                self._argument_error(
                    token, index, resolved, actual, notes=self._origin_notes(template)
                )
                return ERROR
            self._record_origins(bindings, before, index)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return actual

        if not self._has_any_type_var(resolved):
            return self._check(
                expr,
                resolved,
                token,
                notes=self._origin_notes(template),
                probe_site=probe_site,
            )

        if isinstance(expr, ListLiteral) and isinstance(resolved, ListTy):
            element = resolved.element
            element_template = template.element if isinstance(template, ListTy) else None
            for item in expr.elements:
                if (
                    self._check_generic_argument(
                        item, element, bindings, token, index, element_template
                    )
                    is ERROR
                ):
                    return ERROR
            result: Ty = ListTy(self._substitute(element, bindings))
            # O argumento contextual também não passa por `_infer`: publica aqui para
            # o THIR não receber o literal sem tipo (issue #516).
            self._publish(expr, result)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return result

        if isinstance(expr, MapLiteral) and isinstance(resolved, MapTy):
            key_template = template.key if isinstance(template, MapTy) else None
            value_template = template.value if isinstance(template, MapTy) else None
            for key, value in expr.entries:
                if (
                    self._check_generic_argument(
                        key, resolved.key, bindings, token, index, key_template
                    )
                    is ERROR
                    or self._check_generic_argument(
                        value, resolved.value, bindings, token, index, value_template
                    )
                    is ERROR
                ):
                    return ERROR
            result = MapTy(
                self._substitute(resolved.key, bindings),
                self._substitute(resolved.value, bindings),
            )
            self._publish(expr, result)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return result

        if isinstance(expr, Lambda) and isinstance(resolved, FnTy):
            actual = self._lambda_type(expr, resolved)
            if not self._unify(resolved, actual, bindings, token):
                self._argument_error(
                    token, index, resolved, actual, notes=self._origin_notes(template)
                )
                return ERROR
            self._record_origins(bindings, before, index)
            concrete = self._substitute(actual, bindings)
            self._publish(expr, concrete)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return actual

        if isinstance(expr, Call):
            actual = self._infer_call(expr, resolved, token)
            if actual is ERROR:
                return ERROR
            if not self._unify(resolved, actual, bindings, token):
                self._argument_error(
                    token, index, resolved, actual, notes=self._origin_notes(template)
                )
                return ERROR
            self._record_origins(bindings, before, index)
            # `_infer_call` não publica; sem isso a chamada aninhada em argumento
            # genérico (`sort(slice(...), cmp)`) fica ausente do mapa (issue #516).
            self._publish(expr, actual)
            if probe_site is not None:
                self._record_probe(
                    expr,
                    self._substitute(resolved, bindings),
                    probe_site,
                    self._expr_token(expr) or token,
                )
            return actual

        actual = self._infer(expr)
        if isinstance(actual, GenericFnTy):
            return self._generic_value_error(token, actual.name)
        if not self._unify(resolved, actual, bindings, token):
            # Sem `Call` no contexto deste helper: a mensagem é a mesma, com a nota
            # de proveniência do vínculo do parâmetro.
            self._argument_error(token, index, resolved, actual, notes=self._origin_notes(template))
            return ERROR
        self._record_origins(bindings, before, index)
        if probe_site is not None:
            self._record_probe(
                expr,
                self._substitute(resolved, bindings),
                probe_site,
                self._expr_token(expr) or token,
            )

        return actual

    def _generic_value_error(self, token: Token, name: str) -> Ty:
        self._error(
            token,
            f"Generic function '{name}' can't be used as a value yet; "
            "call it so its type arguments can be inferred.",
            code=Code.GENERIC_INFERENCE,
        )
        return ERROR

    def _check_polymorphic_recursion(
        self,
        instance: GenericFnTy,
        bindings: dict[TyVar, Ty],
        token: Token,
    ) -> None:
        if not self._generic_context:
            return

        name, current_params = self._generic_context[-1]
        if instance.name != name:
            return

        for fresh, current in zip(instance.type_params, current_params, strict=False):
            argument = self._substitute(fresh, bindings)
            if argument == current:
                continue
            if self._contains_any_type_var(argument, current_params):
                self._error(
                    token,
                    "Polymorphic recursion is not supported yet; "
                    "the type arguments must stay the same.",
                    code=Code.GENERIC_UNSUPPORTED,
                )
                return

    def visit_get_expr(self, expr: Get) -> Ty:
        key = self._refinement_path(expr)
        narrowed = self._narrowed_at(key) if key is not None else None
        if narrowed is not None:
            # O caminho estreitado devolve o valor refinado sem visitar o receptor.
            # O THIR e a varredura de totalidade exigem todo nó publicado: inferir o
            # receptor aqui só publica a cadeia que o refinamento já percorreu, sem
            # mudar o tipo/veredito do nó (issue #516).
            self._infer(expr.object)
            self._publish(expr, narrowed)
            return narrowed

        obj = self._infer(expr.object)
        return self._get_property_type(obj, expr.name, expr.optional, source=expr.object)

    def _get_property_type(
        self, obj: Ty, name: Token, optional: bool, *, source: Expr | None = None
    ) -> Ty:
        if obj is ANY:
            self._error(
                name,
                "Can't access a member of `Any`; narrow it with `is` or cast it with `as` first.",
                code=Code.ANY_ACCESS,
                notes=self._narrowing_notes(source) if source is not None else (),
            )
            return ERROR
        if isinstance(obj, TyVar):
            found: list[FnTy] = []
            for bound in obj.bounds:
                interface_info = self._interfaces.get(bound)
                if interface_info is None:
                    continue
                signature = interface_info.methods.get(name.lexeme)
                if signature is not None:
                    found.append(signature)
            if not found:
                self._error(
                    name,
                    f"Type parameter '{obj.name}' has no method "
                    f"'{name.lexeme}'; add an interface bound.",
                    code=Code.UNDEFINED_NAME,
                )
                return ERROR
            if any(signature != found[0] for signature in found):
                self._error(
                    name,
                    f"Method '{name.lexeme}' is ambiguous between interface "
                    f"bounds of '{obj.name}'.",
                    code=Code.INVALID_OVERRIDE,
                )
                return ERROR
            return found[0]
        if isinstance(obj, EnumObjectTy):
            info = self._enums.get(obj.name)
            if info is None:
                self._error(name, f"Unknown enum '{obj.name}'.", code=Code.UNKNOWN_TYPE)
                return ERROR
            variant = info.variants.get(name.lexeme)
            if variant is None:
                self._error(name, f"Unknown variant '{name.lexeme}'.", code=Code.UNDEFINED_NAME)
                return ERROR
            if info.type_params:
                if not variant.payload:
                    self._error(
                        name,
                        "Nullary variants of generic enums aren't supported yet; add a payload.",
                        code=Code.GENERIC_UNSUPPORTED,
                    )
                    return ERROR
                return GenericFnTy(
                    f"{obj.name}.{name.lexeme}",
                    info.type_params,
                    FnTy(
                        variant.payload,
                        EnumTy(obj.name, info.type_params),
                        len(variant.payload),
                    ),
                )
            if not variant.payload:
                return EnumTy(obj.name)
            return FnTy(
                variant.payload,
                EnumTy(obj.name),
                len(variant.payload),
            )

        if isinstance(obj, NativeModuleTy):
            member = self._native_modules.get(obj.name, {}).get(name.lexeme)
            if member is None:
                self._error(
                    name,
                    f"Undefined property '{name.lexeme}'.",
                    code=Code.UNDEFINED_NAME,
                )
                return ERROR
            return member

        nilable = obj is NIL or (
            isinstance(obj, UnionTy) and any(member is NIL for member in obj.members)
        )
        if nilable and not optional:
            self._error(
                name,
                "Only instances have properties.",
                code=Code.TYPE_MISMATCH,
                notes=self._narrowing_notes(source) if source is not None else (),
            )
            return ERROR
        if obj is NIL:
            return NIL

        members = list(obj.members) if isinstance(obj, UnionTy) else [obj]
        if optional:
            members = [member for member in members if member is not NIL]
        if not members:
            return NIL

        result: Ty
        if all(isinstance(member, ListTy) for member in members):
            lists = [member for member in members if isinstance(member, ListTy)]
            result = self._list_property(lists, name)
        elif all(isinstance(member, MapTy) for member in members):
            maps = [member for member in members if isinstance(member, MapTy)]
            result = self._map_property(maps, name)
        elif all(member is BYTES for member in members):
            result = self._bytes_property(name)
        elif all(isinstance(member, ClassTy) for member in members):
            classes = [member for member in members if isinstance(member, ClassTy)]
            if len(classes) == 1:
                result = self._instance_property(classes[0], name)
            else:
                results = [
                    self._instance_property(member, name, report=False) for member in classes
                ]
                if any(item != results[0] for item in results):
                    self._error(name, "Only instances have properties.", code=Code.TYPE_MISMATCH)
                    return ERROR
                result = results[0]
        elif all(isinstance(member, InterfaceTy) for member in members):
            interfaces = [member for member in members if isinstance(member, InterfaceTy)]
            if len(interfaces) == 1:
                result = self._interface_property(interfaces[0], name)
            else:
                results = [
                    self._interface_property(member, name, report=False) for member in interfaces
                ]
                if any(item != results[0] for item in results):
                    self._error(name, "Only instances have properties.", code=Code.TYPE_MISMATCH)
                    return ERROR
                result = results[0]
        else:
            self._error(name, "Only instances have properties.", code=Code.TYPE_MISMATCH)
            return ERROR

        return union(result, NIL) if optional and nilable else result

    def _bytes_property(self, name: Token) -> Ty:
        signature = BYTES_METHODS.get(name.lexeme)
        if signature is None:
            self._error(name, f"Undefined property '{name.lexeme}'.", code=Code.UNDEFINED_NAME)
            return ERROR
        return signature

    def _list_property(self, lists: list[ListTy], name: Token) -> Ty:
        element = lists[0].element
        if any(item.element != element for item in lists[1:]):
            self._error(
                name,
                "List method requires a single element type.",
                code=Code.INVALID_LIST,
            )
            return ERROR

        if name.lexeme == "push":
            return FnTy((element,), NIL, 1)
        if name.lexeme == "pop":
            return FnTy((), element, 0)

        self._error(name, f"Undefined property '{name.lexeme}'.", code=Code.UNDEFINED_NAME)
        return ERROR

    def _map_property(self, maps: list[MapTy], name: Token) -> Ty:
        key = maps[0].key
        value = maps[0].value
        if any(item.key != key or item.value != value for item in maps[1:]):
            self._error(
                name,
                "Map method requires a single key/value type.",
                code=Code.INVALID_MAP,
            )
            return ERROR

        if name.lexeme == "get":
            return FnTy((key,), union(value, NIL), 1)
        if name.lexeme == "has":
            return FnTy((key,), BOOL, 1)
        if name.lexeme == "remove":
            return FnTy((key,), value, 1)
        if name.lexeme == "keys":
            return FnTy((), ListTy(key), 0)
        if name.lexeme == "values":
            return FnTy((), ListTy(value), 0)

        self._error(name, f"Undefined property '{name.lexeme}'.", code=Code.UNDEFINED_NAME)
        return ERROR

    def _class_bindings(self, obj: ClassTy) -> dict[TyVar, Ty]:
        info = self._classes.get(obj.name)
        if info is None or not info.type_params:
            return {}
        if len(info.type_params) != len(obj.args):
            return {}
        return {
            param: arg
            for param, arg in zip(info.type_params, obj.args, strict=True)
            if param != arg
        }

    def _instance_property(self, obj: ClassTy, name: Token, *, report: bool = True) -> Ty:
        bindings = self._class_bindings(obj)
        field_info = self._find_field(obj.name, name.lexeme)
        if field_info is not None:
            return self._substitute(field_info.ty, bindings)

        method = self._find_method(obj.name, name.lexeme)
        if method is not None:
            return self._substitute(method, bindings)

        if report:
            notes: tuple[str, ...] = ()
            info = self._classes.get(obj.name)
            if info is not None and not info.declared:
                notes = (
                    f"Class '{_short_name(obj.name)}' is declared later in the flattened "
                    "program; declare it before this use or, in an import cycle, move it "
                    "to a module outside the cycle.",
                )
            self._error(
                name,
                f"Undefined property '{name.lexeme}'.",
                code=Code.UNDEFINED_NAME,
                notes=notes,
            )

        return ERROR

    def _interface_property(self, obj: InterfaceTy, name: Token, *, report: bool = True) -> Ty:
        info = self._interfaces.get(obj.name)
        if info is not None:
            method = info.methods.get(name.lexeme)
            if method is not None:
                return method

        if report:
            self._error(
                name,
                f"Interface '{obj.name}' has no method '{name.lexeme}'.",
                code=Code.UNDEFINED_NAME,
            )

        return ERROR

    def visit_grouping_expr(self, expr: Grouping) -> Ty:
        return self._infer(expr.expression)

    def visit_literal_expr(self, expr: Literal) -> Ty:
        value = expr.value
        if value is None:
            return NIL
        if isinstance(value, bool):
            return BOOL
        if isinstance(value, int):
            return INT
        if isinstance(value, float):
            return FLOAT
        if isinstance(value, str):
            return STRING

        return ANY

    def visit_list_expr(self, expr: ListLiteral) -> Ty:
        if not expr.elements:
            self._error(
                expr.bracket,
                "Can't infer the element type of an empty list; annotate it as List[T].",
                code=Code.INVALID_LIST,
            )
            return ListTy(ERROR)

        element = self._infer(expr.elements[0])
        for item in expr.elements[1:]:
            element = self._join_element(element, self._infer(item), expr.bracket)

        return ListTy(element)

    def _join_element(self, left: Ty, right: Ty, token: Token) -> Ty:
        if left is ERROR or right is ERROR:
            return ERROR
        if left == right:
            return left
        if left is ANY or right is ANY:
            return ANY
        if (left is INT and right is FLOAT) or (left is FLOAT and right is INT):
            return FLOAT
        if isinstance(left, UnionTy) or isinstance(right, UnionTy):
            self._error(
                token,
                "List elements must have a common type; annotate the list as "
                "List[A | B] to allow mixed elements.",
                code=Code.INVALID_LIST,
            )
            return ERROR
        if self._assignable(left, right):
            return left
        if self._assignable(right, left):
            return right

        self._error(
            token,
            "List elements must have a common type; found "
            f"{display(left)} and {display(right)}. Annotate as "
            f"List[{display(left)} | {display(right)}] to allow mixed elements.",
            code=Code.INVALID_LIST,
        )
        return ERROR

    def visit_interpolated_expr(self, expr: InterpolatedString) -> Ty:
        for part in expr.parts:
            if not isinstance(part, str):
                self._infer(part)

        return STRING

    def visit_map_expr(self, expr: MapLiteral) -> Ty:
        if not expr.entries:
            self._error(
                expr.brace,
                "Can't infer the key and value types of an empty map; annotate it as Map[K, V].",
                code=Code.INVALID_MAP,
            )
            return MapTy(ERROR, ERROR)

        key_ty = self._infer(expr.entries[0][0])
        value_ty = self._infer(expr.entries[0][1])
        for key, value in expr.entries[1:]:
            key_ty = self._join_map_key(key_ty, self._infer(key), expr.brace)
            value_ty = self._join_map_value(value_ty, self._infer(value), expr.brace)

        if not self._valid_map_key(key_ty):
            self._error(expr.brace, "Map keys must be String, Int or Bool.", code=Code.INVALID_MAP)
            key_ty = ERROR

        return MapTy(key_ty, value_ty)

    def _join_map_key(self, left: Ty, right: Ty, token: Token) -> Ty:
        if left is ERROR or right is ERROR:
            return ERROR
        if left == right:
            return left
        if left is ANY or right is ANY:
            return ANY
        if isinstance(left, UnionTy) or isinstance(right, UnionTy):
            self._error(
                token,
                "Map keys must have a common type; annotate the map as "
                "Map[K, V] to allow mixed keys.",
                code=Code.INVALID_MAP,
            )
            return ERROR
        if self._assignable(left, right):
            return left
        if self._assignable(right, left):
            return right

        self._error(
            token,
            "Map keys must have a common type; found "
            f"{display(left)} and {display(right)}. Annotate as "
            f"Map[{display(left)} | {display(right)}, V] to allow mixed keys.",
            code=Code.INVALID_MAP,
        )
        return ERROR

    def _join_map_value(self, left: Ty, right: Ty, token: Token) -> Ty:
        if left is ERROR or right is ERROR:
            return ERROR
        if left == right:
            return left
        if left is ANY or right is ANY:
            return ANY
        if (left is INT and right is FLOAT) or (left is FLOAT and right is INT):
            return FLOAT
        if isinstance(left, UnionTy) or isinstance(right, UnionTy):
            self._error(
                token,
                "Map values must have a common type; annotate the map as "
                "Map[K, V] to allow mixed values.",
                code=Code.INVALID_MAP,
            )
            return ERROR
        if self._assignable(left, right):
            return left
        if self._assignable(right, left):
            return right

        self._error(
            token,
            "Map values must have a common type; found "
            f"{display(left)} and {display(right)}. Annotate as "
            f"Map[K, {display(left)} | {display(right)}] to allow mixed values.",
            code=Code.INVALID_MAP,
        )
        return ERROR

    def _tuple_index(self, tuple_ty: TupleTy, index: Ty, expr: Index) -> Ty:
        if index not in (INT, ANY, ERROR):
            self._error(
                expr.bracket,
                f"Tuple index must be an integer, found {display(index)}.",
                code=Code.INVALID_LIST,
            )
            return ERROR

        literal = self._literal_int(expr.index)
        if literal is None:
            return union(*tuple_ty.items)
        if not 0 <= literal < len(tuple_ty.items):
            self._error(
                expr.bracket,
                f"Tuple index {literal} out of bounds for length {len(tuple_ty.items)}.",
                code=Code.INVALID_LIST,
            )
            return ERROR

        return tuple_ty.items[literal]

    def _literal_int(self, expr: Expr) -> int | None:
        if isinstance(expr, Grouping):
            return self._literal_int(expr.expression)
        if isinstance(expr, Literal) and type(expr.value) is int:
            return expr.value

        return None

    def visit_match_expr(self, expr: Match) -> Ty:
        return self._match(expr, None)

    def _match(self, expr: Match, expected: Ty | None) -> Ty:
        scrutinee = self._infer(expr.scrutinee)
        if scrutinee is ERROR:
            return ERROR
        if isinstance(scrutinee, EnumTy):
            return self._match_enum(expr, scrutinee, expected)
        if scrutinee is INT or scrutinee is STRING or scrutinee is BOOL or scrutinee is NIL:
            return self._match_literal(expr, scrutinee, expected)

        self._error(
            expr.keyword,
            "match requires an enum, Int, String, Bool or nil value; narrow it first.",
            code=Code.TYPE_MISMATCH,
        )
        return ERROR

    def _pattern_token(self, pattern: Pattern) -> Token:
        if isinstance(pattern, VariantPattern):
            return pattern.variant
        return pattern.token

    def _check_match_arm(
        self,
        body: Expr,
        states: list[RefinementState],
        expected: Ty | None = None,
        token: Token | None = None,
    ) -> Ty:
        """Checa um braço a partir do estado de entrada e guarda a saída (ADR-0141).

        Cada braço parte do mesmo estado; o `match` não pode terminar com o refino do
        último braço avaliado.
        """
        base = dict(self._narrowings)
        try:
            if expected is None:
                result = self._infer(body)
            else:
                assert token is not None
                result = self._check(body, expected, token)
            states.append(dict(self._narrowings))
            return result
        finally:
            self._narrowings = base

    def _merge_match_states(self, states: list[RefinementState]) -> RefinementState:
        """Join dos braços, descartando refinos de escopos que já fecharam (bindings)."""
        depth = len(self._scopes)
        live = [{key: ty for key, ty in state.items() if key[0] < depth} for state in states]
        return join_exits(*live) if live else dict(self._narrowings)

    def _match_enum(self, expr: Match, scrutinee: EnumTy, expected: Ty | None = None) -> Ty:
        info = self._enums.get(scrutinee.name)
        if info is None:
            self._error(expr.keyword, f"Unknown enum '{scrutinee.name}'.", code=Code.UNKNOWN_TYPE)
            return ERROR

        bindings: dict[TyVar, Ty] = {}
        if scrutinee.args:
            bindings = dict(zip(info.type_params, scrutinee.args, strict=True))

        covered: set[str] = set()
        wildcard = False
        arm_types: list[Ty] = []
        arm_states: list[RefinementState] = []

        for arm in expr.arms:
            pattern = arm.pattern
            if isinstance(pattern, WildcardPattern):
                if wildcard:
                    self._error(
                        pattern.token, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH
                    )
                wildcard = True
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            if isinstance(pattern, LiteralPattern):
                self._error(
                    pattern.token,
                    "Literal patterns only match Int, String, Bool or nil; "
                    "use an enum variant pattern.",
                    code=Code.TYPE_MISMATCH,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            assert isinstance(pattern, VariantPattern)
            if wildcard:
                self._error(pattern.variant, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH)
            if pattern.enum.lexeme != scrutinee.name:
                self._error(
                    pattern.enum,
                    f"Pattern '{pattern.enum.lexeme}.{pattern.variant.lexeme}' "
                    f"doesn't match enum '{scrutinee.name}'.",
                    code=Code.TYPE_MISMATCH,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            variant = info.variants.get(pattern.variant.lexeme)
            if variant is None:
                self._error(
                    pattern.variant,
                    f"Unknown variant '{pattern.variant.lexeme}'.",
                    code=Code.UNDEFINED_NAME,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            if len(variant.payload) != len(pattern.bindings):
                self._error(
                    pattern.variant,
                    f"Variant '{scrutinee.name}.{variant.name}' expects "
                    f"{len(variant.payload)} binding(s), got "
                    f"{len(pattern.bindings)}.",
                    code=Code.ARITY_MISMATCH,
                )
            if variant.name in covered:
                self._error(pattern.variant, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH)
            covered.add(variant.name)

            self._begin_scope()
            seen: set[str] = set()
            for token, item_ty in zip(pattern.bindings, variant.payload, strict=False):
                if token.lexeme in seen:
                    self._error(
                        token,
                        f"Binding '{token.lexeme}' is declared twice in this pattern.",
                        code=Code.INVALID_CHECKER_DECLARATION,
                    )
                seen.add(token.lexeme)
                self._define(token, self._substitute(item_ty, bindings))

            arm_types.append(
                self._check_match_arm(arm.body, arm_states, expected, self._pattern_token(pattern))
            )
            self._end_scope()

        if not wildcard:
            missing = [f"{scrutinee.name}.{name}" for name in info.variants if name not in covered]
            if missing:
                self._error(
                    expr.keyword,
                    "Non-exhaustive match; missing " + ", ".join(missing) + ".",
                    code=Code.MATCH_EXHAUSTIVENESS,
                )

        self._narrowings = self._merge_match_states(arm_states)
        return union(*arm_types)

    def _match_literal(self, expr: Match, scrutinee: Ty, expected: Ty | None = None) -> Ty:
        domain = self._literal_domain(expr.scrutinee, scrutinee)
        wildcard = False
        covered: set[tuple[str, object]] = set()
        arm_types: list[Ty] = []
        arm_states: list[RefinementState] = []

        for arm in expr.arms:
            pattern = arm.pattern
            if isinstance(pattern, WildcardPattern):
                if wildcard:
                    self._error(
                        pattern.token, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH
                    )
                wildcard = True
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            if isinstance(pattern, VariantPattern):
                self._error(
                    pattern.enum,
                    f"Enum variant patterns don't match {display(scrutinee)}; "
                    "use a literal pattern or '_'.",
                    code=Code.TYPE_MISMATCH,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            assert isinstance(pattern, LiteralPattern)
            if wildcard:
                self._error(pattern.token, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH)

            literal_ty = self._literal_ty(pattern.value)
            if literal_ty is not scrutinee:
                self._error(
                    pattern.token,
                    f"Pattern of type {display(literal_ty)} doesn't match {display(scrutinee)}.",
                    code=Code.TYPE_MISMATCH,
                )
                arm_types.append(
                    self._check_match_arm(
                        arm.body, arm_states, expected, self._pattern_token(pattern)
                    )
                )
                continue

            key = self._literal_key(pattern.value)
            if key in covered:
                self._error(pattern.token, "Unreachable match arm.", code=Code.UNREACHABLE_MATCH)
            covered.add(key)
            arm_types.append(
                self._check_match_arm(arm.body, arm_states, expected, self._pattern_token(pattern))
            )

        if not wildcard and domain is not None:
            missing = [value for value in domain.values if self._literal_key(value) not in covered]
            if missing:
                rendered = ", ".join(self._literal_text(value) for value in missing)
                self._error(
                    expr.keyword,
                    f"Non-exhaustive match; missing {rendered}.",
                    code=Code.MATCH_EXHAUSTIVENESS,
                )
        elif not wildcard:
            self._error(
                expr.keyword,
                "Non-exhaustive match; add a '_' arm.",
                code=Code.MATCH_EXHAUSTIVENESS,
            )

        self._narrowings = self._merge_match_states(arm_states)
        return union(*arm_types)

    def _literal_domain(self, expr: Expr, scrutinee: Ty) -> LiteralSetTy | None:
        """Domínio finito do scrutinee de `match`; `None` significa desconhecido.

        `Literal` é o próprio valor; um caminho estreitado por igualdade carrega o
        domínio cru guardado no narrowing; `Bool`/`Nil` têm domínio finito pelo tipo
        (dois/um valor). Qualquer outro caso é um domínio infinito e mantém o `_`.
        """
        if isinstance(expr, Grouping):
            return self._literal_domain(expr.expression, scrutinee)
        if isinstance(expr, Literal):
            return self._singleton_domain(expr.value)
        path = self._refinement_path(expr)
        if path is not None:
            narrowed = self._narrowings.get(path)
            if isinstance(narrowed, LiteralSetTy) and narrowed.base == scrutinee:
                return narrowed

        return self._finite_domain(scrutinee)

    @staticmethod
    def _singleton_domain(value: object) -> LiteralSetTy | None:
        if value is None:
            return literal_set(NIL, (None,))
        if isinstance(value, bool):
            # `Bool` tem exatamente dois valores: um literal `true`/`false` no fonte
            # ainda exige o outro braço (aceite da #520), então o domínio é o do tipo.
            return Checker._finite_domain(BOOL)
        if isinstance(value, int):
            return literal_set(INT, (value,))
        if isinstance(value, str):
            return literal_set(STRING, (value,))

        return None

    @staticmethod
    def _finite_domain(ty: Ty) -> LiteralSetTy | None:
        """Domínio finito intrínseco do tipo base (só `Bool` e `Nil`)."""
        if ty is BOOL:
            return literal_set(BOOL, (False, True))
        if ty is NIL:
            return literal_set(NIL, (None,))

        return None

    @staticmethod
    def _literal_text(value: object) -> str:
        """Forma-fonte determinística de um valor na mensagem de exaustividade."""
        if value is None:
            return "nil"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, int):
            return str(value)
        if isinstance(value, str):
            escaped = (
                value.replace("\\", "\\\\")
                .replace('"', '\\"')
                .replace("\n", "\\n")
                .replace("\r", "\\r")
                .replace("\t", "\\t")
            )
            return f'"{escaped}"'

        return str(value)

    @staticmethod
    def _literal_ty(value: object) -> Ty:
        if value is None:
            return NIL
        if isinstance(value, bool):
            return BOOL
        if isinstance(value, int):
            return INT
        return STRING

    @staticmethod
    def _literal_key(value: object) -> tuple[str, object]:
        if value is None:
            return ("nil", "")
        if isinstance(value, bool):
            return ("bool", value)
        if isinstance(value, int):
            return ("int", value)
        return ("string", value)

    def visit_tuple_expr(self, expr: TupleLiteral) -> Ty:
        return TupleTy(tuple(self._infer(element) for element in expr.elements))

    def visit_destructure_stmt(self, stmt: Destructure) -> None:
        names = pattern_names(stmt.pattern)
        seen: set[str] = set()
        for name in names:
            if name.lexeme in seen:
                self._error(
                    name,
                    f"Variable '{name.lexeme}' is declared twice in this destructuring.",
                    code=Code.INVALID_CHECKER_DECLARATION,
                )
            seen.add(name.lexeme)

        token = first_token(stmt.pattern)
        if stmt.type_annotation is not None:
            declared = self._resolve_type(stmt.type_annotation, token)
            self._check(stmt.initializer, declared, token, probe_site=SITE_BINDING)
            ty = declared
        else:
            ty = self._infer(stmt.initializer)
            self._record_probe(stmt.initializer, ty, SITE_BINDING, token)

        source = self._expr_provenance(stmt.initializer, ty)
        provenance = self._destructure_provenance(stmt.pattern, ty, source)
        self._bind_pattern(stmt.pattern, ty, provenance)

    def _bind_pattern(
        self,
        pattern: DestructurePattern,
        ty: Ty,
        provenance: dict[str, _PatternSource],
    ) -> None:
        if isinstance(pattern, NamePattern):
            self._define(pattern.name, ty)
            source = provenance.get(pattern.name.lexeme)
            if source is not None:
                key = (len(self._scopes) - 1, pattern.name.lexeme, ())
                self._bind_provenance(key, ty, source)
            return

        token = first_token(pattern)
        items = self._destructure_items(ty, token)
        if items is None or len(items) != len(pattern.elements):
            if items is not None:
                self._error(
                    token,
                    f"Destructuring expects {len(pattern.elements)} values, found {len(items)}.",
                    code=Code.ARITY_MISMATCH,
                )
            for name in pattern_names(pattern):
                self._define(name, ERROR)
            return

        for element, item in zip(pattern.elements, items, strict=True):
            self._bind_pattern(element, item, provenance)

    def _destructure_items(self, ty: Ty, token: Token) -> tuple[Ty, ...] | None:
        if ty is ANY:
            self._error(
                token,
                "Can't destructure Any; add a tuple annotation.",
                code=Code.MISSING_ANNOTATION,
            )
            return None
        if isinstance(ty, TupleTy):
            return ty.items
        if isinstance(ty, UnionTy) and all(isinstance(member, TupleTy) for member in ty.members):
            members = [member for member in ty.members if isinstance(member, TupleTy)]
            arity = len(members[0].items)
            if any(len(member.items) != arity for member in members):
                self._error(
                    token,
                    "Tuple members of the union have different arity.",
                    code=Code.TYPE_MISMATCH,
                )
                return None
            return tuple(
                union(*(member.items[position] for member in members)) for position in range(arity)
            )

        self._error(
            token, f"Can only destructure tuples, found {display(ty)}.", code=Code.TYPE_MISMATCH
        )
        return None

    def visit_index_expr(self, expr: Index) -> Ty:
        key = self._refinement_path(expr)
        narrowed = self._narrowed_at(key) if key is not None else None
        if narrowed is not None:
            # O caminho estreitado devolve o valor refinado sem visitar o receptor; o
            # backend precisa do tipo do mapa/lista para baixar e desembrulhar o índice
            # (issue #236). Publicar o operando também mantém `storage_types` coerente.
            self._infer(expr.object)
            self._infer(expr.index)
            self._publish(expr, narrowed)
            if self._is_mutable_container(narrowed) and self._is_view_expr(expr.object):
                self._cast_view_nodes.add(expr)
            return narrowed

        obj = self._infer(expr.object)
        if isinstance(obj, GenericFnTy):
            self._error(
                expr.bracket,
                "Type arguments on a call aren't supported; let the checker infer them.",
                code=Code.TYPE_ARGUMENTS,
            )
            return ERROR

        index = self._infer(expr.index)

        if obj is ERROR:
            return ERROR
        if obj is ANY:
            self._error(
                expr.bracket,
                "Can't index a value of type `Any`; cast it with `as` first.",
                code=Code.ANY_ACCESS,
                notes=self._narrowing_notes(expr.object),
            )
            return ERROR
        if isinstance(obj, TupleTy):
            result = self._tuple_index(obj, index, expr)
            self._mark_tuple_index_view(expr, obj, result)
            return result
        if isinstance(obj, UnionTy) and all(isinstance(member, TupleTy) for member in obj.members):
            return union(
                *(
                    self._tuple_index(member, index, expr)
                    for member in obj.members
                    if isinstance(member, TupleTy)
                )
            )
        if isinstance(obj, MapTy):
            if not self._assignable(obj.key, index):
                self._error(
                    expr.bracket,
                    f"Expected {display(obj.key)}, found {display(index)}.",
                    notes=self._provenance_notes(expr.index, expr.bracket),
                    code=Code.TYPE_MISMATCH,
                    help=self._any_cast_help(obj.key, index),
                )
            if self._is_mutable_container(obj.value) and (
                self._is_view_expr(expr.object) or expr.object in self._element_view_nodes
            ):
                self._cast_view_nodes.add(expr)
            return obj.value
        if obj is BYTES:
            self._check_index_type(index, expr, expr.index, owner="Bytes")
            return INT
        if not isinstance(obj, ListTy):
            self._error(expr.bracket, "Only lists and maps can be indexed.", code=Code.INVALID_LIST)
            return ERROR

        self._check_index_type(index, expr, expr.index)
        if self._is_mutable_container(obj.element) and (
            self._is_view_expr(expr.object) or expr.object in self._element_view_nodes
        ):
            self._cast_view_nodes.add(expr)
        return obj.element

    def visit_index_set_expr(self, expr: IndexSet) -> Ty:
        self._mark_heap_effect()
        result = self._index_set(expr)
        receiver_ty = self.types.get(expr.object)
        if self._is_view_expr(expr.object):
            if receiver_ty is not None and receiver_ty is not ERROR:
                self._view_mutation_error(expr.bracket, receiver_ty)
        else:
            self._stale_views(keep_ty=receiver_ty, token=expr.bracket)
        base = self._refinement_path(expr.object)
        segment = self._literal_segment(expr.index)
        if base is not None and segment is not None:
            self._invalidate_shape((base[0], base[1], base[2] + (segment,)), token=expr.bracket)
        else:
            # Índice dinâmico não tem caminho: conservador, derruba tudo.
            self._invalidate_members(reason="write", token=expr.bracket)
        return result

    def _index_set(self, expr: IndexSet) -> Ty:
        obj = self._infer(expr.object)
        index = self._infer(expr.index)
        value = self._infer(expr.value)

        if obj is ANY:
            return value
        if obj is ERROR:
            return ERROR
        if isinstance(obj, MapTy):
            self._record_probe(
                expr.index,
                obj.key,
                SITE_INDEX_WRITE,
                self._expr_token(expr.index) or expr.bracket,
            )
            self._record_probe(
                expr.value,
                obj.value,
                SITE_INDEX_WRITE,
                self._expr_token(expr.value) or expr.bracket,
            )
            if not self._assignable(obj.key, index):
                self._error(
                    expr.bracket,
                    f"Expected {display(obj.key)}, found {display(index)}.",
                    notes=self._provenance_notes(expr.index, expr.bracket),
                    code=Code.TYPE_MISMATCH,
                    help=self._any_cast_help(obj.key, index),
                )
            if not self._assignable(obj.value, value):
                self._error(
                    expr.bracket,
                    f"Expected {display(obj.value)}, found {display(value)}.",
                    notes=self._provenance_notes(expr.value, expr.bracket),
                    code=Code.TYPE_MISMATCH,
                    help=self._any_cast_help(obj.value, value),
                )
            return value
        if not isinstance(obj, ListTy):
            self._error(expr.bracket, "Only lists and maps can be indexed.", code=Code.INVALID_LIST)
            return value

        self._record_probe(
            expr.index,
            INT,
            SITE_INDEX_WRITE,
            self._expr_token(expr.index) or expr.bracket,
        )
        self._record_probe(
            expr.value,
            obj.element,
            SITE_INDEX_WRITE,
            self._expr_token(expr.value) or expr.bracket,
        )
        self._check_index_type(index, expr, expr.index)
        if not self._assignable(obj.element, value):
            self._error(
                expr.bracket,
                f"Expected {display(obj.element)}, found {display(value)}.",
                notes=self._provenance_notes(expr.value, expr.bracket),
                code=Code.TYPE_MISMATCH,
                help=self._any_cast_help(obj.element, value),
            )

        return value

    def _check_index_type(
        self,
        index: Ty,
        expr: Index | IndexSet,
        index_expr: Expr | None = None,
        *,
        owner: str = "List",
    ) -> None:
        if index is INT or index is ERROR:
            return

        notes = self._provenance_notes(index_expr, expr.bracket) if index_expr is not None else ()
        self._error(
            expr.bracket,
            f"{owner} index must be an integer, found {display(index)}.",
            code=Code.INVALID_LIST,
            notes=notes,
        )

    def visit_conditional_expr(self, expr: Conditional) -> Ty:
        self._infer(expr.condition)
        base = dict(self._narrowings)
        self._apply_refinements(self._refinements(expr.condition, True))
        then_ty = self._infer(expr.then_branch)
        then_state = dict(self._narrowings)
        self._narrowings = dict(base)
        self._apply_refinements(self._refinements(expr.condition, False))
        else_ty = self._infer(expr.else_branch)
        else_state = dict(self._narrowings)
        # Só um dos braços roda: a saída é o merge, nunca o estado do último braço.
        self._narrowings = join_exits(then_state, else_state)
        return union(then_ty, else_ty)

    def visit_logical_expr(self, expr: Logical) -> Ty:
        left = self._infer(expr.left)
        after_left = dict(self._narrowings)
        operator = expr.operator.type

        # `and`/`or` checam o direito com o refino do esquerdo; `??` não tem condição
        # booleana, então o direito parte do estado depois do esquerdo.
        if operator is TokenType.QUESTION_QUESTION:
            skip: RefinementState | None = after_left
            right_start: RefinementState | None = after_left
        elif operator is TokenType.AND:
            skip = self._refine_state(after_left, expr.left, False)
            right_start = self._refine_state(after_left, expr.left, True)
        else:
            skip = self._refine_state(after_left, expr.left, True)
            right_start = self._refine_state(after_left, expr.left, False)

        self._narrowings = dict(right_start if right_start is not None else after_left)
        if operator is TokenType.QUESTION_QUESTION and left is not ANY and is_nilable(left):
            expected = non_nil(left)
            if isinstance(expr.right, ListLiteral) and self._expected_element(expected) is not None:
                right = self._check(expr.right, expected, expr.operator)
            else:
                right = self._infer(expr.right)
        else:
            right = self._infer(expr.right)
        right_state = dict(self._narrowings)

        # O direito pode não rodar (`and`/`or` em curto-circuito, `??` com valor):
        # a saída é o merge dos dois caminhos (ADR-0141).
        exits = [
            state
            for state in (skip, right_state if right_start is not None else None)
            if state is not None
        ]
        self._narrowings = join_exits(*exits) if exits else {}

        if operator is TokenType.QUESTION_QUESTION:
            if left is ANY:
                return ANY
            if not is_nilable(left):
                return left
            fallback = non_nil(left)
            # O resultado é `fallback` ou `right`; quando um é atribuível ao outro,
            # o tipo comum evita uma união de não-escalares que o backend não
            # representa (`I? ?? C` → `I`, ADR-0146/#221). `_assignable(expected,
            # actual)` = actual cabe em expected, então o lado que recebe é o mais
            # largo.
            if self._assignable(fallback, right):
                return fallback
            if self._assignable(right, fallback):
                return right
            return union(fallback, right)
        if operator is TokenType.OR:
            return union(truthy(left), right)

        return union(falsy(left), right)

    def visit_range_expr(self, expr: Range) -> Ty:
        start = self._infer(expr.start)
        end = self._infer(expr.end)

        for bound in (start, end):
            if bound is INT:
                continue
            if bound is ANY:
                return RANGE

            self._error(expr.operator, "Range bounds must be integers.", code=Code.INVALID_OPERANDS)
            return ERROR

        return RANGE

    def visit_set_expr(self, expr: Set) -> Ty:
        self._mark_heap_effect()
        obj = self._infer(expr.object)

        if obj is ANY:
            self._infer(expr.value)
            self._error(
                expr.name,
                "Can't assign a field on `Any`; cast the receiver with `as` first.",
                code=Code.ANY_ACCESS,
                notes=self._narrowing_notes(expr.object),
            )
            return ERROR

        if isinstance(obj, InterfaceTy):
            self._infer(expr.value)
            self._error(
                expr.name, f"Interface '{obj.name}' has no fields.", code=Code.UNDEFINED_NAME
            )
            return ANY

        if not isinstance(obj, ClassTy):
            self._infer(expr.value)
            self._error(expr.name, "Only instances have fields.", code=Code.TYPE_MISMATCH)
            return ANY

        field_info = self._find_field(obj.name, expr.name.lexeme)
        if field_info is None:
            self._infer(expr.value)
            self._error(
                expr.name,
                f"Undefined field '{expr.name.lexeme}'.",
                code=Code.UNDEFINED_NAME,
            )
            return ANY

        value = self._check(
            expr.value,
            self._substitute(field_info.ty, self._class_bindings(obj)),
            expr.name,
            probe_site=SITE_FIELD_WRITE,
        )

        path = self._refinement_path(expr.object)
        if path is not None:
            self._invalidate_shape(
                (path[0], path[1], path[2] + (("field", expr.name.lexeme),)),
                token=expr.name,
            )
        else:
            self._invalidate_members(reason="write", token=expr.name)

        is_initializer_this = self._in_initializer and isinstance(expr.object, This)
        if not field_info.mutable and not is_initializer_this:
            self._error(
                expr.name,
                f"Can't assign to immutable field '{expr.name.lexeme}'.",
                code=Code.INVALID_CHECKER_DECLARATION,
            )

        return value

    def visit_super_expr(self, expr: Super) -> Ty:
        if self._current_class is None or self._current_class.superclass is None:
            return ERROR

        method = self._find_method(self._current_class.superclass, expr.method.lexeme)
        if method is None:
            self._error(
                expr.method,
                f"Undefined property '{expr.method.lexeme}'.",
                code=Code.UNDEFINED_NAME,
            )
            return ERROR

        return method

    def _this_type(self) -> Ty:
        """Tipo de `this` no corpo corrente (classe, interface ou erro fora de corpo)."""
        if self._current_interface is not None:
            return InterfaceTy(self._current_interface.name)
        if self._current_class is None:
            return ERROR

        return ClassTy(self._current_class.name, self._current_class.type_params)

    def visit_this_expr(self, expr: This) -> Ty:
        return self._this_type()

    def visit_unary_expr(self, expr: Unary) -> Ty:
        right = self._infer(expr.right)

        if expr.operator.type is TokenType.NOT:
            return BOOL
        if expr.operator.type is TokenType.TILDE:
            if right is ANY:
                return ANY
            if right is INT:
                return INT
            self._error(
                expr.operator,
                "Operand must be an integer.",
                lowerable=True,
                code=Code.INVALID_OPERANDS,
            )
            return ERROR
        if right is ANY:
            return ANY
        if isinstance(right, TyVar):
            if "Num" in right.bounds:
                return right
            if right.bounds:
                self._error(
                    expr.operator,
                    f"Type parameter '{right.name}' needs a 'Num' constraint.",
                    code=Code.INVALID_OPERANDS,
                )
                return ERROR
            self._error(
                expr.operator,
                "Operand must be a number.",
                code=Code.INVALID_OPERANDS,
                lowerable=True,
            )
            return ERROR
        if right is INT or right is FLOAT:
            return right

        self._error(
            expr.operator, "Operand must be a number.", lowerable=True, code=Code.INVALID_OPERANDS
        )
        return ERROR

    def visit_error_expr(self, expr: ErrorExpr) -> Ty:
        return ERROR

    def visit_variable_expr(self, expr: Variable) -> Ty:
        if expr.name.lexeme in self._interfaces:
            self._error(
                expr.name,
                f"Interface '{expr.name.lexeme}' is a type, not a value.",
                code=Code.UNDEFINED_NAME,
            )
            return ERROR
        found = self._find_decl(expr.name.lexeme)
        if found is not None:
            key = (found[0], expr.name.lexeme, ())
            value = self._narrowings.get(key)
            if isinstance(value, CastViewTy) and value.stale:
                self._error(
                    expr.name,
                    f"The cast from `Any` to {display(value.base)} is stale after a mutation; "
                    "cast again with `as` before using it.",
                    code=Code.ANY_ACCESS,
                )
                return ERROR
            current = self._lookup(expr.name)
            if isinstance(value, CastViewTy):
                # Um cast novo (não-stale) já validou a promessa; só aliases sem
                # CastViewTy próprio (ex.: opcional/união) consultam o grafo de views.
                return current
            stale_alias = self._stale_alias_view(key, current)
            if stale_alias is not None:
                self._error(
                    expr.name,
                    f"The cast from `Any` to {display(stale_alias.base)} is stale after a mutation; "
                    "cast again with `as` before using it.",
                    code=Code.ANY_ACCESS,
                )
                return ERROR
            return current
        return self._lookup(expr.name)

    def _is_promise_type(self, ty: Ty) -> bool:
        """Tipo que ainda promete um container concreto (não `Any`/`List[Any]`)."""
        if ty is ANY or ty is ERROR or ty is NIL:
            return False
        if self._is_tracked_container(ty):
            return True
        if isinstance(ty, UnionTy):
            return any(self._is_promise_type(member) for member in ty.members)
        return False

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


def _ast_children(node: object) -> list[object]:
    """Filhos diretos de um nó de AST, ignorando tokens/tipos."""
    if isinstance(node, (Token, Ty, type)) or not is_dataclass(node):
        return []
    found: list[object] = []
    for value in vars(node).values():
        if isinstance(value, (list, tuple)):
            for item in value:
                if is_dataclass(item) and not isinstance(item, (Token, Ty, type)):
                    found.append(item)
        elif is_dataclass(value) and not isinstance(value, (Token, Ty, type)):
            found.append(value)
    return found


def _expr_maybe_any(expr: Expr, maybe_any: set[str]) -> bool:
    """Heurística sintática: a expressão pode produzir um valor `Any`?"""
    if isinstance(expr, Variable):
        return expr.name.lexeme in maybe_any
    if isinstance(expr, Grouping):
        return _expr_maybe_any(expr.expression, maybe_any)
    if isinstance(expr, Conditional):
        return _expr_maybe_any(expr.then_branch, maybe_any) or _expr_maybe_any(
            expr.else_branch, maybe_any
        )
    if isinstance(expr, Logical):
        return _expr_maybe_any(expr.left, maybe_any) or _expr_maybe_any(expr.right, maybe_any)
    if isinstance(expr, Match):
        return any(_expr_maybe_any(arm.body, maybe_any) for arm in expr.arms)
    if isinstance(expr, As):
        return expr.target_type is ANY
    if isinstance(expr, Assign):
        return _expr_maybe_any(expr.value, maybe_any)
    return False


def _ast_nodes(root: object) -> list[object]:
    """Todos os nós de AST sob `root` (iterativo, ordem determinística)."""
    result: list[object] = []
    stack: list[object] = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, (Token, Ty)):
            continue
        if not (is_dataclass(node) and not isinstance(node, type)):
            if isinstance(node, (list, tuple)):
                stack.extend(reversed(node))
            continue
        result.append(node)
        children = _ast_children(node)
        stack.extend(reversed(children))
    return result


def _short_name(name: str) -> str:
    """Logical name of a loader-mangled declaration (ADR-0073): `mod$Name` -> `Name`."""
    return name.rsplit("$", 1)[-1]


def _short_token(token: Token) -> Token:
    """Copy of a rewritten token with the logical lexeme, for stable carets."""
    short = _short_name(token.lexeme)
    return token if short == token.lexeme else replace(token, lexeme=short)
