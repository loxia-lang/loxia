# SPDX-License-Identifier: MIT OR Apache-2.0
"""Registro curado e índice gerado das regras do checker (ADR-0182, #540).

O universo de entradas não é uma lista manual: `universe()` descobre as subclasses
concretas de `Expr`/`Stmt` e as variantes de `Ty` (inclusive cada testemunho primitivo)
a partir das classes do front-end. `RULES` é o mapa curado que liga cada construção a
uma regra, ao código, aos testes e à documentação.

Uso:

    uv run python tools/checker_rules.py           # imprime a página
    uv run python tools/checker_rules.py --write   # grava docs/tech/checker-rules.md
    uv run python tools/checker_rules.py --check   # exit 1 se o registro ou a página
                                                   # estiverem defasados

`make checker-rules` (e `make docs-sync`) chama o `--write`; o teste
`tests/test_checker_rules.py` cobra cobertura, IDs e referências.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from loxia_core.frontend import expr as ast_expr  # noqa: E402
from loxia_core.frontend import stmt as ast_stmt  # noqa: E402
from loxia_core.frontend import ty as ast_ty  # noqa: E402

PAGE = ROOT / "docs" / "tech" / "checker-rules.md"
ID_PATTERN = re.compile(r"^CHK-(?:EXPR|STMT|TY)-[A-Z0-9]+(?:-[A-Z0-9]+)*$")
CATEGORIES = ("Expr", "Stmt", "Ty")


@dataclass(frozen=True)
class Rule:
    """Uma entrada estável do índice."""

    id: str
    construct: str
    rule: str
    source: tuple[str, ...]
    tests: tuple[str, ...]
    docs: tuple[str, ...]


# Atalhos de caminho: o registro fica legível e o teste confere a existência de todos.
EXPR = "loxia_core/semantics/checker/expr.py"
STMT = "loxia_core/semantics/checker/stmt.py"
CALL = "loxia_core/semantics/checker/call.py"
CLASS = "loxia_core/semantics/checker/class_.py"
ENUM = "loxia_core/semantics/checker/enum_.py"
LAMBDA = "loxia_core/semantics/checker/lambda_.py"
PROGRAM = "loxia_core/semantics/checker/program.py"
SCOPES = "loxia_core/semantics/checker/scopes.py"
TYPES = "loxia_core/semantics/checker/types.py"
VIEWS = "loxia_core/semantics/checker/views.py"
FLOW = "loxia_core/semantics/flow.py"
FLOW_CHECKS = "loxia_core/semantics/checker/flow_checks.py"
TYPE_OPS = "loxia_core/semantics/type_ops.py"
TY = "loxia_core/frontend/ty.py"
REPRESENTATION = "loxia_core/representation.py"
DEFINITE = "loxia_core/semantics/definite_assignment.py"
LOADER = "loxia_core/loader/loader.py"

CHECKER_TESTS = "tests/test_checker.py"
FLOW_TESTS = "tests/test_checker_flow.py"
DIAGNOSTIC_TESTS = "tests/test_checker_diagnostics.py"
SCOPE_TESTS = "tests/test_checker_scopes.py"
DEFINITE_TESTS = "tests/test_checker_definite_assignment.py"
LITERAL_TESTS = "tests/test_checker_literal_domains.py"
TOTALITY_TESTS = "tests/test_checker_totality.py"
RECOVERY_TESTS = "tests/test_parser_recovery.py"
MODULE_TESTS = "tests/test_modules.py"
SWEEP_TESTS = "tests/test_checker_sweep.py"
TYPE_TEST_TESTS = "tests/test_type_test.py"
TYPE_UNION_TESTS = "tests/test_ty_union.py"

SEMANTICS = "docs/spec/semantica.md"
SYNTAX = "docs/spec/sintaxe.md"
ERRORS = "docs/spec/erros.md"
ARCHITECTURE = "docs/tech/arquitetura.md"
ADR_ANY = "docs/adr/0144-any-dinamico-exige-estreitamento.md"


RULES: tuple[Rule, ...] = (
    # --- Expressões ---------------------------------------------------------------
    Rule(
        "CHK-EXPR-AS",
        "Expr.As",
        "`e as T` valida o alvo e a representação do cast, estreita para `T` e acompanha "
        "um cast de `Any` para container mutável como view provisória.",
        (EXPR, VIEWS, TYPES),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS, SYNTAX),
    ),
    Rule(
        "CHK-EXPR-ASSIGN",
        "Expr.Assign",
        "Atribuição a binding confere mutabilidade e tipo declarado, atualiza o estado de "
        "fluxo e invalida os refinamentos que a escrita pode alcançar.",
        (EXPR, FLOW, VIEWS),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-BINARY",
        "Expr.Binary",
        "Regras de aritmética, comparação, igualdade e bits; a promoção `Int`→`Float` vale "
        "só em aritmética, e operandos inválidos ficam lowerable quando o oráculo também "
        "os levanta.",
        (EXPR, TYPE_OPS),
        (CHECKER_TESTS, DIAGNOSTIC_TESTS, SWEEP_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-CALL",
        "Expr.Call",
        "Resolução e inferência da chamada: aridade/default/spread, instanciação genérica, "
        "assinaturas nativas e de `math`, propagação do tipo esperado e invalidação de "
        "refinos por código de usuário.",
        (CALL, TYPES),
        (CHECKER_TESTS, DIAGNOSTIC_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-CONDITIONAL",
        "Expr.Conditional",
        "O ternário checa a condição como truthiness e os dois braços, faz fork dos "
        "refinamentos pelo teste da condição e junta os resultados.",
        (EXPR, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS, SYNTAX),
    ),
    Rule(
        "CHK-EXPR-ERROR",
        "Expr.ErrorExpr",
        "Placeholder da recuperação do parser; publica o tipo interno `ERROR` para conter "
        "cascatas e nunca é uma promessa de fonte.",
        (EXPR, TYPES, TY),
        (DIAGNOSTIC_TESTS, RECOVERY_TESTS),
        (ERRORS,),
    ),
    Rule(
        "CHK-EXPR-GROUPING",
        "Expr.Grouping",
        "Parênteses preservam o tipo e o estado de fluxo da expressão interna; o grupo é "
        "transparente para caminhos de refinamento.",
        (EXPR, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS, SYNTAX),
    ),
    Rule(
        "CHK-EXPR-GET",
        "Expr.Get",
        "Leitura de membro resolve classe/interface/enum/módulo, aceita `?.`, exige "
        "estreitamento em `Any`, devolve o tipo do membro e mantém os refinos do receptor "
        "de forma conservadora.",
        (CALL, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-INDEX",
        "Expr.Index",
        "Indexação valida receptor `List`/`Map`/tupla/`Bytes` e o tipo da chave; uma chave "
        "literal pode estabelecer o refino daquele caminho.",
        (EXPR, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-INDEXSET",
        "Expr.IndexSet",
        "Atribuição por índice valida alvo, chave e valor, atualiza o estado do container e "
        "invalida fatos de container/refino que a escrita pode afetar.",
        (EXPR, FLOW, VIEWS),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-INTERPOLATION",
        "Expr.InterpolatedString",
        "A interpolação checa cada expressão embutida como valor e produz `String`; `${…}` "
        "não introduz conversão implícita fora da stringification.",
        (EXPR,),
        (CHECKER_TESTS,),
        (SEMANTICS, SYNTAX),
    ),
    Rule(
        "CHK-EXPR-IS",
        "Expr.Is",
        "`is T` valida o tipo testado, resulta `Bool` e estreita o caminho testado nos "
        "braços verdadeiro/falso sob a invariante de dominância.",
        (EXPR, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-LAMBDA",
        "Expr.Lambda",
        "A lambda usa os tipos de parâmetro/retorno inferidos ou contextuais, checa o corpo "
        "em contexto de fluxo isolado e registra mutáveis capturados para invalidação.",
        (LAMBDA, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-LIST",
        "Expr.ListLiteral",
        "O literal de lista calcula um tipo comum de elemento ou consome o `List[T]` "
        "esperado; lista vazia sem contexto é erro, não `List[Any]` implícito.",
        (EXPR, TYPES),
        (CHECKER_TESTS, DIAGNOSTIC_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-LITERAL",
        "Expr.Literal",
        "Um literal tem o tipo primitivo selecionado pela sintaxe, sem coerção numérica "
        "implicita; fatos de literal alimentam o domínio finito interno usado por `match`.",
        (EXPR, TY),
        (CHECKER_TESTS, LITERAL_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-LOGICAL",
        "Expr.Logical",
        "`and`/`or` checam truthiness e compatibilidade dos operandos, avaliam o lado "
        "direito condicionalmente e juntam os estados do curto-circuito.",
        (EXPR, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-MAP",
        "Expr.MapLiteral",
        "O literal de mapa calcula tipos de chave/valor ou consome o `Map[K, V]` esperado; "
        "os tipos de chave e a inferência do mapa vazio são checados explicitamente.",
        (EXPR, TYPES),
        (CHECKER_TESTS, DIAGNOSTIC_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-MATCH",
        "Expr.Match",
        "`match` checa o scrutinee, liga padrões em escopo local, checa todos os braços e "
        "junta os resultados, cobra exaustividade/inutilidade e faz fork/join por braço.",
        (EXPR, FLOW),
        (CHECKER_TESTS, LITERAL_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-RANGE",
        "Expr.Range",
        "Os limites de range precisam ser `Int`; a expressão tem tipo `Range` e é a fonte "
        "lazy de iteração half-open.",
        (EXPR, TYPE_OPS),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-SET",
        "Expr.Set",
        "Atribuição de campo valida receptor, campo e mutabilidade do valor, publica o tipo "
        "atribuído e invalida refinamentos/resumos de efeito que a escrita pode alcançar.",
        (EXPR, FLOW, VIEWS),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-SUPER",
        "Expr.Super",
        "`super.member` resolve a implementação/assinatura da superclasse com o `this` "
        "corrente; só é válido onde a classe envolvente tem superclasse.",
        (EXPR, CLASS),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-THIS",
        "Expr.This",
        "`this` tem o tipo da instância da classe/interface envolvente e não atravessa um "
        "contexto externo; na captura, o receptor é preservado.",
        (EXPR, SCOPES),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-TUPLE",
        "Expr.TupleLiteral",
        "O literal de tupla fixa aridade e tipos dos elementos, usa o contexto de tupla "
        "quando presente e checa os elementos da esquerda para a direita.",
        (EXPR, TYPES),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-UNARY",
        "Expr.Unary",
        "Operadores unários checam os domínios numérico/`Int`/`not`, produzem o tipo do "
        "operador e marcam erros de operando que o runtime também levanta como lowerable.",
        (EXPR, TYPE_OPS),
        (CHECKER_TESTS, SWEEP_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-EXPR-VARIABLE",
        "Expr.Variable",
        "Leitura de variável resolve pela autoridade de escopo compartilhada, checa "
        "atribuição definitiva, devolve o tipo da declaração e reporta nome indefinido ou "
        "leitura antes da atribuição.",
        (EXPR, SCOPES, DEFINITE),
        (CHECKER_TESTS, DEFINITE_TESTS, SCOPE_TESTS),
        (SEMANTICS,),
    ),
    # --- Statements ---------------------------------------------------------------
    Rule(
        "CHK-STMT-BLOCK",
        "Stmt.Block",
        "Bloco entra e sai de um escopo léxico, checa seus statements em ordem e carrega "
        "apenas o estado de fallthrough (política transparent).",
        (STMT, FLOW),
        (CHECKER_TESTS, SCOPE_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-BREAK",
        "Stmt.Break",
        "`break` só é válido em laço, leva o estado de fluxo corrente à saída do laço e "
        "participa do merge do laço sem sucessor de fallthrough.",
        (STMT, FLOW),
        (FLOW_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-CLASS",
        "Stmt.Class",
        "Declaração de classe pré-declara nomes, checa campos/métodos, herança e "
        "interfaces, inicializa campos em todos os caminhos de `init` e valida assinaturas "
        "de membros/override.",
        (CLASS, PROGRAM),
        (CHECKER_TESTS, SCOPE_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-CONTINUE",
        "Stmt.Continue",
        "`continue` só é válido em laço, encerra o caminho normal sem gravar estado próprio "
        "e o laço o trata de forma conservadora, sem ponto fixo.",
        (STMT, FLOW),
        (FLOW_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-DESTRUCTURE",
        "Stmt.Destructure",
        "Destructuring liga componentes de tupla recursivamente, checa aridade e tipos "
        "esperados/declarados e estende escopo e atribuição definitiva para cada binding.",
        (STMT, DEFINITE),
        (CHECKER_TESTS, DEFINITE_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-ENUM",
        "Stmt.EnumDecl",
        "Declaração de enum checa parâmetros de tipo, nomes/payloads e tipos de payload, "
        "registra construtores e recusa declarações duplicadas/conflitantes.",
        (ENUM, PROGRAM),
        (CHECKER_TESTS, SCOPE_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-ERROR",
        "Stmt.ErrorStmt",
        "Placeholder da recuperação de statements do parser; inerte na checagem, contém "
        "cascatas e não é uma regra de fonte.",
        (STMT,),
        (RECOVERY_TESTS, DIAGNOSTIC_TESTS),
        (ERRORS,),
    ),
    Rule(
        "CHK-STMT-EXPRESSION",
        "Stmt.Expression",
        "Statement de expressão checa a expressão por efeito/validade sem tipo esperado; o "
        "valor é descartado.",
        (STMT,),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-FORIN",
        "Stmt.ForIn",
        "`for-in` valida o iterável, liga a variável do laço por iteração, checa o corpo "
        "sem ponto fixo de laço e junta os caminhos normal/break.",
        (STMT, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-FUNCTION",
        "Stmt.Function",
        "Declaração de função checa assinatura e anotações, pré-declara o nome para "
        "recursão mútua, checa o corpo contra o retorno declarado e registra efeitos.",
        (LAMBDA, PROGRAM),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-IF",
        "Stmt.If",
        "`if` checa a condição como truthiness, faz fork dos refinos verdadeiro/falso e "
        "junta os estados dos braços que caem; braços terminadores não são merge de saída "
        "normal.",
        (STMT, FLOW),
        (FLOW_TESTS, CHECKER_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-IMPORT",
        "Stmt.Import",
        "Imports são resolvidos/ligados pelo loader e pelo escopo compartilhado; o checker "
        "trata o import como binding de declaração transparente, não como nova regra de "
        "valor.",
        (STMT, LOADER),
        (MODULE_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-INTERFACE",
        "Stmt.Interface",
        "Declaração de interface checa assinaturas/defaults de método, parâmetros de tipo "
        "e conformidade; implementações nominais são verificadas ao checar as classes.",
        (CLASS,),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-RAISE",
        "Stmt.Raise",
        "`raise` exige valor de tipo `Exception` (ou re-raise nu em handler), termina o "
        "caminho e participa das regras de `Never`/caminhos raise-only.",
        (STMT, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-RETURN",
        "Stmt.Return",
        "`return` casa com o tipo de retorno declarado da função, é proibido com valor em "
        "`init` e no topo, termina o caminho e participa da exigência de retorno em todos "
        "os caminhos.",
        (STMT, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-TRY",
        "Stmt.Try",
        "`try`/`except`/`finally` checa bindings e tipos de captura dos handlers, faz "
        "fork/join dos estados e replica invalidações de `finally` nos estados de `break` "
        "gravados.",
        (STMT, FLOW, FLOW_CHECKS),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-TYPEALIAS",
        "Stmt.TypeAlias",
        "Type alias é de topo, não-genérico e acíclico; o checker o expande de forma "
        "transparente e recusa nomes duplicados e definições cíclicas.",
        (PROGRAM,),
        (CHECKER_TESTS, MODULE_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-VAR",
        "Stmt.Var",
        "Declaração de variável checa o par anotação/inicializador, infere ou usa o tipo "
        "declarado, impõe mutabilidade e atribuição definitiva e atualiza o escopo.",
        (STMT, TYPES, DEFINITE),
        (CHECKER_TESTS, DEFINITE_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-STMT-WHILE",
        "Stmt.While",
        "`while` checa condição e corpo uma vez, não tem ponto fixo, junta fallthrough e "
        "break e refina pela condição falsa apenas na saída normal.",
        (STMT, FLOW),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    # --- Tipos primitivos ---------------------------------------------------------
    Rule(
        "CHK-TY-ANY",
        "Ty.Prim.Any",
        "Tipo topo; é consistente com qualquer tipo só em políticas graduais, acesso "
        "dinâmico exige estreitamento `is`/`as` e casts continuam verificados no runtime.",
        (TY, TYPE_OPS, TYPES),
        (CHECKER_TESTS, SWEEP_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS, ADR_ANY),
    ),
    Rule(
        "CHK-TY-NEVER",
        "Ty.Prim.Never",
        "Tipo inferior para caminhos que terminam em `raise`; `-> Never` é raise-only e "
        "nunca é um valor de runtime.",
        (TY, TYPE_OPS),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-NIL",
        "Ty.Prim.Nil",
        "Tipo de `nil`; posições anuláveis usam `T | Nil` (escrito `T?`), e só `nil`/"
        "`false` são falsos.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-BOOL",
        "Ty.Prim.Bool",
        "Primitivo booleano; permitido como chave de `Map`; a truthiness é sua semântica "
        "de runtime.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-INT",
        "Ty.Prim.Int",
        "Primitivo inteiro i64, separado de `Float`, com regras de aritmética/bits/índice/"
        "range e semântica de armazenamento declarada nos ADRs próprios.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-FLOAT",
        "Ty.Prim.Float",
        "Primitivo f64; `/` devolve `Float` e a promoção `Int → Float` vale só em "
        "aritmética, nunca como conversão implícita de armazenamento.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-STRING",
        "Ty.Prim.String",
        "Primitivo de texto UTF-8 contado em code points; o acesso a caractere é explícito "
        "por `chars` e o armazenamento é um ponteiro.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-BYTES",
        "Ty.Prim.Bytes",
        "Primitivo imutável de sequência de bytes; não é chave de `Map`; seus métodos e "
        "conversões seguem os contratos da stdlib/kernel.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-RANGE",
        "Ty.Prim.Range",
        "Range lazy, reutilizável e half-open de `Int`; é o tipo produzido por `a..b` e "
        "aceito por `for-in`.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-ERROR",
        "Ty.Prim.<error>",
        "Tipo interno de recuperação; é publicado só durante a recuperação e nunca faz "
        "parte do contrato de um programa-fonte aceito.",
        (TY, TYPES, TYPE_OPS),
        (DIAGNOSTIC_TESTS, RECOVERY_TESTS),
        (ERRORS,),
    ),
    # --- Tipos nominais, compostos e internos ------------------------------------
    Rule(
        "CHK-TY-TYVAR",
        "Ty.TyVar",
        "Testemunho de parâmetro de tipo com escopo na função genérica; é instanciado/"
        "unificado nas chamadas e não pode escapar como tipo de armazenamento de runtime.",
        (TY, SCOPES, TYPE_OPS),
        (CHECKER_TESTS, TOTALITY_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-LIST",
        "Ty.ListTy",
        "`List[T]` homogêneo e invariante; literal/índice/iteração e métodos seguem o tipo "
        "do elemento, e argumentos genéricos são checados exatamente.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS, TOTALITY_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-MAP",
        "Ty.MapTy",
        "`Map[K, V]` invariante; as chaves são restritas aos primitivos suportados e o "
        "checker propaga tipos de chave/valor por literais, índice e métodos.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS, TOTALITY_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-TUPLE",
        "Ty.TupleTy",
        "Tupla de aridade fixa com covariância/atribuição elemento a elemento, destructuring "
        "contextual e representação como ponteiro.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TOTALITY_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-CLASS",
        "Ty.ClassTy",
        "Tipo nominal de instância de classe; a atribuição de subclasse e os argumentos "
        "genéricos são checados, e a representação de runtime é um ponteiro.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TOTALITY_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-ENUM",
        "Ty.EnumTy",
        "Tipo nominal de instância de enum com payloads de variante e argumentos genéricos; "
        "`match` e construção de enum consomem as variantes declaradas.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TOTALITY_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-ENUM-OBJECT",
        "Ty.EnumObjectTy",
        "Namespace das variantes de um enum (`Enum.Variant`); é um objeto de compile-time, "
        "não um tipo de payload de runtime.",
        (TY, TYPE_OPS),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-CLASS-OBJECT",
        "Ty.ClassObjectTy",
        "Objeto de classe como valor/construtor (chamável, base de `super`); não é um tipo "
        "de função apesar de ser chamável.",
        (TY, TYPE_OPS),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-INTERFACE",
        "Ty.InterfaceTy",
        "Interface nominal; classes declaram conformidade, o despacho é virtual e o "
        "`is`/`as` dinâmico usa a tabela de interfaces do runtime.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-NATIVE-MODULE",
        "Ty.NativeModuleTy",
        "Namespace somente leitura de módulos nativos (`Int`, `Float`, `math`, `fs`, ...); "
        "a resolução de membro usa a tabela nativa e o módulo também pode ser valor.",
        (TY, TYPE_OPS),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-UNION",
        "Ty.UnionTy",
        "União estática `T | U`; a atribuição verifica todos os membros, testes de "
        "truthiness/`nil` dirigem narrowing e só a forma opcional `T | Nil` tem "
        "representação dedicada.",
        (TY, TYPE_OPS, REPRESENTATION),
        (TYPE_UNION_TESTS, CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-FN",
        "Ty.FnTy",
        "Tipo de função com intervalo de aridade (`min_params`, variádico), parâmetros "
        "contravariantes e retorno covariante; valores de função também carregam assinatura "
        "de runtime.",
        (TY, TYPE_OPS, REPRESENTATION),
        (CHECKER_TESTS, TYPE_TEST_TESTS),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-GENERIC-FN",
        "Ty.GenericFnTy",
        "Função genérica antes da instanciação; só é válida como callee com argumentos de "
        "tipo inferidos/checados, não como valor concreto de runtime.",
        (TY, CALL, TYPE_OPS),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-NATIVE-FN",
        "Ty.NativeFnTy",
        "Nome de função nativa/builtin cuja assinatura é validada pela tabela de "
        "assinaturas nativas do checker.",
        (TY, TYPE_OPS),
        (CHECKER_TESTS,),
        (SEMANTICS,),
    ),
    Rule(
        "CHK-TY-LITERAL-SET",
        "Ty.LiteralSetTy",
        "Domínio finito interno de literais usado só por exaustividade de `match` e por "
        "narrowing de igualdade literal; é apagado antes da publicação/THIR.",
        (TY, TYPE_OPS, EXPR),
        (LITERAL_TESTS,),
        (SEMANTICS, ARCHITECTURE),
    ),
    Rule(
        "CHK-TY-CAST-VIEW",
        "Ty.CastViewTy",
        "View provisória interna de cast `Any`→container mutável; acompanha confiança/"
        "obsolescência dos elementos e é apagada antes da publicação/THIR.",
        (TY, VIEWS, TYPE_OPS),
        (CHECKER_TESTS, FLOW_TESTS),
        (SEMANTICS, ARCHITECTURE),
    ),
)

# IDs retirados não podem voltar a ser usados. Quando uma entrada for removida, mova o
# ID para cá com a data e o motivo; o índice gerado o lista na seção "Retired IDs".
RETIRED_IDS: dict[str, str] = {}


def _subclass_names(base: type[object]) -> set[str]:
    names: set[str] = set()
    pending: list[type[object]] = list(base.__subclasses__())
    while pending:
        current = pending.pop()
        names.add(current.__name__)
        pending.extend(current.__subclasses__())
    return names


def _primitive_names() -> set[str]:
    return {value.name for value in vars(ast_ty).values() if isinstance(value, ast_ty.Prim)}


def universe() -> frozenset[str]:
    """Construções que precisam de entrada, derivadas das classes atuais."""
    expr_nodes = _subclass_names(ast_expr.Expr)
    stmt_nodes = _subclass_names(ast_stmt.Stmt)
    ty_classes = _subclass_names(ast_ty.Ty) - {"Prim"}
    primitives = _primitive_names()
    keys = {f"Expr.{name}" for name in expr_nodes}
    keys |= {f"Stmt.{name}" for name in stmt_nodes}
    keys |= {f"Ty.{name}" for name in ty_classes}
    keys |= {f"Ty.Prim.{name}" for name in primitives}
    return frozenset(keys)


def _repo_file(path: str) -> bool:
    candidate = Path(path)
    if candidate.is_absolute() or ".." in candidate.parts:
        return False
    return (ROOT / candidate).is_file()


def validation_errors() -> list[str]:
    """Erros que impedem considerar o registro completo e consistente."""
    errors: list[str] = []
    universe_keys = set(universe())
    registered = {rule.construct for rule in RULES}
    missing = sorted(universe_keys - registered)
    unknown = sorted(registered - universe_keys)
    if missing:
        errors.append(
            "construções sem entrada no registro (adicione em RULES): " + ", ".join(missing)
        )
    if unknown:
        errors.append(
            "entradas para construções que não existem mais (remova ou mova o ID para "
            "RETIRED_IDS): " + ", ".join(unknown)
        )

    ids = [rule.id for rule in RULES]
    duplicates = sorted({rule_id for rule_id in ids if ids.count(rule_id) > 1})
    if duplicates:
        errors.append("IDs duplicados em RULES: " + ", ".join(duplicates))

    invalid_ids = sorted(rule_id for rule_id in ids if not ID_PATTERN.match(rule_id))
    if invalid_ids:
        errors.append("IDs fora do formato CHK-EXPR|STMT|TY-...: " + ", ".join(invalid_ids))

    retired = set(RETIRED_IDS)
    invalid_retired = sorted(rule_id for rule_id in retired if not ID_PATTERN.match(rule_id))
    if invalid_retired:
        errors.append("IDs retirados fora do formato: " + ", ".join(invalid_retired))
    reused = sorted(retired & set(ids))
    if reused:
        errors.append("ID retirado voltou a ser usado: " + ", ".join(reused))
    empty_reasons = sorted(rule_id for rule_id, reason in RETIRED_IDS.items() if not reason.strip())
    if empty_reasons:
        errors.append("IDs retirados sem motivo: " + ", ".join(empty_reasons))

    for rule in RULES:
        for kind, paths in (
            ("source", rule.source),
            ("tests", rule.tests),
            ("docs", rule.docs),
        ):
            if not paths:
                errors.append(f"{rule.id}: campo {kind} vazio")
            for path in paths:
                if not _repo_file(path):
                    errors.append(f"{rule.id}: {kind} inexistente ou fora do repo: {path}")
    return errors


def _link(path: str) -> str:
    target = ROOT / path
    relative = target.relative_to(ROOT).as_posix()
    label = _label(relative)
    href = os.path.relpath(target, PAGE.parent).replace(os.sep, "/")
    return f"[{label}]({href})"


def _label(path: str) -> str:
    parts = Path(path).parts
    if parts[0] == "tests":
        return Path(path).name
    if parts[:2] == ("docs", "spec"):
        return f"spec/{Path(path).name}"
    if parts[:2] == ("docs", "adr"):
        return f"ADR-{parts[2].split('-', 1)[0]}"
    if parts[:2] == ("docs", "tech"):
        return f"tech/{Path(path).name}"
    return "/".join(parts[-2:])


def _links(paths: tuple[str, ...]) -> str:
    return ", ".join(_link(path) for path in paths)


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _sort_key(rule: Rule) -> tuple[int, str]:
    category = rule.construct.split(".", 1)[0]
    return (CATEGORIES.index(category), rule.construct)


def render() -> str:
    """Página markdown determinística gerada do registro e do universo."""
    ordered = sorted(RULES, key=_sort_key)
    counts = {category: 0 for category in CATEGORIES}
    for rule in ordered:
        counts[rule.construct.split(".", 1)[0]] += 1

    lines = [
        "# Checker rule index",
        "",
        "> Generated by [`tools/checker_rules.py`](../../tools/checker_rules.py) from the "
        "curated registry; do not edit by hand. Regenerate with `make checker-rules` "
        "(included in `make docs-sync` and `make regen`).",
        "",
        "The normative contract is [ADR-0182](../adr/0182-juizo-de-tipos-e-envelope-de-soundness.md). "
        "This page is a map, not a second specification: it points from each construction to "
        "the judgment rule, the implementation, the tests and the documentation. "
        "[`tests/test_checker_rules.py`](../../tests/test_checker_rules.py) derives the "
        "universe from the AST and `Ty` classes and fails when a node, a type or a primitive "
        "witness has no entry.",
        "",
        f"The table covers **{counts['Expr']}** expression nodes, **{counts['Stmt']}** statement "
        f"nodes and **{counts['Ty']}** `Ty` variants (including every canonical primitive). IDs "
        "are stable; retired IDs are recorded so they cannot collide with active entries and "
        "are listed at the end.",
    ]

    for category, title in (
        ("Expr", "Expressions"),
        ("Stmt", "Statements"),
        ("Ty", "Types"),
    ):
        lines.extend(
            [
                "",
                f"## {title}",
                "",
                "| ID | Construct | Rule | Code | Tests | Docs |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for rule in ordered:
            if rule.construct.split(".", 1)[0] != category:
                continue
            lines.append(
                "| "
                + " | ".join(
                    (
                        f"`{rule.id}`",
                        f"`{rule.construct}`",
                        _cell(rule.rule),
                        _links(rule.source),
                        _links(rule.tests),
                        _links(rule.docs),
                    )
                )
                + " |"
            )

    lines.extend(["", "## Retired IDs", ""])
    if RETIRED_IDS:
        lines.extend(["| ID | Reason |", "| --- | --- |"])
        for rule_id in sorted(RETIRED_IDS):
            lines.append(f"| `{rule_id}` | {_cell(RETIRED_IDS[rule_id])} |")
    else:
        lines.append("_None._")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    errors = validation_errors()
    if errors:
        print("checker rule registry is inconsistent:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    if "--write" in argv:
        rendered = render()
        PAGE.parent.mkdir(parents=True, exist_ok=True)
        PAGE.write_text(rendered, encoding="utf-8")
        print(f"{PAGE.relative_to(ROOT)}: page updated")
        return 0

    if "--check" in argv:
        current = PAGE.read_text(encoding="utf-8") if PAGE.exists() else None
        if current == render():
            return 0
        print(
            f"{PAGE.relative_to(ROOT)} is stale relative to tools/checker_rules.py. "
            "Run `make checker-rules` (or `make docs-sync`)."
        )
        return 1

    print(render(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
