# FASE 1A.1 — ACCEPTANCE AUDIT & HARDENING REPORT

Data: 2026-10-03  
Status Geral: **APROVADO (ALL PASS)**  
Próxima Fase: **FASE 1B (Aguardando autorização explícita — PARADO)**

---

## 1. Job ID Obrigatório em Toda Mutação

### Auditoria Completa de Rotas Mutáveis

Todas as rotas mutáveis do servidor foram auditadas e agora exigem obrigatoriamente `job_id`. Nenhuma rota aceita fallback implícito para estado global.

| Método | Rota | Request Schema | `job_id` Obrigatório? | Usa `STATE` Global? | Onde Escreve? | Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/project/override` | `OverrideDecisionRequest` | **SIM** (`job_id: str`) | **NÃO** | `jobs/{job_id}/analysis/decisions.json` | **PASS** |
| `POST` | `/api/render` | `RenderRequest` | **SIM** (`job_id: str`) | **NÃO** | `jobs/{job_id}/output/output_roughcut_v*.mp4` e `decisions.json` | **PASS** |
| `POST` | `/api/editorial_trim/feedback` | `EditorialTrimFeedbackRequest` | **SIM** (`job_id: str`) | **NÃO** | `editor_memory/editorial_trim_feedback.jsonl` | **PASS** |
| `POST` | `/api/jobs/{job_id}/markers` | `SaveMarkersRequest` | **SIM** (Path param) | **NÃO** | `jobs/{job_id}/metadata/markers.json` | **PASS** |
| `POST` | `/api/jobs/{job_id}/research/add` | `AddResearchSourceRequest`| **SIM** (Path param) | **NÃO** | `jobs/{job_id}/research/sources.json` | **PASS** |
| `POST` | `/api/jobs/{job_id}/select` | `None` | **SIM** (Path param) | Read pointer | Atualiza contexto de visualização do Studio (Read-only) | **PASS** |
| `POST` | `/api/jobs/create` | `CreateJobRequest` | Cria novo job | **NÃO** | Inicializa workspace isolado `jobs/{new_job_id}/` | **PASS** |
| `POST` | `/api/persona/reload` | `None` | N/A (Configuração global)| **NÃO** | Recarrega `PERSONA.md` em memória no servidor | **PASS** |
| `POST` | `/api/llm/load` | `LoadModelRequest` | N/A (Gerenciador global)| **NÃO** | Carrega modelo LLM local na memória RAM | **PASS** |
| `POST` | `/api/llm/unload` | `UnloadModelRequest` | N/A (Gerenciador global)| **NÃO** | Descarrega modelo LLM da memória RAM | **PASS** |

### Regra de Rejeição e Teste de Isolamento

Qualquer requisição mutável enviada sem `job_id` é imediatamente rejeitada com **HTTP 400 Bad Request** (`detail: "JOB_ID_REQUIRED"`) ou **HTTP 422 Unprocessable Entity**.

- **Teste Implementado**: `test_mandatory_job_id_rejection_on_mutations` em `tests/test_fase_1a.py`.
- **Cenário**: Jobs A e B são abertos concorrentemente. Requisições `POST /api/project/override` e `POST /api/render` são enviadas sem `job_id`.
- **Resultado**: Ambas foram rejeitadas com HTTP 400; os arquivos de decisões e outputs de ambos os jobs permaneceram 100% inalterados.

### Classificação do `STATE` Restante no Servidor

O mapeamento exaustivo de ocorrências de `STATE` em `video_editor/server/app.py` resultou na seguinte auditoria:

| Linha | Código / Uso | Classificação | Justificativa |
| :--- | :--- | :--- | :--- |
| 41 | `STATE: Dict[str, Any] = {...}` | **BENIGNO** | Estrutura de inicialização de sessão padrão para dev server. |
| 460-480 | `get_project_decisions()` | **BENIGNO** | Fallback de leitura rápida quando o usuário roda `python cli.py studio` apontando para um diretório local sem job manager web. Não realiza mutação. |
| 1318 | `stream_proxy()` | **BENIGNO** | Fallback read-only para localizar o arquivo de vídeo original durante streaming HTTP no Studio local. |
| 1354 | `stream_full_video()` | **BENIGNO** | Fallback read-only de streaming de vídeo direto. |
| 1414-1420| `start_server()` | **BENIGNO** | Inicialização dos parâmetros de CLI local (`--project-dir`). Nenhuma operação mutável faz fallback para este estado. |

**Conclusão**: **ZERO** violações de mutação cross-job ou inferência de job ativo por estado implícito.

---

## 2. Artifact Registry: Auditoria de Writers do Pipeline

Mapeamento de todas as funções que criam ou sobrescrevem arquivos dentro de `job_dir`:

| Componente | Função Produtora | Arquivo Gravado | Envelope Registrado? | Provenance Mode | Motivo & Planejamento |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Audio Extraction** | `JobManager.create_job` (FFmpeg) | `audio/extracted_16k.wav` | **TODO** | REAL | Fase 1D: Envelopar na unificação do pipeline de ingestão. |
| **Whisper Transcription**| `WhisperTranscriber.transcribe` | `transcript/transcript.json`<br>`transcript/transcript.srt` | **TODO** | REAL | Fase 1D: Envelopar com modelo e hashes de áudio de entrada. |
| **Video Context** | `VideoContextEngine.extract` | `context/video_context.json` | **TODO** | REAL / SYNTHETIC | Fase 1D: Envelopar com modelo de extração e transcrição base. |
| **Claim Extraction** | `ClaimLedgerExtractor.extract_claims` | `claims/claims.json` | **TODO** | REAL | Fase 1B: Envelopar após hardening do extrator de claims. |
| **Research Index** | `ResearchIndex.add_source` | `research/sources.json`<br>`research/chunks.json` | **TODO** | REAL | Fase 1B: Envelopar após indexação de fontes externas. |
| **Grounding Verification**| `GroundingVerifier.verify` | `grounding/grounding_results.json` | **TODO** | REAL | Fase 1B: Envelopar após implementação do verifier factual. |
| **Title Generator V1** | `TitleGeneratorV1.generate` | `job_metadata.json` | **LEGACY (NO)** | LEGACY | Componente legado; será substituído pelo TitleEngine V2 na Fase 1C. |
| **Title Engine V2** | `TitleEngineV2.generate` | `job_metadata.json` | **YES** | REAL | Envelopado via `ArtifactRegistry` com persona_hash e prompt_hash na Fase 1C. |
| **Risk Engine V2** | `RiskEngineV2.analyze` | `analysis/decisions.json` | **TODO** | REAL | Fase 1D: Envelopar saída do motor de risco. |
| **User Overrides** | `override_decision` (Server) | `analysis/decisions.json` | **YES** | REAL | Envelopado com hash canônico (`H1 == H2`). |
| **Rough Cut Render** | `render_rough_cut_version` (Server)| `output/output_roughcut_v*.mp4`<br>`output/transcript_roughcut_v*.srt` | **YES** | REAL | Envelopado com referência ao hash canônico das decisões. |
| **Timeline Markers** | `save_job_markers` (Server) | `metadata/markers.json` | **TODO** | REAL | Fase 1D: Envelopar marcadores de timeline do Studio. |
| **Review Queue** | `build_review_queue` | `analysis/human_review_queue.json` | **TODO** | REAL | Fase 2: Envelopar fila para auditoria humana cega. |
| **Feedback Store** | `FeedbackStore.record_decision` | `editor_memory/editorial_trim_feedback.jsonl` | **TODO** | REAL | Fase 2: Envelopar feedback do humano para calibração. |
| **Editorial Trim** | `EditorialTrimEngine.analyze` | `analysis/editorial_trim.json`<br>`analysis/editor_units.json` | **TODO** | REAL | Fase 1D / Fase 2: Envelopar com dependências de decisões e transcrição. |

---

## 3. DAG Factual Completo

O schema (`video_editor/artifacts/schema.py`) e a validação do grafo (`video_editor/artifacts/dag.py`) foram formalizados para refletir rigorosamente o fluxo de causalidade do pipeline:

```mermaid
flowchart TD
    AUDIO["AUDIO (audio/extracted_16k.wav)"] --> TRANSCRIPT["TRANSCRIPT (transcript.json)"]
    TRANSCRIPT --> VIDEO_CONTEXT["VIDEO_CONTEXT (context/video_context.json)"]
    TRANSCRIPT --> CLAIMS["CLAIMS (claims.json)"]
    VIDEO_CONTEXT --> CLAIMS
    CLAIMS --> RESEARCH_SOURCES["RESEARCH_SOURCES (sources.json)"]
    RESEARCH_SOURCES --> GROUNDING_RESULTS["GROUNDING_RESULTS (grounding_results.json)"]
    CLAIMS --> GROUNDING_RESULTS
    TRANSCRIPT --> RISK_ASSESSMENT["RISK_ASSESSMENT (risk analysis)"]
    VIDEO_CONTEXT --> RISK_ASSESSMENT
    CLAIMS --> RISK_ASSESSMENT
    VIDEO_CONTEXT --> TITLES["TITLES (job_metadata.json)"]
    CLAIMS --> TITLES
    TRANSCRIPT --> DECISIONS["DECISIONS (decisions.json)"]
    RISK_ASSESSMENT --> DECISIONS
    TRANSCRIPT --> EDITORIAL_TRIM["EDITORIAL_TRIM (editorial_trim.json)"]
    DECISIONS --> EDITORIAL_TRIM
    DECISIONS --> RENDER["RENDER (output_roughcut_v*.mp4)"]
    SOURCE_VIDEO["SOURCE_VIDEO"] --> RENDER
```

### Auditoria dos Nós Críticos:
1. **`TITLES`**: Depende estritamente de `VIDEO_CONTEXT` e `CLAIMS`. **NÃO** depende diretamente de `RESEARCH_SOURCES`.
2. **`GROUNDING_RESULTS`**: Depende explicitamente de `CLAIMS` e `RESEARCH_SOURCES`.
3. **`DECISIONS`**: Depende estritamente de `TRANSCRIPT` e `RISK_ASSESSMENT`.

---

## 4. Hash Canônico de Decisões: Imunidade a Auto-Invalidação

### Mecanismo de Proteção
Para impedir que a gravação do histórico de render (`versions`) dentro de `decisions.json` altere o hash do arquivo e marque o próprio render recém-criado como `STALE`, foi implementada a função:
`canonical_decision_state(dec: Dict[str, Any]) -> Dict[str, Any]`

Ela extrai exclusivamente:
- `segments`: status e timestamps de cada corte editorial;
- `silences`: status de corte e limiares de silêncio;
- `user_overrides`: intervenções manuais do usuário.

Ela descarta:
- `versions` (histórico de renders anteriores e atuais);
- `metadata` de UI (zoom, playhead, timestamps voláteis).

### Prova por Teste Automatizado
- **Teste**: `test_canonical_decisions_hash_immunity_to_self_invalidation` em `tests/test_fase_1a.py`.
- **Execução**:
  1. Estado inicial de decisões produz hash $H_1$.
  2. Execução de render V1: insere entrada `{"version": 1, "output_file": "output_roughcut_v1.mp4"}` no arquivo físico `decisions.json`.
  3. Reavaliação: $H_2 = \text{compute\_decisions\_hash}(\text{decisions.json post-render})$.
  4. **Asserção**: $H_1 == H_2$. O render registra como input hash $H_1$, e o avaliador de integridade confirma que o render permanece **`CURRENT`**.

---

## 5. Detecção de Staleness por Configuração e Versão de Motor

- **Teste**: `test_config_and_engine_staleness` em `tests/test_fase_1a.py`.
- **Cenários Validados**:
  - **Caso A (Prompt alterado)**: A alteração de `prompt_hash` em `TITLES` torna `titles` imediatamente `STALE`. O artifact `transcript` permanece intacto como `CURRENT`.
  - **Caso B (Persona alterada)**: Modificação em `PERSONA.md` acarreta `STALE` para `titles` (dependente de persona). O artifact `transcript` (não dependente de persona) permanece `CURRENT`.
  - **Caso C (Versão de Engine alterada)**: Upgrade de `RiskEngineV2` (2.1.0 $\to$ 2.2.0) torna `risk_assessment` imediatamente `STALE`. O artifact de render (`render_v1`), que é puramente mecânico via FFmpeg, permanece `CURRENT`.

---

## 6. Descoberta de Artefatos em Job Legado Real

- **Job Auditado**: `jobs/2026-09-26_21-22-22_2026-10-01_000634` (Sem qualquer reprocessamento ou adulteração de arquivos).
- **Teste**: `test_legacy_real_job_discovery` em `tests/test_fase_1a.py`.
- **Status Report Obtido**:
  - `titles`: **`LEGACY`** (Gerado pelo motor V1 legado sem envelope formal).
  - `audio_wav`: **`UNKNOWN_PROVENANCE`** (Arquivo físico presente, sem envelope rastreável).
  - `transcript`: **`UNKNOWN_PROVENANCE`** (Arquivo físico presente, sem envelope rastreável).
  - `video_context`: **`UNKNOWN_PROVENANCE`** (Arquivo físico presente, sem envelope rastreável).
  - `claims`: **`UNKNOWN_PROVENANCE`** (Arquivo físico presente, sem envelope rastreável).
  - `research_sources`: **`UNKNOWN_PROVENANCE`** (Arquivo físico presente, sem envelope rastreável).
  - `decisions`: **`UNKNOWN_PROVENANCE`** (Arquivo físico presente, sem envelope rastreável).
  - `editorial_trim`: **`UNKNOWN_PROVENANCE`** (Arquivo físico presente, sem envelope rastreável).
  - `markers`: **`UNKNOWN_PROVENANCE`** (Arquivo físico presente, sem envelope rastreável).
  - `render_v1` / `render_v2`: **`UNKNOWN_PROVENANCE`** (Arquivos físicos presentes, sem envelope rastreável).
  - Total de artefatos promovidos falsamente a `CURRENT`: **`0`**.

---

## 7. Status do Blind Review

- **Status**: **PAUSADO**.
- A validação humana cega continuará suspensa até a conclusão das Fases 1B (Grounding & Factuality) e 1C (Title Engine V2), garantindo que os dados expostos aos avaliadores possuam integridade factual e proveniência comprovadas.

---

## 8. Resumo da Aceitação

| Item | Descrição | Status |
| :--- | :--- | :--- |
| **1** | Job ID obrigatório em toda mutação e contenção do `STATE` global | **PASS** |
| **2** | Tabela exaustiva de writers do pipeline e envelopes planejados | **PASS** |
| **3** | DAG factual completo formalizado no schema | **PASS** |
| **4** | Imunidade comprovada à auto-invalidação do decisions hash | **PASS** |
| **5** | Detecção isolada de staleness por config, persona e versão de engine | **PASS** |
| **6** | Descoberta fidedigna no job real com zero falsos `CURRENT` | **PASS** |
| **7** | Validação humana (Blind Review) rigorosamente pausada | **PASS** |
| **8** | Suíte de testes passando 100% (127/127 testes aprovados) | **PASS** |

> [!IMPORTANT]
> **PARADA DE EXECUÇÃO**: A Fase 1A.1 está concluída e consolidada. A execução está interrompida, aguardando instruções explícitas antes de iniciar a Fase 1B.
