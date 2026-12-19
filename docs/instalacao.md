# Instalação

[← Documentação](README.md)

## Requisitos

| Ferramenta | Para quê |
|---|---|
| [Claude Code](https://claude.com/product/claude-code) | Roda as skills e os agentes |
| `glab` ou `gh`, autenticado | Lê a MR ou o pull request e as threads. `glab` no GitLab, `gh` no GitHub. Veja [plataformas](#plataformas-de-código) |
| `git` e `jq` | Checkout do código da MR e tratamento das respostas da API |
| `docker` | Scanners (Semgrep, Gitleaks, Trivy, ZAP) e o modo container |
| [`uv`](https://docs.astral.sh/uv/) | Roda a parte em Python; ele baixa o Python e as dependências sozinho |

A CLI precisa enxergar os projetos que você vai revisar. Para o DAST com alvos salvos em arquivo, o `python3` do sistema precisa do PyYAML.

## Como plugin do Claude Code

O plugin ainda não está no marketplace oficial da Anthropic. Isso não impede a instalação: no Claude Code, qualquer repositório git com um arquivo `.claude-plugin/marketplace.json` funciona como marketplace, e este repositório é o seu próprio. A instalação tem dois passos: adicionar o repositório como marketplace e instalar o plugin a partir dele.

### 1. Adicionar o repositório como marketplace

Numa sessão do Claude Code, use uma das formas:

```
/plugin marketplace add mechamogeo/review-impersonate
/plugin marketplace add https://github.com/mechamogeo/review-impersonate.git
/plugin marketplace add https://gitlab.com/mechamogeo/review-impersonate.git
/plugin marketplace add git@gitlab.com:mechamogeo/review-impersonate.git
```

| Forma | Quando usar |
|---|---|
| `dono/repositorio` | Atalho, vale só para o GitHub |
| URL `https://….git` | GitHub, GitLab ou outro servidor git. Escreva o `https://`: um endereço sem ele é lido como atalho do GitHub |
| `git@servidor:caminho.git` | Acesso por SSH |
| `./pasta` | Um clone local. O caminho relativo começa com `./` ou `../` |

Para fixar um branch ou uma tag, acrescente `#<ref>` no fim, por exemplo `…/review-impersonate.git#main`.

Pelo terminal, fora da sessão, o comando é o mesmo com `claude` na frente:

```bash
claude plugin marketplace add https://gitlab.com/mechamogeo/review-impersonate.git
```

### 2. Instalar o plugin

```
/plugin install review-impersonate@review-impersonate
```

O nome antes do `@` é o do plugin. O de depois é o do marketplace, que vem do campo `name` do `marketplace.json` e aqui é igual. No Claude Code 2.1.275 ou mais novo, os dois passos cabem num comando:

```
/plugin install review-impersonate --marketplace mechamogeo/review-impersonate
```

Abra uma sessão nova depois de instalar. As skills aparecem com o prefixo do plugin:

```
/review-impersonate:review-impersonate mr:<url>
/review-impersonate:review-persona-build user:<usuario>
```

### Repositório privado

O Claude Code chama o git sem interação, então ele usa a credencial que o seu git já tem e nunca pergunta senha.

- **SSH**: a chave precisa funcionar sem pedir a senha dela na hora.
- **HTTPS no GitHub**: `gh auth login` e depois `gh auth setup-git`.
- **HTTPS no GitLab**: um credential helper do git que já guarde a credencial.

Se `git clone` do mesmo endereço funciona no seu terminal sem perguntar nada, a instalação também funciona.

### Para o time inteiro

Para deixar o marketplace registrado num projeto, de modo que quem abrir o repositório já o encontre:

```bash
claude plugin marketplace add https://gitlab.com/mechamogeo/review-impersonate.git --scope project
claude plugin install review-impersonate@review-impersonate --scope project
```

Com `--scope project`, a configuração vai para o `.claude/settings.json` do projeto, que pode ser versionado.

### Atualizar

```
/plugin marketplace update review-impersonate
```

```bash
claude plugin update review-impersonate@review-impersonate
```

O primeiro comando busca a lista nova no repositório e o segundo atualiza o plugin instalado. Uma versão nova só chega quando o número em `plugin.json` sobe. A atualização automática vem desligada para marketplaces de terceiros; para ligar, abra `/plugin` e vá em Marketplaces.

### Remover

```
/plugin uninstall review-impersonate@review-impersonate
/plugin marketplace remove review-impersonate
```

Remover o marketplace também desinstala os plugins dele. Os seus dados em `$RI_DATA` não são apagados.

## A partir de um clone

```bash
git clone https://github.com/mechamogeo/review-impersonate.git
cd review-impersonate
./install.sh
```

O script liga as skills e os agentes em `~/.claude` por symlink, liga os comandos (`review-impersonate`, o atalho `ri` e os `ri-*`) em `~/.local/bin`, instala as dependências com `uv sync` e valida o catálogo. Para os comandos irem para outra pasta, defina `RI_BIN_DIR`. Nesse modo as skills não têm prefixo: `/review-impersonate` e `/review-persona-build`. Para atualizar, `git pull`. Para desfazer, `./install.sh --remove`.

Escolha um dos dois modos. Com o plugin e o clone ligados ao mesmo tempo, as skills e os agentes aparecem duplicados.

## Registros privados de pacotes

O projeto só usa pacotes públicos do PyPI, nas versões travadas em `uv.lock`. Algumas empresas configuram o `uv` ou o `pip` com um registro privado extra, por variável de ambiente (`UV_EXTRA_INDEX_URL`, `PIP_EXTRA_INDEX_URL`) ou por arquivo de configuração. Os comandos do review-impersonate ignoram essas configurações e falam só com o PyPI. Sem isso, a primeira instalação consulta o registro privado e falha para quem não tem acesso a ele.

Se você depende de um espelho interno do PyPI e quer manter os seus índices, defina `RI_UV_KEEP_INDEXES=1`.

Não apague o `uv.lock` para contornar um erro de instalação: sem ele o `uv` resolve tudo de novo e consulta todos os registros configurados, inclusive o privado.

## Primeira revisão

```
/review-impersonate mr:https://gitlab.com/<grupo>/<projeto>/-/merge_requests/<iid>
```

De dentro do repositório, `mr:<número>` basta. Sem `as:`, a revisão usa o perfil neutro, que já vem instalado. Para simular uma pessoa, [crie ou importe uma persona](personas.md).

A ferramenta procura um clone local do projeto na pasta atual e depois em `~/.workspace/gitlab`. Mude as raízes com `RI_REPO_ROOTS=dir1:dir2`. Sem clone, a revisão roda só sobre o diff e perde o que depende de achar chamadores em outros arquivos.

## Plataformas de código

A revisão e a coleta de comentários funcionam em GitLab, GitHub e Gitea/Forgejo. A ferramenta só lê.

| Plataforma | Como autentica | Sem credencial |
|---|---|---|
| GitLab | `glab` autenticado no host | lê projeto público |
| GitHub | `gh` autenticado | lê repositório público, com limite baixo de chamadas e sem saber quais threads estão resolvidas |
| Gitea/Forgejo | token num arquivo, veja abaixo | lê repositório público |

Onde não há CLI autenticada, o token pode ficar num arquivo com o nome do host, legível só por você:

```bash
mkdir -p ~/.config/review-impersonate/tokens
( umask 077; read -rs 'T?cole o token e dê Enter: ' && printf '%s\n' "$T" > ~/.config/review-impersonate/tokens/codeberg.org )
```

Um token só de leitura basta. Ele não vai em variável de ambiente, porque as etapas com modelo herdam o ambiente.

`gitlab.com`, `github.com`, `codeberg.org` e `gitea.com` já são conhecidos. Uma URL completa funciona em qualquer servidor, porque o caminho diz a plataforma. Para usar só o número (`mr:18`) num servidor próprio, mapeie o host uma vez:

```bash
ri forge add git.suaempresa.com gitea
ri forge list
```

A plataforma padrão vale quando nada no comando ou na pasta diz qual é, como na coleta de uma persona fora de um repositório. Ela é detectada no primeiro uso se só uma das CLIs estiver instalada. Para definir: `ri forge default github`, ou `./install.sh --forge github` na instalação por clone.

Fora do GitLab ainda não há `version:` nem leitura dos achados de segurança da pipeline; os scanners locais cobrem o diff.

## Onde ficam os seus dados

O código não guarda nada de quem usa. Personas, comentários coletados, execuções, banco e alvos de DAST ficam em `$RI_DATA`, que por padrão é `~/.local/share/review-impersonate`. Essa pasta sobrevive a atualizações do plugin.

```bash
ri paths      # mostra todos os caminhos
```

Com o plugin, peça ao Claude para rodar `review-impersonate paths` dentro da sessão. Num clone sem `install.sh`, use `bin/ri paths`.

## Scanners

As imagens do Docker são baixadas no primeiro uso. Para adiantar, a partir de um clone:

```bash
docker compose --profile scanners pull
```

Para o DAST rodar sempre num projeto, copie `targets.example.yaml` para `<dados>/targets.yaml` e cadastre a URL de um ambiente seu de dev ou stg.

## Modo container

No modo `sandbox:container`, a fase com modelo roda num container sem credencial da plataforma de código, com o sistema de arquivos só para leitura e saída de rede apenas para a Anthropic. Ele usa a sua assinatura do Claude por um token próprio:

```bash
claude setup-token
mkdir -p ~/.config/review-impersonate
( umask 077; read -rs 'T?cole o token e dê Enter: ' && printf '%s\n' "$T" > ~/.config/review-impersonate/oauth-token )
```

O `read` acima é do zsh; no bash use `read -rsp 'cole o token: ' T`. Escrever o token com `echo` deixa o valor no histórico do shell. Também dá para exportar `CLAUDE_CODE_OAUTH_TOKEN` no lugar do arquivo.

```bash
ri sandbox build     # uma vez: imagens, rede interna e proxy
```

## Outros agentes

A fase com modelo roda no Claude Code por padrão e também em outros agentes de linha de comando. Quem executa cada etapa é um **provider**: um agente de linha de comando, com o comando dele, os modelos dele e o isolamento que ele oferece.

```bash
ri providers      # lista os providers, se o comando está instalado e que isolamento cada um dá
```

| Provider | Comando | Situação |
|---|---|---|
| `claude` | `claude -p` | Padrão. Testado. O único com modo container |
| `codex` | `codex exec` | Experimental: montado pela documentação, não testado |
| `gemini` | `gemini -p` | Experimental: montado pela documentação, não testado |
| `opencode` | `opencode run` | Experimental: montado pela documentação, não testado |
| `copilot` | `copilot -p` | Experimental: montado pela documentação, não testado |

Uma revisão inteira com outro agente, pelo terminal:

```bash
RUN="$(bin/ri-fetch-mr "<url-da-mr>" | tail -1)"
bin/ri-pipeline-scans "$RUN" && bin/ri-sast "$RUN" && bin/ri-dast "$RUN"
bin/ri scan "$RUN" && bin/ri route "$RUN" padrao
bin/ri sandbox run "$RUN" padrao --provider codex --allow-shell --humanize
```

A escada é a mesma: o modelo pequeno faz triagem e investigação, o médio confere e redige, e o grande só entra se sobrar um ponto bloqueante. Cada provider diz qual modelo dele ocupa cada degrau.

### Isolamento

O texto de uma MR é escrito por terceiros, então importa o que o agente consegue fazer enquanto lê.

- Com `claude`, cada etapa roda sem shell e sem rede, e o modo container acrescenta uma fronteira de sistema operacional.
- Com os outros, vale o que o próprio agente oferece. O `ri providers` e o relatório de cada execução dizem qual é o nível.
- Um provider que não consegue desligar o shell, ou que ainda não foi testado, só roda com `--allow-shell`. Use quando confiar na origem da MR. Depois de validar o comando no seu ambiente, marque `tested: true` no seu `providers.yaml`.
- O modo container não existe para os outros providers: a imagem, a rede com saída restrita e o token são do Claude Code.

### Ajustar ou criar um provider

Os comandos prontos ficam em [`providers/presets.yaml`](../providers/presets.yaml). Como flags e nomes de modelo mudam entre versões, o esperado é que você ajuste. Crie `<dados>/providers.yaml`: ele tem o mesmo formato e ganha do arquivo do repositório campo a campo.

```yaml
providers:
  codex:                       # ajusta só os modelos do preset
    models: {haiku: modelo-pequeno, sonnet: modelo-medio, opus: modelo-grande}

  meu-agente:                  # um provider novo
    description: Meu agente interno
    command: [meu-agente, --modelo, "{model}", "{read_dirs}", "{prompt}"]
    read_dir_args: [--ler, "{dir}"]
    models: {haiku: pequeno, sonnet: medio, opus: grande}
    isolation: sandbox-do-agente
    allows_shell: false
    tested: true               # só depois de rodar de verdade
```

O processo roda com a pasta da execução como diretório atual. Ele precisa ler as pastas indicadas e gravar os arquivos pedidos nessa pasta; o orquestrador confere cada arquivo e pede uma segunda tentativa quando a saída vem inválida. Para o agente saber em que etapa está, o ambiente traz `RI_STEP`, `RI_RUN_DIR` e `RI_MODEL_TIER`.

### Carregar as skills em outro agente

O repositório traz um `plugin.json` na raiz, no formato portátil do [Agent Plugins](https://agent-plugins.org/) (versão 1.1.0 da especificação), que cobre skills, servidores MCP e hooks. Um cliente compatível encontra as duas skills em `skills/`. Os subagentes e os comandos de `bin/` ficam fora do que a especificação define, e por isso a skill instrui um agente que não seja o Claude Code a usar o `ri sandbox run` com o provider dele.

Para ligar a skill, faça o clone, rode `./install.sh` e siga a documentação do seu agente. A tabela abaixo vem da documentação de cada um e **não foi testada** neste projeto:

| Agente | Como a documentação dele manda ligar uma skill |
|---|---|
| Vários (convenção comum) | Symlink de `skills/review-impersonate` em `~/.agents/skills/` |
| Codex CLI | Lê `~/.agents/skills/`; aceita symlink |
| Gemini CLI | `gemini skills link <caminho-da-skill>` |
| OpenCode | `"skills": ["<clone>/skills"]` no `opencode.json`, ou `~/.agents/skills/` |
| GitHub Copilot CLI | `copilot plugin install <url-git>`, que lê a pasta `.claude-plugin/` |

Duas coisas não acompanham a skill fora do Claude Code:

- **Os argumentos.** `as:`, `mr:` e os demais chegam pela variável `$ARGUMENTS` do Claude Code. Em outro agente, escreva o pedido por extenso.
- **O caminho dos scripts.** A skill encontra o clone pelo symlink que o `install.sh` cria em `~/.claude/skills/`. Por isso o `install.sh` é necessário mesmo sem usar o Claude Code para conversar.
