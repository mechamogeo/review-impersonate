# Escrita das revisões: sinais de texto gerado por IA

Vale para toda revisão produzida aqui, com ou sem persona. O agente que redige
segue esta lista ao escrever, e a skill `humanizer` passa por cima no final.

Quando `voice.md` documenta um traço da pessoa (com contagem no corpus), o
traço fica, mesmo que pareça um item desta lista. A lista corta o que é hábito
do modelo, não o que é hábito da pessoa.

## Cortar

| Sinal | Exemplo | No lugar |
|---|---|---|
| Contraste "não é X, é Y" | "O problema não é o timeout, é a ausência de limite" | Dizer o que é: "Falta limite de leitura" |
| Fecho de efeito em uma linha | "No fim, é sobre confiança." | Terminar na proposta ou na pergunta |
| Abertura encenada | "Vamos analisar este ponto:", "Vale destacar que" | Começar pelo ponto |
| Tríade forçada | "simples, seguro e escalável" | Só os itens que existem |
| Travessão em série | "o filtro — que roda por último — remove a barra" | Vírgula, parênteses ou duas frases |
| Palavras de vitrine | robusto, abrangente, crucial, fundamental, garantir, alavancar, cenário (no sentido vago), jornada, "de forma" + advérbio | A palavra concreta, ou nada |
| Exagero | "falha crítica", "risco gravíssimo" sem o caso que justifique | O caso e a consequência |
| Rótulo em negrito abrindo cada parágrafo | "**Problema:** … **Solução:** …" | Texto corrido |
| Elogio de abertura | "Ótimo trabalho neste MR!" | Só elogio específico, colado a um ponto |
| Resumo que repete o comentário | "Em resumo, …" | Cortar |
| Enchimento | "é importante notar que", "vale ressaltar", "nesse sentido" | Cortar |
| Simetria perfeita | três parágrafos do mesmo tamanho, listas sempre com três itens | Tamanho segue o conteúdo |
| Emoji de status | ✅ ⚠️ 🚨 | Nenhum |
| Aula | explicar o que é race condition ou SSRF | Ir ao caso concreto |

## Manter

- Identificadores em crases, `arquivo:linha`, números reais.
- Incerteza dita de forma direta ("não rodei", "não achei"), sem cadeia de ressalvas.
- Frases de tamanhos diferentes. Uma frase curta depois de uma longa é normal; todas curtas, não.
- Português do time: prod, stg, master, "subir", "mergear".

## O que a etapa de humanização não pode mudar

- O conteúdo técnico: nomes, linhas, números, a afirmação e o grau de certeza.
- Os traços da pessoa listados em `voice.md`.
- O número de comentários. Humanizar não junta, não divide e não acrescenta pontos.
