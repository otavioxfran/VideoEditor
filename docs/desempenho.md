# Desempenho por etapa (`cli.py desempenho`)

Saber onde o tempo vai em cada vídeo — sem adivinhar e sem depender de relógio externo.
As métricas são locais, ficam dentro do próprio job e nunca são enviadas para fora.

## Uso

```powershell
C:\Dev\video-editor\.venv\Scripts\python.exe cli.py desempenho
C:\Dev\video-editor\.venv\Scripts\python.exe cli.py desempenho <JOB_ID>
C:\Dev\video-editor\.venv\Scripts\python.exe cli.py desempenho --ultimos 5
C:\Dev\video-editor\.venv\Scripts\python.exe cli.py desempenho --json
```

A tabela mostra, para o último run de cada job:

- tempo de parede, CPU e pico de memória por etapa;
- a etapa mais lenta;
- segundos de processamento por minuto de vídeo;
- comparação com a mediana dos runs anteriores do mesmo job
  (`export 117 s, 18% mais rápido que a mediana (142 s, 4 runs)`).

`--json` devolve a mesma informação estruturada (`jobs`, `etapas`,
`comparacoes`, `mais_lenta`, `seg_por_minuto`), para scripts e planilhas.
`--ultimos N` limita a quantidade de jobs exibidos, do mais recente para o mais
antigo (sem ele, todos aparecem); informar um `JOB_ID` ignora o limite.

## Onde ficam as métricas

Cada linha é um JSON independente, anexado em:

- `jobs/<job_id>/metricas.jsonl` quando a etapa tem job;
- `~/.video_editor/metricas.jsonl` nas etapas sem job.

Formato:

```json
{"etapa": "export/lote/encode", "inicio": "2026-12-07T10:00:00.000-03:00",
 "seg": 12.4, "cpu_seg": 10.1, "mem_mb": 812.3, "ok": true, "erro": null,
 "extra": {"lote": 2, "lotes": 9, "run": "a1b2c3d4e5f6"}}
```

- `seg`: tempo de parede com `time.perf_counter`;
- `cpu_seg`: CPU do processo com `time.process_time`;
- `mem_mb`: pico de memória. Usa `psutil` se estiver instalado; senão
  `resource` (POSIX) ou `tracemalloc` (memória Python, disponível no Windows),
  sem instalar nada;
- `ok`/`erro`: uma exceção dentro da etapa grava `ok: false` e continua subindo
  para quem chamou; a etapa não é engolida;
- `run`, dentro de `extra`: agrupa as etapas de uma mesma execução. Etapas de
  topo em sequência (menos de dois minutos entre elas) ficam no mesmo run;
  repetir o mesmo nome abre um run novo. `observabilidade.novo_run()` força essa
  quebra quando necessário.

Aninhamento vira `pai/filho`: `export/lote/ffmpeg (decode+filtros+encode)`, `export/lote/montar grafo`,
`export/aguardando_gpu` etc.

## Etapas instrumentadas

- **Preparação**: `transcrição` e `análise` (rough cut) em
  `video_editor/pipeline.py`.
- **Export**: `export` (run inteiro, com `paralelo=N` em `extra`),
  `export/lote[montar grafo|montar entradas|ffmpeg (decode+filtros+encode)]`,
  `export/encode final` e `export/aguardando_gpu` quando há fallback de GPU em
  `video_editor/export/renderer.py`.
- **Auditoria**: `frames`, `emendas visuais`, `emendas`, `fala`, `ocr` e
  `fala removida` em `video_editor/auditoria/run.py`. Como a auditoria é feita
  sobre o vídeo final, as métricas ficam na pasta do relatório.
- **Reels**: `rosto` (detecção, suavização e comandos de crop) e `render` em
  `video_editor/reels/render.py`.

Nenhuma lógica de edição, render ou auditoria foi alterada: as chamadas
existentes só foram envolvidas.

## Histórico que já existia

Além do `metricas.jsonl`, o comando lê o que os jobs já gravavam:

- `job.json` → `timings` (mídia, áudio, transcrição, atividade, prévia, análise);
- `exports/*/export.json` → `created_at`/`completed_at`, que viram a etapa
  `export` com o tempo de parede do render.

Assim a comparação com a mediana já funciona em jobs antigos, sem precisar
reexportar nada. Quando um export antigo também tem métrica nova, as duas
fontes são deduplicadas pelo `render_id`.

## Lotes em paralelo no export

Quando o vídeo tem mais de um lote (`batch_ranges`), `video_editor/export/renderer.py`
executa até `N` processos FFmpeg simultâneos via `ThreadPoolExecutor`, onde `N` vem
de `snapshot['config'].get('export_parallel', 2)` (`1` mantém a execução em série).

- **Ordem determinística**: mesmo quando os lotes terminam fora de ordem, o
  `concat.txt` e o `filtergraph.txt` mantêm sempre a ordem original dos trechos.
- **Divisão de threads**: `filter_threads()` passa a dividir os núcleos entre
  os processos paralelos (`max(2, núcleos // N)` para `N > 1`), voltando para
  `max(2, núcleos - 1)` no `encode final` e quando `N = 1`.
- **Métricas**: `export` registra `paralelo=N` em `extra` e cada lote continua
  gravando `export/lote` dentro do mesmo `run`.
- **Recuo automático**: se um lote falhar, os pendentes são cancelados, os em
  curso são aguardados e o primeiro erro na ordem dos lotes é devolvido (mantendo
  o recuo GPU → CPU já existente). Se o NVENC falhar por excesso de sessões ou
  VRAM (`OpenEncodeSessionEx`, `incompatible client key`, `out of memory`), os
  lotes não concluídos são refeitos automaticamente em série (`N = 1`) com aviso
  no log antes de qualquer queda para `libx264`.

Medição em vídeo sintético (90 s, 320×180, 30 fps, ~40 cortes em 4 lotes,
`h264_nvenc`): `N=1` em `4.05 s` vs `N=2` em `2.88 s`, com exatamente os mesmos
`1530` quadros e `PSNR = inf dB`. A medição em vídeo real de produção fica a
cargo da revisão.

## Limites conhecidos

- `tracemalloc` mede alocações Python, não o RSS do processo inteiro; o número
  serve para acompanhar tendência, não como limite de memória do sistema.
- O decode, os filtros e o encode acontecem dentro de um único processo FFmpeg.
  A etapa `ffmpeg (decode+filtros+encode)` é o subprocesso inteiro (a soma real
  do trabalho); `montar grafo` e `montar entradas` só medem o Python que prepara
  o grafo e os argumentos, por isso ficam perto de zero. Para separar as
  três fases seria preciso mudar o render, o que esta tarefa não faz.
- Métricas de auditoria ficam na pasta do relatório, não no diretório do job,
  porque a auditoria pode rodar sobre um vídeo final sem job associado.
- Nada aqui usa rede, chaves ou dados de mídia: só nomes de etapa, tempos e
  alguns contadores (`lote`, `codec`, `revisão`).
