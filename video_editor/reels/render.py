"""Render one reel: windows, captions, hook, face following and FFmpeg."""
import json
import subprocess
import tempfile
from pathlib import Path

from video_editor import encoding, media
from video_editor.observabilidade import etapa

from . import empilhado, numeros
from .captions import build_ass
from .face import detect_centers, smooth_centers, write_sendcmd
from .hook import write_hook
from .pergunta import apply_pergunta, write_pergunta
from .spec import ReelError
from .templates import CENAS, build_filter, crop_tracks, molde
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


def corrigir_palavras(palavras, trocas):
    """Swap misheard caption words, keeping the punctuation around them."""
    if not trocas:
        return palavras
    mapa = {k.strip().lower(): v for k, v in trocas.items()}
    for palavra in palavras:
        texto = palavra['t']
        nucleo = texto.strip('.,!?;:')
        if nucleo.lower() in mapa:
            palavra['t'] = texto.replace(nucleo, mapa[nucleo.lower()], 1)
    return palavras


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


def _render_command(ffmpeg, seek, length, camera, hook, filtro, destino, codec, musica=None,
                    midia=None, abertura=None, duracao=None):
    trilha = ['-stream_loop', '-1', '-i', str(musica)] if musica else []
    trilha += ['-stream_loop', '-1', '-i', str(midia)] if midia else []
    if abertura:
        inicio, comprimento = abertura
        trilha += ['-ss', f'{inicio:.3f}', '-t', f'{comprimento:.3f}', '-i', str(camera)]
    # FFmpeg 8.0 pads the selected audio up to the length of the input: cap the output
    limite = ['-t', f'{duracao:.3f}'] if duracao else []
    return [
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-ss', f'{seek:.3f}', '-t', f'{length:.3f}',
        '-i', str(camera), '-i', str(hook), *trilha,
        '-filter_complex', filtro,
        '-map', '[v]', '-map', '[aud]', '-r', '30',
        *_encode_args(codec),
        '-c:a', 'aac', '-b:a', '192k', *limite, '-movflags', '+faststart',
        str(destino),
    ]


def _render_ffmpeg(ffmpeg, seek, length, camera, hook, filtro, destino, musica=None,
                   midia=None, abertura=None, duracao=None):
    codec = encoding.pick_encoder()
    comando = _render_command(ffmpeg, seek, length, camera, hook, filtro, destino, codec,
                              musica, midia, abertura, duracao)
    resultado = _run(comando)
    if resultado.returncode and codec != 'libx264':
        # A listed NVENC can still fail on a machine without the driver: fall back to x264.
        comando = _render_command(ffmpeg, seek, length, camera, hook, filtro, destino,
                                  'libx264', musica, midia, abertura, duracao)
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
    # FFmpeg's select keeps source order: out-of-order windows would play in one order
    # and be captioned in another
    if any(depois[0] < antes[0] for antes, depois in zip(pieces, pieces[1:])):
        raise ReelError(
            f'reel {reel.id}: as janelas precisam estar na ordem da gravação; '
            'para começar por um trecho de depois, use "abertura"'
        )
    corpo = pieces
    if reel.abertura:
        # the cold open plays whole, even across an edit cut: it is one short line
        pieces = [tuple(reel.abertura)] + pieces
    duracao = total_duration(pieces)
    if duracao <= 0.05:
        raise ReelError(f'reel {reel.id}: as janelas ficaram curtas demais')

    try:
        info = camera_info or media.probe(camera)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ReelError(f'reel {reel.id}: não foi possível ler a câmera {camera}: {exc}') from None
    palavras = corrigir_palavras(collect_words(transcript, pieces), reel.corrigir)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    destino = out_dir / f'{reel.id}.mp4'

    if reel.molde in CENAS:
        from .cenas import render_cenas
        return render_cenas(spec, reel, camera, info, pieces, corpo, palavras, gravacao,
                            out_dir, destino)

    with tempfile.TemporaryDirectory(prefix=f'.{reel.id}-', dir=out_dir) as pasta:
        temp = Path(pasta)
        hook = write_hook(reel.gancho[0], reel.gancho[1] if len(reel.gancho) > 1 else '',
                          reel.molde, temp / f'{reel.id}.png', assinatura=spec.assinatura,
                          foto=spec.imagem_de(reel), invertido=reel.rosto == 'baixo')
        leg = molde(reel.molde).legenda
        if leg is None:
            ass = build_ass([], temp / f'{reel.id}.ass')
        elif leg.estilo == 'empilhado':
            ass = empilhado.build_ass(palavras, temp / f'{reel.id}.ass', y=leg.y,
                                      tamanho=leg.tamanho)
        else:
            y = leg.y_baixo if reel.rosto == 'baixo' and leg.y_baixo else leg.y
            ass = build_ass(palavras, temp / f'{reel.id}.ass', y=y, verde=leg.destaque,
                            branco=leg.texto, tamanho=leg.tamanho,
                            max_palavras=leg.max_palavras, caixa=leg.caixa,
                            fonte=leg.fonte, escala=leg.escala, contorno=leg.contorno)
            if leg.estilo == 'numeros':
                numeros.append_numbers(palavras, ass)

        amostras = camera_samples(pieces, gravacao.offset)
        metricas = dict(job_id=job_dir.name, _diretorio=job_dir)
        with etapa('rosto', amostras=len(amostras), **metricas):
            detectados = detect_centers(camera, amostras)
            centros = smooth_centers(detectados, 0.0, duracao, info['width'] / 2.0)
            comandos = write_sendcmd(
                temp / f'{reel.id}.sendcmd',
                crop_tracks(reel.molde, centros, info['width'], info['height']),
            )

        seek = max(0.0, min(inicio for inicio, _ in corpo) - gravacao.offset - 1.0)
        comprimento = max(0.05, max(fim for _, fim in corpo) - gravacao.offset - seek + 0.5)
        abertura = None
        if reel.abertura:
            inicio, fim = reel.abertura
            abertura = (max(0.0, inicio - gravacao.offset), fim - inicio + 0.5)
        indice = next((i for i, item in enumerate(spec.reels) if item.id == reel.id), 0)
        musica = spec.musica_de(reel, indice)
        clipe = spec.video_de(reel)
        if molde(reel.molde).fundo == 'split' and not spec.midia_de(reel):
            raise ReelError(f'reel {reel.id}: o molde {reel.molde} precisa de "midia" '
                            '(imagem ou vídeo para a outra metade)')
        filtro = build_filter(
            reel.molde, pieces, comandos, duracao, info['width'], info['height'], ass,
            offset=gravacao.offset, seek=seek,
            musica_db=spec.musica_db if musica else None,
            invertido=reel.rosto == 'baixo',
            video_midia=(3 if musica else 2) if clipe else None,
            abertura=(2 + bool(musica) + bool(clipe)) if abertura else None,
            cy=reel.enquadre,
        )
        bruto = temp / f'{reel.id}-bruto.mp4' if reel.pergunta else destino
        with etapa('render', reel=reel.id, molde=reel.molde, **metricas):
            _render_ffmpeg(media.binary('ffmpeg'), seek, comprimento, camera, hook, filtro,
                           bruto, musica=musica, midia=clipe, abertura=abertura,
                           duracao=duracao)
        if reel.pergunta:
            card = write_pergunta(reel.pergunta, temp / f'{reel.id}-pergunta.png',
                                  invertido=reel.rosto == 'baixo')
            apply_pergunta(bruto, card, destino, duracao)

    return dict(
        id=reel.id,
        path=destino,
        duration=duracao,
        pieces=pieces,
        faces=len(detectados),
        musica=musica,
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
        trilha = f", música {resultado['musica'].name}" if resultado['musica'] else ''
        print(f"{reel.id} pronto ({resultado['duration']:.1f}s{trilha}) -> {resultado['path']}",
              flush=True)
        resultados.append(resultado)
    return out_dir, resultados
