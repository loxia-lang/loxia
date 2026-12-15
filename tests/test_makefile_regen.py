# SPDX-License-Identifier: MIT OR Apache-2.0
"""`make regen` cobre todo artefato gerado, e cada artefato tem uma receita só.

Sem essa guarda, um escritor novo entra no Makefile, `make regen` continua "verde" e a
árvore fica suja depois do comando que deveria deixá-la limpa — foi assim que cinco
manifestos de snapshot passaram a exigir comandos que a documentação não citava.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAKEFILE = ROOT / "Makefile"

TARGET = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*):")
# Grava artefato derivado: `--write` (docs, schemas, kernel) ou `--update` (snapshots).
WRITER = re.compile(r"--(?:write|update)\b")

# Escrevem arquivo mas não são derivação: medir e subir piso é decisão, não regeneração.
# `make regen` não pode tocá-los (ADR-0133: baseline atualizado esconde regressão).
NAO_DERIVADOS = {
    "baseline": "benchmark: regravar esconde regressão (ADR-0133)",
    "bench-check-baseline": "benchmark do --check: regravar esconde regressão (CHK-HRD.8)",
    "coverage-update": "sobe os pisos a partir da medição",
    "coverage-update-backend": "idem, para o backend",
}


def _recipes() -> dict[str, list[str]]:
    recipes: dict[str, list[str]] = {}
    current: str | None = None
    for line in MAKEFILE.read_text(encoding="utf-8").splitlines():
        match = TARGET.match(line)
        if match:
            current = match.group(1)
            recipes[current] = []
        elif line.startswith("\t") and current is not None:
            recipes[current].append(line.strip())
        elif line.strip() and not line.startswith("#"):
            current = None
    return recipes


def _encadeados(recipe: list[str]) -> set[str]:
    """Alvos chamados por sub-make (`@$(MAKE) --no-print-directory alvo`)."""
    alvos: set[str] = set()
    for line in recipe:
        tokens = line.split()
        if tokens and tokens[0].lstrip("@-+") == "$(MAKE)" and len(tokens) > 1:
            alvos.add(tokens[-1])
    return alvos


def _alcancaveis(recipes: dict[str, list[str]], raiz: str = "regen") -> set[str]:
    vistos: set[str] = set()
    pilha = [raiz]
    while pilha:
        alvo = pilha.pop()
        if alvo in vistos or alvo not in recipes:
            continue
        vistos.add(alvo)
        pilha.extend(_encadeados(recipes[alvo]))
    return vistos


def _escritores(recipes: dict[str, list[str]]) -> set[str]:
    return {alvo for alvo, recipe in recipes.items() if any(WRITER.search(line) for line in recipe)}


def test_regen_existe_e_e_phony() -> None:
    makefile = MAKEFILE.read_text(encoding="utf-8")
    assert "regen:" in makefile
    phony = next(line for line in makefile.splitlines() if line.startswith(".PHONY:"))
    assert " regen " in f"{phony} "


def test_regen_cobre_todo_escritor() -> None:
    recipes = _recipes()
    alcancaveis = _alcancaveis(recipes)
    faltando = sorted(_escritores(recipes) - alcancaveis - set(NAO_DERIVADOS))
    assert not faltando, (
        f"{faltando} gravam artefato e não são alcançados por `make regen`; "
        "encadeie-os no alvo `regen` ou declare em NAO_DERIVADOS por que não são derivação"
    )


def test_regen_nao_encadeia_medicao() -> None:
    recipes = _recipes()
    medindo = set(NAO_DERIVADOS) & _alcancaveis(recipes)
    assert not medindo, (
        f"`make regen` encadeia {sorted(medindo)}, que medem em vez de derivar; "
        "regravar o baseline ou subir piso de cobertura não pode ser efeito colateral"
    )


def test_allowlist_nao_fica_obsoleta() -> None:
    sumiram = sorted(set(NAO_DERIVADOS) - set(_recipes()))
    assert not sumiram, f"alvos em NAO_DERIVADOS não existem mais: {sumiram}"


def test_cada_artefato_tem_uma_receita() -> None:
    vistos: dict[str, str] = {}
    repetidos: list[str] = []
    for alvo, recipe in _recipes().items():
        for line in recipe:
            if not WRITER.search(line):
                continue
            anterior = vistos.setdefault(line, alvo)
            if anterior != alvo:
                repetidos.append(f"{line!r} em {anterior} e {alvo}")
    assert not repetidos, (
        "a mesma receita de geração aparece em dois alvos; encadeie um no outro: "
        + "; ".join(repetidos)
    )
