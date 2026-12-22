# SPDX-License-Identifier: MIT OR Apache-2.0
"""Pipeline de build do lowering Python: THIR → IR → objeto → executável.

O link é feito pelo compilador C do sistema (`cc`, `clang` ou `gcc`): o `llvmlite` emite
o object file com o LLVM que ele mesmo embarca, e o C compiler só faz o que sabe fazer —
linkar. Assim não há descompasso entre a versão do LLVM que gera o `.ll` e a que linka.

O runtime, as flags de heap/pilha e o link moram em `loxia_core/native_link.py`: o
caminho C de produto usa o mesmo contrato depois do G5, quando este arquivo for
movido/removido (ADR-0173).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Literal

from loxia_core.backend import llvm_ir
from loxia_core.backend.lower import lower_program
from loxia_core.build_error import BackendError
from loxia_core.execution.limits import DEFAULT_HEAP_BYTES, MAX_CALL_DEPTH
from loxia_core.native_link import link_object_bytes
from loxia_core.thir import TModule
from loxia_core.thir_uses import uses_regex

Emit = Literal["ll", "obj", "exe"]


def build(
    module: TModule,
    *,
    emit: Emit,
    output: Path | None,
    stem: str,
    source_path: str = "<lox>",
    max_heap: int | None = None,
    max_call_depth: int | None = None,
    debug: bool = False,
    sandbox: bool = False,
) -> Path | None:
    """Gera a saída pedida. Devolve o arquivo criado (ou `None` quando foi o stdout)."""
    try:
        ir_module = lower_program(
            module,
            source_path=source_path,
            debug=debug,
            sandbox=sandbox,
        )
        _verify(ir_module)

        if emit == "ll":
            text = llvm_ir.emit_text(ir_module)
            if output is None:
                sys.stdout.write(text if text.endswith("\n") else f"{text}\n")
                return None
            output.write_text(text, encoding="utf-8")
            return output

        object_bytes = llvm_ir.emit_object(ir_module)
    except BackendError:
        raise
    except Exception as error:
        raise BackendError(
            f"internal error: LLVM lowering/emission failed: {type(error).__name__}: {error}"
        ) from error

    if emit == "obj":
        target = output or Path(f"{stem}.o")
        target.write_bytes(object_bytes)
        return target

    target = output or Path(stem)
    heap_bytes = DEFAULT_HEAP_BYTES if max_heap is None else max_heap
    depth = MAX_CALL_DEPTH if max_call_depth is None else max_call_depth
    regex_used = uses_regex(module)
    try:
        link_object_bytes(object_bytes, target, heap_bytes, regex_used, depth)
    except BackendError:
        raise
    except Exception as error:
        raise BackendError(
            f"internal error: native link failed: {type(error).__name__}: {error}"
        ) from error
    return target


def _verify(module: Any) -> None:
    """Rede de segurança: IR inválido é erro interno, não binário quebrado."""
    try:
        llvm_ir.verify(module)
    except llvm_ir.LLVMVerificationError as error:
        raise BackendError(f"internal error: generated invalid LLVM IR: {error}") from error
