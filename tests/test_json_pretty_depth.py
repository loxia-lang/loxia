# SPDX-License-Identifier: MIT OR Apache-2.0
"""Regression for #297: `pretty` must fail fast on deeply nested values.

The golden case runs in-process, where the per-case timeout of the subprocess
runner does not apply; this test runs the same case in a subprocess with an
explicit bound. With the old order (indentation built before the recursive call)
the case takes minutes, so it fails here in seconds instead of hanging the suite.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "tests" / "cases" / "std_json_pretty_depth.lx"
TIMEOUT_SECONDS = 15


def test_pretty_fails_fast_on_deep_values() -> None:
    completed = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--engine=tree", str(CASE)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
    )

    assert completed.returncode == 0
    assert completed.stdout == "Stack overflow.\nStack overflow.\n[1]\n"
    assert completed.stderr == ""
