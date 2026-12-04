# SPDX-License-Identifier: MIT OR Apache-2.0
"""Regressões do runner diário do soak (`tools/soak_daily.sh`, ADR-0159 §7/#344).

O runner roda num timer: sem identidade git o commit falha depois do append, e um push
que falha some no `reset --hard` do dia seguinte. O teste monta um origin temporário e
prova a recuperação da entrada pendente e a identidade definida pelo próprio script.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/soak_daily.sh"
LEDGER = Path("tests/thir_eval/soak.json")


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
        check=True,
        env=env,
    )
    return done.stdout.strip()


def _shim(directory: Path, name: str, body: str) -> None:
    path = directory / name
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _identity_env(git_config: Path) -> dict[str, str]:
    """Isola a config global/system: o script precisa definir a identidade sozinho."""
    return {
        **os.environ,
        "GIT_CONFIG_GLOBAL": str(git_config / "missing"),
        "GIT_CONFIG_SYSTEM": str(git_config / "missing"),
        "GIT_AUTHOR_DATE": "2026-12-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-12-01T00:00:00Z",
    }


@pytest.fixture()
def soak_repo(tmp_path: Path) -> Path:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", str(origin)], check=True, capture_output=True)
    seed = tmp_path / "seed"
    seed.mkdir()
    _git(seed, "init", "-b", "dev")
    _git(seed, "config", "user.name", "seed")
    _git(seed, "config", "user.email", "seed@example.invalid")
    (seed / "README.md").write_text("seed\n", encoding="utf-8")
    _git(seed, "add", "README.md")
    _git(seed, "commit", "-s", "-m", "chore: seed")
    _git(seed, "remote", "add", "origin", str(origin))
    _git(seed, "push", "origin", "dev")
    _git(seed, "checkout", "-b", "soak")
    (seed / "ledger").write_text("[]\n", encoding="utf-8")
    _git(seed, "add", "ledger")
    _git(seed, "commit", "-s", "-m", "chore: soak seed")
    _git(seed, "push", "origin", "soak")

    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", str(origin), str(repo)], check=True, capture_output=True)
    _git(repo, "config", "user.name", "clone")
    _git(repo, "config", "user.email", "clone@example.invalid")
    worktree = repo / ".soak-worktree"
    _git(repo, "worktree", "add", "-f", str(worktree), "-B", "soak", "origin/soak")
    return repo


def test_soak_daily_recupera_entrada_nao_empurrada(tmp_path: Path, soak_repo: Path) -> None:
    repo = soak_repo
    worktree = repo / ".soak-worktree"
    ledger = worktree / LEDGER
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(json.dumps({"schema_version": 1, "entries": []}), encoding="utf-8")
    _git(worktree, "add", str(LEDGER))
    _git(worktree, "commit", "-s", "-m", "chore(thir-eval): daily soak pendente")
    pending = _git(worktree, "rev-parse", "HEAD")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _shim(bin_dir, "uv", "#!/bin/sh\nexit 0\n")
    _shim(
        bin_dir,
        "make",
        "#!/bin/sh\n"
        'printf \'{"schema_version": 1, "entries": [{"run_id": "hoje"}]}\\n\' > tests/thir_eval/soak.json\n'
        "exit 0\n",
    )

    env = {
        **_identity_env(tmp_path),
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "LOX_REPO": str(repo),
        "LOX_SOAK_WORKTREE": str(worktree),
        "UV_CACHE_DIR": str(tmp_path / "cache"),
    }
    done = subprocess.run(
        ["bash", str(SCRIPT)], cwd=repo, env=env, capture_output=True, encoding="utf-8"
    )

    assert done.returncode == 0, done.stderr
    # A entrada pendente foi recuperada antes do reset, e o dia novo foi empurrado.
    log = _git(repo, "log", "--format=%s", "origin/soak")
    assert "chore(thir-eval): daily soak pendente" in log
    assert any(message.startswith("chore(thir-eval): daily soak ") for message in log.splitlines())
    assert _git(repo, "rev-parse", "origin/soak") == _git(worktree, "rev-parse", "HEAD")
    assert pending in _git(repo, "log", "--format=%H", "origin/soak")
