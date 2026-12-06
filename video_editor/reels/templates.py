"""FFmpeg graphs for the three reel templates (A, B and C)."""
from .face import crop_points

# Crop widths measured at 1080 lines; scaled by the camera's height.
LARGURAS = {'A': 810, 'B': 608, 'C': 1000}
LARGURA_FUNDO_A = 608


def crop_width(molde, height):
    return max(2, int(round(LARGURAS[molde] * float(height) / 1080.0)))


def select_expression(pieces, offset=0.0, seek=0.0):
    """`between()` terms relative to the camera seek, one per kept piece."""
    return '+'.join(
        f'between(t,{inicio - offset - seek:.3f},{fim - offset - seek:.3f})'
        for inicio, fim in pieces
    )


def filter_path(path):
    return str(path).replace('\\', '/').replace(':', '\\:').replace("'", "\\'")


def crop_tracks(molde, centers, width, height):
    """Crop-left tracks for every `crop` instance used by the template."""
    if molde not in LARGURAS:
        raise ValueError(f'molde inválido: {molde!r}')
    if molde == 'A':
        fundo = crop_width('A', height) * LARGURA_FUNDO_A // LARGURAS['A']
        return {
            'fundo': crop_points(centers, fundo, width),
            'rosto': crop_points(centers, crop_width('A', height), width),
        }
    return {'rosto': crop_points(centers, crop_width(molde, height), width)}


def build_filter(molde, pieces, sendcmd_path, duration, width, height, ass_path,
                 offset=0.0, seek=0.0):
    """Assemble the whole `-filter_complex` string for one reel."""
    if molde not in LARGURAS:
        raise ValueError(f'molde inválido: {molde!r}')
    selecao = select_expression(pieces, offset=offset, seek=seek)
    comandos = f"sendcmd=f='{filter_path(sendcmd_path)}'"
    base = f"[0:v]select='{selecao}',setpts=N/FRAME_RATE/TB,hflip,{comandos}"

    if molde == 'A':
        fundo = crop_width('A', height) * LARGURA_FUNDO_A // LARGURAS['A']
        rosto = crop_width('A', height)
        video = (
            f"{base},split[a][b];"
            f"[a]crop@fundo={fundo}:{height}:0:0,scale=1080:1920,"
            f'boxblur=30:3,eq=brightness=-0.25[fundo];'
            f"[b]crop@rosto={rosto}:{height}:0:0,scale=1080:1440[rosto];"
            f'[fundo][rosto]overlay=0:300[quadro]'
        )
    elif molde == 'B':
        largura = crop_width('B', height)
        video = (
            f"{base},crop@rosto={largura}:{height}:0:0,scale=1080:1920[cheio];"
            f'color=c=0xC6F24E:s=1080x16:r=30[barra];'
            f"[cheio][barra]overlay=x='-w+w*t/{duration:.2f}':y=1904:shortest=1[quadro]"
        )
    else:
        largura = crop_width('C', height)
        video = (
            f"{base},crop@rosto={largura}:{height}:0:0,scale=1000:1080,"
            f'pad=1080:1080:40:0:black[sq];'
            f'color=c=0x08080A:s=1080x1920:r=30[bg];'
            f'[bg][sq]overlay=0:840:shortest=1[quadro]'
        )

    return (
        f"{video};[quadro][1:v]overlay=0:0[g];[g]ass='{filter_path(ass_path)}'[v];"
        f"[0:a]aselect='{selecao}',asetpts=N/SR/TB[aud]"
    )
