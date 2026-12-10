# SPDX-License-Identifier: MIT OR Apache-2.0
"""Mede quantos diagnósticos chegam com e sem caminho de reparo (`help`/`fixes`).

A medição de verdade vive em `tests/repair_audit.py`; este arquivo é o caminho curto para
quem roda na mão. O tool é **read-only**: só executa `check --json` e conta.

```bash
python -m tests.repair_audit                    # corpus inteiro (tests/cases)
python -m tests.repair_audit --set errors       # só os casos `# expect error:`
python -m tests.repair_audit --set prior-bleed  # o corpus de prior bleed
python -m tests.repair_audit --all              # as três populações
python -m tests.repair_audit --json             # envelope para colar numa issue
```
"""

from __future__ import annotations

import sys
from pathlib import Path


def _main() -> int:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from tests.repair_audit import main

    return main()


if __name__ == "__main__":
    raise SystemExit(_main())
