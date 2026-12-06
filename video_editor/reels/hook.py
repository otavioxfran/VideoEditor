"""Hook cards drawn as a transparent PNG on top of the first frames."""
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

VERDE = (198, 242, 78)
LARGURA, ALTURA = 1080, 1920


@lru_cache(maxsize=None)
def _font(tamanho, negrito=True):
    arquivos = ('segoeuib.ttf', 'arialbd.ttf') if negrito else ('segoeui.ttf', 'arial.ttf')
    pastas = [Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts',
              Path('/usr/share/fonts/truetype/dejavu')]
    for pasta in pastas:
        for arquivo in arquivos:
            caminho = pasta / arquivo
            if caminho.is_file():
                try:
                    return ImageFont.truetype(str(caminho), int(tamanho))
                except OSError:
                    continue
    return ImageFont.load_default(size=int(tamanho))


def _medida(desenho, texto, tamanho):
    return desenho.textlength(texto, font=_font(tamanho))


def _ajustar(desenho, texto, inicial, minimo, limite):
    tamanho = inicial
    while _medida(desenho, texto, tamanho) > limite and tamanho > minimo:
        tamanho -= 2
    return tamanho


def _marca(assinatura):
    texto = (assinatura or '').strip()
    if not texto:
        return ''
    return texto if texto.startswith('@') else '@' + texto


def write_hook(linha1, linha2, molde, destino, assinatura=None):
    """Draw the two hook lines (and the optional handle) for the chosen template."""
    imagem = Image.new('RGBA', (LARGURA, ALTURA), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    marca = _marca(assinatura)

    if molde == 'B':
        for texto, y, fundo, cor in (
            (linha1, 230, VERDE, (0, 0, 0)),
            (linha2, 330, (0, 0, 0), (255, 255, 255)),
        ):
            if not texto:
                continue
            tamanho = _ajustar(desenho, texto, 70, 36, 940)
            largura = _medida(desenho, texto, tamanho)
            desenho.rounded_rectangle(
                (540 - largura / 2 - 28, y - 52, 540 + largura / 2 + 28, y + 52),
                radius=18, fill=fundo,
            )
            desenho.text((540, y), texto, font=_font(tamanho), fill=cor, anchor='mm')
        if marca:
            desenho.text((540, 1800), marca, font=_font(40), fill=(255, 255, 255, 220),
                         anchor='mm', stroke_width=3, stroke_fill=(0, 0, 0))
    elif molde == 'C':
        desenho.rectangle((0, 0, LARGURA, 840), fill=(8, 8, 10, 255))
        desenho.rectangle((90, 760, 330, 772), fill=VERDE)
        if marca:
            desenho.text((90, 150), marca.lstrip('@').upper(), font=_font(40), fill=VERDE,
                         anchor='lm')
        y = 300
        for texto, cor in ((linha1, (255, 255, 255)), (linha2, VERDE)):
            if not texto:
                continue
            tamanho = _ajustar(desenho, texto, 96, 44, 900)
            desenho.text((90, y), texto, font=_font(tamanho), fill=cor, anchor='lm')
            y += tamanho + 60
        if marca:
            desenho.text((990, 1860), marca, font=_font(36), fill=(255, 255, 255, 200),
                         anchor='rm')
    else:
        for texto, y, cor in ((linha1, 120, (255, 255, 255)), (linha2, 215, VERDE)):
            if not texto:
                continue
            tamanho = _ajustar(desenho, texto, 84, 40, 1000)
            desenho.text((540, y), texto, font=_font(tamanho), fill=cor, anchor='mm',
                         stroke_width=6, stroke_fill=(0, 0, 0))
        if marca:
            desenho.text((540, 1850), marca, font=_font(40), fill=(255, 255, 255, 210),
                         anchor='mm', stroke_width=3, stroke_fill=(0, 0, 0))

    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    imagem.save(destino)
    return destino
