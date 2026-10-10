# MINIMAL V1 — Product Acceptance

Estado: **EM ANDAMENTO**. Nenhuma aceitação audiovisual nem sequência de cinco vídeos está aprovada neste documento.
Data: 2026-10-04. Baseline original em `scratch/product-acceptance/frozen-code.json`;
novo congelamento após correção pontual de streaming, antes dos cinco vídeos, em
`scratch/product-acceptance/frozen-code-after-stream-fix.json`; congelamento vigente após
correções do player em `scratch/product-acceptance/frozen-code-after-seek-fix.json`.
Nenhum refactor, alteração de heurística, reorganização ou remoção de legacy realizado nesta aceitação.

## Browser e abertura real

`start-studio.cmd` foi executado. Servidor inicial: PID 2348, http://127.0.0.1:8765/.
Após falha de carregamento e diagnóstico, o launcher foi reiniciado (PID 20116).
Após a correção de streaming, launcher reiniciado novamente: servidor atual PID 16800.
Após correções do player/desconexão precoce: servidor vigente PID 17136.
O launcher abriu o navegador; logs mostram GET 200 para Studio, CSS, JavaScript e `/api/library`.
**Confirmação humana:** “Studio abriu e a lista aparece”. Abertura/lista: PASS.

A automação usada é Browser Use, pelo skill `browser:control-in-app-browser` e cliente browser-client,
com chamadas `browser.tabs.new()` e `tab.goto('http://127.0.0.1:8765/')`.
Erro exato da navegação:

> Browser Use could not complete this action because a browser security check was unavailable. Reason: Browser Use could not request permission. Browser use cannot access http://127.0.0.1:8765 because saved browser permissions could not be verified. Please try again later. This failure may be temporary. The agent may retry after the issue is resolved, but must not bypass browser security controls or use an indirect workaround.

Falhou a verificação interna das permissões de navegação salvas da ferramenta Browser Use.
Não há evidência de erro de permissão do Windows, FFmpeg, servidor ou produto. O componente interno
específico/causa raiz não é informado pela ferramenta; não será inventado. A documentação suportada
de troubleshooting foi consultada e não oferece correção para essa falha específica.
A automação continua indisponível; **o produto real carregou normalmente, confirmado pelo usuário**.
Alternativa adotada: protocolo manual pelo navegador aberto pelo launcher, com registros de usuário
para interações e percepção audiovisual, e leituras locais de logs/artefatos para corroborar tempos/estado.
Após solicitação explícita do usuário, Computer Use controlou o Chrome já aberto pelo launcher:
o Studio foi observado e o editor do job histórico 22-22-22 abriu com transcrição e timeline.
A sessão foi interrompida pelo Escape físico antes da checagem de playback. Não houve alteração
arquitetural ou de permissões. Em 2026-10-04, o usuário voltou ao PC e retomou o protocolo manual;
o servidor continuava respondendo HTTP 200 em localhost:8765.
Diagnóstico adicional do navegador externo: extensão instalada/habilitada e manifesto nativo
correto no perfil Default; o Chrome estava fechado. Foi aberto pelo comando suportado do plugin
`open-chrome-window.js --browser chrome`. Mesmo com o Chrome aberto, seletores `extension` e
`chrome` retornaram Browser is not available. Uma tentativa de Computer Use encerrou por não
conseguir determinar a URL atual com confiança. Em nova tentativa autorizada pelo usuário,
Computer Use reconheceu about:blank e preencheu a URL local, mas Enter não concluiu a navegação:
documento permaneceu about:blank e logs do produto não receberam GET dessa janela.
Foi solicitada somente a abertura manual da URL no Chrome para continuar o protocolo.

## Protocolo manual em localhost

1. Escolher cinco raws; confirmar que o primeiro não foi usado para escrever regras e não é Banco Master.
2. Registrar size/mtime_ns/SHA-256 de cada raw antes do processamento.
3. Na UI: escolher raw, Preparar, acompanhar estágios reais, reproduzir raw, ativar rough cut virtual.
4. Revisar transcrição/sugestões; aplicar um corte, desfazer, marcar com M e recarregar, conferindo persistência.
5. Com A transcrevendo/renderizando, abrir B, tocar, navegar transcrição, consultar timeline e editar.
6. Duas abas de jobs diferentes: conferir mídia/transcrição/timeline/marker/edição/export isolados.
7. Mesmo job, mesma revisão N: editar A e tentar edição B com revisão N, registrar conflito 409 explícito.
   O polling pode atualizar B; confirmar que B ainda mostra N antes da tentativa para não mascarar o caso.
8. Exportar MP4+SRT da UI; registrar render_id/revisão/tempo.
9. Ouvir TODO auto-cut com contexto: CORRECT_AUTO_CUT / FALSE_POSITIVE / UNCERTAIN.
10. Comparar preview/MP4/SRT no início, meio e fim, três autos, três silêncios e dois trechos mantidos vizinhos.
    Se a amostra produzir menos candidatos, registrar o denominador real e a lacuna, sem fabricar casos.
11. Conferir voz não transcrita, música/som relevante e naturalidade de pausas; sem ajustar thresholds.
12. Registrar hash/size/mtime depois; repetir consecutivamente para os cinco vídeos com código inalterado.
13. Bug grave interrompe a sequência. Só após registrar/corrigir é iniciada uma nova sequência de cinco.

## Fluxo diário

| Verificação | Resultado observado |
|---|---|
| Iniciar launcher/Studio | PASS, logs + confirmação humana |
| Lista de raws | PASS, confirmação humana |
| Escolher/preparar job | PENDENTE |
| Progresso real | PENDENTE |
| Abrir editor/reproduzir raw | PASS limitado: screenshot + usuário relata reprodução funcionando no histórico 22-22-22; sem aprovação audiovisual completa |
| Rough cut virtual/transcrição/cortes | Usuário confirmou salto, depois relatou parada sem retomada no corte. Correção técnica aplicada; repetição manual pendente. Transcrição visível; naturalidade/export pendentes |
| Alterar corte/desfazer | PENDENTE |
| Marcador/reload | PENDENTE |
| Exportar MP4+SRT pela UI | PENDENTE |
| Duas abas/jobs distintos | PENDENTE |
| Mesmo job/revisão N/conflito | PENDENTE |

## Worker responsiveness

PENDENTE no produto real. Os testes técnicos de thread bloqueada/leitura não substituem a observação
humana de playback/transcrição/edição de B durante Whisper/FFmpeg de A.
Registrar separadamente latências HTTP e comportamento percebido; ambos ainda sem conclusão real.

## Sequência de cinco vídeos

A seleção dos cinco raws e a elegibilidade fresh do primeiro aguardam confirmação humana.
Os cinco raws não Banco Master atualmente listados em D:/Videos têm jobs históricos;
isso não prova que sejam elegíveis como fresh. Não declarar essa condição sem confirmação.

| # | job_id | duração | ASR | rough-cut-ready | autos | reversões manuais | falsos autos | silêncios comprimidos | render | MP4 | SRT | raw idêntico | PASS/FAIL |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | PENDENTE | — | — | — | — | — | — | — | — | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| 2 | PENDENTE | — | — | — | — | — | — | — | — | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| 3 | PENDENTE | — | — | — | — | — | — | — | — | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| 4 | PENDENTE | — | — | — | — | — | — | — | — | PENDENTE | PENDENTE | PENDENTE | PENDENTE |
| 5 | PENDENTE | — | — | — | — | — | — | — | — | PENDENTE | PENDENTE | PENDENTE | PENDENTE |

## CUT_AUTO review, silêncios e MP4/SRT

Nenhum auto-cut da sequência foi ouvido/classificado nesta aceitação: denominador **ainda não medido**.
Nenhuma avaliação humana de sílabas, informação exclusiva, pausa estilística ou sincronização de export
real está concluída. Qualquer falso positivo destrutivo bloqueia a promoção daquela regra.
Casos UNCERTAIN não contam como aprovação. Não atribuir zero false positives a conteúdo não ouvido.

## Raw integrity

Antes/depois: size, mtime_ns e SHA-256 completos; leituras de hash não escrevem no raw.
Baselines completos dos dois históricos registrados em `scratch/product-acceptance/legacy-before.json`.
Verificação posterior concluída em `scratch/product-acceptance/legacy-after.json`: para ambos,
size/mtime_ns/SHA-256 completos são idênticos ao baseline. Todos os arquivos históricos
listados no baseline também mantêm seus hashes. Nenhum raw foi alterado durante o cálculo.
Baselines dos cinco fresh dependem da seleção.
Nenhum raw foi movido, renomeado, excluído ou escrito nesta aceitação.

## Legacy migration

Jobs históricos escolhidos para verificar preservação humana:
- 2026-09-26_22-22-22_2026-09-30_235518
- 2026-09-26_23-02-28_2026-09-30_222427

Migração executada pelo serviço real para os dois jobs; resultados em
`scratch/product-acceptance/legacy-migration.json`. Arquivos históricos comparados por hash e preservados.
Primeiro job: um corte humano preservado. Segundo: 32 cortes humanos e cinco intervalos protegidos
preservados. Outputs antigos classificados como historical/compatibility unknown.
Computer Use observou a abertura do primeiro editor, com o segmento 4 removido conforme decisão humana.
Playback/abertura do segundo pela UI permanecem pendentes; primeiro raw foi ouvido pelo usuário.
SHA-256 posterior dos dois: PASS. Decisões/arquivos históricos: PASS na comparação de hashes.
Não remover legacy nem promover outputs antigos a current.

## Optional LLM

A: arquivo `config/editorial_provider.local.json` ausente na inspeção inicial; nenhum provider ativado.
PENDENTE confirmação de prompt e uso mecânico pela UI sem chave.
B: usuário informa possuir provider gratuito configurado e poder autorizar texto na UI.
O arquivo esperado não está presente neste checkout; localização/configuração precisa ser esclarecida.
C: PENDENTE ensaio real de indisponibilidade/quota/erro; testes fakes permanecem evidência técnica apenas.
Não coletar chave na conversa, inferir chave do ambiente ou enviar texto sem consentimento explícito.
Vídeo/áudio nunca são payloads do cliente textual.

## Testes técnicos seguros

**63 testes aprovados nesta aceitação**, em 56,37 s. Um aviso de depreciação TestClient/HTTPX.
Após a correção pontual: **64 PASS em 67,68 s**, mesmo aviso. Caso novo:
`tests/minimal/test_api.py::test_media_stops_reading_abandoned_range`.
Após correções do player/desconexão precoce: **65 PASS em 61,95 s**, mesmo aviso.
Caso novo: `tests/minimal/test_ui_flow.py::test_rough_cut_does_not_seek_forever_at_quantized_frame_boundary`.
Saída preservada em `scratch/product-acceptance/test-results-after-seek-fix.txt`.
Executado `python -B -m pytest -q`; `pytest.ini` limita a suíte a `tests/minimal`.
Todos usam fixtures/tempdirs; nenhum teste histórico conhecido por modificar jobs reais foi executado.
Não foi criado benchmark metodológico. Inventário abaixo inclui cada caso parametrizado.

## Bugs encontrados / correções antes da sequência final

- GET `/favicon.ico` retorna 404: observado nos logs; não impediu carregar o Studio/lista.
- Screenshot enviado pelo usuário mostra o editor histórico 22-22-22 aberto no navegador integrado,
  revisão 0, raw 19:31 / virtual 19:28, modo Original e player pausado em 00:07.
  Mensagem observada: `The play() request was interrupted by a call to pause().`
  A origem da interrupção e a possibilidade de retomar pelo Play nativo ainda precisam de reprodução;
  após orientação para Play nativo, usuário respondeu “parece que tá funcionando sim dog”.
  Reprodução do raw confirmada pelo usuário, sem reprodução confirmada do erro de interrupção.
  Sincronização perceptual e preview contextual ainda pendentes. Não houve sequência de cinco
  iniciada nem correção de código.
- Correção pontual antes da sequência: respostas de mídia cancelam leituras após `http.disconnect`.
  Implementada em `video_editor/media.py`, usada pelas respostas de mídia em `server/jobs_api.py`.
  Nenhuma heurística, timeline, decisão ou formato de exportação mudou.
- Bloqueio real informado pelo usuário: “nem carega mais”; screenshot mostra transcrição carregada,
  revisão 0 e player esperando mídia, sem duração nos controles nativos.
  Servidor inicial respondia HTTP 206 para ranges corretos, mas 4 MiB demoraram 10,625 s,
  e o moov final de 884.022 bytes demorou 3,172 s. Leitura local de 4 MiB foi imediata.
  Log também contém ConnectionResetError WinError 10054, sem nexo causal estabelecido.
  Diagnóstico isolado somente leitura do mesmo raw via FileResponse/middleware: 4 MiB em 0,062 s
  com blocos padrão; hipótese de tamanho de bloco como causa foi descartada, sem alteração de código.
  Confirmado que não havia preparação/exportação ativa, somente o processo identificado como
  `python cli.py studio` foi encerrado e `start-studio.cmd` reiniciado. Após reinício:
  job HTTP 200 em 0,031 s; 4 MiB HTTP 206 em 0,078 s; moov final HTTP 206 em 0,047 s.
  A lentidão foi recuperada operacionalmente; causa raiz e estabilidade após desconexões ainda
  não comprovadas. Reprodução pela UI após reinício pendente. Aceitação suspensa por esse bloqueio;
  nenhuma sequência de cinco havia sido iniciada. Raw, decisões e heurísticas não alterados.
- Usuário informou que o vídeo voltou, mas “tá travando um pouco”; novo screenshot também mostra
  Play interrompido. Ainda não distinguiu Play nativo de “Ouvir no raw”; comportamento contextual pendente.
  Falha de desconexão reproduzida isoladamente: FileResponse original leu/enviou mais 127 blocos
  após sinal `http.disconnect`. Regressão exige encerrar sem drenar o arquivo (no máximo um bloco em voo).
  Testes API após correção: 7 PASS. Teste no servidor real após 30 requests abertos e abandonados:
  ranges de 4 MiB em 0,063 / 0,062 / 0,063 / 0,063 s, bytes idênticos ao raw.
  Resultado em `scratch/product-acceptance/stream-disconnect-fix.json`. Size/mtime do raw preservados;
  SHA-256 completo posterior foi posteriormente verificado para os dois históricos, sem alteração.
  Lentidão por leituras abandonadas corrigida tecnicamente;
  fluidez perceptual e estabilidade no navegador ainda precisam de confirmação humana.
  Após orientação para Ctrl+F5 e Play nativo, usuário confirmou: “ta fluido”.
  Fluidez de reprodução após a correção: PASS no trecho observado pelo usuário.
  Passagem pelo corte, preview contextual e estabilidade prolongada continuam pendentes;
  esta confirmação não aprova MP4/SRT nem a sequência de cinco vídeos.
  Em seguida, usuário confirmou “sim ele pula” ao testar rough cut perto de 45–48 s.
  Salto virtual confirmado; a resposta não atesta, por si só, ausência de sílabas cortadas.
- Usuário posteriormente esclareceu: “Estou no rough cut; para perto do corte e não retoma”.
  Falha técnica reproduzida com relógio de mídia quantizado em microssegundos: destino da timeline
  48,333333333333336 s volta como 48,333333 s e gerou cinco seeks iguais em cinco atualizações.
  Comparação de entrada em KEEP agora tolera 1 microssegundo; nenhum intervalo do backend mudou.
  Regressão falhou antes (5 seeks em vez de 1), passou depois e verifica avanço após o salto e
  pausa somente no término real da timeline. “Voltar ao rough cut” agora habilita o modo
  explicitamente e cancela limite contextual; término contextual é ignorado durante seeking.
  Correção adicional de streaming: monitorar desconexão após cabeçalhos evita cancelar uma
  resposta antes que o middleware a receba. Regressão de desconexão precoce falhou antes e passou depois.
  API/player/timeline: 19 PASS após alterações. FFmpeg decodificou áudio e vídeo via endpoint HTTP
  entre 40 e 55 segundos (15 segundos), exit 0; isso verifica mídia servida, não fluidez do browser.
  Usuário concedeu acesso ao browser; nova tentativa Browser Use ainda retornou a mesma falha
  de verificação de permissões salvas. Não houve controle de browser por essa ferramenta.
  Repetição audiovisual pela UI permanece pendente. Nenhuma sequência de cinco foi iniciada.

## Dívida de aceitação restante

Protocolos de UI, playback simultâneo, conflito real em duas abas, cinco vídeos consecutivos,
revisão de todos os autos, áudio/MP4/SRT reais, hashes dos cinco novos, confirmação audiovisual das migrações e três estados de LLM
aguardam execução. PENDENTE não significa PASS nem demonstra, isoladamente, defeito do produto.

## Inventário dos 63 testes

```text
tests/minimal/test_api.py::test_server_reads_and_ranges_while_worker_is_busy
tests/minimal/test_api.py::test_revision_mandatory_and_queries_pure
tests/minimal/test_api.py::test_snapshot_race_and_two_real_export_requests
tests/minimal/test_api.py::test_historical_download_is_labeled_and_not_current
tests/minimal/test_api.py::test_recovery_marks_incomplete_work_without_publishing_partials
tests/minimal/test_api.py::test_modified_snapshot_is_rejected_before_renderer
tests/minimal/test_editing.py::test_real_concurrent_edit_one_wins
tests/minimal/test_editing.py::test_two_jobs_markers_undo_and_partial_restore
tests/minimal/test_editing.py::test_changed_transcript_cannot_reapply_edit
tests/minimal/test_editorial_contract.py::test_import_cannot_cut_or_verify
tests/minimal/test_editorial_contract.py::test_external_send_requires_explicit_true
tests/minimal/test_editorial_contract.py::test_no_environment_key_detection
tests/minimal/test_editorial_contract.py::test_removed_claim_remains_in_brief_with_raw_reference
tests/minimal/test_editorial_contract.py::test_hallucinated_number_rejected
tests/minimal/test_editorial_contract.py::test_generated_titles_preserve_claims_and_require_brief
tests/minimal/test_editorial_contract.py::test_delayed_llm_cannot_overwrite_human_import
tests/minimal/test_export.py::test_real_mp4_srt_sync_and_concurrent_export_requests[medium-24]
tests/minimal/test_export.py::test_real_mp4_srt_sync_and_concurrent_export_requests[medium-1]
tests/minimal/test_export.py::test_real_mp4_srt_sync_and_concurrent_export_requests[ultrafast-1]
tests/minimal/test_export.py::test_filtergraph_does_not_go_in_windows_command_line
tests/minimal/test_export.py::test_preparation_checkpoints_and_real_acoustic_detection
tests/minimal/test_export.py::test_silero_vad_is_local_and_required_for_silence
tests/minimal/test_export.py::test_quiet_tone_is_measured_as_sound_even_below_silencedetect_threshold
tests/minimal/test_export.py::test_mono_phase_cancellation_does_not_authorize_native_silence
tests/minimal/test_jobs.py::test_legacy_read_pure_and_human_decisions_preserved
tests/minimal/test_jobs.py::test_unique_jobs_same_second
tests/minimal/test_jobs.py::test_second_runtime_cannot_start_same_workspace
tests/minimal/test_jobs.py::test_missing_legacy_mtime_compares_actual_raw_and_copy
tests/minimal/test_jobs.py::test_job_path_validation[..]
tests/minimal/test_jobs.py::test_job_path_validation[../other]
tests/minimal/test_jobs.py::test_job_path_validation[a/b]
tests/minimal/test_jobs.py::test_job_path_validation[a\\b]
tests/minimal/test_jobs.py::test_job_path_validation[C:raw]
tests/minimal/test_jobs.py::test_job_path_validation[.]
tests/minimal/test_jobs.py::test_job_path_validation[invalid space]
tests/minimal/test_raw_safety.py::test_raw_alias_and_write_escape_are_blocked
tests/minimal/test_raw_safety.py::test_same_basename_is_never_substituted
tests/minimal/test_raw_safety.py::test_atomic_failure_preserves_state_and_raw
tests/minimal/test_retake_safety.py::test_ambiguous_candidates_actually_found_but_never_cut[O relat\xf3rio informa o valor de 100 mil reais-O relat\xf3rio informa o valor de 200 mil reais]
tests/minimal/test_retake_safety.py::test_ambiguous_candidates_actually_found_but_never_cut[O relat\xf3rio informa que ele n\xe3o recebeu o pagamento-O relat\xf3rio informa que ele recebeu o pagamento]
tests/minimal/test_retake_safety.py::test_ambiguous_candidates_actually_found_but_never_cut[Eu acho que ele morreu-Eu acho que ele pagou tudo hoje]
tests/minimal/test_retake_safety.py::test_ambiguous_candidates_actually_found_but_never_cut[Isso precisa acabar agora mesmo.-Isso precisa acabar agora mesmo.]
tests/minimal/test_retake_safety.py::test_ambiguous_candidates_actually_found_but_never_cut[Esse exemplo mostra como funciona.-Esse exemplo mostra como funciona no cotidiano.]
tests/minimal/test_retake_safety.py::test_ambiguous_candidates_actually_found_but_never_cut[O prazo acaba em setembro de 2026-O prazo acaba em outubro de 2026]
tests/minimal/test_retake_safety.py::test_ambiguous_candidates_actually_found_but_never_cut[Paulo recebeu o pagamento ontem-Maria recebeu o pagamento ontem]
tests/minimal/test_retake_safety.py::test_reset_in_other_statement_does_not_discard_previous
tests/minimal/test_retake_safety.py::test_isolated_production_command_has_word_evidence
tests/minimal/test_retake_safety.py::test_intra_segment_repeat_is_review_only
tests/minimal/test_retake_safety.py::test_acoustic_proof_and_word_overlap
tests/minimal/test_retake_safety.py::test_quiet_music_energy_cannot_authorize_silence_cut
tests/minimal/test_timeline.py::test_micro_cut_is_not_resurrected
tests/minimal/test_timeline.py::test_retained_short_pause_is_not_merged
tests/minimal/test_timeline.py::test_invalid_cut_rejected[-1-2]
tests/minimal/test_timeline.py::test_invalid_cut_rejected[2-2]
tests/minimal/test_timeline.py::test_invalid_cut_rejected[3-2]
tests/minimal/test_timeline.py::test_invalid_cut_rejected[0-21]
tests/minimal/test_timeline.py::test_invalid_cut_rejected[nan-1]
tests/minimal/test_timeline.py::test_invalid_cut_rejected[0-inf]
tests/minimal/test_timeline.py::test_subtitles_preserve_kept_pauses_and_clip_at_cuts
tests/minimal/test_timeline.py::test_frame_alignment_is_part_of_preview_contract
tests/minimal/test_transcription.py::test_gpu_fallback_only_for_device_error_and_cache_only
tests/minimal/test_transcription.py::test_decode_failure_is_not_disguised_as_gpu_fallback
tests/minimal/test_ui_flow.py::test_player_consumes_backend_timeline_and_context_can_play_removed_range
```
> Nova tentativa no navegador integrado, em 2026-10-04, a pedido explícito do usuário: seleção `iab` concluída; nenhuma aba existente; criação de aba seguida de navegação ao editor em `http://127.0.0.1:8765` falhou antes de carregar a página. Erro: “Browser Use could not request permission […] saved browser permissions could not be verified.” A autorização humana permanece válida; a verificação interna de permissões da automação está indisponível. Esta tentativa não valida playback nem a correção do seek. O protocolo manual em localhost continua sendo a alternativa; não houve alteração de arquitetura nem contorno dos controles de segurança.
