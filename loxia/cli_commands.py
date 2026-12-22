# SPDX-License-Identifier: MIT OR Apache-2.0
"""Execução dos subcomandos do CLI (quem faz, não quem decide).

Cada `*_command` recebe o `argparse.Namespace` já parseado e o parser (para `parser.error`),
valida o que é específico do comando e delega para a engine (`loxia.engine.Loxia`). O mapa
`HANDLERS` é a única tabela de despacho: `loxia.cli` só olha o primeiro argumento.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING, NoReturn, TextIO, cast

from loxia import __version__
from loxia.cli_args import _validate
from loxia.engine import REFERENCE_BACKEND, Loxia, manifest_token
from loxia.manifest_edit import (
    DependencySpec,
    ManifestEditError,
    add_dependency,
    read_manifest_text,
    remove_dependency,
    unified_diff,
    validate_dependency_name,
    write_manifest_text,
)
from loxia_core.diagnostics.codes import CODE_DESCRIPTIONS, CODE_PHASE, Code
from loxia_core.diagnostics.diagnostic import Severity
from loxia_core.diagnostics.source import display_path
from loxia_core.execution.limits import (
    DEFAULT_HEAP_BYTES,
    MAX_CALL_DEPTH,
    STACK_BUDGET_BYTES,
)
from loxia_core.execution.primitives import (
    GROUP_BUDGET,
    KERNEL_BUDGET,
    NATIVE_MODULE_BUDGET,
    PRIMITIVES,
    kernel_primitives,
)
from loxia_core.loader.deps import (
    DependencyError,
    fetch_dependencies,
    lock_is_current,
    lock_manifest,
)
from loxia_core.loader.lock import (
    LOCK_NAME,
    LockError,
    read_lock,
    write_lock,
)
from loxia_core.loader.manifest import (
    MANIFEST_NAME,
    Manifest,
    ManifestError,
    discover_manifest,
)
from loxia_core.semantics.check_mode import CheckMode

if TYPE_CHECKING:
    from loxia.formatter.engine import Formatted

_WATCH_INTERVAL_SECONDS = 0.25


class _Timeout(BaseException):
    """Timeout de comando; BaseException para não ser capturado pelo interpretador."""


def _raise_timeout(signum: int, frame: FrameType | None) -> None:
    raise _Timeout


@contextmanager
def _deadline(milliseconds: int) -> Iterator[None]:
    if not hasattr(signal, "setitimer"):
        raise RuntimeError("--timeout is not supported on this platform")
    previous = signal.signal(signal.SIGALRM, _raise_timeout)
    signal.setitimer(signal.ITIMER_REAL, milliseconds / 1000)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _with_timeout(
    milliseconds: int | None,
    call: Callable[[], object],
    *,
    lox: Loxia,
    command: str,
) -> None:
    if not milliseconds:
        call()
        return
    try:
        with _deadline(milliseconds):
            call()
    except _Timeout:
        lox.report_timeout(command, milliseconds)
        sys.exit(124)


def make_loxia(args: argparse.Namespace) -> Loxia:
    error_format = "json" if args.json or args.json_lines else args.error_format
    return Loxia(
        debug=getattr(args, "debug", False),
        error_format=error_format,
        color=args.color,
        max_errors=args.max_errors,
        script_args=getattr(args, "script_args", None),
        json_lines=args.json_lines,
        werror=getattr(args, "werror", False),
        module_paths=getattr(args, "module_path", None),
        frozen=getattr(args, "frozen", False),
        offline=getattr(args, "offline", False),
        cache_dir=getattr(args, "cache_dir", None),
        sandbox=getattr(args, "sandbox", False),
        check_mode=(
            CheckMode.CHECK_GRADUAL if getattr(args, "gradual", False) else CheckMode.STRICT
        ),
    )


def _normalize_source(text: str) -> str:
    """Universal newlines também para stdin: o contrato de spans é do texto normalizado."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _read_source(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as file:
            return file.read()
    except FileNotFoundError:
        print(
            f"Erro: Arquivo '{display_path(path)}' não encontrado.",
            file=sys.stderr,
        )
        sys.exit(66)


def _set_source(
    lox: Loxia,
    *,
    path: str | None,
    stdin: bool,
    file_name: str | None,
) -> str:
    if stdin:
        lox.use_file(file_name or "<stdin>", module_root=Path.cwd())
        return _normalize_source(sys.stdin.read())
    assert path is not None
    source = _read_source(path)
    lox.use_file(display_path(path), module_root=Path(path).resolve().parent)
    return source


def _open_json_out(
    lox: Loxia,
    args: argparse.Namespace,
    *,
    engine: str,
) -> TextIO | None:
    """Abre o `--json-out`; o caminho do arquivo nunca entra na saída (I3)."""
    path = getattr(args, "json_out", None)
    if path is None:
        return None
    try:
        return open(path, "w", encoding="utf-8", newline="\n")
    except OSError as error:
        lox.reporter.backend_error(
            None,
            f"internal error: cannot write the JSON output ({_os_error(error)}).",
            code=Code.BACKEND_INTERNAL,
        )
        lox.flush("run", exit_code=65, always=True, engine=engine)
        sys.exit(65)


def run_source(
    lox: Loxia,
    args: argparse.Namespace,
    *,
    command: str,
) -> None:
    source = _set_source(
        lox,
        path=args.script,
        stdin=args.stdin,
        file_name=args.file_name,
    )
    if command == "ast":
        lox.dump_ast(
            source,
            file_only=getattr(args, "file_only", False),
            output_format=getattr(args, "format", "sexp"),
            allow_errors=getattr(args, "allow_errors", False),
            typed=getattr(args, "typed", False),
        )
        sys.exit(lox.exit_code())
    if command == "check":
        _with_timeout(
            args.timeout,
            lambda: lox.check(source),
            lox=lox,
            command="check",
        )
        sys.exit(lox.exit_code())
    engine = _engine_for(args)
    if engine == "thir":
        _run_thir(lox, args, source=source)
    if engine == "native":
        _run_native(lox, args, source=source)
    stream = _open_json_out(lox, args, engine=engine)
    try:
        if stream is not None:
            lox.set_json_out(stream)
        if lox.json_lines:
            lox.begin_json_lines("run")
        try:
            _with_timeout(
                args.timeout,
                lambda: lox.run(source, engine="tree"),
                lox=lox,
                command="run",
            )
        except SystemExit as exit:
            # `os.exit` do programa é um exit normal, mas o envelope continua "sempre";
            # um timeout já emitiu o dele (C0001) e não pode ganhar um segundo.
            if not lox.flushed:
                code = exit.code if isinstance(exit.code, int) else 0
                lox.flush("run", exit_code=code, always=True, engine="tree")
            raise
    finally:
        lox.set_json_out(None)
        if stream is not None:
            stream.close()
    sys.exit(lox.exit_code())


_INTERPRET_HINT = (
    "hint: `loxia run` compiles by default; this program needs a type annotation "
    "to compile. Run it with `--engine=tree` (the frozen oracle), or annotate it."
)
_TOOLCHAIN_HINT = (
    "hint: the native backend is unavailable; `--engine=tree` runs the frozen tree-walk instead."
)
_THIR_TOOLCHAIN_HINT = (
    "hint: the THIR evaluator needs the native toolchain; `--engine=tree` runs the "
    "frozen tree-walk instead."
)
_C_BACKEND_TOOLCHAIN_HINT = (
    "hint: `--emit=c` builds the Loxia compiler with the Python backend first, so it needs "
    "the native toolchain (`uv sync --extra llvm` + libgc and cc); `--emit=ll` inspects the "
    "frozen backend instead."
)


def _engine_for(args: argparse.Namespace) -> str:
    """Motor explícito (`--engine`) ou o contrato do G3 (ADR-0157 §1/§7).

    G3: "interpretar" é o avaliador THIR. O tree-walk só roda quando pedido
    explicitamente (`--engine=tree`) — ele é o oráculo congelado (ADR-0167). O REPL
    fica no tree-walk até a F5 (exceção declarada, ADR-0157 §7).
    """
    engine = getattr(args, "engine", None)
    if engine is not None:
        return str(engine)
    if getattr(args, "script", None) is None and not getattr(args, "stdin", False):
        return "tree"
    if getattr(args, "interpret", False):
        return "thir"
    return "native" if _native_requested(args) else "thir"


def _native_requested(args: argparse.Namespace) -> bool:
    """`run` compila? (ADR-0149). Só `--interpret` é o avaliador THIR."""
    if getattr(args, "interpret", False):
        return False
    return getattr(args, "script", None) is not None or getattr(args, "stdin", False)


def _terminate(process: subprocess.Popen[bytes]) -> None:
    """Mata o grupo do processo: o binário pode ter filhos (`std.proc`).

    Em POSIX o filho nasce na mesma sessão do CLI; sem o grupo, um `timeout`
    deixaria processos órfãos segurando pipes.
    """
    if process.poll() is not None:
        return
    if os.name == "posix":
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            return
        except OSError:
            pass
    process.kill()


def _run_failure_hint(lox: Loxia) -> None:
    """Dica acionável depois de uma recusa do AOT (o batch já foi impresso)."""
    errors = [item for item in lox.reporter.batch().diagnostics if item.severity is Severity.ERROR]
    if not errors:
        return
    if all(item.code is Code.MISSING_ANNOTATION for item in errors):
        print(_INTERPRET_HINT, file=sys.stderr)
    elif any(item.code is Code.NATIVE_TOOLCHAIN for item in errors):
        print(_TOOLCHAIN_HINT, file=sys.stderr)


def _execute_native(
    lox: Loxia,
    args: argparse.Namespace,
    binary: Path,
    *,
    extra_args: Sequence[str] = (),
    extra_env: Mapping[str, str] | None = None,
) -> int:
    """Executa o binário com o stdio herdado; exit code e timeout são os do CLI.

    `extra_args` fica antes dos argumentos do programa: é o caminho do payload no THIR
    eval (o programa avaliado nunca vê o arquivo; ADR-0157 §5).
    """
    milliseconds = getattr(args, "timeout", None)
    script_args = list(getattr(args, "script_args", None) or ())
    child_env = None
    if extra_env:
        child_env = dict(os.environ)
        child_env.update(extra_env)
    try:
        process = subprocess.Popen(
            [str(binary), *extra_args, *script_args],
            # Sessão própria: o `--timeout` mata o grupo do programa sem levar o
            # CLI junto (o Ctrl-C do terminal continua chegando no CLI, que
            # termina o filho no `KeyboardInterrupt`).
            start_new_session=os.name == "posix",
            env=child_env,
        )
    except OSError:
        # Caminho defensivo (binário do cache removido entre locate e exec): vira
        # diagnóstico no envelope, nunca texto humano misturado ao canal JSON.
        lox.reporter.backend_error(
            None,
            "internal error: cannot execute the native binary.",
            code=Code.BACKEND_INTERNAL,
        )
        return 65
    try:
        code = process.wait(timeout=milliseconds / 1000 if milliseconds else None)
    except subprocess.TimeoutExpired:
        _terminate(process)
        process.wait()
        lox.report_timeout("run", milliseconds or 0)
        sys.exit(124)
    except KeyboardInterrupt:
        _terminate(process)
        process.wait()
        sys.exit(130)
    return code


def _run_build_flags(
    lox: Loxia,
    args: argparse.Namespace,
    *,
    backend: str = REFERENCE_BACKEND,
) -> tuple[str, ...]:
    """Flags que compõem a chave do cache de `run` (inclui a identidade do backend)."""
    flags = [
        "emit=exe",
        f"backend={backend}",
        f"debug={int(lox.debug)}",
        f"heap={getattr(args, 'max_heap', None) or 0}",
        f"werror={int(getattr(args, 'werror', False))}",
        f"sandbox={int(getattr(args, 'sandbox', False))}",
    ]
    for name in ("frozen", "offline"):
        if getattr(args, name, False):
            flags.append(name)
    cache_dir_arg = getattr(args, "cache_dir", None)
    if cache_dir_arg:
        flags.append(f"cache-dir={cache_dir_arg}")
    for path in getattr(args, "module_path", None) or ():
        flags.append(f"module-path={path}")
    return tuple(flags)


def _run_native(lox: Loxia, args: argparse.Namespace, *, source: str) -> NoReturn:
    """Compila (ou reusa do cache) e executa o binário — o `run` padrão (ADR-0149).

    Em `--json`/`--json-lines` o runtime escreve registros no canal privado via
    `LOX_DIAGNOSTICS*`; o CLI lê, valida e monta o envelope v2 (ADR-0169).
    """
    from loxia import native_cache
    from loxia.diagnostics_channel import DiagnosticsSink, RecordError, internal_diagnostic

    lox.set_diagnostic_engine("native")
    stream = _open_json_out(lox, args, engine="native")
    sink: DiagnosticsSink | None = None
    try:
        if stream is not None:
            lox.set_json_out(stream)
        if lox.json_lines:
            lox.begin_json_lines("run")
        if lox.error_format == "json":
            sink = DiagnosticsSink()
        if getattr(args, "stdin", False):
            # O entry é só a identidade do cache/nome; o display é `lox._file`.
            entry = Path(args.file_name) if args.file_name else Path("stdin.lx")
        else:
            assert args.script is not None
            entry = Path(args.script).resolve()
        statements = lox.prepare(source)
        if statements is None:
            lox.flush("run", exit_code=65, always=True, engine="native")
            sys.exit(65)

        max_heap = getattr(args, "max_heap", None)
        sandbox = bool(getattr(args, "sandbox", False))
        flags = list(_run_build_flags(lox, args, backend=REFERENCE_BACKEND))
        request = native_cache.BuildRequest(
            entry=entry,
            flags=tuple(flags),
            stamp=native_cache.toolchain_stamp(),
        )
        key = native_cache.build_key(
            request,
            lox.closure_texts(),
            watched=lox.watched_files,
        )
        name = native_cache.entry_name(entry)
        no_cache = bool(getattr(args, "no_cache", False))
        cache_dir = None if no_cache else native_cache.directory("run")

        def build(target: Path) -> str | None:
            ok = lox.compile_prepared(
                statements,
                emit="exe",
                output=target,
                stem=entry.stem,
                max_heap=max_heap,
                command="run",
                # `run` não emite warnings (o binário também não; I1 compara stderr).
                warn_unused=False,
                sandbox=sandbox,
                emit_success=False,
            )
            return None if ok else "native build failed"

        def execute(binary: Path) -> NoReturn:
            diagnostic_env = None
            if sink is not None:
                diagnostic_env = sink.env()
            elif lox.error_format == "short":
                diagnostic_env = {"LOX_DIAGNOSTICS": "short"}
            code = _execute_native(lox, args, binary, extra_env=diagnostic_env)
            extra: list[dict[str, object]] = []
            if sink is not None:
                try:
                    extra = sink.diagnostics()
                except RecordError as error:
                    extra = [internal_diagnostic(f"invalid diagnostic record: {error}")]
                if (
                    code == 65
                    and not extra
                    and _empty_sink(sink.path)
                    and not lox.reporter.batch().diagnostics
                ):
                    extra = [
                        internal_diagnostic(
                            "the native runtime failed without a diagnostic record."
                        )
                    ]
            lox.flush_batch(
                lox.reporter.batch(),
                "run",
                exit_code=code,
                always=True,
                engine="native",
                extra=extra,
            )
            sys.exit(code)

        with tempfile.TemporaryDirectory(prefix="lox-run-") as scratch:
            fallback = Path(scratch) / name
            if cache_dir is None:
                if build(fallback) is not None:
                    if lox.error_format != "json":
                        _run_failure_hint(lox)
                    sys.exit(65)
                execute(fallback)
            cached = native_cache.locate(cache_dir, key, name)
            if cached is not None:
                execute(cached)
            built, _error = native_cache.store(
                cache_dir,
                key,
                name,
                build,
                fallback=fallback,
            )
            if built is None:
                if lox.error_format != "json":
                    _run_failure_hint(lox)
                sys.exit(65)
            native_cache.enforce_limit(protect=[Path(built)])
            execute(Path(built))
    finally:
        if sink is not None:
            sink.close()
        lox.set_json_out(None)
        if stream is not None:
            stream.close()


def _thir_payload(
    lox: Loxia,
    args: argparse.Namespace,
    source: str,
    *,
    command: str = "run",
    mode: CheckMode = CheckMode.RUN,
    warn_unused: bool = False,
) -> Path | None:
    """Escreve o payload `canonical` do programa num arquivo `0600` de vida curta.

    O arquivo existe só para o motor ler: stdin/stdout continuam do programa
    (ADR-0157 §3). `--keep-thir PATH` grava no caminho pedido e o mantém para debug;
    o caminho em si nunca entra na saída (I3). `command`/`mode`/`warn_unused` são do
    caminho que pede o payload: `run --engine=thir` usa `CheckMode.RUN` como o tree-walk
    (ADR-0169), `build --emit=c` é estrito como o `build --emit=thir`.
    """
    from loxia_core.thir.serialize import ThirFormatError
    from loxia_core.thir.serialize import canonical as dump_payload

    statements = lox.prepare(source)
    if statements is None:
        lox.flush(command, exit_code=65, always=True)
        return None
    module = lox.prepare_thir(statements, command=command, warn_unused=warn_unused, mode=mode)
    if module is None:
        return None
    try:
        text = dump_payload(module)
    except ThirFormatError as error:
        lox.reporter.backend_error(
            None, f"internal THIR serialization error: {error}", code=Code.BACKEND_INTERNAL
        )
        lox.flush(command, exit_code=65, always=True)
        return None

    keep = getattr(args, "keep_thir", None)
    if keep:
        path = Path(keep)
        try:
            path.write_text(text, encoding="utf-8")
        except OSError as error:
            lox.reporter.backend_error(
                None,
                f"internal error: cannot write the THIR payload ({_os_error(error)}).",
                code=Code.BACKEND_INTERNAL,
            )
            lox.flush(command, exit_code=65, always=True)
            return None
        return path

    try:
        handle, name = tempfile.mkstemp(prefix="lox-thir-", suffix=".json")
    except OSError as error:
        _payload_write_error(lox, error)
        return None
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(handle, 0o600)
        os.write(handle, text.encode("utf-8"))
    except OSError as error:
        Path(name).unlink(missing_ok=True)
        _payload_write_error(lox, error)
        return None
    except BaseException:
        # Ctrl-C/SIGTERM no meio da escrita não pode deixar o temporário para trás.
        Path(name).unlink(missing_ok=True)
        raise
    finally:
        os.close(handle)
    return Path(name)


def _os_error(error: OSError) -> str:
    """Mensagem estável do SO: nunca o caminho (I3: nada de path absoluto na saída)."""
    return error.strerror or "I/O error"


def _payload_write_error(lox: Loxia, error: OSError) -> None:
    lox.reporter.backend_error(
        None,
        f"internal error: cannot write the THIR payload ({_os_error(error)}).",
        code=Code.BACKEND_INTERNAL,
    )
    lox.flush("run", exit_code=65, always=True)


def _empty_sink(path: Path) -> bool:
    try:
        return path.stat().st_size == 0
    except OSError:
        return True


def _run_thir(lox: Loxia, args: argparse.Namespace, *, source: str) -> NoReturn:
    """`run --engine=thir`: THIR do checker Python + avaliador em Loxia (ADR-0157).

    A ordem importa: parse/resolver/check e THIR vêm **antes** de qualquer build, então
    uma recusa de compilação continua exit 65 sem toolchain — é o bloco `recusas` do G1.
    Em `--json`/`--json-lines` o avaliador escreve registros no canal privado, o CLI
    monta o envelope v2 e o `--json-out` o leva a um arquivo (ADR-0169).
    """
    from loxia import thir_eval
    from loxia.diagnostics_channel import DiagnosticsSink, RecordError, internal_diagnostic

    lox.set_diagnostic_engine("thir")
    keep = bool(getattr(args, "keep_thir", None))
    stream = _open_json_out(lox, args, engine="thir")
    sink: DiagnosticsSink | None = None
    payload: Path | None = None
    try:
        if stream is not None:
            lox.set_json_out(stream)
        if lox.json_lines:
            lox.begin_json_lines("run")
        if lox.error_format == "json":
            sink = DiagnosticsSink()
        payload = _thir_payload(lox, args, source)
        if payload is None:
            sys.exit(65)
        evaluator = thir_eval.Evaluator()
        binary = evaluator.ensure()
        if binary is None:
            missing = evaluator.toolchain_missing()
            lox.reporter.backend_error(
                None,
                CODE_DESCRIPTIONS[Code.NATIVE_TOOLCHAIN]
                if missing
                else "internal error: cannot build the THIR evaluator.",
                code=Code.NATIVE_TOOLCHAIN if missing else Code.BACKEND_INTERNAL,
            )
            lox.flush("run", exit_code=65, always=True, engine="thir")
            if missing and lox.error_format != "json":
                print(_THIR_TOOLCHAIN_HINT, file=sys.stderr)
            sys.exit(65)
        # Flags do avaliador antes do payload; o programa não as vê em `args()` e o
        # ambiente herdado não liga o perfil (ADR-0157 §5/§6).
        engine_args: list[str] = []
        if sink is not None:
            engine_args.extend(sink.argv())
        elif lox.error_format == "short":
            engine_args.extend(("--diagnostics", "short"))
        if getattr(args, "sandbox", False):
            engine_args.append("--sandbox")
        engine_args.append(str(payload))
        code = _execute_native(lox, args, binary, extra_args=engine_args)
        extra: list[dict[str, object]] = []
        if sink is not None:
            try:
                extra = sink.diagnostics()
            except RecordError as error:
                extra = [internal_diagnostic(f"invalid diagnostic record: {error}")]
            if code == 65 and not extra and _empty_sink(sink.path):
                # Sem nem o marcador de início, o canal falhou (escrita negada); um
                # `os.exit(65)` do programa deixa o marcador e é um exit normal.
                extra = [
                    internal_diagnostic("the THIR evaluator failed without a diagnostic record.")
                ]
        lox.flush_batch(
            lox.reporter.batch(),
            "run",
            exit_code=code,
            always=True,
            engine="thir",
            extra=extra,
        )
        sys.exit(code)
    finally:
        if sink is not None:
            sink.close()
        lox.set_json_out(None)
        if stream is not None:
            stream.close()
        if payload is not None and not keep:
            payload.unlink(missing_ok=True)


def _build_c(lox: Loxia, args: argparse.Namespace, *, source: str) -> NoReturn:
    """`build --emit=c`: THIR do checker Python + compilador em Loxia (ADR-0171).

    A ordem é a do `--emit=thir`: parse/resolver/check/THIR vêm **antes** de qualquer
    build, então uma recusa continua exit 65 sem toolchain. Na S1 o compilador lê o
    payload e recusa todo módulo com `E4001`; não existe fallback para o backend Python.
    """
    from loxia import c_backend
    from loxia.diagnostics_channel import DiagnosticsSink, RecordError, internal_diagnostic

    sink: DiagnosticsSink | None = None
    payload: Path | None = None
    c_path: Path | None = None
    try:
        if lox.json_lines:
            lox.begin_json_lines("build")
        if lox.error_format == "json":
            sink = DiagnosticsSink()
        payload = _thir_payload(
            lox,
            args,
            source,
            command="build",
            mode=CheckMode.STRICT,
            warn_unused=True,
        )
        if payload is None:
            sys.exit(65)
        compiler = c_backend.Compiler()
        binary = compiler.ensure()
        if binary is None:
            # O stage0 reporta no reporter da própria sessão (que nunca renderiza): o
            # batch entra no canal do CLI uma vez, no formato pedido. Sem diagnóstico
            # (falha silenciosa do build), o driver reporta o erro interno.
            batch = compiler.diagnostics()
            if batch.diagnostics:
                lox.flush_batch(batch, "build", exit_code=65, always=True)
            else:
                lox.reporter.backend_error(
                    None,
                    "internal error: cannot build the C compiler.",
                    code=Code.BACKEND_INTERNAL,
                )
                lox.flush("build", exit_code=65, always=True)
            if compiler.toolchain_missing() and lox.error_format != "json":
                print(_C_BACKEND_TOOLCHAIN_HINT, file=sys.stderr)
            sys.exit(65)
        engine_args: list[str] = []
        if sink is not None:
            engine_args.extend(sink.argv())
        elif lox.error_format == "short":
            engine_args.extend(("--diagnostics", "short"))
        if getattr(args, "debug", False):
            engine_args.append("--debug")
        if getattr(args, "sandbox", False):
            # Perfil `--sandbox` (ADR-0128 §6): o compilador C baixa a capacidade
            # ambiental para `lox_panic` no parêntese, como o lowering congelado.
            engine_args.append("--sandbox")
        handle, name = tempfile.mkstemp(prefix="lox-c-backend-", suffix=".c")
        os.close(handle)
        c_path = Path(name)
        engine_args.extend(("--out", str(c_path)))
        code = c_backend.invoke(binary, payload, extra=engine_args)
        if code is None:
            lox.reporter.backend_error(
                None,
                "internal error: cannot execute the C compiler.",
                code=Code.BACKEND_INTERNAL,
            )
            lox.flush("build", exit_code=65, always=True)
            sys.exit(65)
        if code == 0:
            # Sucesso sem C é falha de contrato do compilador, nunca um build "verde"
            # sem artefato. A recusa não cria o arquivo, então ele tem que existir aqui.
            if not c_path.exists() or c_path.stat().st_size == 0:
                lox.reporter.backend_error(
                    None,
                    "internal error: the C compiler reported success without emitting C.",
                    code=Code.BACKEND_INTERNAL,
                )
                lox.flush("build", exit_code=65, always=True)
                sys.exit(65)
            try:
                if args.output is not None:
                    shutil.move(str(c_path), args.output)
                else:
                    sys.stdout.write(c_path.read_text(encoding="utf-8"))
            except OSError as error:
                lox.reporter.backend_error(
                    None,
                    f"internal error: cannot write the C output ({error.strerror or 'I/O error'}).",
                    code=Code.BACKEND_INTERNAL,
                )
                lox.flush("build", exit_code=65, always=True)
                sys.exit(65)
            lox.flush("build", exit_code=0, always=True)
            sys.exit(0)
        extra: list[dict[str, object]] = []
        if sink is not None:
            try:
                extra = sink.diagnostics()
            except RecordError as error:
                extra = [internal_diagnostic(f"invalid diagnostic record: {error}")]
            if code == 65 and not extra and _empty_sink(sink.path):
                extra = [internal_diagnostic("the C compiler failed without a diagnostic record.")]
        lox.flush_batch(lox.reporter.batch(), "build", exit_code=code, always=True, extra=extra)
        sys.exit(code)
    finally:
        if c_path is not None:
            c_path.unlink(missing_ok=True)
        if sink is not None:
            sink.close()
        if payload is not None and not getattr(args, "keep_thir", None):
            payload.unlink(missing_ok=True)


def cache_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    """`loxia cache path|prune`: inspeciona e limita o cache de binários."""
    from loxia import native_cache

    if args.action == "path":
        root = native_cache.cache_root()
        if root is None:
            print("error: cannot create the cache directory.", file=sys.stderr)
            sys.exit(1)
        if args.json:
            print(
                json.dumps(
                    {"path": str(root), "bytes": native_cache.cache_size(root)},
                    ensure_ascii=False,
                )
            )
        else:
            print(root)
        return
    result = native_cache.prune(max_bytes=args.max_size, dry_run=args.dry_run)
    if args.json:
        print(
            json.dumps(
                {
                    "removed": result.removed,
                    "freed": result.freed,
                    "remaining": result.remaining,
                    "dry_run": args.dry_run,
                },
                ensure_ascii=False,
            )
        )
    else:
        print(native_cache.summarize(result, dry_run=args.dry_run))
    sys.exit(0)


def fmt_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    from loxia.formatter import format_source
    from loxia.formatter.edits import build_edits, edits_json, unified_diff
    from loxia.formatter.targets import TargetError, TargetNotFoundError, resolve_targets
    from loxia_core.diagnostics.diagnostic import DiagnosticBatch

    if args.stdin and args.paths:
        parser.error("--stdin cannot be combined with paths")
    if not args.stdin and not args.paths:
        parser.error("fmt requires a path (or --stdin)")
    if args.file_name is not None and not args.stdin:
        parser.error("--file-name requires --stdin")
    if args.stdin and args.exclude:
        parser.error("--exclude requires paths")
    if args.max_errors < 0:
        parser.error("--max-errors must be non-negative")
    if not 20 <= args.max_width <= 1000:
        parser.error("--max-width must be between 20 and 1000")
    if args.edits is not None and not args.check:
        parser.error("--edits=json requires --check")
    if args.diff and args.edits is not None:
        parser.error("--diff cannot be combined with --edits")

    targets: list[Path] = []
    if not args.stdin:
        try:
            targets = resolve_targets(args.paths, excludes=args.exclude)
        except TargetNotFoundError as exc:
            print(
                f"Erro: Arquivo '{display_path(str(exc))}' não encontrado.",
                file=sys.stderr,
            )
            sys.exit(66)
        except TargetError as exc:
            parser.error(str(exc))
        if args.edits is not None and len(targets) != 1:
            parser.error("--edits=json requires exactly one file")

    lox = Loxia(
        error_format=("json" if args.json or args.json_lines else args.error_format),
        color=args.color,
        max_errors=args.max_errors,
        json_lines=args.json_lines,
    )

    json_batches: list[DiagnosticBatch] = []

    def flush_result(label: str, source: str) -> Formatted | None:
        lox.reporter.reset()
        lox.reporter.file = label
        result = format_source(source, reporter=lox.reporter, max_width=args.max_width)
        if result is None:
            if lox.error_format == "json":
                json_batches.append(lox.reporter.batch())
                lox.reporter.reset()
            else:
                lox.flush("fmt", exit_code=65, always=True)
        return result

    if args.stdin:
        source = _set_source(lox, path=None, stdin=True, file_name=args.file_name)
        label = _display_name(args.file_name) if args.file_name else "<stdin>"
        lox.reporter.file = label
        result = format_source(source, reporter=lox.reporter, max_width=args.max_width)
        if result is None:
            lox.flush("fmt", exit_code=65, always=True)
            sys.exit(65)

        if args.diff:
            if result.changed:
                sys.stdout.write(unified_diff(label, source, result.text))
            sys.exit(1 if result.changed else 0)
        if args.check:
            if args.edits == "json":
                payload = {
                    "file": label,
                    "changed": result.changed,
                    "max_width": args.max_width,
                    "text": result.text,
                    "edits": edits_json(build_edits(source, result.text)),
                }
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            sys.exit(1 if result.changed else 0)
        sys.stdout.write(result.text)
        sys.stdout.flush()
        return

    formatted: list[tuple[Path, str, str, Formatted]] = []
    labels = _display_labels(targets)
    failed = False
    for target, label in zip(targets, labels, strict=True):
        lox.use_file(label, module_root=target.resolve().parent)
        try:
            source = _read_source(str(target))
        except UnicodeDecodeError:
            print(f"Erro: '{label}' não é UTF-8 válido.", file=sys.stderr)
            sys.exit(66)
        except OSError as exc:
            print(
                f"Erro: não foi possível ler '{label}': {exc.strerror or exc}",
                file=sys.stderr,
            )
            sys.exit(66)
        result = flush_result(label, source)
        if result is None:
            failed = True
            continue
        formatted.append((target, label, source, result))

    if json_batches:
        combined = DiagnosticBatch(
            diagnostics=tuple(
                diagnostic for batch in json_batches for diagnostic in batch.diagnostics
            ),
            suppressed=sum(batch.suppressed for batch in json_batches),
        )
        lox.flush_batch(combined, "fmt", exit_code=65, always=True)

    if args.diff:
        changed = False
        for _target, label, source, result in formatted:
            if result.changed:
                changed = True
                sys.stdout.write(unified_diff(label, source, result.text))
        sys.exit(65 if failed else (1 if changed else 0))

    if args.check:
        if args.edits == "json":
            if failed or not formatted:
                sys.exit(65)
            _target, label, source, result = formatted[0]
            payload = {
                "file": label,
                "changed": result.changed,
                "max_width": args.max_width,
                "text": result.text,
                "edits": edits_json(build_edits(source, result.text)),
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            sys.exit(1 if result.changed else 0)
        sys.exit(65 if failed else (1 if any(r.changed for *_, r in formatted) else 0))

    if failed:
        sys.exit(65)
    for target, _label, _source, result in formatted:
        if result.changed:
            target.write_text(result.text, encoding="utf-8")
    sys.exit(0)


def _display_path(path: Path) -> str:
    """Nome determinístico: relativo ao cwd quando possível, nunca absoluto."""
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.name


def _display_labels(paths: Sequence[Path]) -> list[str]:
    """Labels únicos: basename fora do cwd, com sufixo de diretório quando colidem."""
    labels = [_display_path(path) for path in paths]
    counts = Counter(labels)
    result: list[str] = [""] * len(labels)
    used: set[str] = set()
    for index, label in enumerate(labels):
        if counts[label] == 1:
            result[index] = label
            used.add(label)
    for index, path in enumerate(paths):
        label = labels[index]
        if counts[label] == 1:
            continue
        parts = path.resolve().parts
        candidate = label
        for depth in range(2, len(parts) + 1):
            candidate = "/".join(parts[-depth:])
            if candidate not in used:
                break
        result[index] = candidate
        used.add(candidate)
    return result


def _display_name(name: str) -> str:
    """`--file-name` lógico: preserva nomes relativos, corta qualquer path absoluto."""
    path = Path(name)
    return path.name if path.is_absolute() else name


def doc_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    if args.script and args.stdin:
        parser.error("--stdin cannot be combined with a script")
    if not args.script and not args.stdin:
        parser.error("doc requires a script (or --stdin)")
    if args.file_name is not None and not args.stdin:
        parser.error("--file-name requires --stdin")
    if args.max_errors < 0:
        parser.error("--max-errors must be non-negative")
    lox = Loxia(
        error_format=args.error_format,
        color=args.color,
        max_errors=args.max_errors,
    )
    source = _set_source(
        lox,
        path=args.script,
        stdin=args.stdin,
        file_name=args.file_name,
    )
    if not lox.document(source, json_output=args.json):
        sys.exit(65)


def _run_scaffold(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    *,
    command: str,
) -> None:
    from loxia.scaffold import ScaffoldError, create, validate_name

    _validate(args, parser, command=command)
    lox = make_loxia(args)
    if args.name is not None:
        try:
            validate_name(args.name)
        except ScaffoldError as error:
            parser.error(error.message)
    target = Path(args.path)
    try:
        project = create(
            target,
            name=args.name,
            git=not args.no_git,
            require_new=command == "new",
            library=args.lib,
        )
    except ScaffoldError as error:
        lox.reporter.error(
            manifest_token(target / "loxia.toml"),
            error.message,
            code=Code.SCAFFOLD_STATE,
        )
        lox.flush(command, exit_code=65, always=True)
        sys.exit(65)
    shown = display_path(project.path, cwd=Path.cwd())
    if args.json:
        print(
            json.dumps(
                {
                    "path": shown,
                    "name": project.name,
                    "files": list(project.files),
                    "git": project.git_initialized,
                },
                ensure_ascii=False,
            )
        )
        return
    verb = "Created" if command == "new" else "Initialized"
    print(f"{verb} project '{project.name}' at '{shown}'.")


def _dependency_failure(
    lox: Loxia,
    command: str,
    path: Path,
    message: str,
    *,
    line: int = 1,
    column: int = 1,
) -> NoReturn:
    lox.dependency_error(path, message, line=line, column=column)
    lox.flush(command, exit_code=65, always=True)
    sys.exit(65)


def _project_manifest(lox: Loxia, command: str) -> Manifest:
    manifest_path = discover_manifest(Path.cwd())
    if manifest_path is None:
        _dependency_failure(lox, command, Path.cwd() / MANIFEST_NAME, "No loxia.toml found.")
    manifest = lox._load_manifest(manifest_path)
    if manifest is None:
        lox.flush(command, exit_code=65, always=True)
        sys.exit(65)
    return manifest


def _edit_failure(
    lox: Loxia,
    command: str,
    path: Path,
    error: ManifestEditError,
) -> NoReturn:
    lox.reporter.error(
        manifest_token(path, error.line, error.column),
        error.message,
        code=Code.MANIFEST_EDIT,
    )
    lox.flush(command, exit_code=65, always=True)
    sys.exit(65)


def _dependency_spec(args: argparse.Namespace, parser: argparse.ArgumentParser) -> DependencySpec:
    path = getattr(args, "path", None)
    git = getattr(args, "git", None)
    rev = getattr(args, "rev", None)
    if (path is None) == (git is None):
        parser.error("use exactly one of --path or --git")
    if path is not None and rev is not None:
        parser.error("--rev is only valid with --git")
    if git is not None and rev is None:
        parser.error("--git requires --rev")
    return DependencySpec(path=path, git=git, rev=rev)


def _relock(lox: Loxia, command: str, manifest: Manifest) -> None:
    lock_path = manifest.path.parent / LOCK_NAME
    try:
        lock = lock_manifest(manifest, offline=lox.offline, cache_dir=lox.cache_dir)
        write_lock(lock_path, lock)
    except LockError as error:
        _dependency_failure(
            lox, command, lock_path, error.message, line=error.line, column=error.column
        )
    except DependencyError as error:
        _dependency_failure(lox, command, manifest.path, error.message)


def _run_edit(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    *,
    command: str,
) -> None:
    _validate(args, parser, command=command)
    lox = make_loxia(args)
    spec = _dependency_spec(args, parser) if command == "add" else None
    try:
        validate_dependency_name(args.name)
    except ManifestEditError as error:
        parser.error(error.message)
    manifest_path = discover_manifest(Path.cwd())
    if manifest_path is None:
        _dependency_failure(lox, command, Path.cwd() / MANIFEST_NAME, "No loxia.toml found.")
    if lox._load_manifest(manifest_path) is None:
        lox.flush(command, exit_code=65, always=True)
        sys.exit(65)

    old_text = read_manifest_text(manifest_path)
    try:
        if command == "add":
            assert spec is not None
            result = add_dependency(manifest_path, old_text, args.name, spec)
        else:
            result = remove_dependency(manifest_path, old_text, args.name)
    except ManifestEditError as error:
        _edit_failure(lox, command, manifest_path, error)
    except ManifestError as error:
        lox.reporter.error(
            manifest_token(manifest_path, error.line, error.column),
            error.message,
            code=Code.SYNTAX_UNEXPECTED,
        )
        lox.flush(command, exit_code=65, always=True)
        sys.exit(65)

    if not result.changed:
        if args.json:
            print(
                json.dumps(
                    {"manifest": manifest_path.name, "changed": False, "dry_run": False},
                    ensure_ascii=False,
                )
            )
        else:
            print(f"Dependency '{args.name}' is already declared.")
        return
    if args.dry_run:
        diff = unified_diff(old_text, result.text, manifest_path.name)
        if args.json:
            print(
                json.dumps(
                    {
                        "manifest": manifest_path.name,
                        "changed": True,
                        "dry_run": True,
                        "diff": diff,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print(diff, end="")
        return
    write_manifest_text(manifest_path, result.text)
    if args.lock:
        _relock(lox, command, result.manifest)
    if args.json:
        print(
            json.dumps(
                {"manifest": manifest_path.name, "changed": True, "dry_run": False},
                ensure_ascii=False,
            )
        )
        return
    verb = "Added" if command == "add" else "Removed"
    preposition = "to" if command == "add" else "from"
    print(f"{verb} dependency '{args.name}' {preposition} {manifest_path.name}.")


def add_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _run_edit(args, parser, command="add")


def remove_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _run_edit(args, parser, command="remove")


def lock_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _validate(args, parser, command="lock")
    lox = make_loxia(args)
    manifest = _project_manifest(lox, "lock")
    lock_path = manifest.path.parent / LOCK_NAME
    try:
        lock = lock_manifest(manifest, offline=args.offline, cache_dir=lox.cache_dir)
        if args.check:
            if not lock_is_current(read_lock(lock_path), lock):
                print("loxia.lock is out of date; run 'loxia lock'.", file=sys.stderr)
                sys.exit(1)
            return
        write_lock(lock_path, lock)
    except LockError as error:
        _dependency_failure(
            lox,
            "lock",
            lock_path,
            error.message,
            line=error.line,
            column=error.column,
        )
    except DependencyError as error:
        _dependency_failure(lox, "lock", manifest.path, error.message)


def fetch_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _validate(args, parser, command="fetch")
    lox = make_loxia(args)
    manifest = _project_manifest(lox, "fetch")
    lock_path = manifest.path.parent / LOCK_NAME
    try:
        lock = read_lock(lock_path)
        fetch_dependencies(
            manifest,
            lock=lock,
            offline=args.offline,
            cache_dir=lox.cache_dir,
        )
    except LockError as error:
        _dependency_failure(
            lox,
            "fetch",
            lock_path,
            error.message,
            line=error.line,
            column=error.column,
        )
    except DependencyError as error:
        _dependency_failure(lox, "fetch", manifest.path, error.message)


def run_build(lox: Loxia, args: argparse.Namespace) -> None:
    source = _set_source(
        lox,
        path=args.script,
        stdin=False,
        file_name=None,
    )
    if args.emit == "c":
        _build_c(lox, args, source=source)
        return
    destination = Path(args.output) if args.output is not None else None
    ok = lox.build(
        source,
        emit=args.emit,
        output=destination,
        stem=Path(args.script).stem,
        max_heap=args.max_heap,
        sandbox=getattr(args, "sandbox", False),
    )
    sys.exit(0 if ok else 65)


def _snapshot(paths: list[Path]) -> tuple[tuple[str, int | None, int | None], ...]:
    snapshot: list[tuple[str, int | None, int | None]] = []
    for path in sorted(set(paths)):
        try:
            stat = os.stat(path)
        except OSError:
            snapshot.append((str(path), None, None))
        else:
            snapshot.append((str(path), stat.st_mtime_ns, stat.st_size))
    return tuple(snapshot)


def watch_check(lox: Loxia, args: argparse.Namespace) -> None:
    assert args.script is not None
    entry = Path(args.script).resolve()
    last: tuple[tuple[str, int | None, int | None], ...] | None = None
    revision = 0
    try:
        while True:
            paths = [entry, *lox.watched_files]
            current = _snapshot(paths)
            if current != last:
                source = _read_source(args.script)
                lox.use_file(display_path(args.script), module_root=entry.parent)
                code = lox.check(source, emit=False)
                lox.flush("check", exit_code=code, always=True, revision=revision)
                last = _snapshot([entry, *lox.watched_files])
                revision += 1
            time.sleep(_WATCH_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        sys.exit(130)


# O `capabilities` tem o próprio contrato: não acompanha o `schema_version` do
# envelope de diagnóstico (ADR-0169).
CAPABILITIES_SCHEMA_VERSION = 1


def _capabilities_payload() -> dict[str, object]:
    commands: list[dict[str, object]] = [
        {
            "name": "run",
            "features": [
                "aot",
                "interpret",
                "no-cache",
                "max-heap",
                "json",
                "json-lines",
                "json-out",
                "stdin",
                "timeout",
                "sandbox",
                "frozen",
                "offline",
                "cache-dir",
            ],
        },
        {
            "name": "repl",
            "features": ["json", "json-lines", "debug", "module-path"],
        },
        {"name": "new", "features": ["name", "no-git", "json"]},
        {"name": "init", "features": ["name", "no-git", "json"]},
        {
            "name": "check",
            "features": [
                "json",
                "json-lines",
                "stdin",
                "timeout",
                "watch",
                "frozen",
                "offline",
                "cache-dir",
            ],
        },
        {
            "name": "build",
            "features": ["json", "json-lines", "frozen", "offline", "cache-dir"],
        },
        {
            "name": "ast",
            "features": ["json", "json-lines", "stdin", "frozen", "offline", "cache-dir"],
        },
        {"name": "fmt", "features": ["check", "stdin"]},
        {"name": "fix", "features": ["apply", "json"]},
        {
            "name": "test",
            "features": [
                "json",
                "filter",
                "only",
                "jobs",
                "isolate",
                "fail-fast",
                "native",
                "timeout",
                "frozen",
                "offline",
                "cache-dir",
            ],
        },
        {"name": "lock", "features": ["check", "offline", "cache-dir"]},
        {"name": "fetch", "features": ["offline", "cache-dir"]},
        {"name": "doc", "features": ["json", "stdin"]},
        {"name": "explain", "features": ["json"]},
        {"name": "capabilities", "features": ["json"]},
        {"name": "cache", "features": ["path", "prune", "max-size", "dry-run", "json"]},
        {
            "name": "mcp",
            "features": ["stdio", "tools"],
        },
        {
            "name": "lsp",
            "features": [
                "stdio",
                "hover",
                "definition",
                "documentSymbol",
                "completion",
                "signatureHelp",
                "inlayHint",
                "formatting",
                "codeAction",
                "rename",
                "workspaceSymbol",
                "semanticTokens",
            ],
        },
    ]
    codes = [
        {
            "code": code.value,
            "phase": CODE_PHASE[code].value,
            "description": CODE_DESCRIPTIONS[code],
        }
        for code in sorted(Code, key=lambda item: item.value)
    ]
    return {
        "schema_version": CAPABILITIES_SCHEMA_VERSION,
        "version": __version__,
        "program": "loxia",
        "commands": commands,
        "error_formats": ["human", "short", "json"],
        "jsonl_events": ["start", "diagnostic", "summary"],
        "codes": codes,
        "limits": {
            "max_call_depth": MAX_CALL_DEPTH,
            "stack_budget_bytes": STACK_BUDGET_BYTES,
            "default_heap_bytes": DEFAULT_HEAP_BYTES,
        },
        "primitives": [
            {
                "name": primitive.lox,
                "group": primitive.group,
                "layer": primitive.layer,
                "ambient": primitive.ambient,
                "native_only": primitive.native_only,
                "site": primitive.site,
            }
            for primitive in kernel_primitives()
        ],
        "native_modules": [
            {
                "name": module,
                "budget": budget,
                "used": sum(1 for primitive in PRIMITIVES if primitive.group == module),
            }
            for module, budget in sorted(NATIVE_MODULE_BUDGET.items())
        ],
        "kernel_budget": {"total": KERNEL_BUDGET, "groups": GROUP_BUDGET},
        "warnings": {"codes": ["W1001"], "werror": True},
        "fixes": {
            "applicability": ["safe", "unsafe"],
            "implemented": True,
        },
    }


def _print_capabilities(as_json: bool) -> None:
    payload = _capabilities_payload()
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    commands = cast(list[dict[str, object]], payload["commands"])
    primitives = cast(list[dict[str, object]], payload["primitives"])
    groups = Counter(str(primitive["group"]) for primitive in primitives)
    layers = Counter(str(primitive["layer"]) for primitive in primitives)
    print(f"loxia {payload['version']}")
    print("commands: " + ", ".join(str(command["name"]) for command in commands))
    print("error formats: " + ", ".join(cast(list[str], payload["error_formats"])))
    print("jsonl events: " + ", ".join(cast(list[str], payload["jsonl_events"])))
    print(
        f"primitives: {len(primitives)} ("
        + ", ".join(f"{group} {count}" for group, count in sorted(groups.items()))
        + ")"
    )
    print("layers: " + ", ".join(f"{layer} {count}" for layer, count in sorted(layers.items())))
    modules = cast(list[dict[str, object]], payload["native_modules"])
    print(
        "native modules: "
        + ", ".join(f"{module['name']} {module['used']}/{module['budget']}" for module in modules)
    )
    print(f"max call depth: {MAX_CALL_DEPTH}")
    print(f"default heap: {DEFAULT_HEAP_BYTES // 1024**2}M")


def _explain(code_text: str, as_json: bool) -> None:
    try:
        code = Code(code_text.upper())
    except ValueError:
        print(f"Erro: código de diagnóstico desconhecido: {code_text}", file=sys.stderr)
        sys.exit(2)

    phase = CODE_PHASE[code]
    description = CODE_DESCRIPTIONS[code]
    if as_json:
        print(
            json.dumps(
                {
                    "code": code.value,
                    "phase": phase.value,
                    "severity": (
                        Severity.WARNING.value
                        if code.value.startswith("W")
                        else Severity.ERROR.value
                    ),
                    "description": description,
                    "doc": "docs/spec/erros.md",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    print(f"{code.value} ({phase.value}): {description}")
    print("See docs/spec/erros.md.")


# -- pontos de entrada por comando -------------------------------------------


def run_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _validate(args, parser, command="run")
    run_source(make_loxia(args), args, command="run")


def repl_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _validate(args, parser, command="repl")
    make_loxia(args).run_prompt()


def check_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _validate(args, parser, command="check")
    lox = make_loxia(args)
    if args.watch:
        watch_check(lox, args)
    else:
        run_source(lox, args, command="check")


def ast_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _validate(args, parser, command="ast")
    run_source(make_loxia(args), args, command="ast")


def build_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _validate(args, parser, command="build")
    run_build(make_loxia(args), args)


def new_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _run_scaffold(args, parser, command="new")


def init_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _run_scaffold(args, parser, command="init")


def explain_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _explain(args.code, args.json)


def capabilities_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    _print_capabilities(args.json)


def lsp_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    from loxia.lsp import main as lsp_main

    raise SystemExit(lsp_main())


def mcp_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    from loxia.mcp import main as mcp_main

    raise SystemExit(mcp_main())


def test_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    from loxia.test_runner import run_tests

    raise SystemExit(run_tests(args))


def fix_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    from loxia.fixer import run_fix_command

    raise SystemExit(run_fix_command(args))


Command = Callable[[argparse.Namespace, argparse.ArgumentParser], None]

HANDLERS: dict[str, Command] = {
    "run": run_command,
    "repl": repl_command,
    "new": new_command,
    "init": init_command,
    "add": add_command,
    "remove": remove_command,
    "check": check_command,
    "build": build_command,
    "ast": ast_command,
    "fmt": fmt_command,
    "doc": doc_command,
    "explain": explain_command,
    "capabilities": capabilities_command,
    "cache": cache_command,
    "lsp": lsp_command,
    "mcp": mcp_command,
    "test": test_command,
    "fix": fix_command,
    "lock": lock_command,
    "fetch": fetch_command,
}
