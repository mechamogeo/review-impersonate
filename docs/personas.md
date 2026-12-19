# Personas

[← Documentação](README.md)

Uma persona é o perfil de revisão de uma pessoa: o que ela costuma apontar e como ela escreve. O plugin só traz o perfil neutro (`padrao`) e um modelo (`_template`). Perfis de pessoas reais são criados ou importados por você e ficam na sua pasta de dados, fora do repositório.

## Antes de criar

- **Avise a pessoa.** O perfil reproduz o jeito de um colega escrever, e isso funciona melhor com ele sabendo.
- **O perfil nasce de texto interno.** Os comentários coletados e o guia de voz citam código e trechos reais. Trate a pasta de dados como material da sua empresa.
- **Amostra pequena dá perfil genérico.** Com menos de 40 threads em MRs de outras pessoas, a skill avisa que o resultado sai pouco específico.

## Criar com a skill

```
/review-persona-build user:<usuario>
/review-persona-build user:<usuario> forge:github scope:org:<organizacao>
/review-persona-build user:<usuario> forge:gitea host:codeberg.org scope:<dono>/<repo>
```

Sem `forge:`, vale a plataforma do repositório em que você está ou a padrão (`ri forge default`).

A skill faz, nesta ordem:

1. Baixa os comentários que a pessoa fez em MRs ou pull requests que a sua credencial enxerga. No GitLab vêm dos eventos dela; no GitHub, da busca; no Gitea/Forgejo, dos repositórios que você indicar em `scope:`.
2. Calcula os números: quantas MRs comentou, quantos comentários por MR, como os autores responderam.
3. Lê todas as threads abertas por ela em MRs de outras pessoas.
4. Classifica cada ponto contra o catálogo de regras. Um ponto que aparece três vezes ou mais e não cabe em nenhuma regra vira uma regra nova.
5. Escreve os arquivos da persona.
6. Valida com `ri check` e carrega o banco local.

Para atualizar um perfil que já existe com comentários novos, acrescente `refresh`.

## Arquivos de uma persona

Ficam em `<dados>/personas/<usuario>/`, onde `<dados>` é `$RI_DATA` ou `~/.local/share/review-impersonate`. O comando `ri paths --persona <usuario>` mostra a pasta.

| Arquivo | Conteúdo |
|---|---|
| `persona.yaml` | Peso de 0 a 5 para cada regra, teto de comentários por tamanho de diff, o que a pessoa nunca comenta, o que a faz segurar a aprovação |
| `voice.md` | Como ela escreve: forma do comentário, aberturas, como propõe, como marca incerteza, exemplos |
| `examples.yaml` | Opcional. As MRs reais de onde cada regra saiu |
| `analysis.md` | De onde o perfil veio, o que é dado e o que é interpretação |

Os modelos estão em [`personas/_template/`](../personas/_template).

### Pesos

| Peso | Significado |
|---|---|
| 0 | A pessoa nunca comentou isso. A regra não entra na revisão dela |
| 1 a 2 | Comenta de vez em quando |
| 3 | Comenta com regularidade |
| 4 a 5 | É uma marca dela |

### Volume

O bloco `volume.budget` limita os comentários por tamanho de diff. Preencha com a mediana e o percentil 75 que o `ri stats` mostra. Quem aprova muito mais do que comenta precisa de tetos baixos, senão a simulação comenta demais.

## Criar à mão

A partir da pasta do clone, depois do `./install.sh`:

```bash
ri-collect <usuario>                  # baixa os comentários
ri stats <usuario>                    # números para preencher o volume
DADOS="$(ri paths | sed -n 's/^personas=//p')"
mkdir -p "$DADOS/<usuario>"
cp personas/_template/*.{yaml,md} "$DADOS/<usuario>/"
# edite persona.yaml, voice.md e examples.yaml
ri check                              # valida os pesos contra o catálogo
ri db load-rules && ri db load-corpus <usuario>
```

No `voice.md`, cite só frases da própria pessoa. Não copie texto de quem respondeu a ela.

## Conferir o perfil

Rode a simulação em duas MRs que a pessoa revisou, na versão em que ela ainda não tinha comentado:

```
/review-impersonate as:<usuario> mr:<url> version:1
```

Compare com os comentários reais: quantos pontos dela a simulação achou e quantos comentários a simulação fez que ela não fez. Como o perfil saiu dessas mesmas MRs, isso mede coerência, não previsão. A simulação também varia de uma rodada para outra.

## Compartilhar

```bash
ri export <usuario>             # gera <dados>/dist/<usuario>.ripack/
ri import caminho/<usuario>.ripack
```

Quem recebe a pasta `.ripack` roda o `ri import`, e a persona aparece no `ri check`.

| Modo | O que vai no pacote |
|---|---|
| `share` (padrão) | Pesos, tetos, guia de voz e as regras usadas. Sem os exemplos de MRs |
| `--mode internal` | O mesmo, mais `examples.yaml` |

O guia de voz vai nos dois modos e cita trechos reais, com nomes de classes. Leia o `voice.md` antes de mandar o pacote para fora da empresa.

O pacote tem quatro arquivos: `soul.parquet`, `rules.parquet`, `thinking.graph.jsonl` e `manifest.json`. O formato está descrito em [arquitetura](arquitetura.md#pacote-portátil-de-persona).

## Remover

Apague a pasta `<dados>/personas/<usuario>/` e, se quiser, `<dados>/corpus/<usuario>/`.
