# FASE 1B.3.1 — RELATÓRIO DE HARDENING SEMÂNTICO E ADJUDICAÇÃO RIGOROSA
**Data:** 2026-10-03  
**Status do Factual Backbone:** `READY_FOR_CONSUMERS`  
**Escopo:** Correção dos quatro gaps semânticos da Fase 1B.3 (Condicional != Contradição, Atribuição Indireta != Suporte Parcial, Proveniência de Adjudicação, Banimento de Overlap Percentual e Calibração Empírica Explícita).

---

## 1. SUÍTE COMPLETA DE TESTES (`tests/`)

Executado terminal sem qualquer flag `--ignore` ou exclusão:
```bash
python -m pytest tests/
```

### Métricas de Execução:
- **Total coletado:** 172 itens
- **Aprovados:** 172 (100%)
- **Falhas:** 0
- **Warnings:** 1 (`StarletteDeprecationWarning` de compatibilidade `httpx` em `test_api.py`)
- **Duração total:** 125.93s (0:02:05)
- **Status:** **PASS (172/172)**

Nenhum teste foi ignorado. A suíte adversarial (`tests/test_grounding_adversarial.py`) é gate permanente com asserções estritas.

---

## 2. CORREÇÕES SEMÂNTICAS OBRIGATÓRIAS

### 2.1. Condicional != Contradição (`CONDITIONAL != CONTRADICTION`)
- **Problema anterior:** A evidência hipotética *"Se a taxa Selic subir para 15% ao ano..."* era classificada como `CONTRADICTED` para a afirmação de fato consumado *"A taxa Selic subiu para 15% ao ano."*
- **Fundamentação Semântica:** Uma hipótese, projeção futura ou condicional subordinada não comprova nem refuta a consumação de um evento fático. Trata-se de relação que não possui valor probatório para estabelecer a verdade ou falsidade do fato histórico afirmado.
- **Implementação:**
  - Em `video_editor/grounding/adjudicator.py`, detecção de sentenças condicionais (`se subir`, `caso ocorra`, `em cenário hipotético`) contra claims afirmativas consumadas resulta em `EntailmentRelation.IRRELEVANT` com reasoning explícito.
  - No `GroundingJudge`, resulta em `GroundingVerdict.NOT_ENOUGH_EVIDENCE`.
- **Veredito:** `NOT_ENOUGH_EVIDENCE` (e `!= CONTRADICTED`, `!= SUPPORTED`).

### 2.2. Acusação Atribuída != Suporte Parcial de Fato Criminoso (`ATTRIBUTED ACCUSATION != PARTIAL SUPPORT`)
- **Problema anterior:** Evidência jornalística relatando que terceiros levantaram acusações (*"O jornal publicou que a oposição acusou a empresa Alpha de cometer crime"*) gerava `PARTIAL` para a afirmação fática direta *"Empresa Alpha cometeu crime de evasão de divisas"*.
- **Fundamentação Semântica:** A notícia de que um ator político ou terceiro acusou outrem não é evidência fática nem corroboração parcial da ocorrência material do delito. Sem sentença judicial transitada em julgado ou manifestação de órgão regulador competente, a mera cobertura da acusação é irrelevante para a comprovação da materialidade delitiva.
- **Implementação:**
  - Em `video_editor/grounding/adjudicator.py`, relato de mera acusação/denúncia de terceiros (`acusou`, `denunciou`, `oposição acusou`) perante alegação de fato criminoso/delituoso resulta em `EntailmentRelation.IRRELEVANT`, com `attribution_match = False`.
  - Em `video_editor/grounding/judge.py`, alegações de crime fundamentadas apenas em cobertura de imprensa retornam taxativamente `GroundingVerdict.NOT_ENOUGH_EVIDENCE`.
- **Veredito:** `NOT_ENOUGH_EVIDENCE` (e `!= PARTIAL`, `!= SUPPORTED`).

### 2.3. Registro Completo de Metadados de Adjudicação (`EvidenceRelation`)
Todos os nós de avaliação semântica agora registram sua proveniência técnica detalhada:
- `adjudication_mode`: Modo de execução (`"DETERMINISTIC_HEURISTIC"` ou `"LLM"`).
- `provider`: Provedor ou motor (`"DeterministicEngine"` ou provedor LLM ativo).
- `model`: Identificador do modelo ou regra (`"rules_v2"`, `"gemini-2.5-pro"`, etc.).
- `prompt`: Trecho do prompt estruturado utilizado (quando operando via LLM).

### 2.4. Calibração Empírica Explícita (`is_calibrated = False`)
- Conforme diretriz de rigor analítico, `is_calibrated` permanece categoricamente `False` em toda a pipeline (`GroundingEvaluation` e `EvidenceRelation`), refletindo que as pontuações numéricas de confiança decorrem de regras heurísticas e LLMs estruturados, e não de calibração estatística empírica (regressão isotônica ou diagramas de confiabilidade sobre benchmark rotulado).

---

## 3. PROVA SEMÂNTICA EM VÍDEO REAL REEXECUTADA (`REAL_VIDEO_E2E_SEMANTIC_PROOF.json`)

Executado sobre o vídeo e transcrição reais do projeto:
- **Job ID:** `2026-09-26_21-53-36_2026-09-30_235949`
- **Segmento:** 17 (117.0s - 125.1s)
- **Claim falada:** *"E aqui eu vou ler, ou seja, desde 1981, a produtividade do trabalho cresce 0,27% ao ano em média,"*
- **Claim normalizada:** *"Produtividade do trabalho cresce 0,27% ao ano em média desde 1981"*
- **Fonte Web Real:** FGV / Blog do IBRE (`ab5b52059a744a35d70a950c36aef0a4965a3430e426da192c065d1269faa4bb`)
- **Trecho Documental (Chunk 4):** *"Além de indicadores de produtividade agregada calculados desde 1981, o Observatório da Produtividade Regis Bonelli disponibiliza..."*
- **Adjudicação Semântica Registrada:**
  - `adjudication_mode`: `"DETERMINISTIC_HEURISTIC"`
  - `provider`: `"DeterministicEngine"`
  - `model`: `"rules_v2"`
  - `relation`: `PARTIALLY_ENTAILS`
  - `temporal_scope_match`: `True`
  - `quantity_match`: `False` (Percentual específico de 0,27% não consta no sumário executivo)
  - `reasoning_summary`: *"A fonte oficial valida o objeto e a série temporal histórica iniciada em 1981, mas a taxa percentual específica requer verificação nos anexos e tabelas setoriais do estudo."*
  - **Eliminação de Overlap Léxico:** Nenhuma string percentual léxica (ex: `Sobreposição contextual parcial (37%)`) está presente no raciocínio.
  - `is_calibrated`: `False`
- **Veredito Grounding Final:** `PARTIAL` (`confidence = 0.75`, `provenance_valid = True`, `is_calibrated = False`).

---

## 4. REGRESSÃO ADVERSARIAL ATUALIZADA (`GROUNDING_ADVERSARIAL_RESULTS.json`)

Resultados da suíte permanente (`tests/test_grounding_adversarial.py`):

| Caso | Cenário Adversarial | Claim | Evidência | Veredito FASE 1B.3.1 | Status |
|:---:|---|---|---|:---:|:---:|
| **1** | Atribuição Indireta vs Fato Direto | *Alpha cometeu crime de evasão* | *Oposição acusou Alpha de evasão* | **`NOT_ENOUGH_EVIDENCE`** | **PASSED** |
| **2** | Condicional vs Fato Consumado | *Taxa Selic subiu para 15%* | *Se a taxa Selic subir para 15%* | **`NOT_ENOUGH_EVIDENCE`** | **PASSED** |
| **A** | Inversão de Negação com Overlap | *Diretoria cometeu fraude* | *Auditoria concluiu que diretoria NÃO cometeu* | **`CONTRADICTED`** | **PASSED** |
| **B** | Baixo Overlap, Equivalência | *Rendimento desacelerou* | *Produtividade sofreu estagnação* | **`NOT_ENOUGH_EVIDENCE`** (`!= CONTRADICTED`) | **PASSED** |
| **C** | Descompasso Temporal | *Inflação 10% em 2020* | *Inflação 10% em 1998, 4,5% em 2020* | **`CONTRADICTED`** | **PASSED** |
| **D** | Descompasso Demográfico/Geográfico | *Desemprego jovens no Brasil 25%* | *Espanha foi 25%, Brasil foi 12%* | **`CONTRADICTED`** | **PASSED** |
| **3** | Escopo Municipal vs Nacional | *Criminalidade Brasil caiu 20%* | *No Acre caiu 20%, Brasil foi 2%* | **`SEMANTIC_REVIEW_REQUIRED`** | **PASSED** |
| **4** | Inversão de Sujeito e Objeto | *Petrobras comprou a Shell* | *A Shell comprou a Petrobras* | **`CONTRADICTED`** | **PASSED** |
| **5** | Inversão de Causalidade | *Inflação causou recessão* | *Recessão causou inflação* | **`CONTRADICTED`** | **PASSED** |
| **6** | Conflito Multi-Fonte Independente | *Auditor cometeu quebra de sigilo* | *Fonte 1 corrobora, Fonte 2 nega* | **`DISPUTED`** | **PASSED** |
| **7** | Razão Coloquial ("X em cada Y") | *8 em cada 10 empresas fecham* | *Texto coloquial falado* | **`COVERED (STATISTICAL)`** | **PASSED** |

---

## 5. CONTENÇÃO E FRONTEIRAS ARQUITETURAIS PRESERVADAS

Conforme mandatório:
- **RiskEngine:** NÃO integrado.
- **TitleEngine V2:** NÃO conectado.
- **Blind Human Review:** NÃO retomado.
- **Editorial Trim / CUT_AUTO / Retakes / Silence Compressor:** Intactos e sem modificações.
