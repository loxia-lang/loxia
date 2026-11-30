#!/usr/bin/env bash
# Fuzz em shards independentes (item 1): aquece o avaliador uma vez, roda N fuzzers
# com seeds/out/ledgers separados e mescla os ledgers em sequência. O `--jobs N` do
# próprio fuzzer faz o mesmo em processos; este script é o caminho sem alterar código.
set -euo pipefail

REPO="${LOX_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
PY="${LOX_PYTHON:-$REPO/.venv/bin/python}"
SHARDS="${FUZZ_SHARDS:-8}"
SECONDS_PER_SHARD="${FUZZ_SECONDS:-600}"
SEED="${FUZZ_SEED:-0}"
TIMEOUT="${FUZZ_TIMEOUT:-5}"
FILTER="${FUZZ_FILTER:-}"
OUT="${FUZZ_OUT:-$REPO/.fuzz-shards}"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$REPO/.uv-cache}"

cd "$REPO"
"$PY" main.py run --engine=thir tests/cases/literals.lx >/dev/null 2>&1 || {
    echo "fuzz: warm-up failed; abortando" >&2
    exit 2
}
mkdir -p "$OUT"

extra=()
if [[ -n "$FILTER" ]]; then
    extra=(--filter "$FILTER")
fi

pids=()
for ((shard = 0; shard < SHARDS; shard++)); do
    "$PY" tests/thir_eval_fuzz.py \
        --seed "$((SEED + shard * 100003))" \
        --duration "$SECONDS_PER_SHARD" \
        --timeout "$TIMEOUT" \
        --progress 10 \
        --out "$OUT/shard-$shard" \
        --ledger "$OUT/ledger-$shard.json" \
        "${extra[@]}" &
    pids+=("$!")
done

status=0
for pid in "${pids[@]}"; do
    wait "$pid" || status=1
done

"$PY" - "$OUT" <<'PY'
import json
import sys
from pathlib import Path

from tests.thir_eval_parity import append_ledger

out = Path(sys.argv[1])
target = out / "merged.json"
count = 0
for ledger in sorted(out.glob("ledger-*.json")):
    for entry in json.loads(ledger.read_text(encoding="utf-8"))["entries"]:
        append_ledger(target, entry)
        count += 1
print(f"fuzz: merged {count} ledger entries into {target}")
PY

exit "$status"
