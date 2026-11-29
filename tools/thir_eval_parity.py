# SPDX-License-Identifier: MIT OR Apache-2.0
"""Varredura de paridade do THIR eval (F3, #284): mede o recorte atual, caso a caso.

Não é o harness do #289 (ADR-0159): é a medição reproduzível do recorte de hoje, para os
PRs da F3 e para o G1/G2. Um caso por processo, três canais contra `--interpret`:

- `same`       stdout, stderr e exit code idênticos;
- `gap`        o avaliador recusou com `E4001` (nó ainda não implementado);
- `internal`   `E4002` (payload ou falha interna do avaliador);
- `timeout`    o caso excedeu o limite;
- `divergence` qualquer outra diferença — o comando falha (I1).

Uso: `make thir-parity` ou `uv run python tools/thir_eval_parity.py --filter l4`.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path

from tests.corpus_manifest import LEVELS, PENDING

ROOT = Path(__file__).resolve().parents[1]


def _run(argv: list[str], timeout: int) -> tuple[int, str, str]:
    try:
        done = subprocess.run(
            [sys.executable, "main.py", *argv],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"


def _cases() -> list[str]:
    """LEVELS + PENDING, sem duplicatas e em ordem estável."""
    seen: list[str] = []
    for paths in LEVELS.values():
        for path in paths:
            if path not in seen:
                seen.append(path)
    for path in PENDING:
        if path not in seen:
            seen.append(path)
    return seen


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--filter", default="", help="substring do caminho do caso")
    parser.add_argument("--level", default="", help="chave de LEVELS (l0..t7) ou PENDING")
    parser.add_argument("--timeout", type=int, default=120, help="segundos por processo")
    args = parser.parse_args()
    if args.level and args.level not in LEVELS and args.level not in set(PENDING.values()):
        parser.error(f"nível desconhecido: {args.level!r}")

    def _in_level(case: str) -> bool:
        if not args.level:
            return True
        return case in LEVELS.get(args.level, ()) or PENDING.get(case) == args.level

    selected = [case for case in _cases() if args.filter in case and _in_level(case)]
    if not selected:
        print(f"nenhum caso para o filtro {args.filter!r}.", file=sys.stderr)
        return 2

    counts: Counter[str] = Counter()
    divergences: list[str] = []
    for case in selected:
        code, out, err = _run(["run", "--engine=thir", case], args.timeout)
        oracle_code, oracle_out, oracle_err = _run(["--interpret", case], args.timeout)
        if (code, out, err) == (oracle_code, oracle_out, oracle_err):
            outcome = "same"
        elif code == 65 and "E4001" in err:
            outcome = "gap"
        elif code == 65 and "E4002" in err:
            outcome = "internal"
        elif code == -1:
            outcome = "timeout"
        else:
            outcome = "divergence"
            divergences.append(case)
        counts[outcome] += 1

    print(f"casos: {len(selected)} de {len(_cases())} no recorte total")
    for name in ("same", "gap", "internal", "timeout", "divergence"):
        print(f"  {name:<10} {counts.get(name, 0)}")
    if divergences:
        print("divergências:", file=sys.stderr)
        for case in divergences:
            print(f"  {case}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
