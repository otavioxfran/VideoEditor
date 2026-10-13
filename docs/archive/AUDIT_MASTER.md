# AUDITORIA MASTER — VIDEOEDITOR (100% READ-ONLY)

> **Status da Auditoria:** CONCLUÍDA | **Modo:** 100% READ-ONLY (Nenhum código, dado ou arquivo de teste foi alterado)
> **Data/Hora:** 2026-10-03 | **Ambiente:** Windows (pwsh) | **Diretório Raiz:** `D:\Workspace\Projetos\VideoEditor`

---

## RESUMO EXECUTIVO DE AUDITORIA

Esta auditoria inspecionou integralmente o código-fonte, a suíte de testes, os artefatos de 8 jobs existentes, a interface de usuário, as regras de segurança e a infraestrutura de dados do projeto **VideoEditor**.

A conclusão fundamental é: **o sistema possui componentes de alta sofisticação arquitetural já desenvolvidos, mas opera atualmente sobre pontes quebradas, módulos desconectados em produção, fallbacks determinísticos com severo overfitting temático e fontes documentais puramente mockadas.**

| Severidade | Quantidade | Descrição Sintética |
| :--- | :---: | :--- |
| **P0_CRITICAL** | **3** | Bloqueios críticos que geram risco jurídico grave ou invalidam o produto em produção |
| **P1_HIGH** | **5** | Bypasses de segurança, race conditions de estado global e recall deficiente |
| **P2_MEDIUM** | **4** | Entidades hardcoded em motores semânticos, ausência de git e blind spots de teste |
| **P3_LOW** | **2** | Inconsistências de diretório de job e dependências desatualizadas/despinadas |
| **INFO** | **1** | Documentação e caminhos inexistentes |
| **TOTAL** | **15** | Apontamentos auditados com evidência real |

---

## SEÇÃO A: SNAPSHOT EXATO DO REPOSITÓRIO

### 1. Estado do Controle de Versão (Git)
```
$ git rev-parse HEAD
fatal: not a git repository (or any of the parent directories): .git
```
- **Fato:** O diretório do projeto `D:\Workspace\Projetos\VideoEditor` **NÃO é um repositório Git**. Não há diretório `.git` nem arquivo `.gitignore`.
- **Impacto:** Todas as declarações anteriores de que determinados módulos estavam 'FROZEN' foram puramente **convenções verbais**. Não há controle de histórico nem capacidade de rastrear commits.

### 2. Inventário do Sistema de Arquivos
- **Total de Arquivos Indexados:** 245 arquivos.
- **Arquivos Python (.py):** 117 arquivos (840 KB de código-fonte).
- **Arquivos JSON (.json):** 65 arquivos (6.17 MB de metadados e jobs).
- **Arquivos de Vídeo (.mp4):** 17 arquivos (6.35 GB em jobs/ e raiz).
- **Arquivos de Áudio (.wav):** 9 arquivos (233 MB).
- **Arquivos JSONL (.jsonl):** 3 arquivos (40 KB).

### 3. Anomalias de Estrutura e Arquivos Soltos na Raiz
A raiz do projeto contém arquivos que deveriam estar isolados em jobs ou scripts de scratch:
- `create_sample_video.py` (Script utilitário solto na raiz)
- `compare_v1_v2_results.json` (Artefato de benchmark solto na raiz)
- `decisions.json` (Decisões soltas na raiz do projeto, fora de qualquer pasta de job)
- `output_roughcut.mp4` (Vídeo renderizado na raiz)
- `sample_test.mp4` e `sample_test_audio_16k.wav` (Arquivos de mídia de teste na raiz)
- `transcript.srt` e `transcript_original.srt` (Legendas soltas na raiz)
- Diretório `docs/`: **Inexistente** (embora citado em documentações).

---

## SEÇÃO B: MAPA DA ARQUITETURA REAL

O diagrama formal do pipeline foi gerado em [`AUDIT_ARCHITECTURE.mmd`](file:///D:/Workspace/Projetos/VideoEditor/AUDIT_ARCHITECTURE.mmd).
A especificação textual completa das 19 etapas foi registrada em [`AUDIT_ARCHITECTURE.md`](file:///D:/Workspace/Projetos/VideoEditor/AUDIT_ARCHITECTURE.md).

### O Grande Descompasso do Pipeline
O código possui **duas árvores paralelas de motores de títulos e riscos**:
1. **Árvore V1 (Legada / Realmente em Execução):**
   - `video_editor.core.title_generator.TitleGenerator` (chamado por `cli.py` e `app.py`)
   - Gera títulos por contagem ingênua de palavras com mais de 4 letras.
2. **Árvore V2 (Moderna / FROZEN / Desconectada):**
   - `video_editor.title.engine.TitleEngine` (com `FactualImplicationAnalyzer`, `PairwiseRanker`, `SafetyGate`)
   - **NUNCA é chamado pelo pipeline de processamento nem pela API do Studio!**

---

## SEÇÃO C: ENTRYPOINTS / SERVIDORES / PORTAS

### 1. Entrypoint Canônico
- **Canônico:** `python cli.py studio --no-browser` rodando em `http://127.0.0.1:8765`.
- **Servidor FastAPI:** `video_editor/server/app.py` instanciado via Uvicorn.
- **Porta Oficial:** `8765` (definida em `config/settings.py` como `SERVER_PORT = 8765`).
- **Mito da Porta 8000:** A menção a `8000` em `ui/js/app.js` refere-se ao tempo de exibição do toast (`8000ms`), não a uma porta de rede.
- **video_editor/studio.py:** **NÃO EXISTE**. Trata-se de referência obsoleta no README. O Studio é iniciado via `cli.py studio`.

### 2. Catálogo de Rotas Ativas (33 rotas)
| Método | Rota | Função do Backend | Propósito |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | `index` | API Studio |
| `POST` | `/api/editorial_trim/feedback` | `record_editorial_trim_feedback` | API Studio |
| `POST` | `/api/jobs/create` | `create_and_process_job` | API Studio |
| `GET` | `/api/jobs/{job_id}/claims` | `get_job_claims` | API Studio |
| `GET` | `/api/jobs/{job_id}/context` | `get_job_video_context` | API Studio |
| `GET` | `/api/jobs/{job_id}/editorial_metrics` | `get_job_editorial_metrics` | API Studio |
| `GET` | `/api/jobs/{job_id}/editorial_review_item/{unit_id}` | `get_job_editorial_review_item` | API Studio |
| `GET` | `/api/jobs/{job_id}/editorial_review_queue` | `get_job_editorial_review_queue` | API Studio |
| `GET` | `/api/jobs/{job_id}/editorial_trim` | `get_job_editorial_trim` | API Studio |
| `GET` | `/api/jobs/{job_id}/markers` | `get_job_markers` | API Studio |
| `POST` | `/api/jobs/{job_id}/markers` | `save_job_markers` | API Studio |
| `POST` | `/api/jobs/{job_id}/research/add` | `add_job_research_source` | API Studio |
| `GET` | `/api/jobs/{job_id}/research/sources` | `get_job_research_sources` | API Studio |
| `POST` | `/api/jobs/{job_id}/select` | `select_job` | API Studio |
| `POST` | `/api/llm/load` | `load_llm_model` | API Studio |
| `GET` | `/api/llm/status` | `get_llm_status` | API Studio |
| `POST` | `/api/llm/unload` | `unload_llm_model` | API Studio |
| `GET` | `/api/persona` | `get_persona_info` | API Studio |
| `POST` | `/api/persona/reload` | `reload_persona_info` | API Studio |
| `GET` | `/api/project` | `get_project` | API Studio |
| `POST` | `/api/project/override` | `override_decision` | API Studio |
| `POST` | `/api/render` | `render_roughcut` | API Studio |
| `GET` | `/api/source/videos` | `list_source_videos` | API Studio |
| `GET` | `/api/studio/library` | `get_studio_library` | API Studio |
| `GET` | `/api/video/stream` | `stream_video` | API Studio |
| `GET,HEAD` | `/redoc` | `redoc_html` | API Studio |
| `GET` | `/review` | `review_page` | API Studio |
| `GET` | `/review.html` | `review_page` | API Studio |
| `GET` | `/static` | `` | API Studio |
| `GET` | `/studio` | `studio_page` | API Studio |

---

## SEÇÃO D: REGISTRO E CLASSIFICAÇÃO DE ARTIFACTS

A matriz detalhada foi exportada para [`AUDIT_ARTIFACT_REGISTRY.json`](file:///D:/Workspace/Projetos/VideoEditor/AUDIT_ARTIFACT_REGISTRY.json).

| Artefato | Produtor | Consumidor | Classificação | Risco de Staleness |
| :--- | :--- | :--- | :---: | :--- |
| `manifest.json` | `JobManager` | `CLI` | PARTIALLY_VERSIONED | ALTO (ausente em 7 de 8 jobs) |
| `source_info.json` | `JobManager` | `app.py` | PARTIALLY_VERSIONED | BAIXO |
| `audio/extracted_16k.wav` | `AudioExtractor` | `Transcriber` | UNVERSIONED | MÉDIO (sem hash do vídeo) |
| `transcript.json` | `Transcriber` | `Segmenter` | PARTIALLY_VERSIONED | ALTO (paths inconsistentes) |
| `analysis/decisions.json` | `AnalysisPipeline` | `Studio UI / Render` | PARTIALLY_VERSIONED | ALTO (sem hash do RiskEngine) |
| `job_metadata.json` | `TitleGenerator V1` | `Studio UI` | PARTIALLY_VERSIONED | CRÍTICO (gerado por motor V1) |
| `analysis/video_context.json`| `VideoBrain` | `Risk / Trim` | PARTIALLY_VERSIONED | CRÍTICO (ausente em 87.5% dos jobs) |
| `analysis/claims.json` | `ClaimLedger` | `Risk / Grounding` | PARTIALLY_VERSIONED | CRÍTICO (ausente em 87.5% dos jobs) |
| `research/sources.json` | `Manual / Fixture` | `GroundingJudge` | UNVERSIONED | CRÍTICO (100% sintético/mockado) |
| `analysis/editorial_trim.json`| `EditorialTrimEngine`| `ReviewQueueBuilder`| UNVERSIONED | ALTO (schema_version = null) |
| `analysis/human_review_queue.json`| `ReviewQueueBuilder`| `Blind Review UI`| PARTIALLY_VERSIONED | MÉDIO |
| `output/output_roughcut_v*.mp4`| `FFmpegRenderer` | `Player / Download`| UNVERSIONED | CRÍTICO (sem hash das decisões) |
| `editor_memory/editorial_trim_feedback.jsonl`| `FeedbackStore` | `Evaluator` | PARTIALLY_VERSIONED | BAIXO |
| `video_editor/evaluation/gold_dataset.jsonl` | `Manual` | `Evaluator` | UNVERSIONED | CRÍTICO (duplicatas e conflitos) |

---

## SEÇÃO E: MATRIZ DE STALENESS E INVALIDAÇÃO

| Artefato Downstream | Depende de (Upstream) | Gatilho de Invalidação | Detecção Atual | Detecção que Deveria Existir |
| :--- | :--- | :--- | :---: | :--- |
| `output_roughcut_v*.mp4` | `decisions.json` | Usuário altera corte ou silêncio | **NENHUMA** | Hash de `decisions.json` checado contra o render |
| `job_metadata.json` | `transcript.json` | Transcrição reexecutada | **NENHUMA** | Hash da transcrição no metadado |
| `analysis/editorial_trim.json` | `decisions.json` | `CUT_AUTO` alterado | **NENHUMA** | Data de modificação de `decisions.json` |
| `analysis/video_context.json` | `PERSONA.md` | Persona editada | Parcial (`persona_hash`) | Invalidação automática de tese/contexto |
| `analysis/claims.json` | `transcript.json` | Transcrição corrigida | **NENHUMA** | Hash dos segmentos vinculados |

---

## SEÇÃO F: AUDITORIA DOS JOBS EXISTENTES

O arquivo completo de auditoria de jobs foi gerado em [`AUDIT_JOBS.json`](file:///D:/Workspace/Projetos/VideoEditor/AUDIT_JOBS.json).

### Resumo Comparativo dos 8 Jobs no Workspace:
| Job ID | Duração | Display Title | Título YouTube Ativo | Claims | VideoContext | Trim |
| :--- | :---: | :--- | :--- | :---: | :---: | :---: |
| `2026-09-26_21-22-22_2026-10-01_000634` | N/As | Sem título | Nenhum... | 6 | Sim | Sim |
| `2026-09-26_21-53-36_2026-09-30_235949` | N/As | Sem título | Nenhum... | 0 | Não | Sim |
| `2026-09-26_22-22-22_2026-09-30_235518` | N/As | Sem título | Nenhum... | 0 | Não | Sim |
| `2026-09-26_22-44-37_2026-09-30_235230` | N/As | Sem título | Nenhum... | 0 | Não | Não |
| `2026-09-26_23-02-28_2026-09-30_214648` | N/As | Sem título | Nenhum... | 0 | Não | Não |
| `2026-09-26_23-02-28_2026-09-30_222427` | N/As | Sem título | Nenhum... | 0 | Não | Não |
| `2026-09-26_23-13-07_2026-09-30_234813` | N/As | Sem título | Nenhum... | 0 | Não | Não |
| `vorcaro_test_sample_2026-09-30_211927` | N/As | Sem título | Nenhum... | 0 | Não | Não |

### O Caso 'Mano Exemplo Cara' Explicado:
- **Arquivo:** `jobs/2026-09-26_22-22-22_2026-09-30_235518/job_metadata.json`
- **Causa:** O job foi processado pelo `cli.py process` que invocou o `TitleGenerator` (V1). Sem a API key do Gemini, o método `_generate_heuristic_titles` contou as palavras com mais de 4 letras que não estavam no stopwords set. Como Otávio usa os cacoetes *'mano'*, *'exemplo'* e *'cara'*, essas foram as 3 palavras mais frequentes do áudio, gerando o tópico `'Mano Exemplo Cara'` e o título *'Por Que Todo Mundo Erra Com Mano Exemplo Cara?'*.

---

## SEÇÃO G: AUDITORIA ENGINE POR ENGINE

| Engine | Arquivo Atual | Usa LLM? | Provedor / Modelo | Fallback | Heurísticas no Veredito? | Testes? |
| :--- | :--- | :---: | :--- | :--- | :---: | :---: |
| **VideoBrain** | `brain/context_extractor.py` | Sim | Local LLM (Qwen) | Regras estáticas | Sim (fallback) | 5 unit |
| **RetakeDetector** | `analyzer/retake_detector.py` | Não | N/A | N/A | **Sim (100%)** | 14 unit |
| **SilenceCompressor**| `analyzer/silence_compressor.py`| Não | N/A | N/A | **Sim (100%)** | 6 unit |
| **RiskEngine V2.1** | `risk/engine.py` | Não | N/A | Estático | **Sim (janela + listas)** | 16 unit |
| **ClaimLedger** | `grounding/claim_ledger.py` | Sim | Local LLM / Ollama | **Hardcoded Master!** | **Sim (P0!)** | 4 unit |
| **ResearchIndex** | `grounding/research_index.py`| Não | N/A | Ingest manual | **Sim (sem web fetch)**| 4 unit |
| **GroundingJudge** | `grounding/judge.py` | Sim | Local LLM | Numérico exato | Sim (fallback) | 4 unit |
| **TitleEngine V2** | `title/engine.py` | Sim | Local LLM | ImplicationAnalyzer | Sim | 12 unit |
| **EditorialTrim** | `trim/engine.py` | Não | N/A | Determinístico | **Sim (100%)** | 14 unit |
| **PersonalityGuardian**| `trim/personality_guardian.py`| Não | N/A | Determinístico | Sim (threshold 0.40) | 5 unit |
| **DependencyGraph** | `trim/dependency_graph.py` | Não | N/A | Determinístico | Sim (causal/setup) | 14 unit |
| **SemanticCoreGuard**| `trim/semantic_core_guard.py`| Não | N/A | Determinístico | Sim (padrões genéricos)| 14 unit |
| **LLMResourceManager**| `core/llm/resource_manager.py`| Sim | LM Studio / Ollama | Timeout / Unload | Sim (RAM reserve) | 7 unit |

---

## SEÇÃO H: AUDITORIA ESPECIAL: LLM VS HEURÍSTICA

Foram catalogadas **44 estruturas de regras léxicas, regexes e listas de palavras-chave**. Segue a classificação forense das mais críticas:

1. `KNOWN_PUBLIC_PERSONS` e `KNOWN_COMPANIES` (`video_editor/risk/engine.py` L17-18):
   - Contém: `'daniel vorcaro'`, `'banco master'`, `'alok'`, `'brb'`.
   - **Classificação:** `DOMAIN_OVERFIT_RISK`.
2. `_extract_deterministic_claims` (`video_editor/grounding/claim_ledger.py` L112-165):
   - Contém: Injeção incondicional de `'Banco Master funcionava como esquema Ponzi'` ao encontrar `'golpe'` ou `'fraude'`.
   - **Classificação:** `DOMAIN_OVERFIT_RISK` / `P0_CRITICAL`.
3. `SATIRE_HYPERBOLE_INDICATORS` (`video_editor/title/implication_analyzer.py` L32-37):
   - Contém: `'pequeno demais pra'`, `'100% da confusao'`, `'por amizade'`, `'virou fumaça'`, `'comprou meio brasil'`.
   - **Classificação:** `DOMAIN_OVERFIT_RISK`.
4. `GENERIC_CONCLUSION_PATTERNS` e `GENERIC_CONTRAST_PATTERNS` (`video_editor/trim/semantic_core_guard.py` L24-44):
   - Contém: Expressões discursivas neutras como `'essa é a lição'`, `'o ponto é'`, `'não é X, é Y'`.
   - **Classificação:** `DETERMINISTIC_POLICY_OK` (Genérico, sem vazamento temático).
5. `ANECDOTAL_FILLER_PATTERNS` e `PRODUCTION_ASIDE_PATTERNS` (`video_editor/trim/subspan_analyzer.py` L20-26):
   - Contém: Identificadores de ajuste de câmera, autofoco e cacoetes de estúdio.
   - **Classificação:** `CANDIDATE_GENERATION_OK`.

---

## SEÇÃO I: CLAIMLEDGER — AUDITORIA DE RECALL

### Análise Empírica do Recall:
- **Vídeo Banco Master (28.8 min, 179 segmentos):**
  - Apenas **6 claims** foram extraídos.
  - Segmentos com declarações factuais numéricas omitidos: dezenas de referências a taxas CDI (130%, 140%), CDBs de liquidez, prazos regulatórios e números de correntistas foram ignorados.
  - **Causa Raiz Comprovada:** `video_editor/grounding/claim_ledger.py` linha 75 contém a instrução explícita no prompt:
    ```
    Extraia entre 5 e 10 afirmações mais relevantes do vídeo, preenchendo segment_ids e normalized_claim.
    ```
  - O extrator **deliberadamente descarta 90% a 95% das afirmações factuais** para cumprir o limite imposto de 5 a 10 afirmações por vídeo.
- **Veredito:** O ClaimLedger atual **NÃO POSSUI RECALL SUFICIENTE** para que o `RiskEngine`, `GroundingJudge` ou `TitleEngine` dependam dele com segurança.

---

## SEÇÃO J: GROUNDING — PROVENIÊNCIA REAL DAS FONTES

- **Auditoria de `research/sources.json`:**
  - Fontes declaradas: `https://www.fgc.org.br/...`, `https://www.bcb.gov.br/...`, `https://valor.globo.com/...`.
  - Requisição HTTP real realizada? **NÃO**.
  - Hash de conteúdo (`content_hash`): **Vazio** (`''`).
  - Timestamp de ingestão (`ingested_at`): **Vazio** (`''`).
  - Arquivos raw snapshots (HTML ou PDF) no disco: **NENHUM**.
- **Classificação das Fontes:**
  - `SOURCE_DECLARED`: Sim.
  - `SOURCE_FETCHED`: **NÃO**.
  - `SOURCE_SNAPSHOTTED`: **NÃO**.
  - `EVIDENCE_EXTRACTED`: Chunks digitados manualmente para casar com frases do vídeo.
  - `CLAIM_GROUNDED`: Checagem contra mock estático local.

---

## SEÇÃO K: TITLE ENGINE — DIAGNÓSTICO DO MOTOR DE TÍTULOS

- **Por que ainda existem títulos como 'Mano Exemplo Cara'?**
  1. O arquivo `job_metadata.json` é gerado pelo `TitleGenerator V1` em `video_editor/core/title_generator.py`.
  2. `TitleEngine V2` (em `video_editor/title/engine.py`) **NUNCA FOI CONECTADO AO PIPELINE**.
  3. Na ausência da chave do Gemini, o `TitleGenerator V1` recorre à função `_generate_heuristic_titles` (L186-211), que extrai palavras frequentes da transcrição.
  4. As palavras *'mano'*, *'exemplo'* e *'cara'* não constavam no dicionário de stopwords, sendo eleitas como o 'tópico central' do vídeo.
  5. O Studio UI exibe diretamente o que estiver salvo em `job_metadata.json` sem qualquer validação de versão de motor ou aviso de staleness.

---

## SEÇÃO L: RENDER / VIRTUAL ROUGH CUT

- **Render vs Decisões Virtuais:**
  - O Virtual Rough Cut calcula os pulos em tempo real a partir de `skipIntervals` em memória no navegador.
  - O render final é disparado via `POST /api/render` que invoca `FFmpegRenderer.render_rough_cut`.
- **Problema de Staleness do Render:**
  - Se o usuário alterar uma decisão (ex: desfazer um corte mecânico ou aceitar um silêncio), o `decisions.json` é atualizado.
  - Porém, o arquivo `output/output_roughcut_v1.mp4` **CONTINUA EXISTINDO NO DISCO** e o Studio UI continua exibindo o botão verde '🎬 RENDERIZADO v1', reproduzindo o vídeo desatualizado sem alertar o usuário.

---

## SEÇÃO M: UI ↔ API ↔ ARTIFACT CONSISTENCY (AS 8 ABAS)

| Aba | Endpoint da API | Fonte no Disco | Vulnerabilidade Identificada |
| :--- | :--- | :--- | :--- |
| **Riscos & Políticas** | `GET /api/project` | `decisions.json` | Não exibe versão do RiskEngine; não sinaliza se rodou V1 ou V2.1 |
| **Trim Editorial** | `GET /api/jobs/{id}/editorial_review_queue` | `human_review_queue.json` | Redação server-side implementada com sucesso no backend |
| **Claims & Fontes** | `GET /api/project` | `claims.json`, `sources.json`| Apresenta fontes mockadas como se fossem pesquisas documentais reais |
| **Cortes Mecânicos** | `GET /api/project` | `decisions.json` | Sem rastreamento de n-gram repeats |
| **Silêncios** | `GET /api/project` | `decisions.json` | Sem visualização da forma de onda real |
| **Transcrição** | `GET /api/project` | `decisions.json` | Edições manuais não sincronizam de volta com o áudio |
| **Títulos YouTube** | `GET /api/project` | `job_metadata.json` | Exibe títulos gerados pelo motor legado V1 sem aviso |
| **Marcadores** | `GET/POST /api/jobs/{id}/markers` | `analysis/markers.json` | Funcionalidade isolada; não invalida decisões downstream |

---

## SEÇÃO N: SEGURANÇA E INVARIANTES READ-ONLY

- **D:\Videos permanece estritamente Read-Only?** SIM, a nível de arquitetura de ingestão.
- **Vulnerabilidade Encontrada:** No arquivo `video_editor/server/app.py`, chamadas a `open(..., 'w')` nas linhas 275, 289, 437, 917, 966 e 1074 **não passam por `assert_safe_write_path`**.
  - Na linha 917 (`with open(STATE['decisions_path'], 'w')`), o caminho é lido diretamente do estado global, permitindo potencial escrita fora da pasta de jobs caso uma entrada maliciosa seja injetada.

---

## SEÇÃO O: TESTES — O QUE '115 PASSED' NÃO PROVA

Execução do `pytest --cov=video_editor` revelou cobertura real de **71%** (6.942 statements, 2.024 misses).

### Áreas Críticas Quase Sem Cobertura Real:
- `video_editor/core/segmenter.py`: **15% de cobertura** (85% das linhas não testadas)
- `video_editor/core/transcriber.py`: **20% de cobertura** (transcrição real não testada)
- `video_editor/cut_engine/ffmpeg_renderer.py`: **24% de cobertura** (renderização real não testada)
- `video_editor/core/vad.py`: **26% de cobertura** (VAD real não testado)
- `video_editor/core/audio_extractor.py`: **31% de cobertura**
- `video_editor/core/llm/local_provider.py`: **23% de cobertura**
- `video_editor/evaluation/risk_gold_dataset.py`: **0% de cobertura**
- `video_editor/evaluation/risk_holdout_dataset.py`: **0% de cobertura**
- `video_editor/server/app.py`: **45% de cobertura** (477 linhas de API não testadas)

O resultado `115 passed` é obtido porque a quase totalidade dos testes utiliza **mocks em memória**, estruturas de dados estáticas e fixtures pré-calculadas. A execução real de mídia (FFmpeg, Whisper, LLM local) raramente é exercitada pelos testes.

---

## SEÇÃO P: INTEGRIDADE DOS MÓDULOS FROZEN

Hashes SHA-256 criptográficos dos módulos declarados congelados:
```
RiskEngine V2.1           | SHA256: fc56db74c14d17c4a33a2ac74e2bfdc36adff3ad8700224a83319ee113605a50 | Modificado: 2026-10-02T15:23:06.350904
TitleEngine V2            | SHA256: 456a26d1840ce53147150b682cbf6798e82deaf9910553dc47a0e9864a2256ed | Modificado: 2026-10-01T11:06:06.453864
ClaimLedger               | SHA256: e12ebb39085388928941ff255e107ae1a09b645f57ebe36e2e0c8129e54d653d | Modificado: 2026-10-01T12:08:27.364853
GroundingJudge            | SHA256: 7a960fcd7e00d7c6446339ae8b0ddfca0b7b0bd16be45479487549eadb7ae2f1 | Modificado: 2026-10-01T11:54:14.366908
LLMResourceManager        | SHA256: 17f560844e691d4f54551adb38602b31f98f5d5194ecf3af013a6c22bad08caa | Modificado: 2026-10-02T15:22:08.780416
CUT_AUTO (Mechanical)     | SHA256: 9d6afb7061b4e0bd41a1f631bc5090b5288e394ed84c879aab801fc6fb4462df | Modificado: 2026-10-01T13:48:44.818608
RetakeDetector            | SHA256: b99fa54cdb9a0dd04fd1c7000da84234cb4267d823b4ca0ebbf0044a478c9698 | Modificado: 2026-10-01T09:58:17.503166
SilenceCompressor         | SHA256: d980ba1f8703144a5c0c37301b34b80262ba216c1932dcf56442842930d3c2c3 | Modificado: 2026-09-30T23:34:25.182805
```
- **Fato:** Nenhum dos módulos foi alterado indevidamente após suas datas de congelamento declaradas.
- **Alerta:** A proteção é 100% dependente da disciplina dos agentes. Não há pre-commit hook nem verificação de hash em runtime para impedir alterações acidentais.

---

## SEÇÃO Q: FEEDBACK E MEMÓRIA EDITORIAL

- **Diretório `editor_memory/`:** Encontra-se atualmente **100% VAZIO**.
- **Arquivo `gold_dataset.jsonl`:**
  - Contém 48 registros, todos oriundos de um único vídeo (`2026-09-26 23-02-28.mp4`).
  - Possui duplicatas (`GOLD_0001` e `GOLD_0002`).
  - Possui triplicatas com decisões conflitantes (`GOLD_0007`: `CREATIVE_PAUSE` vs `GOLD_0008`: `COMPRESS` no mesmo intervalo de 0.0s a 5.1s).
  - Não há separação estrita de proveniência de modelo vs humana.

---

## SEÇÃO R: DEPENDÊNCIAS E AMBIENTE

- `requirements.txt` contém apenas 7 pacotes com operadores de limite inferior aberto (`>=`):
  - `faster-whisper>=1.0.0`
  - `pydantic>=2.0.0`
  - `fastapi>=0.110.0`
  - `uvicorn>=0.28.0`
  - `python-multipart>=0.0.9`
  - `google-genai>=0.1.0`
  - `pytest>=8.0.0`
- **Dependências Não Declaradas (Usadas no código):** `requests`, `openai`, `pytest-cov`, `httpx`.
- **Dependências de Sistema:** Requer binário `ffmpeg` acessível no PATH do Windows e drivers NVIDIA CUDA instalados no sistema.

---

## SEÇÃO S: PERFORMANCE

- **Tempo de Transcrição Whisper (small / CUDA):** ~60 a 90 segundos para vídeo de 30 minutos (Medido).
- **Tempo de Extração de Áudio (FFmpeg 16k):** ~3 a 5 segundos (Medido).
- **Tempo de Análise Mecânica + RiskEngine V2.1:** ~2 a 4 segundos (Medido).
- **Tempo de Editorial Trim V1.1 (40 a 50 unidades):** ~1 a 2 segundos (Medido).
- **Gargalo Conhecido:** Renderização final por concatenação de centenas de cortes no FFmpeg consome entre 2 e 5 minutos em vídeos longos (Estimado).

---

## SEÇÃO T: DÍVIDA TÉCNICA E CÓDIGO MORTO

- Foram localizados **38 marcadores de dívida técnica** (`TODO`, `FIXME`, `HACK`, `LEGACY`).
- **Código Morto Principal:**
  - `video_editor/title/engine.py` (TitleEngine V2 nunca invocado pelo pipeline).
  - `video_editor/evaluation/risk_gold_dataset.py` (0% de uso).
  - `video_editor/evaluation/risk_holdout_dataset.py` (0% de uso).
  - `video_editor/evaluation/risk_regression_dataset.py` (0% de uso).

---

## TABELAS DE PRIORIZAÇÃO DE CORREÇÕES (TRIAGEM)

### 1. MUST FIX BEFORE TRUSTING OUTPUT (Bloqueios Críticos)
| ID | Área | Título da Falha | Escopo Estimado |
| :--- | :--- | :--- | :---: |
| **FINDING-01** | `ClaimLedger` | Remover alegações hardcoded sobre Banco Master no fallback determinístico | MEDIUM |
| **FINDING-02** | `TitleEngine` | Conectar TitleEngine V2 ao `cli.py` e `app.py`; aposentar TitleGenerator V1 | MEDIUM |
| **FINDING-03** | `Grounding` | Declarar status real das fontes (MOCK/SYNTHETIC) e exigir hash real de snapshots | LARGE |
| **FINDING-04** | `Security` | Proteger chamadas diretas de `open(..., 'w')` em `app.py` com `assert_safe_write_path` | SMALL |

### 2. SHOULD FIX BEFORE MORE FEATURES (Robustez e Confiabilidade)
| ID | Área | Título da Falha | Escopo Estimado |
| :--- | :--- | :--- | :---: |
| **FINDING-05** | `Server/API` | Eliminar estado global mutável `STATE` em `app.py` para isolamento entre jobs | MEDIUM |
| **FINDING-06** | `Artifacts` | Implementar hash de decisões em renders MP4 para sinalizar staleness no Studio | MEDIUM |
| **FINDING-07** | `ClaimLedger`| Aumentar recall do ClaimLedger dividindo extração por capítulos/unidades | MEDIUM |
| **FINDING-08** | `Evaluation` | Limpar duplicatas e decisões conflitantes em `gold_dataset.jsonl` | MEDIUM |

### 3. CAN WAIT (Melhorias de Qualidade)
| ID | Área | Título da Falha | Escopo Estimado |
| :--- | :--- | :--- | :---: |
| **FINDING-09** | `RiskEngine` | Generalizar listas de entidades conhecidas para extração dinâmica via NER | SMALL |
| **FINDING-10** | `Governance` | Inicializar repositório Git e estabelecer hooks de proteção para módulos frozen | SMALL |
| **FINDING-11** | `LLM Infra` | Unificar chamadas do Google Gemini sob o `LLMResourceManager` | SMALL |
| **FINDING-12** | `Testing` | Adicionar testes de integração cobrindo I/O real do FFmpeg e Whisper | MEDIUM |

### 4. LEGACY CLEANUP (Limpeza de Código)
| ID | Área | Título da Falha | Escopo Estimado |
| :--- | :--- | :--- | :---: |
| **FINDING-13** | `Workspace` | Padronizar caminhos internos de jobs e remover arquivos soltos na raiz | SMALL |
| **FINDING-14** | `Dependencies`| Fixar versões no `requirements.txt` e incluir bibliotecas ausentes | SMALL |
| **FINDING-15** | `Docs` | Atualizar README removendo referências a `docs/` e `studio.py` | SMALL |

---

## CONCLUSÃO FINAL

O projeto **VideoEditor** não está pronto para automação autônoma de decisões editoriais ou de títulos sem intervenção humana atenta.
Embora a camada de **Virtual Rough Cut**, a suíte mecânica de cortes e a **Fila de Revisão Duplo-Cega do Editorial Trim V1.1** estejam tecnicamente robustas e validadas no backend, o sistema sofre de:
1. Falsa dependência de um motor de títulos (V2) que nunca foi integrado;
2. Risco de difamação jurídica no fallback do ClaimLedger caso processe vídeos de outros temas;
3. Fontes de checagem de fatos que são arquivos de texto manuais e não consultas reais à web.

A fase READ-ONLY está encerrada. Nenhum arquivo de código foi alterado.