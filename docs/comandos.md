# Comandos

[← Documentação](README.md)

O plugin tem duas skills, usadas dentro do Claude Code, e um conjunto de comandos de terminal que fazem as etapas sem modelo.

## Skills

O nome muda conforme a instalação:

| Instalação | Revisar | Criar persona |
|---|---|---|
| Plugin | `/review-impersonate:review-impersonate` | `/review-impersonate:review-persona-build` |
| Clone com `install.sh` | `/review-impersonate` | `/review-persona-build` |

Os exemplos abaixo usam a forma curta.

### `/review-impersonate`

```
/review-impersonate [as:<usuario>] mr:<url|número> [mr:<outra>…] [sandbox:native|container] [provider:<nome>] [target:<url>] [version:<n>] [-- <pedido>]
```

| Argumento | O que faz |
|---|---|
| `mr:<url>` | URL da merge request (GitLab) ou do pull request (GitHub, Gitea/Forgejo). Obrigatório. |
| `mr:<número>` | Só o número (`mr:18`, `mr:!18` ou `mr:#18`), de dentro do repositório. A plataforma e o projeto saem do remoto do git. |
| `mr:<a> mr:<b>` | MRs que andam juntas (back e front, aplicação e pipeline). Uma revisão por MR, e cada uma enxerga o diff e o código da outra. Não combina com `version:` nem `target:`. |
| `as:<usuario>` | Persona a simular. Sem ele, usa `padrao`: todas as regras com o mesmo peso e voz neutra. |
| `sandbox:native` | Roda a fase com modelo isolada, sem Bash e sem rede, com o seu login atual. |
| `sandbox:container` | O mesmo dentro de um container, sem credencial da plataforma de código. Veja [instalação](instalacao.md#modo-container). |
| `provider:<nome>` | No modo sandbox, troca o agente que executa as etapas com modelo. O padrão é `claude` |
| `target:<url>` | Liga o DAST passivo contra um ambiente local, de dev ou de stg. |
| `version:<n>` | Revisa a N-ésima versão da MR (1 = como foi aberta), sem os comentários feitos depois dela e com a descrição que a MR tinha na época, quando o GitLab guarda esse histórico. Serve para comparar com a revisão real. Só existe no GitLab. |
| `-- <pedido>` | Texto livre para esta revisão: o que olhar com mais cuidado, o que ignorar, contexto. |

Exemplos:

```
/review-impersonate mr:https://gitlab.com/grupo/projeto/-/merge_requests/42
/review-impersonate as:nome.sobrenome mr:https://gitlab.com/grupo/projeto/-/merge_requests/42 sandbox:container
/review-impersonate as:nome.sobrenome mr:https://gitlab.com/grupo/projeto/-/merge_requests/42 -- foca no retry e no tratamento de erro
/review-impersonate mr:https://github.com/dono/repo/pull/42
/review-impersonate mr:42
/review-impersonate mr:https://gitlab.com/grupo/back/-/merge_requests/42 mr:https://gitlab.com/grupo/front/-/merge_requests/17
```

A resposta traz o veredito simulado, cada comentário com `arquivo:linha`, o resumo dos scanners e o caminho do `review.md`.

### `/review-persona-build`

```
/review-persona-build user:<usuario> [forge:gitlab|github|gitea] [host:<host>] [scope:<filtro>] [refresh]
```

Coleta os comentários da pessoa na plataforma, classifica contra o catálogo e escreve o perfil. Sem `forge:`, vale a plataforma do repositório atual ou a padrão. O passo a passo está em [personas](personas.md).

## Terminal

O comando principal se chama `review-impersonate`, e `ri` é o atalho dele. Onde encontrá-los:

| Situação | Como chamar |
|---|---|
| Clone, depois do `./install.sh` | `ri check` ou `review-impersonate check`, de qualquer pasta. O script liga os comandos em `~/.local/bin` |
| Clone, sem instalar | `bin/ri check`, a partir da pasta do repositório |
| Plugin | Dentro da sessão do Claude Code, peça para rodar `review-impersonate check`. Os comandos do plugin não ficam disponíveis no seu terminal |

O Ruby instala uma ferramenta que também se chama `ri`. Se ela existir na sua máquina, o `install.sh` não cria o atalho e avisa: use `review-impersonate`. Os exemplos abaixo usam `ri` por ser mais curto.

Em todos eles, `<run>` é a pasta de uma execução, que o `ri-fetch-mr` imprime na última linha.

### Preparar uma revisão

| Comando | O que faz |
|---|---|
| `ri-fetch-mr <url-da-mr> [--version N]` | Cria a pasta da execução com metadados, diff, threads e um checkout do código |
| `ri-pipeline-scans <run>` | Baixa os achados de segurança da pipeline da MR e da branch de destino |
| `ri-sast <run>` | Roda Semgrep e Gitleaks; Trivy se a MR mexe em manifesto e a pipeline não cobre |
| `ri-dast <run> [url-alvo]` | ZAP passivo; sem URL, usa o alvo do projeto em `targets.yaml` |
| `ri scan <run>` | Junta todos os scanners em `scan.json` |
| `ri route <run> <persona>` | Escolhe as regras que se aplicam ao diff e monta o plano de modelos |

### Rodar a fase com modelo fora do Claude Code

| Comando | O que faz |
|---|---|
| `ri sandbox build` | Cria as imagens, a rede interna e o proxy do modo container |
| `ri sandbox run <run> <persona> [--provider <nome>] [--mode native\|container] [--humanize]` | Roda triagem, investigação, conselho e redação. Com `claude` o padrão é `container`; com outro agente, `native` |
| `ri providers` | Lista os agentes que podem executar as etapas, se estão instalados e que isolamento oferecem |
| `ri sandbox stop` | Remove o proxy e a rede |
| `ri validate <run>` | Confere a saída dos agentes contra os modelos de dados |
| `ri link <run> <run>…` | Liga as execuções de MRs enviadas juntas: cada uma recebe o resumo, o diff e o checkout das outras |

Uma revisão inteira pelo terminal:

```bash
RUN="$(ri-fetch-mr "https://gitlab.com/grupo/projeto/-/merge_requests/42" | tail -1)"
ri-pipeline-scans "$RUN" && ri-sast "$RUN" && ri-dast "$RUN"
ri scan "$RUN" && ri route "$RUN" padrao     # com duas MRs: ri link "$RUN_A" "$RUN_B" antes do route
ri sandbox run "$RUN" padrao --mode container --humanize
```

### Personas

| Comando | O que faz |
|---|---|
| `ri check` | Valida o catálogo e lista as personas instaladas |
| `ri-collect <usuario> [--forge <tipo>] [--host <host>] [--scope <filtro>] [--name <pasta>] [--refresh]` | Baixa os comentários que a pessoa fez em MRs ou pull requests |
| `ri stats <usuario> [--json]` | Números do que foi coletado |
| `ri export <usuario> [--mode share\|internal] [--out <pasta>]` | Gera o pacote da persona |
| `ri import <pacote> [--force]` | Instala a persona de um pacote |

### Plataformas de código

| Comando | O que faz |
|---|---|
| `ri forge list` | Hosts conhecidos, o tipo de cada um e de onde sai a credencial |
| `ri forge add <host> <gitlab\|github\|gitea> [--api <url>]` | Mapeia um servidor próprio, para `mr:<número>` funcionar nos repositórios dele |
| `ri forge default [<tipo>]` | Mostra ou define a plataforma usada quando nada no comando ou na pasta diz qual é |
| `ri forge resolve <url\|número>` | Mostra como uma referência é entendida: tipo, host, projeto e número |

### Utilidades

| Comando | O que faz |
|---|---|
| `ri paths [--persona <usuario>]` | Mostra onde ficam o código e os dados |
| `ri db init \| load-rules \| load-corpus <usuario> \| load-run <run>` | Carrega o banco DuckDB local |
| `ri db similar <usuario> "<texto>"` | Busca comentários reais parecidos com um texto |
| `ri db sql "<consulta>"` | Consulta livre no banco |
| `ri-clean <run> \| --all` | Remove os checkouts criados nos seus clones |

## Variáveis de ambiente

| Variável | Padrão | Para quê |
|---|---|---|
| `RI_DATA` | `~/.local/share/review-impersonate` | Pasta dos seus dados: personas, execuções, comentários coletados, banco |
| `RI_REPO_ROOTS` | `~/.workspace/gitlab` | Onde procurar os clones locais, separados por `:`. O repositório da pasta atual é olhado antes |
| `RI_LOCAL_EXTRA` | `auto` | `always` ou `never` para o Trivy local |
| `RI_DAST_ALLOW_PROD` | `0` | `1` libera o DAST contra host que não pareça local, dev ou stg |
| `RI_PROVIDER` | `claude` | Agente padrão do `ri sandbox run` |
| `RI_UV_KEEP_INDEXES` | `0` | `1` mantém os registros de pacotes do seu ambiente. Por padrão os comandos usam só o PyPI |
| `CLAUDE_CODE_OAUTH_TOKEN` | arquivo | Token do modo container, no lugar do arquivo `oauth-token` |
