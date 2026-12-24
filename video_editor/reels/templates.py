"""The reel templates (moldes A-P): one table, one FFmpeg graph builder.

Each template only frames the camera (crop that follows the face, background, an optional
progress bar) and says where the captions and the hook go. Nothing here adds images, cards
or colour grading: that is done by hand in CapCut.
"""
from dataclasses import dataclass, field

from .face import crop_points

DUPLA_TOPO = 760  # height of the top area in molde L
DUPLA_ROSTO = 920  # where the face starts in molde L


@dataclass(frozen=True)
class Legenda:
    y: int
    tamanho: int = 86
    destaque: str = '#C6F24E'
    texto: str = '#FFFFFF'
    max_palavras: int = 3
    caixa: bool = False  # opaque box behind the words instead of an outline
    estilo: str = 'simples'  # 'simples', 'empilhado' or 'numeros' (big number pops)
    fonte: str = 'Segoe UI Black'
    escala: int = 100  # horizontal scale: <100 condenses the font
    contorno: int = 7
    y_baixo: int | None = None  # molde Q with the face at the bottom


@dataclass(frozen=True)
class Molde:
    nome: str
    fundo: str  # 'blur', 'cor', 'cheio', 'dupla' (wide/picture on top, face below)
    #             or 'split' (face on top, picture/wide shot below)
    largura: int  # crop width measured at 1080 lines
    saida: tuple  # (w, h) of the scaled camera
    pos: tuple = (0, 0)
    altura: int = 1080  # crop height measured at 1080 lines (smaller = closer)
    cy: float = 0.0  # where the shorter crop sits vertically (0 top, 1 bottom)
    cor_fundo: str = '0x08080A'
    borda: int = 0
    barra: tuple = None  # (colour, y, height) of the progress bar
    zoom: float = 1.0  # >1: every other kept piece is shown this much closer (punch-in)
    gancho: str = 'contorno'
    legenda: Legenda | None = field(default_factory=lambda: Legenda(y=1560))  # None: no captions
    topo: int = DUPLA_TOPO  # 'dupla': height of the top area (the title band ends at pos[1])
    faixa: tuple = ('#7A1218', '#FFFFFF', '#FFD400', '#FFD400')  # band, text, keyword, rule

    def geometria(self, invertido=False):
        """(face_y, (band top, bottom), (media top, bottom)) for 'dupla' and 'split'.

        'split' puts the face on top; `invertido` moves it to the bottom (media on top).
        """
        if self.fundo == 'split':
            rosto, faixa = self.saida[1], self.topo - self.saida[1]
            midia = 1920 - self.topo
            if invertido:
                return midia + faixa, (midia, midia + faixa), (0, midia)
            return 0, (rosto, self.topo), (self.topo, 1920)
        return self.pos[1], (self.topo, self.pos[1]), (0, self.topo)

    @property
    def banda(self):
        return self.geometria()[1]

    @property
    def area_foto(self):
        return self.geometria()[2]


MOLDES = {
    'A': Molde('desfocado', 'blur', 810, (1080, 1440), (0, 300), legenda=Legenda(y=1560)),
    'B': Molde('cheio com barra', 'cheio', 608, (1080, 1920), barra=('0xC6F24E', 1904, 16),
               gancho='pilula', legenda=Legenda(y=1380)),
    'C': Molde('painel', 'cor', 1000, (1000, 1080), (40, 840), gancho='painel',
               legenda=Legenda(y=1640)),
    'D': Molde('cinema', 'blur', 1920, (1080, 608), (0, 656), gancho='cinema',
               legenda=Legenda(y=1420, tamanho=78)),
    'E': Molde('close', 'cheio', 486, (1080, 1920), altura=864, cy=0.35, gancho='caixa',
               legenda=Legenda(y=1420, tamanho=96, destaque='#FFD400', max_palavras=2)),
    'F': Molde('moldura', 'cor', 760, (900, 1280), (80, 390), cor_fundo='0xC6F24E', borda=10,
               gancho='manchete',
               legenda=Legenda(y=1540, tamanho=76)),
    'G': Molde('jornal', 'cor', 1080, (1080, 1080), (0, 700), cor_fundo='0xF4F1EA',
               gancho='jornal', legenda=Legenda(y=1620, tamanho=76)),
    'H': Molde('pop', 'cheio', 540, (1080, 1920), altura=960, cy=0.3, gancho='faixa',
               legenda=Legenda(y=1000, tamanho=132, destaque='#FFD400', max_palavras=1)),
    'I': Molde('minimal', 'cheio', 608, (1080, 1920), gancho='canto',
               legenda=Legenda(y=1520, tamanho=60, max_palavras=4, caixa=True)),
    'J': Molde('legendão', 'cor', 1080, (1080, 1080), (0, 0), barra=('0xC6F24E', 1080, 12),
               gancho='rodape', legenda=Legenda(y=1520, tamanho=118, max_palavras=2)),
    'K': Molde('empilhado', 'cheio', 608, (1080, 1920), zoom=1.15, gancho='contorno',
               legenda=Legenda(y=1120, tamanho=78, estilo='empilhado')),
    # top 760 px: the reel's image or the wide shot; 760-920: title band; below: the face
    'L': Molde('dupla', 'dupla', 933, (1080, 1000), (0, DUPLA_ROSTO), altura=864, cy=0.25,
               gancho='faixa_meio', legenda=Legenda(y=1720, tamanho=70)),
    'M': Molde('números', 'cheio', 547, (1080, 1920), altura=972, cy=0.3, gancho='contorno',
               legenda=Legenda(y=1540, tamanho=80, estilo='numeros')),
    # The three Brazilian "cortes" layouts, measured frame by frame, with our font and colours.
    # N: podcast cut. Face fills the screen; 2-3 condensed words under the chin, no title.
    'N': Molde('podcast', 'cheio', 563, (1080, 1920), altura=1000, cy=0.3, gancho='marca',
               legenda=Legenda(y=1460, tamanho=100, fonte='Bahnschrift', escala=80,
                               contorno=5)),
    # O: wide shot on top (0-920), title band (920-1095), the face below; no captions.
    'O': Molde('debate', 'dupla', 1131, (1080, 825), (0, 1095), altura=864, cy=0.2, topo=920,
               gancho='faixa_meio', legenda=None,
               faixa=('#111114', '#FFFFFF', '#C6F24E', '#C6F24E')),
    # P: the picture on top (0-768), title band (768-920), the face below; no captions.
    'P': Molde('manchete', 'dupla', 933, (1080, 1000), (0, 920), altura=864, cy=0.25, topo=768,
               gancho='faixa_meio', legenda=None,
               faixa=('#F4F1EA', '#111114', '#E63946', '#E63946')),
    # Q: the creator's own old "split": face on top (0-921), red band (921-1090), the
    # picture that illustrates the idea below (1090-1920; without one, the wide shot).
    'Q': Molde('split', 'split', 821, (1080, 921), altura=700, cy=0.1, topo=1090,
               gancho='faixa_meio',
               legenda=Legenda(y=880, y_baixo=1760, tamanho=72, destaque='#FFC21A',
                               max_palavras=2, fonte='Bahnschrift', escala=80, contorno=6),
               faixa=('#8A1712', '#FFFFFF', '#FFC21A', '#8A1712')),
}
LETRAS = tuple(MOLDES)
# R, S and T are scene templates: they are rendered by the scene compositor (cenas.py),
# not by the flat FFmpeg graph below; the A-Q templates stay untouched.
CENAS = ('R', 'S', 'T')


def molde(letra):
    try:
        return MOLDES[letra]
    except KeyError:
        raise ValueError(f'molde inválido: {letra!r}') from None


def crop_width(letra, height, width=None):
    largura = max(2, int(round(molde(letra).largura * float(height) / 1080.0)))
    return min(largura, int(width)) if width else largura


def crop_height(letra, height):
    return max(2, min(int(height), int(round(molde(letra).altura * float(height) / 1080.0))))


def background_width(height, width=None):
    """The 9:16 slice of the frame used for the blurred background."""
    largura = max(2, int(round(float(height) * 9 / 16)))
    return min(largura, int(width)) if width else largura


def select_expression(pieces, offset=0.0, seek=0.0):
    """`between()` terms relative to the camera seek, one per kept piece."""
    return '+'.join(
        f'between(t,{inicio - offset - seek:.3f},{fim - offset - seek:.3f})'
        for inicio, fim in pieces
    )


def filter_path(path):
    return str(path).replace('\\', '/').replace(':', '\\:').replace("'", "\\'")


def crop_tracks(letra, centers, width, height):
    """Crop-left tracks for every `crop` instance used by the template."""
    m = molde(letra)
    trilhas = {'rosto': crop_points(centers, crop_width(letra, height, width), width)}
    if m.fundo == 'blur':
        trilhas['fundo'] = crop_points(centers, background_width(height, width), width)
    return trilhas


def _camera(letra, width, height, cy=None):
    m = molde(letra)
    largura, altura = crop_width(letra, height, width), crop_height(letra, height)
    topo = int(round((height - altura) * (m.cy if cy is None else cy)))
    w, h = m.saida
    return f'crop@rosto={largura}:{altura}:0:{topo},scale={w}:{h}'


def zoom_expression(pieces):
    """`between()` terms, on the reel's own timeline, for every other kept piece."""
    termos, acumulado = [], 0.0
    for indice, (inicio, fim) in enumerate(pieces):
        duracao = fim - inicio
        if indice % 2:
            termos.append(f'between(t,{acumulado:.3f},{acumulado + duracao - 0.001:.3f})')
        acumulado += duracao
    return '+'.join(termos)


def _com_zoom(video, m, pieces):
    """Punch-in: a closer copy of the frame laid over it during every other piece."""
    expressao = zoom_expression(pieces)
    if m.zoom <= 1.0 or not expressao:
        return video
    w, h = 1080, 1920
    cw, ch = int(round(w / m.zoom / 2) * 2), int(round(h / m.zoom / 2) * 2)
    cx, cy = (w - cw) // 2, int((h - ch) * 0.3)
    return video[: -len('[quadro]')] + (
        f'[semz];[semz]split[z0][z1];'
        f'[z1]crop={cw}:{ch}:{cx}:{cy},scale={w}:{h}[perto];'
        f"[z0][perto]overlay=0:0:enable='{expressao}'[quadro]"
    )


def music_graph(duration, volume_db):
    """Voice + background track ducked by the voice (input 2 is the looped track)."""
    saida = max(0.0, duration - 1.5)
    return (
        f'aformat=sample_rates=48000:channel_layouts=stereo,asplit=2[voz][chave];'
        f'[2:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={volume_db:.1f}dB,'
        f'afade=t=in:d=0.6,afade=t=out:st={saida:.2f}:d=1.5[trilha];'
        # the music dips ~10 dB while there is voice and comes back in the pauses
        f'[trilha][chave]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=400[abaixada];'
        f'[voz][abaixada]amix=inputs=2:normalize=0:duration=first[aud]'
    )


def build_filter(letra, pieces, sendcmd_path, duration, width, height, ass_path,
                 offset=0.0, seek=0.0, musica_db=None, invertido=False, video_midia=None,
                 abertura=None, cy=None):
    """Assemble the whole `-filter_complex` string for one reel.

    `video_midia` is the input index of a looped clip for molde Q's media half; without
    it the half stays the background colour and the hook PNG brings the picture.

    `abertura` is the input index of a second, already-seeked copy of the camera: the
    first piece (the cold open, taken from later in the recording) plays from it and the
    other pieces follow from input 0, so the reel may open out of order.
    """
    m = molde(letra)
    comandos = f"sendcmd=f='{filter_path(sendcmd_path)}'"
    if abertura is None:
        selecao = select_expression(pieces, offset=offset, seek=seek)
        base = f"[0:v]select='{selecao}',setpts=N/FRAME_RATE/TB,hflip,{comandos}"
        audio = f"[0:a]aselect='{selecao}',asetpts=N/SR/TB"
    else:
        selecao = select_expression(pieces[1:], offset=offset, seek=seek)
        frase = pieces[0][1] - pieces[0][0]
        base = (
            f'[{abertura}:v]trim=duration={frase:.3f},setpts=PTS-STARTPTS[abv];'
            f"[0:v]select='{selecao}',setpts=N/FRAME_RATE/TB[corpov];"
            f'[abv][corpov]concat=n=2:v=1:a=0,hflip,{comandos}'
        )
        audio = (
            f'[{abertura}:a]atrim=duration={frase:.3f},asetpts=PTS-STARTPTS[aba];'
            f"[0:a]aselect='{selecao}',asetpts=N/SR/TB[corpoa];"
            f'[aba][corpoa]concat=n=2:v=0:a=1'
        )
    camera = _camera(letra, width, height, cy)
    x, y = m.pos

    if m.fundo == 'blur':
        video = (
            f"{base},split[a][b];"
            f"[a]crop@fundo={background_width(height, width)}:{height}:0:0,scale=1080:1920,"
            f'boxblur=30:3,eq=brightness=-0.25[fundo];'
            f"[b]{camera}[rosto];"
            f'[fundo][rosto]overlay={x}:{y}[quadro]'
        )
    elif m.fundo == 'cor':
        if m.borda:
            w, h = m.saida
            camera += f',pad={w + 2 * m.borda}:{h + 2 * m.borda}:{m.borda}:{m.borda}:black'
            x, y = x - m.borda, y - m.borda
        video = (
            f"{base},{camera}[sq];"
            f'color=c={m.cor_fundo}:s=1080x1920:r=30[bg];'
            f'[bg][sq]overlay={x}:{y}:shortest=1[quadro]'
        )
    elif m.fundo == 'dupla':
        video = (
            f"{base},split[a][b];"
            f'[a]scale=-2:{m.topo},crop=1080:{m.topo}[topo];'
            f"[b]{camera}[rosto];"
            f'color=c={m.cor_fundo}:s=1080x1920:r=30[bg];'
            f'[bg][topo]overlay=0:0:shortest=1[t1];[t1][rosto]overlay={x}:{y}[quadro]'
        )
    elif m.fundo == 'split':
        rosto_y, _, (midia_y, midia_fim) = m.geometria(invertido)
        altura = midia_fim - midia_y
        video = (
            f"{base},{camera}[rosto];"
            f'color=c={m.cor_fundo}:s=1080x1920:r=30[bg];'
            f'[bg][rosto]overlay=0:{rosto_y}:shortest=1[quadro]'
        )
        if video_midia is not None:
            video = video[: -len('[quadro]')] + (
                f'[t1];[{video_midia}:v]scale=1080:{altura}:force_original_aspect_ratio=increase,'
                f'crop=1080:{altura},setsar=1,fps=30[midia];'
                f'[t1][midia]overlay=0:{midia_y}:shortest=1[quadro]'
            )
    else:
        video = f"{base},{camera}[quadro]"

    video = _com_zoom(video, m, pieces)

    if m.barra:
        cor, barra_y, barra_h = m.barra
        video = video[: -len('[quadro]')] + (
            f'[semb];color=c={cor}:s=1080x{barra_h}:r=30[barra];'
            f"[semb][barra]overlay=x='-w+w*t/{duration:.2f}':y={barra_y}:shortest=1[quadro]"
        )

    return (
        f"{video};[quadro][1:v]overlay=0:0[g];[g]ass='{filter_path(ass_path)}'[v];"
        + audio
        + (',' + music_graph(duration, musica_db) if musica_db is not None else '[aud]')
    )
