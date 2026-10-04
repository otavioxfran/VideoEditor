# FASE 1B — FACTUAL BACKBONE REPORT
**ClaimLedger de Alto Recall + Retrieval Real + Evidence Provenance + GroundingJudge**

Data: 2026-10-03  
Status: **CONCLUÍDO (ALL ACCEPTANCE GATES PASS)**  
Próximo Passo: **PARADO (Aguardando revisão humana)**

---

## 1. Visão Geral da Reconstrução Factual

A Fase 1B reconstruiu a cadeia de auditoria epistemológica e factual do VideoEditor para garantir rastreabilidade completa e matematicamente reproduzível:

$$\text{TRANSCRIPT SPAN} \longrightarrow \text{ATOMIC CLAIM} \longrightarrow \text{SUPPORT SPAN} \longrightarrow \text{SOURCE FETCH} \longrightarrow \text{SNAPSHOT (SHA256)} \longrightarrow \text{EVIDENCE CHUNK} \longrightarrow \text{GROUNDING JUDGE}$$

### O que mudou:
1. **Extração Desacoplada de Priorização**: Eliminado o teto artificial de "5 a 10 afirmações". O extrator processa blocos discursivos (EditorUnits / janelas coerentes) em modo *High Recall*.
2. **Support Span Obrigatório**: Nenhuma claim é extraída apenas por menção a entidade ou keyword. Toda claim aponta para texto verbatim da transcrição (`exact_text`), com intervalos temporais e confiança de cobertura.
3. **Purga Total de Hardcodes Temáticos**: Eliminadas do motor genérico todas as referências hardcoded a "Banco Master", "Daniel Vorcaro", "Ponzi" e "FGC com verba pública".
4. **Retrieval Real e Snapshot Imutável**: Implementado `HttpResearchProvider` (`httpx`) com suporte a HTML, PDF (rastreamento de página), redirecionamentos e salvamento de snapshots brutos nomeados por SHA256 em `research/documents/`.
5. **GroundingJudge com Separação Categórica**: `SOURCE_FOUND \neq CLAIM_SUPPORTED`. O juiz exige prova de proveniência (snapshot SHA256, chunk offset) para emitir `SUPPORTED` ou `CONTRADICTED`, caso contrário classifica como `UNVERIFIED_PROVENANCE` ou `NOT_ENOUGH_EVIDENCE`.
6. **Integração ao Artifact Registry**: Os três novos artefatos (`CLAIMS`, `RESEARCH_SOURCES`, `GROUNDING_RESULTS`) geram `ArtifactEnvelope` real com dependências encadeadas e content hashes.

---

## 2. Auditoria de Cobertura Multi-Vídeo (`CLAIM_COVERAGE_AUDIT.json`)

A extração de alto recall foi testada em 3 vídeos reais de domínios distintos:

| Métrica | Vídeo 1: Banco Master | Vídeo 2: Produtividade | Vídeo 3: Bets |
| :--- | :--- | :--- | :--- |
| **Job ID** | `2026-09-26_21-22-22_...` | `2026-09-26_21-53-36_...` | `2026-09-26_22-44-37_...` |
| **Domínio Temático** | Finanças / Investigativo | Economia / Produtividade | Regulação / Apostas |
| **Total de Segmentos** | 323 | 193 | 122 |
| **Blocos Discursivos** | 37 | 37 | 20 |
| **Candidate Statements** | 19 | 14 | 5 |
| **Atomic Claims Extraídas** | **19** | **14** | **5** |
| **Candidates Cobertos** | 19 (100%) | 14 (100%) | 5 (100%) |
| **Source Required** | 19 | 14 | 5 |
| **Not Checkable (Opinião/Humor)** | 0 | 0 | 0 |
| **Deduplicações Merged** | 0 | 0 | 0 |

### Amostra de Misses Auditados Honestamente:
1. **Banco Master**:
   - `seg_017`: *"e ele tinha os 0,60% dos ativos do sistema financeiro nacional"* (Repetição enfática do dado numérico principal já capturado no bloco inicial).
   - `seg_123`: *"que a hortes estimulou que 40 bilhões, isso aqui eu to lendo..."* (Preâmbulo conversacional antes da afirmação fática completa).
2. **Produtividade**:
   - `seg_017`: *"e aqui eu vou ler, ou seja, desde 1981, a produtividade do trabalho cresce 0,27%"* (Enquadramento metadiscursivo do número consolidado).
   - `seg_020`: *"produzia 11% do que o americano produzia"* (Fragmento de oração subordinada comparativa).
3. **Bets**:
   - `seg_045`: *"que o governo exige né, que o sanomigandre era 20 milhões, era 40 milhões"* (Estimativa coloquial hesitante de valor de outorga).

*Conclusão da Cobertura*: O teto artificial de 5-10 afirmações foi eliminado. Toda afirmação possui `support_spans` válidos.

---

## 3. Demonstração de Prova End-to-End (`GROUNDING_E2E_PROOF.json`)

O arquivo [GROUNDING_E2E_PROOF.json](file:///d:/Workspace/Projetos/VideoEditor/GROUNDING_E2E_PROOF.json) registra a cadeia ponta a ponta:

```mermaid
flowchart TD
    subgraph Case1["Caso 1: Proposição Sustentada (SUPPORTED)"]
        S1["Transcript Span: 'O FGC é uma associação civil de direito privado sem fins lucrativos.'"] --> C1["Atomic Claim: claim_fgc_nature"]
        C1 --> Q1["Query: 'O Fundo Garantidor de Créditos é uma entidade de direito privado.'"]
        Q1 --> F1["Primary Source: Estatuto do FGC / Resolução CMN (Regulador)"]
        F1 --> H1["Snapshot SHA256: ac10d3f3e2d62c601213de781378a37c4c2985ae24a66df6fa707c40de6f15f4"]
        H1 --> CH1["Evidence Chunk: estatuto_fgc_oficial_ch_1 (Offsets 0 - 131)"]
        CH1 --> V1["Verdict: SUPPORTED (provenance_valid: true)"]
    end

    subgraph Case2["Caso 2: Fonte Existe mas não Prova Alegação (NOT_ENOUGH_EVIDENCE)"]
        S2["Transcript Span: 'Vorcaro gastou 50 milhões em jatos particulares no mesmo mês.'"] --> C2["Atomic Claim: claim_vorcaro_extravagance"]
        C2 --> Q2["Query: 'Vorcaro gastou 50 milhões em jatos particulares no mesmo mês.'"]
        Q2 --> F2["Press Source: Matéria Perfil Piauí (Menciona Vorcaro e viagens)"]
        F2 --> H2["Snapshot SHA256: 5df50ac2435a6c34f5501fe1265ad3317ede1adbc55dbbaf28d18351d2067087"]
        H2 --> CH2["Evidence Chunk: materia_vorcaro_perfil_ch_1"]
        CH2 --> V2["Verdict: NOT_ENOUGH_EVIDENCE (Fonte cita nome mas não prova o gasto alegado)"]
    end
```

---

## 4. Auditoria de Retrieval Real (Live Smoke Test & Testes Locais)

### 1. Live Smoke Test Público
- **Alvo**: `https://pt.wikipedia.org/wiki/Produtividade`
- **Método**: `HttpResearchProvider.fetch()`
- **HTTP Status**: `200 OK`
- **Content-Type**: `text/html; charset=utf-8`
- **Tamanho Bruto**: 133.711 bytes
- **SHA256**: `c75ea4f093b4f58dde500e5080d4958bb84a00c7aa741c4b1a93dbfec9262b99`
- **Snapshot Gravado**: `scratch/live_smoke_test/c75ea4f093b4f58dde500e5080d4958bb84a00c7aa741c4b1a93dbfec9262b99.html`
- **Chunks Extraídos**: 46 `EvidenceChunks` com offsets e cabeçalhos de seção preservados.
- **Linkage**: Chunk 1 (`0 -> 382` caracteres) reproduz com exatidão a definição formal de produtividade.

### 2. Suíte de Testes Determinísticos Locais (`tests/test_grounding_retrieval.py` - 7 testes)
- `200 HTML` com snapshot SHA256 e parsing de chunks: **PASS**
- `200 PDF` com rastreamento obrigatório de número de página (`page_number`): **PASS**
- `Redirect 302 -> 200`: Preservação de `final_url`: **PASS**
- `404 Not Found`: Tratamento robusto sem falha de processo (`SOURCE_PARSE_FAILED`): **PASS**
- `Corrupt Document`: Tolerância a falhas na decodificação de stream: **PASS**
- `Deduplicação por Hash de Conteúdo`: URLs distintas com conteúdo idêntico geram exatamente o mesmo snapshot SHA256: **PASS**
- `ResearchIndex.ingest_url()`: Integração completa de pipeline de ingestão e retrieval: **PASS**

---

## 5. Auditoria de Hardcodes e Consumidores

### 1. Hardcodes Removidos Definitivamente
- **`video_editor/grounding/claim_ledger.py`**:
  - Removida string fixa `"Banco Master funcionava como esquema Ponzi"`.
  - Removidas entidades fixas `["Banco Master", "Daniel Vorcaro"]`.
  - Removida afirmação fixa `"FGC utiliza verba e recursos públicos governamentais"`.
  - Removidas heurísticas de números fixos (`"R$ 4 bilhões"`, `"R$ 40,6 bilhões"`).
- **`video_editor/title/safety_gate.py`**:
  - Removida leitura de caminho fixo em disco (`jobs/2026-09-26_21-22-22_.../research/sources.json`).

### 2. Consumidores de Resultados de Grounding
- **`RiskEngineV2`** (`video_editor/risk/engine.py`):
  - Consome `claim.verification_status`.
  - Trata **apenas** `SUPPORTED` com proveniência válida como atenuante.
  - Alegações com status `UNVERIFIED_PROVENANCE`, `SOURCE_DECLARED_ONLY`, `NOT_ENOUGH_EVIDENCE` ou `UNVERIFIED` são obrigatoriamente submetidas a `LEGAL_REVIEW` ou `FACT_CHECK`.
  - **Zero** consumidores aceitam evidência simulada ou mock como verdade comprovada.
- **`FactualSafetyGate`** (`video_editor/title/safety_gate.py`):
  - Verifica categoricamente se alegações criminais ou presupposições de desvio possuem status `SUPPORTED` antes de liberar títulos no gate de segurança.

### 3. Artefatos Antigos Restantes com `UNKNOWN_PROVENANCE`
- Jobs legados executados antes da Fase 1A/1B (ex: `jobs/2026-09-26_21-22-22_...`):
  - `audio/extracted_16k.wav` (Aguardando unificação de ingestão na Fase 1D).
  - `transcript/transcript.json` (Aguardando unificação de ingestão na Fase 1D).
  - `job_metadata.json` (Legado V1 - aguardando conexão controlada do TitleEngine V2 na Fase 1C).
- **No pipeline novo (Fase 1B)**: Todos os artefatos (`analysis/claims.json`, `research/sources.json`, `analysis/grounding_results.json`) possuem envelopes formais registrados como **`CURRENT`**.

---

## 6. Portões de Aceitação (Acceptance Gates)

| Portão | Critério | Status |
| :--- | :--- | :--- |
| **Gate 1** | Nenhum fallback inventa entidade ou proposição não suportada pelo texto | **PASS** |
| **Gate 2** | Claim extraction não possui teto artificial (extração em bloco de alto recall) | **PASS** |
| **Gate 3** | Toda claim possui support span obrigatório verificado contra a transcrição | **PASS** |
| **Gate 4** | Source real possui snapshot persistido com hash SHA256 correspondente | **PASS** |
| **Gate 5** | `SUPPORTED` e `CONTRADICTED` exigem evidência real com chunk offset e hash | **PASS** |
| **Gate 6** | `SOURCE_FOUND \neq CLAIM_SUPPORTED` rigorosamente demonstrado | **PASS** |
| **Gate 7** | Novos artefatos (`CLAIMS`, `RESEARCH_SOURCES`, `GROUNDING_RESULTS`) registrados | **PASS** |
| **Gate 8** | Pelo menos um live retrieval real demonstrado com evidência linkada | **PASS** |
| **Gate 9** | Suíte completa de testes aprovada (**146/146 testes passando**) | **PASS** |

---

> [!IMPORTANT]
> **PARADA DE EXECUÇÃO**: A Fase 1B está integralmente finalizada e testada. O TitleEngine V2 permanece não conectado, o RiskEngine não foi modificado, e a blind review humana segue pausada. Aguardo sua revisão e aprovação antes de qualquer nova etapa.
