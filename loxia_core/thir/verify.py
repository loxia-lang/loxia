# SPDX-License-Identifier: MIT OR Apache-2.0
"""Verificador do contrato THIR (CHK-HRD.4/#531).

O lowering confia no THIR publicado pelo checker: tipos pertencem ao nó, bindings
chegam resolvidos e as tabelas de declarações/instanciações são a única fonte de
identidade. Este módulo transforma essa confiança em prova em tempo de teste/debug:
`verify_thir(module)` percorre a árvore, as tabelas e os tipos e reporta problemas
internos com código, nó/campo e mensagem.

O passe **não** roda no caminho de produção (`checker`/`lowering`/`avaliador`): quem
chama é o teste (`tests/test_thir_verify.py`), nunca o motor.
Problemas são diagnóstico interno (`ThirProblem`), não erro de tipo do usuário.

Invariantes verificados:

- `schema_version` do módulo;
- tabela de `Decl`: ids únicos/sequenciais e todo `DeclId`/`FnId` referenciado
  (declarações, `Ref`, capturas, parâmetros, campos, handlers, padrões, `entry`,
  funções) existe e tem o `DeclKind` esperado; ids de função não repetem;
- capturas: ordem canônica por nome, sem duplicata, declaração existente com mesmo
  nome e `cell=True`, todo `Ref` `CAPTURE` está nas capturas da função dona e a cadeia
  de unidades intermediárias também carrega a captura;
- `Ref`: `LOCAL`/`GLOBAL` apontam para uma declaração do escopo corrente (bloco/função
  ou módulo), e `TFunction.id` de função nomeada casa com o `Decl` de mesmo nome;
- tipos: nenhum tipo interno do checker (`LiteralSetTy`/`CastViewTy`), nenhum
  `<error>`, nenhum primitivo desconhecido;
- slots de declaração/anotação (`Decl.ty`, `TParam.ty`, `TField.ty`,
  `TFunction.ret_ty`, `TEnumVariant.payload`, `TIs.test_type`, `TAs.target_type`,
  aliases) são fechados (sem `TyVar`);
- escopo de `TyVar`: só é legal onde um parâmetro genérico o liga — corpo de
  `TFunction` genérica (incluindo método de classe genérica), lambda genérica
  (`TLambda` cujo tipo é `GenericFnTy`) ou a assinatura do próprio `GenericFnTy`;
  declarações/anotações e payloads de enum são sempre fechados. O THIR guarda
  `type_params` por nome, então o escopo do corpo é conferido por nome; a tabela
  global de instâncias confere a testemunha `TyVar` estruturalmente (id/bounds) contra
  as testemunhas vistas no módulo;
- instanciações: todo `TInstance` de chamada está em `module.instances`; a tabela não
  tem duplicatas e está na ordem canônica; em contexto concreto os argumentos são
  ground; na tabela global um `TyVar` só é aceito se casar com uma testemunha ligada
  por declaração genérica do módulo e a instância for referenciada por uma `TCall`;
- `TModule.instances`/`type_aliases` e o registro de tipos (`KNOWN_TY_CLASSES`) ficam
  exaustivos: um `Ty` novo só passa quando o verificador o classifica; campos `Ty`
  obrigatórios não aceitam `None` e formas malformadas viram `ThirProblem` (sem
  traceback).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields, is_dataclass
from dataclasses import field as dataclass_field
from enum import Enum

from loxia_core.diagnostics.diagnostic import Span
from loxia_core.frontend.ty import (
    PRIMITIVES,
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
    Prim,
    TupleTy,
    Ty,
    TyVar,
    UnionTy,
    display,
)
from loxia_core.thir import model as thir_model

Decl = thir_model.Decl
DeclId = thir_model.DeclId
DeclKind = thir_model.DeclKind
FnId = thir_model.FnId
Ref = thir_model.Ref
Storage = thir_model.Storage
TModule = thir_model.TModule
TInstance = thir_model.TInstance

# Registro de variantes de `Ty` que o verificador conhece. `tests/test_thir_verify.py`
# confronta este conjunto com todas as subclasses concretas de `Ty` em `frontend/ty.py`:
# um tipo novo não pode ser ignorado em silêncio.
INTERNAL_TY_CLASSES = frozenset({LiteralSetTy, CastViewTy})
COMPOSITE_TY_CLASSES = frozenset({ListTy, MapTy, TupleTy, ClassTy, EnumTy, UnionTy, FnTy})
LEAF_TY_CLASSES = frozenset(
    {
        Prim,
        TyVar,
        GenericFnTy,
        EnumObjectTy,
        ClassObjectTy,
        InterfaceTy,
        NativeModuleTy,
        NativeFnTy,
        *INTERNAL_TY_CLASSES,
    }
)
KNOWN_TY_CLASSES = COMPOSITE_TY_CLASSES | LEAF_TY_CLASSES


@dataclass(frozen=True)
class ThirProblem:
    """Violação do contrato THIR, com contexto para depuração interna."""

    code: str
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.code} at {self.where}: {self.message}"


class ThirVerificationError(Exception):
    """O THIR não satisfaz o contrato; `problems` traz todos os achados."""

    def __init__(self, problems: Sequence[ThirProblem]) -> None:
        self.problems = tuple(problems)
        rendered = "\n".join(f"  {problem}" for problem in self.problems)
        super().__init__(
            f"THIR verification failed with {len(self.problems)} problem(s):\n{rendered}"
        )


def _ty_children(ty: Ty) -> tuple[tuple[str, Ty], ...] | None:
    """Filhos diretos de um `Ty` composto; `None` para uma variante desconhecida."""
    if isinstance(ty, ListTy):
        return (("element", ty.element),)
    if isinstance(ty, MapTy):
        return (("key", ty.key), ("value", ty.value))
    if isinstance(ty, TupleTy):
        return tuple((f"items[{index}]", item) for index, item in enumerate(ty.items))
    if isinstance(ty, ClassTy):
        return tuple((f"args[{index}]", arg) for index, arg in enumerate(ty.args))
    if isinstance(ty, EnumTy):
        return tuple((f"args[{index}]", arg) for index, arg in enumerate(ty.args))
    if isinstance(ty, UnionTy):
        return tuple((f"members[{index}]", member) for index, member in enumerate(ty.members))
    if isinstance(ty, FnTy):
        children = [(f"params[{index}]", param) for index, param in enumerate(ty.params)]
        children.append(("ret", ty.ret))
        return tuple(children)
    if isinstance(ty, tuple(LEAF_TY_CLASSES)):
        return ()
    return None


def _contains_generic_fn(ty: Ty) -> bool:
    if isinstance(ty, GenericFnTy):
        return True
    if isinstance(ty, (LiteralSetTy, CastViewTy)):
        return _contains_generic_fn(ty.base)
    children = _ty_children(ty)
    if children is None:
        return False
    return any(_contains_generic_fn(child) for _, child in children)


def _safe_display(ty: object) -> str:
    """Formata um tipo possivelmente malformado sem deixar o verificador explodir."""
    if isinstance(ty, Ty):
        try:
            return display(ty)
        except TypeError:
            return type(ty).__name__
    return repr(ty)


def _contains_type_var(ty: Ty) -> bool:
    if isinstance(ty, TyVar):
        return True
    if isinstance(ty, (LiteralSetTy, CastViewTy)):
        return _contains_type_var(ty.base)
    if isinstance(ty, GenericFnTy):
        return any(
            isinstance(param, TyVar) or _contains_type_var(param) for param in ty.type_params
        ) or _contains_type_var(ty.fn)
    children = _ty_children(ty)
    if children is None:
        return False
    return any(_contains_type_var(child) for _, child in children)


def collect_problems(module: TModule) -> tuple[ThirProblem, ...]:
    """Todos os problemas do contrato THIR (vazio significa módulo válido)."""
    return _Verifier(module).run()


def verify_thir(module: TModule) -> None:
    """Levanta `ThirVerificationError` se o módulo viola o contrato THIR."""
    problems = collect_problems(module)
    if problems:
        raise ThirVerificationError(problems)


@dataclass
class _Verifier:
    module: TModule
    problems: list[ThirProblem] = dataclass_field(default_factory=list)
    decls: dict[DeclId, Decl] = dataclass_field(default_factory=dict)
    witnesses: set[TyVar] = dataclass_field(default_factory=set)
    function_ids: set[FnId] = dataclass_field(default_factory=set)
    top_level_functions: set[FnId] = dataclass_field(default_factory=set)
    captured_decls: set[DeclId] = dataclass_field(default_factory=set)
    module_decls: set[DeclId] = dataclass_field(default_factory=set)
    top_level_locals: set[DeclId] = dataclass_field(default_factory=set)
    function_locals: dict[FnId, frozenset[DeclId]] = dataclass_field(default_factory=dict)
    generic_local_functions: set[DeclId] = dataclass_field(default_factory=set)
    functions: dict[FnId, thir_model.TFunction] = dataclass_field(default_factory=dict)
    function_parents: dict[FnId, FnId | None] = dataclass_field(default_factory=dict)
    function_where: dict[FnId, str] = dataclass_field(default_factory=dict)
    instances: frozenset[TInstance] = dataclass_field(default_factory=frozenset)
    call_instances: set[TInstance] = dataclass_field(default_factory=set)

    def run(self) -> tuple[ThirProblem, ...]:
        try:
            raw_instances = self.module.instances
            if isinstance(raw_instances, tuple):
                self.instances = frozenset(
                    item for item in raw_instances if isinstance(item, TInstance)
                )
            else:
                self._add(
                    "malformed-module",
                    "module.instances",
                    f"module.instances must be a tuple, got {type(raw_instances).__name__}",
                )
                self.instances = frozenset()
            self._check_module_shape()
            self._check_header()
            self._build_decl_table()
            self._collect_module_scope()
            for decl in self.decls.values():
                # `Decl.ty` de binding de padrão pode carregar o `TyVar` da função
                # genérica que o contém; ele é conferido no escopo, na travessia.
                if decl.ty is not None and decl.kind is not DeclKind.PATTERN:
                    self._check_closed(decl.ty, f"decls[{decl.id}].ty")
            aliases = self.module.type_aliases
            if isinstance(aliases, tuple):
                for index, alias in enumerate(aliases):
                    if not (
                        isinstance(alias, tuple)
                        and len(alias) == 2
                        and isinstance(alias[0], str)
                        and bool(alias[0])
                    ):
                        self._add(
                            "malformed-type-alias",
                            f"module.type_aliases[{index}]",
                            f"type alias must be (non-empty name, Ty); got {alias!r}",
                        )
                        continue
                    name, target = alias
                    self._check_closed(target, f"module.type_aliases[{name!r}]")
            else:
                self._add(
                    "malformed-module",
                    "module.type_aliases",
                    f"module.type_aliases must be a tuple, got {type(aliases).__name__}",
                )
            statements = self.module.statements
            if isinstance(statements, tuple):
                for index, statement in enumerate(statements):
                    if not isinstance(statement, thir_model.TStmt):
                        self._add(
                            "invalid-node",
                            f"statements[{index}]",
                            f"expected TStmt, got {type(statement).__name__}",
                        )
                        continue
                    if isinstance(statement, thir_model.TFnDecl) and isinstance(
                        statement.fn, thir_model.TFunction
                    ):
                        self.top_level_functions.add(statement.fn.id)
                    self._visit_stmt(statement, {}, None, f"statements[{index}]")
            else:
                self._add(
                    "malformed-module",
                    "module.statements",
                    f"module.statements must be a tuple, got {type(statements).__name__}",
                )
            self._check_instances_table()
            self._check_function_decls()
            self._check_entry()
            self._check_captured_cells()
            self._check_capture_chains()
        except Exception as error:
            # O verificador precisa ser total sobre THIR malformado: uma forma que
            # escape das checagens pontuais vira problema interno, nunca traceback.
            self._add(
                "malformed",
                "module",
                f"verifier could not traverse THIR: {type(error).__name__}: {error}",
            )
        return tuple(self.problems)

    # --- módulo e tabelas -----------------------------------------------------

    def _add(self, code: str, where: str, message: str) -> None:
        self.problems.append(ThirProblem(code=code, where=where, message=message))

    def _check_module_shape(self) -> None:
        if not isinstance(self.module.source_path, str) or not self.module.source_path:
            self._add(
                "malformed-module",
                "module.source_path",
                f"module.source_path must be a non-empty string, got {self.module.source_path!r}",
            )
        if not isinstance(self.module.decls, tuple):
            self._add(
                "malformed-module",
                "module.decls",
                f"module.decls must be a tuple, got {type(self.module.decls).__name__}",
            )

    def _check_header(self) -> None:
        if self.module.schema_version != thir_model.THIR_SCHEMA_VERSION:
            self._add(
                "schema-version",
                "module.schema_version",
                f"THIR schema_version {self.module.schema_version} "
                f"!= {thir_model.THIR_SCHEMA_VERSION}",
            )

    def _build_decl_table(self) -> None:
        ids: list[DeclId] = []
        decls = self.module.decls if isinstance(self.module.decls, tuple) else ()
        for index, decl in enumerate(decls):
            if not isinstance(decl, Decl):
                self._add(
                    "invalid-decl",
                    f"decls[{index}]",
                    f"expected Decl, got {type(decl).__name__}",
                )
                continue
            if not isinstance(decl.id, int) or isinstance(decl.id, bool):
                self._add(
                    "invalid-decl",
                    f"decls[{index}]",
                    f"Decl id must be an int, got {decl.id!r}",
                )
                continue
            if not isinstance(decl.kind, DeclKind):
                self._add(
                    "invalid-decl-kind",
                    f"decls[{index}]",
                    f"Decl '{decl.name}' has invalid kind {decl.kind!r}",
                )
            ids.append(decl.id)
            if decl.id in self.decls:
                self._add(
                    "decl-duplicate",
                    f"decls[{index}]",
                    f"Decl '{decl.name}' reuses DeclId {decl.id}",
                )
            self.decls[decl.id] = decl
        if len(set(ids)) != len(ids):
            # O erro específico já foi emitido; a sequência abaixo só vale para ids únicos.
            return
        expected = list(range(1, len(ids) + 1))
        if sorted(ids) != expected:
            self._add(
                "decl-sequence",
                "module.decls",
                f"DeclIds must be 1..{len(ids)}; got {sorted(ids)}",
            )

    # --- escopo de declarações para validar o `Storage` de `Ref` ----------------

    def _collect_module_scope(self) -> None:
        module_decls: set[DeclId] = set()
        local_decls: set[DeclId] = set()
        for statement in self.module.statements:
            self._collect_statement_decls(statement, module_decls, local_decls, top=True)
        self.module_decls = module_decls
        self.top_level_locals = local_decls

    def _collect_statement_decls(
        self,
        statement: thir_model.TStmt,
        module_decls: set[DeclId],
        local_decls: set[DeclId],
        *,
        top: bool,
    ) -> None:
        if top and isinstance(statement, thir_model.TVarStmt):
            module_decls.add(statement.decl)
            self._collect_expression_decls(statement.initializer, local_decls)
            return
        if top and isinstance(statement, thir_model.TDestructureStmt):
            self._collect_destructure_decls(statement.pattern, module_decls)
            self._collect_expression_decls(statement.initializer, local_decls)
            return
        if top and isinstance(statement, thir_model.TFnDecl):
            module_decls.add(statement.fn.id)
            for param in statement.fn.params:
                if param.default is not None:
                    self._collect_expression_decls(param.default, local_decls)
            return
        if top and isinstance(statement, thir_model.TClassDecl):
            module_decls.add(statement.klass.decl)
            return
        if top and isinstance(statement, thir_model.TInterfaceDecl):
            module_decls.add(statement.interface.decl)
            return
        if top and isinstance(statement, thir_model.TEnumDecl):
            module_decls.add(statement.enum.decl)
            return
        self._collect_local_statement_decls(statement, local_decls)

    def _collect_local_statement_decls(
        self,
        statement: thir_model.TStmt,
        local_decls: set[DeclId],
    ) -> None:
        if isinstance(statement, thir_model.TVarStmt):
            local_decls.add(statement.decl)
            self._collect_expression_decls(statement.initializer, local_decls)
            return
        if isinstance(statement, thir_model.TDestructureStmt):
            self._collect_destructure_decls(statement.pattern, local_decls)
            self._collect_expression_decls(statement.initializer, local_decls)
            return
        if isinstance(statement, thir_model.TForIn):
            local_decls.add(statement.decl)
            self._collect_expression_decls(statement.iterable, local_decls)
            self._collect_local_statement_decls(statement.body, local_decls)
            return
        if isinstance(statement, thir_model.TBlock):
            for child in statement.body:
                self._collect_local_statement_decls(child, local_decls)
            return
        if isinstance(statement, thir_model.TIf):
            self._collect_expression_decls(statement.condition, local_decls)
            self._collect_local_statement_decls(statement.then_branch, local_decls)
            if statement.else_branch is not None:
                self._collect_local_statement_decls(statement.else_branch, local_decls)
            return
        if isinstance(statement, thir_model.TWhile):
            self._collect_expression_decls(statement.condition, local_decls)
            self._collect_local_statement_decls(statement.body, local_decls)
            return
        if isinstance(statement, thir_model.TFnDecl):
            local_decls.add(statement.fn.id)
            if statement.fn.type_params:
                self.generic_local_functions.add(statement.fn.id)
            for param in statement.fn.params:
                if param.default is not None:
                    self._collect_expression_decls(param.default, local_decls)
            return
        if isinstance(statement, thir_model.TClassDecl):
            local_decls.add(statement.klass.decl)
            return
        if isinstance(statement, thir_model.TInterfaceDecl):
            local_decls.add(statement.interface.decl)
            return
        if isinstance(statement, thir_model.TEnumDecl):
            local_decls.add(statement.enum.decl)
            return
        if isinstance(statement, thir_model.TTry):
            for child in statement.body:
                self._collect_local_statement_decls(child, local_decls)
            for handler in statement.handlers:
                local_decls.add(handler.decl)
                for child in handler.body:
                    self._collect_local_statement_decls(child, local_decls)
            if statement.finally_body is not None:
                for child in statement.finally_body:
                    self._collect_local_statement_decls(child, local_decls)
            return
        if isinstance(statement, thir_model.TReturn):
            if statement.value is not None:
                self._collect_expression_decls(statement.value, local_decls)
            return
        if isinstance(statement, thir_model.TRaise):
            if statement.value is not None:
                self._collect_expression_decls(statement.value, local_decls)
            return
        if isinstance(statement, thir_model.TExprStmt):
            self._collect_expression_decls(statement.expression, local_decls)
            return

    def _collect_destructure_decls(
        self,
        pattern: thir_model.TDestructurePattern,
        out: set[DeclId],
    ) -> None:
        if isinstance(pattern, thir_model.TNamePattern):
            out.add(pattern.decl)
            return
        if isinstance(pattern, thir_model.TTuplePattern):
            for element in pattern.elements:
                self._collect_destructure_decls(element, out)

    def _collect_pattern_decls(
        self,
        pattern: thir_model.TPattern,
        out: set[DeclId],
    ) -> None:
        if isinstance(pattern, thir_model.TVariantPattern):
            out.update(pattern.bindings)

    def _collect_expression_decls(self, value: object, out: set[DeclId]) -> None:
        if value is None or isinstance(value, (str, bool, int, float)):
            return
        if isinstance(value, thir_model.TLambda):
            return
        if isinstance(value, thir_model.TMatch):
            self._collect_expression_decls(value.scrutinee, out)
            for arm in value.arms:
                self._collect_pattern_decls(arm.pattern, out)
                self._collect_expression_decls(arm.body, out)
            return
        if isinstance(value, thir_model.TPattern):
            self._collect_pattern_decls(value, out)
            return
        if isinstance(value, (tuple, list)):
            for child in value:
                self._collect_expression_decls(child, out)
            return
        if is_dataclass(value) and not isinstance(value, type):
            for item in fields(value):
                if item.name in ("ty", "storage_ty", "span"):
                    continue
                self._collect_expression_decls(getattr(value, item.name), out)

    def _collect_function_locals(self, fn: thir_model.TFunction) -> set[DeclId]:
        local_decls: set[DeclId] = set()
        if fn.this_decl is not None:
            local_decls.add(fn.this_decl)
        params = fn.params if isinstance(fn.params, tuple) else ()
        for param in params:
            if isinstance(param, thir_model.TParam):
                local_decls.add(param.decl)
        body = fn.body if isinstance(fn.body, tuple) else ()
        for statement in body:
            if isinstance(statement, thir_model.TStmt):
                self._collect_local_statement_decls(statement, local_decls)
        return local_decls

    def _check_type_params(self, type_params: object, where: str) -> tuple[str, ...]:
        if not isinstance(type_params, tuple) or not all(
            isinstance(name, str) and bool(name) for name in type_params
        ):
            self._add(
                "malformed-type-params",
                where,
                f"type_params must be non-empty strings, got {type_params!r}",
            )
            if not isinstance(type_params, tuple):
                return ()
            return tuple(name for name in type_params if isinstance(name, str) and name)
        if len(set(type_params)) != len(type_params):
            self._add(
                "duplicate-type-param",
                where,
                f"type_params repeats a name: {type_params!r}",
            )
        return type_params

    def _check_decl(
        self,
        decl_id: DeclId,
        expected: DeclKind | tuple[DeclKind, ...] | None,
        where: str,
        label: str,
        *,
        name: str | None = None,
    ) -> Decl | None:
        decl = self.decls.get(decl_id)
        if decl is None:
            self._add("dangling-decl", where, f"{label} references missing DeclId {decl_id}")
            return None
        if expected is not None:
            kinds = (expected,) if isinstance(expected, DeclKind) else expected
            if decl.kind not in kinds:
                expected_text = "/".join(kind.name for kind in kinds)
                actual_text = decl.kind.name if isinstance(decl.kind, DeclKind) else repr(decl.kind)
                self._add(
                    "decl-kind-mismatch",
                    where,
                    f"{label} references DeclId {decl_id} ({decl.name!r}) of kind "
                    f"{actual_text}, expected {expected_text}",
                )
        if name is not None and decl.name != name:
            self._add(
                "decl-name-mismatch",
                where,
                f"{label} name {name!r} does not match DeclId {decl_id} name {decl.name!r}",
            )
        return decl

    def _check_entry(self) -> None:
        entry = self.module.entry
        if entry is None:
            return
        if not isinstance(entry, int) or isinstance(entry, bool):
            self._add(
                "malformed-entry",
                "module.entry",
                f"module.entry must be an int or None, got {entry!r}",
            )
            return
        decl = self._check_decl(
            entry,
            DeclKind.FUNCTION,
            "module.entry",
            "module.entry",
            name="main",
        )
        if decl is not None and entry not in self.top_level_functions:
            self._add(
                "entry-not-function",
                "module.entry",
                f"entry FnId {entry} ({decl.name!r}) has no top-level TFunction",
            )

    def _check_captured_cells(self) -> None:
        for decl in self.decls.values():
            if not isinstance(decl.cell, bool):
                self._add(
                    "invalid-decl",
                    f"decls[{decl.id}]",
                    f"Decl '{decl.name}' has non-bool cell {decl.cell!r}",
                )
                continue
            if decl.cell and decl.id not in self.captured_decls:
                self._add(
                    "cell-not-captured",
                    f"decls[{decl.id}]",
                    f"Decl '{decl.name}' is marked cell but no TFunction captures it",
                )

    def _check_function_decls(self) -> None:
        for decl in self.decls.values():
            if decl.kind not in (DeclKind.FUNCTION, DeclKind.LAMBDA):
                continue
            if decl.id not in self.function_ids:
                kind_text = decl.kind.name if isinstance(decl.kind, DeclKind) else repr(decl.kind)
                self._add(
                    "function-decl-without-body",
                    f"decls[{decl.id}]",
                    f"Decl '{decl.name}' is a {kind_text} but no TFunction has FnId {decl.id}",
                )

    def _check_instances_table(self) -> None:
        raw = self.module.instances if isinstance(self.module.instances, tuple) else ()
        instances: list[TInstance] = []
        for index, item in enumerate(raw):
            if not isinstance(item, TInstance):
                self._add(
                    "invalid-instance",
                    f"module.instances[{index}]",
                    f"expected TInstance, got {type(item).__name__}",
                )
                continue
            if not isinstance(item.type_args, tuple):
                self._add(
                    "invalid-instance",
                    f"module.instances[{index}]",
                    f"TInstance type_args must be a tuple, got {type(item.type_args).__name__}",
                )
                continue
            instances.append(item)
        seen: set[TInstance] = set()
        for index, instance in enumerate(instances):
            where = f"module.instances[{index}]"
            if instance in seen:
                self._add(
                    "duplicate-instance",
                    where,
                    f"TInstance {instance.name!r} repeats in module.instances",
                )
            seen.add(instance)
            if (
                any(_contains_type_var(arg) for arg in instance.type_args)
                and instance not in self.call_instances
            ):
                self._add(
                    "non-ground-instance",
                    where,
                    f"TInstance {instance.name!r} carries a type variable but no TCall "
                    "in the module instantiates it",
                )
            for arg_index, arg in enumerate(instance.type_args):
                arg_where = f"{where}.type_args[{arg_index}]"
                if arg is None:
                    self._add(
                        "missing-type",
                        arg_where,
                        f"TInstance {instance.name!r} has a None type argument",
                    )
                    continue
                self._check_type(
                    arg,
                    {},
                    arg_where,
                    exact=self.witnesses,
                    free_code="non-ground-instance",
                    record=False,
                )
                if _contains_generic_fn(arg):
                    self._add(
                        "non-ground-instance",
                        arg_where,
                        f"TInstance {instance.name!r} carries a generic function type "
                        f"argument {_safe_display(arg)}",
                    )
        keys = [
            (instance.name, tuple(_safe_display(arg) for arg in instance.type_args))
            for instance in instances
        ]
        if keys != sorted(keys):
            self._add(
                "instance-order",
                "module.instances",
                "module.instances is not in canonical (name, type args) order",
            )

    # --- tipos ------------------------------------------------------------------

    def _check_closed(self, ty: Ty | None, where: str) -> None:
        """Tipo de declaração/anotação: sem `TyVar` livre."""
        if ty is None:
            self._add("missing-type", where, "required type field is None")
            return
        self._check_type(
            ty,
            {},
            where,
            free_code="non-closed-type",
            record=False,
        )

    def _check_required_type(
        self,
        ty: Ty | None,
        scope: dict[str, TyVar | None],
        where: str,
        *,
        free_code: str = "free-type-var",
        record: bool = True,
    ) -> None:
        if ty is None:
            self._add("missing-type", where, "required type field is None")
            return
        self._check_type(ty, scope, where, free_code=free_code, record=record)

    def _check_type(
        self,
        ty: Ty | None,
        scope: dict[str, TyVar | None],
        where: str,
        *,
        exact: set[TyVar] | None = None,
        free_code: str = "free-type-var",
        record: bool = True,
    ) -> None:
        if ty is None:
            return
        if isinstance(ty, (LiteralSetTy, CastViewTy)):
            self._add(
                "internal-type",
                where,
                f"internal checker type {type(ty).__name__} leaked into the THIR ({display(ty)})",
            )
            return
        if isinstance(ty, Prim):
            if ty.name == "<error>":
                self._add(
                    "error-type",
                    where,
                    "the checker error type <error> reached the THIR",
                )
            elif ty.name not in PRIMITIVES:
                self._add("unknown-primitive", where, f"unknown primitive type {ty.name!r}")
            return
        if isinstance(ty, TyVar):
            if ty.name in scope:
                if record:
                    self.witnesses.add(ty)
                return
            if exact is not None and ty in exact:
                if record:
                    self.witnesses.add(ty)
                return
            bound = ", ".join(sorted(scope)) if scope else "none"
            if free_code == "non-closed-type":
                message = (
                    f"storage/declaration type is not closed: type variable "
                    f"{display(ty)} (id={ty.id}) is unbound"
                )
            elif free_code == "non-ground-instance":
                message = (
                    f"non-ground type argument: type variable {display(ty)} "
                    f"(id={ty.id}) is not bound by an enclosing generic declaration"
                )
            else:
                message = f"unbound type variable {display(ty)} (id={ty.id}) (bound here: {bound})"
            self._add(free_code, where, message)
            return
        if isinstance(ty, GenericFnTy):
            inner = dict(scope)
            for index, param in enumerate(ty.type_params):
                if isinstance(param, TyVar):
                    inner[param.name] = param
                else:
                    self._add(
                        "invalid-generic-param",
                        f"{where}.type_params[{index}]",
                        f"GenericFnTy type parameter is not a TyVar: {param!r}",
                    )
            if not isinstance(ty.fn, FnTy):
                if ty.fn is None:
                    self._add("missing-type", f"{where}.fn", "required FnTy field is None")
                else:
                    self._add(
                        "invalid-type",
                        f"{where}.fn",
                        f"GenericFnTy.fn must be FnTy, got {type(ty.fn).__name__}",
                    )
            else:
                # Os TyVars da assinatura são ligados pelo próprio `GenericFnTy`: não
                # viram testemunhas de declaração genérica e não podem ser `TyVar` livres.
                self._check_type(
                    ty.fn,
                    inner,
                    f"{where}.fn",
                    exact=exact,
                    free_code=free_code,
                    record=False,
                )
            return
        children = _ty_children(ty)
        if children is None:
            self._add(
                "unknown-type",
                where,
                f"unsupported Ty variant {type(ty).__name__}: {ty!r}",
            )
            return
        for name, child in children:
            if child is None:
                self._add(
                    "missing-type",
                    f"{where}.{name}",
                    "required type field is None",
                )
                continue
            self._check_type(
                child,
                scope,
                f"{where}.{name}",
                exact=exact,
                free_code=free_code,
                record=record,
            )

    # --- travessia --------------------------------------------------------------

    def _visit_value(
        self,
        value: object,
        scope: dict[str, TyVar | None],
        fn: thir_model.TFunction | None,
        where: str,
    ) -> None:
        if value is None or isinstance(value, (str, bool, int, float)):
            return
        if isinstance(value, Ty):
            self._check_type(value, scope, where, record=True)
            return
        if isinstance(value, thir_model.TExpr):
            self._visit_expr(value, scope, fn, where)
            return
        if isinstance(value, thir_model.TStmt):
            self._visit_stmt(value, scope, fn, where)
            return
        if isinstance(value, thir_model.TFunction):
            self._visit_function(value, scope, fn, where)
            return
        if isinstance(value, thir_model.TClass):
            self._visit_class(value, scope, fn, where)
            return
        if isinstance(value, thir_model.TInterface):
            self._visit_interface(value, scope, fn, where)
            return
        if isinstance(value, thir_model.TEnum):
            self._visit_enum(value, where)
            return
        if isinstance(value, thir_model.TPattern):
            self._visit_pattern(value, scope, where)
            return
        if isinstance(value, thir_model.TDestructurePattern):
            self._visit_destructure_pattern(value, scope, where)
            return
        if isinstance(value, thir_model.THandler):
            self._visit_handler(value, scope, fn, where)
            return
        if isinstance(value, Ref):
            self._check_ref(value, fn, where)
            return
        if isinstance(value, TInstance):
            self._visit_call_instance(value, scope, where)
            return
        if isinstance(value, (Span, Enum)):
            return
        if isinstance(value, (tuple, list)):
            for index, item in enumerate(value):
                self._visit_value(item, scope, fn, f"{where}[{index}]")
            return
        if is_dataclass(value) and not isinstance(value, type):
            for item in fields(value):
                self._visit_value(
                    getattr(value, item.name),
                    scope,
                    fn,
                    f"{where}.{item.name}",
                )

    def _check_ref(
        self,
        ref: Ref,
        fn: thir_model.TFunction | None,
        where: str,
    ) -> None:
        if not isinstance(ref.storage, Storage):
            self._add(
                "invalid-storage",
                where,
                f"Ref {ref.name!r} has invalid storage {ref.storage!r}",
            )
            return
        if not isinstance(ref.name, str):
            self._add("invalid-ref", where, f"Ref name must be a string, got {ref.name!r}")
            return
        if ref.decl is not None and (not isinstance(ref.decl, int) or isinstance(ref.decl, bool)):
            self._add(
                "invalid-ref",
                where,
                f"Ref {ref.name!r} has invalid DeclId {ref.decl!r}",
            )
            return
        if ref.storage in (Storage.BUILTIN, Storage.UNRESOLVED):
            if ref.decl is not None:
                self._add(
                    "ref-decl-not-none",
                    where,
                    f"Ref {ref.name!r} with storage {ref.storage.name} carries DeclId {ref.decl}",
                )
            return
        if ref.decl is None:
            self._add(
                "ref-decl-missing",
                where,
                f"Ref {ref.name!r} with storage {ref.storage.name} has no DeclId",
            )
            return
        decl = self.decls.get(ref.decl)
        if decl is None:
            self._add(
                "dangling-decl",
                where,
                f"Ref {ref.name!r} ({ref.storage.name}) points to missing DeclId {ref.decl}",
            )
            return
        if decl.name != ref.name:
            self._add(
                "ref-name-mismatch",
                where,
                f"Ref {ref.name!r} ({ref.storage.name}) points to DeclId "
                f"{ref.decl} named {decl.name!r}",
            )
        if (
            ref.storage is Storage.GLOBAL
            and ref.decl not in self.module_decls
            and ref.decl not in self.generic_local_functions
        ):
            self._add(
                "ref-storage-mismatch",
                where,
                f"GLOBAL ref {ref.name!r} points to DeclId {ref.decl}, which is not a "
                "module-level declaration",
            )
        if ref.storage is Storage.LOCAL:
            locals = (
                self.function_locals.get(fn.id, frozenset())
                if fn is not None
                else self.top_level_locals
            )
            if ref.decl not in locals:
                self._add(
                    "ref-storage-mismatch",
                    where,
                    f"LOCAL ref {ref.name!r} points to DeclId {ref.decl}, which is not "
                    "declared in the current scope",
                )
        if ref.storage is not Storage.CAPTURE:
            return
        if fn is None:
            self._add(
                "capture-outside-function",
                where,
                f"CAPTURE ref {ref.name!r} (DeclId {ref.decl}) is outside any TFunction",
            )
            return
        if not any(capture.decl == ref.decl for capture in fn.captures):
            self._add(
                "capture-not-in-function",
                where,
                f"CAPTURE ref {ref.name!r} (DeclId {ref.decl}) is not in the captures "
                f"of function {_fn_label(fn)}",
            )
        if not decl.cell:
            self._add(
                "capture-decl-not-cell",
                where,
                f"CAPTURE ref {ref.name!r} points to DeclId {ref.decl} whose Decl.cell is false",
            )

    def _visit_function(
        self,
        fn: object,
        outer_scope: dict[str, TyVar | None],
        outer_fn: thir_model.TFunction | None,
        where: str,
    ) -> None:
        if not isinstance(fn, thir_model.TFunction):
            self._add(
                "invalid-function",
                where,
                f"expected TFunction, got {type(fn).__name__}",
            )
            return
        if not isinstance(fn.id, int) or isinstance(fn.id, bool):
            self._add(
                "invalid-function",
                where,
                f"TFunction id must be an int, got {fn.id!r}",
            )
            return
        if fn.name is not None and not isinstance(fn.name, str):
            self._add(
                "invalid-function",
                where,
                f"TFunction name must be a string or None, got {fn.name!r}",
            )
            return
        label = _fn_label(fn)
        self.functions[fn.id] = fn
        self.function_parents[fn.id] = (
            outer_fn.id if isinstance(outer_fn, thir_model.TFunction) else None
        )
        self.function_where[fn.id] = where
        if fn.id in self.function_ids:
            self._add(
                "duplicate-function",
                where,
                f"TFunction {label} reuses FnId {fn.id}",
            )
        self.function_ids.add(fn.id)
        decl = self._check_decl(
            fn.id,
            (DeclKind.FUNCTION, DeclKind.LAMBDA),
            f"{where}.id",
            f"TFunction {label}",
            name=fn.name,
        )
        if decl is not None and ((fn.name is None) != (decl.kind is DeclKind.LAMBDA)):
            self._add(
                "decl-kind-mismatch",
                f"{where}.id",
                f"TFunction {label} has DeclKind {decl.kind.name} for name {fn.name!r}",
            )
        if fn.this_decl is not None:
            self._check_decl(
                fn.this_decl,
                DeclKind.THIS,
                f"{where}.this_decl",
                f"TFunction {label}.this_decl",
                name="this",
            )
        if fn.is_method != (fn.this_decl is not None):
            self._add(
                "function-this-mismatch",
                where,
                f"TFunction {label}: is_method={fn.is_method} but this_decl={fn.this_decl}",
            )
        self._check_captures(fn, where)
        self.function_locals[fn.id] = frozenset(self._collect_function_locals(fn))
        type_params = self._check_type_params(fn.type_params, f"{where}.type_params")
        scope = dict(outer_scope)
        for name in type_params:
            scope[name] = None
        if fn.fn_ty is not None:
            if not isinstance(fn.fn_ty, FnTy):
                self._add(
                    "invalid-function",
                    f"{where}.fn_ty",
                    f"TFunction.fn_ty must be FnTy, got {type(fn.fn_ty).__name__}",
                )
            else:
                self._check_type(fn.fn_ty, scope, f"{where}.fn_ty", record=True)
        if fn.ret_ty is not None:
            self._check_closed(fn.ret_ty, f"{where}.ret_ty")
        params = fn.params if isinstance(fn.params, tuple) else ()
        if not isinstance(fn.params, tuple):
            self._add(
                "invalid-function",
                f"{where}.params",
                f"TFunction params must be a tuple, got {type(fn.params).__name__}",
            )
        for index, param in enumerate(params):
            param_where = f"{where}.params[{index}]"
            if not isinstance(param, thir_model.TParam):
                self._add(
                    "invalid-param",
                    param_where,
                    f"expected TParam, got {type(param).__name__}",
                )
                continue
            self._check_decl(
                param.decl,
                DeclKind.PARAM,
                f"{param_where}.decl",
                f"TParam {param.name!r}",
                name=param.name,
            )
            if param.ty is not None:
                self._check_closed(param.ty, f"{param_where}.ty")
            if param.default is not None:
                # Defaults são convertidos fora da unidade da função (escopo lexical de
                # quem declarou), então o Ref/CAPTURE pertence ao `outer_fn`.
                self._visit_expr(
                    param.default,
                    outer_scope,
                    outer_fn,
                    f"{param_where}.default",
                )
        body = fn.body if isinstance(fn.body, tuple) else ()
        if not isinstance(fn.body, tuple):
            self._add(
                "invalid-function",
                f"{where}.body",
                f"TFunction body must be a tuple, got {type(fn.body).__name__}",
            )
        for index, statement in enumerate(body):
            if not isinstance(statement, thir_model.TStmt):
                self._add(
                    "invalid-node",
                    f"{where}.body[{index}]",
                    f"expected TStmt, got {type(statement).__name__}",
                )
                continue
            self._visit_stmt(statement, scope, fn, f"{where}.body[{index}]")

    def _check_captures(self, fn: thir_model.TFunction, where: str) -> None:
        label = _fn_label(fn)
        if not isinstance(fn.captures, tuple):
            self._add(
                "invalid-function",
                f"{where}.captures",
                f"TFunction captures must be a tuple, got {type(fn.captures).__name__}",
            )
            return
        names: set[str] = set()
        previous: str | None = None
        for index, capture in enumerate(fn.captures):
            capture_where = f"{where}.captures[{index}]"
            if not isinstance(capture, thir_model.TCapture):
                self._add(
                    "invalid-capture",
                    capture_where,
                    f"expected TCapture, got {type(capture).__name__}",
                )
                continue
            if not isinstance(capture.name, str) or not isinstance(capture.decl, int):
                self._add(
                    "invalid-capture",
                    capture_where,
                    f"TCapture must have a string name and int decl, got {capture!r}",
                )
                continue
            if capture.name in names:
                self._add(
                    "capture-duplicate",
                    capture_where,
                    f"TFunction {label} captures {capture.name!r} more than once",
                )
            names.add(capture.name)
            if previous is not None and capture.name < previous:
                self._add(
                    "capture-order",
                    capture_where,
                    f"TFunction {label} captures are not sorted by name: "
                    f"{capture.name!r} after {previous!r}",
                )
            previous = capture.name
            decl = self.decls.get(capture.decl)
            if decl is None:
                self._add(
                    "dangling-decl",
                    capture_where,
                    f"TCapture {capture.name!r} of TFunction {label} points to "
                    f"missing DeclId {capture.decl}",
                )
            else:
                if decl.name != capture.name:
                    self._add(
                        "capture-name-mismatch",
                        capture_where,
                        f"TCapture {capture.name!r} points to DeclId {capture.decl} "
                        f"named {decl.name!r}",
                    )
                if not decl.cell:
                    self._add(
                        "capture-decl-not-cell",
                        capture_where,
                        f"TCapture {capture.name!r} points to DeclId {capture.decl} "
                        "whose Decl.cell is false",
                    )
            self.captured_decls.add(capture.decl)

    def _check_capture_chains(self) -> None:
        """Toda unidade intermediária entre a dona e o uso também captura o `Decl`."""
        for fn_id, fn in self.functions.items():
            if not isinstance(fn.captures, tuple):
                continue
            parent_id = self.function_parents.get(fn_id)
            for capture in fn.captures:
                if not isinstance(capture, thir_model.TCapture):
                    continue
                owner_id: FnId | None = None
                current = parent_id
                while current is not None:
                    if capture.decl in self.function_locals.get(current, frozenset()):
                        owner_id = current
                        break
                    current = self.function_parents.get(current)
                if owner_id is None:
                    continue
                current = parent_id
                while current is not None and current != owner_id:
                    intermediate = self.functions.get(current)
                    intermediate_captures = (
                        intermediate.captures
                        if intermediate is not None and isinstance(intermediate.captures, tuple)
                        else ()
                    )
                    if not any(
                        isinstance(item, thir_model.TCapture) and item.decl == capture.decl
                        for item in intermediate_captures
                    ):
                        self._add(
                            "capture-chain",
                            self.function_where.get(current, f"function[{current}]"),
                            f"intermediate function {_fn_label(intermediate) if intermediate else current} "
                            f"does not capture DeclId {capture.decl} ({capture.name!r}) "
                            f"needed by inner function {_fn_label(fn)}",
                        )
                    current = self.function_parents.get(current)

    def _visit_call_instance(
        self,
        instance: TInstance,
        scope: dict[str, TyVar | None],
        where: str,
    ) -> None:
        if not isinstance(instance, TInstance):
            self._add(
                "invalid-instance",
                where,
                f"expected TInstance, got {type(instance).__name__}",
            )
            return
        if not isinstance(instance.type_args, tuple):
            self._add(
                "invalid-instance",
                where,
                f"TInstance type_args must be a tuple, got {type(instance.type_args).__name__}",
            )
            return
        self.call_instances.add(instance)
        if instance not in self.instances:
            self._add(
                "instance-not-in-table",
                where,
                f"TInstance {instance.name!r} with type args "
                f"{tuple(_safe_display(arg) for arg in instance.type_args)} is not in "
                "module.instances",
            )
        for index, arg in enumerate(instance.type_args):
            arg_where = f"{where}.type_args[{index}]"
            if arg is None:
                self._add(
                    "missing-type",
                    arg_where,
                    f"TInstance {instance.name!r} has a None type argument",
                )
                continue
            self._check_type(
                arg,
                scope,
                arg_where,
                free_code="non-ground-instance",
                record=True,
            )
            if _contains_generic_fn(arg):
                self._add(
                    "non-ground-instance",
                    arg_where,
                    f"TInstance {instance.name!r} carries a generic function type "
                    f"argument {_safe_display(arg)}",
                )

    def _visit_class(
        self,
        klass: object,
        outer_scope: dict[str, TyVar | None],
        fn: thir_model.TFunction | None,
        where: str,
    ) -> None:
        if not isinstance(klass, thir_model.TClass):
            self._add(
                "invalid-node",
                where,
                f"expected TClass, got {type(klass).__name__}",
            )
            return
        self._check_decl(
            klass.decl,
            DeclKind.CLASS,
            f"{where}.decl",
            f"TClass {klass.name!r}",
            name=klass.name,
        )
        type_params = self._check_type_params(klass.type_params, f"{where}.type_params")
        scope = dict(outer_scope)
        for name in type_params:
            scope[name] = None
        fields_value = klass.fields if isinstance(klass.fields, tuple) else ()
        if not isinstance(klass.fields, tuple):
            self._add(
                "invalid-node",
                f"{where}.fields",
                f"TClass fields must be a tuple, got {type(klass.fields).__name__}",
            )
        for index, field in enumerate(fields_value):
            field_where = f"{where}.fields[{index}]"
            if not isinstance(field, thir_model.TField):
                self._add(
                    "invalid-node",
                    field_where,
                    f"expected TField, got {type(field).__name__}",
                )
                continue
            self._check_decl(
                field.decl,
                DeclKind.VAR,
                f"{field_where}.decl",
                f"TField {field.name!r}",
                name=field.name,
            )
            if field.ty is not None:
                self._check_closed(field.ty, f"{field_where}.ty")
            if field.initializer is not None:
                self._visit_expr(
                    field.initializer,
                    scope,
                    fn,
                    f"{field_where}.initializer",
                )
        methods = klass.methods if isinstance(klass.methods, tuple) else ()
        if not isinstance(klass.methods, tuple):
            self._add(
                "invalid-node",
                f"{where}.methods",
                f"TClass methods must be a tuple, got {type(klass.methods).__name__}",
            )
        for index, method in enumerate(methods):
            self._visit_function(
                method,
                scope,
                fn,
                f"{where}.methods[{index}]",
            )

    def _visit_interface(
        self,
        interface: object,
        outer_scope: dict[str, TyVar | None],
        fn: thir_model.TFunction | None,
        where: str,
    ) -> None:
        if not isinstance(interface, thir_model.TInterface):
            self._add(
                "invalid-node",
                where,
                f"expected TInterface, got {type(interface).__name__}",
            )
            return
        self._check_decl(
            interface.decl,
            DeclKind.INTERFACE,
            f"{where}.decl",
            f"TInterface {interface.name!r}",
            name=interface.name,
        )
        methods = interface.methods if isinstance(interface.methods, tuple) else ()
        if not isinstance(interface.methods, tuple):
            self._add(
                "invalid-node",
                f"{where}.methods",
                f"TInterface methods must be a tuple, got {type(interface.methods).__name__}",
            )
        for index, method in enumerate(methods):
            self._visit_function(
                method,
                outer_scope,
                fn,
                f"{where}.methods[{index}]",
            )

    def _visit_enum(
        self,
        enum: object,
        where: str,
    ) -> None:
        if not isinstance(enum, thir_model.TEnum):
            self._add(
                "invalid-node",
                where,
                f"expected TEnum, got {type(enum).__name__}",
            )
            return
        self._check_decl(
            enum.decl,
            DeclKind.ENUM,
            f"{where}.decl",
            f"TEnum {enum.name!r}",
            name=enum.name,
        )
        self._check_type_params(enum.type_params, f"{where}.type_params")
        variants = enum.variants if isinstance(enum.variants, tuple) else ()
        if not isinstance(enum.variants, tuple):
            self._add(
                "invalid-node",
                f"{where}.variants",
                f"TEnum variants must be a tuple, got {type(enum.variants).__name__}",
            )
        for variant_index, variant in enumerate(variants):
            if not isinstance(variant, thir_model.TEnumVariant):
                self._add(
                    "invalid-node",
                    f"{where}.variants[{variant_index}]",
                    f"expected TEnumVariant, got {type(variant).__name__}",
                )
                continue
            payload_value = variant.payload if isinstance(variant.payload, tuple) else ()
            if not isinstance(variant.payload, tuple):
                self._add(
                    "invalid-node",
                    f"{where}.variants[{variant_index}].payload",
                    f"TEnumVariant payload must be a tuple, got {type(variant.payload).__name__}",
                )
            for payload_index, payload in enumerate(payload_value):
                self._check_closed(
                    payload,
                    f"{where}.variants[{variant_index}].payload[{payload_index}]",
                )
        # Variantes não têm expressões; o payload genérico é `ClassTy('T')`, fechado
        # por construção, então o escopo de `type_params` não é consultado aqui.

    def _visit_pattern(
        self,
        pattern: object,
        scope: dict[str, TyVar | None],
        where: str,
    ) -> None:
        if isinstance(pattern, thir_model.TVariantPattern):
            bindings = pattern.bindings if isinstance(pattern.bindings, tuple) else ()
            if not isinstance(pattern.bindings, tuple):
                self._add(
                    "invalid-node",
                    f"{where}.bindings",
                    f"TVariantPattern bindings must be a tuple, got "
                    f"{type(pattern.bindings).__name__}",
                )
            for index, decl_id in enumerate(bindings):
                decl = self._check_decl(
                    decl_id,
                    DeclKind.PATTERN,
                    f"{where}.bindings[{index}]",
                    f"TVariantPattern {pattern.enum}.{pattern.variant}",
                )
                if decl is not None and decl.ty is not None:
                    self._check_type(
                        decl.ty,
                        scope,
                        f"{where}.bindings[{index}].ty",
                        free_code="non-closed-type",
                        record=False,
                    )
            return
        if isinstance(pattern, (thir_model.TWildcardPattern, thir_model.TLiteralPattern)):
            return
        self._add(
            "unknown-pattern",
            where,
            f"unsupported TPattern variant {type(pattern).__name__}",
        )

    def _visit_destructure_pattern(
        self,
        pattern: object,
        scope: dict[str, TyVar | None],
        where: str,
    ) -> None:
        if isinstance(pattern, thir_model.TNamePattern):
            decl = self._check_decl(
                pattern.decl,
                DeclKind.PATTERN,
                f"{where}.decl",
                "TNamePattern",
            )
            if decl is not None and decl.ty is not None:
                self._check_type(
                    decl.ty,
                    scope,
                    f"{where}.ty",
                    free_code="non-closed-type",
                    record=False,
                )
            return
        if isinstance(pattern, thir_model.TTuplePattern):
            elements = pattern.elements if isinstance(pattern.elements, tuple) else ()
            if not isinstance(pattern.elements, tuple):
                self._add(
                    "invalid-node",
                    f"{where}.elements",
                    f"TTuplePattern elements must be a tuple, got "
                    f"{type(pattern.elements).__name__}",
                )
            for index, element in enumerate(elements):
                self._visit_destructure_pattern(
                    element,
                    scope,
                    f"{where}.elements[{index}]",
                )
            return
        self._add(
            "unknown-destructure-pattern",
            where,
            f"unsupported TDestructurePattern variant {type(pattern).__name__}",
        )

    def _visit_handler(
        self,
        handler: object,
        scope: dict[str, TyVar | None],
        fn: thir_model.TFunction | None,
        where: str,
    ) -> None:
        if not isinstance(handler, thir_model.THandler):
            self._add(
                "invalid-node",
                where,
                f"expected THandler, got {type(handler).__name__}",
            )
            return
        self._check_decl(
            handler.decl,
            DeclKind.HANDLER,
            f"{where}.decl",
            f"THandler ({handler.type_name})",
        )
        body = handler.body if isinstance(handler.body, tuple) else ()
        if not isinstance(handler.body, tuple):
            self._add(
                "invalid-node",
                f"{where}.body",
                f"THandler body must be a tuple, got {type(handler.body).__name__}",
            )
        for index, statement in enumerate(body):
            if not isinstance(statement, thir_model.TStmt):
                self._add(
                    "invalid-node",
                    f"{where}.body[{index}]",
                    f"expected TStmt, got {type(statement).__name__}",
                )
                continue
            self._visit_stmt(statement, scope, fn, f"{where}.body[{index}]")

    def _visit_stmt(
        self,
        statement: object,
        scope: dict[str, TyVar | None],
        fn: thir_model.TFunction | None,
        where: str,
    ) -> None:
        if not isinstance(statement, thir_model.TStmt):
            self._add(
                "invalid-node",
                where,
                f"expected TStmt, got {type(statement).__name__}",
            )
            return
        if isinstance(statement, thir_model.TExprStmt):
            self._visit_expr(statement.expression, scope, fn, f"{where}.expression")
            return
        if isinstance(statement, thir_model.TVarStmt):
            self._check_decl(
                statement.decl,
                DeclKind.VAR,
                f"{where}.decl",
                "TVarStmt",
            )
            if statement.initializer is not None:
                self._visit_expr(
                    statement.initializer,
                    scope,
                    fn,
                    f"{where}.initializer",
                )
            return
        if isinstance(statement, thir_model.TDestructureStmt):
            self._visit_destructure_pattern(statement.pattern, scope, f"{where}.pattern")
            self._visit_expr(statement.initializer, scope, fn, f"{where}.initializer")
            return
        if isinstance(statement, thir_model.TBlock):
            body = statement.body if isinstance(statement.body, tuple) else ()
            if not isinstance(statement.body, tuple):
                self._add(
                    "invalid-node",
                    f"{where}.body",
                    f"TBlock body must be a tuple, got {type(statement.body).__name__}",
                )
            for index, child in enumerate(body):
                self._visit_stmt(child, scope, fn, f"{where}.body[{index}]")
            return
        if isinstance(statement, thir_model.TIf):
            self._visit_expr(statement.condition, scope, fn, f"{where}.condition")
            self._visit_stmt(statement.then_branch, scope, fn, f"{where}.then_branch")
            if statement.else_branch is not None:
                self._visit_stmt(
                    statement.else_branch,
                    scope,
                    fn,
                    f"{where}.else_branch",
                )
            return
        if isinstance(statement, thir_model.TWhile):
            self._visit_expr(statement.condition, scope, fn, f"{where}.condition")
            self._visit_stmt(statement.body, scope, fn, f"{where}.body")
            return
        if isinstance(statement, thir_model.TForIn):
            self._check_decl(
                statement.decl,
                DeclKind.VAR,
                f"{where}.decl",
                "TForIn",
            )
            self._visit_expr(statement.iterable, scope, fn, f"{where}.iterable")
            self._visit_stmt(statement.body, scope, fn, f"{where}.body")
            return
        if isinstance(statement, thir_model.TFnDecl):
            self._visit_function(statement.fn, scope, fn, f"{where}.fn")
            return
        if isinstance(statement, thir_model.TReturn):
            if statement.value is not None:
                self._visit_expr(statement.value, scope, fn, f"{where}.value")
            return
        if isinstance(statement, (thir_model.TBreak, thir_model.TContinue)):
            return
        if isinstance(statement, thir_model.TClassDecl):
            self._visit_class(statement.klass, scope, fn, f"{where}.klass")
            return
        if isinstance(statement, thir_model.TInterfaceDecl):
            self._visit_interface(
                statement.interface,
                scope,
                fn,
                f"{where}.interface",
            )
            return
        if isinstance(statement, thir_model.TEnumDecl):
            self._visit_enum(statement.enum, f"{where}.enum")
            return
        if isinstance(statement, thir_model.TTry):
            body = statement.body if isinstance(statement.body, tuple) else ()
            handlers = statement.handlers if isinstance(statement.handlers, tuple) else ()
            if not isinstance(statement.body, tuple):
                self._add(
                    "invalid-node",
                    f"{where}.body",
                    f"TTry body must be a tuple, got {type(statement.body).__name__}",
                )
            if not isinstance(statement.handlers, tuple):
                self._add(
                    "invalid-node",
                    f"{where}.handlers",
                    f"TTry handlers must be a tuple, got {type(statement.handlers).__name__}",
                )
            for index, child in enumerate(body):
                self._visit_stmt(child, scope, fn, f"{where}.body[{index}]")
            for index, handler in enumerate(handlers):
                self._visit_handler(handler, scope, fn, f"{where}.handlers[{index}]")
            if statement.finally_body is not None:
                finally_body = (
                    statement.finally_body if isinstance(statement.finally_body, tuple) else ()
                )
                if not isinstance(statement.finally_body, tuple):
                    self._add(
                        "invalid-node",
                        f"{where}.finally_body",
                        f"TTry finally_body must be a tuple, got "
                        f"{type(statement.finally_body).__name__}",
                    )
                for index, child in enumerate(finally_body):
                    self._visit_stmt(
                        child,
                        scope,
                        fn,
                        f"{where}.finally_body[{index}]",
                    )
            return
        if isinstance(statement, thir_model.TRaise):
            if statement.value is not None:
                self._visit_expr(statement.value, scope, fn, f"{where}.value")
            return
        if isinstance(statement, thir_model.TTypeAlias):
            self._check_closed(statement.target, f"{where}.target")
            return
        # Nó novo do modelo: percorre os campos em vez de ignorar em silêncio.
        if is_dataclass(statement) and not isinstance(statement, type):
            for item in fields(statement):
                self._visit_value(
                    getattr(statement, item.name),
                    scope,
                    fn,
                    f"{where}.{item.name}",
                )

    def _visit_expr(
        self,
        expression: object,
        scope: dict[str, TyVar | None],
        fn: thir_model.TFunction | None,
        where: str,
    ) -> None:
        if not isinstance(expression, thir_model.TExpr):
            self._add(
                "invalid-node",
                where,
                f"expected TExpr, got {type(expression).__name__}",
            )
            return
        self._check_type(expression.ty, scope, f"{where}.ty", record=True)
        self._check_type(expression.storage_ty, scope, f"{where}.storage_ty", record=True)
        if isinstance(expression, thir_model.TIs):
            self._check_closed(expression.test_type, f"{where}.test_type")
        if isinstance(expression, thir_model.TAs):
            self._check_closed(expression.target_type, f"{where}.target_type")
        if isinstance(expression, thir_model.TCall):
            if expression.instance is not None:
                self._visit_call_instance(
                    expression.instance,
                    scope,
                    f"{where}.instance",
                )
            if expression.class_instance is not None:
                self._visit_call_instance(
                    expression.class_instance,
                    scope,
                    f"{where}.class_instance",
                )
        if isinstance(expression, thir_model.TLambda):
            lambda_scope = dict(scope)
            for candidate in (expression.ty, expression.storage_ty):
                if isinstance(candidate, GenericFnTy):
                    for param in candidate.type_params:
                        if isinstance(param, TyVar):
                            lambda_scope[param.name] = None
            for item in fields(expression):
                if item.name in ("ty", "storage_ty", "fn"):
                    continue
                self._visit_value(
                    getattr(expression, item.name),
                    scope,
                    fn,
                    f"{where}.{item.name}",
                )
            self._visit_function(
                expression.fn,
                lambda_scope,
                fn,
                f"{where}.fn",
            )
            return
        for item in fields(expression):
            if item.name in ("ty", "storage_ty"):
                continue
            if isinstance(expression, (thir_model.TIs, thir_model.TAs)) and item.name in (
                "test_type",
                "target_type",
            ):
                continue
            if isinstance(expression, thir_model.TCall) and item.name in (
                "instance",
                "class_instance",
            ):
                continue
            self._visit_value(
                getattr(expression, item.name),
                scope,
                fn,
                f"{where}.{item.name}",
            )


def _fn_label(fn: thir_model.TFunction) -> str:
    return f"'{fn.name}'" if fn.name is not None else "<lambda>"
