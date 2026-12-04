# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contrato do ledger de cobertura do compilador F4 (ADR-0171/ADR-0173).

O ledger é a memória entre sessões: a fatia seguinte lê `tests/c_backend/coverage.json` para
saber o que já é emitido, e a monotonicidade impede que uma fatia derrube cobertura sem que
isso apareça como regressão. O schema é validado aqui, não no tool: o tool é o comando, o
teste é o gate.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from tools import c_coverage

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "tests" / "c_backend" / "coverage.json"


def _ledger() -> dict[str, Any]:
    return c_coverage.load(LEDGER)


def test_ledger_atual_e_valido() -> None:
    assert c_coverage.problems(_ledger()) == []


def test_primeira_entrada_e_a_s1_sem_cobertura() -> None:
    first = c_coverage.entries(_ledger())[0]

    assert first["slice"] == "S1"
    assert first["cases_identical"] == 0
    assert first["refusals"] == first["cases_total"]
    assert first["constructs"] == 0


def test_comando_imprime_a_tabela() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "c_coverage.py")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "slice" in result.stdout
    assert "S1" in result.stdout


def test_check_falha_quando_a_cobertura_regride(tmp_path: Path) -> None:
    ledger = _ledger()
    first = dict(c_coverage.entries(ledger)[0])
    second = dict(first)
    second["slice"] = "S2"
    second["cases_identical"] = 10
    second["refusals"] = second["cases_total"] - 10
    regressed = dict(first)
    regressed["slice"] = "S3"
    regressed["cases_identical"] = 5
    regressed["refusals"] = regressed["cases_total"] - 5
    broken = {"version": 1, "entries": [first, second, regressed]}
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps(broken), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "c_coverage.py"), "--ledger", str(path), "--check"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 1
    assert "regressed" in result.stderr


def test_divergencia_em_entrada_limpa_e_erro(tmp_path: Path) -> None:
    ledger = _ledger()
    entry = dict(c_coverage.entries(ledger)[0])
    entry["divergences"] = 1
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({"version": 1, "entries": [entry]}), encoding="utf-8")

    assert any("divergences" in item for item in c_coverage.problems(c_coverage.load(path)))
