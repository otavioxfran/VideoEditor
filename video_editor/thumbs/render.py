"""Render das thumbs 1280x720 a partir do SPEC, com fallback sem recorte."""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from . import frames
from .cutout import person_cutout
from .draw import (
    W, H, background, draw_object, draw_text, hex_to_rgb, load_font, paste_person,
    sem_recorte,
)
from .spec import DEFAULT_OUT, QuadroVideo, ThumbError

LAYOUTS = {
    'pessoa-direita': dict(
        centro=(930, 380), pessoa_x=960, pessoa_topo=40, pessoa_altura=760,
        texto_x=56, texto_y=190, texto_largura=600, texto_tamanho=150,
        objeto_pos=(40, 430), objeto_angulo=4,
    ),
    'pessoa-esquerda': dict(
        centro=(360, 380), pessoa_x=360, pessoa_topo=30, pessoa_altura=780,
        texto_x=690, texto_y=175, texto_largura=560, texto_tamanho=140,
        objeto_pos=(720, 360), objeto_angulo=-5,
    ),
}


def load_image(spec, thumb):
    """Foto (qualquer resolução/orientação) ou quadro de vídeo, já em RGB."""
    if isinstance(thumb.imagem, QuadroVideo):
        quadro = spec.video_path(thumb.imagem)
        if not quadro.is_file():
            raise ThumbError(f'thumb {thumb.saida}: vídeo não encontrado: {quadro}')
        try:
            return frames.extract_frame(
                quadro, thumb.imagem.t, mirror=thumb.imagem.espelhar
            )
        except (OSError, RuntimeError, ValueError) as exc:
            raise ThumbError(f'thumb {thumb.saida}: {exc}') from exc
    caminho = spec.imagem_path(thumb)
    if not caminho.is_file():
        raise ThumbError(f'thumb {thumb.saida}: imagem não encontrada: {caminho}')
    try:
        with Image.open(caminho) as origem:
            return ImageOps.exif_transpose(origem).convert('RGB')
    except OSError as exc:
        raise ThumbError(
            f'thumb {thumb.saida}: não foi possível abrir a imagem {caminho}: {exc}'
        ) from exc


def build_thumb(spec, thumb):
    """Monta uma thumb e devolve (imagem RGB, avisos)."""
    layout = LAYOUTS[thumb.layout]
    cor = hex_to_rgb(thumb.cor)
    tema = hex_to_rgb(thumb.tema_efetivo)
    quadro = load_image(spec, thumb)
    tela = background(tema, layout['centro'])

    avisos = []
    try:
        pessoa = person_cutout(quadro)
    except Exception as exc:  # rembg ausente, modelo quebrado ou máscara vazia
        pessoa = None
        avisos.append(
            f'{thumb.saida}: {exc}; usando o modo sem recorte (quadro inteiro).'
        )

    if pessoa is not None:
        paste_person(
            tela, pessoa, layout['pessoa_altura'], layout['pessoa_x'],
            layout['pessoa_topo'], brilho=tema,
        )
    else:
        sem_recorte(tela, quadro, thumb.layout)

    draw_text(
        tela, thumb.linhas, layout['texto_x'], layout['texto_y'],
        layout['texto_largura'], cor, tamanho_max=layout['texto_tamanho'],
    )
    draw_object(
        tela, thumb.objeto, layout['objeto_pos'], layout['objeto_angulo'], cor
    )
    return tela.convert('RGB'), avisos


def render_thumb(spec, thumb, out_dir):
    """Renderiza uma thumb e devolve o caminho e os avisos."""
    imagem, avisos = build_thumb(spec, thumb)
    destino = Path(out_dir) / thumb.saida
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.suffix.lower() == '.png':
        imagem.save(destino)
    else:
        imagem.save(destino, quality=93)
    return dict(path=destino, imagem=imagem, warnings=avisos)


def thumb_sheet(imagens, destinos, caminho):
    """Folha 2 colunas comparando todas as thumbs do SPEC."""
    imagens = list(imagens)
    if not imagens:
        raise ValueError('nenhuma thumb para montar a folha')
    largura, altura = 640, 360
    colunas = 2
    linhas = math.ceil(len(imagens) / colunas)
    folha = Image.new('RGB', (largura * colunas, altura * linhas), (10, 10, 13))
    desenho = ImageDraw.Draw(folha)
    fonte = load_font(24, 'bold')
    for indice, imagem in enumerate(imagens):
        tile = imagem.convert('RGB').resize((largura, altura), Image.LANCZOS)
        x = (indice % colunas) * largura
        y = (indice // colunas) * altura
        folha.paste(tile, (x, y))
        nome = Path(destinos[indice]).name if indice < len(destinos) else str(indice + 1)
        desenho.text((x + 12, y + 12), nome, font=fonte, fill=(0, 0, 0),
                     stroke_width=4, stroke_fill=(0, 0, 0))
        desenho.text((x + 12, y + 12), nome, font=fonte, fill=(198, 242, 78))
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    folha.save(caminho, quality=88)
    return caminho


def render_spec(spec, out_dir=None):
    """Renderiza todas as thumbs do SPEC, compara numa folha e devolve o resumo."""
    destino = Path(out_dir).expanduser().resolve() if out_dir else DEFAULT_OUT
    destino.mkdir(parents=True, exist_ok=True)
    resultados = []
    imagens = []
    avisos = []
    for thumb in spec.thumbs:
        resultado = render_thumb(spec, thumb, destino)
        resultados.append(resultado)
        imagens.append(resultado['imagem'])
        avisos.extend(resultado['warnings'])
    folha = thumb_sheet(
        imagens, [item['path'] for item in resultados], destino / 'folha.jpg'
    )
    return dict(out=destino, resultados=resultados, folha=folha, warnings=avisos)
