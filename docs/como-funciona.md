# Como funciona

[← Documentação](README.md)

## A escada de etapas

```
MR ─► ri-fetch-mr ─► scanners ─► ri scan ─► ri route   scripts, sem modelo
                         │
                         ▼
                    ri-triage                  Haiku    resume a MR, lista o que já foi apontado, filtra scanner
                         │
            ┌────────────┼────────────┐
            ▼            ▼            ▼
      ri-investigator × grupo                  Haiku    segue o roteiro de cada regra no checkout e nos repos vizinhos
            └────────────┬────────────┘
                         ▼
                    ri-advisor                 Sonnet   confere os achados do Haiku, derruba, decide o que sobe
                         │
                         ├─► ri-investigator   Sonnet   só para o que o conselheiro mandou reinvestigar
                         ▼
                    ri-verifier                Sonnet   tenta derrubar cada achado, aplica os tetos, redige na voz da persona
                         │                     (Opus só se restar blocker ou ponto que o Sonnet não fechou)
                         ▼
                    humanizer                  skill    corta sinais de texto gerado por IA (rules/escrita.md), mantém a voz
                         │
                         ▼
                 <dados>/runs/<slug>/review.md + review.json ─► DuckDB
```

A ordem é sempre do menor modelo para o maior, e a execução só sobe quando a
etapa anterior pede: o Haiku faz a leitura em volume, o Sonnet aconselha com
`effort` baixo e reinvestiga só o que ele mesmo marcou, e o Opus fica para o caso em que,
depois disso, resta um achado `blocker` ou um ponto que o Sonnet declarou não conseguir fechar. A decisão de quais
regras olhar e o plano de modelos são determinísticos (`ri route` grava os dois
em `candidates.json`), então a mesma MR começa sempre do mesmo jeito.

## Estrutura do repositório e dos dados

```
rules/catalog/*.yaml      catálogo compartilhado: 58 regras em 7 grupos (id, gatilho, roteiro, pergunta)
rules/semgrep/*.yaml      a parte do catálogo que cabe em padrão sintático
rules/escrita.md          sinais de texto gerado por IA a cortar em qualquer revisão
personas/padrao/          perfil neutro, usado quando não há `as:`
personas/_template/       modelo para uma pessoa nova
agents/                   ri-triage e ri-investigator (haiku), ri-advisor e ri-verifier (sonnet; opus sob demanda)
skills/                   review-impersonate, review-persona-build
src/review_impersonate/   pacote Python (pydantic): modelos, roteador, providers, sandbox, DuckDB, exportação
  forges/                 plataformas de código: GitLab, GitHub e Gitea/Forgejo atrás de um contrato só
providers/presets.yaml    comandos prontos dos agentes além do Claude Code (experimentais)
tests/                    testes do orquestrador, com um agente falso
bin/                      scripts de cola (bash) e `review-impersonate` (atalho `ri`), que roda o pacote com uv
docs/arquitetura.md       decisões, banco, pacote portátil, fase 2 (grafo de código, busca vetorial)
targets.example.yaml      modelo dos alvos de DAST
plugin.json               manifesto portátil (Agent Plugins); assets/icon.png é o ícone
.claude-plugin/           plugin.json e marketplace.json, lidos pelo Claude Code

<dados>/                  $RI_DATA, padrão ~/.local/share/review-impersonate
  personas/<usuario>/     persona.yaml (pesos, tetos de volume), voice.md (como escreve), examples.yaml (MRs de
                          onde cada regra saiu), analysis.md. Chega por `ri import` ou `/review-persona-build`
  corpus/ runs/ data/ dist/   comentários coletados, execuções, banco DuckDB, pacotes exportados
  catalog/                regras que vieram com uma persona importada
  targets.yaml            seus alvos de DAST
```

### Regra do catálogo

```yaml
- id: RI-RES-001
  name: Timeout incompleto ou recurso preso
  kind: investigation          # investigation | pattern | process
  severity: major              # blocker | major | minor | info
  when:                        # gatilhos do roteador (qualquer um basta)
    paths: ["*.java", "*.yml"]
    added: ['setConnectTimeout', 'pool']   # regex nas linhas adicionadas
    # outros: removed, mr (título e descrição), always, deleted_file, any_change, related (MR enviada junto com outra)
  check: |                     # roteiro que o investigador segue no código
    1. Toda chamada externa nova tem timeout de conexão E de leitura? ...
  ask: "O timeout aqui cobre a leitura ou só a conexão?"   # forma de pergunta quando não dá para confirmar
```

O catálogo é de todos e não cita ninguém. O que muda por pessoa fica em
`<dados>/personas/<usuario>/`: `persona.yaml` (peso de 0 a 5 por regra, teto de
comentários por tamanho de diff e a lista do que ela nunca comenta) e
`examples.yaml` (as MRs reais de onde cada regra saiu).

O repositório só traz `personas/_template/` e `personas/padrao/`. A pasta de uma
pessoa real fica em `<dados>`, junto com o corpus: o perfil vem dos comentários
dela e cita código interno.

## Plataformas de código

A MR pode vir do GitLab, do GitHub ou de um Gitea/Forgejo. O `ri-fetch-mr` entrega `mr.json`, `discussions.json` e `changes.json` sempre no mesmo formato, e o roteador, os scanners e os agentes não sabem de onde ela veio.

| | GitLab | GitHub | Gitea/Forgejo |
|---|---|---|---|
| Referência | `…/-/merge_requests/18` | `…/pull/18` | `…/pulls/18` |
| Só o número, dentro do repositório | sim | sim | sim, com o host mapeado se for servidor próprio |
| Acesso | `glab` | `gh`, ou token em arquivo | token em arquivo |
| Conversas de linha | threads da API | resposta ligada ao comentário de origem | comentários no mesmo arquivo e linha |
| Thread resolvida | sim | só com credencial | sim |
| Status da pipeline | sim | check runs e status do commit | status do commit |
| `version:` e achados de segurança da pipeline | sim | não | não |
| Coleta para persona | eventos da pessoa | busca de PRs comentados ou revisados | repositórios indicados em `scope:` |

Aprovação e pedido de mudança entram como nota de sistema nas três, e a revisão não os trata como comentário.

## Várias MRs juntas

Uma mudança que se divide em duas MRs (back e front, aplicação e pipeline) pode ser revisada em conjunto: `mr:<a> mr:<b>`. Continua sendo uma revisão por MR, com `review.md` próprio. O `ri link` liga as execuções antes do roteamento, e cada uma passa a ter:

- o resumo e o diff da outra, copiados para `related/` dentro da própria pasta;
- o checkout da outra MR no lugar do clone vizinho daquele projeto. Sem isso, a revisão leria o repositório vizinho no estado em que ele está no disco, que não é o que a outra MR propõe;
- as regras de contrato e de dependência entre repositórios (`RI-CTR-001`, `RI-OPS-001`) como candidatas, se a persona der peso a elas.

O comentário fica ancorado no diff da MR em revisão e cita a outra como evidência. O que é problema só da outra fica para a revisão dela, e o `ri validate` acusa um comentário em arquivo que só a outra altera. Uma execução não lê a saída da outra, então a ordem não muda o resultado. O custo é o de uma revisão por MR.

## Scanners

Os achados de scanner são o ponto de partida da revisão. Fontes, todas unificadas em `scan.json`:

| Fonte | O que traz | Quando roda |
|---|---|---|
| Pipeline da MR no GitLab | SAST, detecção de segredos, dependências, container e DAST que o CI já rodou, comparados com a branch de destino | sempre que a MR tem pipeline. Só no GitLab |
| Semgrep local | pacotes do registry por linguagem + `rules/semgrep/` deste repo | sempre |
| Gitleaks | segredos nos arquivos que a MR toca (valor omitido no relatório) | sempre |
| Trivy | vulnerabilidades de dependência | quando a MR mexe em manifesto e a pipeline não tem dependency scanning |
| ZAP baseline | alertas passivos de runtime | com `target:` ou com o projeto em `<dados>/targets.yaml` |
| SonarQube | issues do PR | quando a sessão tem o MCP do Sonar |

Cada achado recebe um escopo: `linha_nova`, `arquivo_tocado`, `novo_na_mr`, `runtime` ou `ja_existia`.
Os quatro primeiros exigem disposição na revisão (confirmado, falso positivo com a linha que prova,
ou fora do escopo). `ri validate` falha se algum ficar sem resposta, um achado confirmado não é
cortado pelo teto de comentários, e o `review.md` traz sempre a seção "Achados dos scanners",
inclusive com as fontes que não rodaram e por quê. O que já existia antes da MR entra como contexto.

## Modo sandbox

O texto de uma MR (título, descrição, diff, comentários) é escrito por terceiros. No modo padrão os
agentes que leem isso rodam na sua sessão. No modo sandbox, o que precisa de credencial (clone, fetch,
scanners) roda antes, no host, e a fase com modelo roda isolada:

- cada etapa é um `claude -p --restricted` com apenas `Read`, `Grep`, `Glob` e `Write`: sem Bash, sem WebFetch, sem subagentes, sem MCP, sem hooks nem settings do usuário;
- leitura só do checkout da MR, dos repositórios vizinhos e das regras; da persona, só uma cópia de `persona.yaml` e `voice.md` (`examples.yaml`, `analysis.md` e as outras personas ficam fora do alcance); escrita só na pasta da execução; `.env`, chaves e credenciais negados mesmo dentro desses diretórios;
- quem decide a ordem e o modelo de cada etapa é um script, não um LLM.

Isso descreve o provider padrão, `claude`. Com `--provider`, outro agente de linha de comando executa as etapas e o isolamento passa a ser o que ele oferece. Veja [outros agentes](instalacao.md#outros-agentes).

| Modo | Como isola | Autenticação |
|---|---|---|
| `native` | Modo restrito do Claude Code no host. É uma regra de permissão, não uma fronteira de sistema operacional | o login atual |
| `container` | Container sem privilégios, sistema de arquivos só leitura, rede interna cuja única saída é um proxy que só libera `api.anthropic.com`, `claude.ai` e `platform.claude.com` | token de `claude setup-token` em `~/.config/review-impersonate/oauth-token` (chmod 600) ou `CLAUDE_CODE_OAUTH_TOKEN` |

```bash
ri sandbox build      # uma vez: imagens, rede e proxy
ri sandbox run <dados>/runs/<slug> <usuario> --mode container
ri sandbox stop       # remove o proxy e a rede
```

Limite conhecido: os repositórios vizinhos entram montados para leitura, então o modelo ainda lê o
código deles. Arquivos `.env`, `*.pem`, `*.key` e `credentials*.json` são negados por regra.

## Limites

- **É uma simulação.** O texto imita o estilo de alguém a partir dos comentários dele; não representa a opinião dele sobre a MR. Vale avisar a pessoa de que o perfil existe.
- **Não publica.** Para usar um ponto, copie e poste com as suas palavras.
- **Só afirma o que leu.** O que depende de produção, de outro time ou de runtime sai como pergunta.
- **O corpus tem texto de colegas.** Fica em `<dados>/corpus/`, fora do repositório. Não publique essa pasta.
- **DAST é passivo e precisa de um alvo.** `ri-dast` recusa host que não pareça local/dev/stg; sem alvo, o relatório registra que não rodou.
- **Fora da v1:** revisor automático no servidor e DAST ativo. Ver [arquitetura](arquitetura.md).
