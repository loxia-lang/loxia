# SPDX-License-Identifier: MIT OR Apache-2.0
"""Estrutura do compilador F4 em Loxia: DAG, entry wiring e check estrito.

O compilador cresce por módulos; sem essa guarda o `main.lx` vira um depósito e um ciclo
de import passa despercebido (o mesmo gate do THIR eval, aplicado à S2).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.inprocess import run_cli

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "loxia_core" / "c_backend"
IMPORT = re.compile(r"^from ([A-Za-z_][A-Za-z0-9_]*) import", re.MULTILINE)


def _sources() -> dict[str, Path]:
    return {path.stem: path for path in sorted(BACKEND.glob("*.lx"))}


def _imports() -> dict[str, set[str]]:
    sources = _sources()
    edges: dict[str, set[str]] = {}
    for name, path in sources.items():
        text = path.read_text(encoding="utf-8")
        edges[name] = {target for target in IMPORT.findall(text) if target in sources}
    return edges


def test_modulos_esperados_existem() -> None:
    assert {
        "abi",
        "abi_gen",
        "c_model",
        "c_type",
        "c_writer",
        "emit",
        "errors",
        "main",
        "payload",
    } <= set(_sources())


def test_payload_e_folha_e_main_nao_e_importado() -> None:
    edges = _imports()

    assert edges["payload"] == set()
    assert edges["abi_gen"] == set()
    for name, targets in edges.items():
        if name != "main":
            assert "main" not in targets, f"{name} importa main"


def test_dag_sem_ciclos() -> None:
    edges = _imports()
    visiting: set[str] = set()
    done: set[str] = set()

    def visit(name: str) -> None:
        if name in done:
            return
        assert name not in visiting, f"ciclo de import em {name}"
        visiting.add(name)
        for target in edges[name]:
            visit(target)
        visiting.remove(name)
        done.add(name)

    for name in edges:
        visit(name)


@pytest.mark.parametrize("path", sorted(BACKEND.glob("*.lx")), ids=lambda path: path.name)
def test_fonte_passa_no_check_estrito(path: Path) -> None:
    result = run_cli("--check", str(path), cwd=ROOT)

    assert result.returncode == 0, result.stderr
