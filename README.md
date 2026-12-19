<p align="center">
  <img src="./.github/readme/banner.png" width="100%" alt="Review Impersonate: simulate code reviews in someone else's style. Ilustração de um diff passando por uma busca e chegando a dois avatares de revisor." />
</p>

<h1 align="center">review-impersonate</h1>

<p align="center">Simula a revisão que uma pessoa do time faria numa merge request do GitLab ou num pull request do GitHub ou do Gitea.</p>

<p align="center">
  <a href="./docs/instalacao.md"><strong>Instalar</strong></a> ·
  <a href="./docs/comandos.md">Comandos</a> ·
  <a href="./docs/personas.md">Criar uma persona</a> ·
  <a href="./docs/como-funciona.md">Como funciona</a> ·
  <a href="./CONTRIBUTING.md">Contribuir</a>
</p>

O review-impersonate é um plugin do [Claude Code](https://claude.com/product/claude-code). Ele lê os comentários de revisão que uma pessoa já escreveu e separa duas coisas: **o que** ela procura, que vira peso sobre um catálogo de regras compartilhado, e **como** ela escreve, que vira um guia de voz. Na hora de revisar uma MR, ele junta esse perfil com os achados de SAST e DAST e escreve um relatório local no estilo dela.

```
/review-impersonate as:<usuario> mr:https://gitlab.com/<grupo>/<projeto>/-/merge_requests/<iid>
```

Dentro do repositório da MR basta o número: `mr:18`. O resultado é um arquivo `review.md` na sua máquina, marcado como simulação. A ferramenta não comenta, não aprova e não reage na plataforma.

## O que você recebe

- **Revisão no estilo de alguém.** Os pontos que a pessoa costuma levantar, no volume e no tom dela. Sem `as:`, sai uma revisão neutra, com todas as regras no mesmo peso.
- **Catálogo de regras.** 58 regras em 7 grupos (comportamento, segurança, concorrência, contratos e testes, entrega, acabamento, infra), cada uma com gatilho, roteiro de investigação e forma de pergunta.
- **GitLab, GitHub e Gitea/Forgejo.** A mesma revisão nas três plataformas, pela URL ou só pelo número da MR. A persona também pode nascer dos comentários de qualquer uma delas.
- **Scanners como ponto de partida.** Achados da pipeline da MR, Semgrep, Gitleaks, Trivy e ZAP passivo entram unificados. O que cai em linha nova precisa de uma resposta na revisão.
- **Do menor modelo para o maior.** Haiku lê em volume, Sonnet confere e redige, e Opus só entra quando sobra um ponto bloqueante.
- **Tudo local.** Personas, comentários coletados e execuções ficam numa pasta sua, fora do código do plugin. Nada é publicado.
- **Modo isolado.** A fase com modelo pode rodar em container, sem credencial da plataforma de código e com saída de rede só para a Anthropic.
- **Personas portáteis.** `ri export` gera um pacote que outra pessoa instala com `ri import`.
- **Outros agentes.** A fase com modelo roda pelo Claude Code por padrão. Com `--provider`, o mesmo roteiro usa Codex, Gemini, OpenCode ou Copilot. Esses quatro são experimentais e ainda não foram testados.

## Instalação

O plugin ainda não está no marketplace oficial, então a instalação é direto do repositório. Numa sessão do Claude Code, adicione o repositório como marketplace e instale:

```
/plugin marketplace add mechamogeo/review-impersonate
/plugin install review-impersonate@review-impersonate
```

O primeiro comando também aceita a URL do GitHub ou do GitLab:

```
/plugin marketplace add https://gitlab.com/mechamogeo/review-impersonate.git
```

Ou a partir de um clone, sem plugin:

```bash
git clone https://github.com/mechamogeo/review-impersonate.git
cd review-impersonate && ./install.sh
```

O `install.sh` também liga os comandos `review-impersonate` (atalho `ri`) no seu terminal.

Precisa da CLI da sua plataforma autenticada (`glab` no GitLab, `gh` no GitHub), além de `jq`, `git`, `docker` e `uv`. O guia de [instalação](./docs/instalacao.md) cobre os requisitos, repositório privado, atualização, o modo container e o uso com outros agentes.

## Uso

| Comando | O que faz |
|---|---|
| `/review-impersonate mr:<url>` | Revisão neutra da MR |
| `/review-impersonate mr:18` | O mesmo, de dentro do repositório: a plataforma e o projeto saem do remoto |
| `/review-impersonate as:<usuario> mr:<url>` | Revisão simulada no estilo da pessoa |
| `/review-impersonate mr:<a> mr:<b>` | MRs que andam juntas: uma revisão para cada, com a outra como contexto |
| `… sandbox:container` | Roda a fase com modelo isolada num container |
| `… sandbox:native provider:<nome>` | Usa outro agente de linha de comando nas etapas com modelo |
| `… -- <pedido>` | Texto livre com o que olhar com mais cuidado |
| `/review-persona-build user:<usuario>` | Cria ou atualiza o perfil de uma pessoa |

Instalado como plugin, as skills levam o prefixo: `/review-impersonate:review-impersonate` e `/review-impersonate:review-persona-build`. A lista completa está em [comandos](./docs/comandos.md).

## Use com cuidado

O perfil reproduz o jeito de um colega escrever. Avise a pessoa antes de criar o dela, e trate a saída como rascunho seu: para usar um ponto, copie e poste com as suas palavras. O texto simulado não representa a opinião de ninguém sobre a MR.

## Documentação

- [Instalação](./docs/instalacao.md)
- [Comandos](./docs/comandos.md)
- [Criar e compartilhar uma persona](./docs/personas.md)
- [Como funciona](./docs/como-funciona.md): etapas, scanners, sandbox e limites
- [Arquitetura](./docs/arquitetura.md): decisões, banco local e pacote portátil

## Contribuindo

Correções pequenas e regras novas para o catálogo são bem-vindas. Leia o [CONTRIBUTING.md](./CONTRIBUTING.md) antes: ele explica o ambiente, as checagens e o que não pode entrar no repositório.

## Licença

[MIT](./LICENSE). Projeto independente, sem vínculo com a Anthropic, o GitLab, o GitHub ou o Gitea.
