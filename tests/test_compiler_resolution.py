# SPDX-License-Identifier: MIT OR Apache-2.0
"""A resolução do compilador C é uma só (`native_build.compiler_binary`, issue #408).

O driver, o cache nativo, o runner de `lox test` e os helpers da suíte precisam da
mesma regra: `$CC` (um executável, sem flags) antes de cc/clang/gcc. Duas resoluções
divergentes fariam o probe e o build olharem compiladores diferentes — a classe de
bug que o #407 fechou no probe.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

from loxia import native_cache, test_runner
from loxia_core.native_build import compiler_binary

ROOT = Path(__file__).resolve().parents[1]

#: O único módulo autorizado a ler `$CC`/procurar o compilador C no PATH.
ALLOWED = ROOT / "loxia_core" / "native_build.py"
SCAN_ROOTS = (ROOT / "loxia", ROOT / "loxia_core", ROOT / "tests")
DUPLICATE_RESOLUTION = (
    re.compile(r"""shutil\.which\(\s*["'](?:cc|clang|gcc)["']"""),
    re.compile(r"""environ(?:\.get)?[\[\(]\s*["']CC["']"""),
)

needs_llvmlite = pytest.mark.skipif(
    importlib.util.find_spec("llvmlite") is None,
    reason="llvmlite não instalado; rode `uv sync --extra llvm`",
)


def _fake_compiler(tmp_path: Path, *, exit_code: int = 0) -> Path:
    fake = tmp_path / "fake-cc"
    fake.write_text(
        f"#!/bin/sh\necho 'fake cc 1.0'\nexit {exit_code}\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    return fake


def test_compiler_binary_prefers_cc_over_the_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = _fake_compiler(tmp_path)
    monkeypatch.setenv("CC", str(fake))
    monkeypatch.setattr("loxia_core.native_build.shutil.which", lambda name: f"/usr/bin/{name}")

    assert compiler_binary() == str(fake)


def test_compiler_binary_falls_back_to_path_and_reports_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CC", raising=False)
    monkeypatch.setattr(
        "loxia_core.native_build.shutil.which",
        lambda name: "/usr/bin/clang" if name == "clang" else None,
    )
    assert compiler_binary() == "/usr/bin/clang"

    monkeypatch.setattr("loxia_core.native_build.shutil.which", lambda name: None)
    assert compiler_binary() is None


def test_cache_and_runner_honor_cc(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = _fake_compiler(tmp_path)
    monkeypatch.setenv("CC", str(fake))

    assert native_cache._compiler() == str(fake)
    assert test_runner._compiler_identity() == f"{fake}\0fake cc 1.0"


@needs_llvmlite
def test_driver_honors_cc(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from loxia_core.backend.driver import _compiler

    fake = _fake_compiler(tmp_path)
    monkeypatch.setenv("CC", str(fake))

    assert _compiler() == str(fake)


def test_no_helper_resolves_the_c_compiler_on_its_own() -> None:
    offenders: list[str] = []
    for root in SCAN_ROOTS:
        for path in sorted(root.rglob("*.py")):
            if path in {ALLOWED, Path(__file__)}:
                continue
            source = path.read_text(encoding="utf-8")
            for pattern in DUPLICATE_RESOLUTION:
                if pattern.search(source):
                    offenders.append(f"{path.relative_to(ROOT)} ({pattern.pattern})")
    assert not offenders, "resolução de compilador C duplicada: " + ", ".join(offenders)
