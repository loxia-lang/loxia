# SPDX-License-Identifier: MIT OR Apache-2.0
"""Estrutura do compilador F4 em Loxia: módulos, ciclo declarado e check estrito.

O emissor nasceu em um único `emit.lx` e cresceu por fatias até ~9.4k linhas, todas as
fatias editando o mesmo arquivo. A composição atual separa estado/tipos/coerções
(folhas) dos domínios de emissão. A emissão é mutuamente recursiva por construção
(`emitExpr` → `emitCall` → `emitFunctionBody` → `emitStmt` → `emitExpr`), então o ciclo
é **declarado** em `CYCLE`, como no THIR eval (ADR-0164/ADR-0165); tipos vivem fora
dele, em `emit_state`.

Estas guardas impedem que o `emit.lx` volte a ser um depósito e que um ciclo novo
apareça fora do conjunto declarado.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.inprocess import run_cli

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "loxia_core" / "c_backend"
IMPORT = re.compile(r"^from ([A-Za-z_][A-Za-z0-9_]*) import", re.MULTILINE)

# Módulos que trocam funções mutuamente recursivas. O estado (`emit_state`) e os
# helpers puros ficam fora do ciclo; um tipo novo dentro dele é erro de composição.
CYCLE = frozenset(
    {
        "emit",
        "emit_classes",
        "emit_enums",
        "emit_exceptions",
        "emit_functions",
        "emit_host",
        "emit_interfaces",
        "emit_statements",
    }
)

MODULES = frozenset(
    {
        "abi",
        "abi_gen",
        "c_model",
        "c_type",
        "c_writer",
        "emit",
        "emit_builtins",
        "emit_classes",
        "emit_coerce",
        "emit_containers",
        "emit_enums",
        "emit_exceptions",
        "emit_functions",
        "emit_generics",
        "emit_host",
        "emit_interfaces",
        "emit_module",
        "emit_ops",
        "emit_state",
        "emit_statements",
        "emit_support",
        "emit_types",
        "errors",
        "main",
        "payload",
    }
)

# Orçamento de manutenção: um módulo que passe disso deve ser dividido, não engrossado.
EMIT_LIMIT = 4_000
MODULE_LIMIT = 1_300


def _sources() -> dict[str, Path]:
    return {path.stem: path for path in sorted(BACKEND.glob("*.lx"))}


def _imports() -> dict[str, set[str]]:
    sources = _sources()
    edges: dict[str, set[str]] = {}
    for name, path in sources.items():
        text = path.read_text(encoding="utf-8")
        edges[name] = {target for target in IMPORT.findall(text) if target in sources}
    return edges


def _components(edges: dict[str, set[str]]) -> list[set[str]]:
    """SCCs (Tarjan): a comparação com `CYCLE` é o contrato da composição."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    counter = [0]
    components: list[set[str]] = []

    def visit(name: str) -> None:
        index[name] = low[name] = counter[0]
        counter[0] += 1
        stack.append(name)
        on_stack.add(name)
        for target in edges[name]:
            if target not in index:
                visit(target)
                low[name] = min(low[name], low[target])
            elif target in on_stack:
                low[name] = min(low[name], index[target])
        if low[name] == index[name]:
            component: set[str] = set()
            while True:
                member = stack.pop()
                on_stack.remove(member)
                component.add(member)
                if member == name:
                    break
            components.append(component)

    for name in edges:
        if name not in index:
            visit(name)
    return components


def test_modulos_esperados_existem() -> None:
    assert set(_sources()) >= MODULES


def test_payload_e_abi_gen_sao_folhas_e_main_nao_e_importado() -> None:
    edges = _imports()

    assert edges["payload"] == set()
    assert edges["abi_gen"] == set()
    for name, targets in edges.items():
        if name != "main":
            assert "main" not in targets, f"{name} importa main"


def test_o_unico_ciclo_e_o_declarado() -> None:
    edges = _imports()
    cycles = {frozenset(item) for item in _components(edges) if len(item) > 1}

    assert cycles == {CYCLE}, (
        "o grafo de imports mudou: declare o novo ciclo em CYCLE ou quebre a aresta; "
        f"ciclos encontrados: {sorted(sorted(item) for item in cycles)}"
    )


def test_estado_e_helpers_puros_nao_entram_no_ciclo() -> None:
    edges = _imports()
    leaves = {"emit_state", "emit_support", "emit_types", "emit_coerce", "emit_ops"}

    assert not (edges["emit_state"] & CYCLE)
    for name in leaves - {"emit_state"}:
        assert name not in CYCLE
        assert not (edges[name] & CYCLE), f"{name} importa um módulo do ciclo"


def test_orcamento_de_linhas() -> None:
    sources = _sources()

    assert len(sources["emit"].read_text(encoding="utf-8").splitlines()) <= EMIT_LIMIT
    for name, path in sources.items():
        if not name.startswith("emit_"):
            continue
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines <= MODULE_LIMIT, f"{path.name} tem {lines} linhas; divida o domínio"


@pytest.mark.parametrize("path", sorted(BACKEND.glob("*.lx")), ids=lambda path: path.name)
def test_fonte_passa_no_check_estrito(path: Path) -> None:
    result = run_cli("--check", str(path), cwd=ROOT)

    assert result.returncode == 0, result.stderr
