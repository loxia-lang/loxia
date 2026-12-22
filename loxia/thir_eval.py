# SPDX-License-Identifier: MIT OR Apache-2.0
"""Avaliador THIR: localização, build e cache do binário (F3, ADR-0149/ADR-0157).

O avaliador é um programa Loxia empacotado (`loxia_core/thir_eval/main.lx`), não um
binário pré-compilado por plataforma. Ele é compilado na primeira execução e guardado
no cache **por conteúdo** (fontes do avaliador + stdlib resolvida + toolchain + flags),
nunca por programa do usuário: dois `run --engine=thir` em programas diferentes reusam o
mesmo binário.

A chave cobre o closure do avaliador de verdade (o loader resolve `std.*`), então editar
`std/json.lx` ou o próprio avaliador invalida o cache. Sem toolchain nativa o build
falha com `E4004` (a mensagem vem do build do backend) e o chamador aponta
`--engine=tree`; não há fallback silencioso.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from loxia import native_cache
from loxia.engine import Loxia
from loxia_core.bundle import thir_eval_dir
from loxia_core.diagnostics.codes import Code
from loxia_core.frontend.stmt import Stmt

ENTRY_NAME = "main.lx"
CACHE_KIND = "thir-eval"
# O avaliador hospeda 10.000 chamadas Lox; com ~6-10 frames de host por chamada, 250k dá
# ~25x o pior caso do corpus. O contrato da linguagem continua 10.000 (ADR-0163): quem o
# aplica é o contador do próprio avaliador, não o host.
MAX_CALL_DEPTH = 250_000


def entry() -> Path:
    """Caminho do fonte de entrada do avaliador (dev e wheel)."""
    return thir_eval_dir() / ENTRY_NAME


class Evaluator:
    """Sessão de build/execução do avaliador, separada da sessão do programa."""

    def __init__(self) -> None:
        self.lox = Loxia(check_on_run=False)
        # Caminho de exibição relativo: um panic do próprio avaliador não pode vazar
        # caminho absoluto no stderr (I3). O loader resolve `std.*` pelo bundle.
        self.lox.use_file(f"thir_eval/{ENTRY_NAME}", module_root=entry().parent)
        self._scratch: tempfile.TemporaryDirectory[str] | None = None

    def _prepare(self) -> tuple[list[Stmt], dict[str, str]] | None:
        statements = self.lox.prepare(entry().read_text(encoding="utf-8"))
        if statements is None:
            self.lox.flush("run", exit_code=65, always=True)
            return None
        return statements, self.lox.closure_texts()

    def closure(self) -> dict[str, str] | None:
        """Fontes resolvidas que a chave de cache cobre, sem buildar.

        O harness usa o hash desse closure como `engine_hash`; a chave de cache inclui
        a toolchain, então ela não serve como identidade portátil do avaliador.
        """
        prepared = self._prepare()
        return None if prepared is None else prepared[1]

    def ensure(self) -> Path | None:
        """Devolve o binário (cache ou build novo); `None` se o build falhou.

        Uma falha de cache cai no build fora dele (o cache é desempenho, nunca muda o
        resultado). No caminho sem cache — ou quando o `store` cai no fallback — o
        temporário precisa sobreviver até a execução, por isso fica guardado na sessão.
        """
        prepared = self._prepare()
        if prepared is None:
            return None
        statements, texts = prepared

        request = native_cache.BuildRequest(
            entry=entry(),
            flags=("emit=exe", "thir-eval", f"max-call-depth={MAX_CALL_DEPTH}"),
            stamp=native_cache.toolchain_stamp(),
        )
        key = native_cache.build_key(request, texts)
        name = native_cache.entry_name(entry())
        directory = native_cache.directory(CACHE_KIND)
        if directory is not None:
            cached = native_cache.locate(directory, key, name)
            if cached is not None:
                return cached

        scratch = tempfile.TemporaryDirectory(prefix="lox-thir-eval-")
        fallback = Path(scratch.name) / name
        built, _error = native_cache.store(
            directory,
            key,
            name,
            lambda target: self._build(statements, target),
            fallback=fallback,
        )
        if built is None:
            scratch.cleanup()
            return None
        # O `store` cai no fallback quando o cache não é gravável; apagar o scratch aí
        # mataria o binário que acabou de ser construído (o cache é desempenho, nunca
        # correção). O fallback mora sob o scratch, então ele precisa sobreviver.
        fallback_used = Path(built).is_relative_to(Path(scratch.name))
        if directory is None or fallback_used:
            self._scratch = scratch
        else:
            scratch.cleanup()
            native_cache.enforce_limit(protect=[Path(built)])
        return Path(built)

    def toolchain_missing(self) -> bool:
        """O último build falhou por falta de llvmlite/libgc/cc (`E4004`)."""
        return any(
            item.code is Code.NATIVE_TOOLCHAIN for item in self.lox.reporter.batch().diagnostics
        )

    def _build(self, statements: list[Stmt], target: Path) -> str | None:
        ok = self.lox.compile_prepared(
            statements,
            emit="exe",
            output=target,
            stem="thir_eval",
            max_call_depth=MAX_CALL_DEPTH,
            command="run",
            warn_unused=False,
            backend="reference",
        )
        return None if ok else "THIR evaluator build failed"
