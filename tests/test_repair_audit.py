# SPDX-License-Identifier: MIT OR Apache-2.0
"""Testes da medição de reparo (sem rodar o corpus inteiro, para caber no `test-fast`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.repair_audit import (
    audit,
    by_code,
    first_errors,
    main,
    of_severity,
    paths_for,
    totals,
)


def test_audit_conta_help_e_fix_sem_somar_duas_vezes(tmp_path: Path) -> None:
    source = tmp_path / "prior.lx"
    source.write_text("val x: Int = 1.0\nprint(x)\n", encoding="utf-8")
    run = audit([source], "tmp")
    errors = of_severity(run.diags, "error")
    assert [diag.code for diag in errors] == ["E3001"]
    counted = totals(errors)
    assert counted.total == 1
    assert counted.repaired == sum(1 for diag in errors if diag.has_help or diag.has_fix)
    assert counted.missing == counted.total - counted.repaired


def test_primeiro_erro_e_um_por_arquivo(tmp_path: Path) -> None:
    """O fixture `self` do corpus gera E3003 e depois E3001; o primeiro é o que conta."""
    source = tmp_path / "self.lx"
    source.write_text(
        "class P {\n  var x: Int = 0\n  fn set(v: Int) -> Nil {\n    self.x = v\n  }\n}\n",
        encoding="utf-8",
    )
    run = audit([source], "tmp")
    assert len(of_severity(run.diags, "error")) >= 2
    firsts = first_errors(run)
    assert len(firsts) == 1
    assert firsts[0].code == "E3003"


def test_prior_bleed_esta_no_catalogo() -> None:
    """Todo código que um fixture de prior bleed espera precisa existir no catálogo."""
    run = audit(paths_for("prior-bleed"), "prior-bleed")
    assert run.files >= 1
    assert all(stat.documented for stat in by_code(run))


def test_cli_json_emite_o_envelope(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--set", "prior-bleed", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["label"] == "prior-bleed"
    assert payload["files"] >= 1
    assert payload["errors"]["total"] >= payload["files"]
