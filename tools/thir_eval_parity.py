# SPDX-License-Identifier: MIT OR Apache-2.0
"""Shim do harness canônico de paridade do THIR eval (ADR-0159, F3/#284).

O harness de verdade — blocos avaliador/recusas, taxonomia, `--json` e `--report` —
vive em `tests/thir_eval_parity.py`. Este arquivo fica por uma release para quem chama
o caminho antigo (`uv run python tools/thir_eval_parity.py`); `make thir-parity` já é
alias de `make thir-eval`, que usa o harness.
"""

from __future__ import annotations

import sys
from pathlib import Path


def _main() -> int:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from tests.thir_eval_parity import main

    return main()


if __name__ == "__main__":
    raise SystemExit(_main())
