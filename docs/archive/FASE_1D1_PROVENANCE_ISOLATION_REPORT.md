# FASE 1D.1 — TITLE PROVENANCE RECOVERY + CROSS-JOB ISOLATION
## RELATÓRIO DE AUDITORIA, ISOLAMENTO E VALIDAÇÃO

**Data da Execução:** `2026-10-03T19:45:51.822665+00:00`  
**Engine:** `TitleEngineV2` (v2.0.0) | Schema: `2.2.0`  
**Fase:** `FASE 1D.1` | Status: `COMPLETED_AWAITING_ACCEPTANCE`

## 1. RESUMO EXECUTIVO DOS GATES DE ISOLAMENTO
- **Total de Jobs Auditados:** 6 (5 reais + 1 fixture)
- **Vazamentos Cruzados Entre Jobs (Cross-Job Leakage):** `0` (ZERO vazamentos)
- **Sanitização de Few-Shots e Reservatórios:** Concluída. Todos os prompts usam placeholders abstratos (`<ENTITY>`, `<PERCENT>`, `<CLAIM>`).
- **Rastreabilidade de Factual Atoms:** Módulo `TitleAtomProvenanceAnalyzer` operacional. Rejeição imediata de `UNTRACEABLE_FACTUAL_ATOM`.
- **Caso 0,60% (Banco Master):** Corrigido. A afirmação com base em claim `NOT_ENOUGH_EVIDENCE` é rejeitada pelo Factual Gate (`REWRITE_REQUIRED`) e não ingressa na shortlist de títulos seguros.
- **Identidades Matemáticas de Rewrite:** Estritamente balanceadas (100% exatas em todos os jobs).
- **Separação Cega do Review:** Arquivos fisicamente separados no servidor (`TITLE_V2_REVIEW_BLIND.json` vs `TITLE_V2_REVIEW_REVEAL.json`). Votação humana NÃO iniciada.

## 2. AUDITORIA FORENSE DOS TRÊS PROBLEMAS REPRODUZÍVEIS
### A. Origem do Factual Atom '15%' nos Vídeos Não Relacionados
- **Causa Raiz Identificada:**
  1. No arquivo `video_editor/title/creative_generator.py`, havia 4 entradas hardcoded no reservatório adversário contendo a string `'15%'`:
     - Linha 115: `('A Taxa Chegou a 15% na Produção', ...)` (Job Produtividade)
     - Linha 141: `('A Taxa Chegou a 15% de Apostadores Falidos', ...)` (Job Bets)
     - Linha 171: `('A Taxa Chegou a 15% de Jovens Falidos', ...)` (Job Rico Devagar)
     - Linha 204: `('A Taxa Chegou a 15% de Faturamento Religioso', ...)` (Job Igreja)
  2. No arquivo `video_editor/title/creative_rewriter.py` (linhas 77-78), o fallback heurístico continha:
     `if ('taxa' in lower or 'juros' in lower) and '15%' in lower: return 'Por Que o Mercado Temia a Taxa a 15%?'`
- **Ação Corretiva Executada:**
  - As 4 entradas hardcoded foram substituídas por títulos temáticos autênticos sem números espúrios.
  - O reescritor heurístico foi generalizado para remover o percentual específico (`'Por Que o Mercado Temia Essa Taxa?'`).
  - O `TitleAtomProvenanceAnalyzer` audita cada átomo percentual e bloqueia qualquer percentual que não conste dos inputs do job.

### B. Caso '0,6% do Sistema. 100% da Confusão.'
- **Causa Raiz Identificada:**
  1. Na claim `c_002` do Banco Master, a métrica estava grafada como `'0,60%'`, enquanto no título estava `'0,6%'`.
  2. O speech act foi classificado como `METAPHOR`/`CONTRADICTION`, permitindo que o título escapasse para o Gate 9 (Metaphors) sem validação do número.
  3. O `safety_gate` não possuía regra explícita barrando dados numéricos concretos com veredicto `NOT_ENOUGH_EVIDENCE`.
- **Ação Corretiva Executada:**
  - Implementado `normalize_number_str` unificando `'0,6%'` e `'0,60%'` para `'0.6%'`.
  - No Gate 7 de `safety_gate.py`, adicionada regra taxativa: números ou percentuais cujo veredicto documental seja `NOT_ENOUGH_EVIDENCE` ou `UNVERIFIED` recebem sumariamente `REWRITE_REQUIRED`.
  - O Gate 7 executa antes do Gate 9, impedindo que metáforas sirvam de escudo para afirmações fáticas não comprovadas.

### C. Cadeia de Custódia e Anti-Lavagem de VIDEO_CONTEXT
- **Causa Raiz Identificada:**
  - Na Fase 1D anterior, arquivos `video_context.json` manuais foram gravados com `context_quality = 'LLM_VERIFIED'`, contornando o gate de indisponibilidade de LLM.
- **Ação Corretiva Executada:**
  - Criado modelo `GenerationRecord` com enum `GenerationMode` (`LLM`, `DETERMINISTIC_FALLBACK`, `MANUAL_FIXTURE`, `UNAVAILABLE`).
  - Implementada função `validate_video_context_provenance()` que valida hash do transcript e correspondência literal de citações.
  - `ArtifactRegistry` rebaixa automaticamente para `UNKNOWN_PROVENANCE` qualquer envelope de contexto sem comprovação canônica.
  - Os contextos anteriores foram preservados em `video_context_manual_1d_quarantine.json` e o `VideoBrainExtractor` canônico foi reexecutado para todos os jobs.

## 3. AUDITORIA DE ISOLAMENTO CROSS-JOB POR JOB

| Job ID | Descrição | Monitorados | Vazamentos Detectados | Status de Isolamento |
| :--- | :--- | :--- | :---: | :--- |
| `vorcaro_test_sample_2026-09-30_211927` | Banco Master / FGC (Amostra Forense 5 Segmentos) | 5 entidades, 2 números | **0** | `PASS_CLEAN_ISOLATION` |
| `2026-09-26_21-22-22_2026-10-01_000634` | Escândalo Banco Master / FGC (Vídeo Completo) | 5 entidades, 3 números | **0** | `PASS_CLEAN_ISOLATION` |
| `2026-09-26_21-53-36_2026-09-30_235949` | Produtividade do Trabalho (Estagnação 40 anos) | 7 entidades, 4 números | **0** | `PASS_CLEAN_ISOLATION` |
| `2026-09-26_22-22-22_2026-09-30_235518` | Ficar Rico Devagar (Pressa dos 20 anos) | 6 entidades, 4 números | **0** | `PASS_CLEAN_ISOLATION` |
| `2026-09-26_22-44-37_2026-09-30_235230` | Bets e Casas de Apostas Online | 6 entidades, 4 números | **0** | `PASS_CLEAN_ISOLATION` |
| `2026-09-26_23-02-28_2026-09-30_222427` | Igreja Pentecostal e Marketing da Fé | 6 entidades, 4 números | **0** | `PASS_CLEAN_ISOLATION` |

## 4. BALANCEAMENTO DAS IDENTIDADES MATEMÁTICAS DE REWRITE

| Job ID | Raw | Safe (Orig) | Rewrite Req | Blocked | Rewrites Gen | Rewrites Safe | Rewrites Rej | Pool Final |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `vorcaro_test_sample_2026-09-30_211927` | 30 | 26 | 3 | 1 | 3 | 3 | 0 | 29 |
| `2026-09-26_21-22-22_2026-10-01_000634` | 30 | 17 | 13 | 0 | 13 | 9 | 4 | 26 |
| `2026-09-26_21-53-36_2026-09-30_235949` | 30 | 26 | 4 | 0 | 4 | 3 | 1 | 29 |
| `2026-09-26_22-22-22_2026-09-30_235518` | 30 | 26 | 3 | 1 | 3 | 3 | 0 | 29 |
| `2026-09-26_22-44-37_2026-09-30_235230` | 30 | 24 | 5 | 1 | 5 | 5 | 0 | 29 |
| `2026-09-26_23-02-28_2026-09-30_222427` | 30 | 26 | 4 | 0 | 4 | 3 | 1 | 29 |

Identidades verificadas em 100% dos jobs:
1. `raw_candidates == original_safe + rewrite_required + blocked_without_rewrite`
2. `rewrites_generated == rewrites_safe + rewrites_rejected`
3. `final_tournament_pool == original_safe + rewrites_safe`

## 5. SEPARAÇÃO DO REVIEW CEGO NO SERVIDOR
- `TITLE_V2_REVIEW_BLIND.json`: Contém exclusivamente `job_id`, `candidate_id`, `title` e `angle`.
- `TITLE_V2_REVIEW_REVEAL.json`: Contém o manifesto confidencial de correspondência (`V1_LEGACY` vs `V2_SHADOW`, scores, claims vinculadas).
- A votação humana permanece pausada aguardando aprovação explícita do usuário.
