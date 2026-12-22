# SPDX-License-Identifier: MIT OR Apache-2.0
"""Medição do compilador F4 (ADR-0171 §8): anexa a entrada da fatia ao ledger.

Este tool **mede**, não regenera: a entrada é a evidência de uma corrida (commit, hash do
corpus, contagens) e a monotonicidade impede que uma fatia derrube cobertura. Por isso a
flag é `--measure`, não `--update`: `make regen` não pode reescrever o ledger.

O harness (`tests/c_backend_harness.py`) roda o corpus inteiro; este tool só classifica,
valida o schema e grava. O manifesto de digest do `.c` é escrito na mesma corrida.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

from tests.c_backend_harness import MANIFEST, Measurement, measure
from tools import c_coverage

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "tests" / "c_backend" / "coverage.json"


def git_commit() -> str:
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def notes(measurement: Measurement, slice_name: str) -> str:
    if slice_name == "S9-462":
        return (
            "S9-462 medido: `for-in` de iterável de usuário no emissor C (#462). "
            "`emitForInstance` chama `iter()` pelo tipo estático (classe, interface, "
            "default ou instância genérica já resolvida), repete `next() -> T?` na "
            "condição, encerra no `nil` sem panic e desembala o payload opcional "
            "preservando o tipo presente (`optionalPlainValue`); o binding ganha slot ou "
            "célula nova por iteração, `break`/`continue` usam os labels do laço com a "
            "mesma profundidade de cleanup dos outros `for-in`, e o call site de "
            "`iter()`/`next()` é o token do binding, como o tree. O lowering Python de "
            "referência recebeu a pilha de laço que faltava em `_for_instance` "
            "(correção de regressão: `break`/`continue` em iterador de usuário não "
            "rebaixavam). `user_iterator.lx` e `std_iter.lx` saem de "
            "`DECLARED_REFUSALS` e emitem idênticos ao tree nos três canais (C do "
            "stage1/stage2, `-O0`/`-O2`/UBSan). "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador. "
            "Sem THIR v2, ABI, sintaxe ou regra de tipo nova no backend."
        )
    if slice_name == "S9-634":
        return (
            "S9-634 medido: slots locais `Any` com atribuição definitiva (#634). O emissor "
            "C deixa de marcar `uninitializedAny` no `var x: T` sem inicializador, como o "
            "lowering de referência depois de #512: o checker prova a atribuição "
            "definitiva (`E3029`) em todos os escopos e a leitura tipada desembala o slot "
            "`Any` sem `E4001`. A marca defensiva só escala em cópia/atribuição de um "
            "valor que já a carregue, nunca limpa (um clear léxico seria unsound, #412), e "
            "`T?`/`Any` sem inicializador continuam lendo `nil` dinamicamente. "
            "`local_any_slot_assigned_typed_use.lx` e "
            "`definite_assignment_block_interface.lx` saem de `DECLARED_REFUSALS` e emitem "
            "idênticos ao tree nos três canais (C do stage1/stage2, `-O0`/`-O2`/UBSan). "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador. "
            "Sem THIR v2, ABI, sintaxe ou regra de tipo nova no backend."
        )
    if slice_name == "S9-635":
        return (
            "S9-635 medido: `-> Never` raise-only no emissor C (#635/#513). `cTypeOf` "
            "mapeia `Never` para `neverType()` (tipo C `void`, kind `never`); "
            "`emitClosureCall` termina o bloco num retorno `Never` — sem valor de retorno "
            "nem fluxo posterior —, `emitVarStmt` pula a escrita do slot e emite uma "
            "referência `(void)` para -Wunused (o `uses` do corpo cobre só locais; um "
            "global sem leitura cairia em `-Werror=unused-variable`), e `coerce` é um "
            "no-op defensivo para `Never`. O call site do `raise` é preservado (R1010 no "
            "sítio do `raise`, trace `at boom`). `never_raise.lx` sai de "
            "`DECLARED_REFUSALS` e emite idêntico ao tree nos três canais (C do "
            "stage1/stage2, `-O0`/`-O2`/UBSan); segue `PENDING` porque o backend Python "
            "congelado de `run` ainda recusa o tipo. Sem THIR v2, ABI, sintaxe ou regra "
            "de tipo nova no backend. "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, "
            f"{measurement.divergences} divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador."
        )
    if slice_name == "FIX597":
        return (
            "FIX597 medido: converge do #597. O caso novo "
            "`tests/cases/fn_class_object_return.lx` (LEVELS l6) cobre `is`/`as fn` com "
            "retorno ClassObjectTy; o emissor C emite `O<id>` e backend/runtime usam a "
            "representação de ponteiro (5) nos três motores. cases_emitted é o que o "
            "compilador emitiu e rodou idêntico ao oráculo; o manifesto de digest cobre "
            "todos os emitidos (inclusive PENDING aceitos) e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador. "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, "
            f"{measurement.divergences} divergências."
        )
    if slice_name == "S7-485":
        return (
            "S7-485 medido: correção da contagem de recusas (#485), antes das features "
            "da S7. Os 9 casos de `tests/cases/errors/` que o check estrito rejeita e que "
            "o `build` gradual (ADR-0031) manda ao emissor — onde o nó `<error>` vira "
            "`E4001` — passam a ser classificados como `front_end`, não como recusa "
            "declarada. O `E4001` continua sendo a falha do caminho C para a entrada "
            "inválida; a tabela de bloqueados não ganha linha porque não é lacuna de "
            "construto. Os 2 casos de aridade `lowerable` (`list_push_arity`, "
            "`range_arity`) continuam emitidos e idênticos; `cases_emitted` não muda. "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            f"cases_identical inclui os {measurement.front_end} casos que o front end "
            "estrito rejeita (antes: 104 front-end + 9 recusas). O manifesto de digest "
            "continua cobrindo todos os emitidos. S7a-S7e (host/std, campos chamáveis, "
            "módulos nativos como valor, regex e contratos de runtime/GC) vêm depois."
        )
    if slice_name == "S6":
        return (
            "S6 medido: fechamento da S6 (#463) no fixture e na evidência, sem código "
            "novo de emissor. Os construtos `exceptions` (try/except/finally, `raise`, "
            "classe `Exception` do usuário, `is Exception`, panic capturado e `raise;` "
            "aninhado) e `entry` (`fn main() -> Result[Int, String]` retornando `Ok`, que "
            "roda depois das statements de topo e sai 0) entram em "
            "`tests/c_backend/constructs.lx`, que passa de 29 para 31 marcadores e "
            "continua idêntico ao tree nos três canais. A lacuna canônica dos testes de "
            "recusa vira o módulo nativo como valor (`val d = digest`, E4001 em 1:9), "
            "com site preservado; `native_module_value.lx` segue `PENDING` com dono S7. "
            "Nenhum caso do corpus mudou: o `corpus_hash` não muda. "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador. "
            "`native_edges.lx` continua bloqueado no host/std (S7); `user_iterator`/"
            "`local_generic_class` seguem declarados."
        )
    if slice_name == "S6c":
        return (
            "S6c medido: `try`/`raise`/`finally` no emissor C, com o runtime de "
            "unwinding que já era ABI (`LoxTryFrame`/`setjmp`/`longjmp`). `emitTry` "
            "empilha o frame, `_setjmp` no buffer com o retorno direto no `if` (nunca "
            "num local), popa antes do dispatch/finally e reemite a exceção; cada "
            "`except` casa por `lox_exception_matches(exception, descritor, type_name)`, "
            "empilha `lox_handler_push` e materializa `RuntimeError` (`ctor901` + "
            "`lox_exception_site_at`) quando o panic não tem instância; `raise` grava o "
            "`site` na instância e chama `lox_throw`, e `raise;` usa `lox_handler_stack`/"
            "`lox_raise_value` com o handler corrente (corpo aninhado zera/restaura). "
            "Todo exit (`return`/`break`/`continue`) desenrola a pilha de `Cleanup` e "
            "emite os `finally` inline uma vez; `return` no finally vence o pendente; "
            "`volatile` em todo `CDecl`/parâmetro de função que contém `try`/`raise` "
            "atravessa o `longjmp`. Panics `R1000-R1016` (divisão, `as`, índice, "
            "`R1015`) ficam capturáveis sem mudança no runtime; `main -> Result` com "
            "`try` emite e um `Err` continua `R1016`. "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador. "
            "`native_edges.lx` continua bloqueado, agora em `io.readUtf8`/`time.sleep`/"
            "`os.exit` (S7); `user_iterator`/`local_generic_class` seguem declarados."
        )
    if slice_name == "S6b":
        return (
            "S6b medido: classes sintéticas `Exception` (id 900) e `RuntimeError` (id 901) "
            "no emissor C, com o layout que o runtime já fixa (`runtime/strings.c` lê o id "
            "900, o `bitmap` bit 0 e a palavra 2 para `message`): os campos `message` "
            '(sem inicializador) e `site` (inicializador `""`), `klass`/`bitmap`, '
            "descritores registrados em `lox_register_class` (base→derivada), slots "
            "globais de classe e ctors sintéticos de 1 `String` sem `lox_stack_enter`. "
            "`Exception`/`RuntimeError` chegam como `TVar` `BUILTIN` (`decl: null`) e são "
            "mapeadas para o slot e para `C<900>`/`C<901>`; `class E(Exception)` herda o "
            "prefixo e `super.init` numa base sintética segue `R1004` no site, como o "
            "tree. `bytes_result.lx` (`error is Exception` sobre o enum `BytesError`) "
            "passa a emitir idêntico ao tree nos três canais e sai da lista de recusas "
            "declaradas; `exception_*`/`try_*`/`stack_*`/`super_exception_init`/"
            "`entry_main_try` seguem `E4001` no `try` (S6c). "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador. "
            "`try`/`raise`/`finally` continuam S6c."
        )
    if slice_name == "S6a":
        return (
            "S6a medido: entry `main -> Result` no emissor C (`root.entry`). O `main` de "
            "topo é chamado depois de todas as statements, pela closure original capturada "
            "na declaração (o `main` C é outro símbolo; `main = outro` não muda o entry) e "
            "com o `fn.ret_ty` publicado pelo THIR — sem re-inferência (I4). `Ok` retorna "
            "0; `Err` delega a `lox_unhandled_result` "
            "(`error[R1016]: msg`, exit 70), byte a byte igual ao tree. `main -> Nil` "
            "continua função comum e módulo/REPL não têm entry. "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador. "
            "`entry_main_try` segue `E4001` no `try` (S6c); classes sintéticas e "
            "`try`/`raise` são S6b/S6c."
        )
    if slice_name == "S5g":
        return (
            "S5g medido: união de instâncias no emissor C (primeira metade da #462). "
            "`UnionTy` cujos membros não-nil são todos `instance`/`interface` vira o "
            'ponteiro de instância dinâmico `instanceType("")` '
            "(`void *`); "
            "com `nil` na união o zero é `NULL` (`optionalType`), e a coerção "
            "instância/interface→ponteiro dinâmico é o mesmo ponteiro, sem box. O dispatch "
            "de método só volta a existir depois da coerção para uma interface (tipo "
            "apagado), então `A() if p else B()` retornando interface emite; uniões mistas "
            "(nominal+escalar/container), uniões de objetos de classe e dispatch direto "
            "no ponteiro continuam `E4001`; `is`/`as` para classe/interface concreta usam "
            "o matcher do runtime (`as (A | B)` é E3013 do checker). `interfaces.lx` (144:10) passa a emitir "
            "idêntico ao tree nos três canais e sai da tabela de bloqueados; `user_iterator.lx` "
            "(34:1) segue `E4001` (segunda metade da #462, `for-in` de iterável de usuário). "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador."
        )
    if slice_name == "S5f":
        return (
            "S5f medido: família #388 no emissor C. `var x: Int` sem inicializador vira "
            "um slot `Any` com a flag `uninitializedAny`, fiel ao `uninitialized_any` do "
            "lowering Python: `print`/`==`/truthiness/interpolação/`match` literal e "
            "atribuição seguem dinâmicos, enquanto a leitura em posição tipada continua "
            "`E4001` declarada (`global_redeclare_typed_use` e `errors/any_slot_*`), sem "
            "reabrir a decisão conservadora da #403/#413. A redeclaração global reusa o "
            "mesmo `CGlobal` (o interpretador tem binding único): função, lambda e método "
            "já emitidos leem o valor novo, e slot novo só existe onde o escopo cria "
            "outro binding. `var g: Int; var g: Int` reseta o slot `Any` para nil; "
            "`var x = 1; var x = 2` reusa o slot `Int`; trocar a representação de um global "
            "já tocado por código emitido continua `E4001`, mas sem toque o slot novo é "
            "seguro e `global_redeclare_retype` segue emitindo; `match` de variante sobre "
            "o nil do slot `Any` (`any_slot_match_enum`) continua `E4001` declarado. O caso novo "
            "`global_redeclare_visible` policia a visibilidade da redeclaração por "
            "função/lambda/método emitidos antes dela (a divergência latente da issue). "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador."
        )
    if slice_name == "S5e":
        return (
            "S5e medido: classes genéricas monomorfizadas por instância. "
            "`TModule.instances` é a fonte (mais o `TCall.class_instance`/`storage_ty` já "
            "substituído, nunca re-inferência — I4); cada `(Classe, tipos)` ganha uma "
            "chave lógica determinística (`Classe$tipo$tipo`, sem `$` nos textos de tipo) "
            "e um id determinístico, e os símbolos C usam o id (`LoxInst<id>`, `ctor<id>`, "
            "`m<id>_...`, getter `gdesc<id>`), então não existe colisão de sanitização. O "
            "layout é por instância: campos/métodos/`init`/vtable/ctor montados com a "
            "substituição dos parâmetros de tipo ativa, e `Box[Int]`/`Box[String]` não "
            "compartilham struct. A declaração `TClassDecl` genérica é no-op (como "
            "enum/interface) e o descritor é construído por um getter idempotente "
            "(`gdesc<id>`, global `gcls<id>`) na primeira construção, independente da "
            "ordem de execução do `main`; a worklist drena até estabilizar (um método que "
            "instancia outra classe genérica registra a nova chave). `Box[Box[Int]]`, "
            "`Pair[Box[Int], String]`, `No[T]` autorreferente, `Range`/`Any` como "
            "argumento e `class G[T] implements I` (itab por instância) passam a emitir. "
            "Orçamento do ADR-0063 (256 instâncias, profundidade 8, chave <= 1024 bytes) "
            "com `E4001` no site do template; classe genérica local, `init`/método "
            "genérico, tipo ainda variável no ponto de construção e a classe genérica "
            "como valor (`val c = Box`) continuam `E4001` declarados. "
            "`local_generic_class.lx` segue `PENDING` (4:3); `interfaces.lx` passa da "
            "classe genérica (63:1) e para no condicional de união de classes retornando "
            "interface (144:10), que não é S5e; `user_iterator.lx` continua no `for-in` "
            "de usuário (34:1). A auditoria do converge corrigiu formas check-limpas: uma "
            "classe genérica herdando de uma base **não-genérica** (`class Box[T](Base)`) "
            "passou a incluir o prefixo/vtable/`super`/itab da base no emissor C e no "
            "lowering Python (#457; antes a base era descartada e o programa divergia em "
            "runtime); o payload de enum com classe genérica (`enumPayloadType` agora "
            "aplica `aliasGenericClassType`) deixou de recusar `match` em "
            "`Maybe[Box[Int]]`/`Result[Box[Int], _]`; e `coerce` aceita `void -> Nil` no "
            "resultado descartado de um `match` com braço `print(...)` (#456). Os dois "
            "casos novos (`match_statement_void`, `generic_class_inherit`) entram no "
            "corpus (438). Sem marcador novo: 29/31. "
            "cases_emitted é o que o compilador emitiu e rodou idêntico ao oráculo; o "
            "manifesto de digest cobre todos os emitidos (inclusive PENDING aceitos) e "
            f"cases_identical inclui os {measurement.front_end} casos de front-end que "
            f"falham antes do compilador. S5e adicionou generic_class, any_field_layout, "
            "match_statement_void e generic_class_inherit à cobertura (dois casos novos no "
            "corpus)."
        )
    if slice_name == "S5d":
        return (
            "S5d medido: interfaces no emissor C. Ids 1-based na ordem de fonte, nomes de "
            'método na ordem da interface e `nominalIds["J:Nome"]` alimentando o texto '
            "`J<id>` de `is`/`as`/`fn`; a anotação nominal que chega como `class` no THIR "
            "é reescrita para `interface` (mesmo `aliasEnumType` da S5c). `TInterfaceDecl` "
            "é no-op em runtime (interface não é valor) e os defaults (métodos com corpo, "
            "inclusive o `fn m() {}` vazio) viram uma closure por método numa global C, "
            "emitida antes das statements de topo com `this: InterfaceTy(I)`: um default "
            "que chama um método abstrato despacha por `lox_interface_method` na "
            "implementação concreta, nunca por chamada estática. Cada classe que "
            "`implements` (inclusive local e derivada) monta um itab por interface efetiva "
            "(próprias primeiro + herdadas sem duplicata) na ordem dos métodos: método da "
            "classe vence pelo slot da vtable, senão a closure default; o descritor grava "
            "`interface_count`/`interfaces` no lugar do 0/NULL da S5c. A interface é tipo "
            "apagado (o mesmo ponteiro da instância, sem wrapper) e o dispatch por tipo "
            "estático de interface (e o fallback de um default visível pelo tipo da "
            "classe) chama a closure com o `this` da instância; `obj.m` como valor é o "
            "bound method de interface (`lox_interface_method` + thunk). `interfaces` "
            "passa a ser o 29º construto. `interfaces.lx` segue E4001 por "
            "`class Generica[T] implements ...` (S5e) e por um condicional de tipo união "
            "de classes retornando interface (`A() if p else B()`, união sem representação "
            "no emissor); `user_iterator.lx` por `for-in` sobre iterável de usuário e pelas "
            "classes genéricas `BoxIter[T]`/`Box[T]` (S5e); `RangeIter implements IntIter` "
            "já é S5d, mas o primeiro refusal é o `for-in`. "
            "cases_emitted é o que o compilador emitiu e rodou idêntico ao oráculo; "
            "o manifesto de digest cobre todos os emitidos (inclusive PENDING aceitos) e "
            f"cases_identical inclui os {measurement.front_end} casos de front-end que "
            "falham antes do compilador."
        )
    if slice_name == "S5c":
        return (
            "S5c medido: enums de usuário e os embutidos `Result` (id 0) e `BytesError` "
            "(id -1) em `LoxEnumValue`. `TEnumDecl` é no-op em runtime (o enum object não "
            "tem valor; `Enum.Variante` é resolvido pelo nome) e `TEnumDecl` de usuário "
            "ganha id 1.. na ordem de fonte (genérico também: o runtime apaga os "
            "argumentos de tipo). Construção `Enum.Variante(args)` avalia os argumentos "
            "da esquerda para a direita, coage/boxa pelo payload resolvido do uso "
            "(`Result[Int, String]` => `Int`), aridade exata com R1005 no parêntese, "
            "`lox_enum_new`/`lox_enum_set`; variante sem payload constrói `count = 0` e "
            "variante com payload como valor é E4001 (a mesma recusa do lowering Python). "
            "`TMatch` de variante avalia o scrutinee uma vez, boxa, compara id do enum + "
            "nome da variante (estrito por tag, sem promoção) e liga os bindings do "
            "payload (célula quando capturados, `Nil` sem representação, `Any` para "
            "payload sem tipo concreto); arms não escolhidos não avaliam e o resultado "
            "vai a um temp com `goto` join. `print`/`str`/interpolação/igualdade usam o "
            "runtime; `is`/`as` `E<id>` no texto de tipo, com `R1011` no site do `as`; a "
            "anotação `Enum` publicada como `class` no THIR é reescrita para `enum` na "
            "representação. `enums` passa a ser o 28º construto. `bytes_result` continua "
            "E4001 por `is Exception` (exceções embutidas são S6) e "
            "`any_slot_match_enum` por `var e: E` sem inicializador (#388, S5f); "
            "interfaces (S5d), classes genéricas (S5e), `try`/entry `Result` (S6) e "
            "host/std (S7) seguem declarados. cases_emitted é o que o compilador emitiu e "
            "rodou idêntico ao oráculo; o manifesto de digest cobre todos os emitidos "
            "(inclusive PENDING aceitos) e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador."
        )
    if slice_name == "S5b":
        return (
            "S5b medido: herança com prefixo base→derivada no struct C (o offset de um "
            "campo da base é o mesmo na derivada), descritor com ponteiro `super`, vtable "
            "copiada da base e override no mesmo índice (métodos novos anexados), "
            "`field_count`/bitmap somando base+derivada e `init` efetivo (próprio ou "
            "herdado) no ctor. `super.m()`/`super.init()` chamam a implementação da base "
            "direto, com o `this` corrente, sem dispatch e com os defaults do `init` "
            "efetivo; `this`/`super` em lambda/função local continuam o receptor léxico. "
            "Classes locais ganham descritor/vtable no statement, id determinístico "
            "(`len(classes)+1`), binding local (célula quando capturado), `init`/métodos "
            "capturando variáveis externas via `env` e sombreamento local com a mesma "
            "recusa do lowering Python (classe homônima com campos/métodos é `E4001`). "
            "`class_identity`, `class_identity_as`, `class_object_value`, "
            "`default_params`, `inheritance*`, `super*`, `fields_inheritance` e "
            "`local_class_*` passam a emitir; `classes` continua o 27º construto. "
            "Herança de classe local/genérica/interface (S5d/S5e), enums/`Result` (S5c), "
            "`#388` (S5f), `try`/entry `Result` (S6) e host/std (S7) continuam `E4001`. "
            "cases_emitted é o que o compilador emitiu e rodou idêntico ao oráculo; o "
            "manifesto de digest cobre todos os emitidos (inclusive PENDING aceitos) e "
            f"cases_identical inclui os {measurement.front_end} casos de front-end que "
            "falham antes do compilador."
        )
    if slice_name == "S5a":
        return (
            "S5a medido: classes de topo (struct de instância por classe com campo `Any` "
            "inline, descritor/vtable/closure de `init` construídos no statement e "
            "registrados, ctor com inicializadores constantes e bitmap/R1013 no site do "
            "campo), `this`, campos `val`/`var` com bitmap (R1004/R1009/R1014 no site do "
            "nome), classe como valor (R1003 antes da declaração), `is`/`as` `C<id>` "
            "(R1011 no site), print/str/igualdade e bound method (closure com "
            "`{method_closure, instance}` e thunk por método). `bytes_method_value` segue "
            "`PENDING`; defaults em método não-init são `E4001` como no lowering Python. "
            "cases_emitted é o que o compilador emitiu e rodou idêntico ao oráculo; o "
            "manifesto de digest cobre todos os emitidos (inclusive PENDING aceitos) e "
            f"cases_identical inclui os {measurement.front_end} casos de front-end que "
            "falham antes do compilador. Herança/super/locais (S5b), enums/Result (S5c), "
            "interfaces (S5d), classes genéricas (S5e), `#388` (S5f), `try`/entry (S6) e "
            "host/std (S7) continuam bloqueados."
        )
    if slice_name == "S4c":
        return (
            "S4c medido: monomorfização de funções e lambdas genéricas a partir do "
            "`TCall.instance` do checker (símbolo C determinístico `g<FnId>_<tipos>`, "
            "registro antes do corpo para recursão/mútua, substituição de tipo por nome, "
            "orçamento do ADR-0063 e `E4001` acima do teto), variádicos (parâmetro "
            "`...xs` como `List` no ABI, `max_arity` `INT64_MAX`, a chamada monta a lista "
            "e `spread` final copia os elementos para uma lista nova, como o tree) e "
            "`and`/`or` heterogêneo com resultado `Bool` (#438: esquerdo sempre verdadeiro "
            "devolve o direito; esquerdo opcional escreve o `nil` da representação). "
            "cases_emitted é o que o compilador emitiu e rodou idêntico ao oráculo; o "
            "manifesto de digest cobre todos os emitidos (inclusive PENDING aceitos) e "
            f"cases_identical inclui os {measurement.front_end} casos de front-end que "
            "falham antes do compilador. Classes/enums, genéricos que capturam, "
            "`try`/`Result` (S5/S6), host/std (S7) e `#388` continuam bloqueados."
        )
    if slice_name == "S4b":
        return (
            "S4b medido: funções de topo/aninhadas e lambdas (closure com `fn`/`env`/"
            "`display`/aridade/assinatura `K<...>`), células de captura (`Decl.cell`, "
            "célula nova por iteração no `for-in`), `TReturn` com epílogo único e "
            "`lox_stack_enter`/`lox_stack_leave` (R1015 com o site do tree), chamada "
            "direta/indireta pela assinatura estática do `FnTy`, defaults preenchidos no "
            "call site (e recusa declarada na chamada indireta sem metadados), valores de "
            "função (print/str/igualdade/truthiness/sentinela/`is`/`as`) e `TMatch` "
            "literal/wildcard; aliases de tipo são expandidos no payload. cases_emitted é "
            "o que o compilador emitiu e rodou idêntico ao oráculo; o manifesto de digest "
            f"cobre todos os emitidos (inclusive PENDING aceitos) e cases_identical inclui "
            f"os {measurement.front_end} casos de front-end que falham antes do compilador. "
            "Genéricos/variádicos/spread (S4c), classes/enums (`match` de enum, métodos, "
            "`main -> Result`, S5/S6), host/std (S7) e `#388` continuam bloqueados."
        )
    if slice_name == "S4a":
        return (
            "S4a medido: containers boxeados (`TList`/`TMap`/`TTuple`/`TRange`), indexação "
            "(`TIndex`/`TIndexSet` com R1007/R1008), métodos de valor (`TGet` + chamada "
            "imediata: List/Map/Bytes, `Int.parse`/`Float.parse`/`math.*`), `for-in`/`break`/"
            "`continue` (R1012), `is`/`as` sobre escalares/containers/uniões (R1011) e "
            "destructuring de tupla. cases_emitted é o que o compilador emitiu e rodou idêntico "
            "ao oráculo; o manifesto de digest cobre todos os emitidos (inclusive PENDING "
            f"aceitos) e cases_identical inclui os {measurement.front_end} casos de front-end "
            "que falham antes do compilador. Funções/closures, `match`, genéricos/variádicos e "
            "`#388` continuam bloqueados nas fatias seguintes."
        )
    if slice_name == "S7b":
        return (
            "S7b medido: chamadas de host/std diretas no C (`emit_host.lx`) para `io` "
            "(readFile/readAll/readLine/readUtf8/write/writeErr/writeFile/flush), `fs` "
            "(exists, listDir, open/read/readBytes/write/close com `MAX_FS_HANDLES`, "
            "rename/remove/mkdir/stat), `term` (size/raw/read), `time` (now/sleep), `os` "
            "(exit 0..255 com flush, getenv), `process` (spawn, streams, wait, kill, "
            "close, read, write, poll), `args()` e `digest` (sha256/sha256Bytes). O "
            "símbolo `lox_*`, o conjunto `site: true` e o conjunto negado pelo sandbox "
            "espelham a tabela única (`primitives.py`) e o teste de tabela confere toda "
            "primitiva do kernel contra ela; a aridade é `R1005` no parêntese depois de "
            "avaliar os argumentos (ordem do tree) e as primitivas de site recebem o par "
            "do parêntese de fechamento. Erro de host dentro de `try` é `RuntimeError` "
            "no mesmo site, atravessando o `longjmp`; só 0 bytes é EOF. `build --sandbox` "
            "baixa as capacidades ambient para o mesmo `R1000` do tree/THIR. `kernel_io`, "
            "`native_edges`, `std_hash*`, `std_cli`, `std_timex*`, `std_framing`, "
            "`digest_local_shadow` e os wrappers `std_property`/`std_contracts*` passam a "
            "emitir idênticos; `std_test_any` expôs o `repr(Any)` sem aspas (corrigido "
            "com `lox_repr_from_any`, o mesmo helper do lowering congelado). As unidades "
            "base entram sempre (`runtime_sources(regex=False)`); só `regex.c` é "
            "condicional (S7d), sem mapa capacidade→unidade. "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador."
        )
    if slice_name == "S7d":
        return (
            "S7d medido: `regex_engine.*` e a unidade Rust no caminho C (`emit_host.lx`). "
            "As quatro chamadas (`compile`, `find`, `groupNames`, `free`) entram no mesmo "
            "despacho nomeado do S7b, com símbolo `lox_regex_engine_*`, `site: true` no "
            "parêntese de fechamento e retorno do THIR; a detecção é o uso do namespace "
            "global `BUILTIN`, nunca uma varredura de texto, então um programa sem regex "
            "não emite o marker. O harness F4 inclui `regex` na chave e no diretório do "
            "cache de runtime (`runtime-<opt>[-ubsan][-regex]`), compila `runtime/regex.c` "
            "via `runtime_sources(regex=True)` e linka a staticlib Rust mais as libs "
            "nativas antes de `-lgc -lm`, espelhando `driver._link`. Os três `std_regex/*` "
            "de `t4` (`basic`, `errors`, `limits`) passam a emitir idênticos ao tree nos "
            "três canais; `free` é idempotente e handle fechado é `R1000` no mesmo site, e "
            "cada caso roda em processo separado. As unidades base continuam sempre "
            "presentes; só `regex.c` é condicional, sem mapa capacidade→unidade. "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador."
        )
    if slice_name == "S7-followups":
        return (
            "S7-followups medido: as três lacunas declaradas no converge da S7b/S7c "
            "(#498/#499/#500) fecham juntas. #498 emite o method value de List/Map com a "
            "coerção do elemento publicada no `TGet.ty` (thunk por tipo/método/site, "
            "`pop`/`remove` com o panic no token do binding) e `container_method_values` "
            "entra `PENDING`; #499 troca o `exit()` do `lox_os_exit` por um sinal "
            "reservado e não capturável que desenrola os `finally` (runtime-only, sem "
            "digest novo); #500 põe `site: true` em `io.readLine`/`io.readAll`, valida "
            "UTF-8 no kernel e move o `.c` emitido dos casos com `std/io.lx`. Os três "
            "`os_exit_finally*` entram em `k0`. Cobertura monotônica: 315 → 319 emitidos, "
            "14 recusas, total 446. "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, 0 divergências. "
            "O manifesto de digest cobre todos os emitidos e cases_identical inclui os "
            f"{measurement.front_end} casos de front-end que falham antes do compilador."
        )
    if slice_name == "S7":
        return (
            "S7 medido: fechamento da S7 (S7e, #493/#484) no HEAD atual. Esta fatia é de "
            "verificação, não de redesenho: o harness do compilador C ganha os contratos "
            "de heap/GC do backend nativo (cap de 128 MiB, default de 512 MiB/140 MiB, "
            "reciclagem, roots estáticos/objetos e try/exceção) com o hook de teste "
            "`runtime_flags(heap_bytes=...)` — o plumbing de produto de `--max-heap` fica "
            "na #488; os nove casos de pilha e o rooting em `-O2` são pinados no harness "
            "C (a varredura conservadora do Boehm basta; `lox_keep` não foi adicionado), e "
            "o determinismo I3 passa a cobrir a emissão C e o display de módulo nativo/"
            "method value. A lacuna canônica dos testes de recusa passa a ser o `for-in` "
            "sobre iterável de usuário (#462), estável após a S7c. A contagem confirma a "
            "reclassificação do #485 (os `errors/` lowerable continuam front-end, não "
            "recusa) e as 7 recusas declaradas restantes têm dono na tabela de bloqueados "
            "(#462, #388/#403/#413, classe genérica local, captura de função genérica "
            "local e `Never`/#513). Sem mudança no C emitido, no runtime ou no ABI: os "
            "digests do manifesto são os mesmos da medição anterior; "
            f"Medição: {measurement.identical}/{measurement.total} idênticos = "
            f"{measurement.emitted} emitidos + {measurement.front_end} de front-end, "
            f"{measurement.refusals} recusas, {measurement.constructs}/31, "
            f"{measurement.divergences} divergências. O manifesto de digest cobre "
            f"todos os emitidos e cases_identical inclui os {measurement.front_end} "
            "casos de front-end que falham antes do compilador."
        )
    return (
        f"{slice_name} medido: cases_emitted é o que o compilador emitiu e rodou idêntico ao "
        "oráculo; o manifesto de digest cobre todos os emitidos (inclusive PENDING aceitos) e "
        f"cases_identical inclui os {measurement.front_end} casos de front-end que falham "
        "antes do compilador. Os casos que continuam fora do subset estão declarados na tabela "
        "de bloqueados, não contados como recusa acidental."
    )


def write_manifest(digests: dict[str, str]) -> None:
    payload = {
        "schema_version": 1,
        "description": "sha256 do .c emitido pelo compilador F4 por caso (determinismo)",
        "cases": digests,
    }
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def append_entry(measurement: Measurement, *, slice_name: str, text: str) -> None:
    ledger = c_coverage.load(LEDGER)
    entries = c_coverage.entries(ledger)
    entry = measurement.ledger_entry(
        date=datetime.date.today().isoformat(),
        commit=git_commit(),
        slice_name=slice_name,
        notes=text,
    )
    entries.append(entry)
    ledger["entries"] = entries
    problems = c_coverage.problems(ledger)
    if problems:
        raise ValueError("ledger invalid after measurement: " + "; ".join(problems))
    # Sem `sort_keys`: a entrada anterior preserva a ordem em que foi escrita, então o
    # diff da fatia é só a entrada nova. O schema é validado por `c_coverage.problems`.
    LEDGER.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true", help="mede e anexa ao ledger")
    parser.add_argument("--slice", default="", help="nome da fatia (obrigatório)")
    parser.add_argument(
        "--jobs",
        type=int,
        default=min(8, os.cpu_count() or 1),
        help="processos de classificação em paralelo (default: min(8, CPUs))",
    )
    args = parser.parse_args(argv)
    if not args.measure:
        parser.error("--measure is required (this tool never regenerates the ledger)")
    if not args.slice:
        parser.error("--slice is required (e.g. --slice S5d)")

    digests: dict[str, str] = {}
    measurement = measure(digests=digests, workers=max(1, args.jobs))
    if measurement.divergences:
        print(
            f"error: {measurement.divergences} divergence(s); ledger not written", file=sys.stderr
        )
        for finding in measurement.findings[:20]:
            print(f"  {finding}", file=sys.stderr)
        return 1
    if len(digests) != measurement.emitted:
        print(
            "error: the digest manifest does not cover every emitted case: "
            f"{len(digests)} != {measurement.emitted}",
            file=sys.stderr,
        )
        return 1
    append_entry(measurement, slice_name=args.slice, text=notes(measurement, args.slice))
    write_manifest(digests)
    print(
        f"{args.slice}: {measurement.identical}/{measurement.total} idênticos "
        f"({measurement.emitted} emitidos + {measurement.front_end} front-end), "
        f"{measurement.refusals} recusas, {measurement.constructs} construtos, "
        "0 divergências"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
