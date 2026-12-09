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
MANIFEST = ROOT / "tests" / "c_backend" / "manifest.json"


def _ledger() -> dict[str, Any]:
    return c_coverage.load(LEDGER)


def test_ledger_atual_e_valido() -> None:
    assert c_coverage.problems(_ledger()) == []


def test_primeira_entrada_e_a_s1_sem_cobertura() -> None:
    first = c_coverage.entries(_ledger())[0]

    assert first["slice"] == "S1"
    assert first["measured"] is False
    assert first["cases_identical"] == 0
    assert first["refusals"] == 0
    assert first["constructs"] == 0
    assert first["cases_total"] > 0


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


def _measured(base: dict[str, Any], slice_name: str, identical: int) -> dict[str, Any]:
    entry = dict(base)
    entry["slice"] = slice_name
    entry["measured"] = True
    entry["commit"] = "abc1234"
    entry["corpus_hash"] = "704107bd127a7ed708e8955820a6fdc14d1ca3765cb759ed14cb631febd7e816"
    entry["cases_identical"] = identical
    entry["cases_emitted"] = identical
    entry["front_end"] = 0
    entry["refusals"] = entry["cases_total"] - identical
    entry["constructs"] = 17 if identical else 0
    return entry


def test_check_falha_quando_a_cobertura_regride(tmp_path: Path) -> None:
    ledger = _ledger()
    first = _measured(c_coverage.entries(ledger)[0], "S2", 10)
    regressed = _measured(first, "S3", 5)
    broken = {"version": 1, "entries": [first, regressed]}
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


def test_entrada_nao_objeto_falha_aberto(tmp_path: Path) -> None:
    ledger = _ledger()
    broken = {"version": 1, "entries": [c_coverage.entries(ledger)[0], "garbage", 42]}
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps(broken), encoding="utf-8")

    found = c_coverage.problems(c_coverage.load(path))

    assert found and "not an object" in found[0]


def test_entrada_medida_sem_commit_ou_hash_e_erro(tmp_path: Path) -> None:
    base = dict(c_coverage.entries(_ledger())[0])
    entry = _measured(base, "S2", 10)
    entry["commit"] = ""
    entry["corpus_hash"] = ""
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({"version": 1, "entries": [entry]}), encoding="utf-8")

    found = c_coverage.problems(c_coverage.load(path))

    assert any("needs a commit" in item for item in found)
    assert any("needs a corpus_hash" in item for item in found)


def test_entrada_nao_medida_nao_pode_reivindicar_cobertura(tmp_path: Path) -> None:
    entry = dict(c_coverage.entries(_ledger())[0])
    entry["cases_identical"] = 10
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({"version": 1, "entries": [entry]}), encoding="utf-8")

    found = c_coverage.problems(c_coverage.load(path))

    assert any("unmeasured entry cannot claim coverage" in item for item in found)


def test_cases_emitted_nao_pode_passar_de_identical(tmp_path: Path) -> None:
    entry = _measured(dict(c_coverage.entries(_ledger())[0]), "S2", 10)
    entry["cases_emitted"] = 11
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({"version": 1, "entries": [entry]}), encoding="utf-8")

    assert any("cases_emitted" in item for item in c_coverage.problems(c_coverage.load(path)))


def test_divergencia_em_entrada_limpa_e_erro(tmp_path: Path) -> None:
    ledger = _ledger()
    entry = dict(c_coverage.entries(ledger)[0])
    entry["divergences"] = 1
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps({"version": 1, "entries": [entry]}), encoding="utf-8")

    assert any("divergences" in item for item in c_coverage.problems(c_coverage.load(path)))


def test_manifesto_bate_com_a_ultima_entrada() -> None:
    """O `make c-check` barato: schema, cobertura e manifesto sem recompilar o corpus.

    Não reemite os casos: o `c-ledger` (CI) é quem refaz a medição. Aqui só se prova que o
    manifesto é o da última entrada medida (contagem e paths existentes), então um commit
    só de docs/testes não exige outra passada de 15 min.
    """
    latest = c_coverage.entries(_ledger())[-1]
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    cases = manifest["cases"]

    assert manifest["schema_version"] == 1
    assert isinstance(cases, dict)
    assert len(cases) == latest["cases_emitted"]
    assert latest["cases_identical"] == latest["cases_emitted"] + latest.get("front_end", 0)
    for case, digest in cases.items():
        assert case.startswith("tests/cases/"), case
        assert (ROOT / case).is_file(), case
        assert len(digest) == 64, case
        assert all(character in "0123456789abcdef" for character in digest), case
