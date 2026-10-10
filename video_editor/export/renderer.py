"""Execute supplied keeps verbatim, with bounded filter fan-out on long edits."""
import subprocess
from video_editor import media, storage
from video_editor.safety import destination

DEFAULT_CONFIG = dict(video_codec='h264_nvenc', audio_codec='aac', audio_bitrate='192k',
                      fade_seconds=.015, hardware_decode=True,contract=4)

MAX_BATCH_KEEPS = 24


def _graph(keeps, fade_seconds, offset=0, origin=None, fps=None, audio_input=0,tail_padding=0):
    parts, inputs = [], []
    for i, keep in enumerate(keeps):
        start, end = keep['source_start'] - offset, keep['source_end'] - offset
        video_clock = audio_clock = ''
        if origin is not None:
            video_clock = f'fps={fps:.9f},'
            audio_clock = 'aresample=async=1:first_pts=0,'
        if tail_padding>.001:
            video_clock+=f'tpad=stop_mode=clone:stop_duration={tail_padding:.9f},'
        duration = end - start
        fade = min(fade_seconds, duration / 2)
        parts.append(f'[0:v:0]{video_clock}trim=start={start:.9f}:end={end:.9f},setpts=PTS-STARTPTS[v{i}]')
        parts.append(f'[{audio_input}:a:0]{audio_clock}atrim=start={start:.9f}:end={end:.9f},asetpts=PTS-STARTPTS,'
                     f'afade=t=in:d={fade:.9f},afade=t=out:st={duration-fade:.9f}:d={fade:.9f}[a{i}]')
        inputs.append(f'[v{i}][a{i}]')
    parts.append(''.join(inputs) + f'concat=n={len(keeps)}:v=1:a=1[outv][outa]')
    return ';\n'.join(parts)


def _execute(arguments):
    return subprocess.run([media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
                           '-filter_complex_threads', '2', *arguments],
                          capture_output=True, text=True, encoding='utf-8', errors='replace')


def _encoder(codec):
    return ['-c:v', codec, '-threads:v', '4', '-preset', 'p4' if codec == 'h264_nvenc' else 'fast']


def _gpu_error(result):
    return any(word in result.stderr.lower() for word in ('nvenc', 'cuda', 'nvidia', 'no capable devices',
        'hwaccel','hardware acceleration','decoder surfaces','impossible to convert'))


def render(snapshot, output, root):
    source = snapshot['source']['path']
    sources = [source, *snapshot.get('protected_sources', [])]
    output = destination(output, root, sources)
    keeps = snapshot['timeline']['keeps']
    if not keeps:
        raise ValueError("Todos os intervalos foram removidos.")
    graph = destination(output.parent / 'filtergraph.txt', root, sources)
    partial = destination(output.parent / 'video.partial.mp4', root, sources)
    intermediates = []
    origin = snapshot['media'].get('origin') if snapshot['media'].get('timing_contract') == 2 else None
    clock_args = ['-ss',f'{origin:.9f}'] if origin is not None and origin>0 else []
    fps = snapshot['media']['fps']
    audio=snapshot.get('audio_source')
    audio_index=1 if audio else 0

    hardware_decode=False

    def inputs(seek=(),span=None):
        duration_args=['-t',f'{span:.9f}'] if span is not None else []
        decode_args=['-hwaccel','cuda','-hwaccel_output_format','cuda'] if hardware_decode else []
        args=[*decode_args,*seek,*duration_args,*(['-an'] if audio else []),'-i',source]
        if audio:
            # PCM is already on the normalized source clock; no codec priming is lost.
            offset=float(seek[1])-(origin or 0) if seek else 0
            args.extend([*(['-ss',f'{offset:.9f}'] if offset>0 else []),*duration_args,'-i',audio['path']])
        return args

    def execute(codec):
        if len(keeps) <= MAX_BATCH_KEEPS:
            storage.write_text(graph, _graph(keeps, snapshot['config']['fade_seconds'], origin=origin, fps=fps,audio_input=audio_index,tail_padding=snapshot['media'].get('tail_padding',0)))
            return _execute([*inputs(clock_args), '-/filter_complex', str(graph), '-map', '[outv]', '-map', '[outa]',
                             *_encoder(codec), '-c:a', 'aac', '-b:a', snapshot['config']['audio_bitrate'],
                             '-t',f"{snapshot['timeline']['duration']:.9f}",'-movflags', '+faststart', str(partial)])
        # Seeking limits decoding to each batch's source range. Video is encoded once;
        # PCM audio is concatenated before a single AAC encode, avoiding per-batch priming.
        manifest = destination(output.parent / 'concat.txt', root, sources)
        lines = ['ffconcat version 1.0']
        graphs = []
        for index, left in enumerate(range(0, len(keeps), MAX_BATCH_KEEPS)):
            batch = keeps[left:left + MAX_BATCH_KEEPS]
            # Decode AAC from before the kept boundary. Seeking exactly onto it can
            # discard a priming packet; STARTPTS would then hide lost leading audio.
            offset = max(0, batch[0]['source_start'] - 1)
            span = batch[-1]['source_end'] - offset
            batch_graph = destination(output.parent / f'filtergraph-{index:04d}.txt', root, sources)
            chunk = destination(output.parent / f'part-{index:04d}.mkv', root, sources)
            if chunk not in intermediates:
                intermediates.append(chunk)
            storage.write_text(batch_graph, _graph(batch, snapshot['config']['fade_seconds'], offset, origin, fps,audio_index,snapshot['media'].get('tail_padding',0)))
            graphs.append(batch_graph.name)
            seek_time=offset+(origin or 0)
            seek = ['-ss', f'{seek_time:.9f}'] if seek_time else []
            batch_inputs=inputs(seek,span)
            result = _execute([*batch_inputs,
                               '-/filter_complex', str(batch_graph), '-map', '[outv]', '-map', '[outa]',
                               *_encoder(codec), '-c:a', 'pcm_s16le', str(chunk)])
            if result.returncode:
                return result
            duration = sum(k['source_end'] - k['source_start'] for k in batch)
            lines.extend([f"file '{chunk.name}'", f'duration {duration:.9f}'])
        storage.write_text(graph, '# Bounded graphs, executed in source order:\n' + '\n'.join(graphs))
        storage.write_text(manifest, '\n'.join(lines) + '\n')
        return _execute(['-f', 'concat', '-safe', '1', '-i', str(manifest), '-map', '0:v:0', '-map', '0:a:0',
                         '-c:v', 'copy', '-c:a', 'aac', '-b:a', snapshot['config']['audio_bitrate'],
                         '-movflags', '+faststart', str(partial)])

    codec = snapshot['config']['video_codec']
    hardware_decode=(snapshot['config'].get('hardware_decode',False) and codec=='h264_nvenc' and
                     snapshot['media'].get('video_codec') in ('h264','hevc','vp9'))
    result = execute(codec)
    if result.returncode and hardware_decode and _gpu_error(result):
        hardware_decode=False
        result=execute(codec)
    if result.returncode and codec == 'h264_nvenc' and _gpu_error(result):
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
    return dict(actual_codec=codec,hardware_decode=hardware_decode, media=info, render_batches=max(1, (len(keeps) + MAX_BATCH_KEEPS - 1) // MAX_BATCH_KEEPS))
