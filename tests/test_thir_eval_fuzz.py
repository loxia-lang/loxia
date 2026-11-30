# SPDX-License-Identifier: MIT OR Apache-2.0
"""Testes rápidos do mutador e do minimizador do fuzz (ADR-0159 §8)."""

from __future__ import annotations

import random

from tests.thir_eval_fuzz import _mutate, minimize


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
