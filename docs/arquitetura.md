# Arquitetura e decisões

## O que a v1 faz

Uma MR entra, um relatório local sai. No meio:

| Etapa | Quem | Entrada | Saída |
|---|---|---|---|
| Preparar | `bin/ri-fetch-mr` | URL da MR | `mr.json`, `changes.json`, `diff.patch`, `discussions.json`, `worktree/`, `context.json` |
| Scanners da pipeline | `bin/ri-pipeline-scans` | head pipeline da MR e a da branch de destino | `pipeline.head.json`, `pipeline.base.json` |
| SAST e segredos locais | `bin/ri-sast` | arquivos alterados | `sast.raw.json`, `gitleaks.json`, `trivy.json` |
| DAST | `bin/ri-dast` | URL de um ambiente (`target:` ou `<dados>/targets.yaml`) | `dast.json` |
| Unificação | `ri scan` | todas as fontes acima | `scan.json` (escopo por achado, o que exige disposição) |
| Rotear | `ri route` | diff + catálogo + persona + `scan.json` | `candidates.json` (regras aplicáveis, pistas, plano de modelos, teto de comentários) |
| Triagem | `ri-triage` (Haiku) | tudo acima | `triage.json` |
| Investigação | `ri-investigator` (Haiku) × até 4 | roteiros do catálogo + checkout | `findings.<grupo>.json` |
| Conselho | `ri-advisor` (Sonnet, effort baixo) | achados do Haiku | `advisor.json` (vereditos, o que escalar, modelo do fecho) |
| Reinvestigação | `ri-investigator` (Sonnet), só se pedido | pistas do conselheiro | `findings.<grupo>.json` regravado |
| Verificação e redação | `ri-verifier` (Sonnet; Opus com complexidade alta) | achados + persona + voz | `review.json`, `review.md` |
| Humanização | skill `humanizer` | texto dos comentários | mesmo conteúdo, sem sinais de IA |
| Registro | `ri db load-run` | pasta da execução | linhas no DuckDB |

### Escada de modelos

A regra é começar pelo menor modelo e subir só quando a etapa anterior pede,
entre Haiku, Sonnet e Opus.

- **Haiku** faz o que tem volume: resumir a MR, filtrar o scanner e seguir os roteiros no código.
- **Sonnet** entra como conselheiro, com `effort` baixo: abre só as linhas citadas, confirma ou derruba cada achado e marca o que precisa de um modelo maior. Reinvestiga apenas o que ele mesmo marcou.
- **Opus** fecha a execução somente se, depois da reinvestigação em Sonnet, restar um achado `blocker` ou um grupo com `needs_opus` (o Sonnet leu e declarou que não conseguiu decidir). Fora isso o fecho é do Sonnet. Quem aplica essa regra é o orquestrador, não um modelo.

O que foi medido numa MR real de um serviço Java (26 arquivos, 1003 linhas adicionadas):

| Execução | Modelos | Custo informado pelo `claude -p` |
|---|---|---|
| 1ª, antes da escada | Haiku na triagem, Sonnet nos 4 investigadores, Opus no fecho | não medido (rodou como subagentes da sessão) |
| 2ª, escada com o conselheiro escolhendo o fecho | Haiku em triagem e investigação, Sonnet no conselho e em 3 reinvestigações, Opus no fecho | US$ 3,65, dos quais US$ 1,64 no fecho em Opus |
| 3ª, regra atual, pelo comando real em sandbox nativo | Haiku em triagem e investigação, Sonnet no conselho e no fecho | US$ 2,02, em 8 min 34 s, sem passar do Sonnet |

Na 2ª execução o conselheiro classificou a MR como de complexidade alta por causa de um achado de
contrato entre repositórios, e o fecho subiu para Opus numa MR em que nenhum achado era `blocker`.
Por isso a decisão do Opus saiu das mãos do conselheiro e virou a regra acima. As duas execuções
chegaram a conjuntos de comentários diferentes, com dois pontos em comum, e a 3ª trouxe outros dois
novos. Só o ponto do pior caso de latência apareceu nas três. Quem lê o resultado precisa saber que a
simulação varia de uma rodada para outra.

### Scanners como insumo obrigatório

A primeira versão filtrava o Semgrep para linhas adicionadas e tratava o resultado como mais uma
regra. Na MR 18 isso deu "0 achados" e o scanner sumiu da revisão, enquanto a pipeline da própria MR
tinha 36 achados no GitLab e os arquivos tocados tinham 3 segredos que o Gitleaks encontra.

O desenho atual: nada é descartado, cada achado ganha um escopo, e os que têm relação com a MR
precisam de disposição explícita, cobrada por `ri validate`. O scanner aponta, a leitura do código
decide: um `falso_positivo` só vale com a linha que prova.

### Modo sandbox

A fase com modelo lê texto de terceiros. No modo sandbox, o host faz o que precisa de credencial e
depois chama cada etapa como um `claude -p --restricted` sem Bash, com leitura confinada e escrita só
na pasta da execução (`src/review_impersonate/sandbox.py`). A orquestração é um script: a escada de
modelos e a decisão de escalar saem de `candidates.json` e `advisor.json`, sem um LLM no meio.

O teste com arquivos-isca confirmou o comportamento do modo restrito: leitura fora dos diretórios
permitidos, leitura de `.env`, escrita fora da pasta e busca fora foram bloqueadas, e a sessão só
tinha `Read`, `Grep`, `Glob` e `Write`. No modo container, a rede interna não alcança a internet
direto, o proxy liberou `api.anthropic.com` e `platform.claude.com` e recusou `gitlab.com` e
`example.com`. A documentação do Claude Code diz que o sandbox de Bash nativo não é uma fronteira de
segurança; por isso o modo `native` daqui não dá Bash nenhum, e o isolamento forte é o container.

### Plataformas de código

O formato que o roteador, os scanners e os agentes leem nasceu da API do GitLab. Para aceitar GitHub e Gitea/Forgejo, esse formato virou o contrato (`forges/base.py`, em pydantic) e cada plataforma é uma classe que traduz a própria API para ele. Nada depois da busca da MR mudou.

- **Uma classe por plataforma, escolhida por um registro.** `refs.py` vai da referência (`…/pull/18`, `18`) ao tipo, host, projeto e número. GitHub e Gitea compartilham `pulls.py`, porque as duas APIs têm o mesmo molde de pull request.
- **Duas cadeias de tentativas.** Do host para o tipo: o que você mapeou, os hosts públicos conhecidos, o nome do host. Para a credencial: a CLI autenticada, um arquivo de token, acesso anônimo.
- **Só leitura.** As chamadas são GET, com os parâmetros na URL. A única exceção é a consulta GraphQL do GitHub que diz quais threads estão resolvidas.
- **Token em arquivo, não em variável.** As etapas com modelo herdam o ambiente do processo.
- **Ids de comentário não colidem.** O banco usa o id da nota como chave. No gitlab.com ele fica como é; fora dele, o host e o tipo de comentário entram na frente do número.
- **Pasta da execução.** No GitLab continua `<projeto>-<número>`; nas outras leva o tipo no fim, porque o mesmo projeto pode existir em duas plataformas com a mesma numeração.
- **O que ficou só no GitLab:** `version:`, o histórico da descrição e os achados de segurança da pipeline.

## Banco: DuckDB

Um arquivo, `<dados>/data/ri.duckdb`, criado por `ri db` (`<dados>` é `$RI_DATA`, padrão `~/.local/share/review-impersonate`). Tabelas:

- `rules`, `persona_rules`: catálogo e pesos.
- `comments`: o corpus, com `outcome` pela primeira resposta do autor e `rule_id` para rotular à mão.
- `runs`, `findings`, `simulated_comments`, `scanner_findings`: histórico das execuções.
- `symbols`, `edges`: vazias, reservadas para o grafo de código.

`ri db similar <usuario> "<texto>"` busca comentários reais parecidos por BM25
(extensão `fts`, stemmer de português). Serve para dar ao redator exemplos da
pessoa sobre o mesmo assunto.

DuckDB em vez de chDB: o volume é de milhares de linhas, o DuckDB lê JSONL e
Parquet direto, tem busca textual e roda embutido no processo Python.

## Pacote portátil de persona

`ri export <usuario>` gera `<dados>/dist/<usuario>.ripack/`:

| Arquivo | Conteúdo |
|---|---|
| `soul.parquet` | A persona em linhas `(persona, kind, key, value_json, text)`: metadados, tetos de volume, peso por regra, o que nunca comenta, bloqueios de aprovação, o guia de voz inteiro e por seção |
| `rules.parquet` | As regras do catálogo que a persona usa, para o pacote funcionar com outro catálogo |
| `thinking.graph.jsonl` | Nós (`persona`, `rule`, `group`, `voice_trait`, e `example` no modo interno) e arestas (`procura` com peso, `pertence_a`, `escreve_assim`, `exemplificada_por`) |
| `manifest.json` | Versão do formato, modo, contagens, hash do guia de voz |

`ri import` valida tudo com pydantic, confere o hash e refaz `persona.yaml` e
`voice.md` (e `examples.yaml`, se o pacote for do modo interno). Os exemplos
ficam em `<dados>/personas/<usuario>/examples.yaml`, não no catálogo: a pasta da pessoa
e o corpus ficam fora do código, e o catálogo versionado não cita ninguém. Regras que o catálogo local não tem entram em
`<dados>/catalog/importado-<usuario>-<grupo>.yaml`, sem tocar nas existentes.

O teste de ida e volta (exportar, importar numa pasta vazia, comparar) devolve
`persona.yaml` e `voice.md` idênticos.

## Fase 2

### Busca vetorial (Qdrant)

O grafo já sai com `text` e `payload` por nó, que é o formato de um ponto do
Qdrant. O que falta é o vetor: a API da Anthropic não gera embeddings, então
isso pede um modelo local (por exemplo `fastembed` com um modelo multilíngue)
ou um serviço externo. O `docker-compose.yml` tem o serviço `qdrant` no perfil
`vector`, ainda sem carregador.

Vale a pena quando houver várias personas e a pergunta for "quem do time
comentaria isso, e como?". Com uma persona e 130 comentários, o BM25 do DuckDB
resolve.

### Grafo de código por linguagem

Hoje o investigador acha chamadores com grep no checkout e nos repositórios
vizinhos. Funciona, mas refaz a busca a cada execução e erra em chamada
indireta. O plano:

1. Indexador por linguagem que grava `symbols` e `edges` (define, chama, importa, herda, mapeia rota) por repositório e commit.
2. Fonte dos dados, da mais barata para a mais precisa: tree-sitter (sem build, serve para todas as linguagens), SCIP (`scip-java`, `scip-typescript`, precisa do build resolvido), language server (`jdtls`, `vue-language-server`) quando for preciso resolver tipos.
3. Arestas entre repositórios: rota HTTP declarada num serviço ↔ cliente que a chama em outro, campo de DTO ↔ quem o lê. É onde estão os achados mais valiosos do corpus (RI-CTR-001, RI-BEH-002).
4. O investigador passa a consultar `ri db sql` antes de abrir arquivos.

Um grafo reutilizável por linguagem serve a todas as personas, porque entre
pessoas só o peso das regras muda; quem chama quem é igual.

### Rótulo por comentário

Os pesos em `persona.yaml` vieram de leitura. Preencher `comments.rule_id` (um
agente classifica, uma pessoa revisa) torna os pesos reproduzíveis e permite
medir a simulação contra as revisões reais.

## Fora do escopo, e por quê

- **Revisor automático no servidor** (serviço com webhook do GitLab, banco, fila e worker): resolve outro problema e pesaria a stack local. Regras de segurança de um serviço assim podem alimentar o catálogo depois.
- **Pentest autônomo / DAST ativo**: é teste ativo contra um alvo, precisa de autorização e escopo definidos. Não cabe dentro de uma revisão de MR; aqui o DAST é só passivo.
- **Publicar na plataforma** (GitLab, GitHub, Gitea): a ferramenta escreve no estilo de outra pessoa. Postar isso numa MR, com a conta de quem for, confunde quem lê sobre quem disse o quê.
