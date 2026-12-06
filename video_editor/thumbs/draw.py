"""Desenho das thumbs: fundo, recorte com contorno, texto e objetos em código."""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1280, 720
VERDE = (198, 242, 78)
VERMELHO = (235, 64, 52)

_FONTES = {
    'black': ('C:/Windows/Fonts/seguibl.ttf', 'C:/Windows/Fonts/arialbd.ttf'),
    'bold': ('C:/Windows/Fonts/segoeuib.ttf', 'C:/Windows/Fonts/arialbd.ttf'),
    'regular': ('C:/Windows/Fonts/segoeui.ttf', 'C:/Windows/Fonts/arial.ttf'),
}


def load_font(size, weight='black'):
    """Segoe UI (Black/Bold/Regular), com alternativas se a fonte não existir."""
    size = max(1, int(size))
    for caminho in _FONTES.get(weight, _FONTES['regular']):
        try:
            return ImageFont.truetype(caminho, size)
        except OSError:
            continue
    try:
        from matplotlib import font_manager
        nome = {'black': 'DejaVu Sans:bold', 'bold': 'DejaVu Sans:bold'}.get(
            weight, 'DejaVu Sans'
        )
        return ImageFont.truetype(font_manager.findfont(nome), size)
    except (ImportError, OSError, ValueError):
        return ImageFont.load_default(size=size)


def fit_font(draw, texto, largura, tamanho_max=150, tamanho_min=50, weight='black'):
    """Diminui a fonte até o texto caber na largura disponível."""
    tamanho = int(tamanho_max)
    while tamanho > tamanho_min:
        fonte = load_font(tamanho, weight)
        if draw.textlength(texto, font=fonte) <= largura:
            return fonte
        tamanho -= 4
    return load_font(tamanho_min, weight)


def hex_to_rgb(valor):
    valor = str(valor or '#C6F24E').lstrip('#')
    if len(valor) != 6:
        raise ValueError(f'cor inválida: {valor!r}')
    return tuple(int(valor[ix:ix + 2], 16) for ix in (0, 2, 4))


def background(cor, centro, semente=7):
    """Fundo escuro com brilho radial da cor do tema e grão."""
    yy, xx = np.mgrid[0:H, 0:W]
    distancia = np.hypot((xx - centro[0]) / 620.0, (yy - centro[1]) / 520.0)
    brilho = np.clip(1.0 - distancia, 0.0, 1.0) ** 1.6
    base = np.array([10.0, 10.0, 13.0])
    imagem = base + brilho[..., None] * (np.array(cor, float) * 0.55)
    imagem += np.random.default_rng(semente).normal(0, 4, imagem.shape)
    return Image.fromarray(np.clip(imagem, 0, 255).astype(np.uint8)).convert('RGBA')


def paste_person(tela, pessoa, altura, x_centro, topo, contorno=(255, 255, 255),
                 brilho=VERDE):
    """Cola a pessoa recortada com brilho externo e contorno branco de adesivo."""
    if pessoa is None or pessoa.height <= 0:
        return tela
    escala = float(altura) / float(pessoa.height)
    largura = max(1, int(pessoa.width * escala))
    altura_final = max(1, int(pessoa.height * escala))
    p = pessoa.resize((largura, altura_final), Image.LANCZOS)
    alfa = p.getchannel('A')
    pos = (int(x_centro - largura / 2), int(topo))
    brilho_cor = tuple(int(item) for item in brilho)

    glow = Image.new('RGBA', p.size, brilho_cor + (0,))
    maior = min(31, max(3, (min(p.size) // 2) * 2 + 1))
    glow.putalpha(
        alfa.filter(ImageFilter.MaxFilter(maior))
        .filter(ImageFilter.GaussianBlur(22))
        .point(lambda a: int(a * 0.7))
    )
    tela.alpha_composite(glow, pos)

    borda = Image.new('RGBA', p.size, tuple(contorno) + (255,))
    borda.putalpha(alfa.filter(ImageFilter.MaxFilter(min(15, maior))))
    tela.alpha_composite(borda, pos)
    tela.alpha_composite(p, pos)
    return tela


def draw_text(tela, linhas, x, y, largura, cor, tamanho_max=150):
    """Linha 1 branca e as demais na cor do tema, com contorno preto."""
    desenho = ImageDraw.Draw(tela)
    for indice, conteudo in enumerate(linhas):
        fonte = fit_font(desenho, conteudo, largura, tamanho_max)
        preenchimento = (255, 255, 255) if indice == 0 else tuple(cor)
        desenho.text((x + 6, y + 8), conteudo, font=fonte, fill=(0, 0, 0), anchor='ls')
        desenho.text(
            (x, y), conteudo, font=fonte, fill=preenchimento, anchor='ls',
            stroke_width=3, stroke_fill=(0, 0, 0),
        )
        y += int(fonte.size * 0.98)
    return y


def _texto_ajustado(desenho, texto, largura, tamanho_max, tamanho_min, weight):
    fonte = fit_font(desenho, texto, largura, tamanho_max, tamanho_min, weight)
    return fonte


def notificacao(objeto, tema):
    """Cartão de notificação de pagamento; todos os textos vêm do SPEC."""
    imagem = Image.new('RGBA', (520, 150), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    desenho.rounded_rectangle((0, 0, 519, 149), radius=30, fill=(245, 245, 247, 255))
    desenho.rounded_rectangle((22, 30, 112, 120), radius=22, fill=(30, 190, 165, 255))
    desenho.polygon([(67, 48), (94, 75), (67, 102), (40, 75)],
                    outline=(255, 255, 255), width=8)
    fonte_titulo = _texto_ajustado(desenho, objeto.titulo, 330, 22, 14, 'bold')
    fonte_valor = _texto_ajustado(desenho, objeto.valor, 330, 44, 24, 'black')
    fonte_linha = _texto_ajustado(desenho, objeto.linha, 330, 20, 13, 'regular')
    fonte_quando = _texto_ajustado(desenho, objeto.quando, 90, 20, 12, 'regular')
    desenho.text((134, 50), objeto.titulo, font=fonte_titulo,
                 fill=(110, 110, 118), anchor='lm')
    desenho.text((134, 90), objeto.valor, font=fonte_valor,
                 fill=(20, 20, 24), anchor='lm')
    desenho.text((134, 126), objeto.linha, font=fonte_linha,
                 fill=(90, 90, 98), anchor='lm')
    desenho.text((500, 50), objeto.quando, font=fonte_quando,
                 fill=(140, 140, 148), anchor='rm')
    return imagem


def calendario(objeto, tema):
    """Cartão de calendário semanal; dias e dias livres vêm do SPEC."""
    imagem = Image.new('RGBA', (470, 300), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    cor_cabecalho = tuple(objeto.cor and hex_to_rgb(objeto.cor) or VERMELHO)
    desenho.rounded_rectangle((0, 0, 469, 299), radius=26, fill=(250, 250, 250, 255))
    desenho.rounded_rectangle((0, 0, 469, 74), radius=26, fill=cor_cabecalho + (255,))
    desenho.rectangle((0, 50, 469, 74), fill=cor_cabecalho + (255,))
    fonte_titulo = _texto_ajustado(desenho, objeto.titulo, 420, 34, 18, 'black')
    desenho.text((235, 38), objeto.titulo, font=fonte_titulo,
                 fill=(255, 255, 255), anchor='mm')
    livres = set(objeto.livres_efetivos)
    dias = objeto.dias_efetivos
    for indice, dia in enumerate(dias):
        cx = 42 + indice * 64
        livre = indice in livres
        desenho.rounded_rectangle(
            (cx - 26, 110, cx + 26, 172), radius=12,
            fill=(tuple(tema) if livre else (232, 232, 236)) + (255,),
        )
        fonte_dia = _texto_ajustado(desenho, dia, 44, 30, 14, 'black')
        desenho.text((cx, 141), dia, font=fonte_dia, fill=(20, 20, 24), anchor='mm')
        if not livre:
            desenho.line((cx - 20, 116, cx + 20, 166), fill=VERMELHO, width=7)
            desenho.line((cx + 20, 116, cx - 20, 166), fill=VERMELHO, width=7)
    fonte_rodape = _texto_ajustado(desenho, objeto.rodape, 430, 24, 13, 'bold')
    desenho.text((235, 238), objeto.rodape, font=fonte_rodape,
                 fill=(60, 60, 66), anchor='mm')
    return imagem


def chat(objeto, tema):
    """Janela de conversa; nome, status, mensagens e destaque vêm do SPEC."""
    mensagens = list(objeto.mensagens or [])
    altura = max(330, 96 + len(mensagens) * 74 + (86 if objeto.destaque else 20))
    imagem = Image.new('RGBA', (460, altura), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    desenho.rounded_rectangle((0, 0, 459, altura - 1), radius=34,
                              fill=(22, 22, 28, 255), outline=(60, 60, 70), width=3)
    desenho.ellipse((24, 20, 76, 72), fill=tuple(tema))
    fonte_nome = _texto_ajustado(desenho, objeto.nome, 320, 26, 14, 'bold')
    fonte_status = _texto_ajustado(desenho, objeto.status, 320, 18, 12, 'regular')
    desenho.text((92, 34), objeto.nome, font=fonte_nome,
                 fill=(255, 255, 255), anchor='lm')
    desenho.text((92, 60), objeto.status, font=fonte_status,
                 fill=(140, 220, 150), anchor='lm')
    y = 96
    for mensagem in mensagens:
        fonte = _texto_ajustado(desenho, mensagem, 300, 24, 13, 'regular')
        largura = min(340, int(desenho.textlength(mensagem, font=fonte)) + 40)
        desenho.rounded_rectangle((24, y, 24 + largura, y + 60), radius=24,
                                  fill=(52, 52, 62))
        desenho.text((44, y + 30), mensagem, font=fonte,
                     fill=(255, 255, 255), anchor='lm')
        y += 74
    if objeto.destaque:
        fonte_destaque = _texto_ajustado(desenho, objeto.destaque, 340, 21, 12, 'bold')
        largura = min(376, int(desenho.textlength(objeto.destaque, font=fonte_destaque)) + 50)
        desenho.rounded_rectangle((60, y + 8, 60 + largura, y + 66), radius=20,
                                  fill=(255, 244, 214))
        desenho.text((80, y + 37), objeto.destaque, font=fonte_destaque,
                     fill=(120, 80, 0), anchor='lm')
    return imagem


def object_image(objeto, tema):
    """Imagem RGBA do objeto do SPEC, ou None quando o tipo é "nenhum"."""
    tipo = objeto.tipo
    if tipo == 'notificacao':
        return notificacao(objeto, tema)
    if tipo == 'calendario':
        return calendario(objeto, tema)
    if tipo == 'chat':
        return chat(objeto, tema)
    return None


def draw_object(tela, objeto, posicao, angulo, tema):
    """Desenha o objeto girado, com sombra, num canvas RGBA."""
    imagem = object_image(objeto, tema)
    if imagem is None:
        return tela
    imagem = imagem.rotate(float(angulo), expand=True, resample=Image.BICUBIC)
    sombra = Image.new('RGBA', imagem.size, (0, 0, 0, 0))
    sombra.putalpha(
        imagem.getchannel('A').filter(ImageFilter.GaussianBlur(14))
        .point(lambda a: int(a * 0.6))
    )
    x, y = int(posicao[0]), int(posicao[1])
    tela.alpha_composite(sombra, (x + 10, y + 16))
    tela.alpha_composite(imagem, (x, y))
    return tela


def sem_recorte(tela, quadro, layout):
    """Fundo de emergência: quadro inteiro com gradiente escuro no lado do texto."""
    from PIL import ImageOps

    base = ImageOps.fit(quadro.convert('RGB'), (W, H), Image.LANCZOS,
                        centering=(0.5, 0.4))
    xs = np.arange(W, dtype=float)
    if layout == 'pessoa-direita':
        alfa = np.clip(255.0 * (1.0 - (xs - 300.0) / 430.0), 0, 255)
    else:
        alfa = np.clip(255.0 * (1.0 - ((W - xs) - 300.0) / 430.0), 0, 255)
    mascara = np.tile(alfa.astype(np.uint8), (H, 1))
    preto = Image.new('RGB', (W, H), (8, 8, 10))
    base = Image.composite(preto, base, Image.fromarray(mascara))
    vinheta = np.clip(np.linspace(-1.5, 1.0, H) * 150.0, 0, 150).astype(np.uint8)
    base = Image.composite(preto, base, Image.fromarray(np.tile(vinheta[:, None], (1, W))))
    tela.alpha_composite(base.convert('RGBA'))
    return tela
