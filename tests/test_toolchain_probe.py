# SPDX-License-Identifier: MIT OR Apache-2.0
"""O probe da toolchain do harness honra `$CC` (ADR-0131/ADR-0152).

O driver e o cache escolhem o compilador por `$CC` antes de cc/clang/gcc, e o `$CC` entra
na identidade do cache. Se o probe do harness ignorasse `$CC`, `CC=/bin/false` (o comando
que simula o job Unit sem link nativo) diria "toolchain ok" e os testes falhariam dentro
do build em vez de pular.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.thir_support import missing_toolchain

needs_llvmlite = pytest.mark.skipif(
    importlib.util.find_spec("llvmlite") is None,
    reason="llvmlite não instalado; rode `uv sync --extra llvm`",
)


@pytest.fixture(autouse=True)
def _clear_cache() -> Iterator[None]:
    missing_toolchain.cache_clear()
    yield
    missing_toolchain.cache_clear()


@needs_llvmlite
def test_probe_honors_a_cc_that_is_not_a_compiler(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fake = tmp_path / "not-a-compiler"
    fake.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("CC", str(fake))

    reason = missing_toolchain()

    assert reason is not None
    assert str(fake) in reason


@needs_llvmlite
def test_probe_reports_a_cc_that_cannot_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    missing = tmp_path / "does-not-exist"
    monkeypatch.setenv("CC", str(missing))

    reason = missing_toolchain()

    assert reason is not None
    assert "não executou" in reason


@needs_llvmlite
def test_probe_reports_a_cc_that_exits_zero_without_an_artifact(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    impostor = tmp_path / "impostor"
    impostor.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    impostor.chmod(0o755)
    monkeypatch.setenv("CC", str(impostor))

    reason = missing_toolchain()

    assert reason is not None
    assert "não produziu o probe" in reason
