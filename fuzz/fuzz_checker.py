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

import random
import sys

import atheris

with atheris.instrument_imports():
    from checker_cases import (
        SEED_PROGRAMS,
        check_program,
        generate_well_typed_program,
        mutate_tokens,
    )


def test_one_input(data: bytes) -> None:
    rng = random.Random(data)
    if rng.randrange(2) == 0:
        source = generate_well_typed_program(rng)
        lox = check_program(source)
        assert not lox.reporter.had_error, source
        assert not lox.reporter.batch().diagnostics, (source, lox.reporter.batch().diagnostics)
        return
    source = mutate_tokens(rng.choice(SEED_PROGRAMS), rng)
    check_program(source)


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
