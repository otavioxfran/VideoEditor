"""Render one reel: windows, captions, hook, face following and FFmpeg."""
import json
import subprocess
import tempfile
from pathlib import Path

from video_editor import encoding, media
from video_editor.observabilidade import etapa

from .captions import POSICOES, build_ass
from .face import detect_centers, smooth_centers, write_sendcmd
from .hook import write_hook
from .spec import ReelError
from .templates import build_filter, crop_tracks
from .timeline import collect_words, split_windows, total_duration

SAMPLE_STEP = 0.5


def camera_samples(pieces, offset=0.0, step=SAMPLE_STEP):
    """(output_time, camera_time) pairs at ~2 samples/s inside the kept pieces."""
    amostras = []
    acumulado = 0.0
    for inicio, fim in pieces:
        duracao = fim - inicio
        relativo = 0.0
        while relativo < duracao:
            amostras.append((acumulado + relativo, inicio + relativo - offset))
            relativo += step
        if duracao > 0.02:
            ultimo = duracao - 0.02
            if not amostras or amostras[-1][0] < acumulado + ultimo - 1e-6:
                amostras.append((acumulado + ultimo, inicio + ultimo - offset))
        acumulado += duracao
    return amostras


def _read_json(path, rotulo, reel_id):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise ReelError(f'reel {reel_id}: {rotulo} não encontrado em {path}') from None
    except (OSError, ValueError) as exc:
        raise ReelError(f'reel {reel_id}: não foi possível ler {path}: {exc}') from None


def _run(command):
    return subprocess.run(command, capture_output=True, text=True,
                          encoding='utf-8', errors='replace')


def _encode_args(codec):
    return encoding.encoder_args(codec, {}, dict(width=1080, height=1920, fps=30))


def _render_command(ffmpeg, seek, length, camera, hook, filtro, destino, codec):
    return [
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-ss', f'{seek:.3f}', '-t', f'{length:.3f}',
        '-i', str(camera), '-i', str(hook),
        '-filter_complex', filtro,
        '-map', '[v]', '-map', '[aud]', '-r', '30',
        *_encode_args(codec),
        '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart',
        str(destino),
    ]


def _render_ffmpeg(ffmpeg, seek, length, camera, hook, filtro, destino):
    codec = encoding.pick_encoder()
    comando = _render_command(ffmpeg, seek, length, camera, hook, filtro, destino, codec)
    resultado = _run(comando)
    if resultado.returncode and codec != 'libx264':
        # A listed NVENC can still fail on a machine without the driver: fall back to x264.
        comando = _render_command(ffmpeg, seek, length, camera, hook, filtro, destino,
                                  'libx264')
        resultado = _run(comando)
    if resultado.returncode:
        raise ReelError(
            'ffmpeg falhou ao renderizar o reel:\n'
            + (resultado.stderr or f'código {resultado.returncode}')[-4000:]
        )
    if not destino.is_file() or destino.stat().st_size == 0:
        raise ReelError(f'ffmpeg terminou sem gerar o arquivo {destino}')


def render_reel(spec, reel, out_dir, camera_info=None):
    """Render one reel into `out_dir` and return a small result dict."""
    gravacao = spec.gravacoes[reel.gravacao]
    camera = spec.camera_path(gravacao)
    if not camera.is_file():
        raise ReelError(f'reel {reel.id}: arquivo da câmera não encontrado: {camera}')

    job_dir = spec.job_dir(gravacao)
    if not job_dir.is_dir():
        raise ReelError(
            f'reel {reel.id}: job {gravacao.job!r} não encontrado em {spec.jobs_dir()}'
        )
    edit = _read_json(job_dir / 'edit.json', 'edit.json', reel.id)
    transcript = _read_json(job_dir / 'transcript.json', 'transcript.json', reel.id)

    try:
        pieces = split_windows(reel.janelas, edit.get('cuts') or [])
    except ReelError as exc:
        raise ReelError(f'reel {reel.id}: {exc}') from None
    duracao = total_duration(pieces)
    if duracao <= 0.05:
        raise ReelError(f'reel {reel.id}: as janelas ficaram curtas demais')

    try:
        info = camera_info or media.probe(camera)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ReelError(f'reel {reel.id}: não foi possível ler a câmera {camera}: {exc}') from None
    palavras = collect_words(transcript, pieces)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    destino = out_dir / f'{reel.id}.mp4'

    with tempfile.TemporaryDirectory(prefix=f'.{reel.id}-', dir=out_dir) as pasta:
        temp = Path(pasta)
        hook = write_hook(reel.gancho[0], reel.gancho[1] if len(reel.gancho) > 1 else '',
                          reel.molde, temp / f'{reel.id}.png', assinatura=spec.assinatura)
        ass = build_ass(palavras, temp / f'{reel.id}.ass', y=POSICOES[reel.molde])

        amostras = camera_samples(pieces, gravacao.offset)
        metricas = dict(job_id=job_dir.name, _diretorio=job_dir)
        with etapa('rosto', amostras=len(amostras), **metricas):
            detectados = detect_centers(camera, amostras)
            centros = smooth_centers(detectados, 0.0, duracao, info['width'] / 2.0)
            comandos = write_sendcmd(
                temp / f'{reel.id}.sendcmd',
                crop_tracks(reel.molde, centros, info['width'], info['height']),
            )

        seek = max(0.0, min(inicio for inicio, _ in pieces) - gravacao.offset - 1.0)
        comprimento = max(0.05, max(fim for _, fim in pieces) - gravacao.offset - seek + 0.5)
        filtro = build_filter(
            reel.molde, pieces, comandos, duracao, info['width'], info['height'], ass,
            offset=gravacao.offset, seek=seek,
        )
        with etapa('render', reel=reel.id, molde=reel.molde, **metricas):
            _render_ffmpeg(media.binary('ffmpeg'), seek, comprimento, camera, hook, filtro,
                           destino)

    return dict(
        id=reel.id,
        path=destino,
        duration=duracao,
        pieces=pieces,
        faces=len(detectados),
    )


def render_all(spec, reels, out_dir=None):
    from .spec import DEFAULT_OUT

    out_dir = Path(out_dir).expanduser().resolve() if out_dir else DEFAULT_OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    cache = {}
    resultados = []
    for reel in reels:
        camera = spec.camera_path(spec.gravacoes[reel.gravacao])
        if not camera.is_file():
            raise ReelError(f'reel {reel.id}: arquivo da câmera não encontrado: {camera}')
        if camera not in cache:
            try:
                cache[camera] = media.probe(camera)
            except (OSError, ValueError, RuntimeError) as exc:
                raise ReelError(
                    f'reel {reel.id}: não foi possível ler a câmera {camera}: {exc}'
                ) from None
        info = cache[camera]
        print(f'{reel.id}: renderizando gravação {reel.gravacao} (molde {reel.molde})...',
              flush=True)
        resultado = render_reel(spec, reel, out_dir, camera_info=info)
        if not resultado['faces']:
            print(f'{reel.id}: nenhum rosto detectado; usando o centro do quadro.',
                  flush=True)
        print(f"{reel.id} pronto ({resultado['duration']:.1f}s) -> {resultado['path']}",
              flush=True)
        resultados.append(resultado)
    return out_dir, resultados
