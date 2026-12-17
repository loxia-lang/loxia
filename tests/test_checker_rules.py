# SPDX-License-Identifier: MIT OR Apache-2.0
"""Cobertura do registro curado e do índice de regras do checker (ADR-0182, #540).

O universo vem das classes (`Expr`, `Stmt`, variantes de `Ty`), não de uma lista manual:
um nó, tipo ou testemunho primitivo novo sem entrada em `tools/checker_rules.py` falha
estes testes. O índice em `docs/tech/checker-rules.md` tem de ser o render determinístico
do registro.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from tools import checker_rules as rules

ROOT = Path(__file__).resolve().parents[1]


def test_registry_covers_every_current_construction() -> None:
    registered = {rule.construct for rule in rules.RULES}
    missing = sorted(rules.universe() - registered)
    extra = sorted(registered - rules.universe())
    assert not missing, "construções sem entrada em tools/checker_rules.py: " + ", ".join(missing)
    assert not extra, "entradas para construções que não existem mais em RULES: " + ", ".join(extra)


def test_ids_are_unique_stable_and_never_retired() -> None:
    active = [rule.id for rule in rules.RULES]
    assert len(active) == len(set(active)), "IDs duplicados em RULES"
    assert all(rules.ID_PATTERN.match(rule_id) for rule_id in active)
    assert not (set(active) & set(rules.RETIRED_IDS)), "ID retirado voltou a ser usado"
    assert all(reason.strip() for reason in rules.RETIRED_IDS.values())


def test_every_reference_exists() -> None:
    missing: list[str] = []
    for rule in rules.RULES:
        for kind, paths in (
            ("source", rule.source),
            ("tests", rule.tests),
            ("docs", rule.docs),
        ):
            assert paths, f"{rule.id}: campo {kind} vazio"
            for path in paths:
                if not (ROOT / path).is_file():
                    missing.append(f"{rule.id} {kind}: {path}")
    assert not missing, "referências inexistentes no registro:\n" + "\n".join(missing)


def test_registry_validation_is_clean() -> None:
    assert rules.validation_errors() == []


def test_retired_id_cannot_be_reused(monkeypatch: pytest.MonkeyPatch) -> None:
    active = rules.RULES[0].id
    monkeypatch.setitem(rules.RETIRED_IDS, active, "deve permanecer retirado")
    errors = rules.validation_errors()
    assert any("ID retirado voltou a ser usado" in error for error in errors)


def test_generated_rule_index_is_current() -> None:
    result = subprocess.run(
        [sys.executable, "tools/checker_rules.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, (
        "docs/tech/checker-rules.md defasado em relação a tools/checker_rules.py; "
        "rode `make checker-rules` (ou `make docs-sync`).\n" + result.stdout + result.stderr
    )


def test_generated_index_links_are_repo_relative() -> None:
    pattern = re.compile(r"\]\((/[^)]*|\.\./\.\./\.\./[^)]*)\)")
    assert pattern.search(rules.render()) is None
