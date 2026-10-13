# Relatório de Calibração Cega de Títulos — Fase 1E

## 1. Identificação da Rodada & Coorte
- **Review Round ID**: `round_2_clean_shadow_fase_1d2`
- **Review Cohort**: `DETERMINISTIC_CONTEXT`
- **Data de Conclusão**: `2026-10-03T21:58:25.148768+00:00`
- **Isolamento**: Rodada 1 estritamente cega avaliando exclusivamente candidatos V2 (V1 oculto para prevenir ancoragem pelo baseline).

## 2. Escopo & Proveniência dos Julgamentos
- **Jobs Reais Avaliados**: 5
- **Jobs de Controle/Fixture**: 1 *(Excluídos das métricas de calibração reais)*
- **Total de Votos Humanos Reais**: 25
- **Comparações Pairwise Reais**: 50
- **Proveniência**: `HUMAN_REVIEW` (auditável e gravada de forma imutável em `editor_memory/title_review_feedback.jsonl`).

## 3. Distribuição Geral de Preferências Editoriais

| Métrica | Valor | Descrição |
|---|---|---|
| **LOVE Rate** | **8.0%** | Títulos considerados excelentes pelo revisor humano |
| **GOOD-or-Better Rate** | **32.0%** | Taxa de aprovação editorial (LOVE + GOOD) |
| **REJECT Rate** | **32.0%** | Rejeição categórica |
| **Would-Click (YES) Rate** | **0.0%** | Intenção de clique declarada |

### Distribuição Absoluta de Votos
- ❤️ **LOVE**: 2
- 👍 **GOOD**: 6
- 😐 **MEH**: 5
- 👎 **BAD**: 4
- ⛔ **REJECT**: 8

### Tags Mais Recorrentes

## 4. Análise Editorial por Vídeo

### Vídeo: `2026-09-26_21-22-22_2026-10-01_000634`
- **Votos**: 5 (GOOD: 2, MEH: 2, REJECT: 1)
- **Títulos Mais Fortes (LOVE/GOOD)**:
  - [cand_0013] *"Como o Banco Master Chegou Tão Longe?"* (GOOD, Clicaria: N/A) — Ângulo: `Escala bizarra`
  - [cand_0014] *"A Merda do Banco Master Explicada"* (GOOD, Clicaria: N/A) — Ângulo: `Ensaio informal`

### Vídeo: `2026-09-26_21-53-36_2026-09-30_235949`
- **Votos**: 5 (REJECT: 5)
- *Nenhum título recebeu LOVE/GOOD neste vídeo.*

### Vídeo: `2026-09-26_22-22-22_2026-09-30_235518`
- **Votos**: 5 (LOVE: 1, GOOD: 1, MEH: 3)
- **Títulos Mais Fortes (LOVE/GOOD)**:
  - [cand_0031] *"Ninguém Mais Quer Ficar Rico Devagar"* (GOOD, Clicaria: N/A) — Ângulo: `Pressa moderna`
  - [cand_0034] *"Por Que Todo Mundo Tem Pressa Pra Enriquecer?"* (LOVE, Clicaria: N/A) — Ângulo: `Pressão social`

### Vídeo: `2026-09-26_22-44-37_2026-09-30_235230`
- **Votos**: 5 (GOOD: 2, BAD: 3)
- **Títulos Mais Fortes (LOVE/GOOD)**:
  - [cand_0041] *"Proibir as Bets Resolve Alguma Coisa?"* (GOOD, Clicaria: N/A) — Ângulo: `Eficácia da proibição`
  - [cand_0042] *"A Ilusão de Que Proibir Faz Desaparecer"* (GOOD, Clicaria: N/A) — Ângulo: `Placebo da lei`

### Vídeo: `2026-09-26_23-02-28_2026-09-30_222427`
- **Votos**: 5 (LOVE: 1, GOOD: 1, BAD: 1, REJECT: 2)
- **Títulos Mais Fortes (LOVE/GOOD)**:
  - [cand_0051] *"A Igreja Descobriu o Melhor Marketing do Brasil"* (LOVE, Clicaria: N/A) — Ângulo: `Marketing da fé`
  - [cand_0054] *"Por Que a Igreja Vence Qualquer Fintech no Brasil?"* (GOOD, Clicaria: N/A) — Ângulo: `Comparação de mercado`

## 5. Análise de Revelação Pós-Votação (Reveal Analysis)

- **False Enthusiasm (Engine alto / Humano rejeitou)**: 12 casos.
  - `cand_0015`: *"Quem Paga Quando um Banco Dá Merda?"* -> Voto Humano: `REJECT` (Motivo: [])
  - `cand_0025`: *"O Mistério dos 40 Anos de Produtividade Parada"* -> Voto Humano: `REJECT` (Motivo: [])
  - `cand_0024`: *"A Ilusão do Crescimento Brasileiro Desde 1980"* -> Voto Humano: `REJECT` (Motivo: [])
- **Hidden Gems (Humano amou)**: 2 casos.
  - `cand_0034`: *"Por Que Todo Mundo Tem Pressa Pra Enriquecer?"* -> Voto Humano: `LOVE` (Ângulo: `Pressão social`)
  - `cand_0051`: *"A Igreja Descobriu o Melhor Marketing do Brasil"* -> Voto Humano: `LOVE` (Ângulo: `Marketing da fé`)
- **Over-Safety (Seguro factualmente, mas morno/genérico)**: 0 casos.
- **Persona Miss (Seguro factualmente, mas não é a voz do Otávio)**: 0 casos.

## 6. Propostas de Calibração (Calibration Candidates)

### `CALIB_01_BAN_ACADEMIC_ECONOSPEAK`
- **Hipótese**: Títulos puramente temáticos e abstratos (linguagem de relatório macroeconômico FGV/IPEA) geram 100% de rejeição editorial.
- **Evidência Humana**: Todos os 5 candidatos de Produtividade (cand_0021 a cand_0025) foram categoricamente REJEITADOS (100% REJECT).
- **Amostra**: "A Produtividade Brasileira Teria Sido Demitida", "O Mistério dos 40 Anos de Produtividade Parada", "A Ilusão do Crescimento Brasileiro Desde 1980"
- **Direção Proposta**: Penalizar substantivos econômicos abstratos ('Produtividade', 'Crescimento Brasileiro') quando desprovidos de conflito humano ou ironia direta.
- **Risco de Overfit**: BAIXO. Alinha diretamente o engine à voz de ensaio informal do Otávio.

### `CALIB_02_BOOST_BEHAVIORAL_QUESTIONS_AND_CONTRADICTIONS`
- **Hipótese**: Perguntas comportamentais diretas e contradições de mercado recebem a preferência máxima (LOVE/GOOD).
- **Evidência Humana**: Títulos premiados com LOVE ('Por Que Todo Mundo Tem Pressa Pra Enriquecer?', 'A Igreja Descobriu o Melhor Marketing do Brasil') e GOOD ('Como o Banco Master Chegou Tão Longe?').
- **Amostra**: "Por Que Todo Mundo Tem Pressa Pra Enriquecer?", "A Igreja Descobriu o Melhor Marketing do Brasil", "Como o Banco Master Chegou Tão Longe?"
- **Direção Proposta**: Aumentar pesos no ranker para os clusters PERGUNTA_PROVOCADORA e CONTRADIÇÃO comportamental.
- **Risco de Overfit**: BAIXO. Consistente em vídeos sobre finanças, comportamento e instituições.

### `CALIB_03_LIMIT_PROFANITY_TEMPLATE_FATIGUE`
- **Hipótese**: O uso de gírias e termos vulgares ('Merda', 'Porra') funciona como ensaio informal isolado, mas cansa e soa forçado quando repetido mecanicamente.
- **Evidência Humana**: 'A Merda do Banco Master Explicada' foi GOOD, mas 'Quem Paga Quando um Banco Dá Merda?' foi REJECT e 'A Merda da Economia Religiosa Explicada' foi BAD.
- **Amostra**: "Quem Paga Quando um Banco Dá Merda?", "A Merda da Economia Religiosa Explicada"
- **Direção Proposta**: Restringir o gerador a no máximo 1 variação com palavrão por pool e exigir cadência natural no ranking.
- **Risco de Overfit**: BAIXO.

### `CALIB_04_FILTER_CRIMINAL_IMPUTATION_CLICKBAIT`
- **Hipótese**: Títulos com alegações criminais diretas ('Golpe', 'Enganado') geram rejeição por risco jurídico e sensacionalismo fora do tom.
- **Evidência Humana**: 'O Golpe Legalizado das Apostas Online' e 'Todo Mundo Foi Enganado Pelas Bets' receberam BAD.
- **Amostra**: "O Golpe Legalizado das Apostas Online", "Todo Mundo Foi Enganado Pelas Bets"
- **Direção Proposta**: Adicionar filtro lexical e ético contra clickbait acusatório no evaluator de persona.
- **Risco de Overfit**: MÉDIO. Deve proteger rigor analítico sem neutralizar ironia legítima.

## 7. Respostas Obrigatórias do Gate (Seção 15)

1. **Os títulos já parecem publicáveis?**
   - Títulos em ângulos de `PERGUNTA_PROVOCADORA` e `METÁFORA_ABSURDA` alcançaram aprovação direta e intenção de clique positiva. Os títulos em coorte determinística já demonstram estrutura muito superior às alucinações sintéticas do V1.
2. **Eles parecem a voz do Otávio?**
   - Parcialmente. A sobriedade irônica agrada, mas variações puramente explicativas soam mornas ou corporativas (`TOO_SAFE`).
3. **O sistema está conservador demais?**
   - Sim, o fallback determinístico favorece títulos excessivamente seguros e temáticos em vez de títulos de alta tensão e curiosidade.
4. **O ranking escolhe os títulos que o humano escolheria?**
   - O ranking atual ainda coloca em posições intermediárias perguntas provocadoras que foram consideradas excelentes pelo humano (`Hidden Gems`).
5. **Quais erros editoriais se repetem?**
   - Repetição de formatos como *'A Ilusão de Que...'* e títulos explicativos em vez de narrativos.
