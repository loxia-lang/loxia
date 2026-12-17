# SPDX-License-Identifier: MIT OR Apache-2.0
"""Structural guard for the split THIR evaluator (#321, ADR-0164/0165).

The evaluator is a Loxia program split into leaves plus the mutually recursive
`eval`/`exec`/`call`. These checks keep the boundary from regressing: `main.lx` stays the
entry, no module imports it, the cycle modules declare no types (including nested ones),
`EvalState` owns the 23 fields in `state.lx`, every evaluator function receives the state
explicitly, and the import graph stays the intended DAG.
"""

from __future__ import annotations

from pathlib import Path

from loxia.engine import Loxia
from loxia.thir_eval import entry
from loxia_core.bundle import thir_eval_dir
from loxia_core.diagnostics.error_reporter import ErrorReporter
from loxia_core.frontend.parser import Parser
from loxia_core.frontend.scanner import Scanner
from loxia_core.frontend.stmt import (
    Class,
    EnumDecl,
    Function,
    Import,
    Interface,
    Stmt,
    TypeAlias,
)
from loxia_core.frontend.ty import ClassTy

EXPECTED_MODULES = frozenset(
    {
        "main",
        "errors",
        "payload",
        "representation_gen",
        "values",
        "state",
        "eval",
        "exec",
        "call",
    }
)
MODULES = tuple(sorted(EXPECTED_MODULES))
CYCLE = ("eval", "exec", "call")
TYPE_DECLARATIONS = (Class, EnumDecl, Interface, TypeAlias)
MAIN_LIMIT = 400
STATE_FIELDS = (
    "module",
    "decls",
    "genericDecls",
    "globals",
    "interfaces",
    "typeAliases",
    "nativeClasses",
    "nativeEnums",
    "enums",
    "fnValues",
    "currentException",
    "mutableAtRuntime",
    "frame",
    "closure",
    "inFunction",
    "unitDepth",
    "depth",
    "frames",
    "builtins",
    "scriptArgs",
    "sandbox",
    "diagnostics",
    "names",
    "nextSerial",
)
ALLOWED_IMPORTS = {
    "payload": frozenset(),
    "errors": frozenset({"payload"}),
    "representation_gen": frozenset({"payload"}),
    "values": frozenset({"payload", "representation_gen"}),
    "state": frozenset({"errors", "payload", "values"}),
    "eval": frozenset({"state", "errors", "payload", "values", "call", "exec"}),
    "exec": frozenset({"state", "errors", "payload", "values", "eval", "call"}),
    "call": frozenset({"state", "errors", "payload", "values", "eval", "exec"}),
    "main": frozenset({"state", "errors", "payload", "values", "exec"}),
}


def _parse(path: Path) -> list[Stmt]:
    reporter = ErrorReporter()
    source = path.read_text(encoding="utf-8")
    statements = Parser(Scanner(source, reporter).scan_tokens(), reporter=reporter).parse()
    assert statements is not None
    assert not reporter.had_error, f"{path.name}: parser error"
    return statements


def _functions(statements: list[Stmt]) -> list[Function]:
    return [statement for statement in statements if isinstance(statement, Function)]


def _classes(statements: list[Stmt]) -> list[Class]:
    return [statement for statement in statements if isinstance(statement, Class)]


def _module(name: str) -> tuple[Path, list[Stmt]]:
    path = thir_eval_dir() / f"{name}.lx"
    assert path.is_file(), f"missing evaluator module {path.name}"
    return path, _parse(path)


def _module_stems() -> set[str]:
    return {path.stem for path in thir_eval_dir().glob("*.lx")}


def _has_type_declaration(value: object) -> bool:
    """Walk the whole AST; a type nested in a function is still a type."""
    if isinstance(value, TYPE_DECLARATIONS):
        return True
    if isinstance(value, (list, tuple)):
        return any(_has_type_declaration(item) for item in value)
    if hasattr(value, "accept"):
        return any(_has_type_declaration(item) for item in vars(value).values())
    return False


def test_module_set_is_the_expected_one() -> None:
    assert _module_stems() == EXPECTED_MODULES, (
        "evaluator module set changed; update the guard and the ownership table"
    )


def test_main_is_the_entry_only() -> None:
    path, statements = _module("main")
    assert len(path.read_text(encoding="utf-8").splitlines()) <= MAIN_LIMIT
    assert [function.name.lexeme for function in _functions(statements)] == ["start"]
    assert not _classes(statements)
    assert not _has_type_declaration(statements)


def test_module_dependency_edges_follow_the_dag() -> None:
    for name in MODULES:
        _, statements = _module(name)
        for statement in statements:
            if not isinstance(statement, Import):
                continue
            imported = ".".join(token.lexeme for token in statement.path)
            if imported == "std" or imported.startswith("std."):
                continue
            assert imported in ALLOWED_IMPORTS[name], (
                f"{name}.lx imports {imported}; the evaluator DAG does not allow that edge"
            )


def test_no_module_imports_main() -> None:
    for name in MODULES:
        if name == "main":
            continue
        _, statements = _module(name)
        for statement in statements:
            if not isinstance(statement, Import):
                continue
            imported = ".".join(token.lexeme for token in statement.path)
            assert imported != "main", f"{name}.lx imports the entry module"


def test_cycle_modules_declare_no_types() -> None:
    for name in CYCLE:
        _, statements = _module(name)
        assert not _has_type_declaration(statements), (
            f"{name}.lx declares a type; move it to a leaf outside the cycle"
        )


def test_eval_state_is_the_only_state_owner() -> None:
    declared: list[str] = []
    for name in MODULES:
        _, statements = _module(name)
        for klass in _classes(statements):
            if klass.name.lexeme == "EvalState":
                declared.append(name)
                assert tuple(field.name.lexeme for field in klass.fields) == STATE_FIELDS
    assert declared == ["state"], f"EvalState declared in {declared}"


def test_functions_receive_the_state_explicitly() -> None:
    for name in MODULES:
        _, statements = _module(name)
        for function in _functions(statements):
            for param in function.params:
                if param.name.lexeme == "state":
                    assert str(param.type_annotation) != "Any", (
                        f"{name}.lx:{function.name.line}: state must be typed"
                    )
        if name not in CYCLE:
            continue
        for function in _functions(statements):
            assert function.params, (
                f"{name}.lx:{function.name.line}: {function.name.lexeme} has no state"
            )
            first = function.params[0]
            assert first.name.lexeme == "state", (
                f"{name}.lx:{function.name.line}: {function.name.lexeme} must take state first"
            )
            assert isinstance(first.type_annotation, ClassTy)
            assert first.type_annotation.name == "EvalState"


def test_source_passes_the_strict_check() -> None:
    source = entry().read_text(encoding="utf-8")
    lox = Loxia(check_on_run=False)
    lox.use_file("thir_eval/main.lx", module_root=entry().parent)
    statements = lox.prepare(source)
    assert statements is not None, lox.reporter.batch()
    module = lox.prepare_thir(statements, warn_unused=False)
    assert module is not None, lox.reporter.batch()
