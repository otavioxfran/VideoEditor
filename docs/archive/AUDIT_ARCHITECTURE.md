# Arquitetura Real do VideoEditor — Reconstrução Baseada em Código

Este documento descreve a arquitetura real e o fluxo operacional do projeto **VideoEditor**, reconstruídos estritamente a partir da inspeção do código-fonte e dos artefatos presentes no sistema de arquivos.

---

## 1. Visão Geral do Pipeline de Execução

```mermaid
graph LR
    A[Raw Video] --> B[Job Creation]
    B --> C[Audio Extraction]
    C --> D[VAD & Whisper ASR]
    D --> E[Segmentation]
    E --> F[Mechanical Analysis]
    E --> G[VideoBrain & Claims]
    F & G --> H[RiskEngine V2.1]
    H --> I[DecisionsDoc Assembly]
    I --> J[Title Generation*]
    I --> K[Editorial Trim V1.1]
    I & K --> L[Virtual Rough Cut / Studio]
    L --> M[FFmpeg Render]
    L --> N[FeedbackStore]
```
*\*Nota Crítica de Auditoria: O pipeline executa `TitleGenerator` (V1 legado) em vez do `TitleEngine` (V2).*

---

## 2. Especificação Detalhada Etapa por Etapa

### Etapa 1: Ingestão de Vídeo Bruto & Criação de Job
- **Arquivo de Implementação:** [`video_editor/core/job_manager.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/core/job_manager.py)
- **Classe / Função:** `JobManager.create_job(video_path, mode, compute_sha256)`
- **Entradas:** Caminho do vídeo bruto (ex: `D:\Videos\2026-09-26 22-22-22.mp4`), modo (`FAST_READONLY` ou `SAFE_COPY`), flag `compute_sha256`.
- **Saídas:** Instância de `JobContext` contendo caminhos estruturados.
- **Artefatos Produzidos:** `jobs/<job_id>/source_info.json`, `jobs/<job_id>/manifest.json` (quando em SAFE_COPY).
- **Chamadores:** `cli.py process`, `video_editor/server/app.py` (`POST /api/jobs/create`).
- **Dependências:** `video_editor.core.security.assert_safe_write_path`, `config.settings.JOBS_DIR`.
- **Versão:** 1.0.0.
- **Comportamento de Fallback:** Se arquivo não existe no caminho absoluto, busca dentro de `SOURCE_VIDEOS_DIR` (`D:\Videos`).
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Extração de timestamp OBS via regex `^(\d{4})-(\d{2})-(\d{2})[ _](\d{2})[-:](\d{2})[-:](\d{2})`.
- **Política Determinística:** Sim.

---

### Etapa 2: Extração de Áudio
- **Arquivo de Implementação:** [`video_editor/core/audio_extractor.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/core/audio_extractor.py)
- **Classe / Função:** `AudioExtractor.extract_16k_mono(video_path, output_wav_path)`
- **Entradas:** Arquivo de vídeo original.
- **Saídas:** Arquivo WAV mono 16 kHz PCM s16le.
- **Artefatos Produzidos:** `jobs/<job_id>/audio/extracted_16k.wav`.
- **Chamadores:** `cli.py process`, `video_editor/server/app.py` (`create_and_process_job`).
- **Dependências:** Binário `ffmpeg` no PATH, `assert_safe_ffmpeg_output`, `assert_safe_write_path`.
- **Versão:** 1.0.0.
- **Comportamento de Fallback:** N/A (lança erro fatal se FFmpeg falhar).
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Não.
- **Política Determinística:** Sim (conversão de codec e taxa de amostragem fixos).

---

### Etapa 3: Detecção de Atividade de Voz (VAD)
- **Arquivo de Implementação:** [`video_editor/core/vad.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/core/vad.py)
- **Classe / Função:** `SilenceDetector.detect_silences(audio_path, noise_threshold_db=-32.0, min_silence_duration=0.8)`
- **Entradas:** Arquivo WAV extraído.
- **Saídas:** Lista de intervalos de silêncio: `[{"start": float, "end": float, "duration": float}]`.
- **Artefatos Produzidos:** Em memória; repassado ao `Segmenter`.
- **Chamadores:** `cli.py process`, `video_editor/server/app.py`.
- **Dependências:** Filtro `silencedetect` do FFmpeg (`-af silencedetect=noise=-32.0dB:d=0.8`).
- **Versão:** 1.0.0.
- **Comportamento de Fallback:** Retorna lista vazia se FFmpeg não reportar marcações.
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Limiares acústicos hardcoded: `-32.0 dB` e `0.8s`.
- **Política Determinística:** Sim.

---

### Etapa 4: Transcrição ASR
- **Arquivo de Implementação:** [`video_editor/core/transcriber.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/core/transcriber.py)
- **Classe / Função:** `Transcriber.transcribe(audio_path)`
- **Entradas:** Arquivo WAV 16 kHz.
- **Saídas:** Lista de dicionários de segmentos Whisper com timestamps a nível de palavra (`words`).
- **Artefatos Produzidos:** `jobs/<job_id>/transcript.json` (ou `transcript/transcript.json`).
- **Chamadores:** `cli.py process`, `video_editor/server/app.py`.
- **Dependências:** `faster-whisper.WhisperModel`, CUDA / cuBLAS.
- **Versão:** faster-whisper (modelo padrão: `small`).
- **Comportamento de Fallback:** Se CUDA falhar (ex: DLL ausente), faz fallback silencioso para CPU com quantização `int8`.
- **Uso de LLM:** Não (modelo ASR fonético/acústico).
- **Uso de Heurísticas:** Beam size 5, detecção automática ou forçada de idioma (`pt`).
- **Política Determinística:** Estocástica com temperatura baixa (padrão Whisper).

---

### Etapa 5: Segmentação Discursiva
- **Arquivo de Implementação:** [`video_editor/core/segmenter.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/core/segmenter.py)
- **Classe / Função:** `Segmenter.segment_transcript(whisper_segments, silences)`
- **Entradas:** Segmentos Whisper brutos e pausas detectadas pelo VAD.
- **Saídas:** Lista de `raw_segments` com limites sintáticos e pausas entre frases.
- **Artefatos Produzidos:** Em memória; base para o `AnalysisPipeline`.
- **Chamadores:** `cli.py process`, `video_editor/server/app.py`.
- **Dependências:** Nenhuma externa.
- **Versão:** 1.0.0.
- **Comportamento de Fallback:** Se não houver timestamps de palavras, usa os limites brutos do Whisper.
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Regex de pontuação final `[.?!…;]$` e pausa máxima interpalavras `1.2s`.
- **Política Determinística:** Sim.

---

### Etapa 6: Contexto Semântico do Vídeo (VideoBrain)
- **Arquivo de Implementação:** [`video_editor/brain/context_extractor.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/brain/context_extractor.py)
- **Classe / Função:** `ContextExtractor.extract_context(segments, source_filename)`
- **Entradas:** Transcrição completa do vídeo e nome do arquivo de origem.
- **Saídas:** Instância de `VideoContextDoc` (tese central, entidades mencionadas, tom, alinhamento com persona).
- **Artefatos Produzidos:** `jobs/<job_id>/analysis/video_context.json`.
- **Chamadores:** `cli.py process`, `video_editor/trim/engine.py`.
- **Dependências:** `video_editor.core.llm.resource_manager.get_llm_resource_manager`, `VideoBrainCache`.
- **Versão:** 2.0.
- **Comportamento de Fallback:** Fallback heurístico em `_extract_deterministic_context` caso LLM local não esteja ativo.
- **Uso de LLM:** Sim (Local LLM via Qwen/LM Studio/Ollama ou Gemini).
- **Uso de Heurísticas:** Heurística de fallback baseada em frequência léxica e regexes de tese.
- **Política Determinística:** Depende do modo (LLM = não; fallback = sim).

---

### Etapa 7: Extração de Claims (ClaimLedger)
- **Arquivo de Implementação:** [`video_editor/grounding/claim_ledger.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/grounding/claim_ledger.py)
- **Classe / Função:** `ClaimLedgerManager.extract_claims(segments)`
- **Entradas:** Segmentos da transcrição.
- **Saídas:** Lista de instâncias `ClaimItem` com segment_ids, tipo epistêmico e normalized_claim.
- **Artefatos Produzidos:** `jobs/<job_id>/analysis/claims.json`.
- **Chamadores:** `video_editor/server/app.py` (`/api/jobs/{job_id}/claims`), CLI de auditoria.
- **Dependências:** `LLMProvider`, `GroundingJudge`, `ResearchIndex`.
- **Versão:** 1.0.0.
- **Comportamento de Fallback:** `_extract_deterministic_claims` (CRÍTICO: contém alegações hardcoded sobre Banco Master!).
- **Uso de LLM:** Sim (se provedor disponível; limitado pelo prompt a 5-10 claims).
- **Uso de Heurísticas:** Regexes de percentual, bilhões e palavras-chave criminais no fallback.
- **Política Determinística:** Sim no fallback.

---

### Etapa 8: Checagem de Fatos & Grounding
- **Arquivo de Implementação:** [`video_editor/grounding/judge.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/grounding/judge.py) e [`research_index.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/grounding/research_index.py)
- **Classe / Função:** `GroundingJudge.evaluate_claim(claim, research_index)`
- **Entradas:** `ClaimItem` e índice de chunks documentais de `research/sources.json`.
- **Saídas:** `GroundingVerdict` (`SUPPORTED`, `CONTRADICTED`, `NOT_ENOUGH_EVIDENCE`) com notas de grounding.
- **Artefatos Produzidos:** Campos atualizados em `analysis/claims.json`.
- **Chamadores:** `ClaimLedgerManager.verify_claims()`.
- **Dependências:** `LLMProvider`, hierarquia de fontes de autoridade (Nível 1 a 6).
- **Versão:** 1.0.0.
- **Comportamento de Fallback:** Regras de correspondência exata de números (0,60%, 40 bilhões) no fallback.
- **Uso de LLM:** Sim.
- **Uso de Heurísticas:** Correspondência léxica de entidades no fallback.
- **Política Determinística:** Parcial.

---

### Etapa 9: Análise Mecânica de Cortes
- **Arquivo de Implementação:** [`video_editor/analyzer/mechanical.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/analyzer/mechanical.py) e [`retake_detector.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/analyzer/retake_detector.py)
- **Classe / Função:** `MechanicalAnalyzer.analyze_segments(segments)`
- **Entradas:** `raw_segments`.
- **Saídas:** Segmentos classificados com marcações mecânicas: `CUT_AUTO`, `POSSIBLE_CUT` ou `KEEP`.
- **Artefatos Produzidos:** Em memória (`mech_segments`).
- **Chamadores:** `AnalysisPipeline.run()`.
- **Dependências:** `config/rules/verbal_resets.json`, `RetakeDetector`.
- **Versão:** 1.0.0.
- **Comportamento de Fallback:** N/A.
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Listas de marcadores verbais (`opa`, `espera`, `deixa eu voltar`), análise de digressoes e repetições n-gram.
- **Política Determinística:** Sim.

---

### Etapa 10: Compressão de Silêncios
- **Arquivo de Implementação:** [`video_editor/analyzer/silence_compressor.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/analyzer/silence_compressor.py)
- **Classe / Função:** `SilenceCompressor.analyze_silences(segments, total_duration)`
- **Entradas:** Segmentos processados e duração total.
- **Saídas:** Lista de intervalos de silêncio categorizados (`SILENCE_COMPRESSION_CANDIDATE`, `CREATIVE_PAUSE`, `RETAKE_SILENCE`).
- **Artefatos Produzidos:** Array `silences` dentro de `analysis/decisions.json`.
- **Chamadores:** `AnalysisPipeline.run()`.
- **Dependências:** `config/rules/creative_pauses.json`.
- **Versão:** 1.1.0 (FROZEN).
- **Comportamento de Fallback:** N/A.
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Regras de respiração natural (preserva 0.3s a 0.5s) e proteção de pausas dramáticas.
- **Política Determinística:** Sim.

---

### Etapa 11: Análise de Riscos Contextuais (RiskEngine V2.1)
- **Arquivo de Implementação:** [`video_editor/risk/engine.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/risk/engine.py)
- **Classe / Função:** `RiskEngineV2.analyze_all_segments(segments, video_context, claims)`
- **Entradas:** `mech_segments`, `VideoContextDoc`, lista de `ClaimItem`.
- **Saídas:** Lista de instâncias `Flag` (`LEGAL_REVIEW`, `FACT_CHECK`, `YT_POLICY_REVIEW`, `PRIVACY_REVIEW`, `MONETIZATION_REVIEW`).
- **Artefatos Produzidos:** Array `flags` dentro de `analysis/decisions.json`.
- **Chamadores:** `RiskAnalyzer.analyze_all_segments()`, `AnalysisPipeline.run()`.
- **Dependências:** `RiskCandidateFilter`, `FactualImplicationAnalyzer`.
- **Versão:** 2.1 (FROZEN).
- **Comportamento de Fallback:** Avaliação puramente estática baseada em gramática de alvos e assertions.
- **Uso de LLM:** Não no motor central (opcional via `LLMEnricher` para sugestão de reescrita jurídica).
- **Uso de Heurísticas:** Janela de contexto `[-2, +2]`, escopo de paródia restrito, listas de pessoas/empresas públicas conhecidas.
- **Política Determinística:** Sim.

---

### Etapa 12: Montagem do Documento de Decisões (DecisionsDoc)
- **Arquivo de Implementação:** [`video_editor/analyzer/pipeline.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/analyzer/pipeline.py)
- **Classe / Função:** `AnalysisPipeline.run(...)`
- **Entradas:** Segmentos mecânicos, flags de risco, compressão de silêncio, metadados de vídeo.
- **Saídas:** Objeto `DecisionsDoc`.
- **Artefatos Produzidos:** `jobs/<job_id>/analysis/decisions.json`.
- **Chamadores:** `cli.py process`, `video_editor/server/app.py`.
- **Dependências:** Invariante fundamental de segurança: nenhum trecho com risco editorial pode ser cortado automaticamente (`CUT_AUTO` protegido para `FLAGGED`/`KEEP`).
- **Versão:** 1.0.0.
- **Comportamento de Fallback:** N/A.
- **Uso de LLM:** Opcional (`LLMEnricher` via `google-genai`).
- **Uso de Heurísticas:** Sim.
- **Política Determinística:** Sim.

---

### Etapa 13: Geração de Títulos (Discrepância Arquitetural)
- **Implementação ATIVA em Produção:** [`video_editor/core/title_generator.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/core/title_generator.py) (TitleGenerator V1).
- **Implementação INATIVA / DESCONECTADA:** [`video_editor/title/engine.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/title/engine.py) (TitleEngine V2).
- **Chamadores Atuais:** `cli.py` (linha 160) e `video_editor/server/app.py` (linhas 174, 267).
- **Entradas:** Texto da transcrição, nome do arquivo de origem, `PERSONA.md`.
- **Saídas:** Dicionário com `display_title` e lista de 5 `youtube_titles`.
- **Artefatos Produzidos:** `jobs/<job_id>/job_metadata.json`, campos `job_metadata` em `analysis/decisions.json`.
- **Comportamento de Fallback:** Frequência de palavras acima de 4 letras em `_generate_heuristic_titles`. Como "mano", "exemplo" e "cara" não constam nos stopwords, geram tópicos absurdos.
- **Uso de LLM:** `TitleGenerator V1` tenta chamar `gemini-2.5-flash` diretamente; na ausência de chave, cai no fallback de frequência. `TitleEngine V2` usa `LLMResourceManager` mas nunca é chamado.

---

### Etapa 14: Agrupamento em Unidades Editoriais
- **Arquivo de Implementação:** [`video_editor/trim/segment_grouper.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/trim/segment_grouper.py)
- **Classe / Função:** `SegmentGrouper.group_segments(decisions_doc)`
- **Entradas:** `DecisionsDoc`.
- **Saídas:** Lista de instâncias `EditorUnit` (duração 15s - 90s, papéis discursivos: `THESIS`, `ARGUMENT`, `ANECDOTE`, `COUNTERARGUMENT`, `SETUP`, `PAYOFF`, `CONCLUSION`).
- **Artefatos Produzidos:** `jobs/<job_id>/analysis/editor_units.json`.
- **Chamadores:** `EditorialTrimEngine.analyze_job()`.
- **Dependências:** `RoleClassifier`.
- **Versão:** 1.1.
- **Comportamento de Fallback:** Agrupamento puramente temporal se papéis semânticos forem ambíguos.
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Fusão por proximidade temporal, pausas longas e marcadores de transição discursiva.
- **Política Determinística:** Sim.

---

### Etapa 15: Análise de Removibilidade Editorial (Editorial Trim V1.1)
- **Arquivo de Implementação:** [`video_editor/trim/engine.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/trim/engine.py)
- **Classe / Função:** `EditorialTrimEngine.analyze_job(job_dir)`
- **Entradas:** `analysis/editor_units.json`, `analysis/video_context.json`, `analysis/decisions.json`.
- **Saídas:** `EditorialTrimDoc` contendo recomendações (`KEEP_STRONG`, `KEEP_PERSONALITY`, `TANGENT_CANDIDATE`, `REDUNDANCY_CANDIDATE`, `COMPRESSION_CANDIDATE`).
- **Artefatos Produzidos:** `jobs/<job_id>/analysis/editorial_trim.json`.
- **Chamadores:** `video_editor/server/app.py` (`GET /api/jobs/{job_id}/editorial_trim`).
- **Dependências:** `PersonalityGuardian`, `DependencyGraph`, `SemanticCoreGuard`, `SubspanAnalyzer`, `DamageEvaluator`.
- **Versão:** 1.1.0.
- **Comportamento de Fallback:** Fallback determinístico offline completo sem necessidade de LLM.
- **Uso de LLM:** Não no pipeline principal de trim.
- **Uso de Heurísticas:** Padrões discursivos genéricos em `SemanticCoreGuard`, limiar de personalidade `0.40`, detecção de sub-spans opcionais.
- **Política Determinística:** Sim.

---

### Etapa 16: Construção da Fila de Revisão Humana (Double-Blind)
- **Arquivo de Implementação:** [`video_editor/trim/review_queue.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/trim/review_queue.py)
- **Classe / Função:** `ReviewQueueBuilder.build_queue(trim_doc)`
- **Entradas:** `EditorialTrimDoc`.
- **Saídas:** `HumanEditorialReviewQueueDoc` (amostra estratificada balanceada de 15 a 20 unidades com controles negativos e itens de proteção).
- **Artefatos Produzidos:** `jobs/<job_id>/analysis/human_review_queue.json`.
- **Chamadores:** `EditorialTrimEngine.analyze_job()`, `video_editor/server/app.py`.
- **Dependências:** `ReviewQueueBuilder`.
- **Versão:** 1.1.
- **Comportamento de Fallback:** N/A.
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Amostragem estratificada: 8 candidatos a corte, 2 controles top keep, 2 controles aleatórios, 2 de personalidade não protegida, 1 caso extremo.
- **Política Determinística:** Sim (ordenação por timestamp para evitar viés de ancoragem).

---

### Etapa 17: Interface do Studio & Servidor de API
- **Arquivo de Implementação:** [`video_editor/server/app.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/server/app.py), [`ui/js/app.js`](file:///D:/Workspace/Projetos/VideoEditor/ui/js/app.js)
- **Classe / Função:** FastAPI Application (`app`), Uvicorn server na porta `8765`.
- **Entradas:** Requisições HTTP do navegador.
- **Saídas:** HTML/CSS/JS estáticos, streaming HTTP Range de vídeo/áudio, payloads JSON de auditoria.
- **Artefatos Consumidos:** Todos os artefatos de `analysis/`, `research/`, `output/`.
- **Chamadores:** `cli.py studio` (canônico), navegador do usuário.
- **Dependências:** `FastAPI`, `Uvicorn`, `JobManager`.
- **Versão:** 1.1.
- **Comportamento de Fallback:** Fallback em `STATE["decisions"]` global se `job_id` não for informado.
- **Uso de LLM:** Endpoints de gestão de LLM local (`/api/llm/*`).
- **Uso de Heurísticas:** Redação server-side para modo duplo-cego.
- **Política Determinística:** Sim.

---

### Etapa 18: Renderização e Exportação de Rough Cut
- **Arquivo de Implementação:** [`video_editor/cut_engine/ffmpeg_renderer.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/cut_engine/ffmpeg_renderer.py), [`srt_generator.py`](file:///D:/Workspace/Projetos/VideoEditor/cut_engine/srt_generator.py)
- **Classe / Função:** `FFmpegRenderer.render_rough_cut(input_video, keep_intervals, output_video)`
- **Entradas:** Vídeo original, lista de intervalos mantidos (`keep_intervals`), caminho do arquivo final.
- **Saídas:** Arquivo MP4 renderizado e arquivo SRT sincronizado.
- **Artefatos Produzidos:** `jobs/<job_id>/output/output_roughcut_v{N}.mp4`, `jobs/<job_id>/output/transcript_roughcut_v{N}.srt`.
- **Chamadores:** `video_editor/server/app.py` (`POST /api/render`), `cli.py process --render-now`.
- **Dependências:** Binário `ffmpeg` (filtro `select/aselect` e `concat`), `assert_safe_ffmpeg_output`, `assert_safe_write_path`.
- **Versão:** 1.0.0.
- **Comportamento de Fallback:** Padding de segurança de 0.05s nas bordas de corte.
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Não.
- **Política Determinística:** Sim.

---

### Etapa 19: Memória Editorial & Persistência de Feedback
- **Arquivo de Implementação:** [`video_editor/trim/feedback_store.py`](file:///D:/Workspace/Projetos/VideoEditor/video_editor/trim/feedback_store.py)
- **Classe / Função:** `FeedbackStore.record_decision(...)`
- **Entradas:** Decisão humana (`KEEP`, `REMOVE`, `SHORTEN`, `UNSURE`), modo de decisão, intervalos ajustados, motivo humano.
- **Saídas:** Registro estruturado JSONL persistido.
- **Artefatos Produzidos:** `editor_memory/editorial_trim_feedback.jsonl`.
- **Chamadores:** `video_editor/server/app.py` (`POST /api/editorial_trim/feedback`).
- **Dependências:** `FeedbackStore`.
- **Versão:** 1.1.
- **Comportamento de Fallback:** Criação automática do diretório `editor_memory`.
- **Uso de LLM:** Não.
- **Uso de Heurísticas:** Não.
- **Política Determinística:** Sim.
