# SPDX-License-Identifier: MIT OR Apache-2.0
"""Alvo Atheris do checker (CHK-HRD.7, #533).

Usa o gerador de programas bem tipados e a mutação de tokens de `checker_cases.py`.
O gerador roda o `--check` estrito e exige diagnóstico vazio; a mutação pode gerar
entrada inválida, mas nunca pode levantar exceção Python. O teste Hypothesis
(`tests/test_fuzz_checker.py`) importa os mesmos casos e também executa o gerador
com `LOX_TYPE_INSTRUMENT=1`.

Run it locally with:

    uv run --with atheris python fuzz/fuzz_checker.py -max_total_time=60

CI runs it on pull requests that touch the checker and once a week
(`.github/workflows/fuzz.yml`).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from typing import TypeVar, cast

import atheris

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

with atheris.instrument_imports():
    from fuzz.cast_cases import generate_special_program
    from fuzz.checker_cases import (
        SEED_PROGRAMS,
        check_program,
        generate_well_typed_program,
        mutate_tokens,
    )

_T = TypeVar("_T")


class _AtherisRandom:
    """Adaptador de `FuzzedDataProvider` para a API de `random.Random` usada nos casos."""

    def __init__(self, data: bytes) -> None:
        self._provider = atheris.FuzzedDataProvider(data)

    def randrange(self, stop: int) -> int:
        if stop <= 1:
            return 0
        return cast(int, self._provider.ConsumeIntInRange(0, stop - 1))

    def randint(self, a: int, b: int) -> int:
        return cast(int, self._provider.ConsumeIntInRange(a, b))

    def choice(self, seq: Sequence[_T]) -> _T:
        return cast(_T, seq[self._provider.ConsumeIntInRange(0, len(seq) - 1)])


def test_one_input(data: bytes) -> None:
    rng = _AtherisRandom(data)
    branch = rng.randrange(3)
    if branch == 0:
        source = generate_well_typed_program(rng)
        lox = check_program(source)
        assert not lox.reporter.had_error, source
        assert not lox.reporter.batch().diagnostics, (source, lox.reporter.batch().diagnostics)
        return
    if branch == 1:
        source = generate_special_program(rng)
        check_program(source)
        return
    source = mutate_tokens(rng.choice(SEED_PROGRAMS), rng)
    check_program(source)


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
