# SPDX-License-Identifier: MIT OR Apache-2.0
"""Ledger de cobertura do compilador F4 (ADR-0171/ADR-0173).

`tests/c_backend/coverage.json` é append-only e versionado, no mesmo espírito do ledger de
soak do THIR eval (ADR-0159): uma entrada por corrida medida, com o número de casos
byte-idênticos ao oráculo, as recusas explícitas e os construtos de IR cobertos.

A cobertura é **monotônica**: nenhuma fatia pode derrubar um caso que já era idêntico nem um
construto que já era suportado. O teste `tests/test_c_coverage.py` valida o schema e a
monotonicidade; `make c-coverage` imprime o estado atual. O tool não escreve o ledger: quem
acrescenta entrada é a medição do harness (S2+), nunca um comando que recalcula por cima.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LEDGER = ROOT / "tests" / "c_backend" / "coverage.json"

VERSION = 1
CONSTRUCTS_TOTAL = 31
REQUIRED = (
    "date",
    "slice",
    "cases_total",
    "cases_identical",
    "refusals",
    "divergences",
    "constructs",
    "constructs_total",
    "notes",
)


def load(path: Path = DEFAULT_LEDGER) -> dict[str, Any]:
    """Lê o ledger; JSON inválido ou campo fora do schema é erro, nunca default."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("coverage ledger must be a JSON object")
    return payload


def entries(ledger: dict[str, Any]) -> list[dict[str, Any]]:
    raw = ledger.get("entries")
    if not isinstance(raw, list) or not raw:
        raise ValueError("coverage ledger has no entries")
    return [item for item in raw if isinstance(item, dict)]


def problems(ledger: dict[str, Any]) -> list[str]:
    """Tudo o que quebra o contrato do ledger, numa lista (vazia = ok)."""
    found: list[str] = []
    if ledger.get("version") != VERSION:
        found.append(f"version must be {VERSION}")
    try:
        items = entries(ledger)
    except ValueError as error:
        return [str(error)]

    previous_identical = 0
    previous_constructs = 0
    for item in items:
        missing = [key for key in REQUIRED if key not in item]
        if missing:
            found.append(f"{item.get('slice', '?')}: missing {missing}")
            continue
        if item["constructs_total"] != CONSTRUCTS_TOTAL:
            found.append(f"{item['slice']}: constructs_total must be {CONSTRUCTS_TOTAL}")
        total = item["cases_total"]
        identical = item["cases_identical"]
        refusals = item["refusals"]
        if (
            not isinstance(total, int)
            or not isinstance(identical, int)
            or not isinstance(refusals, int)
        ):
            found.append(f"{item['slice']}: counts must be integers")
            continue
        if identical + refusals != total:
            found.append(
                f"{item['slice']}: identical ({identical}) + refusals ({refusals}) != total ({total})"
            )
        if item["divergences"] != 0:
            found.append(f"{item['slice']}: a clean ledger entry cannot carry divergences")
        if identical < previous_identical:
            found.append(
                f"{item['slice']}: cases_identical regressed ({previous_identical} -> {identical})"
            )
        if item["constructs"] < previous_constructs:
            found.append(
                f"{item['slice']}: constructs regressed ({previous_constructs} -> {item['constructs']})"
            )
        previous_identical = identical
        previous_constructs = item["constructs"]
    return found


def render(ledger: dict[str, Any]) -> str:
    """Tabela determinística do ledger (sem timestamp: I3)."""
    lines = [
        "slice  date        identical/total  refusals  construtos  divergências",
    ]
    for item in entries(ledger):
        lines.append(
            f"{item['slice']!s:<6} {item['date']!s:<11} "
            f"{item['cases_identical']:>6}/{item['cases_total']:<7} "
            f"{item['refusals']:>8}  {item['constructs']:>9}/{item['constructs_total']:<2} "
            f"{item['divergences']:>11}"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Cobertura do compilador F4 (THIR -> C11).")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    parser.add_argument("--json", action="store_true", help="dump do ledger validado")
    parser.add_argument("--check", action="store_true", help="só valida; exit 1 se quebrar")
    args = parser.parse_args(argv)

    try:
        ledger = load(args.ledger)
    except (OSError, ValueError) as error:
        print(f"error: cannot read the coverage ledger: {error}", file=sys.stderr)
        return 1
    found = problems(ledger)
    if found:
        for item in found:
            print(f"error: {item}", file=sys.stderr)
        return 1
    if args.check:
        return 0
    if args.json:
        print(json.dumps(ledger, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        sys.stdout.write(render(ledger))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
