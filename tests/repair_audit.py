# SPDX-License-Identifier: MIT OR Apache-2.0
"""Mede o *imposto de estritude*: quantos diagnósticos chegam sem caminho de reparo.

Um diagnóstico é **reparável** quando traz `help` (a frase que diz o que escrever no lugar)
ou `fixes[]` (edições aplicáveis). Prosa dentro da `message` **não conta**: não é campo, não
é aplicável por ferramenta e não é verificável — contá-la deixaria a métrica dependente de
estilo de redação. O contrato completo está na issue da camada de reparo (F6).

Uso:
    python -m tests.repair_audit                 # corpus inteiro (tests/cases)
    python -m tests.repair_audit --set errors    # só os casos `# expect error:`
    python -m tests.repair_audit --set prior-bleed --json
    python -m tests.repair_audit --all           # todas as populações

O tool não escreve nada e não toca no checker: ele só lê `check --json` e conta. É a medição
que sustenta os números da issue e o alvo do ratchet do F6.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT: Path = Path(__file__).resolve().parents[1]
CASES_DIR: Path = ROOT / "tests" / "cases"
PRIOR_BLEED_DIR: Path = ROOT / "tests" / "prior_bleed"
CATALOG: Path = ROOT / "loxia" / "_spec" / "index.json"

ERROR_MARKER: str = "# expect error:"
REPAIR_SEVERITIES: tuple[str, ...] = ("error", "warning")


@dataclass(frozen=True)
class Diag:
    """Um diagnóstico, reduzido ao que a métrica precisa."""

    code: str
    severity: str
    phase: str
    file: str
    line: int | None
    has_help: bool
    has_fix: bool

    @property
    def repaired(self) -> bool:
        return self.has_help or self.has_fix


@dataclass(frozen=True)
class Audit:
    label: str
    files: int
    diags: tuple[Diag, ...]


@dataclass(frozen=True)
class Totals:
    """Contagens de um grupo de diagnósticos.

    `repaired` é a contagem dos que têm `help` **ou** `fixes`, não a soma das duas: o mesmo
    diagnóstico pode trazer os dois, e somar contaria duas vezes.
    """

    total: int
    with_help: int
    with_fix: int
    repaired: int

    @property
    def missing(self) -> int:
        return self.total - self.repaired


@dataclass(frozen=True)
class CodeStat:
    code: str
    severity: str
    phase: str
    count: int
    files: int
    with_help: int
    with_fix: int
    documented: bool


def _catalog() -> frozenset[str]:
    if not CATALOG.exists():
        return frozenset()
    data: dict[str, Any] = json.loads(CATALOG.read_text(encoding="utf-8"))
    return frozenset(str(entry["code"]) for entry in data.get("codes", []))


def _check_json(path: Path) -> dict[str, Any]:
    from tests.inprocess import run_cli

    captured = run_cli("check", "--json", str(path))
    try:
        envelope: dict[str, Any] = json.loads(captured.stdout)
    except json.JSONDecodeError:
        return {"diagnostics": []}
    return envelope


def _to_diags(path: Path, envelope: dict[str, Any]) -> list[Diag]:
    out: list[Diag] = []
    for raw in envelope.get("diagnostics", []):
        span = raw.get("span") or {}
        start = span.get("start") or {}
        line = start.get("line")
        out.append(
            Diag(
                code=str(raw.get("code", "?")),
                severity=str(raw.get("severity", "?")),
                phase=str(raw.get("phase", "?")),
                file=path.name,
                line=line if isinstance(line, int) else None,
                has_help=bool(raw.get("help")),
                has_fix=bool(raw.get("fixes")),
            )
        )
    return out


def audit(paths: list[Path], label: str) -> Audit:
    """Roda `check --json` em cada arquivo e devolve os diagnósticos achatados."""
    diags: list[Diag] = []
    for path in sorted(paths):
        diags.extend(_to_diags(path, _check_json(path)))
    return Audit(label=label, files=len(paths), diags=tuple(diags))


def of_severity(diags: tuple[Diag, ...], severity: str) -> tuple[Diag, ...]:
    return tuple(d for d in diags if d.severity == severity)


def totals(diags: tuple[Diag, ...]) -> Totals:
    return Totals(
        total=len(diags),
        with_help=sum(1 for d in diags if d.has_help),
        with_fix=sum(1 for d in diags if d.has_fix),
        repaired=sum(1 for d in diags if d.repaired),
    )


def first_errors(run: Audit) -> tuple[Diag, ...]:
    """O primeiro erro de cada arquivo: o que um agente lê antes de qualquer outra coisa."""
    seen: set[str] = set()
    firsts: list[Diag] = []
    for diag in run.diags:
        if diag.severity != "error" or diag.file in seen:
            continue
        seen.add(diag.file)
        firsts.append(diag)
    return tuple(firsts)


def by_code(run: Audit) -> tuple[CodeStat, ...]:
    catalog = _catalog()
    grouped: dict[str, list[Diag]] = {}
    for diag in run.diags:
        grouped.setdefault(diag.code, []).append(diag)
    stats = [
        CodeStat(
            code=code,
            severity=items[0].severity,
            phase=items[0].phase,
            count=len(items),
            files=len({item.file for item in items}),
            with_help=sum(1 for item in items if item.has_help),
            with_fix=sum(1 for item in items if item.has_fix),
            documented=code in catalog,
        )
        for code, items in grouped.items()
    ]
    return tuple(sorted(stats, key=lambda stat: (-stat.count, stat.code)))


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def render(run: Audit, top: int = 20) -> str:
    errors = of_severity(run.diags, "error")
    warnings = of_severity(run.diags, "warning")
    firsts = first_errors(run)
    lines = [
        f"== {run.label} ==",
        f"arquivos={run.files}  diagnósticos={len(run.diags)}  "
        f"erros={len(errors)}  warnings={len(warnings)}  "
        f"arquivos com erro={len(firsts)}",
    ]
    for name, group in (
        ("erros", errors),
        ("warnings", warnings),
        ("primeiro erro/arquivo", firsts),
    ):
        if not group:
            lines.append(f"  {name}: nenhum")
            continue
        t = totals(group)
        lines.append(
            f"  {name}: total={t.total}  help={t.with_help} ({_pct(t.with_help, t.total)})  "
            f"fix={t.with_fix} ({_pct(t.with_fix, t.total)})  "
            f"SEM reparo={t.missing} ({_pct(t.missing, t.total)})"
        )
    lines.append("")
    lines.append(
        f"  {'cod':7} {'sev':7} {'fase':10} {'diag':>5} {'arq':>4} "
        f"{'help':>5} {'fix':>4} {'doc':>4}"
    )
    for stat in by_code(run)[:top]:
        lines.append(
            f"  {stat.code:7} {stat.severity:7} {stat.phase:10} {stat.count:5} {stat.files:4} "
            f"{stat.with_help:5} {stat.with_fix:4} {'sim' if stat.documented else 'NAO':>4}"
        )
    dead = [s for s in by_code(run) if s.severity == "error" and not (s.with_help or s.with_fix)]
    lines.append("")
    lines.append(
        f"  códigos de ERRO sem help/fix: {len(dead)} ({sum(s.count for s in dead)} ocorrências)"
    )
    for stat in dead[:top]:
        lines.append(f"    {stat.code:7} x{stat.count}")
    return "\n".join(lines)


def to_json(run: Audit) -> dict[str, Any]:
    def pack(group: tuple[Diag, ...]) -> dict[str, int]:
        t = totals(group)
        return {
            "total": t.total,
            "with_help": t.with_help,
            "with_fix": t.with_fix,
            "repaired": t.repaired,
            "missing": t.missing,
        }

    return {
        "label": run.label,
        "files": run.files,
        "diagnostics": len(run.diags),
        "errors": pack(of_severity(run.diags, "error")),
        "warnings": pack(of_severity(run.diags, "warning")),
        "first_error": pack(first_errors(run)),
        "codes": [
            {
                "code": s.code,
                "severity": s.severity,
                "phase": s.phase,
                "count": s.count,
                "files": s.files,
                "with_help": s.with_help,
                "with_fix": s.with_fix,
                "documented": s.documented,
            }
            for s in by_code(run)
        ],
    }


def paths_for(kind: str) -> list[Path]:
    """As populações que a medição distingue."""
    if kind == "prior-bleed":
        return list(PRIOR_BLEED_DIR.glob("*.lx"))
    corpus = list(CASES_DIR.rglob("*.lx"))
    if kind == "errors":
        return [p for p in corpus if ERROR_MARKER in p.read_text(encoding="utf-8")]
    return corpus


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="repair_audit",
        description="Conta diagnósticos com e sem caminho de reparo (help/fixes).",
    )
    parser.add_argument(
        "--set",
        dest="which",
        choices=("corpus", "errors", "prior-bleed"),
        default="corpus",
        help="população medida (default: corpus)",
    )
    parser.add_argument("--all", action="store_true", help="mede as três populações")
    parser.add_argument("--json", action="store_true", help="emite JSON em vez da tabela")
    parser.add_argument("--top", type=int, default=20, help="quantos códigos listar")
    args = parser.parse_args(argv)

    kinds = ("corpus", "errors", "prior-bleed") if args.all else (args.which,)
    audit_runs = [audit(paths_for(kind), kind) for kind in kinds]
    if args.json:
        payload = [to_json(run) for run in audit_runs]
        text = json.dumps(
            payload[0] if len(payload) == 1 else payload, indent=2, ensure_ascii=False
        )
    else:
        text = "\n\n".join(render(run, top=args.top) for run in audit_runs)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
