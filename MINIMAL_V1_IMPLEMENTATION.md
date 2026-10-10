# Minimal V1 — implementação e validação

## Entrega

O entry point `video_editor/server/app.py` e a CLI usam o mesmo serviço de preparação,
persistência e exportação. O runtime novo não importa engines de títulos, trim, risk,
artifact registry, resource manager ou detectores antigos.

O fluxo novo de preparação, edição, exportação e assistência opcional está implementado,
incluindo leitor e migração lateral de jobs antigos. A retirada física dos módulos históricos
permanece condicionada à aprovação humana de cinco vídeos reais, conforme a etapa 6 do plano.
O servidor e a CLI anteriores estão preservados em `server/legacy_app.py` e
`scripts/legacy_cli.py` como referência; não são entry points suportados.
A UI anterior permanece preservada; somente `ui/minimal` é servida.

## Contratos

- `jobs.py`: UUID, fonte explícita com size/mtime/inode, diagnóstico de alteração e migração lateral.
- `storage.py`, `core/atomic_io.py`, `core/job_lock.py`: escrita atômica e lock entre threads/processos.
- `settings.py`: somente configurações usadas pelo runtime; regras e settings experimentais não são importados.
- `pipeline.py`, `worker.py`: fila limitada, um worker, progresso real, checkpoints e erros persistentes.
- `transcription.py`: Whisper local, IDs de palavras, configuração efetiva e fallback GPU restrito.
- `activity.py`: evidência abaixo de -40 dB nos canais do raw + Silero VAD local + palavras/margens.
  Auto-compressão exige também confirmação a -65 dB no raw e energia mono conservadora;
  ausência de fala, música baixa e cancelamento de fase não bastam. Pausas <=2,5 s são preservadas.
- `cuts.py`, `cut_policy.py`: candidatos separados de autorização. Similaridade nunca autoriza descarte.
- `editing.py`: revisão obrigatória, cortes/restauração parcial/proteção, marcadores na origem e desfazer persistente.
- `timeline.py`: união exata de cortes, alinhamento explícito a frames e mapa origem/saída.
- `export/`: snapshot imutável, identidade única, MP4/SRT do mesmo mapa, validação antes de publicar.
  Lotes de até 24 KEEP intervals evitam filtros paralelos ilimitados; vídeo é codificado uma vez,
  áudio PCM é unido antes da codificação AAC final. Buscar antes do corte preserva priming de áudio.
- `editorial/`: prompt local, importação com evidência, claims confirmados por humano e um provider opcional.
- `server/`: rotas por job; GETs não geram análises nem escrevem estado.
- `ui/minimal`: vídeo/transcrição/timeline centrais, painéis de revisão e atualização por revisão.

Uma tentativa incompleta com prefixo repetido ainda permanece sugestão. A política inicial
prefere menor recall a aprovar uma regra sem validação audiovisual humana.

```text
jobs/<id>/
  job.json
  transcript.json
  suggestions.json
  edit.json
  audio/extracted_16k.wav, checkpoint.json, activity.json
  editorial/prompt.md, brief.json, status.json, retakes.json, history/
  exports/<id>/snapshot.json, export.json, video.mp4, subtitles.srt, filtergraph*.txt, concat.txt
```

Claims e suas evidências ficam dentro do briefing, evitando uma segunda autoridade de estado.
O histórico de edição permanece no commit atômico de `edit.json`.
Snapshots carregam transcrição e configuração congeladas; exportações não vivem dentro da edição.

## Evidência executada

- **63 testes aprovados** na suíte isolada de contratos, fontes, concorrência, migração,
  retakes, VAD, timeline e mídia; um aviso de depreciação do TestClient/HTTPX, sem falhas.
- Dois requests de exportação concorrentes executam FFmpeg real em diretórios diferentes.
- Flashes/pulsos no início, meio e fim mantêm diferença A/V <=1 frame na fixture; SRT <=100 ms.
- Teste de edição concorrente usa threads reais: um sucesso e um conflito de revisão.
- Requisições de leitura e Range permanecem disponíveis durante worker bloqueado em fixture controlada.
- Fonte de teste mantém bytes/mtime durante preparação, edição e exportação.
- Importação/LLM não editam cortes nem verificam claims automaticamente; falta de chave/quota volta ao prompt.
- Migração dos oito jobs em cópias temporárias passou, sem modificar os originais.
  Os dois jobs iniciais sem mtime usam comparação SHA-256 do raw e da cópia explicitamente registrada.
- Reinício marca tarefas incompletas; snapshots alterados são recusados antes de chamar FFmpeg.
- Um resultado semântico atrasado não sobrescreve um briefing humano mais recente.
- Claims de conteúdo removido continuam ancorados no raw e recebem estado derivado da timeline.
- Preparação real de `sample_test.mp4` (25,13 s): Whisper small CUDA int8_float16; MP4 com h264_nvenc.
- Após impor cache offline: preparação 7,39 s; ASR 6,25 s, incluindo carga de modelo 3,22 s e transcrição 2,20 s.
- O primeiro ensaio, com consulta de cache à rede habilitada, demorou ~297 s na etapa ASR.
  O runtime agora usa `local_files_only=True`; download de pesos é um comando separado.

Relatórios locais destes ensaios: `scratch/minimal-real-c475422e/validation.json` e
`scratch/minimal-warm-asr-284e92bd/validation.json`. São medições de uma amostra curta,
sem extrapolação para vídeos de 60 minutos. Nenhum provider externo foi ativado.

Ensaio sintético de uma hora, 160×90 a 30 fps, 599 cortes/600 intervalos e 25 lotes:
exportação em 56,92 s com libx264. Diferença A/V observada <=0,875 ms nos pulsos do início,
meio e fim; SRT coincide com o mapa nesses pontos; bytes/mtime/hash da fonte preservados.
O maior grafo individual tem 5.487 bytes e é passado por arquivo. Relatório:
`scratch/minimal-scale-validation.json`. Isso valida escala dos intervalos no Windows,
não desempenho em HD, transcrição de uma hora nem qualidade perceptual de todos os cortes.
O primeiro ensaio com grafo único foi interrompido por desempenho ruim; o resultado acima usa lotes.
O caminho em lotes também passou com `h264_nvenc`: 120 s sintéticos, 59 cortes,
três lotes, 6,14 s incluindo validação. Relatório: `scratch/minimal-nvenc-batch-validation.json`.

O FFmpeg instalado removeu `-filter_complex_script`; o renderer usa a opção atual de leitura
de argumento de arquivo `-/filter_complex`, conforme a [documentação oficial](https://ffmpeg.org/ffmpeg.html).
Isso mantém o grafo fora da linha de comando do Windows.

## Pendências de aceitação, sem simular conclusão

1. Revisão audiovisual humana de todos os autos de uma amostra real, com denominador e falsos positivos informados.
2. Cinco vídeos de trabalho consecutivos aprovados antes de remover engines, scripts e testes históricos.
3. Sessão real de browser com duas abas, playback, rede interrompida e revisão concorrente.
4. Medição de ASR e render em gravação real de 60 minutos na RTX 2060; o smoke longo usa baixa resolução.
5. Avaliação de pausa estilística/música baixa na amostra humana e ajustes conservadores, se necessários.
6. Teste opcional de provider na conta gratuita quando o usuário o configurar e autorizar envio textual.

O teste interativo via Browser foi impedido pela indisponibilidade da verificação das permissões
salvas para `http://127.0.0.1:8876`. Nenhum navegador alternativo foi usado para contornar o bloqueio.
O teste JS do player usa eventos de DOM simulados e está identificado como contrato, não prova visual.

Jobs antigos, raws, áudios de revisão, decisões e resultados históricos permaneceram preservados.
Nenhuma migração de job de trabalho foi acionada automaticamente.
