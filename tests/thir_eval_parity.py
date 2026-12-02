# SPDX-License-Identifier: MIT OR Apache-2.0
"""Harness de paridade do THIR eval (ADR-0159, F3/#284).

Um caso por processo: o oráculo (`--interpret`) roda in-process e o avaliador
(`run --engine=thir`) é o subprocesso, então stdout/stderr/exit são os do processo de
verdade. O bloco de recusas é **classificado** pelo `build --emit=thir` estrito (o mesmo
`prepare_thir`, sem toolchain): se ele sai 65, o caso não pode virar THIR. Como o
`run --engine=thir` é gradual (ADR-0169), a execução compara com o oráculo `--interpret`;
uma recusa real (não só `E3004`) também sai 65 no oráculo, e o avaliador tem que bater.

- se a referência estrita sai 65, o caso é `refusal` e compara com o oráculo `--interpret`
  (não com o stderr do build estrito);
- se a referência produz THIR (erro *lowerable* rebaixado), o caso é `deferred` e
  compara com o oráculo `--interpret`.

Taxonomia: `pass`, `divergence` (três canais diferentes), `gap` (E4001/nó não
implementado), `internal` (E4002, crash, timeout, traceback) e `skip` (rust/toolchain
ausente). Exit: 0 pass, 1 divergence, 3 gap, 4 internal, 2 uso.

Uso:
    uv run python tests/thir_eval_parity.py --level l4
    uv run python tests/thir_eval_parity.py --json --report /tmp/parity.md
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import hashlib
import io
import itertools
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from types import FrameType
from typing import Any

from tests.corpus_manifest import COMPILE_ERRORS, LEVELS, NEGATIVE, PENDING
from tests.inprocess import run_cli
from tests.runner import missing_requirements, requirements, timeout_for

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "main.py"
DEFAULT_TIMEOUT = 120
REQUIRE_LLVM_ENV = "LOX_REQUIRE_LLVM"
LEDGER_SCHEMA_VERSION = 1

EXIT_OK = 0
EXIT_DIVERGENCE = 1
EXIT_USAGE = 2
EXIT_GAP = 3
EXIT_INTERNAL = 4

DIFF_LINES = 40
DIFF_CHARS = 4000

BLOCK_EVALUATOR = "avaliador"
BLOCK_REFUSALS = "recusas"
LEVELS_ORDER = (*LEVELS, BLOCK_REFUSALS)
SMOKE_REFUSAL = "tests/cases/errors/any_call.lx"
SMOKE_DEFERRED = "tests/cases/errors/undefined_assignment.lx"


class Outcome(StrEnum):
    """Resultado de um caso, na ordem em que o relatório o apresenta."""

    PASS = "pass"
    DIVERGENCE = "divergence"
    GAP = "gap"
    INTERNAL = "internal"
    SKIP = "skip"


@dataclass(frozen=True)
class Case:
    """Um caso do corpus e o bloco a que ele pertence."""

    path: str
    block: str
    level: str
    subkind: str = ""


@dataclass(frozen=True)
class CaseResult:
    """Resultado de um caso; os canais só ficam guardados quando não é `pass`."""

    case: Case
    outcome: Outcome
    reference: str = ""
    subkind: str = ""
    detail: str = ""
    expected: tuple[int, str, str] | None = None
    actual: tuple[int, str, str] | None = None

    def message(self) -> str:
        parts = [f"{self.outcome.value}: {self.case.path}"]
        if self.detail:
            parts.append(self.detail)
        if self.expected is not None and self.actual is not None:
            if self.expected[0] != self.actual[0]:
                parts.append(f"exit {self.expected[0]} != {self.actual[0]}")
            if self.expected[1] != self.actual[1]:
                parts.append("stdout differs")
            if self.expected[2] != self.actual[2]:
                parts.append("stderr differs")
        return "; ".join(parts)


def _evaluator_cases() -> list[Case]:
    cases: list[Case] = []
    seen: set[str] = set()
    for level, paths in LEVELS.items():
        for path in paths:
            if path not in seen:
                seen.add(path)
                cases.append(Case(path=path, block=BLOCK_EVALUATOR, level=level))
    for path, level in PENDING.items():
        if path not in seen:
            seen.add(path)
            cases.append(Case(path=path, block=BLOCK_EVALUATOR, level=level, subkind="pending"))
    return cases


def _refusal_cases() -> list[Case]:
    return [
        Case(path=path, block=BLOCK_REFUSALS, level=BLOCK_REFUSALS)
        for path in sorted(NEGATIVE | COMPILE_ERRORS)
    ]


def smoke_cases() -> list[Case]:
    """Um caso por nível + um `refusal` + um `deferred` (o smoke do PR)."""
    cases = [
        Case(path=paths[0], block=BLOCK_EVALUATOR, level=level)
        for level, paths in LEVELS.items()
        if paths
    ]
    cases.append(Case(path=SMOKE_REFUSAL, block=BLOCK_REFUSALS, level=BLOCK_REFUSALS))
    cases.append(Case(path=SMOKE_DEFERRED, block=BLOCK_REFUSALS, level=BLOCK_REFUSALS))
    return cases


def all_cases() -> list[Case]:
    """Corpus inteiro na ordem estável do relatório (avaliador, depois recusas)."""
    return _evaluator_cases() + _refusal_cases()


def select_cases(level: str = "", filter_text: str = "", *, smoke: bool = False) -> list[Case]:
    """Recorta o corpus por nível/bloco e por substring do caminho."""
    if smoke:
        cases = smoke_cases()
    elif level in ("", "all"):
        cases = all_cases()
    elif level == BLOCK_EVALUATOR:
        cases = _evaluator_cases()
    elif level == BLOCK_REFUSALS:
        cases = _refusal_cases()
    elif level == "pending":
        cases = [case for case in _evaluator_cases() if case.subkind == "pending"]
    elif level in LEVELS:
        cases = [case for case in _evaluator_cases() if case.level == level]
    else:
        known = ", ".join((*LEVELS, "pending", BLOCK_EVALUATOR, BLOCK_REFUSALS, "all"))
        raise ValueError(f"unknown level: {level!r} (use {known})")
    return [case for case in cases if filter_text in case.path]


def _run(argv: list[str], timeout: int) -> tuple[int, str, str]:
    try:
        done = subprocess.run(
            [sys.executable, str(ENTRYPOINT), *argv],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return -1, "", f"timeout after {timeout}s"
    except OSError as error:
        return -2, "", f"cannot run the CLI: {error}"
    return done.returncode, done.stdout, done.stderr


class _OracleTimeout(BaseException):
    """Interrompe o oráculo in-process; o tree-walk não checa deadline sozinho."""


@contextlib.contextmanager
def _time_limit(seconds: float) -> Iterator[None]:
    if not hasattr(signal, "SIGALRM") or threading.current_thread() is not threading.main_thread():
        yield
        return

    def handler(signum: int, frame: FrameType | None) -> None:
        raise _OracleTimeout

    previous = signal.signal(signal.SIGALRM, handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _oracle(case: Case, timeout: int) -> tuple[int, str, str]:
    source = (ROOT / case.path).read_text(encoding="utf-8")
    if "rust" in requirements(source):
        # O motor nativo de regex guarda handles no processo (#239): isola o oráculo.
        return _run(["--engine=tree", case.path], timeout)
    try:
        with _time_limit(timeout):
            result = run_cli("--engine=tree", case.path)
    except _OracleTimeout:
        return 124, "", "oracle timeout"
    return result.returncode, result.stdout, result.stderr


ENGINES = ("thir", "native")


def _engine(case: Case, timeout: int, engine: str = "thir") -> tuple[int, str, str]:
    """Roda o motor candidato; `native` é o `run` default (sem `--engine`)."""
    if engine == "native":
        return _run(["run", case.path], timeout)
    return _run(["run", "--engine=thir", case.path], timeout)


def _thir_reference(case: Case, timeout: int) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory(prefix="lox-thir-ref-") as directory:
        output = Path(directory) / "payload.json"
        return _run(["build", "--emit=thir", "-o", str(output), case.path], timeout)


_DIAGNOSTIC_CODE = re.compile(r"error\[([A-Z][0-9]{4})\]")


def _diagnostic_codes(stderr: str) -> set[str]:
    """Códigos do build estrito, para separar uma recusa real de só E3004."""
    return set(_DIAGNOSTIC_CODE.findall(stderr))


def _first_line(text: str) -> str:
    stripped = text.strip()
    return stripped.splitlines()[0] if stripped else ""


def _classify(
    case: Case,
    actual: tuple[int, str, str],
    expected: tuple[int, str, str],
    *,
    reference: str,
    subkind: str,
    allow_gap: bool = True,
) -> CaseResult:
    if expected[0] < 0 or "Traceback (most recent call last)" in expected[2]:
        return CaseResult(
            case,
            Outcome.INTERNAL,
            reference=reference,
            subkind=subkind,
            detail="reference failed",
            expected=expected,
            actual=actual,
        )
    if expected[0] == 124:
        return CaseResult(
            case,
            Outcome.SKIP,
            reference=reference,
            subkind=subkind,
            detail="oracle timeout",
        )
    if actual == expected:
        return CaseResult(case, Outcome.PASS, reference=reference, subkind=subkind)
    code, _out, err = actual
    if code == -1:
        outcome = Outcome.INTERNAL
        detail = err
    elif code < 0:
        outcome = Outcome.INTERNAL
        detail = f"engine died with signal {-code}"
    elif "Traceback (most recent call last)" in err:
        outcome = Outcome.INTERNAL
        detail = "traceback in engine stderr"
    elif "E4002" in err or "E4004" in err:
        outcome = Outcome.INTERNAL
        detail = "internal evaluator error (E4002/E4004)"
    elif allow_gap and ("E4001" in err or "not supported by the backend yet" in err):
        outcome = Outcome.GAP
        detail = _first_line(err)
    else:
        outcome = Outcome.DIVERGENCE
        detail = "three channels differ"
    return CaseResult(
        case,
        outcome,
        reference=reference,
        subkind=subkind,
        detail=detail,
        expected=expected,
        actual=actual,
    )


@lru_cache(maxsize=1)
def _toolchain_missing() -> bool:
    from tests.thir_support import missing_toolchain

    return missing_toolchain() is not None


def run_case(
    case: Case,
    *,
    timeout: int = DEFAULT_TIMEOUT,
    toolchain_missing: bool | None = None,
    engine: str = "thir",
) -> CaseResult:
    """Roda um caso e devolve o resultado; nunca levanta por divergência."""
    path = ROOT / case.path
    try:
        source = path.read_text(encoding="utf-8")
        missing = missing_requirements(path)
    except (OSError, ValueError) as error:
        return CaseResult(case, Outcome.INTERNAL, detail=f"cannot read case: {error}")
    if missing:
        return CaseResult(case, Outcome.SKIP, detail=f"requires: {', '.join(sorted(missing))}")
    case_timeout = max(timeout, timeout_for(source)) if "rust" in requirements(source) else timeout

    if case.block == BLOCK_EVALUATOR:
        if toolchain_missing is None:
            toolchain_missing = _toolchain_missing()
        if toolchain_missing:
            required = os.environ.get(REQUIRE_LLVM_ENV) == "1"
            outcome = Outcome.INTERNAL if required else Outcome.SKIP
            detail = "native toolchain missing"
            if required:
                detail += f" ({REQUIRE_LLVM_ENV}=1)"
            return CaseResult(case, outcome, detail=detail)
        expected = _oracle(case, case_timeout)
        if expected[0] == 124:
            return CaseResult(
                case,
                Outcome.SKIP,
                reference="oracle",
                subkind=case.subkind,
                detail="oracle timeout",
            )
        actual = _engine(case, case_timeout, engine)
        return _classify(case, actual, expected, reference="oracle", subkind=case.subkind)

    reference = _thir_reference(case, case_timeout)
    if reference[0] == 65:
        # O `run` é gradual (ADR-0169): o oracle de execução é o tree-walk, não o build
        # estrito. O bloco continua classificado pela recusa estrita; uma recusa real
        # (não só E3004) também sai 65 no tree e o motor tem que bater. Só o caso
        # E3004-only precisa do binário: a recusa real acontece antes do build.
        expected = _oracle(case, case_timeout)
        if expected[0] == 124:
            return CaseResult(
                case,
                Outcome.SKIP,
                reference="oracle",
                subkind="refusal",
                detail="oracle timeout",
            )
        actual = _engine(case, case_timeout)
        if (
            actual[0] == 65
            and "E4004" in actual[2]
            and _diagnostic_codes(reference[2]) == {"E3004"}
        ):
            if toolchain_missing is None:
                toolchain_missing = _toolchain_missing()
            if toolchain_missing:
                required = os.environ.get(REQUIRE_LLVM_ENV) == "1"
                outcome = Outcome.INTERNAL if required else Outcome.SKIP
                detail = "native toolchain missing (refusal case)"
                if required:
                    detail += f" ({REQUIRE_LLVM_ENV}=1)"
                return CaseResult(
                    case,
                    outcome,
                    reference="oracle",
                    subkind="refusal",
                    detail=detail,
                )
        return _classify(
            case,
            actual,
            expected,
            reference="oracle",
            subkind="refusal",
            allow_gap=False,
        )
    if reference[0] == 0:
        if toolchain_missing is None:
            toolchain_missing = _toolchain_missing()
        if toolchain_missing:
            required = os.environ.get(REQUIRE_LLVM_ENV) == "1"
            outcome = Outcome.INTERNAL if required else Outcome.SKIP
            detail = "native toolchain missing (deferred case)"
            if required:
                detail += f" ({REQUIRE_LLVM_ENV}=1)"
            return CaseResult(
                case,
                outcome,
                reference="oracle",
                subkind="deferred",
                detail=detail,
            )
        expected = _oracle(case, case_timeout)
        if expected[0] == 124:
            return CaseResult(
                case,
                Outcome.SKIP,
                reference="oracle",
                subkind="deferred",
                detail="oracle timeout",
            )
        actual = _engine(case, case_timeout)
        return _classify(case, actual, expected, reference="oracle", subkind="deferred")
    return CaseResult(
        case,
        Outcome.INTERNAL,
        reference="build --emit=thir",
        detail=f"reference failed with exit {reference[0]}: {_first_line(reference[2])}",
    )


def corpus_hash() -> str:
    """Hash do corpus declarado (classificação + conteúdo dos casos)."""
    digest = hashlib.sha256()
    for case in all_cases():
        digest.update(case.block.encode("utf-8"))
        digest.update(b"\0")
        digest.update(case.level.encode("utf-8"))
        digest.update(b"\0")
        digest.update(case.path.encode("utf-8"))
        digest.update(b"\0")
        try:
            content = (ROOT / case.path).read_bytes()
        except OSError:
            content = b""
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()


def engine_hash() -> str:
    """Hash do closure do avaliador (fontes do THIR eval + stdlib resolvida)."""
    from loxia.thir_eval import Evaluator

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        texts = Evaluator().closure()
    if texts is None:
        return "unavailable"
    digest = hashlib.sha256()
    for path in sorted(texts):
        digest.update(path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(texts[path].encode("utf-8")).digest())
    return digest.hexdigest()


def _git_output(*args: str) -> str | None:
    from loxia_core.loader.gitenv import git_env

    try:
        done = subprocess.run(
            ["git", "-C", str(ROOT), *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
            env=git_env(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return done.stdout.strip()


def git_ref() -> str:
    """Nome do ref que rodou a campanha/corrida (a entrada deixa de ser órfã)."""
    return _git_output("rev-parse", "--abbrev-ref", "HEAD") or "detached"


def git_commit() -> str:
    """Commit atual, ou `unknown` fora de um checkout git."""
    return _git_output("rev-parse", "HEAD") or "unknown"


def _counts_json(counts: Counter[Outcome]) -> dict[str, int]:
    return {outcome.value: counts.get(outcome, 0) for outcome in Outcome}


def _table(counts: dict[str, Counter[Outcome]], header: str) -> list[str]:
    lines = [
        f"| {header} | cases | pass | divergence | gap | internal | skip |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, counter in counts.items():
        total = sum(counter.values())
        cells = [str(counter.get(outcome, 0)) for outcome in Outcome]
        lines.append(f"| `{name}` | {total} | " + " | ".join(cells) + " |")
    return lines


def _sanitize(text: str) -> str:
    """Relatório determinístico: nada de path absoluto nem temporário (I3)."""
    text = text.replace(str(ROOT), ".")
    return re.sub(r"/tmp/[^\s:]+", "<tmp>", text)


def _diff(expected: str, actual: str, label: str) -> str:
    if expected == actual:
        return ""
    lines = list(
        difflib.unified_diff(
            expected.splitlines(),
            actual.splitlines(),
            fromfile=f"expected/{label}",
            tofile=f"actual/{label}",
            lineterm="",
        )
    )
    if not lines:
        return ""
    text = "\n".join(lines[:DIFF_LINES])
    if len(lines) > DIFF_LINES:
        text += f"\n... ({len(lines) - DIFF_LINES} lines)"
    return _sanitize(text[:DIFF_CHARS])


def _failure_markdown(result: CaseResult) -> list[str]:
    lines = [
        f"### `{result.case.path}` — {result.outcome.value}",
        "",
        f"- block: {result.case.block} (`{result.case.level}`); "
        f"reference: {result.reference or '—'}",
    ]
    if result.subkind:
        lines.append(f"- category: {result.subkind}")
    if result.detail:
        lines.append(f"- detail: {_sanitize(result.detail)}")
    if result.expected is not None and result.actual is not None:
        expected_exit, expected_out, expected_err = result.expected
        actual_exit, actual_out, actual_err = result.actual
        if expected_exit != actual_exit:
            lines.append(f"- exit: expected {expected_exit}, got {actual_exit}")
        for channel, expected_text, actual_text in (
            ("stdout", expected_out, actual_out),
            ("stderr", expected_err, actual_err),
        ):
            diff = _diff(expected_text, actual_text, channel)
            if diff:
                lines.extend([f"- {channel}:", "", "```diff", diff, "```", ""])
    return lines


def _failure_json(result: CaseResult) -> dict[str, object]:
    payload: dict[str, object] = {
        "case": result.case.path,
        "block": result.case.block,
        "level": result.case.level,
        "category": result.subkind or "normal",
        "outcome": result.outcome.value,
        "reference": result.reference,
        "detail": _sanitize(result.detail),
    }
    if result.expected is not None and result.actual is not None:
        expected_exit, expected_out, expected_err = result.expected
        actual_exit, actual_out, actual_err = result.actual
        payload["exit"] = {"expected": expected_exit, "actual": actual_exit}
        payload["stdout"] = {
            "expected": _sanitize(expected_out[:DIFF_CHARS]),
            "actual": _sanitize(actual_out[:DIFF_CHARS]),
        }
        payload["stderr"] = {
            "expected": _sanitize(expected_err[:DIFF_CHARS]),
            "actual": _sanitize(actual_err[:DIFF_CHARS]),
        }
    return payload


@dataclass(frozen=True)
class Report:
    """Resultado de uma corrida; serializável em JSON e Markdown determinísticos."""

    commit: str
    dirty: bool
    corpus_hash: str
    engine_hash: str
    required_llvm: bool
    results: tuple[CaseResult, ...]

    def counts(self) -> Counter[Outcome]:
        return Counter(result.outcome for result in self.results)

    def by_block(self) -> dict[str, Counter[Outcome]]:
        blocks: dict[str, Counter[Outcome]] = {}
        for result in self.results:
            blocks.setdefault(result.case.block, Counter())[result.outcome] += 1
        return blocks

    def by_level(self) -> dict[str, Counter[Outcome]]:
        levels: dict[str, Counter[Outcome]] = {}
        for result in self.results:
            levels.setdefault(result.case.level, Counter())[result.outcome] += 1
        ordered = {level: levels[level] for level in LEVELS_ORDER if level in levels}
        ordered.update({level: counts for level, counts in levels.items() if level not in ordered})
        return ordered

    def by_subkind(self) -> dict[str, Counter[Outcome]]:
        kinds: dict[str, Counter[Outcome]] = {}
        for result in self.results:
            key = result.subkind or "normal"
            kinds.setdefault(key, Counter())[result.outcome] += 1
        return kinds

    def failures(self) -> list[CaseResult]:
        failed = (Outcome.DIVERGENCE, Outcome.GAP, Outcome.INTERNAL)
        return [result for result in self.results if result.outcome in failed]

    def skips(self) -> list[CaseResult]:
        return [result for result in self.results if result.outcome is Outcome.SKIP]

    def exit_code(self) -> int:
        outcomes = {result.outcome for result in self.results}
        if Outcome.INTERNAL in outcomes:
            return EXIT_INTERNAL
        if Outcome.DIVERGENCE in outcomes:
            return EXIT_DIVERGENCE
        if Outcome.GAP in outcomes:
            return EXIT_GAP
        return EXIT_OK

    def is_clean_full(self) -> bool:
        """Corrida completa, sem skip e sem falha: elegível a dia de soak."""
        passed = self.counts().get(Outcome.PASS, 0)
        return self.exit_code() == EXIT_OK and not self.skips() and passed == len(self.results)

    def summary_text(self) -> str:
        lines = [f"cases: {len(self.results)}"]
        for name, counts in self.by_block().items():
            cells = ", ".join(f"{outcome.value}={counts.get(outcome, 0)}" for outcome in Outcome)
            lines.append(f"  {name}: {cells}")
        failures = self.failures()
        if failures:
            lines.append("failures:")
            for result in failures:
                lines.append(f"  {result.outcome.value:<10} {result.case.path} — {result.detail}")
        skips = self.skips()
        if skips:
            lines.append(f"skips: {len(skips)}")
        return "\n".join(lines)

    def to_json(self) -> dict[str, object]:
        return {
            "schema_version": 1,
            "commit": self.commit,
            "dirty": self.dirty,
            "corpus_hash": self.corpus_hash,
            "engine_hash": self.engine_hash,
            "required_llvm": self.required_llvm,
            "totals": _counts_json(self.counts()),
            "blocks": {name: _counts_json(counts) for name, counts in self.by_block().items()},
            "levels": {name: _counts_json(counts) for name, counts in self.by_level().items()},
            "categories": {
                name: _counts_json(counts) for name, counts in self.by_subkind().items()
            },
            "failures": [_failure_json(result) for result in self.failures()],
            "skips": [
                {"case": result.case.path, "detail": _sanitize(result.detail)}
                for result in self.skips()
            ],
        }

    def to_markdown(self) -> str:
        lines = [
            "# THIR eval — parity (ADR-0159)",
            "",
            f"- commit: `{self.commit}`" + (" (dirty)" if self.dirty else ""),
            f"- corpus: `{self.corpus_hash}`",
            f"- engine: `{self.engine_hash}`",
            f"- LOX_REQUIRE_LLVM: {'1' if self.required_llvm else '0'}",
            f"- cases: {len(self.results)}",
            "",
            "## Blocks",
            "",
            *_table(self.by_block(), "block"),
            "",
            "## Levels",
            "",
            *_table(self.by_level(), "level"),
            "",
            "## Categories",
            "",
            *_table(self.by_subkind(), "category"),
            "",
            "## Failures",
            "",
        ]
        failures = self.failures()
        if not failures:
            lines.append("None.")
        for result in failures:
            lines.extend(_failure_markdown(result))
        skips = self.skips()
        if skips:
            lines.extend(["", "## Skips", ""])
            for result in skips:
                lines.append(f"- `{result.case.path}` — {_sanitize(result.detail)}")
        return "\n".join(lines)


def _utc_date() -> str:
    return datetime.now(UTC).date().isoformat()


def parity_ledger_entry(report: Report, *, soak: bool) -> dict[str, object]:
    """Entrada de uma corrida de paridade no ledger (ADR-0159 §7)."""
    categories = {name: sum(counts.values()) for name, counts in report.by_subkind().items()}
    return {
        "kind": "parity",
        "date": _utc_date(),
        "commit": report.commit,
        "ref": git_ref(),
        "corpus_hash": report.corpus_hash,
        "engine_hash": report.engine_hash,
        "soak": soak,
        "counts": {
            "total": len(report.results),
            "by_outcome": _counts_json(report.counts()),
            "by_block": {name: _counts_json(counts) for name, counts in report.by_block().items()},
            "by_category": categories,
        },
        "divergences": [
            {
                "case": result.case.path,
                "outcome": result.outcome.value,
                "detail": _sanitize(result.detail),
            }
            for result in report.failures()
        ],
    }


def append_ledger(path: Path, entry: dict[str, object]) -> str:
    """Anexa uma entrada ao ledger versionado; devolve o `run_id` atribuído.

    A escrita é atômica (temporário + `os.replace`): uma corrida interrompida não deixa
    o ledger pela metade. O `run_id` é `data-commit12-kind-NNN`, único por dia/commit/tipo.
    """
    if path.exists():
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"{path}: invalid ledger: {error}") from error
        if not isinstance(document, dict):
            raise ValueError(f"{path}: ledger must be a JSON object")
        if document.get("schema_version") != LEDGER_SCHEMA_VERSION:
            raise ValueError(f"{path}: unsupported ledger schema")
        entries = document.get("entries")
        if not isinstance(entries, list):
            raise ValueError(f"{path}: ledger has no 'entries' list")
    else:
        document = {"schema_version": LEDGER_SCHEMA_VERSION, "entries": []}
        entries = document["entries"]

    if entry.get("soak") is True:
        # Defesa em profundidade: um dia de soak com skip não pode entrar no ledger
        # append-only, mesmo que o chamador tenha calculado o flag errado.
        if not pass_equals_total(entry):
            raise ValueError("a soak entry must have pass == total and total > 0")
        same_day = [
            item
            for item in entries
            if isinstance(item, dict)
            and item.get("soak") is True
            and item.get("date") == entry.get("date")
        ]
        if same_day:
            raise ValueError(f"a soak entry for {entry.get('date')} already exists")

    date = str(entry["date"])
    commit = str(entry["commit"])
    kind = str(entry["kind"])
    sequence = 1 + sum(
        1
        for item in entries
        if isinstance(item, dict)
        and item.get("date") == date
        and item.get("commit") == commit
        and item.get("kind") == kind
    )
    run_id = f"{date}-{commit[:12]}-{kind}-{sequence:03d}"
    entry["run_id"] = run_id
    entries.append(entry)

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)
    return run_id


@dataclass(frozen=True)
class LedgerStatus:
    """Resumo do ledger para o G2 contínuo (sem gate fixo de 28 dias)."""

    entries: int
    parity: int
    fuzz: int
    soak_days: int
    fuzz_seconds: int
    last_parity: str
    last_hashes: tuple[str, str] | None

    def text(self) -> str:
        lines = [
            f"entries: {self.entries} (parity {self.parity}, fuzz {self.fuzz})",
            f"soak_days: {self.soak_days}",
            f"fuzz_seconds: {self.fuzz_seconds} ({self.fuzz_seconds / 3600:.2f} h)",
        ]
        if self.last_parity:
            lines.append(f"last_parity: {self.last_parity}")
        if self.last_hashes is not None:
            lines.append(f"corpus_hash: {self.last_hashes[0]}")
            lines.append(f"engine_hash: {self.last_hashes[1]}")
        return "\n".join(lines)


def pass_equals_total(entry: dict[str, Any]) -> bool:
    """Dia só conta se o corpus inteiro passou: `total` positivo e `pass == total`."""
    counts = entry.get("counts")
    if not isinstance(counts, dict):
        return False
    total = counts.get("total")
    by_outcome = counts.get("by_outcome")
    if not isinstance(total, int) or total <= 0:
        return False
    return isinstance(by_outcome, dict) and by_outcome.get("pass") == total


def soak_days(entries: list[dict[str, Any]]) -> int:
    """Dias limpos consecutivos com os mesmos hashes da última entrada de soak."""
    soaks = [
        entry
        for entry in entries
        if entry.get("kind") == "parity"
        and entry.get("soak") is True
        and not entry.get("divergences")
        and pass_equals_total(entry)
    ]
    if not soaks:
        return 0
    latest = soaks[-1]
    target = (str(latest.get("corpus_hash")), str(latest.get("engine_hash")))
    days = sorted(
        {
            date.fromisoformat(str(entry["date"]))
            for entry in soaks
            if (str(entry.get("corpus_hash")), str(entry.get("engine_hash"))) == target
        }
    )
    run = 1
    for previous, following in itertools.pairwise(days):
        run = run + 1 if following - previous == timedelta(days=1) else 1
    return run


def summarize_entries(entries: list[dict[str, Any]]) -> LedgerStatus:
    parity = [entry for entry in entries if entry.get("kind") == "parity"]
    fuzz = [entry for entry in entries if entry.get("kind") == "fuzz"]
    last = parity[-1] if parity else None
    last_parity = ""
    last_hashes: tuple[str, str] | None = None
    if last is not None:
        counts = last.get("counts")
        total = counts.get("total", "?") if isinstance(counts, dict) else "?"
        by_outcome = counts.get("by_outcome", {}) if isinstance(counts, dict) else {}
        passed = by_outcome.get("pass", "?") if isinstance(by_outcome, dict) else "?"
        last_parity = f"{last.get('date')} pass={passed}/{total} soak={last.get('soak')}"
        last_hashes = (str(last.get("corpus_hash")), str(last.get("engine_hash")))
    fuzz_seconds = 0
    for entry in fuzz:
        duration = entry.get("duration_s")
        if isinstance(duration, int):
            fuzz_seconds += duration
    return LedgerStatus(
        entries=len(entries),
        parity=len(parity),
        fuzz=len(fuzz),
        soak_days=soak_days(entries),
        fuzz_seconds=fuzz_seconds,
        last_parity=last_parity,
        last_hashes=last_hashes,
    )


def ledger_summary(path: Path) -> LedgerStatus:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("schema_version") != LEDGER_SCHEMA_VERSION:
        raise ValueError(f"{path}: unsupported ledger schema")
    entries = document.get("entries")
    if not isinstance(entries, list):
        raise ValueError(f"{path}: ledger has no 'entries' list")
    return summarize_entries([entry for entry in entries if isinstance(entry, dict)])


def status_ledger_path() -> Path:
    """Ledger que o status lê: o da branch `soak` (worktree) antes do `dev`.

    O soak diário anexa na `soak`; o `dev` só vê no merge semanal. Sem worktree,
    cai no ledger versionado ao lado (útil em CI e em clone limpo).
    """
    explicit = os.environ.get("SOAK_LEDGER")
    if explicit:
        return Path(explicit)
    worktree = Path(os.environ.get("SOAK_WORKTREE", str(ROOT / ".soak-worktree")))
    candidate = worktree / "tests/thir_eval/soak.json"
    return candidate if candidate.exists() else ROOT / "tests/thir_eval/soak.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="thir_eval_parity",
        description="Harness de paridade do THIR eval (ADR-0159, F3/#284).",
    )
    parser.add_argument(
        "--level",
        default="",
        help="l0..t7, pending, avaliador, recusas ou all (default: all)",
    )
    parser.add_argument("--filter", default="", help="substring do caminho do caso")
    parser.add_argument("--json", action="store_true", help="relatório JSON no stdout")
    parser.add_argument("--report", type=Path, default=None, help="grava o relatório Markdown")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="segundos por caso")
    parser.add_argument(
        "--engine",
        choices=ENGINES,
        default="thir",
        help="motor candidato no bloco avaliador (native = `run` default)",
    )
    parser.add_argument("--ledger", type=Path, default=None, help="anexa a corrida ao ledger")
    parser.add_argument("--soak", action="store_true", help="marca a entrada do ledger como soak")
    parser.add_argument(
        "--smoke", action="store_true", help="1 caso por nível + refusal + deferred"
    )
    parser.add_argument("--status", action="store_true", help="resume o ledger e sai")
    args = parser.parse_args(argv)

    if args.status:
        if args.level or args.filter or args.smoke or args.soak:
            parser.error("--status cannot be combined with corpus selection")
        ledger_path = args.ledger or status_ledger_path()
        try:
            shown = (
                ledger_path.relative_to(ROOT) if ledger_path.is_relative_to(ROOT) else ledger_path
            )
            print(f"ledger: {shown}")
            print(ledger_summary(ledger_path).text())
        except (OSError, ValueError) as error:
            print(f"cannot read the ledger: {error}", file=sys.stderr)
            return EXIT_INTERNAL
        return EXIT_OK
    if args.smoke and args.level:
        parser.error("--smoke cannot be combined with --level")
    if args.smoke and (args.ledger is not None or args.soak):
        parser.error("--smoke does not record a ledger entry")
    if args.soak and args.ledger is None:
        parser.error("--soak requires --ledger")
    if args.soak and (args.smoke or args.level not in ("", "all") or args.filter):
        parser.error("--soak requires the full corpus")

    try:
        cases = select_cases(args.level, args.filter, smoke=args.smoke)
    except ValueError as error:
        parser.error(str(error))
    if args.engine != "thir":
        # O bloco de recusas prova que o CLI recusa **antes** do avaliador THIR; com outro
        # motor ele não diz nada, então só o bloco avaliador entra.
        cases = [case for case in cases if case.block == BLOCK_EVALUATOR]
    if not cases:
        print(f"no case for filter {args.filter!r}.", file=sys.stderr)
        return EXIT_USAGE

    required_llvm = os.environ.get(REQUIRE_LLVM_ENV) == "1"
    toolchain_missing = _toolchain_missing()
    if required_llvm and toolchain_missing:
        from tests.thir_support import missing_toolchain

        print(f"{REQUIRE_LLVM_ENV}=1: {missing_toolchain()}", file=sys.stderr)

    results = [
        run_case(
            case, timeout=args.timeout, toolchain_missing=toolchain_missing, engine=args.engine
        )
        for case in cases
    ]
    report = Report(
        commit=_git_output("rev-parse", "HEAD") or "unknown",
        dirty=bool(_git_output("status", "--porcelain")),
        corpus_hash=corpus_hash(),
        engine_hash=engine_hash(),
        required_llvm=required_llvm,
        results=tuple(results),
    )

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report.to_markdown() + "\n", encoding="utf-8")
    if args.ledger is not None:
        soak = args.soak and report.is_clean_full()
        if args.soak and not soak:
            print(
                "run is not clean (failures or skips); ledger entry recorded with soak=false",
                file=sys.stderr,
            )
        try:
            run_id = append_ledger(args.ledger, parity_ledger_entry(report, soak=soak))
        except (OSError, ValueError) as error:
            print(f"cannot append the ledger: {error}", file=sys.stderr)
            return EXIT_INTERNAL
        print(f"ledger: {run_id}", file=sys.stderr)
    if args.json:
        print(json.dumps(report.to_json(), ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(report.summary_text())
        if args.report is not None:
            print(f"report: {args.report}", file=sys.stderr)
    exit_code = report.exit_code()
    if (args.soak or args.smoke) and report.skips() and exit_code == EXIT_OK:
        # Um dia de soak (ou o smoke) com skip é corrida parcial: verde de mentira.
        print(
            f"{len(report.skips())} skip(s): a soak/smoke run needs the full corpus",
            file=sys.stderr,
        )
        return EXIT_INTERNAL
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
