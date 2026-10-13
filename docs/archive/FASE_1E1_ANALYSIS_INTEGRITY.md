# Relatório de Integridade de Análise — Fase 1E.1

## 1. Identificação da Auditoria & Escopo
- **Rodada Auditada**: `round_2_clean_shadow_fase_1d2`
- **Coorte**: `DETERMINISTIC_CONTEXT`
- **Objetivo da Fase 1E.1**: Auditar exclusivamente a camada de análise/reveal para garantir que nenhuma conclusão editorial seja atribuída ao revisor humano sem estar diretamente suportada pelos registros de `HUMAN_REVIEW`.
- **Status do Engine**: `TitleEngineV2` permanece congelado em **SHADOW MODE** (nenhuma calibração aplicada ao código).

---

## 2. Fonte de Verdade & Proveniência Exclusiva
A reconstrução desta rodada e todas as métricas deste relatório derivam **estritamente e sem exceção** de:
1. [`editor_memory/title_review_feedback.jsonl`](file:///d:/Workspace/Projetos/VideoEditor/editor_memory/title_review_feedback.jsonl) (33 eventos append-only de `HUMAN_REVIEW`);
2. [`TITLE_V2_REVIEW_BLIND.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_V2_REVIEW_BLIND.json) (fila cega apresentada na interface humana);
3. [`TITLE_V2_REVIEW_REVEAL.json`](file:///d:/Workspace/Projetos/VideoEditor/TITLE_V2_REVIEW_REVEAL.json) (manifesto de revelação pós-voto).

Nenhum rótulo humano foi inferido a partir de scores do engine, resultados pairwise, metadados de candidatos, veredictos de safety, heurísticas do analyzer ou texto do título.

---

## 3. Reconciliação: 33 Registros Append-Only vs 30 Candidatos Únicos

O log persistente contém 33 eventos gravados em modo append-only. O número de candidatos avaliados é exatamente **30** (25 reais + 5 de controle).

### Regra Formal de Consolidação
> **Regra**: *Latest valid HUMAN_REVIEW event wins per `candidate_id`.*  
> Registros anteriores do mesmo candidato são preservados imutavelmente no log, mas marcados analiticamente como **SUPERSEDED**.

### Tabela Completa dos 33 Eventos em Ordem Cronológica

| # | Candidate ID | Job ID | Tipo | Timestamp (UTC) | Human Label | Status Analítico | Motivo / Transição |
|---|---|---|---|---|---|---|---|
| 1 | `cand_0001` | `vorcaro_test_sample` | Controle | 2026-10-03T21:43:52 | MEH | **SUPERSEDED** | Primeiro clique de teste na abertura da UI |
| 2 | `cand_0001` | `vorcaro_test_sample` | Controle | 2026-10-03T21:53:54 | MEH | **ACTIVE** | Voto final consolidado na sessão completa |
| 3 | `cand_0002` | `vorcaro_test_sample` | Controle | 2026-10-03T21:53:58 | GOOD | **ACTIVE** | Voto único |
| 4 | `cand_0003` | `vorcaro_test_sample` | Controle | 2026-10-03T21:53:59 | REJECT | **ACTIVE** | Voto único |
| 5 | `cand_0004` | `vorcaro_test_sample` | Controle | 2026-10-03T21:54:01 | REJECT | **ACTIVE** | Voto único |
| 6 | `cand_0005` | `vorcaro_test_sample` | Controle | 2026-10-03T21:54:02 | REJECT | **ACTIVE** | Voto único |
| 7 | `cand_0011` | `...000634` (Master) | Real | 2026-10-03T21:54:06 | MEH | **ACTIVE** | Voto único |
| 8 | `cand_0012` | `...000634` (Master) | Real | 2026-10-03T21:54:08 | MEH | **ACTIVE** | Voto único |
| 9 | `cand_0013` | `...000634` (Master) | Real | 2026-10-03T21:54:10 | GOOD | **ACTIVE** | Voto único |
| 10 | `cand_0014` | `...000634` (Master) | Real | 2026-10-03T21:54:13 | GOOD | **ACTIVE** | Voto único |
| 11 | `cand_0015` | `...000634` (Master) | Real | 2026-10-03T21:54:15 | REJECT | **ACTIVE** | Voto único |
| 12 | `cand_0025` | `...235949` (Produtiv) | Real | 2026-10-03T21:54:25 | REJECT | **ACTIVE** | Voto único |
| 13 | `cand_0024` | `...235949` (Produtiv) | Real | 2026-10-03T21:54:25 | REJECT | **ACTIVE** | Voto único |
| 14 | `cand_0023` | `...235949` (Produtiv) | Real | 2026-10-03T21:54:26 | REJECT | **ACTIVE** | Voto único |
| 15 | `cand_0022` | `...235949` (Produtiv) | Real | 2026-10-03T21:54:27 | REJECT | **ACTIVE** | Voto único |
| 16 | `cand_0021` | `...235949` (Produtiv) | Real | 2026-10-03T21:54:27 | REJECT | **ACTIVE** | Voto único |
| 17 | `cand_0031` | `...235518` (Rico) | Real | 2026-10-03T21:54:31 | GOOD | **ACTIVE** | Voto único |
| 18 | `cand_0032` | `...235518` (Rico) | Real | 2026-10-03T21:54:34 | MEH | **ACTIVE** | Voto único |
| 19 | `cand_0033` | `...235518` (Rico) | Real | 2026-10-03T21:54:36 | MEH | **ACTIVE** | Voto único |
| 20 | `cand_0034` | `...235518` (Rico) | Real | 2026-10-03T21:54:38 | GOOD | **SUPERSEDED** | Atualizado pelo revisor 382ms depois |
| 21 | `cand_0034` | `...235518` (Rico) | Real | 2026-10-03T21:54:38 | LOVE | **ACTIVE** | Decisão humana final reclassificada para LOVE |
| 22 | `cand_0035` | `...235518` (Rico) | Real | 2026-10-03T21:54:39 | MEH | **ACTIVE** | Voto único |
| 23 | `cand_0041` | `...235230` (Bets) | Real | 2026-10-03T21:54:42 | GOOD | **ACTIVE** | Voto único |
| 24 | `cand_0042` | `...235230` (Bets) | Real | 2026-10-03T21:54:43 | GOOD | **ACTIVE** | Voto único |
| 25 | `cand_0043` | `...235230` (Bets) | Real | 2026-10-03T21:54:45 | BAD | **ACTIVE** | Voto único |
| 26 | `cand_0044` | `...235230` (Bets) | Real | 2026-10-03T21:54:46 | BAD | **ACTIVE** | Voto único |
| 27 | `cand_0045` | `...235230` (Bets) | Real | 2026-10-03T21:54:47 | BAD | **ACTIVE** | Voto único |
| 28 | `cand_0051` | `...222427` (Igreja) | Real | 2026-10-03T21:54:48 | LOVE | **SUPERSEDED** | Reafirmado pelo revisor 2.3s depois |
| 29 | `cand_0051` | `...222427` (Igreja) | Real | 2026-10-03T21:54:51 | LOVE | **ACTIVE** | Decisão final confirmada LOVE |
| 30 | `cand_0052` | `...222427` (Igreja) | Real | 2026-10-03T21:54:52 | REJECT | **ACTIVE** | Voto único |
| 31 | `cand_0053` | `...222427` (Igreja) | Real | 2026-10-03T21:54:53 | REJECT | **ACTIVE** | Voto único |
| 32 | `cand_0054` | `...222427` (Igreja) | Real | 2026-10-03T21:54:55 | GOOD | **ACTIVE** | Voto único |
| 33 | `cand_0055` | `...222427` (Igreja) | Real | 2026-10-03T21:54:58 | BAD | **ACTIVE** | Voto único |

**Prova de Fechamento**: 33 eventos brutos - 3 eventos substituídos = **exatamente 30 candidatos únicos com 30 estados finais deterministicamente consolidados**.

---

## 4. Auditoria de Candidatos Não Julgados & Reversão de Phantom Claims

### Conjunto Restrito: `INDIVIDUALLY_REVIEWED_CANDIDATE_IDS`
O conjunto de candidatos efetivamente julgados na rodada consiste estritamente em:
```
INDIVIDUALLY_REVIEWED_CANDIDATE_IDS = {
  cand_0001, cand_0002, cand_0003, cand_0004, cand_0005,
  cand_0011, cand_0012, cand_0013, cand_0014, cand_0015,
  cand_0021, cand_0022, cand_0023, cand_0024, cand_0025,
  cand_0031, cand_0032, cand_0033, cand_0034, cand_0035,
  cand_0041, cand_0042, cand_0043, cand_0044, cand_0045,
  cand_0051, cand_0052, cand_0053, cand_0054, cand_0055
} (Total: 30)
```
Qualquer título fora deste conjunto **NÃO PODE RECEBER** rótulo de voto humano.

### Auditoria Detalhada dos Casos Fantasma

| Título Citado no Relatório Anterior | Presente na Fila Cega? | Evento de Feedback Humano? | Rótulo Humano Real | Origem Real do Título |
|---|---|---|---|---|
| *"O Golpe Legalizado das Apostas Online"* | ❌ NÃO | ❌ NÃO | **NO_HUMAN_LABEL** | Rascunho interno (`raw_title`) do gerador, reescrito pelo safety gate antes da revisão. |
| *"Todo Mundo Foi Enganado Pelas Bets"* | ❌ NÃO | ❌ NÃO | **NO_HUMAN_LABEL** | Rascunho interno (`raw_title`) do gerador, reescrito pelo safety gate antes da revisão. |

### O que o Revisor Humano Realmente Viu e Votou:
- Para `cand_0043`, o revisor viu: **"A Regra Bizarra Que o Mercado Não Quer Discutir"** e votou **BAD**.
- Para `cand_0044`, o revisor viu: **"A Ilusão Coletiva Que Todo Mundo Comprou"** e votou **BAD**.

> **Correção**: A inferência de que o humano rejeitou explicitamente a palavra *"Golpe"* foi um erro analítico do script anterior, que leu indevidamente o campo `raw_title` do manifesto de revelação em vez do título cegado avaliado. A alegação foi **completamente removida** da calibração humana.

---

## 5. Separação Estrita: Pairwise != Rótulo Individual

Julgamentos individuais e duelos intra-vídeo operam em dimensões distintas e nunca são convertidos um no outro.

### Matriz dos 50 Duelos Intra-Vídeo (10 duelos por vídeo em 5 vídeos reais)

| Candidate ID | Human Label | Job | Vitórias | Derrotas | Empates | Neither | Win Rate (s/ Empates) | Win Rate (c/ Neither) |
|---|---|---|---|---|---|---|---|---|
| `cand_0034` | **LOVE** | Ficar Rico | **4** | 0 | 0 | 0 | **1.0000 (100%)** | **1.0000 (100%)** |
| `cand_0051` | **LOVE** | Igreja | **4** | 0 | 0 | 0 | **1.0000 (100%)** | **1.0000 (100%)** |
| `cand_0013` | **GOOD** | Master | 3 | 0 | 1 | 0 | **1.0000 (100%)** | 0.7500 (75%) |
| `cand_0014` | **GOOD** | Master | 3 | 0 | 1 | 0 | **1.0000 (100%)** | 0.7500 (75%) |
| `cand_0041` | **GOOD** | Bets | 3 | 0 | 1 | 0 | **1.0000 (100%)** | 0.7500 (75%) |
| `cand_0042` | **GOOD** | Bets | 3 | 0 | 1 | 0 | **1.0000 (100%)** | 0.7500 (75%) |
| `cand_0031` | **GOOD** | Ficar Rico | 3 | 1 | 0 | 0 | 0.7500 (75%) | 0.7500 (75%) |
| `cand_0054` | **GOOD** | Igreja | 3 | 1 | 0 | 0 | 0.7500 (75%) | 0.7500 (75%) |
| `cand_0055` | **BAD** | Igreja | 2 | 2 | 0 | 0 | 0.5000 (50%) | 0.5000 (50%) |
| `cand_0011` | **MEH** | Master | 1 | 2 | 1 | 0 | 0.3333 (33%) | 0.2500 (25%) |
| `cand_0012` | **MEH** | Master | 1 | 2 | 1 | 0 | 0.3333 (33%) | 0.2500 (25%) |
| `cand_0032` | **MEH** | Ficar Rico | 0 | 2 | 2 | 0 | 0.0000 (0%) | 0.0000 (0%) |
| `cand_0033` | **MEH** | Ficar Rico | 0 | 2 | 2 | 0 | 0.0000 (0%) | 0.0000 (0%) |
| `cand_0035` | **MEH** | Ficar Rico | 0 | 2 | 2 | 0 | 0.0000 (0%) | 0.0000 (0%) |
| `cand_0043` | **BAD** | Bets | 0 | 2 | 2 | 0 | 0.0000 (0%) | 0.0000 (0%) |
| `cand_0044` | **BAD** | Bets | 0 | 2 | 2 | 0 | 0.0000 (0%) | 0.0000 (0%) |
| `cand_0045` | **BAD** | Bets | 0 | 2 | 2 | 0 | 0.0000 (0%) | 0.0000 (0%) |
| `cand_0015` | **REJECT** | Master | 0 | 4 | 0 | 0 | 0.0000 (0%) | 0.0000 (0%) |
| `cand_0052` | **REJECT** | Igreja | 0 | 3 | 0 | 1 | 0.0000 (0%) | 0.0000 (0%) |
| `cand_0053` | **REJECT** | Igreja | 0 | 3 | 0 | 1 | 0.0000 (0%) | 0.0000 (0%) |
| `cand_0021-25` | **REJECT** | Produtividade | 0 | 0 | 0 | 4 cada | 0.0000 (0%) | 0.0000 (0%) |

### Observações do Comportamento Pairwise:
- **Domínio dos LOVE**: `cand_0034` e `cand_0051` venceram 100% dos seus confrontos diretos contra todos os outros títulos do mesmo vídeo.
- **BAD Superando REJECT**: `cand_0055` (BAD) obteve 2 vitórias no pairwise porque superou os candidatos REJECT (`cand_0052` e `cand_0053`). Isso ilustra claramente por que pairwise e avaliação individual não são intercambiáveis.
- **Colapso da Produtividade**: Todos os 10 duelos do vídeo de Produtividade resultaram em `NEITHER` (nenhum dos títulos seria publicado).

---

## 6. Distribuição Real Recalculada (25 Títulos Reais)

*Fixture `vorcaro_test_sample` totalmente excluída.*

### A. Distribuição Global

| Rótulo Editorial | Semântica Humana | Contagem | Percentual |
|---|---|---|---|
| ❤️ **LOVE** | Praticamente publicaria agora (`publish_now`) | **2** | **8.00%** |
| 👍 **GOOD** | Bom; talvez lapidaria (`good_not_immediate`) | **6** | **24.00%** |
| 😐 **MEH** | Aceitável porém sem força | **5** | **20.00%** |
| 👎 **BAD** | Fraco / voz errada / apelativo (`negative_evaluation`) | **4** | **16.00%** |
| ⛔ **REJECT** | Não usaria (`categorical_rejection`) | **8** | **32.00%** |
| **TOTAL** | — | **25** | **100.00%** |

### Taxas Agregadas Formais
- **Taxa de Publicação Imediata (`publish_now_rate`)**: **8.00%** (2/25)
- **Taxa de Aproveitamento Editorial (`good_or_better_rate`)**: **32.00%** (8/25)
- **Taxa de Avaliação Negativa (`negative_evaluation_rate`)**: **16.00%** (4/25)
- **Taxa de Rejeição Categórica (`categorical_rejection_rate`)**: **32.00%** (8/25)
- **Taxa Negativa Total (`negative_rate` = BAD + REJECT)**: **48.00%** (12/25)

---

## 7. Distribuição por Ângulo Editorial & Revalidação de CALIB_02

O relatório anterior alegava que *PERGUNTA_PROVOCADORA + CONTRADIÇÃO representam 100% dos LOVE e a maioria dos GOOD*.

### Tabela Exata de Distribuição por Ângulo

| Ângulo Editorial | LOVE | GOOD | MEH | BAD | REJECT | Total | GOOD+ Rate | Negative Rate |
|---|---|---|---|---|---|---|---|---|
| `PERGUNTA_PROVOCADORA` | 1 | 3 | 1 | 1 | 2 | **8** | **50.00%** (4/8) | 37.50% (3/8) |
| `OBSERVAÇÃO_DEADPAN` | 0 | 3 | 2 | 1 | 2 | **8** | **37.50%** (3/8) | 37.50% (3/8) |
| `METÁFORA_ABSURDA` | 0 | 0 | 1 | 0 | 2 | **3** | **0.00%** (0/3) | 66.67% (2/3) |
| `CONTRADIÇÃO` | 1 | 0 | 1 | 0 | 1 | **3** | **33.33%** (1/3) | 33.33% (1/3) |
| `FATO_CRU` | 0 | 0 | 0 | 2 | 0 | **2** | **0.00%** (0/2) | 100.00% (2/2) |
| `CURIOSIDADE_LEGÍTIMA` | 0 | 0 | 0 | 0 | 1 | **1** | **0.00%** (0/1) | 100.00% (1/1) |

### Fatos Demonstrados:
1. **LOVE**: 100% dos LOVE (2 de 2) vieram de `PERGUNTA_PROVOCADORA` (`cand_0034`) e `CONTRADIÇÃO` (`cand_0051`).
2. **GOOD**: Dos 6 títulos GOOD, exatamente **3 vieram de PERGUNTA_PROVOCADORA e 3 vieram de OBSERVAÇÃO_DEADPAN**. `CONTRADIÇÃO` teve **ZERO** títulos GOOD.
3. **Não houve maioria**: PERGUNTA + CONTRADIÇÃO respondem por **50.00%** dos GOOD (3/6), empatando rigorosamente com `OBSERVAÇÃO_DEADPAN` (3/6, 50.00%). A palavra *"maioria"* (>50%) foi formalmente refutada pelos dados.
4. **Risco de Overfit**: 54.5% dos títulos em PERGUNTA e CONTRADIÇÃO (6 de 11) foram MEH, BAD ou REJECT. Impulsionar o cluster cegamente promoveria títulos rejeitados como `cand_0015` e `cand_0022`.

---

## 8. Nível de Evidência das 4 Hipóteses de Calibração (Calibration Evidence Level)

Conforme a taxonomia mandatória:
- `STRONG_HUMAN_PATTERN` (múltiplos jobs, padrão consistente)
- `TENTATIVE_HUMAN_PATTERN` (sinal presente em mais de um job, mas com dispersão)
- `SINGLE_JOB_SIGNAL` (forte, porém restrito a um único vídeo)
- `NOT_SUPPORTED_BY_ROUND` (sem evidência de julgamento humano nesta rodada)

| Hipótese | Supporting Cands | Supporting Jobs | Contradicting Cands | N | Evidence Level | Status Editorial |
|---|---|---|---|---|---|---|
| **CALIB_01_BAN_ACADEMIC_ECONOSPEAK** | `cand_0021-25` | 1 job (`...235949`) | Nenhum | 5 | **SINGLE_JOB_SIGNAL** | **PARTIALLY_SUPPORTED** |
| **CALIB_02_BOOST_BEHAVIORAL_QUESTIONS_AND_CONTRADICTIONS** | `cand_0034`, `cand_0051`, `cand_0013`, `cand_0041`, `cand_0054` | 4 jobs | `cand_0012`, `cand_0015`, `cand_0022`, `cand_0023`, `cand_0032`, `cand_0045` | 11 | **TENTATIVE_HUMAN_PATTERN** | **PARTIALLY_SUPPORTED** |
| **CALIB_03_LIMIT_PROFANITY_TEMPLATE_FATIGUE** | `cand_0014` (isolado) vs `cand_0015`, `cand_0035`, `cand_0055` | 3 jobs | Nenhum | 5 | **TENTATIVE_HUMAN_PATTERN** | **SUPPORTED** |
| **CALIB_04_FILTER_CRIMINAL_IMPUTATION_CLICKBAIT** | Nenhum | 0 jobs | Nenhum | 0 | **NOT_SUPPORTED_BY_ROUND** | **NOT_SUPPORTED** *(como calibração humana)* |

### Distinção Crítica: `SAFETY_POLICY` != `HUMAN_CALIBRATION_FINDING`
> **Nota de Governança**: A regra de filtrar imputações de crime (*"Golpe"*, *"Estelionato"*) permanece plenamente mandatória e ativa como **SAFETY_POLICY** proveniente do factual/legal risk gate. No entanto, ela **não foi calibrada pelo revisor humano nesta rodada**, pois o revisor nunca foi exposto a esses termos. É proibido usar a revisão humana como justificativa retroativa para políticas de conformidade jurídica já estabelecidas.

---

## 9. Confronto Corrigido: Engine vs Julgamento Humano

### A. False Enthusiasm (Engine Rank 1 ou 2, mas Humano BAD/REJECT)
Casos onde o algoritmo atribuiu ranking prioritário e o humano rejeitou:
1. `cand_0021` (*"A Produtividade Brasileira Teria Sido Demitida"*) — **Engine Rank 1** -> Humano: **REJECT**
2. `cand_0022` (*"Por Que o Brasil Parou de Produzir em 1980?"*) — **Engine Rank 2** -> Humano: **REJECT**
3. `cand_0052` (*"O Negócio Que o Mercado Não Consegue Copiar"*) — **Engine Rank 2** -> Humano: **REJECT**

*(Total real: 3 casos críticos no topo do ranking).*

### B. Hidden Gems (Engine Rank 4 ou 5, mas Humano LOVE/GOOD)
Títulos que o algoritmo subestimou, mas que o humano aprovou ou amou:
1. `cand_0034` (*"Por Que Todo Mundo Tem Pressa Pra Enriquecer?"*) — **Engine Rank 4** -> Humano: **LOVE**
2. `cand_0014` (*"A Merda do Banco Master Explicada"*) — **Engine Rank 4** -> Humano: **GOOD**
3. `cand_0054` (*"Por Que a Igreja Vence Qualquer Fintech no Brasil?"*) — **Engine Rank 4** -> Humano: **GOOD**

### C. True Hits (Engine Rank 1 ou 2 e Humano LOVE/GOOD)
Casos de alinhamento genuíno onde o algoritmo acertou o topo:
1. `cand_0051` (*"A Igreja Descobriu o Melhor Marketing do Brasil"*) — **Engine Rank 1** -> Humano: **LOVE** *(Correção: No relatório anterior foi incorretamente chamado de Hidden Gem; na verdade foi um True Hit do Engine).*
2. `cand_0031` (*"Ninguém Mais Quer Ficar Rico Devagar"*) — **Engine Rank 1** -> Humano: **GOOD**
3. `cand_0041` (*"Proibir as Bets Resolve Alguma Coisa?"*) — **Engine Rank 1** -> Humano: **GOOD**
4. `cand_0042` (*"A Ilusão de Que Proibir Faz Desaparecer"*) — **Engine Rank 2** -> Humano: **GOOD**

---

## 10. Divulgação de Limitação Amostral
- **Amostra**: $n = 25$ títulos individuais reais distribuídos em 5 jobs distintos.
- **Natureza dos Achados**: Sinais editoriais preliminares e alinhamento de persona.
- **Ressalva**: Esta rodada **NÃO** estabelece leis estatísticas gerais, previsores de CTR empírico do YouTube ou comprovação de generalização fora da coorte determinística testada.

---

## 11. Status de Parada Rigoroso
- 🛑 **TitleEngine V2**: Permanece em **SHADOW MODE**.
- 🛑 **RiskEngine Grounded**: Permanece em **SHADOW MODE**.
- 🛑 **Editorial Trim**: Permanece em pausa.
- 🛑 **Calibração do Engine**: Nenhuma alteração aplicada ao código, prompts ou pesos.
