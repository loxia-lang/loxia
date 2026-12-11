# SPDX-License-Identifier: MIT OR Apache-2.0
"""Totalidade do mapa de tipos e consistência de representação (#516, CHK-P0.5).

O checker publica `types`/`storage_types` para o THIR; um nó aceito sem entrada
vira `ty=None` no contrato. A varredura aqui fecha o invariante "todo nó aceito tem
tipo" sobre o corpus, e o teste de representação compara a tabela de `same_rep`
(`execution/type_test.py`) com o agrupamento de ABI documentado no backend
(`lower_model.ValueType`), sem importar o backend (llvmlite é extra opcional).
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Iterator
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, is_dataclass
from pathlib import Path

import pytest

from loxia.engine import Loxia
from loxia_core.execution.type_test import _rep_code, same_rep
from loxia_core.frontend import expr as ast_expr
from loxia_core.frontend.stmt import Class, Stmt
from loxia_core.frontend.ty import (
    ANY,
    BOOL,
    BYTES,
    FLOAT,
    INT,
    NIL,
    RANGE,
    STRING,
    ClassObjectTy,
    ClassTy,
    EnumTy,
    FnTy,
    InterfaceTy,
    ListTy,
    MapTy,
    TupleTy,
    Ty,
    union,
)
from loxia_core.semantics.checker import Checker
from loxia_core.semantics.invariants import iter_expressions, iter_statements, missing_type_nodes
from loxia_core.thir import TExpr
from tests.thir_support import module_for_source

ROOT = Path(__file__).resolve().parents[1]
ENTRY_GLOBS = ("tests/cases/**/*.lx", "examples/**/*.lx")
STD_GLOB = "std/**/*.lx"
SOURCE_SUFFIX = ".lx"


@dataclass(frozen=True)
class Scan:
    """Resultado de um `check` sem execução, no caminho do CLI."""

    exit_code: int
    lox: Loxia


def _key(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _check(key: str, source: str, module_root: Path) -> Scan:
    lox = Loxia(max_errors=0)
    lox.use_file(key, module_root=module_root)
    sink = io.StringIO()
    with redirect_stdout(sink), redirect_stderr(sink):
        exit_code = lox.check(source, emit=False)
    return Scan(exit_code, lox)


def _entry_files() -> list[Path]:
    files: set[Path] = set()
    for pattern in ENTRY_GLOBS:
        files.update(ROOT.glob(pattern))
    return sorted(files)


def _std_files() -> list[Path]:
    return sorted(ROOT.glob(STD_GLOB))


def _superclass_variables(statements: Iterable[Stmt]) -> set[ast_expr.Expr]:
    """`Variable` de `class B(A)`: o resolver resolve, o checker só lê o lexema.

    É a única lacuna conhecida: `visit_class_stmt` consome `stmt.superclass.name` sem
    publicar o nó. Publicá-lo mudaria `--dump-ast --typed` (uma entrada a mais), então
    a varredura o isenta explicitamente; o acompanhamento está na issue #516.
    """
    return {
        stmt.superclass
        for stmt in iter_statements(statements)
        if isinstance(stmt, Class) and isinstance(stmt.superclass, ast_expr.Variable)
    }


def _unexpected_missing(statements: list[Stmt], checker: Checker) -> list[ast_expr.Expr]:
    exempt = _superclass_variables(statements)
    return [
        node
        for node in missing_type_nodes(statements, checker.types, checker.storage_types)
        if node not in exempt
    ]


def _assert_total(scan: Scan, key: str) -> None:
    """Todo nó de um programa aceito está nos dois mapas (fora a isenção do superclass)."""
    lox = scan.lox
    assert lox.last_statements is not None
    assert lox.last_checker is not None
    missing = _unexpected_missing(lox.last_statements, lox.last_checker)
    assert not missing, f"{key}: {len(missing)} node(s) without a published type: " + ", ".join(
        type(node).__name__ for node in missing
    )


def test_entry_corpus_is_total() -> None:
    paths = _entry_files()
    assert len(paths) >= 400, f"corpus scan is too small: {len(paths)} entry files"
    checked = 0
    for path in paths:
        key = _key(path)
        scan = _check(key, path.read_text(encoding="utf-8"), path.parent)
        if scan.exit_code != 0:
            # Programa recusado: a recuperação local deixa mapas parciais por desenho;
            # o invariante é "todo nó *aceito* tem tipo" (o corpus de erro não conta).
            continue
        checked += 1
        _assert_total(scan, key)
    assert checked >= 300, f"only {checked} accepted entry files were scanned"


def test_std_modules_are_total_in_module_context() -> None:
    paths = _std_files()
    assert len(paths) >= 25, f"std scan is too small: {len(paths)} modules"
    for path in paths:
        key = _key(path)
        module = key.removesuffix(SOURCE_SUFFIX).replace("/", ".")
        # `std/*.lx` são módulos: como entrada, o loader resolveria imports que o
        # arquivo não tem. O contexto é o mesmo do snapshot do front-end: um import
        # sintético na raiz do repositório.
        scan = _check(
            f"<check-totality:{key}>",
            f"import {module} as _snapshot_module\n",
            ROOT,
        )
        assert scan.exit_code == 0, f"{key}: module context failed to check"
        assert key in scan.lox.closure_texts(), f"{key}: module context did not load the module"
        assert scan.lox.last_statements is not None
        # O módulo precisa aparecer na árvore varrida (não basta o import sintético).
        index = scan.lox.last_source_index
        assert index is not None
        assert any(
            (span := index.span_of(expression)) is not None and span.file == key
            for expression in iter_expressions(scan.lox.last_statements)
        ), f"{key}: module AST is not in the scanned tree"
        _assert_total(scan, key)


def test_class_superclass_variable_is_the_only_exemption() -> None:
    """A isenção existe e é exatamente o `Variable` do superclass (issue #516)."""
    scan = _check(
        "superclass.lx",
        """
        class A {}
        class B(A) {}
        """,
        ROOT,
    )
    assert scan.exit_code == 0
    assert scan.lox.last_statements is not None
    assert scan.lox.last_checker is not None
    missing = missing_type_nodes(
        scan.lox.last_statements,
        scan.lox.last_checker.types,
        scan.lox.last_checker.storage_types,
    )
    assert len(missing) == 1
    assert isinstance(missing[0], ast_expr.Variable)
    assert missing == list(_superclass_variables(scan.lox.last_statements))


# --- consistência de representação ---------------------------------------------

# Códigos de representação de máquina (ADR-0147), o agrupamento que o backend usa em
# `lower_model.ValueType`/`_llvm_type`: escalares têm código próprio; nil é 4; todo
# tipo de ponteiro (String/Bytes/Range/List/Map/Tuple/classe/objeto-classe/interface/
# enum/fn) é 5; `T?` escalar soma 100; união sem forma de máquina única e `Any` são 0.
REP_CASES: tuple[tuple[Ty, int, str], ...] = (
    (INT, 1, "int"),
    (FLOAT, 2, "float"),
    (BOOL, 3, "bool"),
    (NIL, 4, "nil"),
    (STRING, 5, "string"),
    (BYTES, 5, "bytes"),
    (RANGE, 5, "range"),
    (ListTy(INT), 5, "list"),
    (MapTy(STRING, INT), 5, "map"),
    (TupleTy((INT, STRING)), 5, "tuple"),
    (ClassTy("C"), 5, "class"),
    (ClassObjectTy("C"), 5, "class-object"),
    (InterfaceTy("I"), 5, "interface"),
    (EnumTy("E"), 5, "enum"),
    (FnTy((INT,), INT, 1), 5, "fn"),
    (union(INT, NIL), 101, "int-optional"),
    (union(FLOAT, NIL), 102, "float-optional"),
    (union(BOOL, NIL), 103, "bool-optional"),
    (union(STRING, NIL), 5, "string-optional"),
    (union(INT, STRING), 0, "int-or-string"),
    (union(INT, FLOAT), 0, "int-or-float"),
    (ANY, 0, "any"),
)


@pytest.mark.parametrize(
    ("ty", "expected"),
    [(ty, expected) for ty, expected, _ in REP_CASES],
    ids=[name for _, _, name in REP_CASES],
)
def test_rep_code_matches_the_backend_grouping(ty: Ty, expected: int) -> None:
    assert _rep_code(ty) == expected


FIXTURE = """
interface Shape {
  fn area() -> Int
}

class Circle implements Shape {
  val r: Int = 1

  fn area() -> Int {
    return this.r * this.r
  }
}

class Base {
  fn name() -> String { return "base" }
}

class Derived(Base) {
  fn name() -> String { return "derived" }
}

enum Color { Red, Green }

fn twice(x: Int) -> Int { return x + x }

fn main() -> Result[Int, String] {
  val i: Int = 1
  val f: Float = 1.5
  val b: Bool = true
  val n = nil
  val s: String = "x"
  val xs: List[Int] = [1, 2]
  val m: Map[String, Int] = {"a": 1}
  val t: (Int, String) = (1, "a")
  val oi: Int? = 1
  val c: Circle = Circle()
  val shape: Shape = c
  val color: Color = Color.Red
  val fnv: fn(Int) -> Int = twice
  val lam = fn(x: Int) -> Int => x + 1
  val any: Any = i
  val r: Range = 1..3
  print(i + 2)
  print(f)
  print(b)
  print(n)
  print(s)
  print(xs)
  print(m)
  print(t)
  print(oi ?? 0)
  print(c.area())
  print(shape.area())
  print(color)
  print(fnv(1))
  print(lam(1))
  print(any)
  for x in r { print(x) }
  print(match color { Color.Red => "r", _ => "o" })
  return Result.Ok(0)
}
"""


def _iter_texprs(node: object) -> Iterator[TExpr]:
    if isinstance(node, TExpr):
        yield node
        for value in vars(node).values():
            yield from _iter_texprs(value)
        return
    if isinstance(node, (list, tuple)):
        for item in node:
            yield from _iter_texprs(item)
        return
    if is_dataclass(node) and not isinstance(node, type):
        for value in vars(node).values():
            yield from _iter_texprs(value)


def test_thir_nodes_keep_the_storage_representation() -> None:
    """Sem narrowing, `ty` e `storage_ty` têm a mesma representação de máquina.

    O `storage_ty` é o tipo declarado do slot; o checker não pode trocá-lo por um
    tipo de fluxo incompatível. O fixture cobre escalares, opcionais, containers,
    tupla, classe/interface/enum, fn/lambda, `Any`, `Range` e `match`.
    """
    module = module_for_source(FIXTURE, source_path="fixture.lx")
    expressions = list(_iter_texprs(module.statements))
    assert len(expressions) >= 100
    seen: set[str] = set()
    paired = 0
    mismatches: list[str] = []
    for expression in expressions:
        if expression.ty is None:
            continue
        seen.add(expression.ty.__class__.__name__)
        if expression.storage_ty is None:
            continue
        paired += 1
        if not same_rep(expression.ty, expression.storage_ty):
            mismatches.append(type(expression).__name__)
    assert not mismatches, f"{len(mismatches)} THIR node(s) changed representation: {mismatches}"
    assert paired >= 90, f"fixture did not exercise enough typed nodes: {paired}"
    assert len(seen) >= 10, f"fixture did not exercise enough types: {sorted(seen)}"


def test_narrowing_does_not_rewrite_the_storage_type() -> None:
    """Achado: `same_rep(flow, storage)` é falso onde o fluxo é um estreitamento.

    `Int? -> Int` desembrulha o opcional no ponto de uso, e a representação do valor
    estreitado (`Int`, código 1) não é a do slot (`Int?`, código 101). O invariante
    que vale é o slot continuar com o tipo declarado: o checker não pode publicar o
    tipo estreitado em `storage_types` (isso baixaria um slot opcional como `i64`).
    """
    module = module_for_source(
        """
        fn main() -> Result[Int, String] {
          var x: Int? = nil
          if x != nil {
            print(x)
          }
          return Result.Ok(0)
        }
        """,
        source_path="narrowing.lx",
    )
    narrowed = [
        expression
        for expression in _iter_texprs(module.statements)
        if isinstance(expression, TExpr)
        and expression.ty is INT
        and expression.storage_ty is not None
        and expression.storage_ty == union(INT, NIL)
    ]
    assert narrowed, "fixture did not produce a narrowed Int node"
    node = narrowed[0]
    flow = node.ty
    storage = node.storage_ty
    assert flow is not None and storage is not None
    assert not same_rep(flow, storage)
