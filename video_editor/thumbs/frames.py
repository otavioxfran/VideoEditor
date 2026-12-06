"""Leitura do vídeo em streaming (ffmpeg rawvideo), pontuação e folha de contato."""
import json
import math
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from video_editor import media

from .scoring import FaceScorer, choose
from .spec import DEFAULT_OUT, ThumbError

TILE = (320, 180)
COLUNAS = 6


def probe_video(path):
    """Dimensões, fps e duração do primeiro fluxo de vídeo (sem exigir áudio)."""
    video = Path(path)
    if not video.is_file():
        raise FileNotFoundError(f'vídeo não encontrado: {video}')
    comando = [
        media.binary('ffprobe'), '-v', 'error', '-select_streams', 'v:0',
        '-show_entries',
        'stream=width,height,avg_frame_rate,duration:stream_tags=rotate:'
        'stream_side_data=rotation:format=duration',
        '-of', 'json', str(video),
    ]
    resultado = subprocess.run(
        comando, capture_output=True, text=True, encoding='utf-8', errors='replace'
    )
    if resultado.returncode:
        raise ThumbError(
            f'não foi possível ler o vídeo {video}: '
            + (resultado.stderr or f'código {resultado.returncode}')[-2000:]
        )
    try:
        dados = json.loads(resultado.stdout)
        stream = next(item for item in dados.get('streams', [])
                      if item.get('codec_type', 'video') == 'video')
        largura, altura = int(stream['width']), int(stream['height'])
        taxa = stream.get('avg_frame_rate') or '30/1'
        fps = float(Fraction(taxa)) if '/' in str(taxa) else float(taxa)
        duracao = stream.get('duration') or dados.get('format', {}).get('duration')
        duracao = float(duracao) if duracao is not None else None
    except (StopIteration, KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        raise ThumbError(f'não foi possível interpretar o vídeo {video}: {exc}') from None

    rotacao = 0.0
    for item in stream.get('side_data_list') or []:
        if 'rotation' in item:
            rotacao = float(item['rotation'])
            break
    if not rotacao:
        try:
            rotacao = float((stream.get('tags') or {}).get('rotate', 0))
        except (TypeError, ValueError):
            rotacao = 0.0
    if int(round(abs(rotacao))) % 180 == 90:
        largura, altura = altura, largura
    if fps <= 0 or not math.isfinite(fps):
        raise ThumbError(f'fps inválido no vídeo {video}')
    return dict(width=largura, height=altura, fps=fps, duration=duracao)


def stream_command(video, fps=2.0, mirror=False):
    filtro = f'fps={float(fps):g}'
    if mirror:
        filtro += ',hflip'
    return [
        media.binary('ffmpeg'), '-nostdin', '-v', 'error',
        '-i', str(video), '-an', '-vf', filtro,
        '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-',
    ]


def iter_raw_frames(stream, width, height):
    """Lê quadros BGR contíguos de um stream rawvideo; para no fim do stream."""
    tamanho = int(width) * int(height) * 3
    if tamanho <= 0:
        raise ValueError('dimensões inválidas para o rawvideo')
    while True:
        dados = stream.read(tamanho)
        if not dados:
            return
        if len(dados) < tamanho:
            raise ThumbError(
                f'quadro incompleto no streaming: {len(dados)} de {tamanho} bytes'
            )
        yield np.frombuffer(dados, dtype=np.uint8).reshape(
            int(height), int(width), 3
        ).copy()


def score_video(video, fps=2.0, mirror=False, model_path=None):
    """Passa o vídeo uma vez, pontua os quadros com rosto e devolve as amostras."""
    info = probe_video(video)
    comando = stream_command(video, fps=fps, mirror=mirror)
    processo = subprocess.Popen(
        comando, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    scorer = FaceScorer(model_path=model_path)
    linhas = []
    erro = None
    try:
        for indice, quadro in enumerate(
            iter_raw_frames(processo.stdout, info['width'], info['height'])
        ):
            tempo = indice / float(fps)
            linha = scorer.measure(quadro, tempo)
            if linha:
                linhas.append(linha)
        codigo = processo.wait()
        if codigo:
            erro = (processo.stderr.read() or b'').decode('utf-8', 'replace')
    finally:
        if processo.poll() is None:
            processo.kill()
            processo.wait()
        for stream in (processo.stdout, processo.stderr):
            if stream is not None:
                stream.close()
    if codigo:
        raise ThumbError(
            'ffmpeg falhou ao ler o vídeo:\n' + (erro or f'código {codigo}')[-4000:]
        )
    return linhas, info


def extract_frame(video, t, mirror=False, info=None):
    """Extrai um quadro em resolução cheia e devolve uma imagem RGB do Pillow."""
    info = info or probe_video(video)
    filtro = 'hflip' if mirror else 'null'
    comando = [
        media.binary('ffmpeg'), '-nostdin', '-v', 'error',
        '-ss', f'{float(t):.3f}', '-i', str(video), '-an',
        '-frames:v', '1', '-vf', filtro,
        '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-',
    ]
    resultado = subprocess.run(comando, capture_output=True)
    tamanho = info['width'] * info['height'] * 3
    if resultado.returncode or len(resultado.stdout) < tamanho:
        raise ThumbError(
            f'ffmpeg não extraiu o quadro de {float(t):.2f}s: '
            + resultado.stderr.decode('utf-8', 'replace')[-2000:]
        )
    quadro = np.frombuffer(resultado.stdout[:tamanho], dtype=np.uint8).reshape(
        info['height'], info['width'], 3
    )
    return Image.fromarray(quadro[:, :, ::-1]).convert('RGB')


def _fonte_rotulo(tamanho=20):
    for caminho in ('C:/Windows/Fonts/segoeuib.ttf', 'C:/Windows/Fonts/arialbd.ttf'):
        try:
            return ImageFont.truetype(caminho, tamanho)
        except OSError:
            continue
    return ImageFont.load_default(size=tamanho)


def contact_sheet(imagens, rotulos, destino):
    """Folha de contato com os quadros/melhores, em colunas fixas."""
    imagens = list(imagens)
    if not imagens:
        raise ValueError('nenhuma imagem para montar a folha')
    largura, altura = TILE
    linhas = math.ceil(len(imagens) / COLUNAS)
    folha = Image.new('RGB', (largura * COLUNAS, altura * linhas), (10, 10, 13))
    fonte = _fonte_rotulo(20)
    for indice, imagem in enumerate(imagens):
        tile = imagem.convert('RGB').resize(TILE, Image.LANCZOS)
        desenho = ImageDraw.Draw(tile)
        rotulo = rotulos[indice] if indice < len(rotulos) else str(indice + 1)
        desenho.text((6, 8), rotulo, font=fonte, fill=(0, 0, 0),
                     stroke_width=3, stroke_fill=(0, 0, 0))
        desenho.text((6, 8), rotulo, font=fonte, fill=(198, 242, 78))
        x = (indice % COLUNAS) * largura
        y = (indice // COLUNAS) * altura
        folha.paste(tile, (x, y))
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    folha.save(destino, quality=88)
    return destino


def run_frames(video, out=None, fps=2.0, mirror=False, n=24):
    """Extrai, pontua, grava as melhores, a folha de contato e o notas.json."""
    video = Path(video).expanduser().resolve()
    if not video.is_file():
        raise FileNotFoundError(f'vídeo não encontrado: {video}')
    if not math.isfinite(float(fps)) or float(fps) <= 0:
        raise ValueError('--fps precisa ser um número maior que zero')
    if int(n) <= 0:
        raise ValueError('--n precisa ser maior que zero')
    destino = Path(out).expanduser().resolve() if out else DEFAULT_OUT / 'frames'
    destino.mkdir(parents=True, exist_ok=True)

    linhas, info = score_video(video, fps=fps, mirror=mirror)
    if not linhas:
        raise ThumbError(
            'nenhum rosto foi detectado no vídeo; tente outro trecho ou confira o arquivo'
        )
    melhores = choose(linhas, n=int(n))

    imagens, rotulos = [], []
    for indice, linha in enumerate(melhores, 1):
        imagem = extract_frame(video, linha['t'], mirror=mirror, info=info)
        nome = f'melhor-{indice:02d}.jpg'
        imagem.save(destino / nome, quality=95)
        linha['arquivo'] = nome
        imagens.append(imagem)
        rotulos.append(f'{indice}: {linha["t"]:.1f}s')
    folha = contact_sheet(imagens, rotulos, destino / 'folha.jpg')

    notas = dict(
        video=str(video),
        fps=float(fps),
        espelhar=bool(mirror),
        largura=info['width'],
        altura=info['height'],
        duracao=info['duration'],
        quadros_com_rosto=len(linhas),
        frames=linhas,
        melhores=melhores,
    )
    arquivo_notas = destino / 'notas.json'
    arquivo_notas.write_text(
        json.dumps(notas, ensure_ascii=False, indent=1), encoding='utf-8'
    )
    return dict(
        out=destino, total=len(linhas), melhores=melhores, folha=folha, notas=arquivo_notas
    )
