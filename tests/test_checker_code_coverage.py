# SPDX-License-Identifier: MIT OR Apache-2.0
"""CHK-HRD.5 (#532): every checker diagnostic code is emitted by a case.

The expected set comes from `Code`/`CODE_PHASE`, never from a hand-written list. The
golden corpus is checked in-process with `Loxia.check`; codes the corpus never emits
have minimal explicit sources here, and the two engine refusal codes (`E3021`/`E3022`)
are covered through the in-process `Loxia.run` path. A new `Phase.CHECKER` code without
a case fails `test_every_checker_code_is_emitted`.
"""

from __future__ import annotations

import contextlib
import io

import pytest

import loxia.engine as engine_module
from loxia.engine import Loxia
from loxia_core.diagnostics.codes import CODE_PHASE, Code
from loxia_core.diagnostics.diagnostic import Phase
from loxia_core.execution.primitives import API_LAYERS
from loxia_core.loader.module_cache import ModuleCache
from tests.runner import CASES_DIR, ROOT, requirements

CHECKER_CODES: frozenset[Code] = frozenset(
    code for code, phase in CODE_PHASE.items() if phase is Phase.CHECKER
)

# Justified exceptions: `E3000` is the reserved generic semantic-error family and has
# no checker path by design (`CODE_DESCRIPTIONS`; see
# `test_checker_never_uses_the_semantic_error_fallback` in `test_checker_diagnostics.py`).
EXCEPTIONS: dict[Code, str] = {
    Code.SEMANTIC_ERROR: (
        "reserved generic fallback (E3000); no checker path emits it "
        "(see test_checker_never_uses_the_semantic_error_fallback)"
    ),
}

# Minimal sources for checker codes that the golden corpus does not emit.
EXPLICIT_CASES: dict[Code, str] = {
    Code.INVALID_MAP: "val m: Map[Float, Int] = {}\n",
    Code.GENERIC_INFERENCE: "fn id[T](x: T) -> T { return x }\nval f: fn(Int) -> Int = id\n",
    Code.GENERIC_UNSUPPORTED: "enum E[T] { A }\nprint(E.A)\n",
    Code.INVALID_OVERRIDE: (
        "interface I { fn f() -> Int }\n"
        "interface J { fn f() -> String }\n"
        "fn use[T: I + J](x: T) -> Int { return x.f() }\n"
    ),
    Code.MATH_ARGUMENT: 'val x = math.abs("1")\n',
    Code.TYPE_ARGUMENTS: "fn f[T](x: T[Int]) -> T { return x }\n",
    Code.UNREACHABLE_MATCH: (
        "enum E { A }\nfn f(e: E) -> Int {\n  return match e { E.A => 1, E.A => 2 }\n}\n"
    ),
    Code.DECLARATION_ORDER: "class Sub(Base) {}\nclass Base {}\n",
}


def _checker_codes(lox: Loxia) -> set[Code]:
    return {
        item.code
        for item in lox.reporter.batch().diagnostics
        if item.phase is Phase.CHECKER and item.code in CHECKER_CODES
    }


def _check_source(source: str) -> set[Code]:
    lox = Loxia(max_errors=0)
    lox.use_file("code_coverage.lx")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        lox.check(source, emit=False)
    return _checker_codes(lox)


def _run_source(source: str) -> set[Code]:
    lox = Loxia()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        lox.run(source)
    return _checker_codes(lox)


def _corpus_checker_codes() -> tuple[set[Code], int]:
    cache = ModuleCache()
    codes: set[Code] = set()
    checked = 0
    for path in sorted(CASES_DIR.rglob("*.lx")):
        source = path.read_text(encoding="utf-8")
        if requirements(source):
            continue
        checked += 1
        key = path.relative_to(ROOT).as_posix()
        lox = Loxia(max_errors=0)
        lox.use_file(key, module_root=path.resolve().parent)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            lox.check(source, emit=False, module_cache=cache)
        codes |= _checker_codes(lox)
    return codes, checked


def test_every_checker_code_is_emitted(monkeypatch: pytest.MonkeyPatch) -> None:
    corpus_codes, checked = _corpus_checker_codes()
    assert checked >= 100, f"corpus scan checked only {checked} files"

    explicit_codes: set[Code] = set()
    failures: list[str] = []
    for code, source in sorted(EXPLICIT_CASES.items(), key=lambda item: item[0].value):
        emitted = _check_source(source)
        explicit_codes |= emitted
        if code not in emitted:
            failures.append(f"{code.name} ({code.value}) not emitted by {source!r}")
    assert failures == [], "explicit checker cases did not emit their code:\n" + "\n".join(failures)

    monkeypatch.setitem(API_LAYERS, "coverage.nativeFn", "native-only")
    engine_codes = _run_source("print(1)\ncoverage.nativeFn()\n")
    monkeypatch.setattr(engine_module, "cargo_binary", lambda: None)
    engine_codes |= _run_source('print(1)\nregex_engine.compile("a", 0, 0)\n')
    expected_engine = {Code.INTERPRETER_UNSUPPORTED, Code.TOOLCHAIN_MISSING}
    missing_engine = sorted(expected_engine - engine_codes, key=lambda code: code.value)
    assert missing_engine == [], "engine refusal paths did not emit: " + ", ".join(
        f"{code.name} ({code.value})" for code in missing_engine
    )

    covered = corpus_codes | explicit_codes | engine_codes
    declared = set(EXCEPTIONS)
    assert declared <= CHECKER_CODES, "declared exceptions are not checker codes: " + ", ".join(
        sorted(code.name for code in declared - CHECKER_CODES)
    )
    stale = declared & covered
    assert not stale, (
        "declared exceptions are emitted now; remove them from EXCEPTIONS: "
        + ", ".join(sorted(code.name for code in stale))
    )
    missing = sorted(CHECKER_CODES - covered - declared, key=lambda code: code.value)
    assert missing == [], (
        "checker codes without a case (add a corpus case or an explicit source): "
        + ", ".join(f"{code.name} ({code.value})" for code in missing)
    )


def test_declared_exceptions_have_reasons() -> None:
    assert set(EXCEPTIONS) <= CHECKER_CODES
    for code, reason in EXCEPTIONS.items():
        assert reason.strip(), f"{code.name} exception needs a reason"
