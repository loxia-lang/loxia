# SPDX-License-Identifier: MIT OR Apache-2.0
"""Compilador F4 em Loxia: localização, build e cache do binário (ADR-0171/ADR-0173).

O compilador é um programa Loxia empacotado (`loxia_core/c_backend/main.lx`), não um
binário pré-compilado por plataforma. Ele é compilado na primeira execução pelo backend
Python (stage0) e guardado no cache **por conteúdo** (fontes do compilador + stdlib
resolvida + toolchain + flags), nunca por programa do usuário: dois `build --emit=c` em
programas diferentes reusam o mesmo binário.

A S1 entrega o pipe — payload, invocação, cache e recusa. O emissor C nasce no S2; até lá
todo módulo é `E4001` (`not supported by the backend yet`) e não existe fallback para o
backend Python.
"""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from loxia import native_cache
from loxia.engine import Loxia
from loxia_core.bundle import c_backend_dir
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import DiagnosticBatch
from loxia_core.frontend.stmt import Stmt

ENTRY_NAME = "main.lx"
CACHE_KIND = "c-backend"


def entry() -> Path:
    """Caminho do fonte de entrada do compilador (dev e wheel)."""
    return c_backend_dir() / ENTRY_NAME


class _BuildSession(Loxia):
    """Sessão que **nunca** renderiza: o CLI é o dono do canal (ADR-0169).

    O compilador é construído no mesmo processo do CLI. Se esta sessão fizesse flush,
    uma falha de stage0 imprimiria texto humano antes do envelope (ou um segundo
    envelope), quebrando `--json`/`--json-lines`. O batch fica no reporter e o CLI o
    renderiza uma vez, na configuração de saída que o usuário pediu.
    """

    def flush(
        self,
        command: str,
        *,
        exit_code: int,
        always: bool = False,
        revision: int | None = None,
        engine: str | None = None,
        extra: Sequence[Mapping[str, object]] = (),
    ) -> None:
        """Captura sem escrever; `batch()` entrega o que seria impresso."""


class Compiler:
    """Sessão de build/execução do compilador, separada da sessão do programa."""

    def __init__(
        self,
        *,
        max_heap: int | None = None,
        cache_kind: str = CACHE_KIND,
        cache_flags: Sequence[str] = (),
    ) -> None:
        self.lox = _BuildSession(check_on_run=False)
        # Caminho de exibição relativo: um panic do próprio compilador não vaza caminho
        # absoluto no stderr (I3). O loader resolve `std.*` pelo bundle.
        self.lox.use_file(f"c_backend/{ENTRY_NAME}", module_root=entry().parent)
        self._scratch: tempfile.TemporaryDirectory[str] | None = None
        # O produto constrói com o default (`max_heap=None`) e cache `c-backend`.
        # O baseline/chave do bootstrap passa o teto e a identidade extra (estágio,
        # payload, runtime): o default observável não muda.
        self._max_heap = max_heap
        self._cache_kind = cache_kind
        self._cache_flags = tuple(cache_flags)

    def _prepare(self) -> tuple[list[Stmt], dict[str, str]] | None:
        statements = self.lox.prepare(entry().read_text(encoding="utf-8"))
        if statements is None:
            self.lox.flush("build", exit_code=65, always=True)
            return None
        return statements, self.lox.closure_texts()

    def ensure(self) -> Path | None:
        """Devolve o binário (cache ou build novo); `None` se o build falhou."""
        prepared = self._prepare()
        if prepared is None:
            return None
        statements, texts = prepared

        flags = ["emit=exe", "c-backend"]
        if self._max_heap is not None:
            flags.append(f"max-heap={self._max_heap}")
        flags.extend(self._cache_flags)
        request = native_cache.BuildRequest(
            entry=entry(),
            flags=tuple(flags),
            stamp=native_cache.toolchain_stamp(),
        )
        key = native_cache.build_key(request, texts)
        name = native_cache.entry_name(entry())
        directory = native_cache.directory(self._cache_kind)
        if directory is not None:
            cached = native_cache.locate(directory, key, name)
            if cached is not None:
                return cached

        scratch = tempfile.TemporaryDirectory(prefix="lox-c-backend-")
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

    def diagnostics(self) -> DiagnosticBatch:
        """O batch do stage0; o CLI o renderiza (nunca esta sessão)."""
        return self.lox.reporter.batch()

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
            stem="c_backend",
            command="build",
            warn_unused=False,
            max_heap=self._max_heap,
        )
        return None if ok else "C compiler build failed"


def invoke(binary: Path, payload: Path, *, extra: Sequence[str] = ()) -> int | None:
    """Executa o compilador com o stdio herdado.

    `None` significa que o processo não pôde ser criado (binário removido do cache entre
    `locate` e a execução); o chamador transforma isso em diagnóstico, nunca em traceback.
    """
    try:
        process = subprocess.Popen([str(binary), *extra, str(payload)])
    except OSError:
        return None
    return process.wait()
