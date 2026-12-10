# SPDX-License-Identifier: MIT OR Apache-2.0
"""O corpus de *prior bleed* declara o código que a linguagem emite hoje.

O teste compara a **tupla de códigos de erro**, nunca a mensagem: é o que sobrevive a uma
mudança de redação, a um `help` novo ou a um `fixes[]` novo, e é o que o F6 (checker Loxia)
precisa reproduzir. Mudar a aceitação de um programa destes é mudança de comportamento e
obriga a atualizar o fixture de propósito — que é exatamente o alarme que se quer ter.
"""

from __future__ import annotations

import json

import pytest

from tests.inprocess import run_cli
from tests.prior_bleed import PRIOR_BLEED_DIR, Case, cases

CASES: tuple[Case, ...] = cases()
IDS: list[str] = [case.name for case in CASES]


def _errors(envelope: dict[str, object]) -> tuple[str, ...]:
    diagnostics = envelope.get("diagnostics")
    assert isinstance(diagnostics, list)
    codes: list[str] = []
    for item in diagnostics:
        assert isinstance(item, dict)
        if item.get("severity") == "error":
            codes.append(str(item.get("code")))
    return tuple(codes)


def test_todo_arquivo_do_diretorio_declara_codigos() -> None:
    """Nenhum `.lx` solto: arquivo no diretório sem `# expect code:` é erro de fixture."""
    assert CASES, "o corpus de prior bleed está vazio"
    found = {path.name for path in PRIOR_BLEED_DIR.glob("*.lx")}
    assert found == {case.path.name for case in CASES}


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_explica_o_prior(case: Case) -> None:
    assert case.prior, f"{case.path.name}: falta a linha `# Prior:` com a confusão de origem"


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_codigos_emitidos(case: Case) -> None:
    result = run_cli("check", "--json", str(case.path))
    assert result.returncode == 65, result.stderr
    assert _errors(json.loads(result.stdout)) == case.codes
