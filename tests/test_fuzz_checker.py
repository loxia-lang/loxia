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
