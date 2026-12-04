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
    # Um push que falhou ontem não pode ser descartado pelo reset de hoje: recupera
    # a entrada pendente antes de alinhar com origin/soak.
    if [ "$(git -C "$WORKTREE" rev-list --count origin/soak..HEAD)" -gt 0 ]; then
      git -C "$WORKTREE" push origin HEAD:soak || true
    fi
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

# Identidade git: o timer não herda a identidade do usuário, e um commit sem
# user.name/email falha depois de já ter anexado a entrada.
if [ -z "$(git config user.email || true)" ]; then
  git config user.name "${LOX_GIT_NAME:-lox soak}"
  git config user.email "${LOX_GIT_EMAIL:-soak@loxia.invalid}"
fi

git add tests/thir_eval/soak.json
if git diff --cached --quiet; then
  echo "soak: no ledger change"
else
  git commit -s -m "chore(thir-eval): daily soak $(date -u +%F)"
  # A `soak` é compartilhada com o merge semanal: se o push falhar, rebase e tenta
  # de novo em vez de deixar a entrada só no worktree (e sumir no reset seguinte).
  git push origin HEAD:soak || {
    git pull --rebase --autostash origin soak
    git push origin HEAD:soak
  }
fi

exit "$status"
