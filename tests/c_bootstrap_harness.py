# SPDX-License-Identifier: MIT OR Apache-2.0
"""Harness da S8b: valida bootstrap stage0 → stage1 → stage2 e a equivalência do corpus.

O `tools/c_bootstrap.py` executa a cadeia de estágios e compara stage0/stage1/stage2 no
corpus congelado, no bloco de recusa/erro e os binários gerados contra o tree-walk;
este módulo concentra as asserções reutilizáveis pelos testes (o `make c-bootstrap` usa
o caminho do tool). Nada aqui grava no ledger nem depende de RSS/tempo: o gate é
determinístico.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from tests.c_backend_harness import CASES, MANIFEST, corpus_hash
from tests.corpus_manifest import COMPILE_ERRORS, NEGATIVE
from tools.c_bootstrap import (
    BOOTSTRAP_HEAP_BYTES,
    DECLARED_REFUSALS,
    BootstrapResult,
    EquivalenceResult,
    bootstrap,
    run_equivalence,
)

EXPECTED_CHECKS = (
    "stage1",
    "stage1-repeat",
    "stage2",
    "stage2-repeat",
    "O0",
    "ubsan",
)


@dataclass(frozen=True)
class BootstrapBundle:
    """Resultado combinado do bootstrap de estágios e da equivalência do corpus."""

    result: BootstrapResult
    equivalence: EquivalenceResult


def run_bootstrap(workdir: Path, *, heap_bytes: int = BOOTSTRAP_HEAP_BYTES) -> BootstrapBundle:
    """Executa bootstrap + equivalência completa num diretório controlado pelo teste."""
    directory = workdir
    result = bootstrap(directory, heap_bytes=heap_bytes)
    equivalence = run_equivalence(result, directory)
    return BootstrapBundle(result=result, equivalence=equivalence)


def verify(
    result: BootstrapResult, *, expected_heap: int = BOOTSTRAP_HEAP_BYTES
) -> tuple[str, ...]:
    """Devolve os achados de verificação do bootstrap; lista vazia é o veredito verde."""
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
    elif not result.c0_digest or result.c0_digest != _file_digest(result.c0):
        findings.append("C0 digest does not match the file")
    if not result.stage0.is_file():
        findings.append("stage0 binary is missing")
    if not result.stage1.is_file():
        findings.append("stage1 binary is missing")
    if not result.stage2.is_file():
        findings.append("stage2 binary is missing")
    if result.stage0 == result.stage1:
        findings.append("stage0 and stage1 reused the same binary path")
    if result.stage1 == result.stage2:
        findings.append("stage1 and stage2 reused the same binary path")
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
    if result.c1_digest != result.c0_digest:
        findings.append("C1 digest differs from C0")
    if result.stage2_emission_digest != result.c0_digest:
        findings.append("stage2 emission differs from C0/C1")
    return tuple(findings)


def verify_equivalence(result: EquivalenceResult) -> tuple[str, ...]:
    """Devolve os achados da equivalência; lista vazia é o veredito verde."""
    findings: list[str] = []
    if result.total != len(CASES):
        findings.append(f"corpus total {result.total} != {len(CASES)}")
    if result.front_end + result.emitted + result.refusals != result.total:
        findings.append("front_end + emitted + refusals != total")
    if result.payloads != result.emitted + result.refusals:
        findings.append("payloads != emitted + refusals")
    if result.refusals != len(DECLARED_REFUSALS):
        findings.append("refusal count differs from the declared table")
    if result.binaries != result.emitted * 2:
        findings.append("binaries checked != emitted * 2")
    if result.error_block <= 0:
        findings.append("the protocol/refusal error block is empty")
    if result.divergences != 0:
        findings.append("equivalence reported divergences")
    if result.findings:
        findings.append(f"equivalence reported findings: {result.findings!r}")
    if len(result.digest) != 64:
        findings.append("equivalence digest is not sha256")
    if result.corpus_hash != corpus_hash():
        findings.append("corpus hash does not match the frozen corpus")
    if len(result.outcomes) != result.total:
        findings.append("outcome count differs from the corpus total")
    manifest_document = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest = manifest_document.get("cases")
    if not isinstance(manifest, dict):
        findings.append("digest manifest has no cases map")
        manifest = {}
    emitted: dict[str, str | None] = {}
    refused: set[str] = set()
    outcomes_by_name = {item.case: item for item in result.outcomes}
    if len(outcomes_by_name) != len(result.outcomes):
        findings.append("duplicate corpus outcomes")
    for item in result.outcomes:
        if item.status == "front_end":
            if item.case not in COMPILE_ERRORS and item.case not in NEGATIVE:
                findings.append(f"{item.case}: front-end rejection outside COMPILE_ERRORS/NEGATIVE")
            if item.c_digest is not None or item.binary_checked:
                findings.append(f"{item.case}: front-end outcome carries a C/binary")
        elif item.status == "emitted":
            emitted[item.case] = item.c_digest
            if item.c_digest is None or not item.binary_checked:
                findings.append(f"{item.case}: emitted case lacks C digest or binary check")
            if item.exit_code != 0:
                findings.append(f"{item.case}: emitted case has non-zero exit")
        elif item.status == "refusal":
            refused.add(item.case)
            if item.c_digest is not None or item.binary_checked:
                findings.append(f"{item.case}: refusal carries a C/binary")
            if item.exit_code != 65:
                findings.append(f"{item.case}: refusal did not exit 65")
            if "error[E4001]" not in item.stderr:
                findings.append(f"{item.case}: refusal is not E4001")
        else:
            findings.append(f"{item.case}: unexpected status {item.status!r}")
    if set(emitted) != set(manifest):
        findings.append("emitted cases differ from the digest manifest")
    for name, digest in emitted.items():
        if manifest.get(name) != digest:
            findings.append(f"{name}: C digest differs from the manifest")
    if refused != set(DECLARED_REFUSALS):
        findings.append("refused cases differ from the declared table")
    protocol = tuple(result.protocol)
    if len(protocol) != result.error_block:
        findings.append("protocol outcome count differs from error_block")
    if len({item.name for item in protocol}) != len(protocol):
        findings.append("duplicate protocol outcomes")
    for entry in protocol:
        if entry.exit_code != 65:
            findings.append(f"protocol {entry.name}: did not exit 65")
        if entry.c_digest is not None:
            findings.append(f"protocol {entry.name}: wrote C")
        if "Traceback" in entry.stderr:
            findings.append(f"protocol {entry.name}: traceback in stderr")
        if "error[E40" not in entry.stderr:
            findings.append(f"protocol {entry.name}: missing E4 diagnostic")
    return tuple(findings)


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
