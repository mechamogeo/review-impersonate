# Contribuindo

Obrigado pelo interesse. Este é um projeto pequeno, mantido no tempo livre, então mudanças pequenas e bem explicadas têm mais chance de entrar.

## O que ajuda mais

- **Correções de bug**, com o comando que reproduz o problema.
- **Regras novas para o catálogo**, quando descrevem um ponto de revisão que se repete.
- **Regras do Semgrep** para a parte do catálogo que cabe em padrão sintático.
- **Documentação** que ficou errada ou confusa.

Para uma funcionalidade nova, abra uma issue no [GitHub](https://github.com/mechamogeo/review-impersonate/issues) antes de escrever código.

## O que não entra no repositório

O projeto lida com comentários de pessoas reais e com código de empresas. Por isso:

- **Nenhuma persona de pessoa real.** Só `personas/_template/` e `personas/padrao/` são versionados.
- **Nenhum comentário coletado, execução ou banco.** Tudo isso mora em `$RI_DATA`, fora do repositório.
- **Nenhum nome de pessoa, projeto, classe ou host interno**, em código, regra, teste ou documentação.
- **Nenhum segredo.** Nem em exemplo.

Uma regra do catálogo descreve o ponto em termos genéricos. Os exemplos com MRs reais ficam no `examples.yaml` da persona, na sua máquina.

## Ambiente

Precisa de `uv`, `git`, `jq`, `docker` e da CLI da plataforma que for testar (`glab` ou `gh`).

```bash
git clone https://github.com/mechamogeo/review-impersonate.git
cd review-impersonate
uv sync
./install.sh        # opcional: liga as skills e os agentes ao seu Claude Code
```

Para não misturar testes com os seus dados, aponte `RI_DATA` para uma pasta vazia:

```bash
export RI_DATA="$(mktemp -d)"
```

## Antes de abrir a mudança

```bash
uv run ruff format src && uv run ruff check src
uv run ty check src
uv run pytest
bin/ri check
for s in bin/*; do bash -n "$s"; done
claude plugin validate . --profile directory --strict
```

Todos precisam passar. Se a mudança mexe em exportação ou importação, rode também `bin/ri export` e `bin/ri import` numa pasta de dados vazia e confira que a persona volta igual.

## Como adicionar uma regra

As regras ficam em `rules/catalog/<grupo>.yaml`:

```yaml
- id: RI-RES-005              # prefixo do grupo + próximo número livre
  name: Nome curto do ponto
  kind: investigation          # investigation | pattern | process
  severity: major              # blocker | major | minor | info
  when:                        # quando o roteador seleciona a regra
    paths: ["*.java"]
    added: ['regex nas linhas adicionadas']
  check: |                     # o que o investigador deve conferir no código
    1. ...
  ask: "A pergunta a fazer quando não dá para confirmar lendo o código"
```

- O `check` é um roteiro: diga o que abrir e o que procurar, não a conclusão.
- O `ask` é uma pergunta, porque a revisão só afirma o que leu.
- Rode `bin/ri check` e acrescente a regra, com peso 3, em `personas/padrao/persona.yaml`.

O formato completo está em [como funciona](docs/como-funciona.md).

## Como adicionar ou corrigir um provider

Os comandos dos agentes além do Claude Code ficam em `providers/presets.yaml`. Todos nasceram da documentação e estão marcados `tested: false`.

- Se você usa um desses agentes e o comando precisa de ajuste, a correção é bem-vinda. Diga a versão do agente e cole o relatório do `ri sandbox run`.
- `tested: true` só entra quando alguém rodou uma revisão inteira com aquele provider. Até lá o comando exige `--allow-shell`.
- Use `allows_shell: true` sempre que o comando não conseguir esconder o shell do agente. O campo `isolation` descreve o que o comando garante, não o que se espera dele.
- `uv run pytest` roda a escada inteira com um agente falso (`tests/stub_agent.py`) e confere que todo preset tem comando e os três degraus de modelo.

## Código

- Python com `pydantic` para tudo que é lido ou gravado em disco.
- `ruff` com linha de 120 colunas e `ty` sem erros.
- O `bin/ri` e o `install.sh` chamam o `uv` ignorando índices de pacotes do ambiente (`--no-config`, `--default-index` do PyPI e as variáveis `UV_*`/`PIP_*` de índice removidas). Não tire isso: é o que impede a instalação de depender de um registro privado.
- Os scripts em `bin/` são bash com `set -euo pipefail`. `bin/review-impersonate` e `bin/ri` são o mesmo comando; o nome longo existe porque o Ruby também tem um `ri`.
- Código lê de `root()` e dados do usuário de `data_root()` (`src/review_impersonate/paths.py`). Nada do usuário é gravado na pasta do código.
- Plataforma de código nova é uma classe em `src/review_impersonate/forges/`, registrada em `refs.py`. Ela só traduz a API para o contrato de `base.py`; os testes usam respostas inventadas, sem rede e sem nome de gente de verdade.
- Comentários e mensagens em português.
- O repositório tem dois manifestos: `plugin.json` na raiz, no formato portátil do [Agent Plugins](https://agent-plugins.org/), e `.claude-plugin/plugin.json`, que o Claude Code lê. Nome, versão, descrição e licença precisam ser iguais nos dois.

## Commits e envio

- Um assunto por mudança, com mensagem que diga o que mudou e por quê.
- O repositório principal fica no GitLab e o do GitHub é um espelho, atualizado sozinho a cada push. Mudança aceita direto no GitHub diverge do espelho, então o mantenedor integra sempre pelo GitLab.
- Diga na descrição como você testou e o que viu.
- Mudança que quem já instalou precisa receber sobe a versão em `plugin.json`, `.claude-plugin/plugin.json`, `pyproject.toml` e `src/review_impersonate/__init__.py`, seguida de `uv lock`. A cópia instalada do plugin é guardada por versão, então sem número novo ela não é atualizada.

## Segurança

Se encontrar uma falha que exponha dados ou credenciais, não publique os detalhes. Abra uma issue dizendo só que há um problema de segurança e peça um contato privado.

## Licença

Ao contribuir, você concorda em licenciar a sua contribuição sob a [licença MIT](LICENSE) do projeto.
