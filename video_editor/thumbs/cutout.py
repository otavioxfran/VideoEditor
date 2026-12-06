"""Recorte opcional da pessoa com rembg (u2net_human_seg) e maior blob da máscara."""
import cv2
import numpy as np
from PIL import Image

from video_editor.finishing import cutout as finishing_cutout


class CutoutUnavailable(RuntimeError):
    """rembg não está instalado; o render cai para o modo sem recorte."""


_SESSAO = None


def available():
    return finishing_cutout.available()


def _sessao():
    global _SESSAO
    if _SESSAO is None:
        from rembg import new_session
        _SESSAO = new_session('u2net_human_seg')
    return _SESSAO


def keep_largest_blob(alfa, limite=40):
    """Zera tudo menos o maior componente conectado da máscara (ruído do fundo)."""
    alfa = np.asarray(alfa)
    if alfa.ndim != 2:
        raise ValueError('a máscara precisa ser uma matriz 2D')
    binaria = (alfa > limite).astype(np.uint8)
    quantidade, rotulos, estatisticas, _ = cv2.connectedComponentsWithStats(binaria)
    if quantidade <= 1:
        return np.zeros_like(alfa)
    areas = estatisticas[1:, cv2.CC_STAT_AREA]
    maior = 1 + int(np.argmax(areas))
    resultado = np.zeros_like(alfa)
    resultado[rotulos == maior] = alfa[rotulos == maior]
    return resultado


def crop_to_content(imagem):
    """Recorta a imagem RGBA pela caixa do canal alfa."""
    if imagem.mode != 'RGBA':
        imagem = imagem.convert('RGBA')
    caixa = imagem.getchannel('A').point(lambda valor: 255 if valor > 40 else 0).getbbox()
    return imagem.crop(caixa) if caixa else imagem


def person_cutout(imagem):
    """Recorta a pessoa da imagem; levanta erro para o render usar o fallback."""
    if not available():
        raise CutoutUnavailable(
            'rembg não está instalado; use o modo sem recorte ou instale requirements-rembg.txt'
        )
    from rembg import remove

    try:
        recortada = remove(
            imagem.convert('RGB'), session=_sessao(), post_process_mask=True
        )
    except Exception as exc:  # rembg pode falhar ao baixar/carregar o modelo
        raise CutoutUnavailable(f'falha no recorte com rembg: {exc}') from exc
    rgba = recortada.convert('RGBA') if isinstance(recortada, Image.Image) else None
    if rgba is None:
        raise CutoutUnavailable('rembg não devolveu uma imagem')
    alfa = np.array(rgba.getchannel('A'))
    maior = keep_largest_blob(alfa)
    if not maior.any():
        raise CutoutUnavailable('rembg não encontrou nenhuma pessoa no quadro')
    rgba.putalpha(Image.fromarray(maior))
    return crop_to_content(rgba)
