"""Execute supplied keeps verbatim, with bounded filter fan-out on long edits."""
import subprocess
from pathlib import Path
from video_editor import media, storage
from video_editor.analysis import framing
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


def filter_threads():
    """Threads for the filter graph (zoom scaling, trims): every core but one, at least 2."""
    import os
    return str(max(2, (os.cpu_count() or 4) - 1))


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


def _graph(keeps, fade_seconds, offset=0, origin=None, fps=None, audio_input=0,tail_padding=0,crossfade_seconds=0,framing_filters=None):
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
        if tail_padding>.001:
            video_clock+=f'tpad=stop_mode=clone:stop_duration={tail_padding:.9f},'
        before = halves[i - 1] if i else 0
        after = halves[i] if i < len(halves) else 0
        a_start, a_end = start - before, end + after
        duration = a_end - a_start
        fade = min(fade_seconds, (end - start) / 2)
        # Short fades remain only where nothing crossfades: batch edges and tiny removals.
        fades = (f',afade=t=in:d={fade:.9f}' if not before else '') + \
                (f',afade=t=out:st={duration-fade:.9f}:d={fade:.9f}' if not after else '')
        frame = f',{framing_filters[i]}' if framing_filters and framing_filters[i] else ''
        parts.append(f'[0:v:0]{video_clock}trim=start={start:.9f}:end={end:.9f},setpts=PTS-STARTPTS{frame}[v{i}]')
        parts.append(f'[{audio_input}:a:0]{audio_clock}atrim=start={a_start:.9f}:end={a_end:.9f},'
                     f'asetpts=PTS-STARTPTS{fades}[a{i}]')
        videos.append(f'[v{i}]')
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
               render_id=Path(output).parent.name, revision=snapshot.get('revision')):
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
    detected = None
    if punch_in and punch_in.get('enabled') and punch_in.get('scene_aware'):
        try:
            detected = framing.scenes(snapshot['source']['path'], snapshot['source'],
                                      snapshot['timeline'], Path(root) / framing.CACHE_PATH)
            detected = detected.get('scenes')
        except Exception:
            # A failed classification never blocks the export: it just disables the zoom.
            detected = None
    scales = framing.plan(snapshot['timeline'], snapshot.get('transcript') or dict(segments=[]),
                         punch_in, detected)
    anchors = framing.anchors(detected, len(keeps))
    any_zoom = any(scale > 1 for scale in scales)
    frames = [framing.video_filter(scale, snapshot['media'].get('width'),
                                   snapshot['media'].get('height'), anchor)
              or ('setsar=1' if any_zoom else '') for scale, anchor in zip(scales, anchors)]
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
                    storage.write_text(graph, _graph(keeps, snapshot['config']['fade_seconds'], origin=origin, fps=fps,audio_input=audio_index,tail_padding=snapshot['media'].get('tail_padding',0),crossfade_seconds=snapshot['config'].get('crossfade_seconds',0),framing_filters=frames))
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
        lines = ['ffconcat version 1.0']
        graphs = []
        for index, (left, right) in enumerate(ranges):
            with etapa('lote', lote=index + 1, lotes=len(ranges), **metricas):
                batch = keeps[left:right]
                # Decode AAC from before the kept boundary. Seeking exactly onto it can
                # discard a priming packet; STARTPTS would then hide lost leading audio.
                offset = max(0, batch[0]['source_start'] - 1)
                span = batch[-1]['source_end'] - offset
                batch_graph = destination(output.parent / f'filtergraph-{index:04d}.txt', root, sources)
                chunk = destination(output.parent / f'part-{index:04d}.mov', root, sources)
                if chunk not in intermediates:
                    intermediates.append(chunk)
                with etapa('montar grafo', **metricas):
                    storage.write_text(batch_graph, _graph(batch, snapshot['config']['fade_seconds'], offset, origin, fps,audio_index,snapshot['media'].get('tail_padding',0),snapshot['config'].get('crossfade_seconds',0),frames[left:right]))
                graphs.append(batch_graph.name)
                seek_time=offset+(origin or 0)
                seek = ['-ss', f'{seek_time:.9f}'] if seek_time else []
                with etapa('montar entradas', **metricas):
                    batch_inputs=inputs(seek,span)
                with etapa('ffmpeg (decode+filtros+encode)', codec=codec, hardware_decode=hardware_decode, **metricas):
                    result = _execute([*batch_inputs,
                                       '-/filter_complex', str(batch_graph), '-map', '[outv]', '-map', '[outa]',
                                       *_encoder(codec, snapshot['config'], snapshot['media']), '-c:a', 'pcm_s16le',
                                       '-video_track_timescale', str(timescale), str(chunk)])
                if result.returncode:
                    return result
                duration = sum(k['source_end'] - k['source_start'] for k in batch)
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
    zoomed = any(scale > 1 for scale in scales)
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
    return dict(actual_codec=codec,hardware_decode=hardware_decode,punch_in_changes=sum(a != b for a, b in zip(scales, scales[1:])), media=info, render_batches=len(batch_ranges(keeps)))
