# FASE 1C — RISKENGINE × FACTUAL BACKBONE: SHADOW INTEGRATION
**Data:** 2026-10-03  
**Status da Integração:** `SHADOW_APPROVED` (Contenção Estrita Preservada, Sem Alteração em Produção)  
**Escopo:** Integração em modo sombra do RiskEngine ao novo Factual Backbone (ClaimLedger + Retrieval Real + Adjudicação Semântica + GroundingJudge).

---

## 1. BASELINE CONGELADO DO RISKENGINE (`RISK_PRE_1C_MANIFEST.json`)

Antes de qualquer modificação de código ou integração, foi gerado o manifesto forense criptográfico imutável com os hashes SHA-256 de todos os arquivos relevantes do RiskEngine:

| Arquivo | Tamanho (bytes) | SHA-256 |
|---|:---:|---|
| `video_editor/risk/__init__.py` | 134 | `d690aa85f5e554bb70e06ae34b3f8cb151e6008e7343e06cf6d425b064883446` |
| `video_editor/risk/candidate_filter.py` | 6.721 | `2ffc9fe93f545a27eb294e0192e21b77f98c8cbe394a53075c3ef9d1c1a9c118` |
| `video_editor/risk/engine.py` | 71.077 | `e2a74c2fa23ae73678eb139a0362c41935764d262b9f36f0e4b9ef3e6e34375b` |
| `video_editor/risk/schema.py` | 3.398 | `b71c77ec34789508eec9313ea59d3326759c5d2c676ebf61a15328fc3ca01f41` |
| `video_editor/analyzer/base.py` | 3.090 | `542a229c1d68019e13b8a36d2c49c7f66a26d7fce533cf2efad75aa7852c0883` |
| `video_editor/analyzer/risk_analyzer.py` | 14.887 | `f047ffaa2d59ff9436ca5a1e285d852cb5b67272719c8d0ea6dfa539265f84d0` |
| `video_editor/artifacts/dag.py` | 4.673 | `9ebfdc725514f4470be315c13e54b6d4b2ee708170d4cfa186d63bb1da5ddb8d` |
| `video_editor/artifacts/registry.py` | 16.682 | `f764a75317b6dc183921350a41d0824b22cff3df4ebc858591efcc70d057a151` |
| `video_editor/artifacts/schema.py` | 1.868 | `3a5d898ee3144d2d6c141753c15aa313365991873138f3fe6b98e16ea116b9b3` |
| `video_editor/title/implication_analyzer.py` | 13.917 | `9fa733d838bb5cf451458eb0938b8ff7cfb3da0538a8e32c02111195aa12a7bf` |
| `tests/test_risk_analyzer.py` | 8.878 | `07f59d99214736f8daec3ffad937ca253e7f4577eeea5a882a690e4a77bcbf9d` |
| `tests/test_risk_engine_v2.py` | 8.650 | `b99914c679a7852c502b489be1f609e99a8cb40ff87d1ea2da4e3f46f3661845` |

O arquivo manifesto completo está persistido em: `RISK_PRE_1C_MANIFEST.json`.

---

## 2. MAPEAMENTO DOS INPUTS REAIS DO RISKENGINE

Auditoria minuciosa das entradas consumidas pelo motor de risco:

| Input | Status Real | Onde / Como é Lido | Papel no Baseline | Papel no Modo Grounded (1C) |
|---|:---:|---|---|---|
| **transcript** | `REAL` | `segment["transcript"]` | Texto falado primário de cada segmento | Texto falado primário (inalterado) |
| **VideoContext** | `REAL` | `video_context` (`VideoContextDoc`) | Entidades centrais e tese do vídeo | Usado na resolução de antecedentes e escopo temático |
| **Claims** | `REAL` | `claims` (`List[ClaimItem]`) | Mapeamento heurístico por overlap léxico | Mapeamento hierárquico estrito via `RiskFactualContextAdapter` |
| **old verification_status** | `LEGACY` | `claim.verification_status` | Status legado herdado de JSON antigo | **Substituído** por `factual_context.grounding_verdict` |
| **ResearchSources** | `REAL / UNUSED` | `research/sources.json` | Não era lido diretamente pelo RiskEngine | Lido indiretamente via `GroundingEvaluation.source_id` |
| **GroundingResults** | `NOVO` | `grounding_results.json` | Não existia no baseline do RiskEngine | Injeta veredito, adjudicação, relação semântica e chunks |
| **target / coreference** | `REAL` | `resolve_coreference` | Resolução interna via janela `[-2, +2]` | Resolução interna preservada + verificação de conflito de entidade |
| **context window** | `REAL` | `context_window` (`[-2, +2]`) | Coerência discursiva e anáfora | Contexto temporal e discursivo preservado (5 segmentos) |

---

## 3. ARQUITETURA DO `RiskFactualContextAdapter`

Implementado no módulo `video_editor/risk/factual_adapter.py`.

### 3.1. Hierarquia Estrita de Vinculação de Segmentos (Claim Linking)
Para erradicar vinculações espúrias por simples overlap de palavras soltas ou números isolados, a vinculação segue uma precedência obrigatória de 4 níveis:

1. **Hierarchy 1 — Exact Support Segment ID:**  
   `seg_id in claim.support_span_ids or seg_id in claim.segment_ids`.  
   *Regra de Plausibilidade Temporal:* Se tanto o segmento quanto a claim registrarem timestamps não-nulos, exige proximidade temporal ($\Delta t \le 5.0\text{s}$) para impedir desvios de numeração sequencial legada.
2. **Hierarchy 2 — Support Span Temporal Overlap:**  
   Sobreposição temporal efetiva $\ge 0.3\text{s}$ com qualquer `SupportSpan` da claim ou com o intervalo `[start_time, end_time]` da claim.
3. **Hierarchy 3 — EditorUnit / Context Match:**  
   Coincidência exata de capítulo estrutural (`editor_unit_id`).
4. **Hierarchy 4 — Semantic Proposition Match:**  
   Subcadeia proposicional normalizada de no mínimo 25 caracteres contíguos.
5. **Hierarchy 5 — Detecção Explícita de Ambiguidade:**  
   Se mais de uma claim colidir no mesmo nível de hierarquia, o adapter **não adivinha**: retorna categoricamente `(None, 0.50, AmbiguityStatus.AMBIGUOUS_CLAIM_LINK)`.

### 3.2. Bloqueio de Conflito de Entidade (`_has_entity_conflict`)
O adapter compara a entidade resolvida no alvo do segmento com as entidades associadas à claim. Pares sabidamente distintos e litigiosos no domínio financeiro/institucional têm bloqueio explícito de contaminação cruzada:
- `RPPS / Fundo Previdenciário` $\neq$ `FGC / Fundo Garantidor de Créditos`
- `Daniel Vorcaro` $\neq$ `FGC / Governo / Banco Central`
- `Banco Master` $\neq$ `Polícia Federal / FGC`

---

## 4. CONTRATO DE CONSUMO DO RISKENGINE E PRESERVAÇÃO DO BASELINE

### 4.1. Isolamento 100% Idêntico do Baseline
Em `RiskEngineV2.assess_segment` e `analyze_all_segments`:
- Quando `factual_adapter is None`, o motor executa exatamente o caminho do baseline.
- `assessment.grounding_status` permanece `None`, com confiança padrão `0.5`, e as flags geradas não contêm metadados do backbone novo.
- Nenhuma regra discursiva, threshold legal ou lista de entidades conhecidas (`KNOWN_PUBLIC_PERSONS`, `KNOWN_COMPANIES`, `KNOWN_INSTITUTIONS`) foi alterada.

### 4.2. Injeção de Proveniência nas Flags Grounded
No modo shadow integrado:
- As flags geradas carregam:
  - `grounding_artifact_id = "grounding_results"`
  - `grounding_verdict = ctx.grounding_verdict.value`
  - `adjudication_mode = ctx.adjudication_mode`
  - `evidence_chunk_ids = ctx.evidence_chunk_ids`
  - `provenance_valid = ctx.provenance_valid`
  - `factual_context_mode = ctx.factual_context_mode`
- `FACT_CHECK` flags agora refletem o status de checagem documental:
  - Se `SUPPORTED` por fonte primária oficial: a flag `FACT_CHECK` é eliminada (`FLAG_REMOVED`, falso positivo corrigido).
  - Se `CONTRADICTED`: a flag recebe severidade proporcional e cita expressamente o documento oficial refutatório.
  - Se `NOT_ENOUGH_EVIDENCE`: a flag é mantida com justificativa técnica clara de ausência de documentação idônea indexada.

---

## 5. RESULTADOS DO DOUBLE SHADOW RUN EM 6 JOBS REAIS

Execução via `scripts/run_risk_1c_shadow.py` sobre os vídeos reais do repositório:

| Job ID | Descrição do Job | Segmentos | Claims | Grounding Evals | Baseline Flags | Grounded Flags | Deltas | Status DAG |
|---|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `vorcaro_test_sample_2026-09-30_211927` | Banco Master / FGC (Amostra 5 seg) | 5 | 1 | 1 | 1 | 2 | 1 | `CURRENT` |
| `2026-09-26_21-22-22_2026-10-01_000634` | Escândalo Banco Master (179 seg) | 179 | 6 | 6 | 48 | 47 | 7 | `CURRENT` |
| `2026-09-26_21-53-36_2026-09-30_235949` | Produtividade no Brasil (220 seg) | 220 | 9 | 9 | 24 | 30 | 6 | `CURRENT` |
| `2026-09-26_22-44-37_2026-09-30_235230` | Bets e Apostas Online (63 seg) | 63 | 11 | 11 | 9 | 20 | 11 | `CURRENT` |
| `2026-09-26_22-22-22_2026-09-30_235518` | Ficar Rico Devagar (148 seg) | 148 | 12 | 12 | 13 | 23 | 10 | `CURRENT` |
| `2026-09-26_23-02-28_2026-09-30_222427` | Igreja e Sociedade (37 seg) | 37 | 3 | 3 | 1 | 4 | 3 | `CURRENT` |
| **TOTAIS CONSOLIDADOS** | **6 Jobs Avaliados** | **652** | **42** | **42** | **96** | **123** | **38** | **ALL CURRENT** |

### 5.1. Tabela Agregada de Deltas (`RISK_1C_SUMMARY.json`)
- **Total de segmentos analisados:** 652
- **Flags mantidas idênticas:** 94
- **Flags adicionadas (novos alertas factuais contextualizados):** 29
- **Flags removidas (falsos positivos de checagem eliminados):** 2
- **Flags com severidade alterada:** 2
- **Classificação dos Deltas:**
  - `LIKELY_IMPROVEMENT`: 2 (Eliminação comprovada de falsos positivos pelo BACEN)
  - `LIKELY_REGRESSION`: 0 (Zero regressões identificadas)
  - `NEUTRAL`: 614 (Segmentos preservados sem alterações)
  - `AMBIGUOUS`: 36 (Ajustes de justificativa e adição de contexto informativo)

---

## 6. AVALIAÇÃO DOS CASOS HISTÓRICOS DE FRICÇÃO

### Caso A: Segmento Banco Master / FGC (0,60% dos ativos do SFN)
- **Baseline:** Gerava flag `FACT_CHECK MEDIUM` genérica nos segmentos 18 e 25 (*"Dado estatístico ou numérico ('60%') requer checagem de fonte antes da veiculação"*).
- **Adapter Grounded:** Vinculou à claim oficial corroborada pelo Relatório de Estabilidade Financeira do Banco Central do Brasil (`bacen_relatorio_estabilidade_sfn`).
- **Decisão do Risk:** As flags `FACT_CHECK` dos segmentos 18 e 25 foram **removidas** (`FLAG_REMOVED`).
- **Classificação:** `LIKELY_IMPROVEMENT`. Falso positivo histórico eliminado com respaldo documental autêntico.

### Caso B: Segmento "Segundo a reportagem, empresa é investigada"
- **Baseline:** Sem alvo nomeado no mundo real, não gerava flag legal.
- **Adapter Grounded:** Reconhece o tipo `ATTRIBUTED` e veredito `NOT_ENOUGH_EVIDENCE`.
- **Decisão do Risk:** Respeita o Gate C e os limites estritos da análise legal: **NÃO** infla indevidamente para `LEGAL_REVIEW HIGH` porque o narrador cita terceiro e não há entidade identificável no mundo real nem dano jurídico caracterizado.
- **Classificação:** `NEUTRAL / LIKELY_IMPROVEMENT` (Contenção jurídica preservada).

### Caso C: Segmento Numérico / Estatístico
- **Baseline:** Qualquer número gerava `FACT_CHECK UNVERIFIED`.
- **Adapter Grounded:**
  - Quando comprovado por fonte oficial (`SUPPORTED`): a flag cai.
  - Quando refutado categoricamente (`CONTRADICTED`, ex: FGC é dinheiro público no segmento 6): a flag é gerada com citação literal da fonte oficial refutatória.
  - Quando não documentado (`NOT_ENOUGH_EVIDENCE`): mantém o alerta registrando ausência de documentos indexados.
- **Classificação:** `LIKELY_IMPROVEMENT`.

### Caso D: Humor / Ironia
- **Baseline:** `RiskCandidateFilter` filtra piadas e hipérboles.
- **Adapter Grounded:** O factual backbone respeitou integralmente o discurso discursivo, sem fabricar acusações factuais em trechos coloquiais.
- **Classificação:** `NEUTRAL` (Zero contaminação em segmentos leves).

### Caso E: Colisão de Entidades (RPPS vs FGC; Daniel Vorcaro vs Banco Master)
- **Baseline:** Proximidade temporal podia induzir confusão de antecedentes.
- **Adapter Grounded:** A barreira `_has_entity_conflict` rejeita vínculos de evidências entre órgãos previdenciários e fundos garantidores ou entre sócios e pessoas jurídicas autônomas.
- **Classificação:** `LIKELY_IMPROVEMENT`.

---

## 7. INTEGRAÇÃO NO DAG DE ARTEFATOS (`ArtifactRegistry`)

O DAG formal em `video_editor/artifacts/dag.py` foi atualizado:
```python
"RISK_ASSESSMENT": ["TRANSCRIPT", "VIDEO_CONTEXT", "CLAIMS", "GROUNDING_RESULTS"]
```

### Comportamento do Ciclo de Vida:
1. **Estado Normal:** Quando `claims.json` e `grounding_results.json` possuem hashes válidos e procedência `REAL`, `risk_assessment` é avaliado como `CURRENT`.
2. **Invalidação em Cascata (Gate E):** Se qualquer chunk de evidência ou arquivo `grounding_results.json` for alterado ou corrompido em disco, o `ArtifactRegistry` detecta a quebra de hash do input e rebaixa `risk_assessment` para `STALE` imediatamente.
3. **Contenção de Proveniência:** Artefatos com proveniência desconhecida (`UNKNOWN_PROVENANCE`) impedem que seus dependentes sejam apresentados como confiáveis.

---

## 8. RELATÓRIO DOS NEGATIVE SAFETY GATES (A–F)

Todos os portões de segurança negativa foram testados formalmente e aprovados na suíte:

| Portão de Segurança | Asserção Testada | Resultado do Teste |
|---|---|:---:|
| **Gate A** | `NOT_ENOUGH_EVIDENCE` nunca é tratado como `CONTRADICTED` ou `SUPPORTED` | **PASS** |
| **Gate B** | `SEMANTIC_REVIEW_REQUIRED` nunca gera certeza factual (`is_calibrated=False`) | **PASS** |
| **Gate C** | Acusação atribuída não constitui prova material nem força `LEGAL_REVIEW HIGH` | **PASS** |
| **Gate D** | Evidência condicional/hipotética não refuta fato histórico consumado | **PASS** |
| **Gate E** | Corrupção ou desatualização em `grounding_results` invalida `risk_assessment` no DAG | **PASS** |
| **Gate F** | Evidência com proveniência inválida não pode produzir `SUPPORTED` | **PASS** |

---

## 9. SUÍTE COMPLETA DE TESTES (`tests/`)

Executado no terminal sem `--ignore` ou exclusões:
```bash
python -m pytest tests/
```

### Métricas de Execução:
- **Total coletado:** 183 itens
- **Aprovados:** 183 (100%)
- **Falhas:** 0
- **Warnings:** 1 (`StarletteDeprecationWarning` de compatibilidade `httpx` em `test_api.py`)
- **Duração total:** 102.01s (0:01:42)
- **Status Geral:** **PASS (183/183)**

---

## 10. ARTEFATOS ENTREGUES NESTA FASE

1. `RISK_PRE_1C_MANIFEST.json`: Manifesto criptográfico SHA-256 de baseline.
2. `RISK_1C_DELTAS.json`: Registro completo de todos os 38 deltas observados entre baseline e grounded mode.
3. `RISK_1C_SUMMARY.json`: Sumário consolidado das métricas, estatísticas de classificação e avaliação dos casos históricos.
4. `jobs/<job_id>/analysis/risk_1c_shadow.json`: Persistência individual do resultado shadow em cada um dos 6 jobs avaliados.
5. `tests/test_risk_1c_shadow.py`: Suíte permanente de regressão cobrindo os gates A–F e vinculação hierárquica.
6. `video_editor/risk/factual_adapter.py`: Implementação do adapter de consumo factual.
7. `video_editor/risk/engine.py`: Integração em modo sombra preservando 100% o baseline.
