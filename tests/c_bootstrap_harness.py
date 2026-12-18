# SPDX-License-Identifier: MIT OR Apache-2.0
"""Harness da S8a: valida o resultado reproduzível do bootstrap F4.

O `tools/c_bootstrap.py` executa stage0 → C0 → stage1 e devolve o resultado; este módulo
concentra as asserções reutilizáveis pelos testes (o `make c-bootstrap` usa o caminho do
tool). Nada aqui grava no ledger nem depende de RSS/tempo: o gate é determinístico.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from tools.c_bootstrap import (
    BOOTSTRAP_HEAP_BYTES,
    BootstrapResult,
    bootstrap,
)

EXPECTED_CHECKS = ("stage1", "stage1-repeat", "O0", "ubsan")


def run_bootstrap(workdir: Path, *, heap_bytes: int = BOOTSTRAP_HEAP_BYTES) -> BootstrapResult:
    """Executa o bootstrap completo num diretório de trabalho controlado pelo teste."""
    return bootstrap(workdir, heap_bytes=heap_bytes)


def verify(
    result: BootstrapResult, *, expected_heap: int = BOOTSTRAP_HEAP_BYTES
) -> tuple[str, ...]:
    """Devolve os achados de verificação; lista vazia é o veredito verde."""
    findings: list[str] = []
    if len(result.payload.digest) != 64:
        findings.append("payload digest is not sha256")
    if result.payload.decls <= 0 or result.payload.statements <= 0:
        findings.append("payload has no declarations/statements")
    if result.payload.files <= 0:
        findings.append("payload has no source files")
    if len(result.payload.sources_digest) != 64:
        findings.append("sources digest is not sha256")
    if result.c0_bytes <= 0 or not result.c0.is_file():
        findings.append("C0 was not produced")
    elif hashlib.sha256(result.c0.read_bytes()).hexdigest() != result.c0_digest:
        findings.append("C0 digest does not match the file")
    if not result.stage0.is_file():
        findings.append("stage0 binary is missing")
    if not result.stage1.is_file():
        findings.append("stage1 binary is missing")
    if result.stage0 == result.stage1:
        findings.append("stage0 and stage1 reused the same binary path")
    if result.heap_bytes != expected_heap:
        findings.append("bootstrap did not use its declared heap cap")
    if set(result.strict_compilers) != {"gcc", "clang"}:
        findings.append(
            f"C0 strict validation did not use gcc and clang: {result.strict_compilers}"
        )
    if tuple(name for name, _ in result.checks) != EXPECTED_CHECKS:
        findings.append(f"unexpected validation checks: {result.checks!r}")
    for name, digest in result.checks:
        if digest != result.c0_digest:
            findings.append(f"{name} emitted a different C than C0")
    if result.stage1_emission_digest != result.c0_digest:
        findings.append("stage1 emission differs from C0")
    return tuple(findings)
