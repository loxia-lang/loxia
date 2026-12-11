# SPDX-License-Identifier: MIT OR Apache-2.0
"""Harness pytest do compilador F4, S2-S6d (marcador `c_harness`).

Fora de `make check`/`make test` (addopts exclui `c_harness`); roda em `make c-harness`
e no job `c-surface` da matriz `cc`. Cada caso diferencial é um teste próprio para o
xdist distribuir as compilações; a medição agregada é um teste separado.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from loxia_core.native_build import compiler_binary
from tests.c_backend_harness import (
    CASES,
    CONSTRUCT_FIXTURE,
    CONSTRUCTS,
    DIFFERENTIAL,
    MANIFEST,
    Toolchain,
    _channels,
    _process_channels,
    classify,
    corpus_hash,
    emit,
    emit_debug,
    fixture_constructs,
    manifest,
    measure,
    oracle,
)
from tests.corpus_manifest import COMPILE_ERRORS, NEGATIVE
from tests.inprocess import run_cli

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "tests" / "c_backend" / "coverage.json"


def _missing_toolchain() -> str | None:
    if compiler_binary() is None:
        return "nenhum compilador C encontrado (cc, clang ou gcc)"
    return None


@pytest.fixture(scope="session")
def toolchain(tmp_path_factory: pytest.TempPathFactory) -> Toolchain:
    missing = _missing_toolchain()
    if missing is not None:
        pytest.skip(missing)
    return Toolchain(tmp_path_factory.mktemp("c-harness"))


def _id(case: Path) -> str:
    return case.relative_to(ROOT).as_posix()


@pytest.mark.c_harness
def test_primeiro_caso_do_corpus_e_identico(toolchain: Toolchain) -> None:
    case = ROOT / "tests" / "cases" / "comments.lx"

    outcome = classify(case, toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted
    assert run_cli("--engine=tree", str(case), cwd=ROOT).stdout == "1\n2\n3\n"


@pytest.mark.c_harness
def test_fixture_de_construtos_e_identica(toolchain: Toolchain) -> None:
    outcome = classify(CONSTRUCT_FIXTURE, toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted
    # Pin the S6d sub-behaviours: removing one of the new blocks would still leave the
    # 31 markers and the emitted fragments intact, so the oracle output is the guard.
    tree = run_cli("--engine=tree", str(CONSTRUCT_FIXTURE), cwd=ROOT)
    assert tree.stdout.splitlines()[-8:] == [
        "falhou",
        "true",
        "finally",
        "Division by zero not allowed",
        "re",
        "inner",
        "outer re",
        "entry",
    ]


@pytest.mark.c_harness
def test_print_de_optional_nominal_bate_com_o_tree(toolchain: Toolchain) -> None:
    """`print`/`str`/`??` de `Enum?`/`Classe?` mantêm o tipo nominal no ramo presente.

    Regressão: `optionalPlainValue` derivava o tipo presente só de `plainType`, que não
    conhece tipo nominal; `print(enum?)`/`print(instância?)` estouravam o emissor com
    R1011 num programa check-limpo (I4).
    """
    case = ROOT / "tests" / "c_backend" / "optional_nominal.lx"

    outcome = classify(case, toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


@pytest.mark.c_harness
def test_enum_aridade_avalia_argumentos_antes_do_r1005(toolchain: Toolchain) -> None:
    """A variante com aridade errada avalia os argumentos antes do R1005, como o tree."""
    case = ROOT / "tests" / "c_backend" / "enum_arity_side_effect.lx"

    outcome = classify(case, toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


@pytest.mark.c_harness
def test_recusas_declaradas_de_enum_continuam_e4001(tmp_path: Path) -> None:
    """As lacunas do S5c declaradas no ADR continuam `E4001`, nunca um valor errado."""
    sources = {
        "enum_object_as_value": "enum E { A }\nprint(E)\n",
        "variant_with_payload_as_value": ("enum E { A(Int) }\nval f = E.A\nprint(f(1))\n"),
    }
    for name, source in sources.items():
        case = tmp_path / f"{name}.lx"
        case.write_text(source, encoding="utf-8")
        built = emit(case)
        assert built.returncode == 65, (name, built.stderr)
        assert "E4001" in built.stderr, (name, built.stderr)

    # `bytes/bytes_result.lx` saiu desta lista na S6b: `is Exception` sobre o enum
    # `BytesError` mapeia para `C<900>` e o caso passou a emitir.
    for name in ("errors/any_slot_match_enum.lx",):
        built = emit(ROOT / "tests" / "cases" / name)
        assert built.returncode == 65, (name, built.stderr)
        assert "E4001" in built.stderr, (name, built.stderr)


@pytest.mark.c_harness
def test_super_resolve_default_de_interface_da_base(toolchain: Toolchain) -> None:
    """`super.m()` acha o default da interface da base e o liga ao `this` derivado.

    Regressão: o emissor só procurava método de classe na base e emitia R1004, enquanto
    o tree (`LoxClass.find_method`) cai no default da interface da base.
    """
    case = ROOT / "tests" / "c_backend" / "super_interface_default.lx"

    outcome = classify(case, toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


@pytest.mark.c_harness
def test_enum_generico_com_payload_inferido_bate_com_o_tree(toolchain: Toolchain) -> None:
    """Variante de enum genérico sem tipo concreto boxa `Any`, como o `match` espera.

    Regressão: o payload `T` é serializado como `class`; sem olhar o nome do parâmetro do
    enum, o emissor derivava `instance T` e recusava a coerção do argumento (E4001
    acidental num programa check-limpo).
    """
    case = ROOT / "tests" / "c_backend" / "generic_enum_payload.lx"

    outcome = classify(case, toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


@pytest.mark.c_harness
def test_classes_genericas_aninhadas_batem_com_o_tree(toolchain: Toolchain) -> None:
    """Instância genérica aninhada/recursiva, `Range`/`Any`, itab e `init` com default.

    Cobre o layout por instância (struct/descritor/ctor/vtable/`init` próprios), a
    descoberta aninhada (`Box[Box[Int]]`, `Pair[Box[Int], String]`), a autorreferência
    (`No[T]` com `No[T]?`), a interface implementada por uma classe genérica (itab por
    instância), o default do `init` preenchido no call site da instância, a herança de uma
    base não-genérica (prefixo de campos/vtable/`super.init`/`super.m`/`is Base`), `Box[Nil]`
    e uma instância genérica como payload de enum (`MaybeF4[Box[Int]]`).
    """
    case = ROOT / "tests" / "c_backend" / "generic_class_nested.lx"

    outcome = classify(case, toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


@pytest.mark.c_harness
def test_identidade_de_classe_local_reexecutada(toolchain: Toolchain) -> None:
    """Duas execuções do mesmo `class` local são descritores distintos (`is`/`as`)."""
    for name in (
        "local_class_reexec_is.lx",
        "local_class_reexec_as.lx",
        "local_class_reexec_composite.lx",
    ):
        case = ROOT / "tests" / "c_backend" / name
        outcome = classify(case, toolchain)
        assert outcome.status == "identical", f"{name}: {outcome.detail}"


@pytest.mark.c_harness
def test_descritor_herdado_soma_campos_da_base() -> None:
    built = emit(ROOT / "tests" / "cases" / "fields_inheritance.lx")

    assert built.returncode == 0, built.stderr
    assert "->field_count = INT64_C(2);" in built.stdout


@pytest.mark.c_harness
def test_recusas_de_classe_local_declaradas(tmp_path: Path) -> None:
    sources = {
        "local_inheritance": "class A {}\nfn f() -> Nil { class B(A) {} }\nf()\n",
        "local_shadow_members": (
            "class A {}\nfn f() -> Nil { class A { fn m() -> Nil {} } }\nf()\n"
        ),
        "local_composite_type_test": (
            "class A {}\nfn f() -> Nil {\n"
            "  var prev: Any = nil\n"
            "  for i in 0..2 {\n"
            "    class L {}\n"
            "    if prev != nil { print(prev is List[L]) }\n"
            "    prev = L()\n"
            "  }\n"
            "}\nf()\n"
        ),
    }
    for name, source in sources.items():
        case = tmp_path / f"{name}.lx"
        case.write_text(source, encoding="utf-8")
        built = emit(case)
        assert built.returncode == 65, (name, built.stderr)
        assert "E4001" in built.stderr, (name, built.stderr)


@pytest.mark.c_harness
def test_recusas_declaradas_de_interface_continuam_e4001(tmp_path: Path) -> None:
    """As lacunas da S5d/S5e declaradas no ADR continuam `E4001` no site documentado.

    A S5e removeu a recusa da classe genérica que `implements` e a S5g a união de
    instâncias retornando interface; ambas emitem. O que continua bloqueado é o `for-in`
    sobre iterável de usuário e a classe genérica local; os casos do corpus precisam
    falhar no site declarado, não em qualquer `E4001` posterior.
    """
    source = (
        "interface I { fn m() -> Int }\n"
        "class G[T] implements I {\n"
        "  fn m() -> Int { return 1 }\n"
        "}\n"
        "val g: G[Int] = G()\n"
        "print(g.m())\n"
    )
    case = tmp_path / "generic_class_implements.lx"
    case.write_text(source, encoding="utf-8")
    built = emit(case)
    assert built.returncode == 0, built.stderr

    # `user_iterator.lx` para no `for-in` sobre iterável de usuário;
    # `local_generic_class.lx` na classe genérica local (a referência também recusa).
    # S6c desbloqueou `try`/`raise`/`finally`: `entry_main_try`, `super_exception_init`
    # e `exception_string/site` passam a emitir, então não entram mais no mapa.
    expected = {
        "user_iterator.lx": ":34:1: error[E4001]",
        "local_generic_class.lx": ":4:3: error[E4001]",
    }
    for name, site in expected.items():
        blocked = emit(ROOT / "tests" / "cases" / name)
        assert blocked.returncode == 65, (name, blocked.stderr)
        assert site in blocked.stderr, (name, blocked.stderr)

    # A união de instâncias retornando interface deixou de ser lacuna: o condicional
    # com `Quadrado | Outro` emite e a coerção para a interface é o mesmo ponteiro.
    union = tmp_path / "interface_conditional.lx"
    union.write_text(
        "interface Forma { fn m() -> Int }\n"
        "class A implements Forma { fn m() -> Int { return 1 } }\n"
        "class B implements Forma { fn m() -> Int { return 2 } }\n"
        "fn f(p: Bool) -> Forma { return A() if p else B() }\n"
        "print(f(true).m())\n",
        encoding="utf-8",
    )
    assert emit(union).returncode == 0

    # Lacuna declarada, com site: `for-in` sobre iterável de usuário.
    gaps = {
        "user_iterable_for": (
            "class It { fn iter() -> It { return this } fn next() -> Int? { return nil } }\n"
            "for x in It() { print(x) }\n",
            ":2:1: error[E4001]",
        ),
    }
    for name, (source, site) in gaps.items():
        gap = tmp_path / f"{name}.lx"
        gap.write_text(source, encoding="utf-8")
        built = emit(gap)
        assert built.returncode == 65, (name, built.stderr)
        assert site in built.stderr, (name, built.stderr)


@pytest.mark.c_harness
def test_registro_de_construtos_bate_com_o_fixture() -> None:
    markers = fixture_constructs()

    assert len(markers) == len(set(markers)) == 31
    assert set(markers) == set(CONSTRUCTS)


@pytest.mark.c_harness
def test_construtos_do_fixture_sao_exercitados(toolchain: Toolchain) -> None:
    """Cada marcador precisa estar no C emitido como uma operação real (amostra)."""
    result = emit(CONSTRUCT_FIXTURE)
    assert result.returncode == 0, result.stderr
    for fragment in (
        "lox_str_concat",
        "lox_float_div",
        "lox_shift",
        "lox_str_len",
        "lox_bytes_from_text",
        "(LoxOptInt)",
        "lox_print_any",
        "lox_list_new",
        "lox_list_get",
        "lox_map_get_checked",
        "lox_bytes_to_hex",
        "lox_list_version",
        "lox_type_matches_str",
        "lox_alloc_closure",
        "lox_alloc_env",
        "lox_alloc_cell",
        "lox_stack_enter",
        "lox_stack_leave",
        "lox_fn_sig_cached",
        "lox_function_is_nil",
        "lox_print_function",
        "lox_call_line",
        "lox_enum_new",
        "lox_enum_set",
        "lox_enum_variant_index",
        "lox_enum_payload",
        "lox_print_enum",
        "lox_enum_equal",
        "lox_interface_method",
        "interface_count",
        "J<",
        "LoxInst",
        "gdesc",
        "_setjmp",
        "lox_try_push",
        "lox_try_pop",
        "lox_handler_push",
        "lox_handler_pop",
        "lox_exception_matches",
        "lox_throw",
        "gEntry",
    ):
        assert fragment in result.stdout, fragment


@pytest.mark.c_harness
@pytest.mark.parametrize("case", DIFFERENTIAL, ids=[_id(case) for case in DIFFERENTIAL])
def test_diferencial_do_corpus(case: Path, toolchain: Toolchain) -> None:
    outcome = classify(case, toolchain)

    assert outcome.status != "divergence", outcome.detail
    # Monotonicidade sem esperar o `make c-ledger`: um caso que o manifesto registra como
    # emitido não pode regredir para recusa.
    if _id(case) in _manifest_cases():
        assert outcome.emitted, "case regressed from emitted to refusal"


@pytest.mark.c_harness
@pytest.mark.parametrize(
    "case",
    sorted(ROOT / name for name in (*COMPILE_ERRORS, *NEGATIVE)),
    ids=lambda case: _id(case),
)
def test_casos_de_front_end_nao_divergem(case: Path, toolchain: Toolchain) -> None:
    outcome = classify(case, toolchain)

    assert outcome.status != "divergence", outcome.detail


@pytest.mark.c_harness
def test_erro_lowerable_recusado_pelo_emissor_conta_como_front_end(
    toolchain: Toolchain,
) -> None:
    """`E4001` num caso de `errors/` é a entrada inválida, não lacuna declarada (#485).

    O `build` é gradual (ADR-0031): `print(naoexiste)` chega ao emissor com o nó
    `<error>` e o emissor recusa com `E4001`. Contar isso como recusa declarada inflava
    o ledger; o caso existe para o fail do front end e continua sendo front-end. Um
    `E4001` num programa check-limpo segue recusa (ou divergência, se o tree rejeitar).
    """
    outcome = classify(ROOT / "tests" / "cases" / "errors" / "undefined_variable.lx", toolchain)

    assert outcome.status == "front_end", outcome.detail


@pytest.mark.c_harness
def test_erro_lowerable_emitido_pelo_emissor_continua_cobertura(toolchain: Toolchain) -> None:
    """O espelho do #485: aridade `lowerable` é emitida e continua contando cobertura."""
    outcome = classify(ROOT / "tests" / "cases" / "errors" / "range_arity.lx", toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


@pytest.mark.c_harness
def test_kernel_strings_errors_emite_e_bate_com_o_tree(toolchain: Toolchain) -> None:
    """S7a: o caso novo não está no manifesto (a medição é da S7e), então o `emitted`
    precisa ser pinado aqui; sem o `substr`/`join`/`fromCodePoint` ele vira recusa."""
    outcome = classify(ROOT / "tests" / "cases" / "kernel_strings_errors.lx", toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


@pytest.mark.c_harness
def test_container_method_values_e_identico(toolchain: Toolchain) -> None:
    """#498: o caso está PENDING para o `run` congelado, mas o C emite e bate."""
    outcome = classify(ROOT / "tests" / "cases" / "container_method_values.lx", toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


@pytest.mark.c_harness
def test_native_module_value_e_identico(toolchain: Toolchain) -> None:
    """S7c: o caso está PENDING para o `run` congelado, mas o C tem de emitir e bater."""
    outcome = classify(ROOT / "tests" / "cases" / "native_module_value.lx", toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


@pytest.mark.c_harness
def test_arity_de_builtin_avalia_argumentos_antes_do_r1005(
    tmp_path: Path, toolchain: Toolchain
) -> None:
    """O `build` é gradual (ADR-0031): a aridade `lowerable` chega ao emissor. O tree
    avalia o argumento antes do panic; o C tem de fazer o mesmo (aqui, R1002)."""
    case = tmp_path / "builtin_arity.lx"
    case.write_text("print(substr(1/0, 0))\n", encoding="utf-8")

    built = emit(case)
    assert built.returncode == 0, built.stderr
    want = oracle(case)
    got = toolchain.run(toolchain.build(built.stdout, "-O0"))

    assert _process_channels(got) == _channels(want), (got, want)


@pytest.mark.c_harness
def test_bytes_method_value_to_text_e_identico(toolchain: Toolchain) -> None:
    """`toText` devolve String, não Bytes; o payload do `Result.Ok` tem de ter tag 4.
    O caso está PENDING (o `run` congela o backend Python), então o C é classificado
    manualmente."""
    outcome = classify(ROOT / "tests" / "cases" / "bytes" / "bytes_method_value.lx", toolchain)

    assert outcome.status == "identical", outcome.detail
    assert outcome.emitted


_DIGESTS: dict[str, str] | None = None
_MANIFEST_CASES: set[str] | None = None


def _manifest_cases() -> set[str]:
    """Casos que o manifesto registra como emitidos: a cobertura não pode encolher."""
    global _MANIFEST_CASES
    if _MANIFEST_CASES is None:
        payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
        _MANIFEST_CASES = set(payload["cases"])
    return _MANIFEST_CASES


@pytest.mark.c_harness
def test_debug_de_overflow_bate_com_o_tree(toolchain: Toolchain) -> None:
    """`--debug` troca o wrap por `lox_int_*_checked`; o R1014 e o site são do tree."""
    case = ROOT / "tests" / "cases" / "number_edges.lx"
    built = emit_debug(case)
    assert built.returncode == 0, built.stderr

    binary = toolchain.build(built.stdout, "-O0")
    got = toolchain.run(binary)
    want = run_cli("--engine=tree", "--debug", str(case), cwd=ROOT)

    assert (got.stdout, got.stderr, got.returncode) == (want.stdout, want.stderr, want.returncode)


@pytest.mark.c_harness
@pytest.mark.c_ledger
@pytest.mark.timeout(900)
def test_medicao_nao_tem_divergencias() -> None:
    global _DIGESTS
    _DIGESTS = {}
    measurement = measure(digests=_DIGESTS)

    assert measurement.divergences == 0, "\n".join(measurement.findings[:10])
    assert measurement.identical + measurement.refusals == measurement.total
    assert measurement.emitted > 0
    assert measurement.constructs == 31
    assert measurement.corpus_hash == corpus_hash()
    # A stale ledger must fail the remeasurement, not just a divergence: the numbers
    # the slice publishes are the ones this pass derives.
    latest = json.loads(LEDGER.read_text(encoding="utf-8"))["entries"][-1]
    fresh = measurement.ledger_entry(
        date=latest["date"],
        commit=latest["commit"],
        slice_name=latest["slice"],
        notes=latest["notes"],
    )
    for field in (
        "cases_total",
        "cases_identical",
        "cases_emitted",
        "front_end",
        "refusals",
        "divergences",
        "constructs",
        "constructs_total",
        "corpus_hash",
    ):
        assert fresh[field] == latest[field], field


@pytest.mark.c_harness
@pytest.mark.c_ledger
@pytest.mark.timeout(600)
def test_manifesto_de_digest_esta_atualizado() -> None:
    # `test_medicao` guarda os digests da mesma passada; se este teste rodar sozinho
    # (ou em outro worker do xdist), cai no `manifest()` completo.
    expected = _DIGESTS if _DIGESTS is not None else manifest()
    assert MANIFEST.exists(), "rode `make c-measure` para gerar o manifesto"
    payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["cases"] == expected
    latest = json.loads(LEDGER.read_text(encoding="utf-8"))["entries"][-1]
    assert len(expected) == latest["cases_emitted"]
    assert "tests/cases/global_redeclare_any.lx" in expected
    assert "tests/cases/global_redeclare_retype.lx" in expected


@pytest.mark.c_harness
def test_ledger_tem_a_ultima_fatia_medida() -> None:
    ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
    entries = ledger["entries"]
    latest = entries[-1]

    assert latest["slice"] == "S7-followups"
    assert latest["measured"] is True
    assert latest["divergences"] == 0
    assert latest["constructs"] == 31
    assert "S7-followups" in latest["notes"]
    assert 0 < latest["cases_emitted"] <= latest["cases_identical"]
    assert latest["cases_identical"] + latest["refusals"] == latest["cases_total"]


@pytest.mark.c_harness
def test_emissao_e_deterministica_e_nao_vaza_caminho() -> None:
    for name in ("strings.lx", "class_fields.lx"):
        case = ROOT / "tests" / "cases" / name

        first = emit(case)
        second = emit(case)

        assert first.returncode == second.returncode == 0
        assert first.stdout == second.stdout
        assert "lox-c-backend-" not in first.stdout
        assert str(ROOT) not in first.stdout


@pytest.mark.c_harness
def test_recusa_nao_escreve_c(tmp_path: Path) -> None:
    # Lacuna estável fora do subset: membro de módulo nativo como valor (S7c). Uma
    # recusa não escreve C nem cai em herança/local de classe (S5b).
    program = tmp_path / "prog.lx"
    program.write_text("val f = Bytes.fromText\n", encoding="utf-8")
    result = emit(program)

    assert result.returncode == 65
    assert result.stdout == ""
    assert "prog.lx:1:9: error[E4001]" in result.stderr


@pytest.mark.c_harness
def test_casos_do_corpus_estao_classificados() -> None:
    names = {_id(case) for case in CASES}
    assert set(COMPILE_ERRORS) | set(NEGATIVE) | {_id(case) for case in DIFFERENTIAL} <= names
