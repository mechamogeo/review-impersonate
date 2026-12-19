---
name: review-persona-build
description: Cria ou atualiza o perfil de revisão de uma pessoa (regras com peso + voz) a partir dos comentários reais dela em MRs do GitLab ou pull requests do GitHub e do Gitea/Forgejo, para uso com /review-impersonate. Use quando pedirem "/review-persona-build user:<usuario>", "cria o perfil de review do <fulano>" ou "atualiza a persona do <fulano>".
argument-hint: "user:<usuario> [forge:gitlab|github|gitea] [host:<host>] [scope:<filtro>] [refresh]"
---

# review-persona-build

Argumentos: `$ARGUMENTS` (`user:<usuario> [forge:<tipo>] [host:<host>] [scope:<filtro>] [refresh]`)

```bash
RI_SKILL="${CLAUDE_SKILL_DIR}"; [ -d "$RI_SKILL" ] || RI_SKILL=~/.claude/skills/review-persona-build
RI_HOME="$(dirname "$(dirname "$(readlink -f "$RI_SKILL")")")"   # código: checkout ou pasta do plugin
"$RI_HOME/bin/ri" paths                                          # mostra onde ficam os dados (personas, runs, corpus)
DADOS="$("$RI_HOME/bin/ri" paths | sed -n 's/^dados=//p')"
```

Chame sempre `"$RI_HOME/bin/ri"`, nunca `uv`, `pip` ou `python` direto.

Nos passos abaixo, `personas/<usuario>/` e `corpus/<usuario>/` ficam em `$DADOS` (fora do código e
do git). Os modelos ficam em `$RI_HOME/personas/_template/`.

## Antes de começar

Diga ao usuário, em uma linha, que vale avisar a pessoa de que o perfil existe:
ele reproduz o jeito de um colega escrever, e isso funciona melhor com ele
sabendo. Não bloqueie por isso. O corpus e o perfil ficam em `$DADOS`, fora do código e do git.

## Passos

1. **Coletar.** `"$RI_HOME/bin/ri-collect" <usuario> [--forge <tipo>] [--host <host>] [--scope <filtro>] [--refresh]`, com o que veio em `forge:`, `host:` e `scope:`.
   - Sem `forge:`, vale a plataforma do repositório da pasta atual e, fora de um repositório, a padrão. Se o comando disser que não há padrão, pergunte ao usuário qual é e rode `"$RI_HOME/bin/ri" forge default <gitlab|github|gitea>`.
   - GitLab: lê os eventos da pessoa. Se o usuário for ambíguo (homônimos), liste os candidatos e pergunte.
   - GitHub: busca os pull requests que a pessoa comentou ou revisou. `scope:org:<nome>` ou `scope:repo:<dono>/<repo>` restringe a busca.
   - Gitea/Forgejo: precisa de `host:` e de `scope:<dono>/<repo>` (pode repetir), porque o servidor não lista a atividade de revisão de uma pessoa.
   - Se a pasta do corpus já guarda a mesma pessoa em outra plataforma, o comando recusa: repita com `--name <outro-nome>` e use esse nome como o da persona.
2. **Medir.** `"$RI_HOME/bin/ri" stats <usuario> --json`. Com menos de 40 threads em MRs de outras pessoas, avise que a amostra é pequena e que o perfil sairá genérico.
3. **Ler tudo.** Leia todas as threads com `own_mr == false` e `idx_in_thread == 0` em `corpus/<usuario>/comments.jsonl`, incluindo as respostas. Amostra não serve: os temas raros são os que diferenciam a pessoa. Se for muito grande para um contexto, divida por MR entre agentes Sonnet e peça de cada um a lista `{note_id, regra, resultado}`.
4. **Classificar contra o catálogo.** Para cada thread escolha a regra de `rules/catalog/*.yaml` que descreve o ponto. Registre também o resultado pela primeira resposta do autor (aceito, mantido com justificativa, esclarecido, sem resposta).
   - Ponto que não cabe em nenhuma regra e aparece 3 vezes ou mais vira **regra nova no catálogo compartilhado**, com `id`, `when`, `check` (roteiro de investigação), `ask`. Uma ocorrência isolada não vira regra. A regra no catálogo é genérica: não cite MR, projeto, classe nem a pessoa.
   - O catálogo é de todos; o que é da pessoa são os pesos e os exemplos.
   - Os exemplos (MR e ponto, pelo menos dois por regra nova) vão em `personas/<usuario>/examples.yaml`, no formato de `personas/_template/examples.yaml`. Nada disso entra no repositório.
5. **Escrever `personas/<usuario>/persona.yaml`** a partir de `personas/_template/persona.yaml`: pesos de 0 a 5 pela frequência (0 = nunca comentou isso), tetos de volume pelos números do `ri stats`, lista `never` com o que a pessoa notavelmente não comenta.
6. **Escrever `personas/<usuario>/voice.md`** a partir de `personas/_template/voice.md`: forma do comentário, aberturas por peso, como propõe, como marca incerteza, saídas para o autor, segunda rodada, vocabulário, o que evitar e três exemplos inteiros. Cite só frases da própria pessoa. Não copie frases de quem respondeu.
7. **Escrever `personas/<usuario>/analysis.md`**: base, o que os dados mostram, o que é inferência, limites. Separe fato observável de leitura sua.
8. **Validar e carregar.** `"$RI_HOME/bin/ri" check`, depois `"$RI_HOME/bin/ri" db load-rules` e `"$RI_HOME/bin/ri" db load-corpus <usuario>`.
9. **Exportar (se pedirem para compartilhar).** `"$RI_HOME/bin/ri" export <usuario>` gera `$DADOS/dist/<usuario>.ripack/`. O modo padrão (`share`) tira os exemplos internos; o guia de voz ainda cita trechos reais, então peça ao usuário para revisar antes de mandar para fora da empresa.
10. **Conferir.** Rode `/review-impersonate as:<usuario> mr:<url> version:1 sandbox:native` em duas MRs que a pessoa revisou e compare com os comentários reais: quantos pontos dela a simulação achou, e quantos comentários a simulação fez que ela não fez. O `sandbox:` é necessário aqui: fora dele os agentes leem a pasta inteira da persona e o corpus, onde estão os pontos dessas MRs. Registre o resultado no fim de `analysis.md`. Como o perfil foi derivado dessas mesmas MRs, isso mede coerência, não previsão. Fora do GitLab não há `version:`, então a conferência não tem como esconder o que veio depois da revisão: registre em `analysis.md` que ela não foi feita.

## O que não fazer

- Não inferir traços pessoais (humor, senioridade, intenção). O perfil descreve comentários de revisão, só isso.
- Não guardar nomes ou texto de outras pessoas nos arquivos de `personas/` além da referência da MR.
- Não publicar o corpus nem o perfil fora da máquina sem o usuário pedir.
