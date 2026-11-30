# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contrato do snapshot `--status` do fuzz (T0 do loxia-tui)."""

from __future__ import annotations

import json
import time
from pathlib import Path

from tests.thir_eval_fuzz import _write_status


def test_status_snapshot_is_atomic_and_relative(tmp_path: Path) -> None:
    path = tmp_path / "status.json"
    ok = _write_status(
        path,
        state="running",
        start=time.monotonic(),
        duration=60,
        seed=7,
        cases=12,
        checked=9,
        divergences=1,
        last_case="tests/cases/operators.lx",
        last_kind="divergence",
    )

    assert ok is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema"] == 1
    assert data["campaign"] == "thir-eval-fuzz"
    assert data["state"] == "running"
    assert data["duration_s"] == 60
    assert isinstance(data["elapsed_s"], int) and data["elapsed_s"] >= 0
    assert data["seed"] == 7
    assert data["cases"] == 12
    assert data["checked"] == 9
    assert data["divergences"] == 1
    assert data["last_case"] == "tests/cases/operators.lx"
    assert data["last_kind"] == "divergence"
    assert data["rate"] >= 0
    assert not (tmp_path / "status.json.tmp").exists()
