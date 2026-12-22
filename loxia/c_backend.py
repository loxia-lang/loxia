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

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from loxia import native_cache
from loxia.engine import Loxia
from loxia_core.build_error import BackendError
from loxia_core.bundle import bundle_dir, c_backend_dir
from loxia_core.diagnostics.codes import Code
from loxia_core.diagnostics.diagnostic import DiagnosticBatch, Severity
from loxia_core.execution.limits import DEFAULT_HEAP_BYTES, MAX_CALL_DEPTH
from loxia_core.frontend.stmt import Stmt
from loxia_core.loader.manifest import discover_manifest
from loxia_core.native_link import compile_generated_c, link_generated_c
from loxia_core.thir import TModule
from loxia_core.thir.serialize import ThirFormatError
from loxia_core.thir.serialize import canonical as dump_payload
from loxia_core.thir_uses import uses_regex

ENTRY_NAME = "main.lx"
CACHE_KIND = "c-backend"
CLOSURE_MEMO_NAME = "c-backend-closure.json"
_CLOSURE_MEMO_VERSION = 1


def entry() -> Path:
    """Caminho do fonte de entrada do compilador (dev e wheel)."""
    return c_backend_dir() / ENTRY_NAME


def _candidate_sources() -> tuple[Path, ...] | None:
    """Fontes que o loader do compilador pode ler; `None` desliga o memo.

    O compilador empacotado não tem `loxia.toml`; se um aparecer acima da entrada,
    dependências externas poderiam mudar sem mudar estes arquivos, então o caminho
    rápido fica desligado.
    """
    root = entry().parent
    if discover_manifest(root) is not None:
        return None
    paths: list[Path] = [entry()]
    for directory in (root, bundle_dir("std"), bundle_dir("bundled")):
        if not directory.is_dir():
            continue
        try:
            paths.extend(directory.rglob("*.lx"))
        except OSError:
            return None
    return tuple(sorted(set(paths)))


def _sources_digest(paths: Sequence[Path]) -> str | None:
    """Digest do conteúdo das fontes candidatas; `None` se alguma não for legível."""
    digest = hashlib.sha256()
    digest.update(b"c-backend-closure-v1\0")
    for path in paths:
        try:
            payload = path.read_bytes()
        except OSError:
            return None
        digest.update(str(path).encode("utf-8", "replace"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(payload).digest())
    return digest.hexdigest()


def _read_closure_memo(root: Path, digest: str) -> dict[str, str] | None:
    try:
        data = json.loads((root / CLOSURE_MEMO_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("version") != _CLOSURE_MEMO_VERSION or data.get("sources") != digest:
        return None
    raw = data.get("texts")
    if not isinstance(raw, dict) or not raw:
        return None
    texts: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not isinstance(value, str):
            return None
        texts[key] = value
    return texts


def _write_closure_memo(root: Path, digest: str, texts: Mapping[str, str]) -> None:
    """Publica o memo atomicamente; falha de cache nunca derruba o build."""
    payload = {
        "version": _CLOSURE_MEMO_VERSION,
        "sources": digest,
        "texts": dict(texts),
    }
    temporary = root / f".{CLOSURE_MEMO_NAME}.{os.getpid()}.tmp"
    try:
        temporary.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
        os.replace(temporary, root / CLOSURE_MEMO_NAME)
    except OSError:
        temporary.unlink(missing_ok=True)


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

    def _request(self) -> native_cache.BuildRequest:
        flags = ["emit=exe", "c-backend"]
        if self._max_heap is not None:
            flags.append(f"max-heap={self._max_heap}")
        flags.extend(self._cache_flags)
        return native_cache.BuildRequest(
            entry=entry(),
            flags=tuple(flags),
            stamp=native_cache.toolchain_stamp(),
        )

    def ensure(self) -> Path | None:
        """Devolve o binário (cache ou build novo); `None` se o build falhou."""
        name = native_cache.entry_name(entry())
        root = native_cache.cache_root()
        sources = _candidate_sources() if root is not None else None
        digest = _sources_digest(sources) if sources is not None else None
        if root is not None and digest is not None:
            texts = _read_closure_memo(root, digest)
            if texts is not None:
                key = native_cache.build_key(self._request(), texts)
                directory = native_cache.directory(self._cache_kind)
                if directory is not None:
                    cached = native_cache.locate(directory, key, name)
                    if cached is not None:
                        return cached

        prepared = self._prepare()
        if prepared is None:
            return None
        statements, texts = prepared
        if root is not None and digest is not None:
            _write_closure_memo(root, digest, texts)

        key = native_cache.build_key(self._request(), texts)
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
            backend="reference",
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


def invoke_capture(
    binary: Path, payload: Path, *, extra: Sequence[str] = ()
) -> tuple[int | None, str]:
    """Como `invoke`, mas captura stdout/stderr para o chamador renderizar.

    O caminho C de produto roda dentro da sessão Python; capturar o stderr permite que
    o CLI in-process (testes e ferramentas) receba o diagnóstico pelo mesmo canal, sem
    o compilador escrever direto no fd 2 do processo.
    """
    try:
        completed = subprocess.run(
            [str(binary), *extra, str(payload)],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
        )
    except OSError:
        return None, ""
    return completed.returncode, completed.stderr


def _os_error(error: OSError) -> str:
    return error.strerror or "I/O error"


def _write_payload(text: str) -> Path:
    """Escreve o THIR canônico num `0600` temporário de vida curta."""
    handle, name = tempfile.mkstemp(prefix="lox-c-product-", suffix=".json")
    path = Path(name)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(handle, 0o600)
        data = text.encode("utf-8")
        while data:
            written = os.write(handle, data)
            if written <= 0:
                raise OSError("short write")
            data = data[written:]
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    finally:
        os.close(handle)
    return path


def build_product(
    lox: Loxia,
    module: TModule,
    *,
    emit: Literal["exe", "obj"],
    output: Path | None,
    stem: str,
    command: str = "build",
    max_heap: int | None = None,
    max_call_depth: int | None = None,
    debug: bool = False,
    sandbox: bool = False,
    emit_success: bool = True,
) -> bool:
    """Compila THIR pelo compilador em Loxia e entrega `exe`/`obj` (G3a, dark launch).

    O caminho de produto **não** chama o lowering Python. O stage0 do próprio compilador
    continua sendo construído pela rota de referência (`Compiler._build`). A falha do
    stage0, do compilador C, do `cc` ou do link entra no reporter/envelope do CLI; em
    `--json` o compilador usa o canal privado `DiagnosticsSink` e o envelope é único.
    """
    from loxia.diagnostics_channel import DiagnosticsSink, RecordError, internal_diagnostic

    if emit not in ("exe", "obj"):
        raise ValueError(f"unsupported product emit: {emit}")

    sink: DiagnosticsSink | None = None
    payload: Path | None = None
    c_path: Path | None = None
    try:
        if lox.error_format == "json":
            try:
                sink = DiagnosticsSink()
            except OSError as error:
                lox.reporter.backend_error(
                    None,
                    f"internal error: cannot create the diagnostics channel ({_os_error(error)}).",
                    code=Code.BACKEND_INTERNAL,
                )
                lox.flush(command, exit_code=65, always=True)
                return False
        try:
            payload_text = dump_payload(module)
        except ThirFormatError as error:
            lox.reporter.backend_error(
                None,
                f"internal THIR serialization error: {error}",
                code=Code.BACKEND_INTERNAL,
            )
            lox.flush(command, exit_code=65, always=True)
            return False
        try:
            payload = _write_payload(payload_text)
        except OSError as error:
            lox.reporter.backend_error(
                None,
                f"internal error: cannot write the THIR payload ({_os_error(error)}).",
                code=Code.BACKEND_INTERNAL,
            )
            lox.flush(command, exit_code=65, always=True)
            return False

        compiler = Compiler()
        binary = compiler.ensure()
        if binary is None:
            batch = compiler.diagnostics()
            if batch.diagnostics:
                lox.flush_batch(batch, command, exit_code=65, always=True)
            else:
                lox.reporter.backend_error(
                    None,
                    "internal error: cannot build the C compiler.",
                    code=Code.BACKEND_INTERNAL,
                )
                lox.flush(command, exit_code=65, always=True)
            return False

        engine_args: list[str] = []
        if sink is not None:
            engine_args.extend(sink.argv())
        elif lox.error_format == "short":
            engine_args.extend(("--diagnostics", "short"))
        if debug:
            engine_args.append("--debug")
        if sandbox:
            engine_args.append("--sandbox")
        try:
            handle, name = tempfile.mkstemp(prefix="lox-c-product-", suffix=".c")
        except OSError as error:
            lox.reporter.backend_error(
                None,
                f"internal error: cannot create the C output ({_os_error(error)}).",
                code=Code.BACKEND_INTERNAL,
            )
            lox.flush(command, exit_code=65, always=True)
            return False
        try:
            os.close(handle)
        except OSError as error:
            Path(name).unlink(missing_ok=True)
            lox.reporter.backend_error(
                None,
                f"internal error: cannot prepare the C output ({_os_error(error)}).",
                code=Code.BACKEND_INTERNAL,
            )
            lox.flush(command, exit_code=65, always=True)
            return False
        c_path = Path(name)
        engine_args.extend(("--out", str(c_path)))

        code, compiler_stderr = invoke_capture(binary, payload, extra=engine_args)
        if code is None:
            lox.reporter.backend_error(
                None,
                "internal error: cannot execute the C compiler.",
                code=Code.BACKEND_INTERNAL,
            )
            lox.flush(command, exit_code=65, always=True)
            return False

        if code == 0:
            try:
                c_text = c_path.read_text(encoding="utf-8")
            except OSError as error:
                lox.reporter.backend_error(
                    None,
                    f"internal error: cannot read the C output ({_os_error(error)}).",
                    code=Code.BACKEND_INTERNAL,
                )
                lox.flush(command, exit_code=65, always=True)
                return False
            if not c_text:
                lox.reporter.backend_error(
                    None,
                    "internal error: the C compiler reported success without emitting C.",
                    code=Code.BACKEND_INTERNAL,
                )
                lox.flush(command, exit_code=65, always=True)
                return False

            target = output or (Path(f"{stem}.o") if emit == "obj" else Path(stem))
            heap_bytes = DEFAULT_HEAP_BYTES if max_heap is None else max_heap
            depth = MAX_CALL_DEPTH if max_call_depth is None else max_call_depth
            try:
                if emit == "obj":
                    compile_generated_c(c_text, target)
                else:
                    link_generated_c(
                        c_text,
                        target,
                        heap_bytes,
                        uses_regex(module),
                        depth,
                    )
            except BackendError as error:
                lox.reporter.backend_error(error.line, error.message, code=error.code)
                lox.flush(command, exit_code=65, always=True)
                return False
            except OSError as error:
                lox.reporter.backend_error(
                    None,
                    f"internal error: cannot write the build output ({_os_error(error)}).",
                    code=Code.BACKEND_INTERNAL,
                )
                lox.flush(command, exit_code=65, always=True)
                return False
            except Exception as error:
                lox.reporter.backend_error(
                    None,
                    f"internal error: native link failed: {type(error).__name__}: {error}",
                    code=Code.BACKEND_INTERNAL,
                )
                lox.flush(command, exit_code=65, always=True)
                return False

            if compiler_stderr and lox.error_format != "json":
                sys.stderr.write(compiler_stderr)
                sys.stderr.flush()
            if emit_success:
                lox.flush(command, exit_code=0, always=True)
            return True

        if compiler_stderr and lox.error_format != "json":
            sys.stderr.write(compiler_stderr)
            sys.stderr.flush()
        extra: list[dict[str, object]] = []
        if sink is not None:
            try:
                extra = sink.diagnostics()
            except RecordError as error:
                extra = [internal_diagnostic(f"invalid diagnostic record: {error}")]
            if not extra:
                # Sem registros nem mensagem do compilador, a falha é interna.
                message = "the C compiler failed without a diagnostic record."
                if code != 65:
                    message = f"the C compiler failed (exit {code}) without a diagnostic record."
                extra = [internal_diagnostic(message)]
        elif not compiler_stderr and not any(
            item.severity is Severity.ERROR for item in lox.reporter.batch().diagnostics
        ):
            lox.reporter.backend_error(
                None,
                "internal error: the C compiler failed without a diagnostic.",
                code=Code.BACKEND_INTERNAL,
            )
        lox.flush_batch(lox.reporter.batch(), command, exit_code=65, always=True, extra=extra)
        return False
    finally:
        if c_path is not None:
            c_path.unlink(missing_ok=True)
        if sink is not None:
            sink.close()
        if payload is not None:
            payload.unlink(missing_ok=True)
