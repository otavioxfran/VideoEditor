"""Hook cards drawn as a transparent PNG on top of the reel (one style per template)."""
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .templates import molde

VERDE = (198, 242, 78)
AMARELO = (255, 212, 0)
VERMELHO = (230, 57, 70)
BRANCO = (255, 255, 255)
PRETO = (0, 0, 0)
LARGURA, ALTURA = 1080, 1920


@lru_cache(maxsize=None)
def _font(tamanho, negrito=True, serifa=False):
    if serifa:
        arquivos = ('georgiab.ttf', 'timesbd.ttf') if negrito else ('georgia.ttf', 'times.ttf')
    else:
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


def _medida(desenho, texto, tamanho, serifa=False):
    return desenho.textlength(texto, font=_font(tamanho, serifa=serifa))


def _ajustar(desenho, texto, inicial, minimo, limite, serifa=False):
    tamanho = inicial
    while _medida(desenho, texto, tamanho, serifa) > limite and tamanho > minimo:
        tamanho -= 2
    return tamanho


def _marca(assinatura):
    texto = (assinatura or '').strip()
    if not texto:
        return ''
    return texto if texto.startswith('@') else '@' + texto


def _rodape(desenho, marca, y=1850, cor=(255, 255, 255, 210)):
    if marca:
        desenho.text((540, y), marca, font=_font(40), fill=cor, anchor='mm',
                     stroke_width=3, stroke_fill=PRETO)


def _contorno(desenho, linha1, linha2, marca):
    for texto, y, cor in ((linha1, 120, BRANCO), (linha2, 215, VERDE)):
        if texto:
            tamanho = _ajustar(desenho, texto, 84, 40, 1000)
            desenho.text((540, y), texto, font=_font(tamanho), fill=cor, anchor='mm',
                         stroke_width=6, stroke_fill=PRETO)
    _rodape(desenho, marca)


def _caixas(desenho, linhas, inicial=70, limite=940, raio=18):
    for texto, y, fundo, cor in linhas:
        if not texto:
            continue
        tamanho = _ajustar(desenho, texto, inicial, 36, limite)
        largura = _medida(desenho, texto, tamanho)
        desenho.rounded_rectangle(
            (540 - largura / 2 - 28, y - 52, 540 + largura / 2 + 28, y + 52),
            radius=raio, fill=fundo,
        )
        desenho.text((540, y), texto, font=_font(tamanho), fill=cor, anchor='mm')


def _pilula(desenho, linha1, linha2, marca):
    _caixas(desenho, ((linha1, 230, VERDE, PRETO), (linha2, 330, PRETO, BRANCO)))
    _rodape(desenho, marca, y=1800)


def _caixa(desenho, linha1, linha2, marca):
    _caixas(desenho, ((linha1, 250, AMARELO, PRETO), (linha2, 360, AMARELO, PRETO)),
            inicial=74, raio=6)
    _rodape(desenho, marca, y=1800)


def _painel(desenho, linha1, linha2, marca):
    desenho.rectangle((0, 0, LARGURA, 840), fill=(8, 8, 10, 255))
    desenho.rectangle((90, 760, 330, 772), fill=VERDE)
    if marca:
        desenho.text((90, 150), marca.lstrip('@').upper(), font=_font(40), fill=VERDE,
                     anchor='lm')
    y = 300
    for texto, cor in ((linha1, BRANCO), (linha2, VERDE)):
        if texto:
            tamanho = _ajustar(desenho, texto, 96, 44, 900)
            desenho.text((90, y), texto, font=_font(tamanho), fill=cor, anchor='lm')
            y += tamanho + 60
    if marca:
        desenho.text((990, 1860), marca, font=_font(36), fill=(255, 255, 255, 200),
                     anchor='rm')


def _cinema(desenho, linha1, linha2, marca):
    y = 380
    for texto, cor in ((linha1, BRANCO), (linha2, VERDE)):
        if texto:
            tamanho = _ajustar(desenho, texto, 88, 40, 980)
            desenho.text((540, y), texto, font=_font(tamanho), fill=cor, anchor='mm',
                         stroke_width=4, stroke_fill=PRETO)
            y += tamanho + 24
    desenho.rectangle((440, 600, 640, 608), fill=VERDE)
    _rodape(desenho, marca, y=1700)


def _manchete(desenho, linha1, linha2, marca):
    y = 170
    for texto in (linha1, linha2):
        if texto:
            tamanho = _ajustar(desenho, texto, 92, 40, 960)
            desenho.text((540, y), texto, font=_font(tamanho), fill=PRETO, anchor='mm')
            y += tamanho + 20
    if marca:
        desenho.text((540, 1880), marca, font=_font(36), fill=PRETO, anchor='mm')


def _jornal(desenho, linha1, linha2, marca):
    if marca:
        desenho.text((60, 110), marca.lstrip('@').upper(), font=_font(34), fill=VERMELHO,
                     anchor='lm')
    desenho.rectangle((60, 150, 1020, 156), fill=PRETO)
    y = 260
    for texto, negrito in ((linha1, True), (linha2, False)):
        if texto:
            tamanho = _ajustar(desenho, texto, 92, 40, 960, serifa=True)
            desenho.text((60, y), texto, font=_font(tamanho, negrito, serifa=True), fill=PRETO,
                         anchor='lm')
            y += tamanho + 40
    desenho.rectangle((60, 640, 1020, 643), fill=PRETO)


def _faixa(desenho, linha1, linha2, marca):
    desenho.rectangle((0, 170, LARGURA, 400 if linha2 else 300), fill=VERMELHO)
    y = 235
    for texto in (linha1, linha2):
        if texto:
            tamanho = _ajustar(desenho, texto, 78, 36, 1000)
            desenho.text((540, y), texto, font=_font(tamanho), fill=BRANCO, anchor='mm')
            y += 100
    _rodape(desenho, marca)


def _canto(desenho, linha1, linha2, marca):
    y = 150
    for texto, tamanho_max in ((linha1, 56), (linha2, 44)):
        if texto:
            tamanho = _ajustar(desenho, texto, tamanho_max, 30, 900)
            desenho.text((70, y), texto, font=_font(tamanho), fill=BRANCO, anchor='lm',
                         stroke_width=3, stroke_fill=PRETO)
            y += tamanho + 20
    if marca:
        desenho.text((70, 1860), marca, font=_font(34), fill=(255, 255, 255, 200), anchor='lm',
                     stroke_width=2, stroke_fill=PRETO)


def _rodape_gancho(desenho, linha1, linha2, marca):
    y = 1170
    for texto, cor in ((linha1, VERDE), (linha2, BRANCO)):
        if texto:
            tamanho = _ajustar(desenho, texto, 80, 36, 980)
            desenho.text((540, y), texto, font=_font(tamanho), fill=cor, anchor='mm')
            y += tamanho + 18
    _rodape(desenho, marca, y=1860)


@lru_cache(maxsize=None)
def _bahn(tamanho):
    """Bahnschrift Bold (Windows' DIN-like font), the title font of moldes L, O and P."""
    caminho = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / 'bahnschrift.ttf'
    try:
        fonte = ImageFont.truetype(str(caminho), int(tamanho))
        fonte.set_variation_by_name('Bold')
        return fonte
    except (OSError, ValueError, AttributeError):
        return _font(tamanho)


def _rgb(cor):
    cor = cor.lstrip('#')
    return tuple(int(cor[i:i + 2], 16) for i in (0, 2, 4))


def _pedacos(texto):
    """'TREZOITÃO FAZ *PERGUNTA*' -> [('TREZOITÃO FAZ ', False), ('PERGUNTA', True)]."""
    partes = texto.split('*')
    return [(parte, indice % 2 == 1) for indice, parte in enumerate(partes) if parte]


def _marcar(linha1, linha2):
    """Without *markers* the longest word of the first line is the keyword."""
    if '*' in linha1 + linha2 or not linha1.strip():
        return linha1, linha2
    maior = max(linha1.split(), key=len)
    return linha1.replace(maior, f'*{maior}*', 1), linha2


def faixa_dupla(desenho, linha1, linha2, marca, m, invertido=False):
    """Title band between the face and the picture (moldes L, O, P and Q)."""
    fundo, cor_texto, cor_destaque, cor_filete = (_rgb(c) for c in m.faixa)
    topo, rosto = m.geometria(invertido)[1]
    desenho.rectangle((0, topo, LARGURA, rosto), fill=fundo)
    desenho.rectangle((0, topo, LARGURA, topo + 5), fill=cor_filete)
    linhas = [t for t in _marcar(linha1, linha2) if t]
    altura = rosto - topo
    passo = min(66, altura / max(1, len(linhas)) * 0.82)
    inicial = int(passo * 0.92)
    y = (topo + rosto) / 2 + 3 - passo * (len(linhas) - 1) / 2
    for linha in linhas:
        limpo = linha.replace('*', '')
        tamanho = inicial
        while desenho.textlength(limpo, font=_bahn(tamanho)) > 1000 and tamanho > 28:
            tamanho -= 2
        fonte = _bahn(tamanho)
        x = 540 - desenho.textlength(limpo, font=fonte) / 2
        for parte, destaque in _pedacos(linha):
            desenho.text((x, y), parte, font=fonte, anchor='lm',
                         fill=cor_destaque if destaque else cor_texto)
            x += desenho.textlength(parte, font=fonte)
        y += passo
    if m.fundo == 'split' and not invertido:
        _so_marca(desenho, linha1, linha2, marca)  # the media fills the bottom
    else:
        _rodape(desenho, marca, y=1870)


def _so_marca(desenho, linha1, linha2, marca):
    """Molde N: no title on screen, only the handle where podcasts put their logo."""
    if marca:
        desenho.text((1010, 140), marca, font=_font(38), fill=(255, 255, 255, 170),
                     anchor='rm', stroke_width=2, stroke_fill=(0, 0, 0, 170))


ESTILOS = {
    'contorno': _contorno, 'pilula': _pilula, 'caixa': _caixa, 'painel': _painel,
    'cinema': _cinema, 'manchete': _manchete, 'jornal': _jornal, 'faixa': _faixa,
    'canto': _canto, 'rodape': _rodape_gancho, 'marca': _so_marca,
}


def _capa(caminho, largura, altura):
    """The image scaled to cover largura x altura (centre crop)."""
    foto = Image.open(caminho).convert('RGBA')
    escala = max(largura / foto.width, altura / foto.height)
    foto = foto.resize((max(1, round(foto.width * escala)), max(1, round(foto.height * escala))),
                       Image.LANCZOS)
    x, y = (foto.width - largura) // 2, (foto.height - altura) // 2
    return foto.crop((x, y, x + largura, y + altura))


def write_hook(linha1, linha2, letra, destino, assinatura=None, foto=None, invertido=False):
    """Draw the two hook lines (and the optional handle) for the chosen template.

    `foto` (molde L only) covers the top area; without it the wide shot shows there.
    """
    imagem = Image.new('RGBA', (LARGURA, ALTURA), (0, 0, 0, 0))
    m = molde(letra)
    if foto and m.fundo in ('dupla', 'split'):
        y0, y1 = m.geometria(invertido)[2]
        imagem.paste(_capa(foto, LARGURA, y1 - y0), (0, y0))
    desenho = ImageDraw.Draw(imagem)
    if m.gancho == 'faixa_meio':
        faixa_dupla(desenho, linha1, linha2, _marca(assinatura), m, invertido)
    else:
        ESTILOS[m.gancho](desenho, linha1, linha2, _marca(assinatura))
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    imagem.save(destino)
    return destino
