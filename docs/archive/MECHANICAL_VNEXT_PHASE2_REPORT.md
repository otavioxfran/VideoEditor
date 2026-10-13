# VideoEditor Minimal V1 — Relatório da Fase 2 (Mechanical Cut Finder VNext)

**Data:** 03 de Outubro de 2026  
**Branch:** `minimal-v1`  
**Modo de Execução:** `SHADOW ONLY` (Paralelo / Não intrusivo)  
**STATUS:** `QUALITY_NOT_YET_HUMAN_VALIDATED`

> [!IMPORTANT]
> **Validação de Engenharia vs. Editorial:** Os testes e resultados shadow provam invariantes de software e contratos determinísticos de engenharia, **não qualidade editorial**. Nenhuma afirmação sobre ausência de falsos positivos, precisão clínica ou recall é feita antes da conclusão da validação humana cega.


---

## 1. Princípios e Escopo da Fase 2

O **MechanicalCutFinderVNext** foi implementado estritamente como um localizador mecânico conservador e auditável de candidatos a corte/retake, com as seguintes garantias:

1. **Shadow Only:** O componente roda em paralelo e grava em `jobs/<job_id>/analysis/mechanical_vnext_shadow.json`. Nenhuma decisão de produção em `decisions.json`, nem os módulos legados (`MechanicalAnalyzer`, `RetakeDetector`), nem o pipeline de renderização foram tocados.
2. **Puramente Mecânico (Sem LLM):** Não utiliza modelos de linguagem nem inferência semântica profunda nesta fase. O objetivo é estabelecer a linha de base mecânica determinística.
3. **Contrato Restritivo de CUT_AUTO:** `CUT_AUTO` é atribuído exclusivamente quando a evidência física/léxica for incontestável (prefixos estritos abandonados com reinício imediato e repetições literais consecutivas).
4. **Proteção Semântica Ativa:** Elaborações ("porque", "além disso"), contrastes ("mas", "porém"), exemplos ("por exemplo") e repetições retóricas são blindados contra `CUT_AUTO` e categorizados como `SEMANTIC_REVIEW_REQUIRED`.
5. **Zero Hardcodes de Vídeos:** Proibido qualquer termo ou entidade específica de vídeos gravados. Regras universais verificadas por teste automatizado de busca léxica.

---

## 2. Estatísticas Agregadas do Shadow Run

Executado sobre **5 jobs reais** (3 históricos de avaliação + 2 adicionais):
- `2026-09-26_22-22-22_2026-09-30_235518` (Job A)
- `2026-09-26_22-44-37_2026-09-30_235230` (Job B)
- `2026-09-26_21-53-36_2026-09-30_235949`
- `2026-09-26_23-13-07_2026-09-30_234813`
- `2026-09-26_21-22-22_2026-10-01_000634`

### Totais Gerais
- **Total de Segmentos Analisados:** `721`
- **Total de Candidatos Identificados:** `55` (7.6% dos segmentos)

### Por Ação Sugerida
| Ação Sugerida | Quantidade | Percentual | Descrição |
| :--- | :---: | :---: | :--- |
| **`CUT_AUTO`** | **4** | 7.3% | Evidência mecânica rigorosa (prefixo abandonado / repetição literal) |
| **`POSSIBLE_CUT`** | **5** | 9.1% | Candidatos prováveis de corte (falsos começos ou alinhamentos parciais) |
| **`SEMANTIC_REVIEW_REQUIRED`** | **46** | 83.6% | Casos com ambiguidade, sobreposição tópica ou discurso protegido |

### Por Tipo de Candidato
| Tipo de Candidato | Quantidade |
| :--- | :---: |
| **`FALSE_START`** | 41 |
| **`SEMANTIC_REVIEW_REQUIRED`** | 8 |
| **`PREFIX_RESTART`** | 5 |
| **`NEAR_LITERAL_REPETITION`** | 1 |
| **`EXPLICIT_RESTART`** | 0 *(nos 5 jobs analisados, o locutor utilizou prefixos e falsos começos em vez de comandos de voz explícitos)* |
| **`SELF_CORRECTION_PATTERN`** | 0 |

*(Arquivo agregado completo gerado em [`MECHANICAL_VNEXT_SHADOW_SUMMARY.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_SHADOW_SUMMARY.json))*

---

## 3. Exemplos Estruturais Observados no Shadow Run

*(Exemplos extraídos diretamente das transcrições reais para auditoria estrutural)*

### Exemplo 1: `PREFIX_RESTART` (`CUT_AUTO`)
- **Job:** `2026-09-26_21-53-36_2026-09-30_235949` (00:47 - 00:49)
- **Texto Anterior (A):** *"São problemas, são, mas são problemas."*
- **Texto Atual (B):** *"São problemas, são, mas são problemas que foram acarretados por conta desse problema em específico que poucas pessoas falam sobre..."*
- **Sinais:** 6 palavras iniciais idênticas em B; A é um prefixo truncado de B.

### Exemplo 2: `PREFIX_RESTART` (`CUT_AUTO`)
- **Job:** `2026-09-26_21-53-36_2026-09-30_235949` (11:06 - 11:11)
- **Texto Anterior (A):** *"Que em 59, no Brasil, existia um trator."*
- **Texto Atual (B):** *"Que em 59, no Brasil, existia um trator para cada 588 trabalhadores contra..."*
- **Sinais:** 8 palavras iniciais idênticas; A foi interrompido e continuado na íntegra em B.

### Exemplo 3: `PREFIX_RESTART` (`CUT_AUTO`)
- **Job:** `2026-09-26_23-13-07_2026-09-30_234813` (05:17 - 05:21)
- **Texto Anterior (A):** *"a plataforma vai fazer uma coisa muito poderosa E"*
- **Texto Atual (B):** *"a plataforma vai fazer uma coisa muito poderosa Porque ela vai transformar o meu eu de não conhecer o Juninho..."*
- **Sinais:** 8 palavras de prefixo estrito com conjunção hesitante "E" abandonada.

### Exemplo 4: `NEAR_LITERAL_REPETITION` (`SEMANTIC_REVIEW_REQUIRED`)
- **Job:** `2026-09-26_21-22-22_2026-10-01_000634` (06:04 - 06:07)
- **Texto Anterior (A):** *"E isso é legal."*
- **Texto Atual (B):** *"E isso é legal."*
- **Sinais:** Frase de apenas 4 palavras com alta probabilidade de repetição retórica ou ênfase estilística. Devidamente protegida contra `CUT_AUTO` mecânico.

---

## 4. Fila de Revisão Humana Cega (`MECHANICAL_VNEXT_REVIEW.json`)

Foi gerada a amostra estruturada contendo **45 candidatos** em [`MECHANICAL_VNEXT_REVIEW.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_REVIEW.json).

### Características da Fila:
- **Ausência total de indução:** O documento **não contém** decisões do motor legado, scores de probabilidade estimados, nem regras internas.
- **Campos apresentados:**
  - `candidate_id`
  - `job_id`
  - `timestamp` (`start`, `end`, formatados em MM:SS)
  - `texto_anterior`
  - `texto_atual`
  - `candidate_type`
  - `suggested_action`
  - `human_label: null`
- **Rótulos padronizados para preenchimento pelo usuário:**
  - `TRUE_RETAKE`
  - `KEEP_ELABORATION`
  - `KEEP_SPECIFICATION`
  - `KEEP_EXAMPLE`
  - `KEEP_CONTINUATION`
  - `KEEP_INTENTIONAL_REPETITION`
  - `OTHER_KEEP`
  - `UNCERTAIN`

---

## 5. Arquivos Criados nesta Fase

1. [`video_editor/analyzer/mechanical_vnext.py`](file:///d:/Workspace/Projetos/VideoEditor/video_editor/analyzer/mechanical_vnext.py): Implementação central do `MechanicalCutFinderVNext`.
2. [`tests/test_mechanical_vnext.py`](file:///d:/Workspace/Projetos/VideoEditor/tests/test_mechanical_vnext.py): Suite de 10 testes unitários cobrindo todos os invariantes da Fase 2.
3. [`scripts/evaluate_mechanical_vnext.py`](file:///d:/Workspace/Projetos/VideoEditor/scripts/evaluate_mechanical_vnext.py): Script de avaliação shadow e geração da fila de revisão humana.
4. [`MECHANICAL_VNEXT_SHADOW_SUMMARY.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_SHADOW_SUMMARY.json): Resumo estatístico agregado dos 5 jobs.
5. [`MECHANICAL_VNEXT_REVIEW.json`](file:///d:/Workspace/Projetos/VideoEditor/MECHANICAL_VNEXT_REVIEW.json): Fila de 45 candidatos formatada para revisão humana cega.

---

## 6. Resultado da Suite Completa de Testes (`python -m pytest tests/`)

```text
============================= test session starts =============================
platform win32 -- Python 3.11.0, pytest-9.1.1, pluggy-1.6.0
rootdir: D:\Workspace\Projetos\VideoEditor
plugins: anyio-4.14.2, asyncio-1.4.0, cov-6.3.0
collected 294 items

tests\test_api.py ........                                               [  2%]
tests\test_brain.py .....                                                [  4%]
tests\test_editorial_trim.py ...............                             [  9%]
tests\test_evaluation.py ...                                             [ 10%]
tests\test_exporters.py ..                                               [ 11%]
tests\test_fase_1a.py ............                                       [ 15%]
tests\test_fase_1b.py ............                                       [ 19%]
tests\test_fase_1b_1.py ........                                         [ 22%]
tests\test_grounding.py ....                                             [ 23%]
tests\test_grounding_adversarial.py ...........                          [ 27%]
tests\test_grounding_retrieval.py ..............                         [ 31%]
tests\test_llm_resource_manager.py .......                               [ 34%]
tests\test_mechanical.py ..............                                  [ 39%]
tests\test_mechanical_vnext.py ..........                                [ 42%]
tests\test_persona.py .....                                              [ 44%]
tests\test_phase1_contract.py .............                              [ 48%]
tests\test_provenance_anti_laundering.py .......                         [ 51%]
tests\test_risk_1c_shadow.py ................                            [ 56%]
tests\test_risk_analyzer.py ....                                         [ 57%]
tests\test_risk_engine_v2.py ................                            [ 63%]
tests\test_security_and_jobs.py ..........                               [ 66%]
tests\test_silence_compressor.py ......                                  [ 68%]
tests\test_studio.py .....                                               [ 70%]
tests\test_title_atom_provenance.py ......                               [ 71%]
tests\test_title_challenger_r2.py ..........                             [ 75%]
tests\test_title_cross_job_isolation.py ....                             [ 77%]
tests\test_title_engine.py ............                                  [ 81%]
tests\test_title_human_review_integrity.py .......                       [ 83%]
tests\test_title_review_endpoints.py ......                              [ 85%]
tests\test_title_review_readiness.py .......                             [ 88%]
tests\test_title_round_2_final.py ..............                         [ 92%]
tests\test_title_v2_shadow.py ..............                             [ 97%]
tests\test_video_context_provenance.py .......                           [100%]

================= 294 passed, 1 warning in 165.13s (0:02:45) ==================
```

---

## 7. Próximos Passos e Status de Parada

- O classificador semântico (`SemanticRetakeClassifier`) **não foi implementado**.
- O motor `VNext` **não foi conectado à produção**.
- O arquivo `decisions.json` real de nenhum job foi alterado.
- Nenhuma regra foi reajustada pós-avaliação.

**STATUS = QUALITY_NOT_YET_HUMAN_VALIDATED (Aguardando Revisão Humana Cega)**
