"""Execute supplied keeps verbatim, with bounded filter fan-out on long edits."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import ContextVar, copy_context
import logging
import os
import subprocess
import threading
from pathlib import Path
from video_editor import media, storage
from video_editor.analysis import enfase, framing
from video_editor.encoding import encoder_args, exact_timescale, gpu_error, max_bitrate  # noqa: F401
from video_editor.observabilidade import etapa
from video_editor.safety import destination

DEFAULT_CONFIG = dict(video_codec='h264_nvenc', audio_codec='aac', audio_bitrate='192k',
                      fade_seconds=.015, crossfade_seconds=.06, hardware_decode=True, contract=5,
                      nvenc_cq=21, x264_crf=20, reference_max_bitrate=20_000_000)

MAX_BATCH_KEEPS = 24
# A batch decodes its whole source range, removed spans included; a long cut starts a new
# batch (seek) so the removed content is skipped instead of decoded and thrown away.
BATCH_GAP_SECONDS = 10.0


MIN_CROSSFADE_HALF = .002
_LOGGER = logging.getLogger(__name__)
_PARALLEL = ContextVar('export_parallel', default=1)
_ERROS_SESSAO_NVENC = ('openencodesessionex', 'incompatible client key', 'out of memory')


def _paralelo(config):
    """Quantidade de lotes FFmpeg simultâneos no export (padrão 2, mínimo 1)."""
    valor = (config or {}).get('export_parallel', 2)
    try:
        return max(1, int(2 if valor is None else valor))
    except (TypeError, ValueError):
        return 2


def _erro_sessao_nvenc(result):
    """Indica falha de NVENC por excesso de sessões simultâneas ou falta de VRAM."""
    texto = (getattr(result, 'stderr', None) or '').lower()
    return any(termo in texto for termo in _ERROS_SESSAO_NVENC)


def _executar_lotes_paralelo(total_lotes, rodar_indice, parallel):
    """Executa lotes em paralelo até `parallel`, cancelando pendentes na primeira falha."""
    cancelado = threading.Event()

    def _executar_se_ativo(index):
        if cancelado.is_set():
            return None
        try:
            result = rodar_indice(index, parallel)
        except BaseException:
            cancelado.set()
            raise
        if result.returncode:
            cancelado.set()
        return result

    workers = min(parallel, total_lotes)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futuros = [
            executor.submit(copy_context().run, _executar_se_ativo, index)
            for index in range(total_lotes)
        ]
        for futuro in as_completed(futuros):
            if futuro.cancelled():
                continue
            try:
                resultado = futuro.result()
            except BaseException:
                cancelado.set()
                for item in futuros:
                    item.cancel()
                continue
            if resultado is not None and resultado.returncode:
                cancelado.set()
                for item in futuros:
                    item.cancel()

    results = [None] * total_lotes
    excecao = None
    for index, futuro in enumerate(futuros):
        if futuro.cancelled():
            continue
        try:
            results[index] = futuro.result()
        except BaseException as exc:
            if excecao is None:
                excecao = exc
    if excecao is not None:
        raise excecao
    return results


def batch_ranges(keeps, max_keeps=None, gap=None):
    """(start, end) index ranges of keeps: at most max_keeps each, split at removed spans >= gap."""
    max_keeps = max_keeps or MAX_BATCH_KEEPS  # read at call time (tests patch the module)
    gap = BATCH_GAP_SECONDS if gap is None else gap
    ranges, start = [], 0
    for i in range(1, len(keeps) + 1):
        if i == len(keeps) or i - start >= max_keeps or keeps[i]['source_start'] - keeps[i - 1]['source_end'] >= gap:
            ranges.append((start, i))
            start = i
    return ranges


def filter_threads(parallel=None):
    """Threads for the filter graph (zoom scaling, trims): divided across parallel FFmpeg workers."""
    cores = os.cpu_count() or 4
    n = _PARALLEL.get() if parallel is None else max(1, int(parallel))
    if n > 1:
        return str(max(2, cores // n))
    return str(max(2, cores - 1))


def crossfade_halves(keeps, crossfade_seconds):
    """Half-length of the crossfade at each join, borrowed from the removed span on both sides."""
    halves = []
    for left, right in zip(keeps, keeps[1:]):
        removed = right['source_start'] - left['source_end']
        half = min(crossfade_seconds / 2, removed / 2,
                   (left['source_end'] - left['source_start']) / 4,
                   (right['source_end'] - right['source_start']) / 4)
        halves.append(half if half >= MIN_CROSSFADE_HALF else 0)
    return halves


def _framing_pieces(keeps, scales, changes, anchors, width, height, any_zoom):
    """Filtro por keep e, quando há ênfase, os pedaços internos daquele keep.

    Sem troca interna o filtro é exatamente o de antes (`frames[i]`); com troca, o
    keep é dividido em tempo de FONTE nos mesmos pontos, cada pedaço com seu filtro.
    O áudio não é dividido: continua um `atrim` só por keep.
    """
    frames, pieces = [], []
    for keep, scale, keep_changes, anchor in zip(keeps, scales, changes, anchors):
        frames.append(framing.video_filter(scale, width, height, anchor)
                      or ('setsar=1' if any_zoom else ''))
        if not keep_changes:
            pieces.append(None)
            continue
        segments, cursor = [], float(keep['source_start'])
        for change in keep_changes:
            inicio = keep['source_start'] + (change['inicio'] - keep['output_start'])
            fim = keep['source_start'] + (change['fim'] - keep['output_start'])
            if inicio > cursor + 1e-6:
                segments.append((cursor, inicio, scale))
            segments.append((inicio, fim, change['nivel']))
            cursor = fim
        if float(keep['source_end']) > cursor + 1e-6:
            segments.append((cursor, float(keep['source_end']), scale))
        pieces.append([
            dict(start=inicio, end=fim,
                 filter=framing.video_filter(nivel, width, height, anchor)
                 or ('setsar=1' if any_zoom else ''))
            for inicio, fim, nivel in segments if fim > inicio
        ])
    return frames, pieces


def _graph(keeps, fade_seconds, offset=0, origin=None, fps=None, audio_input=0,tail_padding=0,crossfade_seconds=0,framing_filters=None,video_pieces=None):
    # Joins crossfade room tone instead of dipping to silence. Each side borrows `half`
    # from the removed span, so every join adds 2*half and the crossfade removes it again:
    # audio length stays exactly the sum of the keeps and A/V sync is unchanged.
    halves = crossfade_halves(keeps, crossfade_seconds)
    parts, videos = [], []
    for i, keep in enumerate(keeps):
        start, end = keep['source_start'] - offset, keep['source_end'] - offset
        video_clock = audio_clock = ''
        if origin is not None:
            video_clock = f'fps={fps:.9f},'
            audio_clock = 'aresample=async=1:first_pts=0,'
        pieces = video_pieces[i] if video_pieces and i < len(video_pieces) else None
        if pieces:
            # Only the video is divided: one trim per framing change, no new audio join.
            labels = []
            for j, piece in enumerate(pieces):
                piece_start = piece['start'] - offset
                piece_end = piece['end'] - offset
                clock = video_clock
                if tail_padding > .001 and j == len(pieces) - 1:
                    clock += f'tpad=stop_mode=clone:stop_duration={tail_padding:.9f},'
                frame = f",{piece['filter']}" if piece.get('filter') else ''
                label = f'[v{i}_{j}]'
                parts.append(f'[0:v:0]{clock}trim=start={piece_start:.9f}:end={piece_end:.9f},'
                             f'setpts=PTS-STARTPTS{frame}{label}')
                labels.append(label)
            parts.append(''.join(labels) + f'concat=n={len(pieces)}:v=1:a=0[v{i}]')
            videos.append(f'[v{i}]')
        else:
            if tail_padding>.001:
                video_clock+=f'tpad=stop_mode=clone:stop_duration={tail_padding:.9f},'
            frame = f',{framing_filters[i]}' if framing_filters and framing_filters[i] else ''
            parts.append(f'[0:v:0]{video_clock}trim=start={start:.9f}:end={end:.9f},setpts=PTS-STARTPTS{frame}[v{i}]')
            videos.append(f'[v{i}]')
        before = halves[i - 1] if i else 0
        after = halves[i] if i < len(halves) else 0
        a_start, a_end = start - before, end + after
        duration = a_end - a_start
        fade = min(fade_seconds, (end - start) / 2)
        # Short fades remain only where nothing crossfades: batch edges and tiny removals.
        fades = (f',afade=t=in:d={fade:.9f}' if not before else '') + \
                (f',afade=t=out:st={duration-fade:.9f}:d={fade:.9f}' if not after else '')
        parts.append(f'[{audio_input}:a:0]{audio_clock}atrim=start={a_start:.9f}:end={a_end:.9f},'
                     f'asetpts=PTS-STARTPTS{fades}[a{i}]')
    parts.append(''.join(videos) + f'concat=n={len(keeps)}:v=1:a=0[outv]')
    current = '[a0]'
    for i, half in enumerate(halves, start=1):
        label = '[outa]' if i == len(keeps) - 1 else f'[x{i}]'
        if half:
            parts.append(f'{current}[a{i}]acrossfade=d={2 * half:.9f}:c1=qsin:c2=qsin{label}')
        else:
            parts.append(f'{current}[a{i}]concat=n=2:v=0:a=1{label}')
        current = label
    if len(keeps) == 1:
        parts.append('[a0]anull[outa]')
    return ';\n'.join(parts)


def _execute(arguments):
    return subprocess.run([media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
                           '-filter_complex_threads', filter_threads(), *arguments],
                          capture_output=True, text=True, encoding='utf-8', errors='replace')


def _encoder(codec, config, media_info):
    return encoder_args(codec, config, media_info)


def _gpu_error(result):
    return gpu_error(result)


def render(snapshot, output, root):
    # O job_id vem do diretório do job; diretórios de teste também recebem as
    # métricas, mas nunca o JOBS_DIR real.
    nome = Path(root).name
    job_id = nome if len(nome) == 32 and all(c in '0123456789abcdef' for c in nome) else None
    with etapa('export', job_id, _diretorio=Path(root),
               render_id=Path(output).parent.name, revision=snapshot.get('revision'),
               paralelo=_paralelo(snapshot.get('config'))):
        return _render(snapshot, output, root)


def _render(snapshot, output, root):
    job_id = None
    nome = Path(root).name
    if len(nome) == 32 and all(c in '0123456789abcdef' for c in nome):
        job_id = nome
    metricas = dict(job_id=job_id, _diretorio=Path(root))
    source = snapshot['source']['path']
    sources = [source, *snapshot.get('protected_sources', [])]
    output = destination(output, root, sources)
    keeps = snapshot['timeline']['keeps']
    if not keeps:
        raise ValueError("Todos os intervalos foram removidos.")
    # One framing plan for the whole edit: batches must not restart the alternation.
    punch_in = snapshot['config'].get('punch_in')
    zoom_enfase = bool(snapshot['config'].get('zoom_enfase')) or bool(
        (punch_in or {}).get('zoom_enfase'))
    detected = None
    if zoom_enfase or (punch_in and punch_in.get('enabled') and punch_in.get('scene_aware')):
        try:
            detected = framing.scenes(snapshot['source']['path'], snapshot['source'],
                                      snapshot['timeline'], Path(root) / framing.CACHE_PATH)
            detected = detected.get('scenes')
        except Exception:
            # A failed classification never blocks the export: it just disables the zoom.
            detected = None
    plan_config = dict(punch_in or {})
    plan_config['zoom_enfase'] = zoom_enfase
    plan_config['enfase'] = snapshot['config'].get('enfase') or {}
    palavras = enfase.carregar(root, snapshot.get('transcript'))
    plan = framing.plan(snapshot['timeline'], snapshot.get('transcript') or dict(segments=[]),
                        plan_config, detected, palavras=palavras)
    scales, changes = plan['scales'], plan['changes']
    anchors = framing.anchors(detected, len(keeps))
    any_zoom = any(scale > 1 for scale in scales) or any(
        change['nivel'] > 1 for keep_changes in changes for change in keep_changes)
    frames, pieces = _framing_pieces(keeps, scales, changes, anchors,
                                     snapshot['media'].get('width'),
                                     snapshot['media'].get('height'), any_zoom)
    zoom_moments = [
        dict(inicio=change['inicio'], fim=change['fim'], nivel=change['nivel'],
             motivo=change['motivo'])
        for keep_changes in changes for change in keep_changes
    ]
    graph = destination(output.parent / 'filtergraph.txt', root, sources)
    partial = destination(output.parent / 'video.partial.mp4', root, sources)
    intermediates = []
    origin = snapshot['media'].get('origin') if snapshot['media'].get('timing_contract') == 2 else None
    clock_args = ['-ss',f'{origin:.9f}'] if origin is not None and origin>0 else []
    fps = snapshot['media']['fps']
    # Frame-exact timestamps let the finishing render copy untouched stretches later.
    timescale = exact_timescale(fps)
    audio=snapshot.get('audio_source')
    audio_index=1 if audio else 0

    hardware_decode=False

    def inputs(seek=(),span=None):
        duration_args=['-t',f'{span:.9f}'] if span is not None else []
        # With zoom the frames come back to system memory (the crop runs on the CPU), but NVDEC still decodes:
        # it measured 27% faster than CPU decode and frees the processor (2026-12-06).
        decode_args=(['-hwaccel','cuda'] if hardware_decode=='download' else
                     ['-hwaccel','cuda','-hwaccel_output_format','cuda'] if hardware_decode else [])
        args=[*decode_args,*seek,*duration_args,*(['-an'] if audio else []),'-i',source]
        if audio:
            # PCM is already on the normalized source clock; no codec priming is lost.
            offset=float(seek[1])-(origin or 0) if seek else 0
            args.extend([*(['-ss',f'{offset:.9f}'] if offset>0 else []),*duration_args,'-i',audio['path']])
        return args

    def execute(codec):
        ranges = batch_ranges(keeps)
        if len(ranges) == 1:
            with etapa('lote', lotes=1, **metricas):
                with etapa('montar grafo', **metricas):
                    storage.write_text(graph, _graph(keeps, snapshot['config']['fade_seconds'], origin=origin, fps=fps,audio_input=audio_index,tail_padding=snapshot['media'].get('tail_padding',0),crossfade_seconds=snapshot['config'].get('crossfade_seconds',0),framing_filters=frames,video_pieces=pieces))
                with etapa('montar entradas', **metricas):
                    batch_inputs = inputs(clock_args)
                with etapa('ffmpeg (decode+filtros+encode)', codec=codec, hardware_decode=hardware_decode, **metricas):
                    return _execute([*batch_inputs, '-/filter_complex', str(graph), '-map', '[outv]', '-map', '[outa]',
                                     *_encoder(codec, snapshot['config'], snapshot['media']), '-c:a', 'aac', '-b:a', snapshot['config']['audio_bitrate'],
                                     '-t',f"{snapshot['timeline']['duration']:.9f}",'-movflags', '+faststart',
                                     '-video_track_timescale', str(timescale), str(partial)])
        # Seeking limits decoding to each batch's source range. Video is encoded once;
        # PCM audio is concatenated before a single AAC encode, avoiding per-batch priming.
        manifest = destination(output.parent / 'concat.txt', root, sources)
        total_lotes = len(ranges)
        lotes = []
        for index, (left, right) in enumerate(ranges):
            batch_graph = destination(output.parent / f'filtergraph-{index:04d}.txt', root, sources)
            chunk = destination(output.parent / f'part-{index:04d}.mov', root, sources)
            if chunk not in intermediates:
                intermediates.append(chunk)
            batch = keeps[left:right]
            duration = sum(k['source_end'] - k['source_start'] for k in batch)
            lotes.append((index, left, right, batch, batch_graph, chunk, duration))

        def rodar_lote(index, threads_parallel):
            _, left, right, batch, batch_graph, chunk, _ = lotes[index]
            token = _PARALLEL.set(threads_parallel)
            try:
                with etapa('lote', lote=index + 1, lotes=total_lotes, **metricas):
                    # Decode AAC from before the kept boundary. Seeking exactly onto it can
                    # discard a priming packet; STARTPTS would then hide lost leading audio.
                    offset = max(0, batch[0]['source_start'] - 1)
                    span = batch[-1]['source_end'] - offset
                    with etapa('montar grafo', **metricas):
                        storage.write_text(
                            batch_graph,
                            _graph(
                                batch, snapshot['config']['fade_seconds'], offset, origin, fps,
                                audio_index, snapshot['media'].get('tail_padding', 0),
                                snapshot['config'].get('crossfade_seconds', 0), frames[left:right],
                                pieces[left:right],
                            ),
                        )
                    seek_time = offset + (origin or 0)
                    seek = ['-ss', f'{seek_time:.9f}'] if seek_time else []
                    with etapa('montar entradas', **metricas):
                        batch_inputs = inputs(seek, span)
                    with etapa('ffmpeg (decode+filtros+encode)', codec=codec, hardware_decode=hardware_decode, **metricas):
                        return _execute([
                            *batch_inputs,
                            '-/filter_complex', str(batch_graph), '-map', '[outv]', '-map', '[outa]',
                            *_encoder(codec, snapshot['config'], snapshot['media']), '-c:a', 'pcm_s16le',
                            '-video_track_timescale', str(timescale), str(chunk),
                        ])
            finally:
                _PARALLEL.reset(token)

        parallel = _paralelo(snapshot.get('config'))
        if parallel == 1:
            for index in range(total_lotes):
                result = rodar_lote(index, 1)
                if result.returncode:
                    return result
        else:
            results = _executar_lotes_paralelo(total_lotes, rodar_lote, parallel)
            falhas = [(i, res) for i, res in enumerate(results) if res is not None and res.returncode]
            if falhas:
                if 'nvenc' in codec and all(_erro_sessao_nvenc(res) for _, res in falhas):
                    pendentes = [i for i, res in enumerate(results) if res is None or res.returncode]
                    _LOGGER.warning(
                        'Sessões NVENC esgotadas no export paralelo (N=%d); refazendo %d lote(s) em série.',
                        parallel, len(pendentes),
                    )
                    for index in pendentes:
                        result = rodar_lote(index, 1)
                        if result.returncode:
                            return result
                else:
                    return falhas[0][1]

        graphs = [batch_graph.name for _, _, _, _, batch_graph, _, _ in lotes]
        lines = ['ffconcat version 1.0']
        for _, _, _, _, _, chunk, duration in lotes:
            lines.extend([f"file '{chunk.name}'", f'duration {duration:.9f}'])
        storage.write_text(graph, '# Bounded graphs, executed in source order:\n' + '\n'.join(graphs))
        storage.write_text(manifest, '\n'.join(lines) + '\n')
        with etapa('encode final', **metricas):
            return _execute(['-f', 'concat', '-safe', '1', '-i', str(manifest), '-map', '0:v:0', '-map', '0:a:0',
                             '-c:v', 'copy', '-c:a', 'aac', '-b:a', snapshot['config']['audio_bitrate'],
                             '-movflags', '+faststart', '-video_track_timescale', str(timescale), str(partial)])

    codec = snapshot['config']['video_codec']
    # Punch-in crops in system memory; CUDA frames cannot be cropped there, so with zoom the decode
    # goes through NVDEC and the frames come back to the CPU ('download').
    zoomed = any_zoom
    hardware_decode=(snapshot['config'].get('hardware_decode',False) and codec=='h264_nvenc' and
                     snapshot['media'].get('video_codec') in ('h264','hevc','vp9'))
    if hardware_decode and zoomed:
        hardware_decode='download'
    result = execute(codec)
    if result.returncode and hardware_decode and _gpu_error(result):
        with etapa('aguardando_gpu', motivo='falha na decodificação pela GPU', **metricas):
            hardware_decode=False
            result=execute(codec)
    if result.returncode and codec == 'h264_nvenc' and _gpu_error(result):
        with etapa('aguardando_gpu', motivo='falha no encoder NVENC; caindo para libx264', **metricas):
            codec = 'libx264'
            result = execute(codec)
    if result.returncode:
        raise RuntimeError(result.stderr[-4000:] or f'FFmpeg interrompido (código {result.returncode}).')
    info = media.probe(partial)
    tolerance = max(.1, 2 / snapshot['media']['fps'])
    if abs(info['duration'] - snapshot['timeline']['duration']) > tolerance:
        raise RuntimeError("Duração exportada diverge da timeline. Arquivo parcial não publicado.")
    partial.replace(output)
    for path in intermediates:
        destination(path, root, sources).unlink(missing_ok=True)
    return dict(actual_codec=codec,hardware_decode=hardware_decode,punch_in_changes=sum(a != b for a, b in zip(scales, scales[1:])), media=info, render_batches=len(batch_ranges(keeps)),
                zoom_enfase=dict(habilitado=zoom_enfase, total=len(zoom_moments), momentos=zoom_moments))
