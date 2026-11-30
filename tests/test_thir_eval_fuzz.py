# SPDX-License-Identifier: MIT OR Apache-2.0
"""Testes do mutador/minimizador e do modo `--jobs` do fuzz (ADR-0159 §8)."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from tests.thir_eval_fuzz import (
    _mutate,
    main,
    minimize,
    shard_seed,
    split_max_cases,
)
from tests.thir_eval_parity import EXIT_OK
from tests.thir_support import missing_toolchain


def test_mutacao_deterministica() -> None:
    source = "val a = 1\nprint(a + 2)\n"

    first = _mutate(source, random.Random(7))
    second = _mutate(source, random.Random(7))

    assert first is not None and second is not None
    assert first == second
    assert first[0] != source


def test_minimize_preserva_falha() -> None:
    source = "val a = 1\nval b = 2\nprint(boom)\n"

    minimized = minimize(source, lambda text: "boom" in text, max_attempts=20)

    assert "boom" in minimized
    assert "val a" not in minimized
    assert "val b" not in minimized


def test_shard_seed_e_divisao_de_max_cases() -> None:
    assert shard_seed(0, 0) == 0
    assert shard_seed(0, 2) == 200_006
    assert split_max_cases(0, 4) == 0
    assert split_max_cases(4, 4) == 1
    assert split_max_cases(10, 4) == 3


def test_jobs_zero_e_erro_de_uso() -> None:
    with pytest.raises(SystemExit):
        main(["--jobs", "0"])


@pytest.mark.slow
def test_jobs_agrega_shards_e_ledger(tmp_path: Path) -> None:
    if missing_toolchain() is not None:
        pytest.skip("no native toolchain")
    ledger = tmp_path / "ledger.json"
    code = main(
        [
            "--jobs",
            "2",
            "--max-cases",
            "2",
            "--duration",
            "1",
            "--timeout",
            "5",
            "--progress",
            "0",
            "--out",
            str(tmp_path / "out"),
            "--ledger",
            str(ledger),
        ]
    )

    assert code == EXIT_OK
    entry = json.loads(ledger.read_text(encoding="utf-8"))["entries"][-1]
    assert entry["jobs"] == 2
    assert entry["cases"] >= 2
    assert entry["divergences"] == []
