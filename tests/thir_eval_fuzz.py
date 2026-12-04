# SPDX-License-Identifier: MIT OR Apache-2.0
"""Fuzz de mutação de fonte do THIR eval (ADR-0159 §8, F3/#284).

Pega um caso do corpus, aplica mutações determinísticas (seed), mantém só o que passa
no `--check` estrito e roda o harness de três canais (`--interpret` x
`run --engine=thir`). Divergência é minimizada por remoção de linhas e vira um arquivo
em `--out` (o golden entra no commit da correção). A campanha grava uma entrada
`kind: "fuzz"` no ledger; o smoke de 60 s cabe no PR, a campanha de 24 h roda depois do
congelamento (S8/G2).

`--jobs N` roda N shards em processos separados (o oráculo in-process segura o GIL),
com warm-up único, progresso por shard, ledger agregado e dedupe dos achados por sha.
`tools/fuzz_shards.sh` faz o mesmo por shell (útil para comparação/ambiente antigo).

Uso:
    uv run python tests/thir_eval_fuzz.py --duration 60 --seed 1
    uv run python tests/thir_eval_fuzz.py --duration 600 --jobs 8 --timeout 5
    uv run python tests/thir_eval_fuzz.py --duration 86400 --ledger tests/thir_eval/soak.json
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread

from tests import thir_eval_ast_mutator
from tests.corpus_manifest import LEVELS, PENDING
from tests.inprocess import run_cli
from tests.runner import requirements
from tests.thir_eval_parity import (
    BLOCK_EVALUATOR,
    EXIT_DIVERGENCE,
    EXIT_INTERNAL,
    EXIT_OK,
    Case,
    CaseResult,
    Outcome,
    _sanitize,
    append_ledger,
    corpus_hash,
    engine_hash,
    git_commit,
    git_ref,
    run_case,
)
from tests.thir_support import missing_toolchain

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DURATION = 60
DEFAULT_TIMEOUT = 120
DEFAULT_JOBS = 1
# Um timeout não é divergência por si: o harness gasta o oráculo, o payload e a
# referência das recusas em cada caso e, sob `--jobs N`, um caso honesto estoura o
# orçamento só por contenção (cache frio, shards no mesmo box). Antes de virar achado,
# o caso é reexecutado com folga; só o travamento que sobrevive conta.
TIMEOUT_RETRY_FACTOR = 4
TIMEOUT_RETRY_MIN = 30
# Sem teto de relógio, um caso de ~2 s com 200 tentativas trava a campanha por minutos.
DEFAULT_MINIMIZE_SECONDS = 20
MAX_MUTATIONS = 3
SHARD_STRIDE = 100_003
LITERALS = ("0", "1", "2", "-1", "3.5", '"x"', '"fuzz"', "true", "false", "nil")
OPERATORS = (
    "+",
    "-",
    "*",
    "/",
    "//",
    "%",
    "==",
    "!=",
    "<",
    ">",
    "<=",
    ">=",
    "&",
    "|",
    "^",
    "<<",
    ">>",
)
LITERAL_RE = re.compile(r"\b(?:true|false|nil|\d+(?:\.\d+)?)\b")
OPERATOR_RE = re.compile(r"==|!=|<=|>=|<<|>>|\+|-|\*|/|%|&|\||\^|<|>")


@dataclass(frozen=True)
class Mutation:
    kind: str
    detail: str


@dataclass(frozen=True)
class CampaignResult:
    """Resultado de um shard (ou da campanha única)."""

    cases: int
    checked: int
    divergences: list[dict[str, object]]
    elapsed: int
    gaps: int = 0


def resolve_seed(seed: int | None) -> int:
    """Seed da campanha: a informada ou o relógio (não repetir a mesma vizinhança)."""
    return int(time.time()) if seed is None else seed


def shard_seed(seed: int, shard: int) -> int:
    """Seed determinística do shard; `--jobs 1 --seed S` reproduz o shard 0."""
    return seed + shard * SHARD_STRIDE


def split_max_cases(max_cases: int, jobs: int) -> int:
    """Divide o `--max-cases` total entre os shards (0 = sem limite)."""
    if max_cases <= 0:
        return 0
    return max(1, math.ceil(max_cases / jobs))


def _mutate_text(source: str, rng: random.Random) -> tuple[str, list[Mutation]] | None:
    """Mutações de texto: aplica 1..MAX_MUTATIONS; `None` se não encontrou alvo."""
    mutations: list[Mutation] = []
    for _ in range(rng.randint(1, MAX_MUTATIONS)):
        kind = rng.choice(("literal", "operator", "insert", "delete", "wrap"))
        if kind == "literal":
            matches = list(LITERAL_RE.finditer(source))
            if not matches:
                continue
            match = rng.choice(matches)
            replacement = rng.choice(LITERALS)
            if replacement == match.group(0):
                continue
            source = source[: match.start()] + replacement + source[match.end() :]
            mutations.append(Mutation("literal", f"{match.group(0)} -> {replacement}"))
        elif kind == "operator":
            matches = list(OPERATOR_RE.finditer(source))
            if not matches:
                continue
            match = rng.choice(matches)
            replacement = rng.choice(OPERATORS)
            if replacement == match.group(0):
                continue
            source = source[: match.start()] + replacement + source[match.end() :]
            mutations.append(Mutation("operator", f"{match.group(0)} -> {replacement}"))
        elif kind == "insert":
            lines = source.splitlines()
            index = rng.randrange(len(lines) + 1)
            statement = rng.choice(("print(0)", "val fuzz = 0", "var fuzz = 0"))
            lines.insert(index, statement)
            source = "\n".join(lines) + "\n"
            mutations.append(Mutation("insert", f"line {index}: {statement}"))
        elif kind == "delete":
            lines = source.splitlines()
            candidates = [
                index
                for index, line in enumerate(lines)
                if line.strip() and not line.strip().startswith("#")
            ]
            if not candidates:
                continue
            index = rng.choice(candidates)
            removed = lines.pop(index)
            source = "\n".join(lines) + "\n"
            mutations.append(Mutation("delete", f"line {index}: {removed.strip()[:60]}"))
        else:
            lines = source.splitlines()
            candidates = [
                index
                for index, line in enumerate(lines)
                if line.strip() and not line.strip().startswith("#")
            ]
            if not candidates:
                continue
            index = rng.choice(candidates)
            lines[index] = f"if true {{ {lines[index].strip()} }}"
            source = "\n".join(lines) + "\n"
            mutations.append(Mutation("wrap", f"line {index}"))
    if not mutations:
        return None
    return source, mutations


def minimize(
    source: str,
    fails: Callable[[str], bool],
    *,
    max_attempts: int = 200,
    max_seconds: float | None = None,
    progress_seconds: int = 0,
    progress: Callable[[int, int], None] | None = None,
) -> str:
    """Delta-debug por remoção de linhas: mantém a menor fonte que ainda falha.

    `max_seconds` é o orçamento de relógio: sem ele, um caso lento transforma a
    minimização num loop de minutos e a campanha não termina no `--duration`.
    """
    lines = source.splitlines()
    attempts = 0
    changed = True
    started = time.monotonic()
    last_progress = started
    while changed and attempts < max_attempts:
        if max_seconds is not None and time.monotonic() - started >= max_seconds:
            break
        changed = False
        for index in range(len(lines)):
            candidate = "\n".join(lines[:index] + lines[index + 1 :]) + "\n"
            attempts += 1
            if attempts > max_attempts:
                break
            if progress is not None and progress_seconds > 0:
                now = time.monotonic()
                if now - last_progress >= progress_seconds:
                    progress(attempts, max_attempts)
                    last_progress = now
            if fails(candidate):
                lines.pop(index)
                changed = True
                break
    return "\n".join(lines) + "\n"


def _mutate_ast(
    source: str, rng: random.Random, *, depth: int = thir_eval_ast_mutator.DEFAULT_DEPTH
) -> tuple[str, list[Mutation]] | None:
    """Mutação estrutural guiada por AST (1..depth edições, alvo em caminho de erro)."""
    picked = thir_eval_ast_mutator.mutate(source, rng, depth=depth)
    if picked is None:
        return None
    text, detail = picked
    return text, [Mutation("ast", detail)]


def _mutate(
    source: str,
    rng: random.Random,
    *,
    mutator: str = "text",
    ast_depth: int = thir_eval_ast_mutator.DEFAULT_DEPTH,
) -> tuple[str, list[Mutation]] | None:
    """Escolhe o mutador: texto (default), AST ou os dois por sorteio."""
    if mutator == "ast" or (mutator == "both" and rng.random() < 0.5):
        picked = _mutate_ast(source, rng, depth=ast_depth)
        if picked is not None:
            return picked
        if mutator == "ast":
            return None
    return _mutate_text(source, rng)


def _base_cases(filter_text: str, *, engine: str = "thir") -> list[str]:
    seen: list[str] = []
    for paths in LEVELS.values():
        for path in paths:
            if path not in seen and filter_text in path:
                seen.append(path)
    if engine == "thir":
        # `PENDING` é lacuna declarada do backend: no motor nativo o caso é recusado.
        for path in PENDING:
            if path not in seen and filter_text in path:
                seen.append(path)
    # Casos com `# requires:` (rust) ficam na paridade/gate: no fuzz eles pagam o
    # build nativo uma vez e dominam o orçamento, sem cobrir semântica nova (#363).
    return [path for path in seen if not requirements((ROOT / path).read_text(encoding="utf-8"))]


def _check(path: Path) -> bool:
    try:
        return run_cli("--check", str(path)).returncode == 0
    except Exception:
        # O fuzz do avaliador só aceita o que passa no `--check`; um crash do front end
        # é outra suíte (Atheris/hypothesis) e não pode derrubar a campanha.
        return False


def _fuzz_entry(
    *,
    seed: int,
    duration_s: int,
    cases: int,
    checked: int,
    divergences: list[dict[str, object]],
    jobs: int = 1,
    timeout: int = DEFAULT_TIMEOUT,
    mutator: str = "text",
    engine: str = "thir",
    gaps: int = 0,
) -> dict[str, object]:
    return {
        "kind": "fuzz",
        "date": datetime.now(UTC).date().isoformat(),
        "commit": git_commit(),
        "ref": git_ref(),
        "corpus_hash": corpus_hash(),
        "engine_hash": engine_hash(),
        "soak": False,
        "seed": seed,
        "jobs": jobs,
        "timeout": timeout,
        "mutator": mutator,
        "engine": engine,
        "gaps": gaps,
        "duration_s": duration_s,
        "cases": cases,
        "checked": checked,
        "roots": _roots(divergences),
        "divergences": divergences,
    }


def _warm_evaluator(timeout: int = 180) -> None:
    """Compila o avaliador uma vez; o build não entra no orçamento de um caso."""
    try:
        done = subprocess.run(
            [
                sys.executable,
                str(ROOT / "main.py"),
                "run",
                "--engine=thir",
                "tests/cases/literals.lx",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"fuzz: warm-up skipped ({error})", file=sys.stderr)
        return
    if done.returncode != 0:
        print(f"fuzz: warm-up failed with exit {done.returncode}", file=sys.stderr)


def _dedupe(divergences: list[dict[str, object]]) -> list[dict[str, object]]:
    seen: set[str] = set()
    merged: list[dict[str, object]] = []
    for item in divergences:
        key = str(item.get("sha256", ""))
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


def _roots(divergences: list[dict[str, object]]) -> int:
    """Achados únicos por assinatura: 5 casos do mesmo bug são 1 raiz, não 5."""
    return len({str(item.get("signature", item.get("sha256"))) for item in divergences})


def _signature(result: CaseResult, case_path: str) -> str:
    """Assinatura estável do achado: canal + primeira linha que difere (sem o caminho)."""

    def clean(text: str) -> str:
        return _sanitize(text).replace(_sanitize(case_path), "<case>")

    if result.outcome is not Outcome.DIVERGENCE:
        return f"{result.outcome.value}: {clean(result.detail)}"
    expected, actual = result.expected, result.actual
    if expected is None or actual is None:
        return f"{result.outcome.value}: {clean(result.detail)}"
    if expected[0] != actual[0]:
        return f"exit: {expected[0]} != {actual[0]}"
    for name, left, right in (
        ("stdout", expected[1], actual[1]),
        ("stderr", expected[2], actual[2]),
    ):
        left_lines = left.splitlines()
        right_lines = right.splitlines()
        for index in range(max(len(left_lines), len(right_lines))):
            first = left_lines[index] if index < len(left_lines) else "<missing>"
            second = right_lines[index] if index < len(right_lines) else "<missing>"
            if first != second:
                return f"{name}: {clean(first)} != {clean(second)}"
    return f"{result.outcome.value}: <sem diferenca>"


def _summary(result: CampaignResult, jobs: int) -> None:
    print(
        f"fuzz: cases={result.cases} checked={result.checked} "
        f"divergences={len(result.divergences)} roots={_roots(result.divergences)} "
        f"gaps={result.gaps} duration={result.elapsed}s jobs={jobs}"
    )


def _append_ledger(args: argparse.Namespace, result: CampaignResult, jobs: int) -> bool:
    if args.ledger is None:
        return True
    try:
        run_id = append_ledger(
            args.ledger,
            _fuzz_entry(
                seed=args.seed,
                duration_s=result.elapsed,
                cases=result.cases,
                checked=result.checked,
                divergences=result.divergences,
                jobs=jobs,
                timeout=args.timeout,
                mutator=args.mutator,
                engine=args.engine,
                gaps=result.gaps,
            ),
        )
    except (OSError, ValueError) as error:
        print(f"cannot append the ledger: {error}", file=sys.stderr)
        return False
    print(f"ledger: {run_id}", file=sys.stderr)
    return True


def _write_status(
    path: Path,
    *,
    state: str,
    start: float,
    duration: int,
    seed: int,
    cases: int,
    checked: int,
    divergences: int,
    last_case: str,
    last_kind: str,
    gaps: int = 0,
) -> bool:
    """Writes the dashboard snapshot atomically; False when the path is unusable."""
    elapsed = max(0, int(time.monotonic() - start))
    rate = round(cases / elapsed, 2) if elapsed > 0 else 0.0
    data = {
        "schema": 1,
        "campaign": "thir-eval-fuzz",
        "state": state,
        "duration_s": duration,
        "elapsed_s": elapsed,
        "seed": seed,
        "cases": cases,
        "checked": checked,
        "divergences": divergences,
        "gaps": gaps,
        "last_case": last_case,
        "last_kind": last_kind,
        "rate": rate,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(
            json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    except OSError as error:
        print(f"fuzz: cannot write status: {error}", file=sys.stderr)
        return False
    return True


def timeout_budget(timeout: int) -> int:
    """Orçamento da reexecução que confirma um timeout."""
    return max(timeout * TIMEOUT_RETRY_FACTOR, TIMEOUT_RETRY_MIN)


def is_timeout(result: CaseResult) -> bool:
    """O caso estourou o orçamento (e não divergiu nos canais)."""
    return result.outcome is Outcome.INTERNAL and result.detail.startswith("timeout after")


def run_candidate(
    candidate: Path, *, timeout: int, engine: str = "thir"
) -> tuple[CaseResult, bool]:
    """Roda o caso; um timeout só conta depois de confirmado com folga.

    O achado honesto do avaliador é a divergência de canal ou o travamento que sobrevive
    ao orçamento generoso. Um timeout que passa na segunda tentativa era a máquina, e
    gravar isso no ledger inventa uma divergência que o próximo dia não reproduz.
    Devolve `(resultado, houve_retry)`.
    """
    result = run_case(
        Case(path=str(candidate), block=BLOCK_EVALUATOR, level="fuzz"),
        timeout=timeout,
        engine=engine,
    )
    if not is_timeout(result):
        return result, False
    result = run_case(
        Case(path=str(candidate), block=BLOCK_EVALUATOR, level="fuzz"),
        timeout=timeout_budget(timeout),
        engine=engine,
    )
    return result, True


def _campaign_once(
    args: argparse.Namespace,
    *,
    seed: int,
    out: Path,
    label: str,
    status_path: Path | None = None,
) -> CampaignResult:
    """Roda uma campanha/shard; o ledger é responsabilidade do chamador."""
    bases = _base_cases(args.filter, engine=args.engine)
    if not bases:
        print(f"fuzz: {label}no base case for filter {args.filter!r}", file=sys.stderr)
        return CampaignResult(0, 0, [], 1, 0)

    print(
        f"fuzz: {label}start seed={seed} duration={args.duration}s bases={len(bases)} out={out}",
        file=sys.stderr,
        flush=True,
    )
    rng = random.Random(seed)
    start = time.monotonic()
    last_progress = start
    deadline = start + args.duration
    cases = 0
    checked = 0
    gaps = 0
    divergences: list[dict[str, object]] = []
    status_last = 0.0
    last_case = ""
    last_kind = "start"
    if status_path is not None and not _write_status(
        status_path,
        state="running",
        start=start,
        duration=args.duration,
        seed=seed,
        cases=cases,
        checked=checked,
        divergences=len(divergences),
        last_case=last_case,
        last_kind=last_kind,
    ):
        status_path = None

    with tempfile.TemporaryDirectory(prefix="lox-fuzz-") as directory:
        candidate = Path(directory) / "candidate.lx"
        while time.monotonic() < deadline:
            now = time.monotonic()
            if args.progress > 0 and now - last_progress >= args.progress:
                print(
                    f"fuzz: {label}{cases} cases, {checked} checked, "
                    f"{len(divergences)} divergences, {int(now - start)}s/{args.duration}s",
                    file=sys.stderr,
                    flush=True,
                )
                last_progress = now
            if status_path is not None and now - status_last >= 1.0:
                if not _write_status(
                    status_path,
                    state="running",
                    start=start,
                    duration=args.duration,
                    seed=seed,
                    cases=cases,
                    checked=checked,
                    divergences=len(divergences),
                    last_case=last_case,
                    last_kind=last_kind,
                ):
                    status_path = None
                status_last = now
            if args.max_cases and cases >= args.max_cases:
                break
            base = rng.choice(bases)
            last_case = base
            last_kind = "unchecked"
            source = (ROOT / base).read_text(encoding="utf-8")
            mutated = _mutate(source, rng, mutator=args.mutator, ast_depth=args.ast_depth)
            if mutated is None:
                continue
            text, mutations = mutated
            cases += 1
            candidate.write_text(text, encoding="utf-8")
            if not _check(candidate):
                continue
            checked += 1
            result, retried = run_candidate(candidate, timeout=args.timeout, engine=args.engine)
            last_kind = result.outcome.value
            if result.outcome is Outcome.GAP:
                # Lacuna declarada do motor (`not supported by the backend yet`): não é
                # divergência do I1; conta e segue.
                gaps += 1
                continue
            if result.outcome in (Outcome.PASS, Outcome.SKIP):
                if retried:
                    print(
                        f"fuzz: {label}transient timeout on {base} "
                        f"(passed at {timeout_budget(args.timeout)}s)",
                        file=sys.stderr,
                        flush=True,
                    )
                continue

            hang = retried and is_timeout(result)
            if hang:
                # Minimizar um travamento não reduz a causa e cada tentativa custa o
                # orçamento cheio: o caso vai inteiro para o artefato.
                print(f"fuzz: {label}hang on {base} (not minimized)", file=sys.stderr, flush=True)
                minimized = text
            else:

                def fails(candidate_text: str) -> bool:
                    candidate.write_text(candidate_text, encoding="utf-8")
                    if not _check(candidate):
                        return False
                    outcome = run_case(
                        Case(path=str(candidate), block=BLOCK_EVALUATOR, level="fuzz"),
                        timeout=args.timeout,
                    )
                    return outcome.outcome not in (Outcome.PASS, Outcome.SKIP)

                print(f"fuzz: {label}minimizing {base}...", file=sys.stderr, flush=True)
                minimized = minimize(
                    text,
                    fails,
                    max_attempts=args.minimize_attempts,
                    max_seconds=args.minimize_seconds or None,
                    progress_seconds=args.progress,
                    progress=lambda attempt, total: print(
                        f"fuzz: {label}minimizing... {attempt}/{total}",
                        file=sys.stderr,
                        flush=True,
                    ),
                )
                print(f"fuzz: {label}minimized {base}", file=sys.stderr, flush=True)
            digest = hashlib.sha256(minimized.encode("utf-8")).hexdigest()[:12]
            output = out / f"fuzz_{digest}.lx"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(minimized, encoding="utf-8")
            divergences.append(
                {
                    "base": base,
                    "mutations": [f"{mutation.kind}: {mutation.detail}" for mutation in mutations],
                    "outcome": result.outcome.value,
                    "detail": _sanitize(result.detail),
                    "minimized": _sanitize(str(output)),
                    "sha256": digest,
                    "signature": _signature(result, str(candidate)),
                }
            )
            print(
                f"divergence: {label}{base} -> {output} ({result.outcome.value})",
                file=sys.stderr,
            )
            if status_path is not None and not _write_status(
                status_path,
                state="running",
                start=start,
                duration=args.duration,
                seed=seed,
                cases=cases,
                checked=checked,
                divergences=len(divergences),
                last_case=last_case,
                last_kind=last_kind,
                gaps=gaps,
            ):
                status_path = None
            if args.stop_on_failure:
                break

    elapsed = max(1, int(time.monotonic() - start))
    if status_path is not None:
        _write_status(
            status_path,
            state="failed" if divergences else "done",
            start=start,
            duration=args.duration,
            seed=seed,
            cases=cases,
            checked=checked,
            divergences=len(divergences),
            last_case=last_case,
            last_kind=last_kind,
        )
    return CampaignResult(cases, checked, divergences, elapsed, gaps)


def _as_int(value: object) -> int:
    return value if isinstance(value, int) else 0


def _read_status(path: Path) -> dict[str, object]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _aggregate_status(
    path: Path,
    shards: list[Path],
    *,
    duration: int,
    seed: int,
    state: str,
) -> None:
    """Soma os snapshots dos shards num arquivo só; é o que o dashboard lê."""
    cases = checked = divergences = gaps = elapsed = 0
    last_case = ""
    last_kind = ""
    for shard in shards:
        data = _read_status(shard)
        cases += _as_int(data.get("cases"))
        checked += _as_int(data.get("checked"))
        divergences += _as_int(data.get("divergences"))
        gaps += _as_int(data.get("gaps"))
        shard_elapsed = _as_int(data.get("elapsed_s"))
        if shard_elapsed >= elapsed and data.get("last_case"):
            last_case = str(data["last_case"])
            last_kind = str(data.get("last_kind", ""))
        elapsed = max(elapsed, shard_elapsed)
    payload = {
        "schema": 1,
        "campaign": "thir-eval-fuzz",
        "state": state,
        "duration_s": duration,
        "elapsed_s": elapsed,
        "seed": seed,
        "cases": cases,
        "checked": checked,
        "divergences": divergences,
        "gaps": gaps,
        "last_case": last_case,
        "last_kind": last_kind,
        "rate": round(cases / elapsed, 2) if elapsed > 0 else 0.0,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(
            json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, path)
    except OSError as error:
        print(f"fuzz: cannot write status: {error}", file=sys.stderr)


def _shard_job(args: argparse.Namespace, shard: int) -> CampaignResult:
    """Worker do ProcessPoolExecutor: um shard, sem ledger (o pai agrega)."""
    return _campaign_once(
        args, seed=args.seed, out=args.out, label=f"[shard {shard}] ", status_path=args.status
    )


def _campaign_parallel(args: argparse.Namespace) -> int:
    start = time.monotonic()
    per_shard = split_max_cases(args.max_cases, args.jobs)
    results: list[CampaignResult] = []
    status_path = args.status
    shard_statuses: list[Path] = []
    stop = Event()
    ticker: Thread | None = None
    if status_path is not None:
        shard_statuses = [
            status_path.with_name(f"{status_path.stem}-{shard}.json") for shard in range(args.jobs)
        ]

        def tick() -> None:
            while not stop.wait(1.0):
                _aggregate_status(
                    status_path,
                    shard_statuses,
                    duration=args.duration,
                    seed=args.seed,
                    state="running",
                )

        ticker = Thread(target=tick, daemon=True)
        ticker.start()
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = {}
        for shard in range(args.jobs):
            shard_args = copy.copy(args)
            shard_args.seed = shard_seed(args.seed, shard)
            shard_args.max_cases = per_shard
            shard_args.out = args.out / f"shard-{shard}"
            shard_args.ledger = None
            shard_args.status = shard_statuses[shard] if shard_statuses else None
            futures[pool.submit(_shard_job, shard_args, shard)] = shard
        for future in as_completed(futures):
            shard = futures[future]
            try:
                result = future.result()
            except Exception as error:  # o shard morreu; os outros continuam
                print(f"fuzz: shard {shard} failed: {error}", file=sys.stderr)
                continue
            results.append(result)
            print(
                f"fuzz: shard {shard} done cases={result.cases} "
                f"checked={result.checked} divergences={len(result.divergences)}",
                file=sys.stderr,
                flush=True,
            )
            if args.stop_on_failure and result.divergences:
                for other in futures:
                    other.cancel()
                break

    if ticker is not None:
        stop.set()
        ticker.join(timeout=2)
    elapsed = max(1, int(time.monotonic() - start))
    cases = sum(result.cases for result in results)
    checked = sum(result.checked for result in results)
    gaps = sum(result.gaps for result in results)
    divergences = _dedupe([item for result in results for item in result.divergences])
    aggregate = CampaignResult(cases, checked, divergences, elapsed, gaps)
    if status_path is not None:
        _aggregate_status(
            status_path,
            shard_statuses,
            duration=args.duration,
            seed=args.seed,
            state="failed" if divergences else "done",
        )
    ok = _append_ledger(args, aggregate, args.jobs)
    _summary(aggregate, args.jobs)
    if not ok:
        return EXIT_INTERNAL
    return EXIT_OK if not divergences else EXIT_DIVERGENCE


def _replay(args: argparse.Namespace) -> int:
    """Roda os `.lx` de um diretório pelo harness, sem mutar: artefato vira regressão."""
    start = time.monotonic()
    files = sorted(path for path in args.replay.glob("**/*.lx") if path.is_file())
    if not files:
        print(f"replay: no .lx under {args.replay}", file=sys.stderr)
        return 2
    divergences: list[dict[str, object]] = []
    checked = 0
    for path in files:
        result, retried = run_candidate(path, timeout=args.timeout, engine=args.engine)
        checked += 1
        if retried and result.outcome in (Outcome.PASS, Outcome.SKIP):
            print(
                f"replay: transient timeout on {path} (passed at {timeout_budget(args.timeout)}s)",
                file=sys.stderr,
                flush=True,
            )
        if result.outcome in (Outcome.PASS, Outcome.SKIP):
            continue
        text = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
        divergences.append(
            {
                "base": "replay",
                "mutations": [],
                "outcome": result.outcome.value,
                "detail": _sanitize(result.detail),
                "minimized": _sanitize(str(path)),
                "sha256": digest,
                "signature": _signature(result, str(path)),
            }
        )
        print(f"replay: {path} ({result.outcome.value})", file=sys.stderr, flush=True)
    elapsed = max(1, int(time.monotonic() - start))
    campaign = CampaignResult(len(files), checked, divergences, elapsed, 0)
    if args.ledger is not None:
        args.mutator = "replay"
        if not _append_ledger(args, campaign, 1):
            return EXIT_INTERNAL
    _summary(campaign, 1)
    if any(item["outcome"] == Outcome.INTERNAL.value for item in divergences):
        return EXIT_INTERNAL
    return EXIT_OK if not divergences else EXIT_DIVERGENCE


def _campaign(args: argparse.Namespace) -> int:
    if missing_toolchain() is not None:
        print("fuzz needs the native toolchain (llvmlite, cc, libgc)", file=sys.stderr)
        return 2
    if args.replay is not None:
        return _replay(args)
    bases = _base_cases(args.filter, engine=args.engine)
    if not bases:
        print(f"no base case for filter {args.filter!r}", file=sys.stderr)
        return 2

    _warm_evaluator()
    if args.jobs > 1:
        print(
            f"fuzz: start duration={args.duration}s seed={args.seed} "
            f"jobs={args.jobs} bases={len(bases)}",
            file=sys.stderr,
            flush=True,
        )
        return _campaign_parallel(args)

    result = _campaign_once(args, seed=args.seed, out=args.out, label="", status_path=args.status)
    ok = _append_ledger(args, result, 1)
    _summary(result, 1)
    if not ok:
        return EXIT_INTERNAL
    return EXIT_OK if not result.divergences else EXIT_DIVERGENCE


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="thir_eval_fuzz",
        description="Fuzz de mutação de fonte do THIR eval (ADR-0159).",
    )
    parser.add_argument("--duration", type=int, default=DEFAULT_DURATION, help="segundos")
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="seed determinística (default: o relógio, para não repetir a mesma vizinhança)",
    )
    parser.add_argument("--max-cases", type=int, default=0, help="0 = sem limite (por shard)")
    parser.add_argument("--filter", default="", help="substring do caminho do caso-base")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="segundos por caso")
    parser.add_argument("--out", type=Path, default=Path("fuzz-out"), help="diretório da falha")
    parser.add_argument(
        "--engine",
        choices=("thir", "native"),
        default="thir",
        help="motor candidato: thir (avaliador em Loxia) ou native (backend compilado)",
    )
    parser.add_argument(
        "--replay",
        type=Path,
        default=None,
        help="roda os .lx de um diretório, sem mutar (artefato vira regressão)",
    )
    parser.add_argument(
        "--ast-depth",
        type=int,
        default=thir_eval_ast_mutator.DEFAULT_DEPTH,
        help="edições AST por programa (default 2)",
    )
    parser.add_argument(
        "--mutator",
        choices=("text", "ast", "both"),
        default="text",
        help="text: literal/operador/linha; ast: if/try/except/is-as; both: sorteia",
    )
    parser.add_argument("--ledger", type=Path, default=None, help="anexa a campanha ao ledger")
    parser.add_argument(
        "--status",
        type=Path,
        default=None,
        help="snapshot atômico para o dashboard (requer --jobs 1)",
    )
    parser.add_argument("--stop-on-failure", action="store_true", help="para na primeira falha")
    parser.add_argument(
        "--jobs",
        type=int,
        default=DEFAULT_JOBS,
        help="shards em processos paralelos (1 = serial)",
    )
    parser.add_argument(
        "--progress",
        type=int,
        default=10,
        help="segundos entre linhas de progresso (0 desliga)",
    )
    parser.add_argument("--minimize-attempts", type=int, default=200, help="limite do delta-debug")
    parser.add_argument(
        "--minimize-seconds",
        type=int,
        default=DEFAULT_MINIMIZE_SECONDS,
        help="orçamento de relógio da minimização (0 = sem limite)",
    )
    args = parser.parse_args(argv)
    if args.duration < 0:
        parser.error("--duration must be >= 0")
    if args.jobs < 1:
        parser.error("--jobs must be >= 1")
    if args.progress < 0:
        parser.error("--progress must be >= 0")
    if args.minimize_attempts < 1:
        parser.error("--minimize-attempts must be >= 1")
    if args.minimize_seconds < 0:
        parser.error("--minimize-seconds must be >= 0")
    if args.ast_depth < 1:
        parser.error("--ast-depth must be >= 1")
    if args.replay is not None and (args.filter or args.max_cases or args.status):
        parser.error("--replay cannot be combined with --filter/--max-cases/--status")
    if args.seed is None:
        args.seed = resolve_seed(None)
        print(f"fuzz: seed {args.seed} (timestamp)", file=sys.stderr, flush=True)
    return _campaign(args)


if __name__ == "__main__":
    raise SystemExit(main())
