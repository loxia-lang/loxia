# SPDX-License-Identifier: MIT OR Apache-2.0
"""Nomes reservados do prelúdio global.

Eles não podem ser redefinidos no escopo global; locais/parâmetros podem sombreá-los
normalmente (decisão do ADR-0016). A lista cobre os builtins e os módulos nativos
(`digest`, `process`, `term`, `regex_engine` etc.) e é compartilhada pelo checker e
pelo interpretador para não divergirem.
"""

from __future__ import annotations

BUILTIN_NAMES = frozenset(
    {
        "args",
        "chars",
        "charCodeAt",
        "digest",
        "fromCodePoint",
        "fs",
        "io",
        "join",
        "len",
        "range",
        "print",
        "process",
        "regex_engine",
        "repr",
        "str",
        "substr",
        "term",
        "time",
        "Int",
        "Float",
        "Bytes",
        "BytesError",
        "math",
        "os",
        "Result",
        "Exception",
        "RuntimeError",
    }
)
