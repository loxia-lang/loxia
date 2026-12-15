# SPDX-License-Identifier: MIT OR Apache-2.0
"""Contrato checker → THIR (CHK-ARQ.1, #517).

O checker publica tabelas por identidade de nó (`types`, `flow_types`, instanciações) e o
produtor do THIR é o único consumidor. Este objeto agrupa as tabelas numa assinatura só:
antes `build_thir` recebia nove `kwargs` soltos e nada impedia outro consumidor de ler uma
tabela do checker.

A fronteira é a **rota de compilação** (`loxia/engine.py::compile_prepared`). Editor/LSP
(`_typed_expressions`, `loxia/symbols.py`) continuam lendo `checker.types` diretamente para
tooling, como documenta `tests/test_thir_boundary.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loxia_core.frontend.expr import Call, Expr, Lambda
from loxia_core.frontend.stmt import Function
from loxia_core.frontend.ty import ClassTy, FnTy, Ty


@dataclass(frozen=True)
class CheckArtifacts:
    """As tabelas do checker que viram THIR, num contrato imutável.

    `frozen=True` impede trocar o objeto por outro durante a construção do THIR; as
    tabelas em si são as do checker (o produtor só as lê).
    """

    storage_types: dict[Expr, Ty]
    flow_types: dict[Expr, Ty]
    generic_instances: dict[Call, Any]
    generic_classes: tuple[ClassTy, ...]
    generic_class_sites: dict[Call, ClassTy]
    type_aliases: dict[str, Ty]
    function_types: dict[Function | Lambda, FnTy]
    # Resumo conservador de `escreve_heap` por função/método/lambda (#519): `true`
    # quando o corpo pode escrever campo/índice, mutar container, escrever em
    # capturada/global ou chamar algo não provadamente puro. Não consumido pelo THIR.
    write_effects: dict[Function | Lambda, bool]
    entry: Function | None
    globals_scope: dict[str, Ty]
