# SPDX-License-Identifier: MIT OR Apache-2.0
"""Fuzzing determinístico do checker com `hypothesis` (CHK-HRD.7, #533).

Duas propriedades:

- programas gerados bem tipados e totais devem ser aceitos pelo `--check` estrito
  e, com `LOX_TYPE_INSTRUMENT=1`, executar no tree-walk sem falha de instrumentação;
- a mutação de tokens de programas-semente nunca pode levantar exceção Python
  (o parse pode falhar; o contrato é o checker/resolver não estourar).

O gerador/mutador compartilhado mora em `fuzz/checker_cases.py` e o alvo
coverage-guided em `fuzz/fuzz_checker.py`.
"""

from __future__ import annotations

import contextlib
import io
import os
import random
from collections.abc import Iterator
from contextlib import contextmanager

from hypothesis import given, settings
from hypothesis import strategies as st

from fuzz.cast_cases import (
    CAST_ALIAS_KINDS,
    CAST_CONTAINER_KINDS,
    GENERIC_CAST_POSITIONS,
    GENERIC_CAST_SOURCES,
    NATIVE_MEMBER_NAMES,
    NATIVE_MEMBER_STYLES,
    NATIVE_REFINEMENT_KINDS,
    SPECIAL_GENERATORS,
    generate_cast_alias_program,
    generate_generic_cast_program,
    generate_native_member_program,
    generate_native_pure_refinement_program,
    generate_special_program,
    generate_user_iterator_write_program,
)
from fuzz.checker_cases import (
    SEED_PROGRAMS,
    check_program,
    generate_well_typed_program,
    mutate_tokens,
)
from loxia.engine import Loxia
from loxia_core.execution.limits import ensure_recursion_budget

FUZZ = settings(max_examples=200, deadline=None, derandomize=True, print_blob=True)

# O tree-walk eleva o limite de recursão do Python; fazê-lo antes do Hypothesis
# evitar o aviso de que o limite mudou durante a execução do teste.
ensure_recursion_budget()


@contextmanager
def _instrumented() -> Iterator[None]:
    """Isola/restaura `LOX_TYPE_INSTRUMENT` durante a execução do tree-walk."""
    previous = os.environ.get("LOX_TYPE_INSTRUMENT")
    os.environ["LOX_TYPE_INSTRUMENT"] = "1"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("LOX_TYPE_INSTRUMENT", None)
        else:
            os.environ["LOX_TYPE_INSTRUMENT"] = previous


@FUZZ
@given(seed=st.integers(min_value=0, max_value=10**9))
def test_programas_bem_tipados_sao_aceitos_e_rodam_limpos(seed: int) -> None:
    source = generate_well_typed_program(random.Random(seed))

    checked = Loxia()
    assert checked.check(source, emit=False) == 0, source
    assert not checked.reporter.had_error, source
    assert not checked.reporter.batch().diagnostics, source

    with _instrumented():
        runner = Loxia()
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            runner.run(source)
        assert runner.exit_code() == 0, (source, stdout.getvalue(), stderr.getvalue())
        instrumentation = runner.type_instrumentation
        assert instrumentation is not None, source
        assert instrumentation.failures == (), (source, instrumentation.failures)


@FUZZ
@given(seed=st.integers(min_value=0, max_value=10**9))
def test_mutacao_de_tokens_nunca_levanta(seed: int) -> None:
    rng = random.Random(seed)
    source = mutate_tokens(rng.choice(SEED_PROGRAMS), rng)

    check_program(source)


def test_sementes_da_mutacao_passam_no_check_estrito() -> None:
    for source in SEED_PROGRAMS:
        checked = Loxia()
        assert checked.check(source, emit=False) == 0, source
        assert not checked.reporter.batch().diagnostics, source


def test_geradores_especiais_sao_deterministicos_por_seed() -> None:
    for name, generator in SPECIAL_GENERATORS:
        for seed in range(32):
            first = generator(random.Random(seed))
            second = generator(random.Random(seed))
            assert first == second, (name, seed)
            assert first.strip(), (name, seed)
    for seed in range(32):
        assert generate_special_program(random.Random(seed)) == generate_special_program(
            random.Random(seed)
        )


def test_geradores_especiais_nunca_derrubam_o_checker() -> None:
    for name, generator in SPECIAL_GENERATORS:
        for seed in range(32):
            source = generator(random.Random(seed))
            lox = check_program(source)
            syntax_errors = [
                diagnostic
                for diagnostic in lox.reporter.batch().diagnostics
                if diagnostic.code.value.startswith(("E1", "E2"))
            ]
            assert not syntax_errors, (name, seed, source, syntax_errors)


def test_geradores_especiais_cobrem_as_familias_do_619() -> None:
    generic = [generate_generic_cast_program(random.Random(seed)) for seed in range(64)]
    assert all(" as T" in source for source in generic)
    for position, marker in (
        ("return", "return a as T"),
        ("argument", "take(a as T)"),
        ("value", "val value: T = a as T"),
    ):
        assert position in GENERIC_CAST_POSITIONS
        assert any(marker in source for source in generic), position
    for source_kind, marker in (
        ("any", "a: Any"),
        ("union", "a: T?"),
        ("concrete", "a: Int"),
    ):
        assert source_kind in GENERIC_CAST_SOURCES
        assert any(marker in source for source in generic), source_kind

    aliases = [generate_cast_alias_program(random.Random(seed)) for seed in range(128)]
    alias_markers = {
        "local": "val view = boxed as",
        "field": "box.value = boxed as",
        "container": "val outer:",
        "tuple": "val pair = (boxed as",
        "optional": "var maybe:",
        "return": "fn narrow(b: Any)",
        "iterator": "class Iter {",
    }
    assert set(CAST_ALIAS_KINDS) == set(alias_markers)
    for kind, marker in alias_markers.items():
        assert any(marker in source for source in aliases), kind
    for container_kind, marker in (
        ("list", "List[String]"),
        ("map", "Map[String, String]"),
    ):
        assert container_kind in CAST_CONTAINER_KINDS
        assert any(marker in source for source in aliases), container_kind
    assert any(
        'val outer: Map[String, Any] = {"k": boxed}\n'
        'val view = outer["k"] as Map[String, String]' in source
        for source in aliases
    )

    iterator_writes = [
        generate_user_iterator_write_program(random.Random(seed)) for seed in range(32)
    ]
    assert all("for v in m" in source for source in iterator_writes)
    assert any("this.xs.push(1)" in source for source in iterator_writes)
    assert any("this.xs[0] = 1" in source for source in iterator_writes)

    native_members = [generate_native_member_program(random.Random(seed)) for seed in range(128)]
    for name in NATIVE_MEMBER_NAMES:
        assert any(name in source for source in native_members), name
    for style, marker in (
        ("field", "var {name}: fn() -> Nil"),
        ("method", "fn {name}() -> Nil"),
    ):
        assert style in NATIVE_MEMBER_STYLES
        assert any(
            any(marker.format(name=name) in source for name in NATIVE_MEMBER_NAMES)
            for source in native_members
        ), style

    refinements = [
        generate_native_pure_refinement_program(random.Random(seed)) for seed in range(64)
    ]
    assert any("math.sqrt(4.0)" in source for source in refinements)
    assert any('Int.parse("4")' in source for source in refinements)
    refinement_markers = {
        "field": "class C { var v: Int? = 1 }",
        "cast_field": "b.items = x as List[String]",
        "global": 'var g: String? = "a"',
        "index": 'if (m.has("k"))',
    }
    assert set(NATIVE_REFINEMENT_KINDS) == set(refinement_markers)
    for kind, marker in refinement_markers.items():
        assert any(marker in source for source in refinements), kind


def test_programas_de_alias_de_cast_passam_no_check_estrito() -> None:
    for seed in range(48):
        source = generate_cast_alias_program(random.Random(seed))
        checked = Loxia()
        assert checked.check(source, emit=False) == 0, source
        assert not checked.reporter.had_error, (source, checked.reporter.batch().diagnostics)


def test_programas_de_alias_de_cast_rodam_com_instrumentacao_limpa() -> None:
    for seed in range(48):
        source = generate_cast_alias_program(random.Random(seed))
        with _instrumented():
            runner = Loxia()
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                runner.run(source)
            assert runner.exit_code() == 0, (
                seed,
                source,
                stdout.getvalue(),
                stderr.getvalue(),
            )
            instrumentation = runner.type_instrumentation
            assert instrumentation is not None, (seed, source)
            assert instrumentation.probe_count > 0, (seed, source)
            assert instrumentation.failures == (), (
                seed,
                source,
                instrumentation.failures,
            )
