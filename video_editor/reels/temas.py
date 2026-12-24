"""Temas visuais dos moldes R, S e T (RT9): legenda, destaque, etiqueta e tarja.

Tudo é desenhado em PIL com supersampling 2x e cache (`lru_cache`). As posições e os
tempos continuam sendo os do compositor (`cenas.py`); este módulo só troca o desenho.
"""
import math
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
SS = 2
FPS = 30
MARGEM = 24
TEMAS = ('oferta', 'manchete', 'nota', 'zoeira')

PASTA_FONTES = Path(__file__).resolve().parents[2] / 'assets' / 'fontes'
ARQUIVOS_FONTES = {
    'dela': 'DelaGothicOne-Regular.ttf',
    'archivo': 'ArchivoBlack-Regular.ttf',
    'anton': 'Anton-Regular.ttf',
    'lilita': 'LilitaOne-Regular.ttf',
    'courier': 'courbd.ttf',
}

# Paletas
OFERTA_AMARELO = '#FFE100'
OFERTA_VERMELHO = '#D40000'
OFERTA_PRETO = '#0B0B0B'
OFERTA_BARBANTE = '#8A6B3D'
MANCHETE_LARANJA = '#FF6A00'
MANCHETE_PRETO = '#0B0B0B'
NOTA_PAPEL = '#FAFAF5'
NOTA_TINTA = '#111111'
NOTA_VERDE = '#1B7F3B'
ZOEIRA_ROXO = '#6A1BFF'
ZOEIRA_AMARELO = '#FFC400'
ZOEIRA_ESCURO = '#1B1030'

CONFIG = {
    'oferta': {
        'legenda_fonte': 'archivo', 'legenda_tam': 94, 'legenda_upper': True,
        'legenda_ativa': OFERTA_PRETO, 'legenda_fundo': OFERTA_AMARELO,
        'legenda_raio': 0, 'legenda_pulo': 0,
    },
    'manchete': {
        'legenda_fonte': 'anton', 'legenda_tam': 80, 'legenda_upper': True,
        'legenda_ativa': '#000000', 'legenda_fundo': MANCHETE_LARANJA,
        'legenda_raio': 0, 'legenda_pulo': 0,
    },
    'nota': {
        'legenda_fonte': 'archivo', 'legenda_tam': 94, 'legenda_upper': True,
        'legenda_ativa': NOTA_TINTA, 'legenda_fundo': NOTA_PAPEL,
        'legenda_raio': 0, 'legenda_pulo': 0,
    },
    'zoeira': {
        'legenda_fonte': 'lilita', 'legenda_tam': 94, 'legenda_upper': False,
        'legenda_ativa': '#FFFFFF', 'legenda_fundo': ZOEIRA_ROXO,
        'legenda_raio': 14, 'legenda_pulo': 10,
    },
}

# Destaque: cinemática de entrada
QUEDA_OFERTA_PX = (-260.0, -130.0, 18.0, -7.0, 0.0)
ELASTICA_ZOEIRA = (0.0, 0.65, 1.15, 1.08, 0.95, 0.98, 1.0)
OFFSET_SOMBRA_OFERTA = (10.0, 14.0)


# --------------------------------------------------------------------------- helpers


def _limpar(texto):
    return ' '.join(str(texto or '').split())


def _upper(texto):
    return _limpar(texto).upper()


def _rgb(hex_cor):
    valor = str(hex_cor).lstrip('#')
    return (int(valor[0:2], 16), int(valor[2:4], 16), int(valor[4:6], 16))


def _rgba(hex_cor, alfa=255):
    return _rgb(hex_cor) + (int(alfa),)


# Courier New só existe no Windows; no Linux e no macOS vale uma monoespaçada do sistema.
FONTES_MONO = (
    Path('/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf'),
    Path('/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf'),
    Path('/System/Library/Fonts/Supplemental/Courier New Bold.ttf'),
)


def caminho_fonte(nome):
    """Caminho absoluto da fonte do tema; ausente = erro claro com o caminho."""
    if nome == 'courier':
        base = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
        caminho = base / ARQUIVOS_FONTES[nome]
        if not caminho.is_file():
            caminho = next((c for c in FONTES_MONO if c.is_file()), caminho)
    else:
        caminho = PASTA_FONTES / ARQUIVOS_FONTES[nome]
    if not caminho.is_file():
        from .spec import ReelError
        raise ReelError(f'fonte ausente para o tema: {caminho}')
    return caminho


@lru_cache(maxsize=512)
def _fonte_tema(nome, tamanho):
    return ImageFont.truetype(str(caminho_fonte(nome)), int(tamanho))


def _asset_final(imagem):
    largura = max(1, imagem.width // SS)
    altura = max(1, imagem.height // SS)
    pequena = imagem.resize((largura, altura), Image.LANCZOS)
    from .cenas import _asset_rgba
    return _asset_rgba(pequena)


def _dividir_em_duas(linha):
    palavras = [p for p in linha.split() if p]
    if len(palavras) < 2:
        return [linha]
    melhor, corte = None, 1
    for k in range(1, len(palavras)):
        a = ' '.join(palavras[:k])
        b = ' '.join(palavras[k:])
        dif = abs(len(a) - len(b))
        if melhor is None or dif < melhor:
            melhor, corte = dif, k
    return [' '.join(palavras[:corte]), ' '.join(palavras[corte:])]


def _partes_marcadas(texto):
    return [(parte, indice % 2 == 1)
            for indice, parte in enumerate(str(texto).split('*')) if parte]


def texto_legenda(tema, texto):
    base = _limpar(texto)
    return base.upper() if CONFIG[tema]['legenda_upper'] else base


def texto_etiqueta(tema, texto):
    base = _limpar(texto)
    return base if tema == 'zoeira' else base.upper()


def _executar_fonte(nome, tamanho, texto):
    fonte = _fonte_tema(nome, int(round(tamanho * SS)))
    return fonte, fonte.getbbox(texto, anchor='ls')


# --------------------------------------------------------------------------- legenda


@lru_cache(maxsize=2048)
def _layout_legenda_cached(tema, palavras):
    cfg = CONFIG[tema]
    base = int(cfg['legenda_tam'])
    tam = base
    limite = W * 0.88
    while True:
        fonte = _fonte_tema(cfg['legenda_fonte'], tam * SS)
        larguras = [float(fonte.getlength(p)) for p in palavras]
        pad_x = 0.09 * tam * SS
        espaco = 0.30 * tam * SS
        slots = [w + 2.0 * pad_x for w in larguras]
        conteudo = sum(slots) + espaco * max(0, len(palavras) - 1)
        extra_x = 4 * SS
        largura = int(math.ceil(conteudo)) + 2 * extra_x
        if largura / float(SS) <= limite or tam <= 12:
            break
        tam -= 2
    fonte = _fonte_tema(cfg['legenda_fonte'], tam * SS)
    stroke = 5 * SS
    bboxes = [fonte.getbbox(p, anchor='ls', stroke_width=stroke) for p in palavras]
    ymin = min(b[1] for b in bboxes)
    ymax = max(b[3] for b in bboxes)
    pad_y = 0.10 * tam * SS
    extra_y = 12 * SS
    altura = int(math.ceil((ymax - ymin) + 2.0 * pad_y + 2.0 * extra_y))
    xs = []
    acumulado = float(extra_x)
    for slot in slots:
        xs.append(acumulado)
        acumulado += slot + espaco
    baseline = altura / 2.0 - (ymin + ymax) / 2.0
    return dict(
        tam=tam, fonte_nome=cfg['legenda_fonte'], largura=largura, altura=altura,
        xs=tuple(xs), slots=tuple(slots), larguras=tuple(larguras), pad_x=pad_x,
        pad_y=pad_y, espaco=espaco, extra_x=extra_x, ymin=ymin, ymax=ymax,
        baseline=baseline,
    )


def _normalizar_palavras_legenda(tema, palavras):
    if isinstance(palavras, str):
        palavras = (palavras,)
    return tuple(texto_legenda(tema, p) for p in palavras) or ('',)


def metricas_legenda(tema, palavras):
    """Medidas públicas (1x) da linha de legenda do tema."""
    palavras_t = _normalizar_palavras_legenda(tema, palavras)
    dados = _layout_legenda_cached(tema, palavras_t)
    escalares = ('xs', 'slots', 'larguras', 'pad_x', 'pad_y', 'espaco',
                 'extra_x', 'ymin', 'ymax', 'baseline')
    medidas = {}
    for chave, valor in dados.items():
        if chave in escalares:
            if isinstance(valor, tuple):
                medidas[chave] = tuple(v / float(SS) for v in valor)
            else:
                medidas[chave] = float(valor) / float(SS)
        elif chave in ('largura', 'altura'):
            medidas[chave] = valor / float(SS)
        else:
            medidas[chave] = valor
    return medidas


@lru_cache(maxsize=2048)
def _asset_legenda_cached(tema, palavras, destaque, passo):
    cfg = CONFIG[tema]
    dados = _layout_legenda_cached(tema, palavras)
    largura = max(1, int(dados['largura']))
    altura = max(1, int(dados['altura']))
    imagem = Image.new('RGBA', (largura, altura), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    fonte = _fonte_tema(dados['fonte_nome'], dados['tam'] * SS)
    cor_fundo = _rgba(cfg['legenda_fundo'])
    cor_ativa = _rgba(cfg['legenda_ativa'])
    raio_base = float(cfg['legenda_raio']) * SS
    passo = max(0, min(2, int(passo)))
    for indice, palavra in enumerate(palavras):
        slot_x = dados['xs'][indice]
        slot_w = dados['slots'][indice]
        centro = slot_x + slot_w / 2.0
        if indice == destaque:
            fracao = (passo + 1) / 3.0
            larg_box = max(1.0, slot_w * fracao)
            topo = dados['baseline'] + dados['ymin'] - dados['pad_y']
            base = dados['baseline'] + dados['ymax'] + dados['pad_y']
            if cfg['legenda_pulo'] and passo == 0:
                pulo = float(cfg['legenda_pulo']) * SS
                topo -= pulo
                base -= pulo
            if raio_base > 0:
                raio = min(raio_base, larg_box / 2.0, (base - topo) / 2.0)
                desenho.rounded_rectangle(
                    (slot_x, topo, slot_x + larg_box, base),
                    radius=raio, fill=cor_fundo)
            else:
                desenho.rectangle((slot_x, topo, slot_x + larg_box, base),
                                  fill=cor_fundo)
            desenho.text((centro, dados['baseline']), palavra, font=fonte,
                         fill=cor_ativa, anchor='ms')
            corte = int(round(slot_x + larg_box)) + 1
            fim = min(largura, int(math.ceil(slot_x + slot_w)) + 1)
            if passo < 2 and corte < fim:
                # what the marker has not reached yet still reads as white + outline
                resto = Image.new('RGBA', (largura, altura), (0, 0, 0, 0))
                ImageDraw.Draw(resto).text(
                    (centro, dados['baseline']), palavra, font=fonte,
                    fill=(255, 255, 255, 255), anchor='ms',
                    stroke_width=5 * SS, stroke_fill=(0, 0, 0, 255))
                faixa = (corte, 0, fim, altura)
                imagem.paste(resto.crop(faixa), faixa)
        else:
            desenho.text((centro, dados['baseline']), palavra, font=fonte,
                         fill=(255, 255, 255, 255), anchor='ms',
                         stroke_width=5 * SS, stroke_fill=(0, 0, 0, 255))
    return _asset_final(imagem)


def asset_legenda(tema, palavras, destaque=-1, passo=2):
    """Asset da linha de legenda (palavras já no caso do tema)."""
    if tema not in CONFIG:
        raise ValueError(f'tema inválido: {tema!r}')
    palavras_t = _normalizar_palavras_legenda(tema, palavras)
    destaque_i = -1 if destaque is None else int(destaque)
    return _asset_legenda_cached(tema, palavras_t, destaque_i, int(passo))


@lru_cache(maxsize=16)
def _altura_colisao_cached(tema):
    dados = _layout_legenda_cached(
        tema, _normalizar_palavras_legenda(tema, ('ÃÉÔÇgjpqy',)))
    return int(math.ceil(dados['altura'] / float(SS)))


def altura_linha_legenda(tema):
    """Altura conservadora (1x) da caixa da legenda para a regra de colisão do T."""
    return _altura_colisao_cached(tema)


def altura_maiuscula_legenda(tema):
    """Altura das maiúsculas (H) no tamanho-base da legenda, em px a 1x."""
    cfg = CONFIG[tema]
    fonte = _fonte_tema(cfg['legenda_fonte'], int(cfg['legenda_tam']) * SS)
    b = fonte.getbbox('H', anchor='ls')
    return (b[3] - b[1]) / float(SS)


# --------------------------------------------------------------------------- destaque


def _asset_destaque_oferta(texto, sub):
    # a placa fica em até 84% da largura; a folga extra deixa rotação +3° e sombra
    # (10,14) dentro dos mesmos 84% no asset final
    max_plate = W * 0.84 - 36.0
    tam = 210
    while tam > 24:
        fonte = _fonte_tema('dela', tam * SS)
        b = fonte.getbbox(texto, anchor='ls')
        tw = (b[2] - b[0]) / float(SS)
        if tw + 2 * 42 <= max_plate:
            break
        tam -= 2
    fonte = _fonte_tema('dela', tam * SS)
    b = fonte.getbbox(texto, anchor='ls')
    pad_x, pad_y = 42 * SS, 26 * SS
    tw, th = b[2] - b[0], b[3] - b[1]
    plate_w = int(math.ceil(tw + 2 * pad_x))
    plate_h = int(math.ceil(th + 2 * pad_y))

    band_w = 0
    band_h = 0
    sub_metrics = None
    if sub:
        tam_sub = 62
        while tam_sub > 20:
            fs = _fonte_tema('archivo', tam_sub * SS)
            sb = fs.getbbox(sub, anchor='ls')
            sw = sb[2] - sb[0]
            if sw + 2 * 24 * SS <= max_plate * SS:
                break
            tam_sub -= 2
        fs = _fonte_tema('archivo', tam_sub * SS)
        sb = fs.getbbox(sub, anchor='ls')
        sw, sh = sb[2] - sb[0], sb[3] - sb[1]
        band_w = max(plate_w, int(math.ceil(sw + 2 * 24 * SS)))
        band_h = int(math.ceil(sh + 2 * 16 * SS))
        sub_metrics = (fs, sb)
    total_w = max(plate_w, band_w)
    total_h = plate_h + band_h
    base = Image.new('RGBA', (max(1, total_w), max(1, total_h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    if sub:
        x_band = (total_w - band_w) // 2
        d.rounded_rectangle(
            (x_band, plate_h - 18 * SS, x_band + band_w - 1, total_h - 1),
            radius=18 * SS, fill=_rgba(OFERTA_VERMELHO))
    x_plate = (total_w - plate_w) // 2
    d.rounded_rectangle(
        (x_plate, 0, x_plate + plate_w - 1, plate_h - 1),
        radius=18 * SS, fill=_rgba(OFERTA_AMARELO), outline=_rgba(OFERTA_VERMELHO),
        width=12 * SS)
    x_origin = x_plate + plate_w / 2.0 - (b[0] + b[2]) / 2.0
    baseline = plate_h / 2.0 - (b[1] + b[3]) / 2.0
    d.text((x_origin, baseline), texto, font=fonte, fill=_rgba(OFERTA_VERMELHO),
           anchor='ls')
    if sub:
        fs, sb = sub_metrics
        sb = fs.getbbox(sub, anchor='ls')
        x_sub = total_w / 2.0 - (sb[0] + sb[2]) / 2.0
        y_sub = plate_h + band_h / 2.0 - (sb[1] + sb[3]) / 2.0
        d.text((x_sub, y_sub), sub, font=fs, fill=(255, 255, 255, 255), anchor='ls')
    rotada = base.rotate(3.0, resample=Image.BICUBIC, expand=True)
    alpha = rotada.getchannel('A')
    sh_x = int(round(OFFSET_SOMBRA_OFERTA[0] * SS))
    sh_y = int(round(OFFSET_SOMBRA_OFERTA[1] * SS))
    margem = 2 * SS
    canvas = Image.new('RGBA', (rotada.width + sh_x + 2 * margem,
                                rotada.height + sh_y + 2 * margem), (0, 0, 0, 0))
    sombra_alpha = Image.new('L', canvas.size, 0)
    sombra_alpha.paste(alpha.point(lambda p: int(round(p * 0.30))),
                       (margem + sh_x, margem + sh_y))
    sombra = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    sombra.putalpha(sombra_alpha)
    canvas.alpha_composite(sombra)
    canvas.alpha_composite(rotada, (margem, margem))
    return _asset_final(canvas)


def _manchete_metrics(texto, sub):
    max_w = W * 0.84
    pad_x, pad_y = 36.0, 22.0
    tam = 232
    while tam > 24:
        fonte = _fonte_tema('anton', tam * SS)
        b = fonte.getbbox(texto, anchor='ls')
        tw = (b[2] - b[0]) / float(SS)
        if tw + 2 * pad_x <= max_w:
            break
        tam -= 2
    fonte = _fonte_tema('anton', tam * SS)
    b = fonte.getbbox(texto, anchor='ls')
    tw, th = b[2] - b[0], b[3] - b[1]
    plate_w = int(math.ceil(tw + 2 * pad_x * SS))
    plate_h = int(math.ceil(th + 2 * pad_y * SS))
    dados = dict(fonte=fonte, b=b, plate_w=plate_w, plate_h=plate_h,
                 sub=None, sub_w=0, sub_h=0, overlap=12 * SS,
                 total_w=plate_w, total_h=plate_h)
    if sub:
        tam_s = 56
        while tam_s > 18:
            fs = _fonte_tema('anton', tam_s * SS)
            sb = fs.getbbox(sub, anchor='ls')
            sw = sb[2] - sb[0]
            if sw + 2 * 24 * SS <= plate_w:
                break
            tam_s -= 2
        fs = _fonte_tema('anton', tam_s * SS)
        sb = fs.getbbox(sub, anchor='ls')
        sw, sh = sb[2] - sb[0], sb[3] - sb[1]
        sub_w = int(math.ceil(sw + 2 * 24 * SS))
        sub_h = int(math.ceil(sh + 2 * 14 * SS))
        overlap = 12 * SS
        dados.update(sub=(fs, sb, sub_w, sub_h), sub_w=sub_w, sub_h=sub_h,
                     overlap=overlap, total_w=max(plate_w, sub_w),
                     total_h=plate_h + sub_h - overlap)
    return dados


@lru_cache(maxsize=256)
def _manchete_frame_cached(texto, sub, quadro):
    quadro = max(0, min(4, int(quadro)))
    dados = _manchete_metrics(texto, sub)
    total_w, total_h = max(1, dados['total_w']), max(1, dados['total_h'])
    plate_w, plate_h = dados['plate_w'], dados['plate_h']
    p = min(1.0, (quadro + 1) / 5.0)
    rise = (1.0 - p) * plate_h * 0.55
    canvas = Image.new('RGBA', (total_w, total_h), (0, 0, 0, 0))
    bloco = Image.new('RGBA', (plate_w, plate_h), (0, 0, 0, 0))
    db = ImageDraw.Draw(bloco)
    db.rectangle((0, 0, plate_w - 1, plate_h - 1), fill=_rgba(MANCHETE_PRETO))
    fonte, b = dados['fonte'], dados['b']
    x_origin = plate_w / 2.0 - (b[0] + b[2]) / 2.0
    baseline = plate_h / 2.0 - (b[1] + b[3]) / 2.0 + rise
    db.text((x_origin, baseline), texto, font=fonte, fill=_rgba(MANCHETE_LARANJA),
            anchor='ls')
    canvas.alpha_composite(bloco, (0, 0))
    if dados['sub']:
        fs, sb, sub_w, sub_h = dados['sub']
        overlap = dados['overlap']
        x_sub = (total_w - sub_w) // 2
        y_sub = plate_h - overlap
        dc = ImageDraw.Draw(canvas)
        dc.rectangle((x_sub, y_sub, x_sub + sub_w - 1, y_sub + sub_h - 1),
                     fill=(255, 255, 255, 255))
        sb = fs.getbbox(sub, anchor='ls')
        x_txt = x_sub + sub_w / 2.0 - (sb[0] + sb[2]) / 2.0
        y_txt = y_sub + sub_h / 2.0 - (sb[1] + sb[3]) / 2.0
        dc.text((x_txt, y_txt), sub, font=fs, fill=_rgba(MANCHETE_PRETO),
                anchor='ls')
    if p < 0.999:
        cut = int(round(total_w * p))
        alpha = canvas.getchannel('A')
        ImageDraw.Draw(alpha).rectangle((cut, 0, total_w, total_h), fill=0)
        canvas.putalpha(alpha)
    return _asset_final(canvas)


def _desenhar_serrilhado(draw, x0, y0, largura, altura_ret, profundidade, cor,
                         dentes_baixo=True, dentes_cima=False):
    """Papel com bordas serrilhadas (dentes triangulares de `profundidade`).

    `largura`/`altura_ret` são a extensão total em pixels a partir de (x0, y0);
    os dentes de cima e/ou de baixo ocupam `profundidade` dentro dessa extensão.
    """
    x1 = x0 + largura
    y1 = y0 + altura_ret
    topo_base = y0 + (profundidade if dentes_cima else 0)
    base = y1 - (profundidade if dentes_baixo else 0)
    periodo = max(8, int(round(profundidade * 2)))
    n = max(1, int(round(largura / float(periodo))))
    periodo = largura / float(n)
    pontos = []
    if dentes_cima:
        for i in range(n):
            px = x0 + i * periodo
            pontos.append((px, topo_base))
            pontos.append((px + periodo / 2.0, y0))
        pontos.append((x1, topo_base))
    else:
        pontos.append((x0, y0))
        pontos.append((x1, y0))
    pontos.append((x1, base))
    if dentes_baixo:
        for i in range(n - 1, -1, -1):
            px = x0 + i * periodo
            pontos.append((px + periodo / 2.0, y1))
            pontos.append((px, base))
    else:
        pontos.append((x0, base))
    pontos.append((x0, topo_base))
    draw.polygon(pontos, fill=cor)


def _destaque_nota_ss(texto, sub):
    max_paper = W * 0.84
    inner_max = max_paper - 2 * 42
    tam = 150
    while tam > 20:
        fonte = _fonte_tema('courier', tam * SS)
        b = fonte.getbbox(texto, anchor='ls')
        tw = (b[2] - b[0]) / float(SS)
        if tw <= inner_max:
            break
        tam -= 2
    fonte = _fonte_tema('courier', tam * SS)
    b = fonte.getbbox(texto, anchor='ls')
    tw, th = b[2] - b[0], b[3] - b[1]

    sub_metrics = None
    sub_w = 0
    if sub:
        tam_s = 46
        while tam_s > 16:
            fs = _fonte_tema('courier', tam_s * SS)
            sb = fs.getbbox(sub, anchor='ls')
            if (sb[2] - sb[0]) / float(SS) <= inner_max:
                break
            tam_s -= 2
        fs = _fonte_tema('courier', tam_s * SS)
        sb = fs.getbbox(sub, anchor='ls')
        sub_metrics = (fs, sb)
        sub_w = sb[2] - sb[0]
    sub_h = sub_metrics[1][3] - sub_metrics[1][1] if sub_metrics else 0

    pad_x = 42 * SS
    dentes = 16 * SS
    barcode_h = 54 * SS
    paper_w = int(math.ceil(max(tw, sub_w, 300 * SS) + 2 * pad_x))
    paper_w = min(paper_w, int(math.ceil(max_paper * SS)))
    y = dentes + 22 * SS
    y_main = y
    y += th + 16 * SS
    y_dash1 = y
    if sub:
        y += 16 * SS
        y_sub = y
        y += sub_h
        y_dash2 = y + 12 * SS
        y = y_dash2 + 16 * SS
    else:
        y_dash2 = None
        y_sub = None
        y += 8 * SS
    y_barcode = y
    y += barcode_h + 22 * SS
    paper_h = int(math.ceil(y + dentes))

    paper = Image.new('RGBA', (paper_w, paper_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(paper)
    # borda de cima e de baixo serrilhadas (dentes 16 px)
    _desenhar_serrilhado(d, 0, 0, paper_w - 1, paper_h - 1, dentes,
                          _rgba(NOTA_PAPEL), dentes_baixo=True, dentes_cima=True)
    # texto principal centralizado
    x_origin = paper_w / 2.0 - (b[0] + b[2]) / 2.0
    baseline = y_main - b[1]
    d.text((x_origin, baseline), texto, font=fonte, fill=_rgba(NOTA_TINTA),
           anchor='ls')
    # linha tracejada
    def tracejado(yy):
        xx = pad_x
        fim = paper_w - pad_x
        while xx < fim:
            d.line((xx, yy, min(xx + 8 * SS, fim), yy), fill=_rgba(NOTA_TINTA),
                   width=3 * SS)
            xx += 14 * SS
    tracejado(y_dash1)
    if sub_metrics:
        fs, sb = sub_metrics
        d.text((pad_x - sb[0], y_sub - sb[1]), sub, font=fs,
               fill=_rgba(NOTA_TINTA), anchor='ls')
        tracejado(y_dash2)
    # código de barras fino determinístico
    largura_barcode = min(paper_w - 2 * pad_x, 360 * SS)
    x_bar = (paper_w - largura_barcode) // 2
    fim_bar = x_bar + largura_barcode
    semente = sum(ord(c) for c in texto) * 131 + (sum(ord(c) for c in (sub or '')) * 17)
    xx = x_bar
    indice = 0
    while xx < fim_bar:
        bit = ((semente >> (indice % 17)) ^ (indice * 7)) & 1
        larg_barra = (2 + (bit * 2)) * SS
        if indice % 2 == 0:
            d.rectangle((xx, y_barcode, min(xx + larg_barra - 1, fim_bar - 1),
                         y_barcode + barcode_h), fill=_rgba(NOTA_TINTA))
        xx += larg_barra + (1 + bit) * SS
        indice += 1

    # sombra suave
    margem = 26 * SS
    canvas_w = paper_w + 2 * margem
    canvas_h = paper_h + 2 * margem + 10 * SS
    canvas = Image.new('RGBA', (canvas_w, canvas_h), (0, 0, 0, 0))
    sombra_alpha = Image.new('L', (canvas_w, canvas_h), 0)
    sombra_alpha.paste(paper.getchannel('A').point(lambda p: int(p * 0.35)),
                       (margem, margem + 8 * SS))
    sombra_alpha = sombra_alpha.filter(ImageFilter.GaussianBlur(8 * SS))
    sombra = Image.new('RGBA', (canvas_w, canvas_h), (0, 0, 0, 0))
    sombra.putalpha(sombra_alpha)
    canvas.alpha_composite(sombra)
    canvas.alpha_composite(paper, (margem, margem))
    rotado = canvas.rotate(-2.0, resample=Image.BICUBIC, expand=True)
    return rotado


@lru_cache(maxsize=128)
def _destaque_nota_estatico_ss(texto, sub):
    return _destaque_nota_ss(texto, sub)


def _asset_destaque_nota(texto, sub):
    return _asset_final(_destaque_nota_estatico_ss(texto, sub))


@lru_cache(maxsize=256)
def _nota_frame_cached(texto, sub, quadro):
    quadro = max(0, min(7, int(quadro)))
    bgr, alpha = _asset_destaque_nota(texto, sub)
    if quadro >= 7:
        return bgr, alpha
    fracao = (quadro + 1) / 8.0
    corte = int(round(bgr.shape[0] * fracao))
    nova_alpha = alpha.copy()
    nova_alpha[max(0, min(nova_alpha.shape[0], corte)):] = 0.0
    return bgr, nova_alpha


def _asset_destaque_zoeira(texto, sub):
    max_w = W * 0.84
    stroke_branco = 24 * SS
    stroke_escuro = 14 * SS
    tam = 196
    while tam > 24:
        fonte = _fonte_tema('lilita', tam * SS)
        b = fonte.getbbox(texto, anchor='ls', stroke_width=stroke_branco)
        if (b[2] - b[0]) / float(SS) <= max_w:
            break
        tam -= 2
    fonte = _fonte_tema('lilita', tam * SS)
    b = fonte.getbbox(texto, anchor='ls', stroke_width=stroke_branco)
    tw, th = b[2] - b[0], b[3] - b[1]

    sub_metrics = None
    pill_w = pill_h = 0
    if sub:
        tam_s = 56
        while tam_s > 18:
            fs = _fonte_tema('lilita', tam_s * SS)
            sb = fs.getbbox(sub, anchor='ls')
            if (sb[2] - sb[0]) / float(SS) + 2 * 40 <= max_w:
                break
            tam_s -= 2
        fs = _fonte_tema('lilita', tam_s * SS)
        sb = fs.getbbox(sub, anchor='ls')
        sw, sh = sb[2] - sb[0], sb[3] - sb[1]
        pill_w = int(math.ceil(sw + 2 * 40 * SS))
        pill_h = int(math.ceil(sh + 2 * 16 * SS))
        sub_metrics = (fs, sb)
    gap = 10 * SS if sub else 0
    total_w = int(math.ceil(max(tw, pill_w))) + 8 * SS
    total_h = int(math.ceil(th + gap + pill_h)) + 8 * SS
    canvas = Image.new('RGBA', (max(1, total_w), max(1, total_h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)
    # texto amarelo: contorno branco externo 10 px + contorno escuro 14 px
    cx = total_w / 2.0 - (b[0] + b[2]) / 2.0
    baseline = 4 * SS - b[1]
    d.text((cx, baseline), texto, font=fonte, fill=(255, 255, 255, 255),
           stroke_width=stroke_branco, stroke_fill=(255, 255, 255, 255),
           anchor='ls')
    d.text((cx, baseline), texto, font=fonte, fill=_rgba(ZOEIRA_ESCURO),
           stroke_width=stroke_escuro, stroke_fill=_rgba(ZOEIRA_ESCURO),
           anchor='ls')
    d.text((cx, baseline), texto, font=fonte, fill=_rgba(ZOEIRA_AMARELO),
           anchor='ls')
    if sub_metrics:
        fs, sb = sub_metrics
        x_pill = (total_w - pill_w) // 2
        y_pill = 4 * SS + th + gap
        d.rounded_rectangle((x_pill, y_pill, x_pill + pill_w - 1,
                             y_pill + pill_h - 1), radius=pill_h / 2.0,
                            fill=_rgba(ZOEIRA_ROXO))
        sb = fs.getbbox(sub, anchor='ls')
        x_txt = x_pill + pill_w / 2.0 - (sb[0] + sb[2]) / 2.0
        y_txt = y_pill + pill_h / 2.0 - (sb[1] + sb[3]) / 2.0
        d.text((x_txt, y_txt), sub, font=fs, fill=(255, 255, 255, 255), anchor='ls')
    rotado = canvas.rotate(-4.0, resample=Image.BICUBIC, expand=True)
    return _asset_final(rotado)


@lru_cache(maxsize=128)
def _destaque_estatico(tema, texto, sub):
    if tema == 'oferta':
        return _asset_destaque_oferta(texto, sub)
    if tema == 'manchete':
        return _manchete_frame_cached(texto, sub, 4)
    if tema == 'nota':
        return _asset_destaque_nota(texto, sub)
    if tema == 'zoeira':
        return _asset_destaque_zoeira(texto, sub)
    raise ValueError(f'tema inválido: {tema!r}')


def asset_destaque(tema, texto, sub=None):
    """Asset estático (quadro final da entrada) do destaque do tema."""
    texto = _upper(texto)
    sub = _upper(sub) if sub else None
    return _destaque_estatico(tema, texto, sub)


def destaque_no_quadro(tema, texto, sub, quadro):
    """Asset do quadro local `quadro` da entrada do destaque."""
    texto = _upper(texto)
    sub = _upper(sub) if sub else None
    q = max(0, int(quadro))
    if tema == 'manchete':
        return _manchete_frame_cached(texto, sub, q)
    if tema == 'nota':
        return _nota_frame_cached(texto, sub, q)
    return _destaque_estatico(tema, texto, sub)


def queda_oferta(quadro):
    """Deslocamento y (px) da placa caindo em 5 quadros: -260, -130, +18, -7, 0."""
    q = int(quadro)
    if q < 0:
        return QUEDA_OFERTA_PX[0]
    if q >= len(QUEDA_OFERTA_PX):
        return 0.0
    return QUEDA_OFERTA_PX[q]


def escala_elastica(quadro):
    """Escala elástica do destaque zoeira em 7 quadros: 0 -> 1,15 -> 0,95 -> 1."""
    q = int(quadro)
    if q <= 0:
        return ELASTICA_ZOEIRA[0]
    if q >= len(ELASTICA_ZOEIRA) - 1:
        return ELASTICA_ZOEIRA[-1]
    return ELASTICA_ZOEIRA[q]


def transformacao_entrada(tema, quadro):
    """(escala, dx, dy) adicionais de entrada do destaque do tema."""
    if tema == 'zoeira':
        return escala_elastica(quadro), 0.0, 0.0
    if tema == 'oferta':
        return 1.0, 0.0, queda_oferta(quadro)
    return 1.0, 0.0, 0.0


# --------------------------------------------------------------------------- etiqueta


@lru_cache(maxsize=64)
def _etiqueta_oferta_base_ss(texto):
    tam = 46
    fonte = _fonte_tema('dela', tam * SS)
    b = fonte.getbbox(texto, anchor='ls')
    tw, th = b[2] - b[0], b[3] - b[1]
    body_h = int(math.ceil(max(74 * SS, th + 28 * SS)))
    body_w = int(math.ceil(58 * SS + tw + 26 * SS))
    pad_canvas = 26 * SS
    interna_w = pad_canvas + body_w + 6 * SS
    interna_h = pad_canvas + body_h + 6 * SS
    interna = Image.new('RGBA', (interna_w, interna_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(interna)
    x0, y0 = pad_canvas, pad_canvas
    # corpo amarelo com a ponta esquerda chanfrada em seta
    pontos = [
        (x0 + 24 * SS, y0),
        (x0 + body_w - 1, y0),
        (x0 + body_w - 1, y0 + body_h - 1),
        (x0 + 24 * SS, y0 + body_h - 1),
        (x0, y0 + body_h / 2.0),
    ]
    d.polygon(pontos, fill=_rgba(OFERTA_AMARELO))
    # barbante curto: linha curva 4 px saindo do furo para cima/esquerda
    furo_x = x0 + 34 * SS
    furo_y = y0 + body_h / 2.0
    alvo_x, alvo_y = 4 * SS, 4 * SS
    ctrl_x, ctrl_y = x0 + 6 * SS, y0 - 4 * SS
    pontos_curva = []
    for i in range(17):
        u = i / 16.0
        px = (1 - u) ** 2 * furo_x + 2 * (1 - u) * u * ctrl_x + u ** 2 * alvo_x
        py = (1 - u) ** 2 * furo_y + 2 * (1 - u) * u * ctrl_y + u ** 2 * alvo_y
        pontos_curva.append((px, py))
    d.line(pontos_curva, fill=_rgba(OFERTA_BARBANTE), width=4 * SS, joint='curve')
    # furinho vazado com borda vermelha 4 px
    raio = 9 * SS
    d.ellipse((furo_x - raio, furo_y - raio, furo_x + raio, furo_y + raio),
              fill=(0, 0, 0, 0), outline=_rgba(OFERTA_VERMELHO), width=4 * SS)
    # texto vermelho 46 px
    x_txt = x0 + 58 * SS - b[0]
    y_txt = y0 + body_h / 2.0 - (b[1] + b[3]) / 2.0
    d.text((x_txt, y_txt), texto, font=fonte, fill=_rgba(OFERTA_VERMELHO),
           anchor='ls')
    # margem extra para o balanço de ±4° em 14 quadros sem cortar nem mudar a caixa
    margem = 28 * SS
    base = Image.new('RGBA', (interna_w + 2 * margem, interna_h + 2 * margem),
                     (0, 0, 0, 0))
    base.alpha_composite(interna, (margem, margem))
    return base


def _etiqueta_oferta(texto):
    return _asset_final(_etiqueta_oferta_base_ss(texto))


def angulo_balanco_oferta(quadro):
    """Balanço amortecido da etiqueta oferta: ±4° em 14 quadros, depois 0."""
    q = int(quadro)
    if q < 0 or q >= 14:
        return 0.0
    return 4.0 * math.cos(2.0 * math.pi * q / 8.0) * (1.0 - q / 14.0)


@lru_cache(maxsize=128)
def _etiqueta_oferta_rot_cached(texto, decimos):
    if decimos == 0:
        return _asset_final(_etiqueta_oferta_base_ss(texto))
    angulo = decimos / 10.0
    base = _etiqueta_oferta_base_ss(texto)
    girada = base.rotate(angulo, resample=Image.BICUBIC, expand=False)
    return _asset_final(girada)


def etiqueta_no_quadro(tema, texto, quadro):
    """Asset da etiqueta no quadro local (oferta balança; demais temas são estáticos)."""
    texto = texto_etiqueta(tema, texto)
    if not texto:
        return None
    if tema != 'oferta':
        return _asset_etiqueta_cached(tema, texto)
    angulo = angulo_balanco_oferta(quadro)
    decimos = int(round(angulo * 10))
    if decimos == 0:
        return _asset_etiqueta_cached(tema, texto)
    return _etiqueta_oferta_rot_cached(texto, decimos)


def _etiqueta_manchete(texto):
    tam = 48
    fonte = _fonte_tema('anton', tam * SS)
    b = fonte.getbbox(texto, anchor='ls')
    tw, th = b[2] - b[0], b[3] - b[1]
    barra = 10 * SS
    pad_l = 22 * SS
    pad_r = 24 * SS
    pad_y = 14 * SS
    largura = int(math.ceil(barra + pad_l + tw + pad_r))
    altura = int(math.ceil(th + 2 * pad_y))
    imagem = Image.new('RGBA', (max(1, largura), max(1, altura)), (0, 0, 0, 0))
    d = ImageDraw.Draw(imagem)
    d.rectangle((0, 0, largura - 1, altura - 1), fill=_rgba(MANCHETE_PRETO))
    d.rectangle((0, 0, barra - 1, altura - 1), fill=_rgba(MANCHETE_LARANJA))
    x_txt = barra + pad_l - b[0]
    y_txt = altura / 2.0 - (b[1] + b[3]) / 2.0
    d.text((x_txt, y_txt), texto, font=fonte, fill=(255, 255, 255, 255),
           anchor='ls')
    return _asset_final(imagem)


def _etiqueta_nota(texto):
    tam = 54
    fonte = _fonte_tema('courier', tam * SS)
    b = fonte.getbbox(texto, anchor='ls')
    tw, th = b[2] - b[0], b[3] - b[1]
    dentes = 12 * SS
    pad_x = 26 * SS
    pad_t = 15 * SS
    pad_b = 15 * SS
    largura = int(math.ceil(tw + 2 * pad_x))
    largura = min(largura, int((W - 2 * MARGEM) * SS))
    altura_ret = int(math.ceil(th + pad_t + pad_b))
    altura = altura_ret + dentes
    imagem = Image.new('RGBA', (max(1, largura), max(1, altura)), (0, 0, 0, 0))
    d = ImageDraw.Draw(imagem)
    _desenhar_serrilhado(d, 0, 0, largura - 1, altura - 1, dentes,
                          _rgba(NOTA_PAPEL), dentes_baixo=True, dentes_cima=False)
    x_txt = largura / 2.0 - (b[0] + b[2]) / 2.0
    y_txt = altura_ret / 2.0 - (b[1] + b[3]) / 2.0
    d.text((x_txt, y_txt), texto, font=fonte, fill=_rgba(NOTA_TINTA), anchor='ls')
    return _asset_final(imagem)


def _etiqueta_zoeira(texto):
    tam = 54
    fonte = _fonte_tema('lilita', tam * SS)
    b = fonte.getbbox(texto, anchor='ls')
    tw, th = b[2] - b[0], b[3] - b[1]
    pad_x, pad_y = 28 * SS, 16 * SS
    largura = int(math.ceil(max(80 * SS, tw + 2 * pad_x)))
    altura = int(math.ceil(max(72 * SS, th + 2 * pad_y)))
    base = Image.new('RGBA', (largura, altura), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    d.rounded_rectangle((0, 0, largura - 1, altura - 1), radius=24 * SS,
                        fill=(255, 255, 255, 255),
                        outline=_rgba(ZOEIRA_ROXO), width=6 * SS)
    x_txt = largura / 2.0 - (b[0] + b[2]) / 2.0
    y_txt = altura / 2.0 - (b[1] + b[3]) / 2.0
    d.text((x_txt, y_txt), texto, font=fonte, fill=_rgba(ZOEIRA_ESCURO), anchor='ls')
    rotada = base.rotate(3.0, resample=Image.BICUBIC, expand=True)
    return _asset_final(rotada)


@lru_cache(maxsize=256)
def _asset_etiqueta_cached(tema, texto):
    if tema == 'oferta':
        return _etiqueta_oferta(texto)
    if tema == 'manchete':
        return _etiqueta_manchete(texto)
    if tema == 'nota':
        return _etiqueta_nota(texto)
    if tema == 'zoeira':
        return _etiqueta_zoeira(texto)
    raise ValueError(f'tema inválido: {tema!r}')


def asset_etiqueta(tema, texto):
    if tema not in CONFIG:
        raise ValueError(f'tema inválido: {tema!r}')
    texto = texto_etiqueta(tema, texto)
    if not texto:
        return None
    return _asset_etiqueta_cached(tema, texto)


def ajustar_y_etiqueta(x, y, largura, altura, obstaculos, folga=14.0):
    """Desce a etiqueta até sobrar `folga` px de qualquer obstáculo (rects x0,y0,x1,y1)."""
    x, y = float(x), float(y)
    largura, altura = float(largura), float(altura)
    for _ in range(max(1, len(obstaculos))):
        mudou = False
        for topo, base, esq, dir_ in obstaculos:
            colide_x = not (x + largura + folga <= esq or x - folga >= dir_)
            colide_y = not (y + altura + folga <= topo or y - folga >= base)
            if colide_x and colide_y:
                alvo = float(base) + float(folga)
                if alvo > y + 1e-9:
                    y = alvo
                    mudou = True
        if not mudou:
            break
    return int(math.ceil(y - 1e-9))


# --------------------------------------------------------------------------- tarja


@lru_cache(maxsize=128)
def _asset_tarja_cached(tema, linhas):
    linhas = [l for l in linhas if l.strip()]
    if not linhas:
        return None
    if tema == 'oferta':
        fonte_nome, base, pad_x, pad_y = 'dela', 48, 48, 14
    elif tema == 'manchete':
        fonte_nome, base, pad_x, pad_y = 'anton', 48, 40, 14
    elif tema == 'nota':
        fonte_nome, base, pad_x, pad_y = 'courier', 46, 26, 14
    elif tema == 'zoeira':
        fonte_nome, base, pad_x, pad_y = 'lilita', 48, 46, 14
    else:
        raise ValueError(f'tema inválido: {tema!r}')
    max_w = (W - 2 * MARGEM - 4) * SS
    pad_x_ss, pad_y_ss = pad_x * SS, pad_y * SS
    unidas = ' '.join(linhas)
    limpo = unidas.replace('*', '')

    if tema == 'nota':
        f_base = _fonte_tema(fonte_nome, base * SS)
        dash_w = f_base.getlength('- - -')
        gap_dash = 14 * SS
        disponivel = max_w - 2 * pad_x_ss - 2 * (dash_w + gap_dash)
    else:
        dash_w = gap_dash = 0
        disponivel = max_w - 2 * pad_x_ss

    f_base = _fonte_tema(fonte_nome, base * SS)
    if f_base.getlength(limpo) <= disponivel:
        linhas_t = [unidas]
    elif len(linhas) >= 2:
        linhas_t = linhas[:2]
    else:
        linhas_t = _dividir_em_duas(unidas)
    tam = base
    while tam > 24:
        f = _fonte_tema(fonte_nome, tam * SS)
        if max(f.getlength(l.replace('*', '')) for l in linhas_t) <= disponivel:
            break
        tam -= 2
    fonte = _fonte_tema(fonte_nome, tam * SS)
    larguras = [fonte.getlength(l.replace('*', '')) for l in linhas_t]
    max_texto = max(larguras)
    altura_linha = int(round(tam * 1.18 * SS))
    if tema == 'nota':
        largura = int(math.ceil(max_texto + 2 * pad_x_ss + 2 * (dash_w + gap_dash)))
    else:
        largura = int(math.ceil(max_texto + 2 * pad_x_ss))
    largura = min(largura, int(math.floor(max_w)))
    altura = altura_linha * len(linhas_t) + 2 * pad_y_ss
    imagem = Image.new('RGBA', (max(1, largura), max(1, altura)), (0, 0, 0, 0))
    d = ImageDraw.Draw(imagem)
    if tema == 'oferta':
        entalhe = 22 * SS
        pontos = [
            (0, 0), (largura - 1, 0),
            (largura - 1 - entalhe, altura / 2.0),
            (largura - 1, altura - 1), (0, altura - 1),
            (entalhe, altura / 2.0),
        ]
        d.polygon(pontos, fill=_rgba(OFERTA_VERMELHO))
        cor_texto, cor_marca = _rgba(OFERTA_AMARELO), (255, 255, 255, 255)
    elif tema == 'manchete':
        d.rectangle((0, 0, largura - 1, altura - 1), fill=_rgba(MANCHETE_LARANJA))
        cor_texto, cor_marca = _rgba(MANCHETE_PRETO), (255, 255, 255, 255)
    elif tema == 'nota':
        d.rectangle((0, 0, largura - 1, altura - 1), fill=_rgba(NOTA_PAPEL))
        cor_texto, cor_marca = _rgba(NOTA_TINTA), _rgba(NOTA_VERDE)
        # - - - nas duas pontas
        d.text((pad_x_ss, altura / 2.0), '- - -', font=fonte,
               fill=_rgba(NOTA_TINTA), anchor='lm')
        d.text((largura - pad_x_ss, altura / 2.0), '- - -', font=fonte,
               fill=_rgba(NOTA_TINTA), anchor='rm')
    else:
        d.rounded_rectangle((0, 0, largura - 1, altura - 1),
                            radius=altura / 2.0, fill=_rgba(ZOEIRA_ROXO))
        cor_texto, cor_marca = (255, 255, 255, 255), _rgba(ZOEIRA_AMARELO)
    for indice, linha in enumerate(linhas_t):
        partes = _partes_marcadas(linha)
        total = sum(fonte.getlength(parte) for parte, _ in partes)
        x = (largura - total) / 2.0
        y = altura / 2.0 + (indice - (len(linhas_t) - 1) / 2.0) * altura_linha
        for parte, destaque in partes:
            d.text((x, y), parte, font=fonte,
                   fill=cor_marca if destaque else cor_texto, anchor='lm')
            x += fonte.getlength(parte)
    return _asset_final(imagem)


def asset_tarja(tema, linhas):
    linhas_t = tuple(_upper(l) for l in (linhas or []) if _limpar(l))
    if not linhas_t:
        return None
    return _asset_tarja_cached(tema, linhas_t)


# --------------------------------------------------------------------------- comparação S

MONITOR_W = 980
SCREEN_MARGIN = 28
SCREEN_GAP = 24
LABEL_TAMANHO = 96
LABEL_CONTORNO = 8
SEAL_TAMANHO = 60
SEAL_PAD_X = 30


def _estilo_comparacao(tema):
    if tema == 'oferta':
        return dict(fonte='dela', upper=True, label_fill=OFERTA_AMARELO,
                    label_stroke=OFERTA_VERMELHO, label_sw=8, raio=16,
                    selos=((OFERTA_VERMELHO, '#FFFFFF'),
                           (OFERTA_AMARELO, OFERTA_PRETO)), selo_upper=True)
    if tema == 'manchete':
        return dict(fonte='anton', upper=True, label_fill=MANCHETE_LARANJA,
                    label_stroke=None, label_sw=0, raio=0,
                    selos=((MANCHETE_PRETO, '#FFFFFF'),
                           (MANCHETE_LARANJA, '#000000')), selo_upper=True)
    if tema == 'nota':
        return dict(fonte='courier', upper=True, label_fill=NOTA_PAPEL,
                    label_stroke=NOTA_TINTA, label_sw=8, raio=0,
                    selos=((NOTA_VERDE, NOTA_PAPEL),
                           (NOTA_PAPEL, NOTA_TINTA)), selo_upper=True)
    return dict(fonte='lilita', upper=False, label_fill=ZOEIRA_AMARELO,
                label_stroke=ZOEIRA_ROXO, label_sw=8, raio=24,
                selos=((ZOEIRA_ROXO, '#FFFFFF'),
                       (ZOEIRA_AMARELO, ZOEIRA_ESCURO)), selo_upper=False)


def _texto_comp(tema, texto):
    base = _limpar(texto)
    return base.upper() if tema != 'zoeira' else base


@lru_cache(maxsize=128)
def _tamanhos_comparacao_cached(tema, rotulos, selos):
    estilo = _estilo_comparacao(tema)
    util = MONITOR_W - 2 * SCREEN_MARGIN
    tam_label, tam_selo = LABEL_TAMANHO, SEAL_TAMANHO

    def larguras(tl, ts):
        fontel = _fonte_tema(estilo['fonte'], int(tl) * SS)
        fontes = _fonte_tema(estilo['fonte'], int(ts) * SS)
        medidas = []
        for indice in range(2):
            texto = rotulos[indice] if indice < len(rotulos) else ''
            texto = _texto_comp(tema, texto)
            largura = math.ceil(fontel.getlength(texto) / SS) + 2 * LABEL_CONTORNO
            selo = selos[indice] if selos is not None and indice < len(selos) else None
            if selo:
                selo_t = _texto_comp(tema, selo)
                caixa = math.ceil(fontes.getlength(selo_t) / SS) + 2 * SEAL_PAD_X
                largura += SCREEN_GAP + caixa
            medidas.append(largura)
        return medidas

    while tam_label > 32 and max(larguras(tam_label, tam_selo)) > util:
        tam_label = max(32, int(round(tam_label * 0.95)))
        tam_selo = max(24, int(round(tam_selo * 0.95)))
    return tam_label, tam_selo


def tamanhos_comparacao(tema, rotulos, selos=None):
    rot = tuple(_limpar(r) for r in (rotulos or []))
    sel = None if selos is None else tuple(_limpar(s) for s in selos)
    return _tamanhos_comparacao_cached(tema, rot, sel)


def _asset_texto_tema(tema, texto, fonte_nome, tamanho, fill, stroke=None,
                      stroke_width=0):
    fonte = _fonte_tema(fonte_nome, int(tamanho) * SS)
    sw = int(round(stroke_width * SS))
    dummy = ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    bbox = dummy.textbbox((0, 0), texto, font=fonte,
                          stroke_width=sw)
    largura = max(1, bbox[2] - bbox[0])
    altura = max(1, bbox[3] - bbox[1])
    pad = (LABEL_CONTORNO + 2) * SS
    imagem = Image.new('RGBA', (largura + 2 * pad, altura + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(imagem)
    kwargs = {}
    if sw > 0 and stroke:
        kwargs = dict(stroke_width=sw, stroke_fill=_rgba(stroke))
    d.text((pad - bbox[0], pad - bbox[1]), texto, font=fonte, fill=_rgba(fill),
           **kwargs)
    return _asset_final(imagem)


@lru_cache(maxsize=128)
def _comparacao_cached(tema, rotulos, selos):
    estilo = _estilo_comparacao(tema)
    tam_label, tam_selo = _tamanhos_comparacao_cached(tema, rotulos, selos)
    labels, seals = [], []
    for lado in (0, 1):
        texto = rotulos[lado] if lado < len(rotulos) else ''
        texto = _texto_comp(tema, texto)
        labels.append(_asset_texto_tema(
            tema, texto, estilo['fonte'], tam_label, estilo['label_fill'],
            estilo['label_stroke'], estilo['label_sw']))
        selo = selos[lado] if selos is not None and lado < len(selos) else None
        if selo:
            selo = _texto_comp(tema, selo)
            fonte_selo = _fonte_tema(estilo['fonte'], int(tam_selo) * SS)
            largura_caixa = int(math.ceil(fonte_selo.getlength(selo) / SS)) + 2 * SEAL_PAD_X
            bbox = ImageDraw.Draw(Image.new('RGBA', (1, 1))).textbbox(
                (0, 0), selo, font=fonte_selo)
            altura_texto = max(1, int(math.ceil((bbox[3] - bbox[1]) / SS)))
            altura_caixa = max(int(round(tam_selo * 1.5)), altura_texto + 28)
            caixa_ss = Image.new('RGBA', (largura_caixa * SS, altura_caixa * SS),
                                 (0, 0, 0, 0))
            d = ImageDraw.Draw(caixa_ss)
            cor_fundo, cor_texto = estilo['selos'][lado]
            raio = estilo['raio'] * SS
            if raio > 0:
                d.rounded_rectangle((0, 0, caixa_ss.width - 1, caixa_ss.height - 1),
                                    radius=raio, fill=_rgba(cor_fundo))
            else:
                d.rectangle((0, 0, caixa_ss.width - 1, caixa_ss.height - 1),
                            fill=_rgba(cor_fundo))
            d.text((caixa_ss.width / 2.0, caixa_ss.height / 2.0), selo,
                   font=fonte_selo, fill=_rgba(cor_texto), anchor='mm')
            seals.append(_asset_final(caixa_ss))
        else:
            seals.append(None)
    return labels, seals


def comparacao_assets(tema, rotulos, selos):
    rot = tuple(_limpar(r) for r in (rotulos or []))
    sel = None if selos is None else tuple(_limpar(s) for s in selos)
    return _comparacao_cached(tema, rot, sel)


# --------------------------------------------------------------------------- assunto (RT10)

ASSUNTO_LARGURA_MAX = 0.88
ASSUNTO_TAM = 40
ASSUNTO_TAM_MIN = 28
ASSUNTO_TAM_2 = 34
ASSUNTO_PAD_X = 26
ASSUNTO_PAD_Y = 14
ASSUNTO_RAIO = 10
ASSUNTO_MARGEM = 12  # room for the soft shadow, included in the 88% width limit
ASSUNTO_CORES = {
    None: ('#FFFFFF', '#0B0B0B'),
    'oferta': (OFERTA_VERMELHO, OFERTA_AMARELO),
    'manchete': (MANCHETE_LARANJA, MANCHETE_PRETO),
    'nota': (NOTA_PAPEL, NOTA_TINTA),
    'zoeira': (ZOEIRA_ROXO, '#FFFFFF'),
}


def _dividir_assunto(texto):
    linhas = _dividir_em_duas(texto)
    if len(linhas) == 1 and len(texto) > 1:
        corte = max(1, (len(texto) + 1) // 2)
        linhas = [texto[:corte].strip(), texto[corte:].strip()]
    return [linha for linha in linhas if linha]


@lru_cache(maxsize=64)
def _asset_assunto_cached(texto, tema):
    fundo, tinta = ASSUNTO_CORES[tema]
    limite_asset = int(math.floor(W * ASSUNTO_LARGURA_MAX))
    max_box_w = (limite_asset - 2 * ASSUNTO_MARGEM) * SS
    pad_x = ASSUNTO_PAD_X * SS
    pad_y = ASSUNTO_PAD_Y * SS

    def cabe(linhas, tam):
        fonte = _fonte_tema('archivo', tam * SS)
        larguras = [fonte.getbbox(linha, anchor='ls') for linha in linhas]
        return max(b[2] - b[0] for b in larguras) + 2 * pad_x <= max_box_w

    linhas = [texto]
    tam = ASSUNTO_TAM
    while tam > ASSUNTO_TAM_MIN and not cabe(linhas, tam):
        tam -= 2
    if not cabe(linhas, tam):
        linhas = _dividir_assunto(texto)
        tam = ASSUNTO_TAM_2
        while tam > 12 and not cabe(linhas, tam):
            tam -= 2

    fonte = _fonte_tema('archivo', tam * SS)
    bboxes = [fonte.getbbox(linha, anchor='ls') for linha in linhas]
    largura_max = max(b[2] - b[0] for b in bboxes)
    ymin = min(b[1] for b in bboxes)
    ymax = max(b[3] for b in bboxes)
    avanco = int(round(tam * 1.08 * SS))
    altura_texto = (ymax - ymin) + (len(linhas) - 1) * avanco
    box_w = int(math.ceil(largura_max + 2 * pad_x))
    box_h = int(math.ceil(altura_texto + 2 * pad_y))
    margem = ASSUNTO_MARGEM * SS
    canvas_w = box_w + 2 * margem
    canvas_h = box_h + 2 * margem

    canvas = Image.new('RGBA', (max(1, canvas_w), max(1, canvas_h)), (0, 0, 0, 0))
    # leve sombra deslocada para baixo, suave
    sombra_mask = Image.new('L', canvas.size, 0)
    ImageDraw.Draw(sombra_mask).rounded_rectangle(
        (margem, margem + 3 * SS, margem + box_w - 1, margem + box_h - 1 + 3 * SS),
        radius=ASSUNTO_RAIO * SS, fill=70)
    sombra_mask = sombra_mask.filter(ImageFilter.GaussianBlur(4 * SS))
    sombra = Image.new('RGBA', canvas.size, (0, 0, 0, 0))
    sombra.putalpha(sombra_mask)
    canvas.alpha_composite(sombra)

    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle(
        (margem, margem, margem + box_w - 1, margem + box_h - 1),
        radius=ASSUNTO_RAIO * SS, fill=_rgba(fundo))
    for indice, (linha, b) in enumerate(zip(linhas, bboxes)):
        x = margem + box_w / 2.0 - (b[0] + b[2]) / 2.0
        y = margem + pad_y - ymin + indice * avanco
        d.text((x, y), linha, font=fonte, fill=_rgba(tinta), anchor='ls')
    return _asset_final(canvas)


def asset_assunto(tema, texto):
    """Fixed band of the reel subject: white/theme pill, 40 px down to 28 px or 2×34."""
    if tema is not None and tema not in ASSUNTO_CORES:
        raise ValueError(f'tema inválido: {tema!r}')
    texto = _upper(texto)
    if not texto:
        return None
    return _asset_assunto_cached(texto, tema)


# --------------------------------------------------------------------------- testes/apoio


def progresso_marca(passo):
    """Fração da largura do marca-texto nos 3 quadros (1/3, 2/3, 1)."""
    return (max(0, min(2, int(passo))) + 1) / 3.0
