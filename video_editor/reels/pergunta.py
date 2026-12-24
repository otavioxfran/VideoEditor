"""Question card over the last seconds of a reel, to ask viewers to comment."""
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from video_editor import encoding, media

from .hook import ALTURA, AMARELO, BRANCO, LARGURA, _font, _medida
from .spec import ReelError

DURACAO = 3.0  # seconds the card stays on screen, ending with the reel
LIMITE = 900  # text width inside the card


def _quebrar(desenho, texto, tamanho):
    linhas, atual = [], ''
    for palavra in texto.split():
        tentativa = f'{atual} {palavra}'.strip()
        if atual and _medida(desenho, tentativa, tamanho) > LIMITE:
            linhas.append(atual)
            atual = palavra
        else:
            atual = tentativa
    if atual:
        linhas.append(atual)
    return linhas


def write_pergunta(texto, destino, invertido=False):
    """Transparent 1080x1920 PNG: a dark card with 'COMENTA' and the question.

    Drawn over the half without the face: the bottom half, or the top one when
    the face is at the bottom (`invertido`)."""
    texto = ' '.join(texto.split())
    if not texto:
        raise ReelError('a pergunta não pode ficar vazia')
    imagem = Image.new('RGBA', (LARGURA, ALTURA), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    tamanho = 72
    linhas = _quebrar(desenho, texto, tamanho)
    while len(linhas) > 3 and tamanho > 44:
        tamanho -= 4
        linhas = _quebrar(desenho, texto, tamanho)
    rotulo = 44
    altura = 40 + rotulo + 26 + len(linhas) * (tamanho + 14) + 30
    centro = 560 if invertido else 1440
    topo = int(centro - altura / 2)
    desenho.rounded_rectangle((60, topo, LARGURA - 60, topo + altura), radius=36,
                              fill=(0, 0, 0, 215), outline=AMARELO + (255,), width=5)
    y = topo + 40 + rotulo / 2
    desenho.text((LARGURA / 2, y), 'COMENTA AÍ', font=_font(rotulo), fill=AMARELO, anchor='mm')
    y += rotulo / 2 + 26 + tamanho / 2
    for linha in linhas:
        desenho.text((LARGURA / 2, y), linha, font=_font(tamanho), fill=BRANCO, anchor='mm')
        y += tamanho + 14
    destino = Path(destino)
    imagem.save(destino)
    return destino


def pergunta_filter(duracao, aparece=DURACAO):
    inicio = max(0.0, duracao - aparece)
    return (f'[1:v]format=rgba,fade=t=in:st={inicio:.3f}:d=0.25:alpha=1[card];'
            f"[0:v][card]overlay=0:0:enable='gte(t,{inicio:.3f})'[v]")


def apply_pergunta(video, card, destino, duracao):
    """Burn `card` into the last seconds of `video`; the audio is copied untouched."""
    comando = [
        media.binary('ffmpeg'), '-nostdin', '-v', 'error', '-y',
        '-i', str(video), '-loop', '1', '-t', f'{duracao:.3f}', '-i', str(card),
        '-filter_complex', pergunta_filter(duracao),
        '-map', '[v]', '-map', '0:a?', '-r', '30',
        *encoding.encoder_args('libx264', {}, dict(width=1080, height=1920, fps=30)),
        '-c:a', 'copy', '-movflags', '+faststart', str(destino),
    ]
    resultado = subprocess.run(comando, capture_output=True, text=True,
                               encoding='utf-8', errors='replace')
    if resultado.returncode or not Path(destino).is_file():
        raise ReelError('ffmpeg falhou ao pôr a pergunta no reel:\n'
                        + (resultado.stderr or '')[-2000:])
    return Path(destino)
