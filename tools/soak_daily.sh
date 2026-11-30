#!/usr/bin/env bash
# Runner diário do soak do THIR eval (ADR-0159, G2 contínuo).
#
# Roda o corpus completo no código congelado da branch `soak` (num worktree
# separado), anexa a entrada ao ledger e faz push. O timer systemd do usuário
# (`make soak-install`) chama este script uma vez por dia. O workflow do GitHub
# só agenda a partir do branch default; este runner cobre a janela até o
# workflow chegar ao `main`.
set -euo pipefail

REPO="${LOX_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
WORKTREE="${LOX_SOAK_WORKTREE:-$REPO/.soak-worktree}"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$REPO/.uv-cache}"

cd "$REPO"
git fetch origin dev
git fetch origin soak || true

if git show-ref --verify --quiet refs/remotes/origin/soak; then
  if [ -e "$WORKTREE/.git" ]; then
    git -C "$WORKTREE" fetch origin
    git -C "$WORKTREE" reset --hard origin/soak
  else
    git worktree add -f "$WORKTREE" -B soak origin/soak
  fi
else
  if [ -e "$WORKTREE/.git" ]; then
    git -C "$WORKTREE" fetch origin
    git -C "$WORKTREE" reset --hard origin/dev
  else
    git worktree add -f "$WORKTREE" -B soak origin/dev
  fi
fi

cd "$WORKTREE"
uv sync --locked --all-groups --extra llvm

set +e
LOX_REQUIRE_LLVM=1 make thir-eval-soak
status=$?
set -e

git add tests/thir_eval/soak.json
if git diff --cached --quiet; then
  echo "soak: no ledger change"
else
  git commit -s -m "chore(thir-eval): daily soak $(date -u +%F)"
  git push origin HEAD:soak
fi

exit "$status"
