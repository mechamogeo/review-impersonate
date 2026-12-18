# Instalação

[← Documentação](README.md)

## Requisitos

| Ferramenta | Para quê |
|---|---|
| [Claude Code](https://claude.com/product/claude-code) | Roda as skills e os agentes |
| `glab`, autenticado | Lê a MR, as threads e os achados da pipeline no GitLab |
| `git` e `jq` | Checkout do código da MR e tratamento das respostas da API |
| `docker` | Scanners (Semgrep, Gitleaks, Trivy, ZAP) e o modo container |
| [`uv`](https://docs.astral.sh/uv/) | Roda a parte em Python; ele baixa o Python e as dependências sozinho |

O `glab` precisa enxergar os projetos que você vai revisar. Para o DAST com alvos salvos em arquivo, o `python3` do sistema precisa do PyYAML.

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

O script liga as skills e os agentes em `~/.claude` por symlink, instala as dependências com `uv sync` e valida o catálogo. Nesse modo as skills não têm prefixo: `/review-impersonate` e `/review-persona-build`. Para atualizar, `git pull`. Para desfazer, `./install.sh --remove`.

Escolha um dos dois modos. Com o plugin e o clone ligados ao mesmo tempo, as skills e os agentes aparecem duplicados.

## Primeira revisão

```
/review-impersonate mr:https://gitlab.com/<grupo>/<projeto>/-/merge_requests/<iid>
```

Sem `as:`, a revisão usa o perfil neutro, que já vem instalado. Para simular uma pessoa, [crie ou importe uma persona](personas.md).

A ferramenta procura um clone local do projeto em `~/.workspace/gitlab`. Mude com `RI_REPO_ROOTS=dir1:dir2`. Sem clone, a revisão roda só sobre o diff e perde o que depende de achar chamadores em outros arquivos.

## Onde ficam os seus dados

O código não guarda nada de quem usa. Personas, comentários coletados, execuções, banco e alvos de DAST ficam em `$RI_DATA`, que por padrão é `~/.local/share/review-impersonate`. Essa pasta sobrevive a atualizações do plugin.

```bash
ri paths      # mostra todos os caminhos
```

Com o plugin, peça ao Claude para rodar `ri paths` dentro da sessão. Num clone, use `bin/ri paths`.

## Scanners

As imagens do Docker são baixadas no primeiro uso. Para adiantar, a partir de um clone:

```bash
docker compose --profile scanners pull
```

Para o DAST rodar sempre num projeto, copie `targets.example.yaml` para `<dados>/targets.yaml` e cadastre a URL de um ambiente seu de dev ou stg.

## Modo container

No modo `sandbox:container`, a fase com modelo roda num container sem credencial do GitLab, com o sistema de arquivos só para leitura e saída de rede apenas para a Anthropic. Ele usa a sua assinatura do Claude por um token próprio:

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

O review-impersonate foi feito para o Claude Code. A fase com modelo usa os subagentes `ri-*` e o comando `claude -p`. Outro agente consegue carregar as skills e rodar os scripts, mas não substitui o Claude Code nessa fase.

O caminho que funciona com qualquer agente é pedir a ele que rode a revisão pelo terminal. Os comandos são shell comum, e o `ri sandbox run` chama o Claude Code por baixo, então ele precisa estar instalado e logado:

```bash
RUN="$(bin/ri-fetch-mr "<url-da-mr>" | tail -1)"
bin/ri-pipeline-scans "$RUN" && bin/ri-sast "$RUN" && bin/ri-dast "$RUN"
bin/ri scan "$RUN" && bin/ri route "$RUN" padrao
bin/ri sandbox run "$RUN" padrao --mode native --humanize
```

O repositório também traz um `plugin.json` na raiz, no formato portátil do [Agent Plugins](https://agent-plugins.org/) (versão 1.1.0 da especificação). Esse formato cobre skills, servidores MCP e hooks. Um cliente compatível encontra as duas skills em `skills/`, mas os subagentes e os comandos de `bin/` ficam fora do que a especificação define.

Para carregar as skills em outro agente, faça o clone, rode `./install.sh` e ligue a pasta da skill ao agente. A tabela abaixo vem da documentação de cada um e **não foi testada** neste projeto:

| Agente | Como a documentação dele manda ligar uma skill |
|---|---|
| Vários (convenção comum) | Symlink de `skills/review-impersonate` em `~/.agents/skills/` |
| Codex CLI | Lê `~/.agents/skills/`; aceita symlink |
| Gemini CLI | `gemini skills link <caminho-da-skill>` |
| OpenCode | `"skills": ["<clone>/skills"]` no `opencode.json`, ou `~/.agents/skills/` |
| GitHub Copilot CLI | `copilot plugin install <url-git>`, que lê a pasta `.claude-plugin/` |

O que não acompanha a skill fora do Claude Code:

- **Os subagentes.** As definições em `agents/` são do Claude Code. Use a forma pelo terminal mostrada acima.
- **Os argumentos.** `as:`, `mr:` e os demais chegam pela variável `$ARGUMENTS` do Claude Code. Em outro agente, escreva o pedido por extenso.
- **O caminho dos scripts.** Fora do Claude Code a skill encontra o clone pelo symlink que o `install.sh` cria em `~/.claude/skills/`. Por isso o `install.sh` é necessário mesmo sem usar o Claude Code para conversar.
