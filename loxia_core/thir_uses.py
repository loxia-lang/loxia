# SPDX-License-Identifier: MIT OR Apache-2.0
"""Uso de capacidade native-only sobre o THIR, compartilhado pelos emissores.

O lowering Python de referência e o caminho C de produto precisam da mesma decisão de
`regex_engine.*` no link. A regra mora aqui, fora de `loxia_core/backend/**`, para
sobreviver ao G5 (ADR-0173).
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass

from loxia_core.semantics.layers import REGEX_PRIMITIVES
from loxia_core.thir import Storage, TGet, TModule, TVar


def uses_regex(module: TModule) -> bool:
    """`True` quando o programa usa uma capacidade native-only de regex.

    A regra é a de `layers.named_uses`, agora sobre o THIR: um `TGet` cujo receptor
    é uma variável resolvida fora do escopo local (namespace global/builtin).
    """
    stack: list[object] = [module]
    while stack:
        node = stack.pop()
        if isinstance(node, TGet):
            receiver = node.receiver
            if (
                isinstance(receiver, TVar)
                and receiver.ref.storage in (Storage.GLOBAL, Storage.BUILTIN, Storage.UNRESOLVED)
                and f"{receiver.ref.name}.{node.name}" in REGEX_PRIMITIVES
            ):
                return True
        if isinstance(node, (list, tuple)):
            stack.extend(node)
        elif is_dataclass(node) and not isinstance(node, type):
            stack.extend(getattr(node, field.name) for field in fields(node))
    return False
