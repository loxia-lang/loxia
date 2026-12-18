# Atalhos de desenvolvimento. Requer `uv` (https://docs.astral.sh/uv/).
.DEFAULT_GOAL := help

FILE ?=
COVERAGE_JOBS ?= 4
# Workers do pytest-xdist no loop local. `auto` usa o número de CPUs; `0` desliga.
TEST_JOBS ?= auto
# 1 = toolchain nativa ausente falha (CI/gate); vazio = skip (dev sem llvmlite/libgc).
REQUIRE_LLVM ?=
# Duração do fuzz de mutação (s); 86400 = campanha de 24 h (pós-freeze).
FUZZ_SECONDS ?= 60
# Se definido, a campanha de fuzz anexa uma entrada kind="fuzz" ao ledger.
FUZZ_LEDGER ?=
# Shards paralelos do fuzzer (1 = serial); cada um roda com seed própria.
FUZZ_JOBS ?= 1
# Shards do caminho por shell (tools/fuzz_shards.sh).
FUZZ_SHARDS ?= 8
# Opcionais do fuzz (vazio = default do fuzzer).
FUZZ_SEED ?=
FUZZ_TIMEOUT ?=
FUZZ_FILTER ?=
FUZZ_OUT ?=
VERSION ?= 1.0
TAG ?= v1.0.0

.PHONY: help run test test-serial test-fast test-backend test-backend-all smoke-backend case lint type fmt fmt-check check check-serial check-fast oracle oracle-update check-snapshot check-snapshot-update coverage coverage-ratchet coverage-update coverage-backend coverage-ratchet-backend coverage-update-backend regen docs-sync docs-index docs-build docs-dev docs-links docs-version docs-i18n-check stdlib-docs levels codes checker-rules features primitives representation grammar grammar-assets docs-fresh hooks bench bench-check bench-check-baseline bench-lsp bench-native baseline fuzz fuzz-watch fuzz-checker monomorph frontend-bench ast-schema thir-schema thir-snapshot ll-snapshot thir-parity thir-eval thir-eval-pytest thir-eval-smoke thir-eval-status thir-eval-soak thir-eval-fuzz thir-eval-fuzz-shards c-coverage c-check c-harness c-ledger c-measure c-bootstrap soak-daily soak-install

help:
	@echo "make run FILE=examples/x.lx   executa um script (sem FILE abre o REPL)"
	@echo "make test                      pytest (suite completa, em paralelo)"
	@echo "make test-serial               suite completa em série (investigar um erro)"
	@echo "make test-fast                 pytest sem nativos/instalação, em paralelo (loop local)"
	@echo "make test-fast TEST_JOBS=0     pytest sem paralelismo (depurar um caso)"
	@echo "make test-backend              backend sem os casos lentos, em paralelo (loop local)"
	@echo "make test-backend TEST_JOBS=0  backend em série (depurar um caso)"
	@echo "make test-backend-all          backend completo, incluindo os casos lentos"
	@echo "make smoke-backend             um caso por nível do backend, em processo real"
	@echo "make case                      runner golden, sem pytest"
	@echo "make lint                      ruff"
	@echo "make type                      mypy strict"
	@echo "make fmt                       ruff format (aplica)"
	@echo "make fmt-check                 ruff format --check (gate)"
	@echo "make check                     lint + fmt-check + type + test + docs (gate, ~30 s)"
	@echo "make check-serial              mesmo gate em série (investigar um erro)"
	@echo "make check-fast                lint + fmt-check + type + test-fast + smoke + docs (loop local)"
	@echo "make thir-eval                 harness de paridade do THIR eval (ADR-0159)"
	@echo "make thir-eval LEVEL=l4        recorte por nível (pending/avaliador/recusas)"
	@echo "make thir-eval-pytest          wrapper pytest do harness (xdist)"
	@echo "make thir-eval-smoke           smoke de PR: 1 caso/nível + refusal + deferred"
	@echo "make thir-eval-status          soak_days/fuzz_hours do ledger (G2 contínuo)"
	@echo "make c-coverage                imprime o ledger do compilador F4"
	@echo "make c-check                   ledger + manifesto do F4 sem compilar (~1 s; todo PR)"
	@echo "make c-abi                     regrava a tabela de ABI gerada (precisa de cc+libgc)"
	@echo "make c-harness                 diferencial do F4 por compilador (flags estritas, UBSan, O0/O2)"
	@echo "make c-measure SLICE=S5d       UMA passada do corpus por fatia; anexa ledger+manifesto"
	@echo "make c-ledger                  SÓ CI (push dev/main): remede o corpus inteiro (~11-14 min; ALLOW_C_LEDGER=1 local)"
	@echo "make c-bootstrap               bootstrap stage0 -> C0 -> stage1 -> stage2 e equivalência do F4 (S8b; lento, local)"
	@echo "make fuzz                      fuzz do THIR eval com defaults + dashboard TUI (FUZZ_ARGS)"
	@echo "make fuzz-checker              Atheris do checker por FUZZ_SECONDS (default 60)"
	@echo "make thir-eval-soak            corpus completo + entrada no ledger (S8)"
	@echo "make thir-eval-fuzz            fuzz de mutação por FUZZ_SECONDS (default 60)"
	@echo "                               FUZZ_JOBS=N paraleliza em N shards (default 1)"
	@echo "                               FUZZ_MUTATOR=ast|both liga o mutador estrutural"
	@echo "make thir-eval-fuzz-shards     fuzz em FUZZ_SHARDS processos via shell (default 8)"
	@echo "make soak-daily                roda o soak de hoje na branch soak e faz push"
	@echo "make soak-install              instala o timer systemd diário (06:17 local)"
	@echo "make thir-parity               alias histórico de thir-eval"
	@echo "make oracle                    confere o snapshot de AST/formatter/diagnósticos"
	@echo "make oracle-update             regrava tests/oracle/frontend.json"
	@echo "make check-snapshot            alias de `make oracle` (snapshot do --check)"
	@echo "make check-snapshot-update     alias de `make oracle-update`"
	@echo "make coverage                  mede cobertura Python (sem gate; não roda backend)"
	@echo "make coverage-ratchet          mede e falha abaixo dos pisos por arquivo"
	@echo "make coverage-update           sobe os pisos até a cobertura medida"
	@echo "make coverage-ratchet-backend  piso do backend Python (exige libgc)"
	@echo "make regen                     regrava todo artefato gerado (comando único)"
	@echo "make docs-sync                 regenera níveis, catálogo, stdlib, regras e índice"
	@echo "make docs-index                regenera loxia/_spec/index.json e site/public/llms.txt"
	@echo "make docs-build                build do site Starlight em site/dist"
	@echo "make docs-links                valida links internos do HTML gerado"
	@echo "make docs-dev                  dev server do site (gera o conteúdo antes)"
	@echo "make docs-version VERSION=1.0 TAG=v1.0.0  congela uma referência"
	@echo "make docs-i18n-check          valida translated_from/source"
	@echo "make stdlib-docs               regenera docs/stdlib/"
	@echo "make features                  regenera a matriz/snapshot de cobertura de features"
	@echo "make codes                     regenera o catálogo em docs/spec/erros.md"
	@echo "make checker-rules             regenera docs/tech/checker-rules.md"
	@echo "make levels                    regenera docs/spec/garantias.md (níveis do corpus)"
	@echo "make primitives                regenera runtime/kernel_gen.h da tabela"
	@echo "make representation            regenera as tabelas C/THIR de representação"
	@echo "make grammar                   regenera a grammar TextMate de editors/grammar/"
	@echo "make grammar-assets            empacota a grammar + SHA256SUMS em dist/ (release)"
	@echo "make docs-fresh                relatório de páginas desatualizadas (git)"
	@echo "make hooks                     instala o hook de pre-commit"
	@echo "make bench                     benchmarks vs bench/baseline.json"
	@echo "make bench-check               benchmark do --check vs bench/check_baseline.json"
	@echo "make bench-check-baseline      regrava o baseline do --check (intencional)"
	@echo "make bench-lsp                 benchmark end-to-end do LSP (stdio)"
	@echo "make bench-native              benchmarks do binário nativo (--emit=exe)"
	@echo "make monomorph                 mede o orçamento de monomorfização (ADR-0063)"
	@echo "make frontend-bench            mede parse+format do corpus (ADR-0129)"
	@echo "make ast-schema                regenera schema/ast-v2.json a partir das dataclasses"
	@echo "make thir-schema               regenera o schema THIR da versão corrente e o lock"
	@echo "make thir-snapshot             regrava o manifesto de hash do THIR (tests/thir)"
	@echo "make ll-snapshot               regrava o manifesto do .ll do corpus (gate da F2)"
	@echo "make baseline                  regrava o baseline de performance"

run:
	uv run main.py $(FILE)

test:
	uv run pytest -n $(TEST_JOBS)

test-serial:
	uv run pytest

test-fast:
	uv run pytest -m "not backend and not install and not thir_eval and not c_harness and not c_bootstrap" -n $(TEST_JOBS)

test-backend:
	uv run pytest -m "backend and not slow" -n $(TEST_JOBS)

test-backend-all:
	uv run pytest -m backend -n $(TEST_JOBS)

smoke-backend:
	uv run pytest -m smoke -q

thir-eval:
	LOX_REQUIRE_LLVM=$(REQUIRE_LLVM) uv run python tests/thir_eval_parity.py \
		$(if $(FILTER),--filter $(FILTER),) $(if $(LEVEL),--level $(LEVEL),)

thir-eval-pytest:
	-LOX_REQUIRE_LLVM=$(REQUIRE_LLVM) uv run python main.py run --engine=thir tests/cases/literals.lx >/dev/null
	LOX_REQUIRE_LLVM=$(REQUIRE_LLVM) uv run pytest -m thir_eval -n $(TEST_JOBS) -o addopts=""

thir-eval-smoke:
	LOX_REQUIRE_LLVM=1 uv run python tests/thir_eval_parity.py --smoke

thir-eval-status:
	uv run python tests/thir_eval_parity.py --status

# Fatia do ledger que `c-measure` anexa; uma fatia nova passa SLICE=<nome>.
# Fatia do ledger que `c-measure` anexa; sempre explícita (sem default silencioso).
SLICE ?=

c-coverage:
	uv run python tools/c_coverage.py

# Barato e obrigatório em todo PR: valida schema/monotonicidade do ledger e a
# consistência com o manifesto, sem recompilar o corpus. É o substituto local do
# `c-ledger` (que roda no CI só depois do merge, em push dev/main).
c-check:
	uv run pytest tests/test_c_coverage.py -q

c-abi:
	uv run python tools/c_abi.py --update

c-harness:
	uv run pytest -o addopts="" -m "c_harness and not c_ledger" -n $(TEST_JOBS) -q

# S8b: bootstrap comportamental do compilador F4 (stage0 pelo backend Python, C0,
# stage1 e stage2) + equivalência do corpus e dos binários contra o tree. Serial porque
# o fixture de sessão executa o bootstrap uma vez; fora de `make check`/`make test`.
# O resumo do tool é determinístico; `--measure` adiciona RSS/tempo e o pytest do alvo
# imprime sua própria duração.
c-bootstrap:
	LOX_REQUIRE_LLVM=$(REQUIRE_LLVM) uv run pytest -o addopts="" -m c_bootstrap -q

# CI-only (push dev/main): recompila e executa o corpus inteiro para validar o
# ledger/manifesto. Rodar isso localmente em todo PR duplica o `c-measure` e custa
# ~11-14 min; use `make c-check` (1 s) + `make c-harness` (diferencial) no loop local.
# `ALLOW_C_LEDGER=1` libera uma rodada de release/milestone.
c-ledger:
	@if [ "$${CI:-}" != "true" ] && [ -z "$${ALLOW_C_LEDGER:-}" ]; then \
		echo "c-ledger é CI-only (~11-14 min recompilando o corpus inteiro)."; \
		echo "local: make c-check (schema/manifesto, ~1 s) e make c-harness (diferencial)"; \
		echo "release/milestone: ALLOW_C_LEDGER=1 make c-ledger"; \
		exit 2; \
	fi
	uv run pytest -o addopts="" -m c_ledger -q

# UMA passada por fatia, no commit final de código; anexa ledger e manifesto. Não rode
# como baseline nem de novo depois de um commit só de docs/testes.
c-measure:
	@if [ -z "$(SLICE)" ]; then \
		echo "uso: make c-measure SLICE=S5d"; \
		exit 2; \
	fi
	@echo "c-measure: uma passada do corpus (~12-15 min), fatia $(SLICE); anexa ledger+manifesto"
	uv run python tools/c_measure.py --measure --slice $(SLICE)

fuzz:
	uv run python tools/fuzz.py $(FUZZ_ARGS)

fuzz-watch:
	uv run python tools/fuzz.py --watch $(FUZZ_ARGS)

fuzz-checker:
	uv run --python 3.13 --with atheris python fuzz/fuzz_checker.py \
		-max_total_time=$(FUZZ_SECONDS) -print_final_stats=1

thir-eval-soak:
	LOX_REQUIRE_LLVM=1 uv run python tests/thir_eval_parity.py \
		--ledger tests/thir_eval/soak.json --soak

soak-daily:
	$(CURDIR)/tools/soak_daily.sh

soak-install:
	mkdir -p $(HOME)/.config/systemd/user
	sed 's|@REPO@|$(CURDIR)|g' tools/systemd/lox-thir-soak.service > $(HOME)/.config/systemd/user/lox-thir-soak.service
	cp tools/systemd/lox-thir-soak.timer $(HOME)/.config/systemd/user/
	systemctl --user daemon-reload
	systemctl --user enable --now lox-thir-soak.timer

thir-eval-fuzz:
	uv run python tests/thir_eval_fuzz.py --duration $(FUZZ_SECONDS) --jobs $(FUZZ_JOBS) \
		$(if $(FUZZ_SEED),--seed $(FUZZ_SEED),) \
		$(if $(FUZZ_MUTATOR),--mutator $(FUZZ_MUTATOR),) \
		$(if $(FUZZ_TIMEOUT),--timeout $(FUZZ_TIMEOUT),) \
		$(if $(FUZZ_FILTER),--filter $(FUZZ_FILTER),) \
		$(if $(FUZZ_OUT),--out $(FUZZ_OUT),) \
		$(if $(FUZZ_LEDGER),--ledger $(FUZZ_LEDGER),)

thir-eval-fuzz-shards:
	FUZZ_SHARDS=$(FUZZ_SHARDS) FUZZ_SECONDS=$(FUZZ_SECONDS) tools/fuzz_shards.sh

thir-parity: thir-eval

oracle:
	uv run python tools/oracle_snapshot.py --check

oracle-update:
	uv run python tools/oracle_snapshot.py --update

check-snapshot:
	@$(MAKE) --no-print-directory oracle

check-snapshot-update:
	@$(MAKE) --no-print-directory oracle-update

case:
	uv run python -m tests.runner

lint:
	uv run ruff check .

type:
	uv run mypy

fmt:
	uv run ruff format .

fmt-check:
	uv run ruff format --check .

check: lint fmt-check type test docs-fresh

check-serial: lint fmt-check type test-serial docs-fresh

check-fast: lint fmt-check type test-fast smoke-backend docs-fresh

coverage:
	rm -f .coverage .coverage.*
	uv run coverage run -m pytest -m "not backend and not install and not thir_eval and not c_harness and not c_bootstrap" -n $(COVERAGE_JOBS) \
		--deselect tests/test_cli.py::test_timeout_exits_124_with_c0001 \
		--deselect tests/test_cli.py::test_timeout_json_lines_emits_c0001
	uv run coverage combine
	uv run coverage report

coverage-ratchet: coverage
	uv run coverage json -o .coverage.json
	uv run python tools/coverage_ratchet.py --check

coverage-update: coverage
	uv run coverage json -o .coverage.json
	uv run python tools/coverage_ratchet.py --update

coverage-backend:
	rm -f .coverage.backend*
	COVERAGE_FILE=.coverage.backend uv run coverage run -m pytest -m backend -n $(COVERAGE_JOBS)
	COVERAGE_FILE=.coverage.backend uv run coverage combine
	COVERAGE_FILE=.coverage.backend uv run coverage report

coverage-ratchet-backend: coverage-backend
	COVERAGE_FILE=.coverage.backend uv run coverage json -o .coverage.backend.json
	uv run python tools/coverage_ratchet.py --baseline coverage-baseline-backend.toml --report .coverage.backend.json --check

coverage-update-backend: coverage-backend
	COVERAGE_FILE=.coverage.backend uv run coverage json -o .coverage.backend.json
	uv run python tools/coverage_ratchet.py --baseline coverage-baseline-backend.toml --report .coverage.backend.json --update

# Artefatos gerados: um alvo por arquivo derivado, e `regen` encadeia todos. Sem isso,
# cada `make` de geração repetia a receita de outro alvo e a lista de comandos que o
# contribuidor precisa lembrar crescia a cada artefato novo — quem seguia CONTRIBUTING.md
# deixava a árvore vermelha. A ordem importa (o índice lê o catálogo, o catálogo lê os
# níveis), então a sequência usa sub-make: `make -j` paralelizaria pré-requisitos.
# Ficam de fora, por não serem derivação: `baseline`, `coverage-update*` e `grammar-assets`
# (empacota em dist/, que não é versionado).
levels:
	uv run python docs/_hooks/levels.py --write

docs-sync:
	@$(MAKE) --no-print-directory levels
	@$(MAKE) --no-print-directory codes
	@$(MAKE) --no-print-directory checker-rules
	@$(MAKE) --no-print-directory stdlib-docs
	@$(MAKE) --no-print-directory features
	@$(MAKE) --no-print-directory docs-index

regen:
	@uv run python -c "import llvmlite" 2>/dev/null || { \
		echo "regen: falta o extra llvm (ll-snapshot); rode 'uv sync --extra llvm'"; exit 1; }
	@$(MAKE) --no-print-directory c-abi
	@$(MAKE) --no-print-directory thir-snapshot
	@$(MAKE) --no-print-directory ll-snapshot
	@$(MAKE) --no-print-directory oracle-update
	@$(MAKE) --no-print-directory primitives
	@$(MAKE) --no-print-directory representation
	@$(MAKE) --no-print-directory grammar
	@$(MAKE) --no-print-directory ast-schema
	@$(MAKE) --no-print-directory thir-schema
	@$(MAKE) --no-print-directory docs-sync
	@echo "regen: artefatos regravados; revise o diff com git status"

features:
	uv run python tools/feature_coverage.py --write

docs-index:
	uv run python tools/docs_index.py --write

docs-build: docs-sync
	npm --prefix site run build
	uv run python tools/docs_links.py --strict

docs-dev:
	npm --prefix site run dev

docs-links:
	uv run python tools/docs_links.py --strict

docs-version:
	uv run python tools/docs_versions.py --version $(VERSION) --tag $(TAG)

docs-i18n-check:
	uv run python tools/docs_i18n.py --strict

stdlib-docs:
	uv run python docs/_hooks/stdlib.py --write

codes:
	uv run python docs/_hooks/codes.py --write

checker-rules:
	uv run python tools/checker_rules.py --write

primitives:
	uv run python runtime/gen_kernel.py --write

representation:
	uv run python runtime/gen_representation.py --write

grammar:
	uv run python editors/build_grammar.py --write

grammar-assets:
	uv run python editors/build_grammar.py --assets dist-grammar

docs-fresh:
	uv run python docs/_hooks/freshness.py --quiet || true

hooks:
	uv run pre-commit install
	uv run pre-commit install --hook-type commit-msg
	uv run pre-commit install --hook-type pre-push

bench:
	uv run python bench/run.py

bench-check:
	uv run python bench/check.py

bench-check-baseline:
	uv run python bench/check.py --update

bench-lsp:
	uv run python bench/lsp.py

bench-native:
	uv run python bench/run.py --native

frontend-bench:
	uv run python tools/frontend_bench.py

ast-schema:
	uv run python tools/ast_schema.py --write

thir-schema:
	uv run python tools/thir_schema.py --write

thir-snapshot:
	uv run python tools/thir_snapshot.py --update

ll-snapshot:
	uv run python tools/lowering_snapshot.py --update

baseline:
	uv run python bench/run.py --update
