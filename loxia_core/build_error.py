# SPDX-License-Identifier: MIT OR Apache-2.0
"""Erro de compilação do backend nativo (E4001/E4002/E4004).

Fica fora de `loxia_core/backend/**` porque o caminho C de produto e o link de runtime
continuam vivos depois do G5, quando o lowering Python for movido/removido (ADR-0173).
"""

from __future__ import annotations

from loxia_core.diagnostics.codes import Code


class BackendError(Exception):
    """Erro de compilação do backend (exit 65). `line` é `None` quando o nó não tem."""

    INTERNAL_PREFIX = "internal lowering error: "

    def __init__(
        self,
        message: str,
        line: int | None = None,
        *,
        code: Code = Code.BACKEND_INTERNAL,
    ) -> None:
        if code is Code.BACKEND_INTERNAL and not message.startswith("internal "):
            message = f"{self.INTERNAL_PREFIX}{message}"
        super().__init__(message)
        self.message = message
        self.line = line
        self.code = code
