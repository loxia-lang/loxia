# SPDX-License-Identifier: MIT OR Apache-2.0
"""Schema do ledger de soak do THIR eval (ADR-0159 §7, F3/#284).

O ledger é append-only e versionado: uma entrada por corrida de paridade (ou campanha
de fuzz), com commit/hashes e contagens por bloco/categoria. O portão G2 conta os dias
`soak: true` consecutivos sem divergência; a janela só começa no S8.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from tests.thir_eval_parity import (
    LEDGER_SCHEMA_VERSION,
    append_ledger,
    pass_equals_total,
    soak_days,
)

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "tests/thir_eval/soak.json"
HEX40 = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
OUTCOMES = ("pass", "divergence", "gap", "internal", "skip")
REQUIRED = {
    "run_id",
    "kind",
    "date",
    "commit",
    "corpus_hash",
    "engine_hash",
    "soak",
    "divergences",
}


def _entries() -> list[dict[str, Any]]:
    document = json.loads(LEDGER.read_text(encoding="utf-8"))
    assert document["schema_version"] == LEDGER_SCHEMA_VERSION
    entries = document["entries"]
    assert isinstance(entries, list) and entries
    return entries


def test_ledger_schema() -> None:
    entries = _entries()
    run_ids: set[str] = set()
    for entry in entries:
        assert set(entry) >= REQUIRED, entry.get("run_id")
        run_id = entry["run_id"]
        assert isinstance(run_id, str) and run_id not in run_ids
        run_ids.add(run_id)
        assert entry["kind"] in {"parity", "fuzz"}
        date.fromisoformat(str(entry["date"]))
        assert HEX40.match(str(entry["commit"])), entry["commit"]
        assert HEX64.match(str(entry["corpus_hash"])), entry["corpus_hash"]
        assert HEX64.match(str(entry["engine_hash"])), entry["engine_hash"]
        assert isinstance(entry["soak"], bool)
        assert isinstance(entry["divergences"], list)

        if entry["kind"] == "parity":
            counts = entry["counts"]
            assert isinstance(counts, dict)
            total = counts["total"]
            assert isinstance(total, int) and total > 0
            by_outcome = counts["by_outcome"]
            assert isinstance(by_outcome, dict) and set(by_outcome) == set(OUTCOMES)
            assert sum(by_outcome.values()) == total
            by_block = counts["by_block"]
            assert isinstance(by_block, dict)
            assert sum(sum(block.values()) for block in by_block.values()) == total
            by_category = counts["by_category"]
            assert isinstance(by_category, dict)
            assert sum(by_category.values()) == total
            if entry["soak"]:
                assert not entry["divergences"]
                assert by_outcome["pass"] == total
        else:
            assert isinstance(entry["seed"], int)
            assert isinstance(entry["duration_s"], int) and entry["duration_s"] > 0
            assert isinstance(entry["cases"], int) and entry["cases"] >= 0
            assert isinstance(entry["checked"], int) and entry["checked"] >= 0
            # Aditivo (schema 1): entradas antigas não têm o orçamento por caso; das
            # novas, o campo tem que bater com o `--timeout` da campanha.
            if "timeout" in entry:
                assert isinstance(entry["timeout"], int) and entry["timeout"] > 0
        if "ref" in entry:
            assert isinstance(entry["ref"], str) and entry["ref"]
        if "mutator" in entry:
            assert entry["mutator"] in {"text", "ast", "both", "replay"}
        if "roots" in entry:
            assert isinstance(entry["roots"], int) and entry["roots"] >= 0
        for item in entry["divergences"]:
            if "signature" in item:
                assert isinstance(item["signature"], str) and item["signature"]


def _entry(
    day: str,
    *,
    soak: bool = True,
    total: int = 2,
    passed: int = 2,
    corpus: str = "a" * 64,
    engine: str = "b" * 64,
    divergences: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "kind": "parity",
        "date": day,
        "soak": soak,
        "corpus_hash": corpus,
        "engine_hash": engine,
        "counts": {"total": total, "by_outcome": {"pass": passed, "skip": total - passed}},
        "divergences": divergences or [],
    }


def test_soak_days_consecutivos() -> None:
    """A produção conta a streak final dos mesmos hashes (não a maior streak)."""
    assert soak_days([_entry("2026-01-01"), _entry("2026-01-02")]) == 2
    assert soak_days([_entry("2026-01-01"), _entry("2026-01-03")]) == 1
    assert soak_days([_entry("2026-01-01", soak=False)]) == 0
    assert soak_days([_entry("2026-01-01"), _entry("2026-01-02", divergences=[{"case": "x"}])]) == 1
    # buraco no meio: a streak final recomeça no último dia
    assert soak_days([_entry("2026-01-01"), _entry("2026-01-02"), _entry("2026-01-04")]) == 1
    # hash novo no dia 3: só a corrida do hash mais recente conta
    assert (
        soak_days(
            [
                _entry("2026-01-01"),
                _entry("2026-01-02"),
                _entry("2026-01-03", engine="c" * 64),
            ]
        )
        == 1
    )
    assert soak_days([_entry("2026-01-01", total=2, passed=1)]) == 0


def test_pass_equals_total_exige_total_positivo() -> None:
    """Um dia vazio (`total: 0, pass: 0`) não é dia limpo (#345)."""
    assert not pass_equals_total({"counts": {"total": 0, "by_outcome": {"pass": 0}}})
    assert not pass_equals_total({"counts": {"total": 0}})
    assert not pass_equals_total({"counts": {"total": 2, "by_outcome": {"pass": 1}}})
    assert pass_equals_total({"counts": {"total": 2, "by_outcome": {"pass": 2}}})


def test_append_ledger_atomico(tmp_path: Path) -> None:
    path = tmp_path / "soak.json"
    base: dict[str, Any] = {
        "kind": "parity",
        "date": "2026-11-30",
        "commit": "a" * 40,
        "corpus_hash": "b" * 64,
        "engine_hash": "c" * 64,
        "soak": False,
        "counts": {
            "total": 1,
            "by_outcome": {name: int(name == "pass") for name in OUTCOMES},
            "by_block": {"avaliador": {name: int(name == "pass") for name in OUTCOMES}},
            "by_category": {"normal": 1},
        },
        "divergences": [],
    }

    first = append_ledger(path, dict(base))
    second = append_ledger(path, dict(base))

    assert first.endswith("-001")
    assert second.endswith("-002")
    document = json.loads(path.read_text(encoding="utf-8"))
    assert [entry["run_id"] for entry in document["entries"]] == [first, second]


def test_append_ledger_recusa_soak_com_skip(tmp_path: Path) -> None:
    path = tmp_path / "soak.json"
    entry: dict[str, Any] = {
        "kind": "parity",
        "date": "2026-11-30",
        "commit": "a" * 40,
        "corpus_hash": "b" * 64,
        "engine_hash": "c" * 64,
        "soak": True,
        "counts": {
            "total": 2,
            "by_outcome": {"pass": 1, "skip": 1, "divergence": 0, "gap": 0, "internal": 0},
        },
        "divergences": [],
    }

    with pytest.raises(ValueError, match="pass == total"):
        append_ledger(path, entry)

    assert not path.exists()


def test_append_ledger_recusa_segundo_soak_no_mesmo_dia(tmp_path: Path) -> None:
    path = tmp_path / "soak.json"
    entry: dict[str, Any] = {
        "kind": "parity",
        "date": "2026-11-30",
        "commit": "a" * 40,
        "ref": "soak",
        "corpus_hash": "b" * 64,
        "engine_hash": "c" * 64,
        "soak": True,
        "counts": {"total": 1, "by_outcome": {"pass": 1, "skip": 0}},
        "divergences": [],
    }

    append_ledger(path, dict(entry))

    with pytest.raises(ValueError, match="already exists"):
        append_ledger(path, {**entry, "commit": "d" * 40})

    # um dia limpo diferente continua aceito
    append_ledger(path, {**entry, "date": "2026-12-01", "commit": "e" * 40})
