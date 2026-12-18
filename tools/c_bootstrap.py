# SPDX-License-Identifier: MIT OR Apache-2.0
"""Bootstrap do compilador F4 (S8b, ADR-0171 §10).

O caminho é comportamental: o backend Python constrói o **stage0**, o stage0 lê o THIR
canônico do compilador e emite **C0**, C0 é compilado/linkado com o runtime e o teto de
heap do bootstrap para produzir o **stage1**; o stage1 emite o mesmo C para o mesmo
payload, que vira o **stage2** e também precisa emitir o mesmo C. A equivalência
comportamental compara stage0/stage1/stage2 no corpus congelado e no bloco de
recusa/erro (C, stderr, exit), e os binários gerados por stage1/stage2 contra o tree-walk
nos três canais (I1). O C e o resumo do gate não mudam por caminho/PID/tempo.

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
from loxia_core.diagnostics.errors import NativeError
from loxia_core.execution.limits import DEFAULT_HEAP_BYTES, MAX_HEAP_BYTES, MIN_HEAP_BYTES
from loxia_core.semantics.check_mode import CheckMode
from loxia_core.thir.serialize import canonical as dump_payload
from tests.c_backend_harness import (
    BASE_FLAGS,
    CASES,
    MANIFEST,
    SANITIZE,
    Toolchain,
    _channels,
    _process_channels,
    case_uses_regex,
    corpus_hash,
    emitted_uses_regex,
    oracle,
)
from tests.corpus_manifest import COMPILE_ERRORS, NEGATIVE

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "loxia_core" / "c_backend" / "main.lx"
DISPLAY_ENTRY = "loxia_core/c_backend/main.lx"
CACHE_KIND = "c-bootstrap"

# Medido em 2026-12-18 com o payload compacto: 512 MiB e 577 MiB falham; 578 MiB completa.
# 1 GiB deixa margem para o Boehm conservador sem tocar no default do produto (512 MiB).
BOOTSTRAP_HEAP_BYTES = 1024 * 1024 * 1024
BOOTSTRAP_STAGE1_NAME = "stage1"
BOOTSTRAP_STAGE2_NAME = "stage2"
CACHE_VERSION = 3
EQUIVALENCE_TIMEOUT_SECONDS = 180
DECLARED_REFUSALS: tuple[str, ...] = (
    "tests/cases/definite_assignment_block_interface.lx",
    "tests/cases/generic_local_function_capture_outer.lx",
    "tests/cases/local_any_slot_assigned_typed_use.lx",
    "tests/cases/local_generic_class.lx",
    "tests/cases/never_raise.lx",
    "tests/cases/std_iter.lx",
    "tests/cases/user_iterator.lx",
)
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
    c1_digest: str
    stage2: Path
    stage2_emission_digest: str
    heap_bytes: int
    strict_compilers: tuple[str, ...]
    checks: tuple[tuple[str, str], ...]
    evidence: tuple[tuple[str, RunEvidence], ...]


@dataclass(frozen=True)
class EquivalenceCase:
    """Resultado de um caso do corpus nos três estágios (canais já iguais)."""

    case: str
    status: str  # "front_end" | "emitted" | "refusal"
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    c_digest: str | None = None
    binary_checked: bool = False


@dataclass(frozen=True)
class ProtocolOutcome:
    """Resultado de um payload de recusa/erro contratual (igual nos três estágios)."""

    name: str
    arguments: tuple[str, ...]
    stdout: str
    stderr: str
    exit_code: int
    c_digest: str | None


@dataclass(frozen=True)
class EquivalenceResult:
    """Prova determinística de stage0 ≡ stage1 ≡ stage2 sobre o corpus congelado."""

    total: int
    payloads: int
    front_end: int
    emitted: int
    refusals: int
    binaries: int
    error_block: int
    divergences: int
    corpus_hash: str
    digest: str
    outcomes: tuple[EquivalenceCase, ...]
    protocol: tuple[ProtocolOutcome, ...]
    findings: tuple[str, ...]
    elapsed_seconds: float
    peak_rss_kb: int | None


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


def _diagnostic_details(lox: _BuildSession) -> str:
    batch = lox.reporter.batch()
    return "; ".join(f"{item.code}: {item.message}" for item in batch.diagnostics)


def _payload_for_entry(entry: Path, display: str) -> tuple[CanonicalPayload | None, _BuildSession]:
    """THIR v2 estrito canônico de uma entrada, pelo mesmo caminho de `build --emit=c`."""
    lox = _BuildSession(check_on_run=False)
    lox.use_file(display, module_root=entry.parent)
    statements = lox.prepare(entry.read_text(encoding="utf-8"))
    if statements is None:
        return None, lox
    module = lox.prepare_thir(
        statements,
        command="build",
        warn_unused=True,
        mode=CheckMode.STRICT,
    )
    if module is None:
        return None, lox
    text = dump_payload(module)
    if module.source_path != display:
        raise BootstrapError("the canonical payload lost the relative source path")
    files = {item.span.file for item in module.decls if item.span is not None}
    files.update(item.span.file for item in module.statements if item.span is not None)
    payload = CanonicalPayload(
        text=text,
        digest=_digest_text(text),
        decls=len(module.decls),
        statements=len(module.statements),
        files=len(files),
        sources_digest=_sources_digest(lox.closure_texts()),
    )
    return payload, lox


def canonical_payload() -> CanonicalPayload:
    """Gera o THIR v2 canônico do compilador pelo front/checker Python."""
    payload, lox = _payload_for_entry(ENTRY, DISPLAY_ENTRY)
    if payload is None:
        details = _diagnostic_details(lox)
        prefix = "the compiler front end rejected its source"
        raise BootstrapError(f"{prefix}{': ' + details if details else ''}")
    return payload


def _payload_for_case(case: Path) -> tuple[CanonicalPayload | None, str]:
    """Payload de um caso do corpus (path relativo) e o diagnóstico do front-end."""
    display = case.relative_to(ROOT).as_posix()
    payload, lox = _payload_for_entry(case, display)
    return payload, _diagnostic_details(lox)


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


def stage_cache_key(
    *,
    stage: str,
    source_digest: str,
    payload: CanonicalPayload,
    heap_bytes: int,
    regex: bool,
) -> str:
    identity = {
        "version": CACHE_VERSION,
        "stage": stage,
        "source": source_digest,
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


def stage1_cache_key(
    *,
    c0_digest: str,
    payload: CanonicalPayload,
    heap_bytes: int,
    regex: bool,
) -> str:
    return stage_cache_key(
        stage="stage1",
        source_digest=c0_digest,
        payload=payload,
        heap_bytes=heap_bytes,
        regex=regex,
    )


def _stage_entries_are_distinct(stage1: Path, stage2: Path, cache_directory: Path | None) -> bool:
    """Duas entradas de estágio não podem ser o mesmo binário/chave de cache."""
    if stage1 == stage2:
        return False
    if cache_directory is None:
        return True
    if not (stage1.is_relative_to(cache_directory) and stage2.is_relative_to(cache_directory)):
        # Cache degradado (`native_cache.store` caiu no fallback sem cache): os
        # binários vivem no workdir, com o mesmo parent, mas são arquivos distintos.
        return True
    return stage1.parent != stage2.parent


def stage2_cache_key(
    *,
    c1_digest: str,
    payload: CanonicalPayload,
    heap_bytes: int,
    regex: bool,
) -> str:
    return stage_cache_key(
        stage="stage2",
        source_digest=c1_digest,
        payload=payload,
        heap_bytes=heap_bytes,
        regex=regex,
    )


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


def _build_stage(
    toolchain: Toolchain,
    c_text: str,
    *,
    heap_bytes: int,
    regex: bool,
    target: Path,
) -> str | None:
    try:
        toolchain.build(
            c_text,
            "-O2",
            heap_bytes=heap_bytes,
            regex=regex,
            output=target,
        )
    except (RuntimeError, NativeError) as error:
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
    output.unlink(missing_ok=True)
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
    """Executa stage0 → C0 → stage1 → stage2 com validação estrita e smoke determinístico."""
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
    c0.unlink(missing_ok=True)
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
        lambda target: _build_stage(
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

    c1_path = workdir / "C1.c"
    c1_text = c1_path.read_text(encoding="utf-8")
    c1_digest = stage1_digest
    stage2_key = stage2_cache_key(
        c1_digest=c1_digest,
        payload=payload,
        heap_bytes=heap_bytes,
        regex=regex,
    )
    stage2, error = native_cache.store(
        directory,
        stage2_key,
        BOOTSTRAP_STAGE2_NAME,
        lambda target: _build_stage(
            toolchain,
            c1_text,
            heap_bytes=heap_bytes,
            regex=regex,
            target=target,
        ),
        fallback=workdir / BOOTSTRAP_STAGE2_NAME,
    )
    if stage2 is None:
        raise BootstrapError(f"stage2 build failed: {error or 'unknown build error'}")
    stage2_path = Path(stage2)
    if not _stage_entries_are_distinct(stage1_path, stage2_path, directory):
        raise BootstrapError("stage2 reused the stage1 cache entry")

    stage2_run, stage2_digest = _check_emission(
        "stage2",
        stage2_path,
        payload_path,
        workdir / "C2.c",
        measure=measure,
        expected_digest=c0_digest,
    )
    evidence.append(("stage2", stage2_run))
    checks.append(("stage2", stage2_digest))

    stage2_repeat_run, stage2_repeat_digest = _check_emission(
        "stage2-repeat",
        stage2_path,
        payload_path,
        workdir / "C2-repeat.c",
        measure=measure,
        expected_digest=c0_digest,
    )
    evidence.append(("stage2-repeat", stage2_repeat_run))
    checks.append(("stage2-repeat", stage2_repeat_digest))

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
        c1_digest=c1_digest,
        stage2=stage2_path,
        stage2_emission_digest=stage2_digest,
        heap_bytes=heap_bytes,
        strict_compilers=strict,
        checks=tuple(checks),
        evidence=tuple(evidence),
    )


def _run_stage_compiler(
    binary: Path,
    payload: Path,
    output: Path,
    *,
    measure: bool,
    arguments: Sequence[str] = (),
) -> RunEvidence:
    return run_measured(
        [str(binary), *arguments, "--out", str(output), str(payload)],
        measure=measure,
        timeout=EQUIVALENCE_TIMEOUT_SECONDS,
    )


def _output_channels(evidence: RunEvidence, output: Path) -> tuple[str | None, str, str, int]:
    """Canais observáveis da compilação: (digest do C/ausência, stdout, stderr, exit)."""
    digest: str | None = None
    if output.is_file() and output.stat().st_size > 0:
        digest = _digest_file(output)
    return (digest, evidence.stdout, evidence.stderr, evidence.returncode)


def _span() -> dict[str, object]:
    return {
        "file": "p.lx",
        "start": {"line": 1, "column": 1, "offset": 0},
        "end": {"line": 1, "column": 2, "offset": 1},
    }


def _raw_payload(statements: Sequence[dict[str, object]]) -> str:
    return json.dumps(
        {
            "k": "TModule",
            "schema_version": 2,
            "source_path": "p.lx",
            "statements": list(statements),
            "decls": [],
            "instances": [],
            "type_aliases": [],
            "entry": None,
        }
    )


def _protocol_cases() -> tuple[tuple[str, str | None, tuple[str, ...]], ...]:
    """Bloco fixo de recusa/erro contratual: payloads inválidos e nós não representáveis."""
    ty = {"k": "prim", "name": "Int"}
    slot_expression = {
        "k": "TVar",
        "ref": {"k": "Ref", "storage": "LOCAL", "decl": 99, "name": "x"},
        "ty": ty,
        "storage_ty": ty,
        "span": _span(),
    }
    slot_payload = _raw_payload(
        [{"k": "TExprStmt", "expression": slot_expression, "span": _span()}]
    )
    untyped_payload = _raw_payload(
        [
            {
                "k": "TExprStmt",
                "expression": {"k": "TConst", "value": 1, "span": _span()},
                "span": _span(),
            }
        ]
    )
    return (
        ("truncated", '{"k": "TModule"', ()),
        ("not_object", "[]", ()),
        ("not_module", '{"k": "TConst"}', ()),
        ("schema_v1", '{"k": "TModule", "schema_version": 1}', ()),
        ("missing_schema", '{"k": "TModule"}', ()),
        ("undeclared_slot", slot_payload, ()),
        ("untyped_node", untyped_payload, ()),
        ("missing_payload_file", None, ()),
        ("undeclared_slot_short", slot_payload, ("--diagnostics", "short")),
        ("untyped_node_short", untyped_payload, ("--diagnostics", "short")),
    )


def _protocol_block(
    stages: tuple[tuple[str, Path], ...],
    directory: Path,
    *,
    measure: bool,
) -> tuple[ProtocolOutcome, ...]:
    directory.mkdir(parents=True, exist_ok=True)
    observed_outcomes: list[ProtocolOutcome] = []
    for name, text, arguments in _protocol_cases():
        payload_path = directory / f"{name}.json"
        if text is None:
            payload_path.unlink(missing_ok=True)
        else:
            payload_path.write_text(text, encoding="utf-8")
        channels_by_stage: list[tuple[str, tuple[str | None, str, str, int]]] = []
        outputs: list[Path] = []
        for stage_name, binary in stages:
            output = directory / f"{name}-{stage_name}.c"
            output.unlink(missing_ok=True)
            evidence = _run_stage_compiler(
                binary,
                payload_path,
                output,
                measure=measure,
                arguments=arguments,
            )
            channels_by_stage.append((stage_name, _output_channels(evidence, output)))
            outputs.append(output)
        reference = channels_by_stage[0][1]
        for stage_name, channels in channels_by_stage[1:]:
            if channels != reference:
                raise BootstrapError(
                    f"equivalence: protocol {name}: {stage_name} differs from stage0: "
                    f"got {channels!r}, want {reference!r}"
                )
        digest, stdout, stderr, exit_code = reference
        expected_code = "E4001" if name.startswith("untyped") else "E4002"
        if (
            exit_code != 65
            or stdout != ""
            or digest is not None
            or f"error[{expected_code}]" not in stderr
            or "Traceback" in stderr
        ):
            raise BootstrapError(
                f"equivalence: protocol {name}: unexpected result "
                f"(exit={exit_code}, stdout={stdout!r}, digest={digest}, stderr={stderr!r})"
            )
        observed_outcomes.append(
            ProtocolOutcome(
                name=name,
                arguments=arguments,
                stdout=stdout,
                stderr=stderr,
                exit_code=exit_code,
                c_digest=digest,
            )
        )
        payload_path.unlink(missing_ok=True)
        for output in outputs:
            output.unlink(missing_ok=True)
    return tuple(observed_outcomes)


def _equivalence_digest(
    outcomes: Sequence[EquivalenceCase],
    protocol: Sequence[ProtocolOutcome],
) -> str:
    digest = hashlib.sha256()
    for outcome in outcomes:
        fields: tuple[str, ...] = (
            outcome.case,
            outcome.status,
            outcome.c_digest or "",
            outcome.stdout,
            outcome.stderr,
            "" if outcome.exit_code is None else str(outcome.exit_code),
            "binary" if outcome.binary_checked else "no-binary",
        )
        digest.update("\0".join(fields).encode("utf-8"))
        digest.update(b"\n")
    for item in protocol:
        fields = (
            item.name,
            " ".join(item.arguments),
            item.c_digest or "",
            item.stdout,
            item.stderr,
            str(item.exit_code),
        )
        digest.update("\0".join(fields).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def run_equivalence(
    result: BootstrapResult,
    workdir: Path,
    *,
    measure: bool = False,
) -> EquivalenceResult:
    """Compara stage0/stage1/stage2 no corpus congelado, no bloco de erro e no tree (I1)."""
    started = time.perf_counter()
    manifest_document = json.loads(MANIFEST.read_text(encoding="utf-8"))
    raw_manifest = manifest_document.get("cases")
    if not isinstance(raw_manifest, dict):
        raise BootstrapError("equivalence: tests/c_backend/manifest.json has no cases map")
    expected_manifest = {str(name): str(digest) for name, digest in raw_manifest.items()}
    stages: tuple[tuple[str, Path], ...] = (
        ("stage0", result.stage0),
        ("stage1", result.stage1),
        ("stage2", result.stage2),
    )
    toolchain = Toolchain(workdir / "toolchain")
    base = workdir / "equivalence"
    shutil.rmtree(base, ignore_errors=True)
    base.mkdir(parents=True, exist_ok=True)
    outcomes: list[EquivalenceCase] = []
    emitted_seen: dict[str, str] = {}
    refusal_names: set[str] = set()
    binaries = 0
    peak_rss_kb: int | None = None

    for index, case in enumerate(CASES):
        name = case.relative_to(ROOT).as_posix()
        payload, details = _payload_for_case(case)
        if payload is None:
            if name not in COMPILE_ERRORS and name not in NEGATIVE:
                raise BootstrapError(
                    f"equivalence: {name}: the strict front end rejected a case "
                    "outside COMPILE_ERRORS/NEGATIVE"
                )
            outcomes.append(
                EquivalenceCase(
                    case=name,
                    status="front_end",
                    stderr=details,
                    exit_code=65,
                )
            )
            continue

        case_dir = base / f"{index:04d}"
        shutil.rmtree(case_dir, ignore_errors=True)
        case_dir.mkdir(parents=True, exist_ok=True)
        try:
            payload_path = case_dir / "case.thir.json"
            payload_path.write_text(payload.text, encoding="utf-8")
            observed: dict[str, tuple[Path, tuple[str | None, str, str, int]]] = {}
            for stage_name, binary in stages:
                output = case_dir / f"{stage_name}.c"
                evidence = _run_stage_compiler(binary, payload_path, output, measure=measure)
                if measure and evidence.peak_rss_kb is not None:
                    peak_rss_kb = (
                        evidence.peak_rss_kb
                        if peak_rss_kb is None
                        else max(peak_rss_kb, evidence.peak_rss_kb)
                    )
                observed[stage_name] = (output, _output_channels(evidence, output))
            reference = observed["stage0"][1]
            for stage_name in ("stage1", "stage2"):
                channels = observed[stage_name][1]
                if channels != reference:
                    raise BootstrapError(
                        f"equivalence: {name}: {stage_name} differs from stage0: "
                        f"got {channels!r}, want {reference!r}"
                    )
            digest, stdout, stderr, exit_code = reference
            if stdout != "":
                raise BootstrapError(
                    f"equivalence: {name}: compiler wrote unexpected stdout: {stdout!r}"
                )
            if "Traceback" in stderr:
                raise BootstrapError(f"equivalence: {name}: compiler emitted a traceback")
            if exit_code == 0:
                if digest is None:
                    raise BootstrapError(
                        f"equivalence: {name}: compiler reported success without C"
                    )
                expected = expected_manifest.get(name)
                if expected is None:
                    raise BootstrapError(
                        f"equivalence: {name}: emitted C is not in the digest manifest"
                    )
                if digest != expected:
                    raise BootstrapError(
                        f"equivalence: {name}: C digest {digest} != manifest {expected}"
                    )
                if stderr != "":
                    raise BootstrapError(
                        f"equivalence: {name}: successful compile wrote stderr: {stderr!r}"
                    )
                c1_text = observed["stage1"][0].read_text(encoding="utf-8")
                c2_text = observed["stage2"][0].read_text(encoding="utf-8")
                uses_regex = case_uses_regex(case, c1_text)
                want = _channels(oracle(case))
                for stage_name, text in (("stage1", c1_text), ("stage2", c2_text)):
                    binary_out = case_dir / f"program-{stage_name}"
                    try:
                        toolchain.build(
                            text,
                            "-O2",
                            regex=uses_regex,
                            heap_bytes=DEFAULT_HEAP_BYTES,
                            output=binary_out,
                        )
                    except (RuntimeError, NativeError) as error:
                        raise BootstrapError(
                            f"equivalence: {name}: {stage_name} binary build failed: {error}"
                        ) from error
                    got = toolchain.run(binary_out)
                    binaries += 1
                    if _process_channels(got) != want:
                        raise BootstrapError(
                            f"equivalence: {name}: {stage_name} binary differs from tree: "
                            f"got {_process_channels(got)!r}, want {want!r}"
                        )
                emitted_seen[name] = digest
                outcomes.append(
                    EquivalenceCase(
                        case=name,
                        status="emitted",
                        stdout=stdout,
                        stderr=stderr,
                        exit_code=exit_code,
                        c_digest=digest,
                        binary_checked=True,
                    )
                )
            elif exit_code == 65:
                if digest is not None:
                    raise BootstrapError(f"equivalence: {name}: refusal wrote C")
                if name in COMPILE_ERRORS or name in NEGATIVE:
                    # Build é gradual (ADR-0031): o erro lowerable pode chegar ao emissor
                    # como `<error>` e recusar com E4001; o contrato o classifica como
                    # front-end, nunca como recusa declarada (#485). E4002 aqui é erro
                    # contratual, não falha de front-end.
                    if (
                        "error[E4001]" not in stderr
                        or "error[E4002]" in stderr
                        or "Traceback" in stderr
                    ):
                        raise BootstrapError(
                            f"equivalence: {name}: invalid front-end failure: {stderr.strip()}"
                        )
                    outcomes.append(
                        EquivalenceCase(
                            case=name,
                            status="front_end",
                            stdout=stdout,
                            stderr=stderr,
                            exit_code=exit_code,
                        )
                    )
                else:
                    if "error[E4001]" not in stderr or "error[E4002]" in stderr:
                        raise BootstrapError(
                            f"equivalence: {name}: expected E4001 refusal, got: {stderr.strip()}"
                        )
                    if name not in DECLARED_REFUSALS:
                        raise BootstrapError(
                            f"equivalence: {name}: unexpected refusal: {stderr.strip()}"
                        )
                    refusal_names.add(name)
                    outcomes.append(
                        EquivalenceCase(
                            case=name,
                            status="refusal",
                            stdout=stdout,
                            stderr=stderr,
                            exit_code=exit_code,
                        )
                    )
            else:
                raise BootstrapError(
                    f"equivalence: {name}: unexpected compiler exit {exit_code}: {stderr.strip()}"
                )
        finally:
            shutil.rmtree(case_dir, ignore_errors=True)

    if set(emitted_seen) != set(expected_manifest):
        missing = sorted(set(expected_manifest) - set(emitted_seen))
        extra = sorted(set(emitted_seen) - set(expected_manifest))
        raise BootstrapError(
            f"equivalence: emitted set differs from the digest manifest: "
            f"missing={missing[:10]} extra={extra[:10]}"
        )
    if refusal_names != set(DECLARED_REFUSALS):
        missing = sorted(set(DECLARED_REFUSALS) - refusal_names)
        extra = sorted(refusal_names - set(DECLARED_REFUSALS))
        raise BootstrapError(
            f"equivalence: refusal set differs from the declared table: "
            f"missing={missing} extra={extra}"
        )

    protocol = _protocol_block(stages, base / "protocol", measure=measure)
    front_end = sum(1 for item in outcomes if item.status == "front_end")
    return EquivalenceResult(
        total=len(CASES),
        payloads=len(outcomes) - front_end,
        front_end=front_end,
        emitted=len(emitted_seen),
        refusals=len(refusal_names),
        binaries=binaries,
        error_block=len(protocol),
        divergences=0,
        corpus_hash=corpus_hash(),
        digest=_equivalence_digest(outcomes, protocol),
        outcomes=tuple(outcomes),
        protocol=protocol,
        findings=(),
        elapsed_seconds=time.perf_counter() - started,
        peak_rss_kb=peak_rss_kb,
    )


def _print_summary(
    result: BootstrapResult,
    equivalence: EquivalenceResult | None = None,
    *,
    measure: bool,
) -> None:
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
    print(f"stage2 emission sha256={result.stage2_emission_digest} c1_sha256={result.c1_digest}")
    if equivalence is not None:
        print(
            f"equivalence cases={equivalence.total} payloads={equivalence.payloads} "
            f"front_end={equivalence.front_end} emitted={equivalence.emitted} "
            f"refusals={equivalence.refusals} binaries={equivalence.binaries} "
            f"error_block={equivalence.error_block} divergences={equivalence.divergences} "
            f"corpus_hash={equivalence.corpus_hash} digest={equivalence.digest}"
        )
    if measure:
        for label, evidence in result.evidence:
            print(
                f"evidence {label} exit={evidence.returncode} "
                f"peak_rss_kb={evidence.peak_rss_kb} "
                f"elapsed_seconds={evidence.elapsed_seconds:.3f}"
            )
        if equivalence is not None:
            print(
                f"equivalence_evidence elapsed_seconds={equivalence.elapsed_seconds:.3f} "
                f"peak_rss_kb={equivalence.peak_rss_kb}"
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
        equivalence = run_equivalence(result, workdir, measure=args.measure)
        _print_summary(result, equivalence, measure=args.measure)
        return 0
    except BootstrapError as error:
        print(f"c-bootstrap: {error}", file=sys.stderr)
        return 1
    finally:
        if temporary is not None:
            temporary.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
