# SPDX-License-Identifier: MIT OR Apache-2.0
"""Lançador do fuzz do THIR eval: um comando, defaults sensatos e dashboard TUI.

O `tests/thir_eval_fuzz.py` continua sendo o motor (CLI completa); este script existe para
não obrigar a decorar flags: roda a campanha com os defaults do projeto, manda o stderr para
um log e, com `--watch`, abre o dashboard `fuzz_watch` do pacote `tui` (ou imprime uma linha
de status se o pacote não estiver por perto).

    uv run python tools/fuzz.py --duration 3600 --watch
    uv run python tools/fuzz.py --engine native --duration 600 --watch
    uv run python tools/fuzz.py --replay fuzz-out

O dashboard é read-only e lê o arquivo `--status` escrito pelo motor (contrato em
`docs/spec/status-json.md` do pacote `tui`).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "tests/thir_eval_fuzz.py"
TUI_ENV = "LOX_TUI_DIR"
DEFAULT_STATUS = Path("fuzz-out/status.json")


def tui_directory(explicit: str | None) -> Path | None:
    """Onde está o pacote `tui`; `None` quando o exemplo não está disponível."""
    candidates = [explicit, os.environ.get(TUI_ENV), str(ROOT.parent / "loxia-tui")]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if (path / "examples/fuzz_watch/main.lx").is_file():
            return path
    return None


def build_command(args: argparse.Namespace) -> list[str]:
    """Comando do motor; separado para testar sem rodar campanha."""
    base = [sys.executable, str(ENGINE)]
    if args.replay is not None:
        command = [
            *base,
            "--replay",
            str(args.replay),
            "--timeout",
            str(args.timeout),
            "--engine",
            args.engine,
        ]
        if args.ledger is not None:
            command += ["--ledger", str(args.ledger)]
        return command
    command = [
        *base,
        "--duration",
        str(args.duration),
        "--jobs",
        str(args.jobs),
        "--timeout",
        str(args.timeout),
        "--mutator",
        args.mutator,
        "--ast-depth",
        str(args.ast_depth),
        "--engine",
        args.engine,
        "--out",
        str(args.out),
        "--progress",
        str(args.progress),
    ]
    if args.status is not None:
        command += ["--status", str(args.status)]
    if args.ledger is not None:
        command += ["--ledger", str(args.ledger)]
    if args.seed is not None:
        command += ["--seed", str(args.seed)]
    if args.max_cases is not None:
        command += ["--max-cases", str(args.max_cases)]
    return command


def status_line(path: Path | None) -> str:
    """Uma linha legível do snapshot; silêncio quando o arquivo ainda não existe."""
    if path is None:
        return ""
    try:
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "status: aguardando o primeiro snapshot"
    return (
        f"status: {data.get('state')} cases={data.get('cases')} "
        f"checked={data.get('checked')} divergences={data.get('divergences')} "
        f"gaps={data.get('gaps', 0)} {data.get('elapsed_s')}s/{data.get('duration_s')}s"
    )


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="tools/fuzz.py", description=__doc__)
    parser.add_argument("--duration", type=int, default=3600, help="segundos (default 1 h)")
    parser.add_argument("--jobs", type=int, default=8, help="shards (default 8)")
    parser.add_argument("--timeout", type=int, default=5, help="segundos por caso")
    parser.add_argument(
        "--engine", choices=("thir", "native"), default="thir", help="motor candidato"
    )
    parser.add_argument(
        "--mutator", choices=("text", "ast", "both"), default="ast", help="mutador (default ast)"
    )
    parser.add_argument("--ast-depth", type=int, default=2, help="edições AST por programa")
    parser.add_argument("--seed", type=int, default=None, help="seed fixa (default: relógio)")
    parser.add_argument("--out", type=Path, default=Path("fuzz-out"), help="diretório da falha")
    parser.add_argument(
        "--status",
        type=Path,
        default=DEFAULT_STATUS,
        help="snapshot do dashboard (default fuzz-out/status.json)",
    )
    parser.add_argument("--ledger", type=Path, default=None, help="anexa a campanha ao ledger")
    parser.add_argument("--progress", type=int, default=60, help="segundos entre linhas")
    parser.add_argument("--max-cases", type=int, default=None, help="teto de casos por shard")
    parser.add_argument("--replay", type=Path, default=None, help="roda artefatos, sem mutar")
    parser.add_argument(
        "--watch",
        action="store_true",
        help="abre o dashboard TUI (ou imprime o status se o pacote tui não existir)",
    )
    parser.add_argument("--tui-dir", default=None, help=f"pacote tui (ou ${TUI_ENV})")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    command = build_command(args)
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log = args.out / f"fuzz-{stamp}.log"
    with log.open("w", encoding="utf-8") as handle:
        campaign = subprocess.Popen(
            command,
            cwd=ROOT,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    print(f"fuzz: pid {campaign.pid}  log {log}")
    if args.status is not None:
        print(f"fuzz: status {args.status}")

    tui = tui_directory(args.tui_dir) if args.watch else None
    if tui is not None and args.status is not None:
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "main.py"),
                "run",
                "main.lx",
                "--",
                f"--status={args.status}",
                "--interactive",
            ],
            cwd=tui / "examples/fuzz_watch",
            check=False,
        )
        print(f"fuzz: campanha segue em {log} (pid {campaign.pid})")
        return 0
    if args.watch:
        while campaign.poll() is None:
            line = status_line(args.status)
            if line:
                print(line, flush=True)
            time.sleep(5)
    return campaign.wait()


if __name__ == "__main__":
    raise SystemExit(main())
