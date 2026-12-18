# SPDX-License-Identifier: MIT OR Apache-2.0
"""Bootstrap do compilador F4 (S8a, ADR-0171 §10).

O caminho é comportamental: o backend Python constrói o **stage0**, o stage0 lê o THIR
canônico do compilador e emite **C0**, C0 é compilado/linkado com o runtime e o teto de
heap do bootstrap para produzir o **stage1**, e o stage1 emite o mesmo C para o mesmo
payload. O stage1 e o C0 não mudam por caminho/PID/tempo na saída do gate.

O teto de 1 GiB é **só do bootstrap**. A medição de 2026-12-18, com o payload canônico
compacto que o `build --emit=c` usa (~16 MiB), mostrou que o self-compile não cabe em
512 MiB: o parse do JSON domina (~8,3 s de ~9,5 s e ~616 MiB de RSS) e 578 MiB é o menor
teto que completou localmente. O default do produto continua 512 MiB (ADR-0087/#488). O
tool não é um comando de produto: ele existe para `make c-bootstrap` e para a evidência
da S8.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from loxia import c_backend, native_cache
from loxia.c_backend import _BuildSession
from loxia_core.backend import driver
from loxia_core.execution.limits import DEFAULT_HEAP_BYTES, MAX_HEAP_BYTES, MIN_HEAP_BYTES
from loxia_core.semantics.check_mode import CheckMode
from loxia_core.thir.serialize import canonical as dump_payload
from tests.c_backend_harness import (
    BASE_FLAGS,
    SANITIZE,
    Toolchain,
    emitted_uses_regex,
)

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "loxia_core" / "c_backend" / "main.lx"
DISPLAY_ENTRY = "loxia_core/c_backend/main.lx"
CACHE_KIND = "c-bootstrap"

# Medido em 2026-12-18 com o payload compacto: 512 MiB e 577 MiB falham; 578 MiB completa.
# 1 GiB deixa margem para o Boehm conservador sem tocar no default do produto (512 MiB).
BOOTSTRAP_HEAP_BYTES = 1024 * 1024 * 1024
BOOTSTRAP_STAGE1_NAME = "stage1"
CACHE_VERSION = 2
BOOTSTRAP_STAGE0_FLAGS = (
    "stage=stage0",
    "path=python-stage0",
    f"cache-version={CACHE_VERSION}",
)


class BootstrapError(RuntimeError):
    """Falha determinística do bootstrap (com o estágio/diagnóstico na mensagem)."""


@dataclass(frozen=True)
class CanonicalPayload:
    """THIR v2 canônico do compilador, produzido pelo front/checker Python."""

    text: str
    digest: str
    decls: int
    statements: int
    files: int
    sources_digest: str


@dataclass(frozen=True)
class RunEvidence:
    """Saída de um processo mais RSS/tempo (voláteis; nunca entram no gate)."""

    returncode: int
    stdout: str
    stderr: str
    peak_rss_kb: int | None
    elapsed_seconds: float


@dataclass(frozen=True)
class BootstrapResult:
    """Artefatos e provas observáveis do bootstrap (o gate lê só a parte determinística)."""

    payload: CanonicalPayload
    c0: Path
    c0_digest: str
    c0_bytes: int
    stage0: Path
    stage1: Path
    stage1_emission_digest: str
    heap_bytes: int
    strict_compilers: tuple[str, ...]
    checks: tuple[tuple[str, str], ...]
    evidence: tuple[tuple[str, RunEvidence], ...]


def _digest_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _sources_digest(texts: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for name in sorted(texts):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(texts[name].encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def runtime_digest() -> str:
    """Identidade das unidades/headers do runtime que entram no link C."""
    digest = hashlib.sha256()
    runtime = ROOT / "runtime"
    for path in sorted(item for item in runtime.iterdir() if item.is_file()):
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _regex_digest() -> str:
    """Identidade do crate Rust/header de regex, usada só quando o C0 chama o motor."""
    digest = hashlib.sha256()
    base = ROOT / "native" / "regex"
    if not base.is_dir():
        return "missing"
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        parts = path.relative_to(base).parts
        if "target" in parts:
            continue
        digest.update(path.relative_to(base).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _harness_identity() -> dict[str, object]:
    """O stage1 linka pelo `Toolchain`, então o arquivo/flags do harness entram na chave."""
    return {
        "source": _digest_file(ROOT / "tests" / "c_backend_harness.py"),
        "base_flags": list(BASE_FLAGS),
        "sanitize": list(SANITIZE),
    }


def canonical_payload() -> CanonicalPayload:
    """Gera o THIR v2 canônico do compilador pelo front/checker Python."""
    lox = _BuildSession(check_on_run=False)
    lox.use_file(DISPLAY_ENTRY, module_root=ENTRY.parent)
    statements = lox.prepare(ENTRY.read_text(encoding="utf-8"))
    if statements is None:
        raise BootstrapError(
            _diagnostics_message("the compiler front end rejected its source", lox)
        )
    module = lox.prepare_thir(
        statements,
        command="build",
        warn_unused=True,
        mode=CheckMode.STRICT,
    )
    if module is None:
        raise BootstrapError(_diagnostics_message("the compiler strict check failed", lox))
    text = dump_payload(module)
    if module.source_path != DISPLAY_ENTRY:
        raise BootstrapError("the canonical payload lost the relative compiler source path")
    files = {item.span.file for item in module.decls if item.span is not None}
    files.update(item.span.file for item in module.statements if item.span is not None)
    return CanonicalPayload(
        text=text,
        digest=_digest_text(text),
        decls=len(module.decls),
        statements=len(module.statements),
        files=len(files),
        sources_digest=_sources_digest(lox.closure_texts()),
    )


def _diagnostics_message(prefix: str, lox: _BuildSession) -> str:
    batch = lox.reporter.batch()
    details = "; ".join(f"{item.code}: {item.message}" for item in batch.diagnostics)
    return f"{prefix}{': ' + details if details else ''}"


def _read_rss_kb(pid: int) -> int | None:
    try:
        status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in status.splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    return None


def run_measured(
    command: Sequence[str],
    *,
    measure: bool = False,
    timeout: float = 900,
    cwd: Path = ROOT,
) -> RunEvidence:
    """Executa e devolve os canais; com `measure`, amostra o RSS do processo."""
    process = subprocess.Popen(
        list(command),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=cwd,
    )
    start = time.perf_counter()
    deadline = start + timeout
    peak_rss_kb: int | None = None
    stdout = ""
    stderr = ""
    try:
        if not measure:
            stdout, stderr = process.communicate(timeout=timeout)
        else:
            while True:
                if process.poll() is not None:
                    stdout, stderr = process.communicate()
                    break
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    process.kill()
                    process.communicate()
                    raise BootstrapError(f"command timed out after {timeout}s: {command[0]}")
                rss = _read_rss_kb(process.pid)
                if rss is not None:
                    peak_rss_kb = rss if peak_rss_kb is None else max(peak_rss_kb, rss)
                try:
                    stdout, stderr = process.communicate(timeout=min(0.02, remaining))
                except subprocess.TimeoutExpired:
                    continue
                break
    except subprocess.TimeoutExpired as error:
        process.kill()
        process.communicate()
        raise BootstrapError(f"command timed out after {timeout}s: {command[0]}") from error
    return RunEvidence(
        returncode=process.returncode,
        stdout=stdout,
        stderr=stderr,
        peak_rss_kb=peak_rss_kb,
        elapsed_seconds=time.perf_counter() - start,
    )


def _run_compiler(binary: Path, payload: Path, output: Path, *, measure: bool) -> RunEvidence:
    return run_measured(
        [str(binary), "--out", str(output), str(payload)],
        measure=measure,
        timeout=900,
    )


def _strict_compilers() -> tuple[tuple[str, str], ...]:
    """Compiladores da validação estrita do C0: gcc e clang, ambos obrigatórios."""
    found: list[tuple[str, str]] = []
    for name in ("gcc", "clang"):
        path = shutil.which(name)
        if path is not None:
            found.append((name, path))
    return tuple(found)


def _clang_major(cc: str) -> int | None:
    try:
        result = subprocess.run(
            [cc, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"clang version (\d+)", result.stdout)
    return int(match.group(1)) if match is not None else None


def _strict_extra_flags(name: str, cc: str) -> tuple[str, ...]:
    """Compatibilidade local: clang 23 ganhou `unused-but-set-global`.

    O runtime C emite um slot global para toda função de módulo importado; funções não
    usadas ficam atribuídas e nunca lidas, o que o clang 23 passou a diagnosticar. O CI
    roda a matriz clang 14 (onde o warning não existe), e o C0 continua válido em C11;
    aqui o warning novo do clang 23 não vira erro, e todos os outros seguem `-Werror`.
    """
    if name == "clang" and (_clang_major(cc) or 0) >= 23:
        return ("-Wno-error=unused-but-set-global",)
    return ()


def stage1_cache_key(
    *,
    c0_digest: str,
    payload: CanonicalPayload,
    heap_bytes: int,
    regex: bool,
) -> str:
    identity = {
        "version": CACHE_VERSION,
        "stage": "stage1",
        "c0": c0_digest,
        "payload": payload.digest,
        "sources": payload.sources_digest,
        "runtime": runtime_digest(),
        "heap_bytes": heap_bytes,
        "optimize": "-O2",
        "regex": regex,
        "flags": list(driver.runtime_flags(heap_bytes=heap_bytes)),
        "toolchain": native_cache.toolchain_stamp(),
        "harness": _harness_identity(),
        "regex_digest": _regex_digest() if regex else None,
    }
    encoded = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:32]


def stage0_cache_flags(
    *, payload: CanonicalPayload, heap_bytes: int, runtime: str
) -> tuple[str, ...]:
    """Flags de identidade do stage0 (o `Compiler` também inclui o heap na chave)."""
    return (
        *BOOTSTRAP_STAGE0_FLAGS,
        f"thir={payload.digest}",
        f"sources={payload.sources_digest}",
        f"runtime={runtime}",
        f"heap={heap_bytes}",
    )


def _build_stage1(
    toolchain: Toolchain,
    c0_text: str,
    *,
    heap_bytes: int,
    regex: bool,
    target: Path,
) -> str | None:
    try:
        toolchain.build(
            c0_text,
            "-O2",
            heap_bytes=heap_bytes,
            regex=regex,
            output=target,
        )
    except RuntimeError as error:
        return str(error)
    return None


def _validate_c0(c0_text: str, workdir: Path) -> tuple[str, ...]:
    compilers = dict(_strict_compilers())
    missing = [name for name in ("gcc", "clang") if name not in compilers]
    if missing:
        raise BootstrapError(
            "C0 strict validation requires gcc and clang; missing: " + ", ".join(missing)
        )
    accepted: list[str] = []
    for name in ("gcc", "clang"):
        cc = compilers[name]
        toolchain = Toolchain(workdir / f"strict-{name}", cc=cc)
        result = toolchain.strict(c0_text, extra_flags=_strict_extra_flags(name, cc))
        if result.returncode != 0:
            raise BootstrapError(f"C0 failed strict compile with {name}:\n{result.stderr}")
        accepted.append(name)
    return tuple(accepted)


def _check_emission(
    label: str,
    binary: Path,
    payload: Path,
    output: Path,
    *,
    measure: bool,
    expected_digest: str,
) -> tuple[RunEvidence, str]:
    result = _run_compiler(binary, payload, output, measure=measure)
    if result.returncode != 0:
        raise BootstrapError(f"{label} failed (exit {result.returncode}):\n{result.stderr}")
    if not output.is_file() or output.stat().st_size == 0:
        raise BootstrapError(f"{label} reported success without emitting C")
    if "runtime error:" in result.stderr:
        raise BootstrapError(f"{label} hit UBSan:\n{result.stderr}")
    digest = _digest_file(output)
    if digest != expected_digest:
        raise BootstrapError(f"{label} emitted C != C0 (got {digest}, expected {expected_digest})")
    return result, digest


def bootstrap(
    workdir: Path,
    *,
    heap_bytes: int = BOOTSTRAP_HEAP_BYTES,
    measure: bool = False,
) -> BootstrapResult:
    """Executa stage0 → C0 → stage1 com validação estrita e smoke determinístico."""
    if not MIN_HEAP_BYTES <= heap_bytes <= MAX_HEAP_BYTES:
        raise BootstrapError(f"heap {heap_bytes} is outside the build budget")
    workdir.mkdir(parents=True, exist_ok=True)
    payload = canonical_payload()
    payload_path = workdir / "compiler.thir.json"
    payload_path.write_text(payload.text, encoding="utf-8")

    runtime = runtime_digest()
    compiler = c_backend.Compiler(
        max_heap=heap_bytes,
        cache_kind=CACHE_KIND,
        cache_flags=stage0_cache_flags(
            payload=payload,
            heap_bytes=heap_bytes,
            runtime=runtime,
        ),
    )
    stage0 = compiler.ensure()
    if stage0 is None:
        batch = compiler.diagnostics()
        details = "; ".join(f"{item.code}: {item.message}" for item in batch.diagnostics)
        raise BootstrapError(f"stage0 build failed{': ' + details if details else ''}")

    c0 = workdir / "C0.c"
    stage0_run = _run_compiler(stage0, payload_path, c0, measure=measure)
    if stage0_run.returncode != 0:
        raise BootstrapError(f"stage0 failed (exit {stage0_run.returncode}):\n{stage0_run.stderr}")
    if not c0.is_file() or c0.stat().st_size == 0:
        raise BootstrapError("stage0 reported success without emitting C")
    c0_text = c0.read_text(encoding="utf-8")
    c0_digest = _digest_file(c0)
    c0_bytes = c0.stat().st_size
    strict = _validate_c0(c0_text, workdir)

    regex = emitted_uses_regex(c0_text)
    toolchain = Toolchain(workdir / "toolchain")
    key = stage1_cache_key(
        c0_digest=c0_digest,
        payload=payload,
        heap_bytes=heap_bytes,
        regex=regex,
    )
    directory = native_cache.directory(CACHE_KIND)
    stage1, error = native_cache.store(
        directory,
        key,
        BOOTSTRAP_STAGE1_NAME,
        lambda target: _build_stage1(
            toolchain,
            c0_text,
            heap_bytes=heap_bytes,
            regex=regex,
            target=target,
        ),
        fallback=workdir / BOOTSTRAP_STAGE1_NAME,
    )
    if stage1 is None:
        raise BootstrapError(f"stage1 build failed: {error or 'unknown build error'}")
    stage1_path = Path(stage1)

    evidence: list[tuple[str, RunEvidence]] = [
        ("stage0", stage0_run),
    ]
    checks: list[tuple[str, str]] = []
    stage1_run, stage1_digest = _check_emission(
        "stage1",
        stage1_path,
        payload_path,
        workdir / "C1.c",
        measure=measure,
        expected_digest=c0_digest,
    )
    evidence.append(("stage1", stage1_run))
    checks.append(("stage1", stage1_digest))

    repeat_run, repeat_digest = _check_emission(
        "stage1-repeat",
        stage1_path,
        payload_path,
        workdir / "C1-repeat.c",
        measure=measure,
        expected_digest=c0_digest,
    )
    evidence.append(("stage1-repeat", repeat_run))
    checks.append(("stage1-repeat", repeat_digest))

    for optimize, sanitize, label in (
        ("-O0", False, "O0"),
        ("-O2", True, "ubsan"),
    ):
        try:
            binary = toolchain.build(
                c0_text,
                optimize,
                sanitize=sanitize,
                heap_bytes=heap_bytes,
                regex=regex,
                output=workdir / f"compiler-{label}",
            )
        except RuntimeError as build_error:
            raise BootstrapError(f"C0 build {label} failed: {build_error}") from build_error
        run, digest = _check_emission(
            label,
            binary,
            payload_path,
            workdir / f"C-{label}.c",
            measure=measure,
            expected_digest=c0_digest,
        )
        evidence.append((label, run))
        checks.append((label, digest))

    return BootstrapResult(
        payload=payload,
        c0=c0,
        c0_digest=c0_digest,
        c0_bytes=c0_bytes,
        stage0=stage0,
        stage1=stage1_path,
        stage1_emission_digest=stage1_digest,
        heap_bytes=heap_bytes,
        strict_compilers=strict,
        checks=tuple(checks),
        evidence=tuple(evidence),
    )


def _print_summary(result: BootstrapResult, *, measure: bool) -> None:
    print(
        f"payload sha256={result.payload.digest} decls={result.payload.decls} "
        f"statements={result.payload.statements} files={result.payload.files}"
    )
    print(f"stage0 heap={result.heap_bytes} default_heap={DEFAULT_HEAP_BYTES}")
    print(f"C0 sha256={result.c0_digest} bytes={result.c0_bytes}")
    print(f"strict {' '.join(result.strict_compilers)}")
    print(
        "stage1 emission sha256="
        f"{result.stage1_emission_digest} checks={' '.join(name for name, _ in result.checks)}"
    )
    if measure:
        for label, evidence in result.evidence:
            print(
                f"evidence {label} exit={evidence.returncode} "
                f"peak_rss_kb={evidence.peak_rss_kb} "
                f"elapsed_seconds={evidence.elapsed_seconds:.3f}"
            )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--heap-mib",
        type=int,
        default=BOOTSTRAP_HEAP_BYTES // (1024 * 1024),
        help="heap cap embedded in stage0/stage1 (bootstrap only; default 1024)",
    )
    parser.add_argument(
        "--measure",
        action="store_true",
        help="also print peak RSS and elapsed time (volatile evidence, not for gates)",
    )
    parser.add_argument(
        "--keep",
        metavar="DIR",
        help="keep payload/C0/validation artifacts under DIR (default: temporary)",
    )
    args = parser.parse_args(argv)
    heap_bytes = args.heap_mib * 1024 * 1024
    if not MIN_HEAP_BYTES <= heap_bytes <= MAX_HEAP_BYTES:
        parser.error(
            f"--heap-mib must be between {MIN_HEAP_BYTES // (1024 * 1024)} and "
            f"{MAX_HEAP_BYTES // (1024 * 1024)}"
        )

    temporary: tempfile.TemporaryDirectory[str] | None = None
    if args.keep:
        workdir = Path(args.keep)
        workdir.mkdir(parents=True, exist_ok=True)
    else:
        temporary = tempfile.TemporaryDirectory(prefix="lox-c-bootstrap-")
        workdir = Path(temporary.name)
    try:
        result = bootstrap(workdir, heap_bytes=heap_bytes, measure=args.measure)
        _print_summary(result, measure=args.measure)
        return 0
    except BootstrapError as error:
        print(f"c-bootstrap: {error}", file=sys.stderr)
        return 1
    finally:
        if temporary is not None:
            temporary.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
