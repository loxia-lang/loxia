# SPDX-License-Identifier: MIT OR Apache-2.0
"""Estrutura dos módulos por juízo do checker (CHK-ARQ.4, #527)."""

from __future__ import annotations

from pathlib import Path

from loxia_core.frontend.expr import Visitor as ExprVisitor
from loxia_core.frontend.stmt import Visitor as StmtVisitor
from loxia_core.semantics.checker import Checker

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "loxia_core/semantics/checker"
JUDGMENTS = ("program", "stmt", "expr", "call", "class_", "enum_", "lambda_")
MODULE_LIMIT = 1500


def test_judgment_modules_exist_and_stay_within_the_line_budget() -> None:
    assert not (ROOT / "loxia_core/semantics/checker.py").exists()
    for name in JUDGMENTS:
        assert (PACKAGE / f"{name}.py").is_file(), f"falta o módulo de juízo {name}.py"
    for path in sorted(PACKAGE.glob("*.py")):
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines <= MODULE_LIMIT, f"{path.name} tem {lines} linhas (limite {MODULE_LIMIT})"


def test_checker_is_concrete_and_implements_every_visitor_node() -> None:
    assert not Checker.__abstractmethods__
    for visitor in (ExprVisitor, StmtVisitor):
        for name in dir(visitor):
            if name.startswith("visit_"):
                implemented = any(
                    name in base.__dict__
                    for base in Checker.__mro__
                    if base.__module__.startswith("loxia_core.semantics.checker.")
                    and base.__name__ != "CheckerContract"
                )
                assert implemented, f"Checker não implementa {name}"


def test_architecture_documents_the_checker_module_map_and_three_place_rule() -> None:
    architecture = (ROOT / "docs/tech/arquitetura.md").read_text(encoding="utf-8")

    assert "## Checker" in architecture
    assert "three-place rule" in architecture
    for path in sorted(PACKAGE.glob("*.py")):
        assert f"loxia_core/semantics/checker/{path.name}" in architecture, (
            f"docs/tech/arquitetura.md não lista {path.name} no mapa de módulos"
        )
