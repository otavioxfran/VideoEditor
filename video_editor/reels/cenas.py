"""Scene compositor for moldes R, S and T (the reels engine).

The camera is cut once to a high-quality 1920x1080 30 fps intermediate and the voice to
a 48 kHz WAV; frames are then composed one by one with numpy/cv2 and sent as rawvideo
to FFmpeg (captions burned as ASS in that final encode). Audio is mixed separately:
the voice stays untouched (only a single final gain) and the track gets an EQ, sidechain
ducking by the voice and the same final gain to -16 LUFS / -1.5 dBTP.
"""
import bisect
import json
import math
import os
import queue
import re
import subprocess
import tempfile
import threading
import wave
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from video_editor import encoding, media
from video_editor.observabilidade import etapa

from . import temas
from .captions import _segments, ass_time, build_ass, group_words
from .face import detect_centers, smooth_centers
from .render import camera_samples
from .spec import ReelError, VIDEO_EXTENSIONS
from .templates import filter_path, select_expression
from .timeline import total_duration

FPS = 30
W, H = 1080, 1920
FS = 48000
SAMPLES_PER_FRAME = FS // FPS
DETECCAO_LARGURA = 640  # face detection runs on a 640x360 copy of the cut camera
TITLE_Y = 845
ENQUADRE_PADRAO = 0.35
TOPO_SEGURO_FRACAO = 0.02  # keep the crop top inside the top 2% so the head top never leaves
FIGURINHA_LADO = 460  # largest side of a sticker (T)

# Destaque gigante ("carimbo") e etiqueta da cena (RT8)
DESTAQUE_TAMANHO = 230
DESTAQUE_LARGURA_MAX = 0.86
DESTAQUE_CONTORNO = 14
DESTAQUE_SOMBRA = 8
DESTAQUE_SUB_TAMANHO = 70
DESTAQUE_SUB_CONTORNO = 8
DESTAQUE_ROTACAO = -5.0
DESTAQUE_TREMOR_PX = 6
DESTAQUE_QUADROS_SAIDA = 3
DESTAQUE_CORES = {
    'vermelho': '#FF2D2D',
    'amarelo': '#FFE600',
    'verde': '#39FF14',
    'branco': '#FFFFFF',
}
ETIQUETA_TAMANHO = 54
ETIQUETA_MARGEM = 36
ETIQUETA_RAIO = 18
ETIQUETA_OPACIDADE = 0.75
ETIQUETA_QUADROS = 6
ASSUNTO_Y = 150.0  # centre y of the fixed subject band (clear of the app top)
ASSUNTO_ETIQUETA_Y = 215  # top scene label never touches the subject band

# S "comparação" monitor geometry (screens are 16:9, frame is 14 px around them)
MONITOR_X = 50
MONITOR_W = 980
MONITOR_H = 551
MONITOR_1_Y = 230
MONITOR_2_Y = 945
FRAME_BORDA = 14
FRAME_X = MONITOR_X - FRAME_BORDA  # 36
FRAME_W = MONITOR_W + 2 * FRAME_BORDA  # 1008
FRAME_H = MONITOR_H + 2 * FRAME_BORDA  # 579
FRAME_PE = 24
SCREEN_MARGIN = 28
LABEL_TAMANHO = 96
LABEL_CONTORNO = 8
SEAL_TAMANHO = 60
SEAL_RAIO = 12
SEAL_PAD_X = 30
SCREEN_GAP = 24
# second monitor slide-in region (screen + frame + foot + 60 px rise)
ROI_X, ROI_Y, ROI_W, ROI_H = FRAME_X, MONITOR_2_Y - FRAME_BORDA, FRAME_W, FRAME_H + FRAME_PE + 60

# T flash colours (#E8762B -> #FFF6E0)
FLASH_LARANJA = (232, 118, 43)
FLASH_CREME = (255, 246, 224)
FLASH_MAX = 0.92

# whip pan (S)
WHIP_MAX_SHIFT = 420
WHIP_BLUR = 41

try:
    from scipy import signal as _signal
    from scipy.io import wavfile as _wavfile
except Exception:  # pragma: no cover - only used by the music path
    _signal = None
    _wavfile = None


# --------------------------------------------------------------------------- pure helpers


def easing(p):
    """Smoothstep easing clamped to [0, 1]."""
    p = min(1.0, max(0.0, float(p)))
    return p * p * (3.0 - 2.0 * p)


def escala_gancho(quadro, frames=6):
    """Text pop of the visual hook: 0.6 -> 1.05 -> 1.0 in `frames` frames."""
    q = float(quadro)
    total = max(2, int(frames))
    if q <= 0:
        return 0.6
    if q >= total - 1:
        return 1.0
    pico = max(1.0, (total - 2) / 2.0)  # 6 frames: peak on frame 2 (1.05)
    if q <= pico:
        return 0.6 + (1.05 - 0.6) * (q / pico)
    return 1.05 + (1.0 - 1.05) * ((q - pico) / (total - 1 - pico))


SOCO_QUADROS = 6
SOCO_FIM_TEMPO = SOCO_QUADROS / float(FPS)
# Soco de entrada (quadro -> (escala, sigma do GaussianBlur)); 0-2 e 6+ são normais.
SOCO_CURVA = {
    3: (1.16, 7.0),
    4: (1.10, 3.5),
    5: (1.04, 1.0),
}


def parametros_soco(quadro):
    """(escala, sigma) do soco de abertura para o quadro `quadro` (30 fps)."""
    return SOCO_CURVA.get(int(quadro), (1.0, 0.0))


def aplicar_soco(frame, escala=1.0, sigma=0.0, centro=(0.5, 0.5)):
    """Zoom + GaussianBlur sobre o quadro composto inteiro em torno de `centro` (0-1)."""
    escala = float(escala)
    sigma = float(sigma)
    if escala <= 1.0 + 1e-9 and sigma <= 1e-6:
        return frame
    saida = frame
    if escala > 1.0 + 1e-9:
        h, w = saida.shape[:2]
        cx = min(1.0, max(0.0, float(centro[0]))) * float(w)
        cy = min(1.0, max(0.0, float(centro[1]))) * float(h)
        inv = 1.0 / escala
        matriz = np.float32([[inv, 0.0, cx - cx * inv],
                             [0.0, inv, cy - cy * inv]])
        saida = cv2.warpAffine(saida, matriz, (w, h), flags=cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_REPLICATE)
    if sigma > 1e-6:
        saida = cv2.GaussianBlur(saida, (0, 0), sigmaX=sigma, sigmaY=sigma)
    return saida


def _cor_rgb(hex_color):
    valor = str(hex_color).lstrip('#')
    return (int(valor[0:2], 16), int(valor[2:4], 16), int(valor[4:6], 16))


def _asset_legenda_soco(partes, fonte_arquivo, variacao, tamanho, contorno, escala):
    """RGBA asset for one caption event, matching the scene-template ASS typography."""
    fonte = _fonte(fonte_arquivo, int(tamanho), variacao)
    espaco = float(fonte.getlength(' '))
    larguras = [float(fonte.getlength(texto)) for texto, _ in partes]
    largura = max(1, int(math.ceil(sum(larguras) + espaco * max(0, len(partes) - 1))))
    altura = int(round(float(tamanho) * 1.35))
    pad = int(contorno) + 4
    imagem = Image.new('RGBA', (largura + 2 * pad, altura + 2 * pad), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    x = float(pad)
    cy = (altura + 2 * pad) / 2.0
    for (texto, cor), larg in zip(partes, larguras):
        desenho.text((x, cy), texto, font=fonte, fill=_cor_rgb(cor) + (255,),
                     anchor='lm', stroke_width=int(contorno),
                     stroke_fill=(0, 0, 0, 255))
        x += larg + espaco
    if abs(float(escala) - 100.0) > 1e-3:
        fator = float(escala) / 100.0
        novo_w = max(1, int(round(imagem.width * fator)))
        imagem = imagem.resize((novo_w, imagem.height), Image.LANCZOS)
    return _asset_rgba(imagem)


def _recortar_ass_inicio(ass_path, corte=SOCO_FIM_TEMPO):
    """Remove/limita eventos do ASS antes de `corte` (já desenhados no quadro composto)."""
    caminho = Path(ass_path)
    try:
        linhas = caminho.read_text(encoding='utf-8').splitlines()
    except OSError:
        return caminho

    def _segundos(texto):
        h, m, s = texto.split(':')
        return int(h) * 3600 + int(m) * 60 + float(s)

    saida = []
    for linha in linhas:
        if linha.startswith('Dialogue:'):
            partes = linha.split(',', 9)
            if len(partes) == 10:
                inicio = _segundos(partes[1])
                fim = _segundos(partes[2])
                if fim <= corte + 1e-9:
                    continue
                if inicio < corte:
                    partes[1] = ass_time(corte)
                    linha = ','.join(partes)
        saida.append(linha)
    caminho.write_text('\n'.join(saida) + ('\n' if saida else ''), encoding='utf-8')
    return caminho


def _palavras_apos_gancho(palavras, ate):
    """Hide captions spoken during the visual hook (clip a word crossing `ate`)."""
    ate = float(ate or 0.0)
    if ate <= 0:
        return [dict(p) for p in (palavras or [])]
    saida = []
    for palavra in palavras or []:
        inicio = float(palavra.get('s', 0.0))
        fim = float(palavra.get('e', inicio))
        if fim <= ate + 1e-6:
            continue
        if palavra.get('t') is None:
            continue
        copia = dict(palavra)
        if inicio < ate:
            copia['s'] = ate
        if float(copia.get('e', copia['s'])) > float(copia['s']) + 1e-6:
            saida.append(copia)
    return saida


def prender_cortes_cenas(cenas, palavras, duracao=None, base=0.0, max_dist=0.35,
                         min_duracao=0.6):
    """Move each scene `ate` to the nearest word start within ±0.35 s.

    Never creates a scene shorter than 0.6 s. `base` is the offset of the first scene in
    the reel timeline (the visual hook duration, when present). The last scene's `ate` is
    left alone (the reel duration extends/cuts it).
    """
    cenas = list(cenas or [])
    if not cenas or not palavras:
        return cenas
    base = float(base)
    starts = []
    for palavra in palavras:
        try:
            valor = float(palavra.get('s'))
        except (TypeError, ValueError):
            continue
        if math.isfinite(valor):
            starts.append(valor)
    starts.sort()
    if not starts:
        return cenas
    fim_global = (base + float(duracao)) if duracao is not None else None
    aten = [float(cena.ate) for cena in cenas]
    total_fronteiras = len(cenas) - 1
    if total_fronteiras <= 0:
        return cenas
    minimo = float(min_duracao)
    opcoes = []
    for indice in range(total_fronteiras):
        alvo = base + aten[indice]
        candidatos = {}
        for inicio in starts:
            if abs(inicio - alvo) <= float(max_dist) + 1e-9:
                candidatos[round(inicio, 9)] = (inicio, True)
        if not any(abs(inicio - alvo) <= 1e-9 for inicio, _ in candidatos.values()):
            candidatos[('original', indice)] = (alvo, False)
        lista = sorted(candidatos.values(),
                       key=lambda item: (abs(item[0] - alvo), item[0], not item[1]))
        opcoes.append((alvo, lista))
    # Dynamic programming over the scene boundaries: each boundary goes to the nearest
    # word start within ±max_dist while every scene stays >= min_duracao.
    dp = {None: (0.0, [])}
    for indice, (alvo, lista) in enumerate(opcoes):
        novo = {}
        for anterior, (custo, caminho) in dp.items():
            base_anterior = base if anterior is None else anterior
            for candidato, eh_palavra in lista:
                if candidato - base_anterior < minimo - 1e-9:
                    continue
                if (indice == total_fronteiras - 1 and fim_global is not None
                        and fim_global - candidato < minimo - 1e-9):
                    continue
                # keeping the original position is a fallback, not a first choice
                penalidade = 0.0 if eh_palavra else 1000.0
                novo_custo = custo + abs(candidato - alvo) + penalidade
                atual = novo.get(candidato)
                if atual is None or novo_custo < atual[0] - 1e-12:
                    novo[candidato] = (novo_custo, caminho + [candidato])
        if not novo:
            return list(cenas)
        dp = novo
    melhor = min(dp.values(), key=lambda item: (item[0], item[1]))
    caminho = melhor[1]
    for indice, valor in enumerate(caminho):
        aten[indice] = float(valor) - base
    return [cena.model_copy(update={'ate': aten[i]}) for i, cena in enumerate(cenas)]


# public alias with the reel field's name
prender_cortes = prender_cortes_cenas


def escala_carimbo(quadro):
    """Scale of the stamp entrance on frames 0-4: 1.7 -> 0.94 -> 1.0."""
    q = float(quadro)
    if q <= 0:
        return 1.7
    if q <= 2:
        return 1.7 + (0.94 - 1.7) * (q / 2.0)
    if q <= 4:
        return 0.94 + (1.0 - 0.94) * ((q - 2.0) / 2.0)
    return 1.0


def tremor_carimbo(quadro):
    """Deterministic ±6 px shake on frames 3-6 of the stamp entrance."""
    q = int(quadro)
    if q == 3:
        return (DESTAQUE_TREMOR_PX, 0)
    if q == 4:
        return (-DESTAQUE_TREMOR_PX, 0)
    if q == 5:
        return (0, DESTAQUE_TREMOR_PX)
    if q == 6:
        return (0, -DESTAQUE_TREMOR_PX)
    return (0, 0)


def opacidade_carimbo(t, ate, fps=FPS):
    """Stamp exit opacity: fades over the last 3 frames before `ate`."""
    restante = float(ate) - float(t)
    if restante <= 0:
        return 0.0
    total = float(DESTAQUE_QUADROS_SAIDA) / float(fps)
    if restante >= total - 1e-9:
        return 1.0
    return max(0.0, min(1.0, restante / total))


def estado_destaque(t, de, ate, fps=FPS):
    """(escala, dx, dy, opacidade, quadro_local) of a stamp at time `t`, or None."""
    t, de, ate = float(t), float(de), float(ate)
    if t < de - 1e-6 or t >= ate - 1e-6:
        return None
    opacidade = opacidade_carimbo(t, ate, fps)
    if opacidade <= 1e-4:
        return None
    quadro = int(math.floor((t - de) * float(fps) + 1e-6))
    dx, dy = tremor_carimbo(quadro)
    return escala_carimbo(quadro), dx, dy, opacidade, quadro


# aliases used by callers/tests
escala_destaque = escala_carimbo
tremor_destaque = tremor_carimbo
opacidade_destaque = opacidade_carimbo


def posicao_destaque(molde, tipo_cena, posicoes=None):
    """Centre (x, y) of the giant stamp for the active scene/media area."""
    posicoes = posicoes or _posicoes_legenda(molde)
    if tipo_cena == 'rosto':
        return (W / 2.0, float(posicoes.get('rosto', 1500)) - 260.0)
    if molde == 'T' and tipo_cena == 'dividida':
        return (W / 2.0, 1440.0)  # centre of the bottom half (960-1920)
    if molde == 'R' and tipo_cena == 'dividida':
        return (W / 2.0, (845.0 + H) / 2.0)  # centre of the media area (845-1920)
    if molde == 'S' and tipo_cena == 'tela':
        return (W / 2.0, 1380.0)  # below the S caption (y 900)
    return (W / 2.0, H / 2.0)  # tela / comparison / S: centre of the screen


def _media_y0(molde, tipo_cena):
    """Top y of the media area of a scene (for the corner label)."""
    if molde == 'R' and tipo_cena == 'dividida':
        return 845.0
    if molde == 'T' and tipo_cena == 'dividida':
        return 960.0
    return 0.0


def posicao_etiqueta(molde, tipo_cena, largura, t, inicio=0.0, fps=FPS,
                     com_assunto=False):
    """Top-left (x, y) of the scene pill: slides in from the left in 6 frames."""
    largura = float(largura)
    p = (float(t) - float(inicio)) * float(fps) / float(ETIQUETA_QUADROS)
    p = min(1.0, max(0.0, p))
    x = -largura + (ETIQUETA_MARGEM + largura) * easing(p)
    y = _media_y0(molde, tipo_cena) + ETIQUETA_MARGEM
    if com_assunto and _media_y0(molde, tipo_cena) <= 0.0:
        y = max(y, float(ASSUNTO_ETIQUETA_Y))
    return int(round(x)), int(round(y))


def faixas_cenas(cenas, duracao):
    """Actual intervals [(inicio, fim, indice)] of the scenes for the reel's duration.

    The last scene is extended or cut to the end of the reel; scenes that start after the
    end are dropped.
    """
    duracao = float(duracao)
    if not cenas or duracao <= 0:
        return []
    resultado = []
    inicio = 0.0
    total = len(cenas)
    for indice, cena in enumerate(cenas):
        ate = float(cena.ate)
        fim = duracao if indice == total - 1 else min(ate, duracao)
        if indice == total - 1:
            fim = duracao
        if fim > inicio + 1e-9:
            resultado.append((inicio, fim, indice))
        inicio = ate
        if inicio >= duracao - 1e-9 and indice < total - 1:
            break
    return resultado


def faixa_no_instante(faixas, t):
    """The interval tuple containing time `t` (clamped to the first/last scene)."""
    if not faixas:
        raise ValueError('nenhuma cena')
    for faixa in faixas:
        if float(t) < faixa[1] - 1e-9:
            return faixa
    return faixas[-1]


def cena_no_instante(cenas, t, duracao):
    """The Cena active at time `t` (last scene at/after the end)."""
    faixas = faixas_cenas(cenas, duracao)
    if not faixas:
        raise ValueError('nenhuma cena')
    return cenas[faixa_no_instante(faixas, t)[2]]


def retangulo_rosto(centro_x, largura_frame, altura_frame, out_w, out_h, altura_base,
                    enquadre=ENQUADRE_PADRAO, zoom=1.0):
    """Crop rectangle (x0, y0, x1, y1) preserving the output aspect ratio.

    Follows the smoothed x centre, keeps the crop inside the camera frame and uses
    `enquadre` (0 top, 1 bottom) to place it vertically. The crop is never stretched.
    """
    fw, fh = float(largura_frame), float(altura_frame)
    out_w, out_h = float(out_w), float(out_h)
    enq = ENQUADRE_PADRAO if enquadre is None else min(1.0, max(0.0, float(enquadre)))
    zoom = max(0.01, float(zoom))
    ch = max(2.0, min(fh, float(altura_base) / zoom))
    cw = ch * out_w / out_h
    if cw > fw:
        cw = fw
        ch = cw * out_h / out_w
        if ch > fh:
            ch = fh
            cw = ch * out_w / out_h
    chi = max(2, min(int(round(fh)), int(round(ch))))
    cwi = max(2, min(int(round(fw)), int(round(chi * out_w / out_h))))
    if cwi > fw:
        cwi = int(round(fw))
        chi = max(2, min(int(round(fh)), int(round(cwi * out_h / out_w))))
    esquerda = min(max(float(centro_x) - cwi / 2.0, 0.0), max(0.0, fw - cwi))
    desejado = min(max((fh - chi) * enq, 0.0), max(0.0, fh - chi))
    # `enquadre` still moves the crop down, but never enough to cut the top of the head:
    # the crop top stays within the safe top band of the camera frame.
    topo = min(desejado, TOPO_SEGURO_FRACAO * fh)
    x0, y0 = int(round(esquerda)), int(round(topo))
    x0 = max(0, min(x0, int(fw) - cwi))
    y0 = max(0, min(y0, int(fh) - chi))
    return x0, y0, x0 + cwi, y0 + chi


def recortar_rosto(frame, centro_x, out_w, out_h, altura_base, enquadre=ENQUADRE_PADRAO,
                   zoom=1.0):
    fh, fw = frame.shape[:2]
    x0, y0, x1, y1 = retangulo_rosto(centro_x, fw, fh, out_w, out_h, altura_base,
                                     enquadre, zoom)
    roi = frame[y0:y1, x0:x1]
    return cv2.resize(roi, (int(out_w), int(out_h)), interpolation=cv2.INTER_LINEAR)


def recortar_midia(frame, out_w, out_h, zoom=1.0, foco=(0.5, 0.5)):
    """Cover the output rectangle with the media, optional zoom around `foco`."""
    sh, sw = frame.shape[:2]
    alvo = float(out_w) / float(out_h)
    fonte = float(sw) / float(sh)
    if fonte > alvo:
        base_h = float(sh)
        base_w = base_h * alvo
    else:
        base_w = float(sw)
        base_h = base_w / alvo
    zoom = max(0.05, float(zoom))
    cw, ch = base_w / zoom, base_h / zoom
    if cw > sw:
        cw, ch = float(sw), float(sw) / alvo
    if ch > sh:
        ch, cw = float(sh), float(sh) * alvo
    fx = min(1.0, max(0.0, float(foco[0])))
    fy = min(1.0, max(0.0, float(foco[1])))
    cx = min(max(fx * sw, cw / 2.0), sw - cw / 2.0) if cw < sw else sw / 2.0
    cy = min(max(fy * sh, ch / 2.0), sh - ch / 2.0) if ch < sh else sh / 2.0
    x0 = min(max(0, int(round(cx - cw / 2.0))), max(0, sw - 1))
    y0 = min(max(0, int(round(cy - ch / 2.0))), max(0, sh - 1))
    x1 = min(sw, max(x0 + 1, int(round(x0 + cw))))
    y1 = min(sh, max(y0 + 1, int(round(y0 + ch))))
    roi = frame[y0:y1, x0:x1]
    interp = cv2.INTER_AREA if (x1 - x0) > int(out_w) or (y1 - y0) > int(out_h) else cv2.INTER_LINEAR
    return cv2.resize(roi, (int(out_w), int(out_h)), interpolation=interp)


def _geometria_master(largura_frame, altura_frame, out_w, out_h, foco, zoom_max):
    """Source rectangle and master dimensions for a cover master at `zoom_max`."""
    sh, sw = int(altura_frame), int(largura_frame)
    alvo = float(out_w) / float(out_h)
    fonte = float(sw) / float(sh)
    if fonte > alvo:
        base_h = float(sh)
        base_w = base_h * alvo
    else:
        base_w = float(sw)
        base_h = base_w / alvo
    fx = min(1.0, max(0.0, float(foco[0])))
    fy = min(1.0, max(0.0, float(foco[1])))
    cx = min(max(fx * sw, base_w / 2.0), sw - base_w / 2.0) if base_w < sw else sw / 2.0
    cy = min(max(fy * sh, base_h / 2.0), sh - base_h / 2.0) if base_h < sh else sh / 2.0
    x0 = min(max(0, int(round(cx - base_w / 2.0))), max(0, sw - 1))
    y0 = min(max(0, int(round(cy - base_h / 2.0))), max(0, sh - 1))
    x1 = min(sw, max(x0 + 1, int(round(x0 + base_w))))
    y1 = min(sh, max(y0 + 1, int(round(y0 + base_h))))
    mw = max(1, int(round(float(out_w) * float(zoom_max))))
    mh = max(1, int(round(float(out_h) * float(zoom_max))))
    return dict(x0=x0, y0=y0, x1=x1, y1=y1, mw=mw, mh=mh,
                base_w=base_w, base_h=base_h)


def preparar_master(frame, out_w, out_h, foco, zoom_max):
    """Resize a still image once to a master cover at `zoom_max` resolution.

    The master keeps the z=1 cover crop (with `foco`) and its source rectangle; later zoom
    frames sample this master instead of resizing the original picture every frame.
    """
    sh, sw = frame.shape[:2]
    geo = _geometria_master(sw, sh, out_w, out_h, foco, zoom_max)
    x0, y0, x1, y1 = geo['x0'], geo['y0'], geo['x1'], geo['y1']
    roi = frame[y0:y1, x0:x1]
    mw, mh = geo['mw'], geo['mh']
    interp = cv2.INTER_AREA if (x1 - x0) > mw or (y1 - y0) > mh else cv2.INTER_LINEAR
    master = cv2.resize(roi, (mw, mh), interpolation=interp)
    return dict(imagem=master, x0=float(x0), y0=float(y0),
                cw=float(x1 - x0), ch=float(y1 - y0), sw=float(sw), sh=float(sh),
                base_w=geo['base_w'], base_h=geo['base_h'], out_w=float(out_w),
                out_h=float(out_h), zoom_max=float(zoom_max))


def aplicar_corte(frame, corte):
    """Crop letterbox bars (fractions x0, y0, x1, y1) before framing."""
    if not corte:
        return frame
    h, w = frame.shape[:2]
    x0 = max(0, min(w - 1, int(round(float(corte[0]) * w))))
    y0 = max(0, min(h - 1, int(round(float(corte[1]) * h))))
    x1 = max(x0 + 1, min(w, int(round(float(corte[2]) * w))))
    y1 = max(y0 + 1, min(h, int(round(float(corte[3]) * h))))
    return frame[y0:y1, x0:x1]


def recortar_master(master, zoom=1.0, foco=(0.5, 0.5)):
    """Zoom frame from a pre-resized master with a single affine warp (keeps aspect)."""
    sw, sh = master['sw'], master['sh']
    out_w, out_h = int(master['out_w']), int(master['out_h'])
    alvo = float(out_w) / float(out_h)
    zoom = max(0.05, float(zoom))
    cw, ch = master['base_w'] / zoom, master['base_h'] / zoom
    if cw > sw:
        cw, ch = sw, sw / alvo
    if ch > sh:
        ch, cw = sh, sh * alvo
    fx = min(1.0, max(0.0, float(foco[0])))
    fy = min(1.0, max(0.0, float(foco[1])))
    cx = min(max(fx * sw, cw / 2.0), sw - cw / 2.0) if cw < sw else sw / 2.0
    cy = min(max(fy * sh, ch / 2.0), sh - ch / 2.0) if ch < sh else sh / 2.0
    mw = float(master['imagem'].shape[1])
    mh = float(master['imagem'].shape[0])
    sx = mw / max(1.0, master['cw'])
    sy = mh / max(1.0, master['ch'])
    passo_x = (cw / out_w) * sx
    passo_y = (ch / out_h) * sy
    mx = (cx - cw / 2.0 - master['x0']) * sx + 0.5 * passo_x - 0.5
    my = (cy - ch / 2.0 - master['y0']) * sy + 0.5 * passo_y - 0.5
    matriz = np.float32([[passo_x, 0.0, mx], [0.0, passo_y, my]])
    return cv2.warpAffine(master['imagem'], matriz, (out_w, out_h),
                          flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)


def whip_params(indice, quadro_corte):
    """Whip pan parameters for frame `indice` around cut frame `quadro_corte`.

    Returns (lado, progresso, deslocamento_x, largura_desfoque) for the 3 outgoing
    frames before the cut and the 3 incoming frames from the cut onward, or None.
    """
    inicio = int(quadro_corte) - 3
    if indice < inicio or indice > int(quadro_corte) + 2:
        return None
    if indice < int(quadro_corte):
        p = (indice - inicio + 1) / 3.0
        e = easing(p)
        deslocamento = -int(round(WHIP_MAX_SHIFT * e))
        desfoque = 1 + int(round((WHIP_BLUR - 1) * e))
        lado = 'sai'
    else:
        p = (indice - int(quadro_corte) + 1) / 3.0
        e = easing(p)
        deslocamento = int(round(WHIP_MAX_SHIFT * (1.0 - e)))
        desfoque = 1 + int(round((WHIP_BLUR - 1) * (1.0 - e)))
        lado = 'entra'
    if desfoque % 2 == 0:
        desfoque += 1
    return lado, p, deslocamento, desfoque


def aplicar_whip(frame, params):
    """Apply horizontal whip pan (eased shift, horizontal motion blur, mirrored border)."""
    if not params:
        return frame
    _, _, deslocamento, desfoque = params
    saida = frame
    if deslocamento:
        h, w = saida.shape[:2]
        matriz = np.float32([[1, 0, float(deslocamento)], [0, 1, 0]])
        saida = cv2.warpAffine(saida, matriz, (w, h), flags=cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_REFLECT_101)
    if desfoque > 1:
        saida = cv2.blur(saida, (int(desfoque), 1))
    return saida


def flash_clarao(indice, quadro_corte):
    """T's 8-frame warm flash around a cut: (alpha, (r, g, b)) or None."""
    j = int(indice) - (int(quadro_corte) - 4)
    if j < 0 or j > 7:
        return None
    u = (j + 0.5) / 8.0
    alpha = FLASH_MAX * math.sin(math.pi * u)
    fator = 1.0 - abs(2.0 * u - 1.0)
    rgb = tuple(int(round(a + (b - a) * fator)) for a, b in zip(FLASH_LARANJA, FLASH_CREME))
    return alpha, rgb


def aplicar_clarao(frame, info):
    if not info:
        return frame
    alpha, (r, g, b) = info
    if alpha <= 0:
        return frame
    cor = np.array((b, g, r), dtype=np.float32)
    saida = frame.astype(np.float32) * (1.0 - alpha) + cor * alpha
    return np.clip(saida, 0, 255).astype(np.uint8)


def escala_figurinha(t, de, ate, fps=FPS):
    """Sticker scale: 0 at `de`, 0 -> 1.12 -> 1.0 in 6 frames; exits in 4 frames."""
    t, de, ate = float(t), float(de), float(ate)
    if t < de or t >= ate:
        return 0.0
    p_in = (t - de) * fps / 6.0
    if p_in <= 0:
        entrada = 0.0
    elif p_in < 0.5:
        entrada = 1.12 * (p_in / 0.5)
    elif p_in < 1.0:
        entrada = 1.12 - 0.12 * ((p_in - 0.5) / 0.5)
    else:
        entrada = 1.0
    p_out = (ate - t) * fps / 4.0
    saida = min(1.0, max(0.0, p_out))
    return max(0.0, entrada * saida)


def escala_pop(quadro_local, inicio=8, duracao=12.0):
    """Scale pop for the second seal (0 -> 1.15 -> 1.0)."""
    p = (float(quadro_local) - float(inicio)) / float(duracao)
    if p <= 0:
        return 0.0
    if p >= 1:
        return 1.0
    if p < 0.4:
        return 1.15 * easing(p / 0.4)
    return 1.15 - 0.15 * easing((p - 0.4) / 0.6)


def zoom_rosto(molde, ordinal, prog=0.0):
    """Face zoom at scene progress `prog` (0..1): S 1.00-1.04 / even 1.06-1.10; T 1.04-1.08."""
    prog = min(1.0, max(0.0, float(prog)))
    if molde == 'S':
        z0, z1 = (1.06, 1.10) if int(ordinal) % 2 == 0 else (1.00, 1.04)
        return z0 + (z1 - z0) * prog
    return 1.04 + 0.04 * prog


def centro_figurinha(tipo_cena, altura_limite, posicoes, tamanho_legenda, contorno_legenda):
    """Sticker centre y: 1310 in `dividida` (>=40 px below caption), 1250 elsewhere, never
    covering the caption of that scene."""
    y = float(posicoes.get(tipo_cena, 1500))
    meia = 0.5 * float(tamanho_legenda) + float(contorno_legenda) + 2.0
    if tipo_cena == 'dividida':
        return max(1310.0, (y + meia) + 40.0 + float(altura_limite) / 2.0)
    return min(1250.0, (y - meia) - 12.0 - float(altura_limite) / 2.0)


# --------------------------------------------------------------------------- assets (PIL)


_FONTES = (
    lambda: Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts',
    lambda: Path('/usr/share/fonts/truetype/dejavu'),
)


def tem_fontes_windows():
    """True when the caption fonts are the real ones, not a fallback."""
    return all((_FONTES[0]() / nome).is_file() for nome in ('bahnschrift.ttf', 'seguibli.ttf'))


@lru_cache(maxsize=256)
def _fonte(arquivo, tamanho, variacao=None):
    for pasta in _FONTES:
        caminho = pasta() / arquivo
        if caminho.is_file():
            try:
                fonte = ImageFont.truetype(str(caminho), int(tamanho))
                if variacao:
                    try:
                        fonte.set_variation_by_name(variacao)
                    except Exception:
                        pass
                return fonte
            except OSError:
                continue
    return ImageFont.load_default(size=int(tamanho))


def _texto_asset(texto, arquivo, tamanho, fill=(255, 255, 255, 255),
                 stroke=0, stroke_fill=(0, 0, 0, 255), variacao=None):
    fonte = _fonte(arquivo, tamanho, variacao)
    dummy = Image.new('RGBA', (1, 1))
    bbox = ImageDraw.Draw(dummy).textbbox((0, 0), texto, font=fonte, stroke_width=stroke)
    largura = max(1, bbox[2] - bbox[0])
    altura = max(1, bbox[3] - bbox[1])
    pad = int(stroke) + 2
    imagem = Image.new('RGBA', (largura + 2 * pad, altura + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(imagem).text(
        (pad - bbox[0], pad - bbox[1]), texto, font=fonte, fill=fill,
        stroke_width=int(stroke), stroke_fill=stroke_fill,
    )
    return imagem


@lru_cache(maxsize=32)
def _asset_texto_gancho(texto, molde):
    """Giant uppercase hook text: caption font, up to 2 lines, <=90% width, yellow/black."""
    texto = ' '.join(str(texto or '').strip().upper().split()) if '\n' not in str(texto or '') \
        else str(texto).strip().upper()
    if not texto:
        return None
    if molde == 'S':
        arquivo, variacao = 'bahnschrift.ttf', 'Bold'
    else:
        arquivo, variacao = 'seguibli.ttf', None
    limite = W * 0.90
    linhas = [linha.strip() for linha in texto.splitlines() if linha.strip()][:2]
    if not linhas:
        return None
    tamanho = 170

    def largura_maxima(ls, tam):
        fonte = _fonte(arquivo, tam, variacao)
        stroke = max(8, int(round(tam * 0.09)))
        return max(fonte.getlength(linha) for linha in ls) + 2 * stroke + 8

    if len(linhas) == 1 and largura_maxima(linhas, tamanho) > limite:
        linhas = _dividir_em_duas(linhas[0])
    while tamanho > 40 and largura_maxima(linhas, tamanho) > limite:
        tamanho -= 2
    fonte = _fonte(arquivo, tamanho, variacao)
    stroke = max(8, int(round(tamanho * 0.09)))
    altura_linha = int(round(tamanho * 1.06))
    largura_texto = max(fonte.getlength(linha) for linha in linhas)
    largura = int(math.ceil(largura_texto)) + 2 * stroke + 8
    altura = altura_linha * len(linhas) + 2 * stroke + 8
    imagem = Image.new('RGBA', (max(1, largura), max(1, altura)), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    for indice, linha in enumerate(linhas):
        y = altura / 2.0 + (indice - (len(linhas) - 1) / 2.0) * altura_linha
        desenho.text((largura / 2.0, y), linha, font=fonte, fill=(255, 230, 0, 255),
                     anchor='mm', stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    return _asset_rgba(imagem)


def _asset_rgba(imagem, opacity=1.0):
    array = np.asarray(imagem.convert('RGBA'), dtype=np.uint8)
    bgr = array[:, :, :3][:, :, ::-1].copy()
    alpha = array[:, :, 3].astype(np.float32) / 255.0
    if opacity != 1.0:
        alpha *= float(opacity)
    return bgr, alpha


def _escala_asset(asset, escala):
    if abs(float(escala) - 1.0) < 1e-4:
        return asset
    bgr, alpha = asset
    h, w = bgr.shape[:2]
    nw = max(1, int(round(w * float(escala))))
    nh = max(1, int(round(h * float(escala))))
    bgr2 = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
    alpha2 = np.clip(cv2.resize(alpha, (nw, nh), interpolation=cv2.INTER_LINEAR), 0.0, 1.0)
    return bgr2, alpha2


_BLIT_CACHE = {}


def _blit_dados(asset):
    """Cached masks for an RGBA asset (alpha >= 0.999 opaque, 0 < alpha < 0.999 edge)."""
    bgr, alpha = asset
    chave = id(asset)
    dados = _BLIT_CACHE.get(chave)
    if dados is not None and dados[0] is bgr and dados[1] is alpha:
        return dados
    if len(_BLIT_CACHE) > 1024:
        _BLIT_CACHE.clear()
    a = np.asarray(alpha, dtype=np.float32)
    cheio = a >= 0.999
    parcial = (a > 0.001) & (~cheio)
    dados = (bgr, a, cheio, parcial)
    _BLIT_CACHE[chave] = dados
    return dados


def _blit_asset(dst, asset, x, y, opacity=1.0):
    if asset is None:
        return
    bgr, alpha = asset
    h, w = bgr.shape[:2]
    x, y = int(round(x)), int(round(y))
    if x >= dst.shape[1] or y >= dst.shape[0] or x + w <= 0 or y + h <= 0:
        return
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(dst.shape[1], x + w), min(dst.shape[0], y + h)
    if x1 <= x0 or y1 <= y0:
        return
    sx0, sy0 = x0 - x, y0 - y
    an, aw = y1 - y0, x1 - x0
    sb = bgr[sy0:sy0 + an, sx0:sx0 + aw]
    roi = dst[y0:y1, x0:x1]
    if opacity == 1.0:
        _, a, cheio, parcial = _blit_dados(asset)
        mb = cheio[sy0:sy0 + an, sx0:sx0 + aw]
        if mb.any():
            roi[mb] = sb[mb]
        mp = parcial[sy0:sy0 + an, sx0:sx0 + aw]
        if mp.any():
            av = a[sy0:sy0 + an, sx0:sx0 + aw][mp][:, None]
            valores = (roi[mp].astype(np.float32) * (1.0 - av)
                       + sb[mp].astype(np.float32) * av)
            roi[mp] = np.clip(valores, 0, 255).astype(np.uint8)
        return
    sa = alpha[sy0:sy0 + an, sx0:sx0 + aw] * float(opacity)
    if sa.max() <= 0.001:
        return
    if sa.min() >= 0.999:
        roi[:] = sb
    else:
        cheio = sa >= 0.999
        if cheio.any():
            roi[cheio] = sb[cheio]
        parcial = (sa > 0.001) & (~cheio)
        if parcial.any():
            av = sa[parcial][:, None]
            valores = (roi[parcial].astype(np.float32) * (1.0 - av)
                       + sb[parcial].astype(np.float32) * av)
            roi[parcial] = np.clip(valores, 0, 255).astype(np.uint8)


def _asset_assinatura(assinatura):
    texto = (assinatura or '').strip()
    if not texto:
        return None
    if not texto.startswith('@'):
        texto = '@' + texto
    imagem = _texto_asset(texto, 'segoeuib.ttf', 32, fill=(255, 255, 255, 255))
    return _asset_rgba(imagem, opacity=0.55)


def _partes_marcadas(texto):
    return [(parte, indice % 2 == 1)
            for indice, parte in enumerate(texto.split('*')) if parte]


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


def _asset_tarja(linhas, tema=None):
    """R's title strip: red box, 6 px black border, Segoe UI Black italic, 44 px."""
    if tema:
        return temas.asset_tarja(tema, linhas)
    linhas = [str(linha).strip() for linha in linhas if str(linha).strip()]
    if not linhas:
        return None
    unidas = ' '.join(linhas)
    limpo = unidas.replace('*', '')
    tamanho = 44
    fonte = _fonte('seguibli.ttf', tamanho)
    uma_linha = fonte.getlength(limpo) <= 1000.0
    if uma_linha:
        linhas_tarja = [unidas]
    else:
        if len(linhas) >= 2:
            linhas_tarja = linhas[:2]
        else:
            linhas_tarja = _dividir_em_duas(unidas)
        while tamanho > 24:
            fonte = _fonte('seguibli.ttf', tamanho)
            larguras = [fonte.getlength(l.replace('*', '')) for l in linhas_tarja]
            if max(larguras) <= 1000.0:
                break
            tamanho -= 2
    larguras = [fonte.getlength(l.replace('*', '')) for l in linhas_tarja]
    max_largura = max(larguras)
    largura = int(math.ceil(max_largura)) + 60
    altura_linha = int(round(tamanho * 1.16))
    altura = altura_linha * len(linhas_tarja) + 60
    imagem = Image.new('RGBA', (largura, altura), (0, 0, 0, 255))
    desenho = ImageDraw.Draw(imagem)
    desenho.rectangle((6, 6, largura - 7, altura - 7), fill=(227, 6, 19, 255))  # #E30613
    for indice, linha in enumerate(linhas_tarja):
        partes = _partes_marcadas(linha)
        total = sum(fonte.getlength(parte) for parte, _ in partes)
        x = (largura - total) / 2.0
        y = altura / 2.0 + (indice - (len(linhas_tarja) - 1) / 2.0) * altura_linha
        for parte, destaque in partes:
            fill = (255, 242, 0, 255) if destaque else (255, 255, 255, 255)  # #FFF200
            desenho.text((x, y), parte, font=fonte, fill=fill, anchor='lm')
            x += fonte.getlength(parte)
    return _asset_rgba(imagem)


@lru_cache(maxsize=1)
def _fundo_vinheta():
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx = (xx - 539.5) / 540.0
    dy = (yy - 959.5) / 960.0
    dist = np.sqrt(dx * dx + dy * dy) / math.sqrt(2.0)
    fator = np.clip(1.0 - 0.55 * (dist ** 1.6), 0.35, 1.0)
    base_rgb = np.array((11, 12, 14), dtype=np.float32)  # #0B0C0E, in RGB for clarity
    bgr = base_rgb[::-1]
    return np.clip(bgr[None, None, :] * fator[:, :, None], 0, 255).astype(np.uint8)


@lru_cache(maxsize=1)
def _asset_moldura():
    """Monitor frame (14 px #17191C, rounded corners, thin foot), transparent screen."""
    largura = FRAME_W
    total_h = FRAME_H + FRAME_PE
    mascara = Image.new('L', (largura, total_h), 0)
    desenho = ImageDraw.Draw(mascara)
    desenho.rounded_rectangle((0, 0, largura - 1, FRAME_H - 1), radius=18, fill=255)
    desenho.rounded_rectangle(
        (FRAME_BORDA, FRAME_BORDA, FRAME_BORDA + MONITOR_W - 1,
         FRAME_BORDA + MONITOR_H - 1),
        radius=8, fill=0,
    )
    centro = largura // 2
    desenho.rounded_rectangle((centro - 12, FRAME_H, centro + 11, FRAME_H + 15),
                              radius=4, fill=255)
    desenho.rounded_rectangle((centro - 110, FRAME_H + 16, centro + 109, FRAME_H + 23),
                              radius=4, fill=255)
    alpha = np.asarray(mascara, dtype=np.float32) / 255.0
    bgr = np.zeros((total_h, largura, 3), dtype=np.uint8)
    bgr[:] = (28, 25, 23)  # #17191C in BGR
    return bgr, alpha


def _tamanhos_comparacao(rotulos, selos):
    """Largest label/seal font sizes that fit side by side inside one screen."""
    util = MONITOR_W - 2 * SCREEN_MARGIN
    tam_label, tam_selo = LABEL_TAMANHO, SEAL_TAMANHO

    def larguras(tl, ts):
        medidas = []
        for indice in range(2):
            texto = rotulos[indice] if indice < len(rotulos) else ''
            fonte = _fonte('bahnschrift.ttf', tl, 'Bold')
            largura = math.ceil(fonte.getlength(texto)) + 2 * LABEL_CONTORNO
            selo = selos[indice] if selos is not None and indice < len(selos) else None
            if selo:
                fonte_selo = _fonte('bahnschrift.ttf', ts, 'Bold')
                caixa = math.ceil(fonte_selo.getlength(selo)) + 2 * SEAL_PAD_X
                largura += SCREEN_GAP + caixa
            medidas.append(largura)
        return medidas

    while tam_label > 32 and max(larguras(tam_label, tam_selo)) > util:
        tam_label = max(32, int(round(tam_label * 0.95)))
        tam_selo = max(24, int(round(tam_selo * 0.95)))
    return tam_label, tam_selo


def _assets_comparacao(cena, tema=None):
    """Cached label/seal assets for the two monitors of one comparison scene."""
    if tema:
        return temas.comparacao_assets(
            tema, list(cena.rotulos or []),
            list(cena.selos) if cena.selos is not None else None)
    rotulos = list(cena.rotulos or [])
    selos = list(cena.selos) if cena.selos is not None else [None, None]
    tam_label, tam_selo = _tamanhos_comparacao(rotulos, selos)
    labels, seals = [], []
    for lado in (0, 1):
        texto = rotulos[lado] if lado < len(rotulos) else ''
        img = _texto_asset(texto, 'bahnschrift.ttf', tam_label, fill=(255, 255, 255, 255),
                           stroke=LABEL_CONTORNO, stroke_fill=(0, 0, 0, 255),
                           variacao='Bold')
        labels.append(_asset_rgba(img))
        selo = selos[lado] if lado < len(selos) else None
        if selo:
            fonte_selo = _fonte('bahnschrift.ttf', tam_selo, 'Bold')
            largura_caixa = int(math.ceil(fonte_selo.getlength(selo))) + 2 * SEAL_PAD_X
            bbox = ImageDraw.Draw(Image.new('RGBA', (1, 1))).textbbox(
                (0, 0), selo, font=fonte_selo)
            altura_texto = max(1, bbox[3] - bbox[1])
            altura_caixa = max(int(round(tam_selo * 1.5)), altura_texto + 2 * 14)
            caixa = Image.new('RGBA', (largura_caixa, altura_caixa), (0, 0, 0, 0))
            d = ImageDraw.Draw(caixa)
            cor = (193, 18, 31, 255) if lado == 0 else (30, 136, 229, 255)  # #C1121F / #1E88E5
            d.rounded_rectangle((0, 0, largura_caixa - 1, altura_caixa - 1), radius=SEAL_RAIO,
                                fill=cor)
            d.text((largura_caixa / 2.0, altura_caixa / 2.0), selo, font=fonte_selo,
                   fill=(255, 255, 255, 255), anchor='mm')
            seals.append(_asset_rgba(caixa))
        else:
            seals.append(None)
    return labels, seals


def _asset_figurinha(caminho, lado=FIGURINHA_LADO):
    """Sticker RGBA asset: alpha preserved or rounded corners + white border, max `lado`."""
    with Image.open(caminho) as original:
        rgba = original.convert('RGBA')
    array = np.asarray(rgba)
    tem_alfa = array.shape[2] == 4 and bool((array[:, :, 3] < 250).any())
    if tem_alfa:
        w, h = rgba.size
        escala = float(lado) / max(w, h)
        nw, nh = max(1, int(round(w * escala))), max(1, int(round(h * escala)))
        redim = rgba.resize((nw, nh), Image.LANCZOS)
        return _asset_rgba(redim)
    rgb = rgba.convert('RGB')
    w, h = rgb.size
    escala = float(lado - 20) / max(w, h)
    nw, nh = max(1, int(round(w * escala))), max(1, int(round(h * escala)))
    rgb = rgb.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new('RGBA', (nw + 20, nh + 20), (0, 0, 0, 0))
    mascara_externa = Image.new('L', (nw + 20, nh + 20), 0)
    ImageDraw.Draw(mascara_externa).rounded_rectangle(
        (0, 0, nw + 19, nh + 19), radius=48, fill=255)
    branco = Image.new('RGBA', (nw + 20, nh + 20), (255, 255, 255, 255))
    canvas.paste(branco, (0, 0), mascara_externa)
    mascara_interna = Image.new('L', (nw, nh), 0)
    ImageDraw.Draw(mascara_interna).rounded_rectangle(
        (0, 0, nw - 1, nh - 1), radius=38, fill=255)
    canvas.paste(rgb, (10, 10), mascara_interna)
    return _asset_rgba(canvas)


def _fonte_legenda_do_molde(molde):
    """Font file/variation used by the captions of the scene template."""
    if molde == 'S':
        return 'bahnschrift.ttf', 'Bold'
    return 'seguibli.ttf', None


def _medida_texto(texto, arquivo, tamanho, stroke=0, variacao=None):
    fonte = _fonte(arquivo, int(tamanho), variacao)
    dummy = ImageDraw.Draw(Image.new('RGBA', (1, 1)))
    bbox = dummy.textbbox((0, 0), texto, font=fonte, stroke_width=int(stroke))
    largura = max(1, int(math.ceil(bbox[2] - bbox[0])))
    altura = max(1, int(math.ceil(bbox[3] - bbox[1])))
    return fonte, bbox, largura, altura


@lru_cache(maxsize=64)
def _asset_destaque(molde, texto, sub, cor, tema=None):
    """Giant stamp: caption font, uppercase, color, black outline+shadow, sub, rotated -5."""
    if tema:
        if not str(texto or '').strip():
            return None
        return temas.asset_destaque(tema, texto, sub)
    texto = ' '.join(str(texto or '').split()).upper()
    sub = ' '.join(str(sub or '').split()).upper()
    if not texto:
        return None
    hex_cor = DESTAQUE_CORES.get(str(cor or 'amarelo').strip().lower(),
                                 DESTAQUE_CORES['amarelo'])
    cor_rgba = _cor_rgb(hex_cor) + (255,)
    arquivo, variacao = _fonte_legenda_do_molde(molde)
    limite = W * DESTAQUE_LARGURA_MAX
    tamanho = DESTAQUE_TAMANHO
    while tamanho > 40:
        fonte, bbox, largura, altura = _medida_texto(
            texto, arquivo, tamanho, DESTAQUE_CONTORNO, variacao)
        if largura <= limite:
            break
        tamanho -= 2
    else:
        fonte, bbox, largura, altura = _medida_texto(
            texto, arquivo, max(24, tamanho), DESTAQUE_CONTORNO, variacao)
    linhas = [(texto, fonte, bbox, largura, altura, cor_rgba, DESTAQUE_CONTORNO)]
    if sub:
        tamanho_sub = DESTAQUE_SUB_TAMANHO
        while tamanho_sub > 24:
            fonte_sub, bbox_sub, largura_sub, altura_sub = _medida_texto(
                sub, arquivo, tamanho_sub, DESTAQUE_SUB_CONTORNO, variacao)
            if largura_sub <= limite:
                break
            tamanho_sub -= 2
        linhas.append((sub, fonte_sub, bbox_sub, largura_sub, altura_sub,
                       (255, 255, 255, 255), DESTAQUE_SUB_CONTORNO))
    espaco = 4
    content_w = max(linha[3] for linha in linhas)
    content_h = sum(linha[4] for linha in linhas) + espaco * (len(linhas) - 1)
    pad = max(DESTAQUE_CONTORNO, DESTAQUE_SUB_CONTORNO) + DESTAQUE_SOMBRA + 6
    imagem = Image.new('RGBA', (int(content_w + 2 * pad), int(content_h + 2 * pad)),
                       (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    y = float(pad)
    for indice, (txt, fonte, bbox_local, largura, altura, fill, contorno) in enumerate(linhas):
        x = pad + (content_w - largura) / 2.0 - bbox_local[0]
        y_txt = y - bbox_local[1]
        # sombra deslocada primeiro; depois o texto com contorno preto
        sombra = 5 if indice > 0 else DESTAQUE_SOMBRA
        desenho.text((x + sombra, y_txt + sombra), txt, font=fonte,
                     fill=(0, 0, 0, 170), stroke_width=int(contorno),
                     stroke_fill=(0, 0, 0, 170))
        desenho.text((x, y_txt), txt, font=fonte, fill=fill,
                     stroke_width=int(contorno), stroke_fill=(0, 0, 0, 255))
        y += altura + espaco
    imagem = imagem.rotate(float(DESTAQUE_ROTACAO), resample=Image.BICUBIC, expand=True)
    return _asset_rgba(imagem)


@lru_cache(maxsize=64)
def _asset_etiqueta(molde, texto, tema=None):
    """Scene pill: white 54 px caption font on 75%-black rounded box (radius 18)."""
    if tema:
        return temas.asset_etiqueta(tema, texto)
    texto = ' '.join(str(texto or '').split())
    if not texto:
        return None
    arquivo, variacao = _fonte_legenda_do_molde(molde)
    fonte, bbox, largura, altura = _medida_texto(texto, arquivo, ETIQUETA_TAMANHO, 0, variacao)
    pad_x, pad_y = 24, 12
    w = max(1, int(largura + 2 * pad_x))
    h = max(1, int(altura + 2 * pad_y))
    imagem = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    alfa = int(round(255 * ETIQUETA_OPACIDADE))
    desenho.rounded_rectangle((0, 0, w - 1, h - 1), radius=ETIQUETA_RAIO,
                              fill=(0, 0, 0, alfa))
    x = (w - largura) / 2.0 - bbox[0]
    y = (h - altura) / 2.0 - bbox[1]
    desenho.text((x, y), texto, font=fonte, fill=(255, 255, 255, 255))
    return _asset_rgba(imagem)


def _asset_assunto(texto, tema=None):
    """Fixed subject band (RT10): PIL asset via the theme palettes/font."""
    return temas.asset_assunto(tema, texto)


# --------------------------------------------------------------------------- media sources

_IMAGENS_CACHE = {}
_INFO_VIDEOS = {}


def _fps_fracao(texto):
    try:
        valor = float(Fraction(str(texto)))
    except (ValueError, ZeroDivisionError):
        valor = 0.0
    return valor if math.isfinite(valor) and valor > 0 else 0.0


def _info_video(caminho, reel_id):
    """(largura, altura, fps, total_quadros) via ffprobe (webm VP9/AV1 inclusive)."""
    caminho = Path(caminho)
    try:
        st = caminho.stat()
        chave = (str(caminho.resolve()), st.st_size, st.st_mtime_ns)
    except OSError:
        chave = (str(caminho.resolve()), 0, 0)
    if chave in _INFO_VIDEOS:
        return _INFO_VIDEOS[chave]
    try:
        ffprobe = media.binary('ffprobe')
    except FileNotFoundError:
        ffprobe = 'ffprobe'
    try:
        resultado = subprocess.run(
            [ffprobe, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
             'stream=width,height,avg_frame_rate,r_frame_rate,nb_frames,duration:'
             'format=duration', '-of', 'json', str(caminho)],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=30,
        )
        dados = json.loads(resultado.stdout or '{}') if resultado.returncode == 0 else {}
        streams = dados.get('streams') or []
        stream = streams[0] if streams else {}
        largura = int(stream.get('width') or 0)
        altura = int(stream.get('height') or 0)
        fps = _fps_fracao(stream.get('avg_frame_rate')) or \
            _fps_fracao(stream.get('r_frame_rate'))
        total = 0
        try:
            total = int(stream.get('nb_frames') or 0)
        except (TypeError, ValueError):
            total = 0
        duracao = 0.0
        try:
            duracao = float(stream.get('duration') or 0)
        except (TypeError, ValueError):
            duracao = 0.0
        if duracao <= 0:
            try:
                duracao = float((dados.get('format') or {}).get('duration') or 0)
            except (TypeError, ValueError):
                duracao = 0.0
        if total <= 0 and duracao > 0 and fps > 0:
            total = max(1, int(round(duracao * fps)))
    except (OSError, ValueError, subprocess.SubprocessError):
        largura = altura = total = 0
        fps = 0.0
    if largura <= 0 or altura <= 0:
        raise ReelError(
            f'reel {reel_id}: não foi possível abrir a mídia {caminho}')
    if fps <= 0:
        fps = 30.0
    if total <= 0:
        total = 1
    info = (largura, altura, fps, total)
    if len(_INFO_VIDEOS) >= 64:
        _INFO_VIDEOS.clear()
    _INFO_VIDEOS[chave] = info
    return info


class _Midia:
    """Image or muted video decoded on demand (FFmpeg pipe, resized before reading)."""

    def __init__(self, caminho, reel_id, video_cfg=None):
        self.caminho = Path(caminho)
        self.reel_id = reel_id
        self.e_video = self.caminho.suffix.lower() in VIDEO_EXTENSIONS
        self.imagem = None
        self.fps = 30.0
        self.total = 0
        self.largura = 0
        self.altura = 0
        self.video_cfg = dict(video_cfg or {})
        self._cfg_video = None
        self._master_geom = None
        self._movie_size = None
        self._filtro_video = None
        self._proc_video = None
        self._prox_idx = None
        self._frame_atual = None
        self._frame_idx = None
        if self.e_video:
            self.largura, self.altura, self.fps, self.total = _info_video(
                self.caminho, self.reel_id)
        else:
            chave = (str(self.caminho.resolve()),
                     self.caminho.stat().st_mtime_ns if self.caminho.exists() else 0)
            imagem = _IMAGENS_CACHE.get(chave)
            if imagem is None:
                imagem = cv2.imread(str(self.caminho), cv2.IMREAD_COLOR)
                if imagem is None:
                    try:
                        dados = np.fromfile(str(self.caminho), dtype=np.uint8)
                        imagem = cv2.imdecode(dados, cv2.IMREAD_COLOR)
                    except Exception:
                        imagem = None
                if imagem is None:
                    raise ReelError(
                        f'reel {self.reel_id}: não foi possível abrir a mídia {self.caminho}')
                if len(_IMAGENS_CACHE) >= 24:
                    _IMAGENS_CACHE.clear()
                _IMAGENS_CACHE[chave] = imagem
            self.imagem = imagem

    @property
    def e_imagem(self):
        return not self.e_video

    def configurar_video(self, out_w, out_h, foco, zoom_max, corte=None):
        """Fix crop/foco/zoom_max and the already-resized pipe geometry for this scene."""
        fx = min(1.0, max(0.0, float(foco[0])))
        fy = min(1.0, max(0.0, float(foco[1])))
        corte = tuple(float(v) for v in corte) if corte else (0.0, 0.0, 1.0, 1.0)
        chave = (int(out_w), int(out_h), round(fx, 5), round(fy, 5),
                 round(max(1.0, float(zoom_max)), 5),
                 tuple(round(v, 5) for v in corte))
        if self._cfg_video == chave:
            return
        self._fechar_processo_video()
        self._cfg_video = chave
        sw, sh = int(self.largura), int(self.altura)
        lx = max(0, min(sw - 1, int(round(corte[0] * sw))))
        ly = max(0, min(sh - 1, int(round(corte[1] * sh))))
        rx = max(lx + 1, min(sw, int(round(corte[2] * sw))))
        ry = max(ly + 1, min(sh, int(round(corte[3] * sh))))
        lw, lh = rx - lx, ry - ly
        geo = _geometria_master(lw, lh, int(out_w), int(out_h), (fx, fy), zoom_max)
        x0, y0, x1, y1 = geo['x0'], geo['y0'], geo['x1'], geo['y1']
        cw, ch = x1 - x0, y1 - y0
        self._master_geom = dict(
            x0=float(x0), y0=float(y0), cw=float(cw), ch=float(ch),
            sw=float(lw), sh=float(lh), base_w=geo['base_w'], base_h=geo['base_h'],
            out_w=float(out_w), out_h=float(out_h), zoom_max=float(zoom_max),
        )
        # Já redimensiona para o master (sem nunca aumentar além do recorte fonte).
        escala = min(1.0, geo['mw'] / float(max(1, cw)), geo['mh'] / float(max(1, ch)))
        omw = max(1, int(round(cw * escala)))
        omh = max(1, int(round(ch * escala)))
        self._movie_size = (omw, omh)
        cx, cy = lx + x0, ly + y0
        self._filtro_video = (
            f'format=bgr24,crop={cw}:{ch}:{cx}:{cy},'
            f'scale={omw}:{omh}:flags=bicubic'
        )

    def _fechar_processo_video(self):
        proc = self._proc_video
        self._proc_video = None
        self._prox_idx = None
        self._frame_atual = None
        self._frame_idx = None
        if proc is not None:
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _abrir_processo_video(self, frame_idx):
        self._fechar_processo_video()
        try:
            ffmpeg = media.binary('ffmpeg')
        except FileNotFoundError:
            ffmpeg = 'ffmpeg'
        comando = [
            ffmpeg, '-nostdin', '-v', 'error',
            '-ss', f'{frame_idx / self.fps:.6f}',
            '-i', str(self.caminho),
            '-map', '0:v:0', '-an', '-sn', '-dn',
            '-vf', self._filtro_video,
            '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-',
        ]
        self._proc_video = subprocess.Popen(
            comando, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self._prox_idx = int(frame_idx)
        self._frame_atual = None
        self._frame_idx = None

    def _ler_frame_video(self):
        if self._proc_video is None or self._proc_video.stdout is None:
            return None
        omw, omh = self._movie_size
        tamanho = omw * omh * 3
        try:
            buf = self._proc_video.stdout.read(tamanho)
        except (OSError, ValueError):
            return None
        if not buf or len(buf) < tamanho:
            return None
        return np.frombuffer(buf, dtype=np.uint8).reshape(omh, omw, 3).copy()

    def _frame_do_video(self, idx):
        if self._frame_idx == idx and self._frame_atual is not None:
            return self._frame_atual
        if self._proc_video is None or self._prox_idx is None or idx < self._prox_idx:
            self._abrir_processo_video(idx)
        while self._prox_idx is not None and self._prox_idx <= idx:
            frame = self._ler_frame_video()
            if frame is None:
                break
            self._frame_atual = frame
            self._frame_idx = self._prox_idx
            self._prox_idx += 1
        if self._frame_idx == idx and self._frame_atual is not None:
            return self._frame_atual
        if self._frame_atual is not None:
            return self._frame_atual
        omw, omh = self._movie_size
        return np.zeros((omh, omw, 3), dtype=np.uint8)

    def quadro_master(self, t_local, t_global=None):
        """Video frame already cropped/resized to the scene master (no full-file load)."""
        if not self.e_video:
            return self.imagem
        total = max(1, int(self.total))
        cfg = self.video_cfg or {}
        inicio = cfg.get('inicio')
        if inicio is None:
            ancora = float(cfg.get('ancora') or 0.0)
            tg = float(t_global if t_global is not None else t_local)
            decorrido = max(0.0, tg - ancora)
            idx = int(math.floor(decorrido * self.fps + 1e-6)) % total
        else:
            start = int(math.floor(float(inicio) * self.fps + 1e-6))
            if start >= total:
                start = max(0, total - 1)
            clip = max(1, total - start)
            avanco = int(math.floor(max(0.0, float(t_local)) * self.fps + 1e-6))
            idx = start + (avanco % clip)
        return self._frame_do_video(idx)

    def quadro(self, t_local, t_global=None):
        if not self.e_video:
            return self.imagem
        return self.quadro_master(t_local, t_global)

    def fechar(self):
        self._fechar_processo_video()


class _PipeCamera:
    """The cut camera intermediate read as bgr24 rawvideo from an FFmpeg pipe.

    A reader thread keeps a small queue filled so decoding overlaps the composition.
    """

    def __init__(self, ffmpeg, caminho, fila_max=6):
        self.tamanho = 1920 * 1080 * 3
        self.proc = subprocess.Popen(
            [ffmpeg, '-nostdin', '-v', 'error', '-i', str(caminho),
             '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        self.ultimo = None
        self._fila = queue.Queue(maxsize=fila_max)
        self._parar = threading.Event()
        self._thread = threading.Thread(target=self._ler_pipe, daemon=True)
        self._thread.start()

    def _ler_pipe(self):
        try:
            while not self._parar.is_set():
                buf = self.proc.stdout.read(self.tamanho)
                if len(buf) < self.tamanho:
                    break
                frame = np.frombuffer(buf, dtype=np.uint8).reshape(1080, 1920, 3)
                while not self._parar.is_set():
                    try:
                        self._fila.put(frame, timeout=0.05)
                        break
                    except queue.Full:
                        continue
        except Exception:
            pass
        finally:
            try:
                self._fila.put(None, timeout=0.5)
            except Exception:
                pass

    def ler(self):
        try:
            frame = self._fila.get(timeout=30.0)
        except queue.Empty:
            frame = None
        if frame is None:
            return self._fallback()
        self.ultimo = frame
        return frame

    def _fallback(self):
        if self.ultimo is None:
            self.ultimo = np.zeros((1080, 1920, 3), dtype=np.uint8)
        return self.ultimo

    def fechar(self):
        self._parar.set()
        try:
            if self.proc.stdout is not None:
                self.proc.stdout.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=10)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        self._thread.join(timeout=2.0)


class _EscritorVideo:
    """Writes composed frames to the encoder pipe in a thread (overlaps encoding)."""

    def __init__(self, stream, fila_max=6):
        self.stream = stream
        self.erro = None
        self._fila = queue.Queue(maxsize=fila_max)
        self._thread = threading.Thread(target=self._escrever, daemon=True)
        self._thread.start()

    def _escrever(self):
        while True:
            frame = self._fila.get()
            if frame is None:
                break
            try:
                self.stream.write(frame.tobytes())
            except (BrokenPipeError, OSError):
                self.erro = 'o encoder FFmpeg encerrou a entrada antes do fim'
                break
            except Exception as exc:  # pragma: no cover - defensive
                self.erro = str(exc)
                break

    def escrever(self, frame):
        while True:
            if self.erro:
                return False
            try:
                self._fila.put(frame, timeout=0.05)
                return True
            except queue.Full:
                continue

    def fechar(self):
        if self._thread.is_alive():
            while self._thread.is_alive():
                try:
                    self._fila.put(None, timeout=0.05)
                    break
                except queue.Full:
                    continue
        self._thread.join(timeout=10.0)
        if self._thread.is_alive():
            self.erro = self.erro or 'o escritor de vídeo não terminou'


# --------------------------------------------------------------------------- audio


def _ler_wav_estereo(caminho):
    with wave.open(str(caminho), 'rb') as w:
        canais = w.getnchannels()
        taxa = w.getframerate()
        quadros = w.getnframes()
        bruto = w.readframes(quadros)
    if taxa != FS:
        raise ReelError(f'voz fora de {FS} Hz: {caminho}')
    dados = np.frombuffer(bruto, dtype='<i2').astype(np.float32) / 32768.0
    if canais == 1:
        dados = np.repeat(dados[:, None], 2, axis=1)
    elif canais >= 2:
        dados = dados.reshape(-1, canais)[:, :2]
    else:
        dados = np.zeros((0, 2), dtype=np.float32)
    return dados


def _ajustar_tamanho(audio, n):
    if len(audio) >= n:
        return audio[:n].copy()
    saida = np.zeros((n, audio.shape[1] if audio.ndim > 1 else 1), dtype=np.float32)
    saida[:len(audio)] = audio
    return saida


def _escrever_wav_int16(caminho, audio):
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim == 1:
        audio = np.repeat(audio[:, None], 2, axis=1)
    dados = np.round(np.clip(audio, -1.0, 1.0) * 32767.0).astype('<i2')
    with wave.open(str(caminho), 'wb') as w:
        w.setnchannels(int(audio.shape[1]))
        w.setsampwidth(2)
        w.setframerate(FS)
        w.writeframes(dados.tobytes())
    return Path(caminho)


def _escrever_wav_float(caminho, audio):
    if _wavfile is None:
        raise ReelError('scipy é necessário para medir o áudio das cenas')
    _wavfile.write(str(caminho), FS, np.asarray(audio, dtype=np.float32))
    return Path(caminho)


def _medir_ebur128(ffmpeg, caminho):
    """(integrated LUFS, true peak dBFS) from FFmpeg ebur128=peak=true."""
    resultado = subprocess.run(
        [ffmpeg, '-nostdin', '-hide_banner', '-nostats', '-i', str(caminho),
         '-filter_complex', 'ebur128=peak=true', '-f', 'null', '-'],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    texto = resultado.stderr or ''
    lufs = re.search(r'Integrated loudness:\s*\n\s*I:\s*(-?[\d.]+)\s+LUFS', texto)
    pico = re.search(r'True peak:\s*\n\s*Peak:\s*(-?[\d.]+)\s+dBFS', texto)
    valor_i = float(lufs.group(1)) if lufs else None
    valor_p = float(pico.group(1)) if pico else None
    if valor_i is not None and valor_i <= -70.0:
        valor_i = None
    return valor_i, valor_p


def _decodificar_musica(ffmpeg, caminho):
    resultado = subprocess.run(
        [ffmpeg, '-nostdin', '-v', 'error', '-i', str(caminho),
         '-f', 'f32le', '-ac', '2', '-ar', str(FS), '-'],
        capture_output=True,
    )
    if resultado.returncode != 0 or not resultado.stdout:
        erro = (resultado.stderr or b'').decode('utf-8', 'replace')[-1000:]
        raise ReelError(f'não foi possível ler a música {caminho}: {erro}')
    dados = np.frombuffer(resultado.stdout, dtype='<f4').astype(np.float32)
    if dados.size < 2:
        raise ReelError(f'música vazia: {caminho}')
    return dados.reshape(-1, 2).copy()


def _filtro_musica(audio):
    """Only on the music: 35 Hz high-pass and a broad -5 dB bell at 2 kHz (Q 0.7)."""
    if _signal is None:
        return audio
    y = np.asarray(audio, dtype=np.float64)
    sos = _signal.butter(2, 35.0, btype='highpass', fs=FS, output='sos')
    y = _signal.sosfilt(sos, y, axis=0)
    f0, ganho_db, q = 2000.0, -5.0, 0.7
    a = 10.0 ** (ganho_db / 40.0)
    w0 = 2.0 * math.pi * f0 / FS
    alpha = math.sin(w0) / (2.0 * q)
    c = math.cos(w0)
    b = [1.0 + alpha * a, -2.0 * c, 1.0 - alpha * a]
    den = [1.0 + alpha / a, -2.0 * c, 1.0 - alpha / a]
    b = [v / den[0] for v in b]
    a_coef = [1.0, den[1] / den[0], den[2] / den[0]]
    y = _signal.lfilter(b, a_coef, y, axis=0)
    return y


def _banda_presenca(audio, baixo=1000.0, alto=4000.0):
    """Only the 1-4 kHz band of the music (used for the extra cut while the voice speaks)."""
    if _signal is None:
        return np.zeros_like(audio, dtype=np.float32)
    y = np.asarray(audio, dtype=np.float64)
    nyq = FS / 2.0
    sos = _signal.butter(2, [float(baixo) / nyq, float(alto) / nyq],
                         btype='bandpass', output='sos')
    return _signal.sosfilt(sos, y, axis=0).astype(np.float32)


def _aplicar_queda_presenca(musica, env, queda_db=3.0):
    """Extra cut of up to 3 dB in 1-4 kHz on the music only while the voice gate is open."""
    if _signal is None or queda_db <= 0:
        return musica
    banda = _banda_presenca(musica)
    env = np.asarray(env, dtype=np.float32)
    ganho_extra = (10.0 ** (-float(queda_db) * env / 20.0)).astype(np.float32)
    return (np.asarray(musica, dtype=np.float32)
            + banda * (ganho_extra - 1.0)[:, None]).astype(np.float32)


def _envelope_sidechain(voz, ataque_ms=15.0, liberacao_ms=280.0, bloco_ms=10.0,
                        limiar_rel=0.13):
    """0..1 voice gate: fast attack and slow release, linear in dB.

    The target is voice activity (RMS above `limiar_rel` x the 95th percentile), so room
    noise does not keep the music ducked during pauses. The 15 ms attack and 280 ms
    release are ramps of the gain reduction (not an exponential tail): during speech the
    gate sits at 1 (full ~5 dB duck), short gaps between words barely move it, and pauses
    of 0.4 s or more let the music rise back by 3-5 dB.
    """
    mono = (np.mean(np.asarray(voz, dtype=np.float32), axis=1)
            if np.ndim(voz) > 1 else np.asarray(voz, dtype=np.float32))
    n = len(mono)
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    bloco = max(1, int(round(FS * float(bloco_ms) / 1000.0)))
    nb = int(math.ceil(n / float(bloco)))
    pad = nb * bloco - n
    if pad:
        mono = np.concatenate([mono, np.zeros(pad, dtype=np.float32)])
    blocos = mono[:nb * bloco].reshape(nb, bloco)
    rms = np.sqrt(np.mean(blocos.astype(np.float32) ** 2, axis=1))
    ref = float(np.percentile(rms, 95)) if rms.size else 0.0
    if ref <= 1e-5:
        return np.zeros(n, dtype=np.float32)
    limiar = max(1e-6, ref * float(limiar_rel))
    alvo = rms > limiar
    passo_ataque = float(bloco_ms) / max(1e-3, float(ataque_ms))
    passo_liberacao = float(bloco_ms) / max(1e-3, float(liberacao_ms))
    gate = np.zeros(nb, dtype=np.float32)
    g = 0.0
    for i in range(nb):
        if alvo[i]:
            g = min(1.0, g + passo_ataque)
        else:
            g = max(0.0, g - passo_liberacao)
        gate[i] = g
    centros = (np.arange(nb, dtype=np.float32) + 0.5) * bloco
    return np.interp(np.arange(n, dtype=np.float32), centros, gate).astype(np.float32)


def _ganho_sidechain(voz, queda_db=5.0, ataque_ms=15.0, liberacao_ms=280.0):
    env = _envelope_sidechain(voz, ataque_ms=ataque_ms, liberacao_ms=liberacao_ms)
    return (10.0 ** (-queda_db * env / 20.0)).astype(np.float32)


def _mono(audio):
    dados = np.asarray(audio, dtype=np.float32)
    return np.mean(dados, axis=1) if dados.ndim > 1 else dados


def _niveis_por_bloco(audio, bloco_ms=100.0):
    """RMS level in dBFS of consecutive blocks (mono downmix)."""
    mono = _mono(audio).astype(np.float64)
    n = len(mono)
    bloco = max(1, int(round(FS * float(bloco_ms) / 1000.0)))
    nb = n // bloco
    if nb <= 0:
        return np.zeros(0, dtype=np.float64), bloco
    blocos = mono[:nb * bloco].reshape(nb, bloco)
    rms = np.sqrt(np.mean(blocos ** 2, axis=1))
    return 20.0 * np.log10(rms + 1e-9), bloco


def _mascara_fala(voz, bloco_ms=100.0, limiar_rel=0.13):
    """Boolean per block: voice RMS above limiar_rel x its 95th percentile."""
    niveis, bloco = _niveis_por_bloco(voz, bloco_ms=bloco_ms)
    if niveis.size == 0:
        return np.zeros(0, dtype=bool), niveis, bloco
    linear = 10.0 ** (niveis / 20.0)
    ref = float(np.percentile(linear, 95)) if linear.size else 0.0
    if ref <= 1e-7:
        return np.zeros(niveis.size, dtype=bool), niveis, bloco
    limiar = max(1e-7, ref * float(limiar_rel))
    return linear > limiar, niveis, bloco


def _diferenca_fala_db(voz, musica):
    """(voice dB, music dB, difference) measured only on speech blocks, or None."""
    ativo, _niveis_v, bloco = _mascara_fala(voz)
    if not bool(ativo.any()):
        return None
    niveis_m, _ = _niveis_por_bloco(musica, bloco_ms=bloco * 1000.0 / FS)
    n = min(len(ativo), len(niveis_m))
    if n <= 0:
        return None
    mask = ativo[:n]
    if not bool(mask.any()):
        return None
    niveis_v = _niveis_por_bloco(voz, bloco_ms=bloco * 1000.0 / FS)[0][:n]
    voz_db = float(np.mean(niveis_v[mask]))
    musica_db = float(np.mean(niveis_m[:n][mask]))
    return voz_db, musica_db, voz_db - musica_db


def _ajustar_nivel_musica(voz, musica, alvo_db, tolerancia_db=0.7, max_iter=6):
    """Scale the processed music so voice - music on speech blocks is alvo_db ± tol."""
    musica = np.asarray(musica, dtype=np.float32)
    base = _diferenca_fala_db(voz, musica)
    if base is None:
        return musica, 0.0, None
    ajuste_db = 0.0
    diferenca = base[2]
    for _ in range(max(1, int(max_iter))):
        erro = diferenca - float(alvo_db)
        if abs(erro) <= 0.02:
            break
        passo = erro
        # If only tolerance is needed, still converge to the exact target (the ±tol is
        # the acceptance band for the final measurement).
        if abs(passo) > 40.0:
            passo = math.copysign(40.0, passo)
        musica = (musica * np.float32(10.0 ** (passo / 20.0))).astype(np.float32)
        ajuste_db += passo
        medido = _diferenca_fala_db(voz, musica)
        if medido is None:
            break
        diferenca = medido[2]
        if abs(diferenca - float(alvo_db)) <= min(0.05, float(tolerancia_db)):
            break
    return musica, float(ajuste_db), float(diferenca)


def _atividade_fala(voz, bloco_ms=10.0, limiar_rel=0.13):
    """Boolean speech activity per short block, same threshold as the sidechain gate."""
    mono = _mono(voz).astype(np.float32)
    n = len(mono)
    bloco = max(1, int(round(FS * float(bloco_ms) / 1000.0)))
    nb = int(math.ceil(n / float(bloco))) if n else 0
    if nb <= 0:
        return np.zeros(0, dtype=bool), bloco
    pad = nb * bloco - n
    if pad:
        mono = np.concatenate([mono, np.zeros(pad, dtype=np.float32)])
    rms = np.sqrt(np.mean(mono.reshape(nb, bloco).astype(np.float64) ** 2, axis=1))
    ref = float(np.percentile(rms, 95)) if rms.size else 0.0
    if ref <= 1e-7:
        return np.zeros(nb, dtype=bool), bloco
    return rms > max(1e-7, ref * float(limiar_rel)), bloco


def _intervalos_pausa(voz, min_pausa_s=0.4, bloco_ms=10.0, limiar_rel=0.13):
    """Sample intervals [inicio, fim) of pauses at least min_pausa_s long."""
    ativo, bloco = _atividade_fala(voz, bloco_ms=bloco_ms, limiar_rel=limiar_rel)
    n = len(_mono(voz))
    if ativo.size == 0 or bool(ativo.all()):
        return []
    minimo_blocos = max(1, int(round(float(min_pausa_s) * 1000.0 / float(bloco_ms))))
    pausas = []
    inicio = None
    for i, falando in enumerate(ativo):
        if not falando and inicio is None:
            inicio = i
        elif falando and inicio is not None:
            if i - inicio >= minimo_blocos:
                pausas.append((inicio * bloco, min(n, i * bloco)))
            inicio = None
    if inicio is not None and len(ativo) - inicio >= minimo_blocos:
        pausas.append((inicio * bloco, min(n, len(ativo) * bloco)))
    return [(a, b) for a, b in pausas if b > a]


def _envelope_pausas(n, pausas, ataque_ms=150.0, soltura_ms=250.0):
    """0..1 envelope inside pause intervals: 150 ms attack, 250 ms release (ends at pause end)."""
    env = np.zeros(int(n), dtype=np.float32)
    ataque = max(1, int(round(FS * float(ataque_ms) / 1000.0)))
    soltura = max(1, int(round(FS * float(soltura_ms) / 1000.0)))
    for p0, p1 in pausas:
        a, b = max(0, int(p0)), min(int(n), int(p1))
        if b <= a:
            continue
        comprimento = b - a
        local = np.arange(comprimento, dtype=np.float32)
        subida = np.clip(local / float(ataque), 0.0, 1.0)
        descida = np.clip((comprimento - 1 - local) / float(soltura), 0.0, 1.0)
        env[a:b] = np.minimum(subida, descida)
    return env


def _aplicar_pausas(voz, musica, alvo_db=4.0, ataque_ms=150.0, soltura_ms=250.0,
                    min_pausa_s=0.4):
    """Raise music 3-5 dB (target alvo_db) in long pauses, never during speech."""
    musica = np.asarray(musica, dtype=np.float32)
    pausas = _intervalos_pausa(voz, min_pausa_s=min_pausa_s)
    if not pausas or len(musica) == 0:
        return musica, dict(ganho_pausa_db=0.0, pausas_s=0.0)
    env = _envelope_pausas(len(musica), pausas, ataque_ms=ataque_ms, soltura_ms=soltura_ms)
    if float(env.max(initial=0.0)) <= 1e-6:
        return musica, dict(ganho_pausa_db=0.0, pausas_s=0.0)
    ativo, _niveis_v, bloco = _mascara_fala(voz)
    music_env = musica * env[:, None]
    niveis_m_env, _ = _niveis_por_bloco(music_env, bloco_ms=bloco * 1000.0 / FS)
    niveis_m, _ = _niveis_por_bloco(musica, bloco_ms=bloco * 1000.0 / FS)
    nb = min(len(ativo), len(niveis_m_env), len(niveis_m))
    if nb <= 0 or not bool(ativo[:nb].any()):
        return musica, dict(ganho_pausa_db=0.0, pausas_s=0.0)
    centros = (np.arange(nb, dtype=np.float64) + 0.5) * bloco
    em_pausa = np.zeros(nb, dtype=bool)
    for p0, p1 in pausas:
        em_pausa |= (centros >= p0) & (centros < p1)
    em_pausa &= ~ativo[:nb]
    if not bool(em_pausa.any()):
        return musica, dict(ganho_pausa_db=0.0, pausas_s=0.0)
    fala_db = float(np.mean(niveis_m[:nb][ativo[:nb]]))
    pausa_db = float(np.mean(niveis_m_env[:nb][em_pausa]))
    if not math.isfinite(fala_db) or not math.isfinite(pausa_db):
        return musica, dict(ganho_pausa_db=0.0, pausas_s=0.0)
    ganho_pausa_db = float(alvo_db) - (pausa_db - fala_db)
    fator = float(10.0 ** (ganho_pausa_db / 20.0))
    ganho = (1.0 + (fator - 1.0) * env).astype(np.float32)
    saida = (musica * ganho[:, None]).astype(np.float32)
    return saida, dict(ganho_pausa_db=ganho_pausa_db,
                       pausas_s=sum((b - a) / float(FS) for a, b in pausas))


def _duracao_palavra_chave(piada, palavras, padrao=0.6):
    """Duration of the word spoken at `piada` (or `padrao` when unknown)."""
    if piada is None:
        return float(padrao)
    p = float(piada)
    melhor = None
    for palavra in palavras or []:
        try:
            s = float(palavra.get('s'))
            e = float(palavra.get('e'))
        except (TypeError, ValueError):
            continue
        dur = e - s
        if dur <= 0:
            continue
        if s <= p < e:
            return dur
        distancia = abs(s - p)
        if distancia <= 0.25 and (melhor is None or distancia < melhor[0]):
            melhor = (distancia, dur)
    if melhor is not None:
        return float(melhor[1])
    return float(padrao)


def _ganho_piada_db(tempos, piada, duracao_palavra=None, queda_db=-14.0, volta_db=3.0,
                    rampa_queda_s=0.12, rampa_volta_s=0.12, patamar_volta_s=1.5,
                    descida_s=0.8):
    """Music gain curve (dB, relative to the normal level) around the punchline."""
    t = np.asarray(tempos, dtype=np.float64)
    saida = np.zeros_like(t)
    if piada is None:
        return saida
    p = float(piada)
    dur = float(duracao_palavra) if duracao_palavra and duracao_palavra > 0 else 0.6
    inicio_queda = p - 0.5
    fim_rampa_queda = inicio_queda + float(rampa_queda_s)
    fim_baixo = p + dur
    inicio_volta = fim_baixo
    fim_rampa_volta = inicio_volta + float(rampa_volta_s)
    fim_plat = fim_rampa_volta + float(patamar_volta_s)
    inicio_descida = fim_plat
    fim_descida = inicio_descida + float(descida_s)
    m_queda = (t >= inicio_queda) & (t < fim_rampa_queda)
    if bool(m_queda.any()):
        prog = (t[m_queda] - inicio_queda) / max(1e-9, float(rampa_queda_s))
        saida[m_queda] = float(queda_db) * prog
    m_baixo = (t >= fim_rampa_queda) & (t < fim_baixo)
    saida[m_baixo] = float(queda_db)
    m_volta = (t >= inicio_volta) & (t < fim_rampa_volta)
    if bool(m_volta.any()):
        prog = (t[m_volta] - inicio_volta) / max(1e-9, float(rampa_volta_s))
        saida[m_volta] = float(queda_db) + (float(volta_db) - float(queda_db)) * prog
    m_plat = (t >= fim_rampa_volta) & (t < fim_plat)
    saida[m_plat] = float(volta_db)
    m_desc = (t >= inicio_descida) & (t < fim_descida)
    if bool(m_desc.any()):
        prog = (t[m_desc] - inicio_descida) / max(1e-9, float(descida_s))
        saida[m_desc] = float(volta_db) * (1.0 - prog)
    return saida


def _processar_audio(ffmpeg, reel, voz_wav, musica_path, temp, out_dir, n_frames,
                     musica_inicio=None, palavras=None):
    """Mix voice + track with the scene-template audio rules and return the final WAV."""
    n = int(n_frames) * SAMPLES_PER_FRAME
    voz = _ajustar_tamanho(_ler_wav_estereo(voz_wav), n)

    musica = None
    ganho_db = 0.0
    info_audio = {}
    if musica_path is not None:
        faixa = _decodificar_musica(ffmpeg, musica_path)
        total = len(faixa)
        if musica_inicio is None:
            pedido = reel.musica_inicio
            if isinstance(pedido, str):
                pedido = 0.0
        else:
            pedido = musica_inicio
        if isinstance(pedido, str):
            pedido = 0.0
        inicio = int(round(float(pedido) * FS)) % total
        indices = (inicio + np.arange(n, dtype=np.int64)) % total
        bruta = faixa[indices].astype(np.float32)
        # Filter, duck by the voice and cut the presence band while the voice speaks.
        processada = np.asarray(_filtro_musica(bruta), dtype=np.float32)
        env_gate = _envelope_sidechain(voz)
        if float(np.max(env_gate, initial=0.0)) > 0.01:
            ganho_sc = (10.0 ** (-5.0 * env_gate / 20.0)).astype(np.float32)
            processada = (processada * ganho_sc[:, None]).astype(np.float32)
            processada = _aplicar_queda_presenca(processada, env_gate, queda_db=3.0)
        fade_in = min(int(round(0.15 * FS)), n)
        fade_out = min(int(round(0.70 * FS)), n)
        if fade_in > 0:
            processada[:fade_in] *= np.linspace(0.0, 1.0, fade_in, endpoint=False,
                                                dtype=np.float32)[:, None]
        if fade_out > 0:
            processada[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, endpoint=False,
                                                  dtype=np.float32)[:, None]
        # Stable relative level: measure the processed music only on speech blocks and
        # adjust its gain until voice - music is reel.musica_lu (± 0.7 dB).
        processada, ganho_db, diferenca_db = _ajustar_nivel_musica(
            voz, processada, float(reel.musica_lu))
        if diferenca_db is None:
            # Silent/no-speech voice: keep the old integrated-LUFS fallback.
            voz_tmp = _escrever_wav_float(temp / 'voz-ajustada.wav', voz)
            voz_lufs, _ = _medir_ebur128(ffmpeg, voz_tmp)
            bruta_tmp = _escrever_wav_float(temp / 'musica-bruta.wav', bruta)
            musica_lufs, _ = _medir_ebur128(ffmpeg, bruta_tmp)
            if voz_lufs is not None and musica_lufs is not None:
                ganho_db = (voz_lufs - float(reel.musica_lu)) - musica_lufs
            processada = (processada * np.float32(10.0 ** (ganho_db / 20.0))).astype(np.float32)
        processada, info_pausa = _aplicar_pausas(voz, processada)
        info_audio.update(info_pausa)
        piada = getattr(reel, 'piada', None)
        if piada is not None:
            dur_palavra = _duracao_palavra_chave(piada, palavras)
            tempos = np.arange(n, dtype=np.float64) / float(FS)
            curva_db = _ganho_piada_db(tempos, piada, dur_palavra)
            processada = (processada * (10.0 ** (curva_db / 20.0))[:, None].astype(np.float32))
            info_audio['piada'] = float(piada)
            info_audio['piada_palavra_s'] = float(dur_palavra)
        info_audio['diferenca_fala_db'] = diferenca_db
        musica = processada.astype(np.float32)
    if musica is None:
        musica = np.zeros_like(voz)

    mistura = (voz + musica).astype(np.float32)
    mix_tmp = _escrever_wav_float(temp / 'mixagem-medida.wav', mistura)
    lufs, pico = _medir_ebur128(ffmpeg, mix_tmp)
    delta_db = 0.0
    if lufs is not None:
        delta_db = -16.0 - lufs
        if pico is not None and pico + delta_db > -1.5:
            delta_db = -1.5 - pico
    ganho_final = 10.0 ** (delta_db / 20.0)
    voz_final = voz * ganho_final
    musica_final = musica * ganho_final
    final_tmp = temp / 'audio-final.wav'
    _escrever_wav_int16(final_tmp, voz_final + musica_final)

    # Safety check after quantization: never leave true peak above -1.5 dBTP.
    _, pico_final = _medir_ebur128(ffmpeg, final_tmp)
    if pico_final is not None and pico_final > -1.5 + 0.01:
        correcao = 10.0 ** ((-1.5 - pico_final) / 20.0)
        voz_final = voz_final * correcao
        musica_final = musica_final * correcao
        _escrever_wav_int16(final_tmp, voz_final + musica_final)

    if os.environ.get('REELS_STEMS', '').strip().lower() in ('1', 'true', 'yes', 'on'):
        _escrever_wav_int16(out_dir / f'{reel.id}-voz.wav', voz_final)
        _escrever_wav_int16(out_dir / f'{reel.id}-musica.wav', musica_final)

    return final_tmp, dict(ganho_db=ganho_db, **info_audio)


# --------------------------------------------------------------------------- camera + composer


def _gerar_camera_cortada(ffmpeg, reel, camera, pieces, corpo, offset, duracao, cam_out,
                          voz_out):
    """Cut + mirror the camera once (1920x1080 30 fps high quality) and extract 48 kHz voice."""
    seek = max(0.0, min(inicio for inicio, _ in corpo) - offset - 1.0)
    comprimento = max(0.05, max(fim for _, fim in corpo) - offset - seek + 0.5)
    entradas = ['-ss', f'{seek:.3f}', '-t', f'{comprimento:.3f}', '-i', str(camera)]
    tem_abertura = len(pieces) > len(corpo)
    if tem_abertura:
        inicio_ab, fim_ab = pieces[0][0], pieces[0][1]
        a_seek = max(0.0, inicio_ab - offset)
        a_len = fim_ab - inicio_ab + 0.5
        entradas += ['-ss', f'{a_seek:.3f}', '-t', f'{a_len:.3f}', '-i', str(camera)]
        frase = fim_ab - inicio_ab
        selecao = select_expression(pieces[1:], offset=offset, seek=seek)
        filtro = (
            f'[1:v]trim=duration={frase:.6f},setpts=PTS-STARTPTS[abv];'
            f"[0:v]select='{selecao}',setpts=N/FRAME_RATE/TB[corpov];"
            f'[abv][corpov]concat=n=2:v=1:a=0,hflip,scale=1920:1080,fps=30,'
            f'format=yuv420p,trim=duration={duracao:.6f}[v];'
            f'[1:a]atrim=duration={frase:.6f},asetpts=PTS-STARTPTS[aba];'
            f"[0:a]aselect='{selecao}',asetpts=N/SR/TB[corpoa];"
            f'[aba][corpoa]concat=n=2:v=0:a=1,aresample=48000,'
            f'atrim=duration={duracao:.6f}[a]'
        )
    else:
        selecao = select_expression(pieces, offset=offset, seek=seek)
        filtro = (
            f"[0:v]select='{selecao}',setpts=N/FRAME_RATE/TB,hflip,scale=1920:1080,"
            f'fps=30,format=yuv420p,trim=duration={duracao:.6f}[v];'
            f"[0:a]aselect='{selecao}',asetpts=N/SR/TB,aresample=48000,"
            f'atrim=duration={duracao:.6f}[a]'
        )
    comando = [
        ffmpeg, '-nostdin', '-v', 'error', '-y', *entradas,
        '-filter_complex', filtro,
        '-map', '[v]', '-an', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '14',
        '-x264-params', 'keyint=1:min-keyint=1:scenecut=0', '-bf', '0',
        '-pix_fmt', 'yuv420p', '-r', '30', '-t', f'{duracao:.6f}', str(cam_out),
        '-map', '[a]', '-vn', '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2',
        '-t', f'{duracao:.6f}', str(voz_out),
    ]
    resultado = subprocess.run(comando, capture_output=True, text=True, encoding='utf-8',
                               errors='replace')
    if resultado.returncode != 0 or not cam_out.is_file() or not voz_out.is_file():
        raise ReelError(
            f'reel {reel.id}: não foi possível preparar a câmera/voz: '
            + (resultado.stderr or f'código {resultado.returncode}')[-2000:]
        )


def _posicoes_legenda(molde):
    """Caption baseline y per scene type for each scene template."""
    if molde == 'R':
        return {'rosto': 690, 'dividida': 690, 'comparacao': 690, 'tela': 690}
    if molde == 'S':
        return {'rosto': 1500, 'dividida': 806, 'comparacao': 863, 'tela': 900}
    return {'dividida': 960, 'rosto': 1560, 'tela': 1365, 'comparacao': 1365}


def _legenda_das_cenas(reel, faixas, palavras, temp):
    """Build the scene-aware ASS with the per-template typography and positions."""
    if getattr(reel, 'tema', None):
        # Com tema a legenda é desenhada em PIL no compositor; o ASS fica só com o cabeçalho.
        return build_ass([], temp / f'{reel.id}.ass', y=1500, max_palavras=1)
    gancho = getattr(reel, 'gancho', None)
    if gancho is not None and not isinstance(gancho, (list, tuple, str)):
        palavras = _palavras_apos_gancho(palavras, float(getattr(gancho, 'ate', 0.0) or 0.0))
    trocas = sorted({fim for _, fim, _ in faixas[:-1]})

    def tipo_em(t):
        return reel.cenas[faixa_no_instante(faixas, t)[2]].tipo

    if reel.molde == 'R':
        return build_ass(
            palavras, temp / f'{reel.id}.ass', y=690, verde='#FFFFFF', branco='#FFFFFF',
            tamanho=100, max_palavras=1, fonte='Segoe UI Black', escala=100, contorno=8,
            italico=True, y_por_tempo=lambda t: 690, trocas=trocas,
            cores_ciclo=['#FFF200', '#22E6E6', '#39FF14', '#FFFFFF'], blur_entrada=True,
        )
    posicoes = _posicoes_legenda(reel.molde)
    if reel.molde == 'S':
        return build_ass(
            palavras, temp / f'{reel.id}.ass', y=1240, verde='#2F9BFF', branco='#FFFFFF',
            tamanho=84, max_palavras=3, fonte='Bahnschrift', escala=82, contorno=6,
            italico=True, y_por_tempo=lambda t: posicoes[tipo_em(t)], trocas=trocas,
        )
    return build_ass(
        palavras, temp / f'{reel.id}.ass', y=1500, verde='#FFE600', branco='#FFFFFF',
        tamanho=86, max_palavras=2, fonte='Segoe UI Black', escala=100, contorno=7,
        italico=True, y_por_tempo=lambda t: posicoes[tipo_em(t)], trocas=trocas,
    )


class _Compositor:
    def __init__(self, spec, reel, info, faixas, centros, midias_cenas, fig_paths,
                 cam_inter, ffmpeg, gancho_path=None, palavras=None):
        self.spec = spec
        self.reel = reel
        self.molde = reel.molde
        self.tema = getattr(reel, 'tema', None)
        self.assunto = getattr(reel, 'assunto', None) or None
        self.assunto_asset = (_asset_assunto(self.assunto, self.tema)
                              if self.assunto else None)
        self.info = info
        self.faixas = faixas
        self.centros = centros
        self._tempos = [p[0] for p in centros]
        self.midias_cenas = midias_cenas
        self.fig_paths = fig_paths
        self.cam_inter = cam_inter
        self.ffmpeg = ffmpeg
        self.palavras = list(palavras or [])
        self.enq = ENQUADRE_PADRAO if reel.enquadre is None else float(reel.enquadre)
        self.n_frames = max(1, int(round(total_duration_por_faixas(faixas))))
        self.assinatura = _asset_assinatura(spec.assinatura)
        gancho = getattr(reel, 'gancho', None)
        entrada = getattr(reel, 'entrada', None)
        tem_gancho_objeto = (gancho is not None
                             and not isinstance(gancho, (list, tuple, str)))
        if entrada is None:
            entrada = 'nenhuma' if tem_gancho_objeto else 'soco'
        self.entrada = str(entrada).strip().lower()
        self.legendas_soco = (self._preparar_legendas_soco()
                              if self.entrada == 'soco' and not self.tema else [])
        self.soco_foco = None
        try:
            gravacao = spec.gravacoes.get(reel.gravacao)
            if gravacao is not None and getattr(gravacao, 'foco', None) is not None:
                self.soco_foco = tuple(float(v) for v in gravacao.foco)
        except Exception:
            self.soco_foco = None
        self.gancho = gancho if (gancho is not None
                                 and not isinstance(gancho, (list, tuple, str))) else None
        self.gancho_ate = float(self.gancho.ate) if self.gancho is not None else 0.0
        self.gancho_path = Path(gancho_path) if gancho_path is not None else None
        self.gancho_foco = tuple(self.gancho.foco) if self.gancho is not None else (0.5, 0.5)
        self.gancho_asset = (_asset_texto_gancho(self.gancho.texto, self.molde)
                             if self.gancho is not None else None)
        if isinstance(gancho, (list, tuple)):
            linhas_tarja = gancho
        elif self.gancho is not None:
            linhas_tarja = [self.gancho.texto]
        else:
            linhas_tarja = []
        self.tarja = _asset_tarja(linhas_tarja, self.tema) if self.molde == 'R' else None
        self.posicoes_legenda = _posicoes_legenda(self.molde)
        self.tamanho_legenda = 100 if self.molde == 'R' else (84 if self.molde == 'S' else 86)
        self.contorno_legenda = 8 if self.molde == 'R' else (6 if self.molde == 'S' else 7)
        self.ordinal_rosto = {}
        ordinal = 0
        for indice, cena in enumerate(reel.cenas):
            if cena.tipo == 'rosto':
                ordinal += 1
                self.ordinal_rosto[indice] = ordinal
        self.comparacao_assets = {
            indice: _assets_comparacao(cena, self.tema)
            for indice, cena in enumerate(reel.cenas) if cena.tipo == 'comparacao'
        }
        self.figurinhas = [_asset_figurinha(caminho) for caminho in fig_paths]
        self.etiqueta_assets = {
            indice: _asset_etiqueta(self.molde, cena.etiqueta, self.tema)
            for indice, cena in enumerate(reel.cenas)
            if getattr(cena, 'etiqueta', None)
        }
        self.destaque_assets = [
            _asset_destaque(self.molde, destaque.texto, getattr(destaque, 'sub', None),
                            getattr(destaque, 'cor', 'amarelo'), self.tema)
            for destaque in (getattr(reel, 'destaques', None) or [])
        ]
        self.faixa_por_indice = {indice: (inicio, fim)
                                 for inicio, fim, indice in faixas}
        self.eventos_legenda_tema = []
        self._eventos_tempos_tema = []
        self._largura_legenda_cena = {}
        if self.tema:
            self.eventos_legenda_tema = self._preparar_legendas_tema()
            self._eventos_tempos_tema = [evento[0]
                                         for evento in self.eventos_legenda_tema]
        self.cortes_quadro = [int(math.ceil(fim * FPS - 1e-6))
                              for _, fim, _ in faixas[:-1]]
        # The hook -> first scene boundary uses the template's cut transition (S/T).
        if self.gancho is not None and self.gancho_ate > 0 and self.molde in ('S', 'T'):
            corte_gancho = int(math.ceil(self.gancho_ate * FPS - 1e-6))
            if corte_gancho > 0 and corte_gancho not in self.cortes_quadro:
                self.cortes_quadro.insert(0, corte_gancho)
        self.camera_pipe = None
        self.hook_midia = None
        self.medias = {}
        self._masters = {}
        self.video_tempos = self._montar_tempos_video()

    def _montar_tempos_video(self):
        """Tempo de leitura de cada vídeo: `inicio` explícito ou relógio do reel."""
        primeiro_implicito = {}
        configs = {}
        for inicio_faixa, _fim, indice in self.faixas:
            if indice >= len(self.reel.cenas):
                continue
            cena = self.reel.cenas[indice]
            caminhos = self.midias_cenas.get(indice) or {}
            for chave, caminho in caminhos.items():
                if Path(caminho).suffix.lower() not in VIDEO_EXTENSIONS:
                    continue
                if cena.tipo == 'comparacao':
                    inicios = cena.inicios
                    if inicios is not None:
                        lado = 0 if chave == 'midia0' else 1
                        valor = inicios[lado] if lado < len(inicios) else None
                    else:
                        valor = None
                else:
                    valor = cena.inicio
                if valor is None:
                    chave_video = os.path.normcase(str(Path(caminho).resolve()))
                    if chave_video not in primeiro_implicito:
                        primeiro_implicito[chave_video] = float(inicio_faixa)
                    configs[(indice, chave)] = dict(
                        inicio=None, ancora=primeiro_implicito[chave_video])
                else:
                    configs[(indice, chave)] = dict(inicio=float(valor), ancora=None)
        return configs

    def _corte_da_cena(self, indice, chave):
        cena = self.reel.cenas[indice]
        if cena.tipo == 'comparacao':
            if cena.cortes is not None:
                lado = 0 if chave == 'midia0' else 1
                if lado < len(cena.cortes):
                    return cena.cortes[lado]
            return cena.corte
        return cena.corte

    def centro_em(self, t):
        if not self.centros:
            return 960.0
        if t <= self.centros[0][0]:
            return float(self.centros[0][1])
        if t >= self.centros[-1][0]:
            return float(self.centros[-1][1])
        i = bisect.bisect_right(self._tempos, t) - 1
        t0, x0 = self.centros[i]
        t1, x1 = self.centros[i + 1]
        if t1 <= t0:
            return float(x1)
        f = (t - t0) / (t1 - t0)
        return float(x0 + (x1 - x0) * f)

    def reiniciar_fontes(self):
        self.camera_pipe = _PipeCamera(self.ffmpeg, self.cam_inter)
        self.medias = {}
        self._cache_midia = {}
        for indice, caminhos in self.midias_cenas.items():
            for chave, caminho in caminhos.items():
                self.medias[(indice, chave)] = _Midia(
                    caminho, self.reel.id, self.video_tempos.get((indice, chave)))
        if self.gancho is not None and self.gancho_path is not None:
            cfg = dict(inicio=float(self.gancho.inicio or 0.0), ancora=None)
            self.hook_midia = _Midia(self.gancho_path, self.reel.id, cfg)
        else:
            self.hook_midia = None

    def fechar_fontes(self):
        if self.camera_pipe is not None:
            self.camera_pipe.fechar()
            self.camera_pipe = None
        if self.hook_midia is not None:
            self.hook_midia.fechar()
            self.hook_midia = None
        for midia in self.medias.values():
            midia.fechar()
        self.medias = {}

    def _e_imagem(self, indice, chave):
        return self.medias[(indice, chave)].e_imagem

    def _quadro_midia(self, indice, chave, t_local, out_w, out_h, zoom=1.0,
                      foco=(0.5, 0.5), copia=False, zoom_max=None, t_global=None):
        midia = self.medias[(indice, chave)]
        cache = getattr(self, '_cache_midia', None)
        fx, fy = float(foco[0]), float(foco[1])
        corte = self._corte_da_cena(indice, chave)
        limite = max(1.0, float(zoom_max if zoom_max is not None else zoom))
        if midia.e_video:
            midia.configurar_video(int(out_w), int(out_h), (fx, fy), limite, corte)
            master_video = midia.quadro_master(t_local, t_global)
            master = dict(midia._master_geom, imagem=master_video)
            return recortar_master(master, zoom=zoom, foco=(fx, fy))
        bruto = aplicar_corte(midia.imagem, corte)
        if abs(zoom - 1.0) < 1e-9 and abs(fx - 0.5) < 1e-9 and abs(fy - 0.5) < 1e-9:
            if cache is None:
                cache = self._cache_midia = {}
            chave_cache = (indice, chave, int(out_w), int(out_h), corte)
            if chave_cache not in cache:
                cache[chave_cache] = recortar_midia(bruto, out_w, out_h, zoom=1.0,
                                                    foco=foco)
            quadro = cache[chave_cache]
            return quadro.copy() if copia else quadro
        if zoom <= limite + 1e-6:
            chave_m = (str(midia.caminho), int(out_w), int(out_h),
                       round(fx, 4), round(fy, 4), round(limite, 4), corte)
            master = self._masters.get(chave_m)
            if master is None:
                if len(self._masters) >= 32:
                    self._masters.clear()
                master = preparar_master(bruto, int(out_w), int(out_h),
                                         (fx, fy), limite)
                self._masters[chave_m] = master
            return recortar_master(master, zoom=zoom, foco=(fx, fy))
        return recortar_midia(bruto, out_w, out_h, zoom=zoom, foco=foco)

    def _preparar_legendas_soco(self):
        """Caption events for the first 6 frames, drawn into the composed frame."""
        if not self.palavras:
            return []
        if self.molde == 'R':
            max_palavras, fonte, variacao = 1, 'seguibli.ttf', None
            tamanho, contorno, escala = 100, 8, 100
            paleta = ['#FFF200', '#22E6E6', '#39FF14', '#FFFFFF']
            verde, branco = None, '#FFFFFF'
        elif self.molde == 'S':
            max_palavras, fonte, variacao = 3, 'bahnschrift.ttf', 'Bold'
            tamanho, contorno, escala = 84, 6, 82
            paleta = None
            verde, branco = '#2F9BFF', '#FFFFFF'
        else:
            max_palavras, fonte, variacao = 2, 'seguibli.ttf', None
            tamanho, contorno, escala = 86, 7, 100
            paleta = None
            verde, branco = '#FFE600', '#FFFFFF'
        cache = {}
        eventos = []
        indice_palavra = 0
        for grupo in group_words(self.palavras, max_palavras=max_palavras):
            cores_grupo = None
            if paleta:
                cores_grupo = [paleta[(indice_palavra + i) % len(paleta)]
                               for i in range(len(grupo))]
            indice_palavra += len(grupo)
            for inicio, fim, destaque in _segments(grupo):
                if fim <= 0 or inicio >= SOCO_FIM_TEMPO:
                    continue
                partes = []
                for indice, palavra in enumerate(grupo):
                    texto = str(palavra['t']).upper()
                    if cores_grupo:
                        cor = cores_grupo[indice]
                    elif destaque is not None and indice == destaque:
                        cor = verde
                    else:
                        cor = branco
                    partes.append((texto, cor))
                chave = tuple(partes)
                asset = cache.get(chave)
                if asset is None:
                    asset = _asset_legenda_soco(
                        partes, fonte, variacao, tamanho, contorno, escala)
                    cache[chave] = asset
                eventos.append((float(inicio), float(fim), asset))
        return eventos

    def _desenhar_legenda_soco(self, frame, t):
        if not self.legendas_soco:
            return
        for inicio, fim, asset in self.legendas_soco:
            if not (inicio - 1e-6 <= t < fim - 1e-6):
                continue
            if self.molde == 'R':
                y = 690
            else:
                try:
                    faixa = faixa_no_instante(self.faixas, t)
                    tipo = self.reel.cenas[faixa[2]].tipo
                    y = self.posicoes_legenda.get(tipo, 1500)
                except Exception:
                    y = self.posicoes_legenda.get('rosto', 1500)
            bh, bw = asset[0].shape[:2]
            _blit_asset(frame, asset, int(round(W / 2.0 - bw / 2.0)),
                        int(round(float(y) - bh / 2.0)))
            return

    def _preparar_legendas_tema(self):
        """Eventos de legenda do tema (mesmo agrupamento e tempos do molde)."""
        if not self.palavras or not self.tema:
            return []
        max_palavras = 1 if self.molde == 'R' else (3 if self.molde == 'S' else 2)
        eventos = []
        for grupo in group_words(self.palavras, max_palavras=max_palavras):
            palavras_t = tuple(temas.texto_legenda(self.tema, p.get('t', ''))
                               for p in grupo)
            for inicio, fim, destaque in _segments(grupo):
                if fim - inicio < 0.01:
                    continue
                eventos.append((float(inicio), float(fim), palavras_t, destaque))
        eventos.sort(key=lambda item: item[0])
        return eventos

    def _evento_legenda_tema(self, t):
        if not self.eventos_legenda_tema:
            return None
        pos = bisect.bisect_right(self._eventos_tempos_tema, float(t) + 1e-9) - 1
        if pos < 0:
            return None
        evento = self.eventos_legenda_tema[pos]
        if float(t) < evento[1] - 1e-6:
            return evento
        return None

    def _metricas_legenda_cena(self, indice):
        """(largura, altura) máximas das legendas que aparecem nessa cena."""
        cache = self._largura_legenda_cena
        if indice in cache:
            return cache[indice]
        faixa = self.faixa_por_indice.get(indice)
        largura = altura = 0
        if faixa is not None and self.tema:
            inicio, fim = faixa
            for ev_inicio, ev_fim, palavras, _dest in self.eventos_legenda_tema:
                if ev_inicio < fim and ev_fim > inicio:
                    medidas = temas.metricas_legenda(self.tema, palavras)
                    largura = max(largura, medidas['largura'])
                    altura = max(altura, medidas['altura'])
        cache[indice] = (largura, altura)
        return largura, altura

    def _desenhar_legenda_tema(self, frame, t):
        evento = self._evento_legenda_tema(t)
        if evento is None:
            return
        inicio, _fim, palavras, destaque = evento
        if destaque is None:
            passo = 0
        else:
            quadro = int(math.floor((float(t) - inicio) * float(FPS) + 1e-6))
            passo = min(2, max(0, quadro))
        asset = temas.asset_legenda(
            self.tema, palavras, -1 if destaque is None else destaque, passo)
        if asset is None:
            return
        bh, bw = asset[0].shape[:2]
        if self.molde == 'R':
            y = 690.0
        else:
            try:
                faixa = faixa_no_instante(self.faixas, t)
                tipo = self.reel.cenas[faixa[2]].tipo
                y = float(self.posicoes_legenda.get(tipo, 1500))
            except Exception:
                y = float(self.posicoes_legenda.get('rosto', 1500))
        _blit_asset(frame, asset, int(round(W / 2.0 - bw / 2.0)),
                    int(round(y - bh / 2.0)))

    def _centro_soco(self, t):
        """Focus point (normalized) for the opening punch: recording `foco`, else center."""
        if self.soco_foco is not None:
            return self.soco_foco
        if not self.centros:
            return (0.5, 0.5)
        centro = self.centro_em(t)
        if abs(float(centro) - 960.0) < 1e-3:
            return (0.5, 0.5)
        try:
            faixa = faixa_no_instante(self.faixas, t)
            indice = faixa[2]
            cena = self.reel.cenas[indice]
        except Exception:
            return (0.5, 0.5)
        if cena.tipo != 'rosto':
            return (0.5, 0.5)
        if self.molde == 'R':
            geo = retangulo_rosto(centro, 1920, 1080, W, H, 1000.0, self.enq, 1.0)
        else:
            zoom = zoom_rosto(self.molde, self.ordinal_rosto.get(indice, 1), 0.0)
            geo = retangulo_rosto(centro, 1920, 1080, W, H, 1080.0, 0.0, zoom)
        x0, _, x1, _ = geo
        x = (float(centro) - float(x0)) / float(max(1, x1 - x0))
        return (min(1.0, max(0.0, x)), 0.5)

    def _quadro_gancho(self, i, t):
        """Full-screen hook frame: media (video normal / image 1.00->1.08) + big text."""
        midia = self.hook_midia
        if midia is None:
            return np.zeros((H, W, 3), dtype=np.uint8)
        foco = self.gancho_foco
        if midia.e_video:
            midia.configurar_video(W, H, foco, 1.0, None)
            master_video = midia.quadro_master(t, t)
            master = dict(midia._master_geom, imagem=master_video)
            frame = recortar_master(master, zoom=1.0, foco=foco)
        else:
            chave_m = (str(midia.caminho), W, H, round(float(foco[0]), 4),
                       round(float(foco[1]), 4), 1.08)
            master = self._masters.get(chave_m)
            if master is None:
                if len(self._masters) >= 32:
                    self._masters.clear()
                master = preparar_master(midia.imagem, W, H, foco, 1.08)
                self._masters[chave_m] = master
            prog = min(1.0, max(0.0, float(t) / max(1e-6, self.gancho_ate)))
            zoom = 1.0 + 0.08 * prog
            frame = recortar_master(master, zoom=zoom, foco=foco)
        if self.gancho_asset is not None:
            escala = escala_gancho(i)
            asset = (_escala_asset(self.gancho_asset, escala)
                     if abs(escala - 1.0) > 1e-3 else self.gancho_asset)
            bh, bw = asset[0].shape[:2]
            _blit_asset(frame, asset, int(round((W - bw) / 2.0)),
                        int(round((H - bh) / 2.0)))
        return frame

    def _rosto(self, indice, cena, cam_frame, t, prog):
        centro = self.centro_em(t)
        if self.molde == 'R':
            return recortar_rosto(cam_frame, centro, W, H, 1000.0, self.enq, 1.0)
        prog = min(1.0, max(0.0, float(prog)))
        # Full-height camera frame (1080 lines, 9:16 crop) anchored at the top: hair and
        # chin stay inside the frame whenever the camera itself has them.
        zoom = zoom_rosto(self.molde, self.ordinal_rosto.get(indice, 1), prog)
        return recortar_rosto(cam_frame, centro, W, H, 1080.0, 0.0, zoom)

    def _dividida(self, indice, cena, cam_frame, t, local, prog):
        imagem = self._e_imagem(indice, 'midia')
        zoom_img = (1.0 + 0.08 * prog) if imagem else 1.0
        centro = self.centro_em(t)
        foco = cena.foco or (0.5, 0.5)
        if self.molde == 'R':
            face = recortar_rosto(cam_frame, centro, W, 845, 920.0, self.enq, 1.0)
            midia = self._quadro_midia(indice, 'midia', local, W, 1075, zoom=zoom_img,
                                       foco=foco, zoom_max=1.08, t_global=t)
            saida = np.empty((H, W, 3), dtype=np.uint8)
            saida[:845] = face
            saida[845:] = midia
            if self.tarja is not None:
                bh, bw = self.tarja[0].shape[:2]
                _blit_asset(saida, self.tarja, (W - bw) // 2,
                            int(round(TITLE_Y - bh / 2.0)))
            return saida
        if self.molde == 'S':
            midia = self._quadro_midia(indice, 'midia', local, W, 851, zoom=zoom_img,
                                       foco=foco, zoom_max=1.08, t_global=t)
            face = recortar_rosto(cam_frame, centro, W, 1159, 920.0, self.enq, 1.0)
            saida = np.empty((H, W, 3), dtype=np.uint8)
            saida[:761] = midia[:761]
            a = ((np.arange(90, dtype=np.float32) + 0.5) / 90.0)[:, None, None]
            faixa = (midia[761:851].astype(np.float32) * (1.0 - a)
                     + face[:90].astype(np.float32) * a)
            saida[761:851] = np.clip(faixa, 0, 255).astype(np.uint8)
            saida[851:] = face[90:1159]
            return saida
        midia = self._quadro_midia(indice, 'midia', local, W, 990, zoom=zoom_img,
                                   foco=foco, zoom_max=1.08, t_global=t)
        face = recortar_rosto(cam_frame, centro, W, 990, 900.0, self.enq, 1.0)
        saida = np.empty((H, W, 3), dtype=np.uint8)
        saida[:930] = face[:930]
        a = ((np.arange(60, dtype=np.float32) + 0.5) / 60.0)[:, None, None]
        faixa = (face[930:990].astype(np.float32) * (1.0 - a)
                 + midia[:60].astype(np.float32) * a)
        saida[930:990] = np.clip(faixa, 0, 255).astype(np.uint8)
        saida[990:] = midia[60:990]
        return saida

    def _tela(self, indice, cena, i, local, prog):
        z0, z1 = cena.zoom if cena.zoom else (1.0, 1.12)
        zoom = z0 + (z1 - z0) * min(1.0, max(0.0, prog))
        desfoque = 0.0
        if self.molde == 'R':
            _, fim = self.faixa_por_indice[indice]
            fim_quadro = int(math.ceil(fim * FPS - 1e-6))
            restantes = fim_quadro - i
            if 1 <= restantes <= 5:
                q = 5 - restantes
                b = (q + 1) / 5.0
                zoom = z1 + (max(1.45, z1) - z1) * (b ** 1.4)
                desfoque = 7.5 * (b ** 1.2)
        frame = self._quadro_midia(indice, 'midia', local, W, H, zoom=zoom,
                                   foco=cena.foco or (0.5, 0.5), copia=True,
                                   zoom_max=max(1.0, z0, z1), t_global=i / float(FPS))
        if desfoque > 0.25:
            frame = cv2.GaussianBlur(frame, (0, 0), sigmaX=desfoque, sigmaY=desfoque)
        return frame

    def _comparacao(self, indice, cena, i, local, prog):
        inicio, _ = self.faixa_por_indice[indice]
        inicio_quadro = int(math.ceil(inicio * FPS - 1e-6))
        quadro_local = max(0, i - inicio_quadro)
        labels, seals = self.comparacao_assets[indice]
        canvas = _fundo_vinheta().copy()
        dy_rotulos_1 = self._delta_rotulos_comparacao(MONITOR_1_Y)
        dy_rotulos_2 = self._delta_rotulos_comparacao(MONITOR_2_Y)

        foco = cena.foco or (0.5, 0.5)
        t_global = i / float(FPS)
        midia1 = self._quadro_midia(indice, 'midia0', local, MONITOR_W, MONITOR_H,
                                    foco=foco, t_global=t_global)
        self._desenhar_monitor(canvas, MONITOR_1_Y, midia1, labels[0], seals[0],
                               dy_rotulos_1)

        # The second monitor enters 8 frames later, rising 60 px with opacity.
        if quadro_local >= 8:
            midia2 = self._quadro_midia(indice, 'midia1', local, MONITOR_W, MONITOR_H,
                                        foco=foco, t_global=t_global)
            if quadro_local < 16:
                p = (quadro_local - 8) / 8.0
                opacity = easing(p)
                if opacity > 0.001:
                    dy = int(round(60.0 * (1.0 - easing(p))))
                    base = _fundo_vinheta()
                    layer = base.copy()
                    # background inside ROI aligned to the shifted destination
                    y_src = ROI_Y + dy
                    y_fim = min(H, y_src + ROI_H)
                    layer[ROI_Y:ROI_Y + (y_fim - y_src), ROI_X:ROI_X + ROI_W] = \
                        base[y_src:y_fim, ROI_X:ROI_X + ROI_W]
                    self._desenhar_monitor2(layer, indice, labels, seals, midia2,
                                            quadro_local, dy_rotulos_2)
                    roi = layer[ROI_Y:ROI_Y + ROI_H, ROI_X:ROI_X + ROI_W]
                    y0 = ROI_Y + dy
                    y1 = min(H, y0 + ROI_H)
                    h = min(y1 - y0, ROI_H, y_fim - y_src)
                    if h > 0:
                        destino = canvas[y0:y0 + h, ROI_X:ROI_X + ROI_W]
                        if opacity >= 0.999:
                            destino[:] = roi[:h]
                        else:
                            destino[:] = np.clip(
                                destino.astype(np.float32) * (1.0 - opacity)
                                + roi[:h].astype(np.float32) * opacity,
                                0, 255).astype(np.uint8)
            else:
                self._desenhar_monitor2(canvas, indice, labels, seals, midia2,
                                        quadro_local, dy_rotulos_2)
        return canvas

    def _delta_rotulos_comparacao(self, y_tela):
        """How far the label+seal set must go down to clear the subject band."""
        if not self._tem_assunto():
            return 0
        asset = self._asset_assunto_ativo()
        if asset is None:
            return 0
        base_faixa = ASSUNTO_Y + asset[0].shape[0] / 2.0
        topo_rotulo = float(y_tela) + SCREEN_MARGIN - (LABEL_CONTORNO + 2)
        delta = (base_faixa + 14.0) - topo_rotulo
        return max(0, int(math.ceil(delta))) if delta > 1e-9 else 0

    def _desenhar_monitor(self, canvas, y_tela, midia, label, seal, dy_rotulos=0):
        canvas[y_tela:y_tela + MONITOR_H, MONITOR_X:MONITOR_X + MONITOR_W] = midia
        _blit_asset(canvas, _asset_moldura(), FRAME_X, y_tela - FRAME_BORDA)
        pad = LABEL_CONTORNO + 2
        _blit_asset(canvas, label, MONITOR_X + SCREEN_MARGIN - pad,
                    y_tela + SCREEN_MARGIN - pad + int(dy_rotulos))
        if seal is not None:
            bh, bw = seal[0].shape[:2]
            _blit_asset(canvas, seal, MONITOR_X + MONITOR_W - SCREEN_MARGIN - bw,
                        y_tela + SCREEN_MARGIN + int(dy_rotulos))

    def _desenhar_monitor2(self, canvas, indice, labels, seals, midia2, quadro_local,
                           dy_rotulos=0):
        self._desenhar_monitor(canvas, MONITOR_2_Y, midia2, labels[1], None,
                               dy_rotulos)
        s2 = seals[1]
        if s2 is not None:
            escala = escala_pop(quadro_local)
            if escala > 0.01:
                base_h, base_w = s2[0].shape[:2]
                cx = MONITOR_X + MONITOR_W - SCREEN_MARGIN - base_w / 2.0
                cy = MONITOR_2_Y + SCREEN_MARGIN + base_h / 2.0 + int(dy_rotulos)
                fator = min(1.2, escala)
                asset = (_escala_asset(s2, fator)
                         if abs(fator - 1.0) > 1e-3 else s2)
                bh, bw = asset[0].shape[:2]
                _blit_asset(canvas, asset, int(round(cx - bw / 2.0)),
                            int(round(cy - bh / 2.0)))

    def _desenhar_assinatura(self, frame):
        if self.assinatura is None:
            return
        bh, bw = self.assinatura[0].shape[:2]
        _blit_asset(frame, self.assinatura, (W - bw) // 2, 1700 - bh // 2)

    def _texto_assunto(self):
        return (getattr(self, 'assunto', None)
                or getattr(getattr(self, 'reel', None), 'assunto', None) or '')

    def _asset_assunto_ativo(self):
        asset = getattr(self, 'assunto_asset', None)
        if asset is None:
            texto = self._texto_assunto()
            if texto:
                asset = _asset_assunto(texto, getattr(self, 'tema', None))
                self.assunto_asset = asset
        return asset

    def _tem_assunto(self):
        return self._asset_assunto_ativo() is not None

    def _desenhar_assunto(self, frame):
        """Fixed subject band, always visible and drawn above every scene element."""
        asset = self._asset_assunto_ativo()
        if asset is None:
            return
        bh, bw = asset[0].shape[:2]
        _blit_asset(frame, asset, int(round((W - bw) / 2.0)),
                    int(round(ASSUNTO_Y - bh / 2.0)))

    def _limites_legenda(self, tipo_cena):
        """Conservative vertical span (top, bottom) of the caption of the current scene."""
        y = float(self.posicoes_legenda.get(tipo_cena, 1500))
        meia = 0.5 * float(self.tamanho_legenda) + float(self.contorno_legenda) + 2.0
        return y - meia, y + meia

    def _desenhar_figurinhas(self, frame, t, tipo_cena):
        if not self.figurinhas:
            return
        for figurinha, asset in zip(self.reel.figurinhas, self.figurinhas):
            if not (figurinha.de <= t < figurinha.ate):
                continue
            escala = escala_figurinha(t, figurinha.de, figurinha.ate, FPS)
            if escala <= 0.01:
                continue
            usado = _escala_asset(asset, escala) if abs(escala - 1.0) > 1e-3 else asset
            bh, bw = usado[0].shape[:2]
            altura_limite = asset[0].shape[0] * 1.12
            y = centro_figurinha(tipo_cena, altura_limite, self.posicoes_legenda,
                                 self.tamanho_legenda, self.contorno_legenda)
            _blit_asset(frame, usado, int(round(540 - bw / 2.0)),
                        int(round(y - bh / 2.0)))

    def _desenhar_etiqueta(self, frame, t, inicio):
        """Pill label in the upper-left corner of the scene's media area."""
        etiquetas = getattr(self, 'etiqueta_assets', None)
        if not etiquetas:
            return
        try:
            faixa = faixa_no_instante(self.faixas, t)
            indice = faixa[2]
            asset = etiquetas.get(indice)
            if asset is None:
                return
            cena = self.reel.cenas[indice]
            tema = getattr(self, 'tema', None)
            if tema == 'oferta':
                quadro = int(math.floor((float(t) - float(inicio)) * float(FPS) + 1e-6))
                animado = temas.etiqueta_no_quadro(
                    tema, getattr(cena, 'etiqueta', ''), max(0, quadro))
                if animado is not None:
                    asset = animado
            bh, bw = asset[0].shape[:2]
            x, y = posicao_etiqueta(self.molde, cena.tipo, bw, t, inicio=inicio,
                                    com_assunto=self._tem_assunto())
            if tema:
                obstaculos = []
                if self.molde == 'R' and cena.tipo == 'dividida' and self.tarja is not None:
                    th, tw = self.tarja[0].shape[:2]
                    topo = int(round(TITLE_Y - th / 2.0))
                    esq = (W - tw) // 2
                    obstaculos.append((float(topo), float(topo + th), float(esq),
                                       float(esq + tw)))
                if self.molde == 'T':
                    maxw, maxh = self._metricas_legenda_cena(indice)
                    if maxw > 0:
                        y_cap = float(self.posicoes_legenda.get(cena.tipo, 1500))
                        obstaculos.append((y_cap - maxh / 2.0, y_cap + maxh / 2.0,
                                           W / 2.0 - maxw / 2.0, W / 2.0 + maxw / 2.0))
                if obstaculos:
                    y = temas.ajustar_y_etiqueta(x, y, bw, bh, obstaculos)
            _blit_asset(frame, asset, x, y)
        except Exception:
            return

    def _desenhar_destaques(self, frame, t):
        """Giant stamp highlights; the word-by-word caption is kept by the ASS layer."""
        reel = getattr(self, 'reel', None)
        lista = getattr(reel, 'destaques', None) or []
        assets = getattr(self, 'destaque_assets', None)
        if not lista or not assets:
            return
        try:
            faixa = faixa_no_instante(self.faixas, t)
            cena = self.reel.cenas[faixa[2]]
            tipo = cena.tipo
        except Exception:
            tipo = 'tela'
        posicoes = getattr(self, 'posicoes_legenda', None) or _posicoes_legenda(self.molde)
        tema = getattr(self, 'tema', None)
        if tema:
            for destaque, asset in zip(lista, assets):
                if asset is None:
                    continue
                try:
                    de, ate = float(destaque.de), float(destaque.ate)
                except (AttributeError, TypeError, ValueError):
                    continue
                if t < de - 1e-6 or t >= ate - 1e-6:
                    continue
                opacidade = opacidade_carimbo(t, ate)
                if opacidade <= 1e-4:
                    continue
                quadro = int(math.floor((float(t) - de) * float(FPS) + 1e-6))
                base_asset = temas.destaque_no_quadro(
                    tema, destaque.texto, getattr(destaque, 'sub', None), quadro)
                if base_asset is None:
                    continue
                escala, dx, dy = temas.transformacao_entrada(tema, quadro)
                if tema == 'oferta':
                    tx, ty = tremor_carimbo(quadro)
                    dx += tx
                    dy += ty
                if escala <= 1e-3:
                    continue
                usado = _escala_asset(base_asset, escala) if abs(escala - 1.0) > 1e-3 else base_asset
                bh, bw = usado[0].shape[:2]
                cx, cy = posicao_destaque(self.molde, tipo, posicoes)
                _blit_asset(frame, usado,
                            int(round(cx + dx - bw / 2.0)),
                            int(round(cy + dy - bh / 2.0)), opacity=opacidade)
            return
        for destaque, asset in zip(lista, assets):
            if asset is None:
                continue
            try:
                estado = estado_destaque(t, destaque.de, destaque.ate)
            except (AttributeError, TypeError, ValueError):
                continue
            if estado is None:
                continue
            escala, dx, dy, opacidade, _quadro = estado
            usado = _escala_asset(asset, escala) if abs(escala - 1.0) > 1e-3 else asset
            bh, bw = usado[0].shape[:2]
            cx, cy = posicao_destaque(self.molde, tipo, posicoes)
            _blit_asset(frame, usado,
                        int(round(cx + dx - bw / 2.0)),
                        int(round(cy + dy - bh / 2.0)), opacity=opacidade)

    def _whip_do_quadro(self, i):
        for corte in self.cortes_quadro:
            params = whip_params(i, corte)
            if params is not None:
                return params
        return None

    def _clarao_do_quadro(self, i):
        for corte in self.cortes_quadro:
            info = flash_clarao(i, corte)
            if info is not None:
                return info
        return None

    def compor_quadro(self, i, frame_camera):
        t = i / float(FPS)
        em_gancho = self.gancho is not None and t < self.gancho_ate - 1e-9
        if em_gancho:
            frame = self._quadro_gancho(i, t)
        else:
            faixa = faixa_no_instante(self.faixas, t)
            inicio, fim, indice = faixa
            cena = self.reel.cenas[indice]
            local = max(0.0, t - inicio)
            duracao_cena = max(1e-6, fim - inicio)
            prog = min(1.0, max(0.0, local / duracao_cena))
            if cena.tipo == 'rosto':
                frame = self._rosto(indice, cena, frame_camera, t, prog)
            elif cena.tipo == 'dividida':
                frame = self._dividida(indice, cena, frame_camera, t, local, prog)
            elif cena.tipo == 'tela':
                frame = self._tela(indice, cena, i, local, prog)
            else:
                frame = self._comparacao(indice, cena, i, local, prog)
            self._desenhar_figurinhas(frame, t, cena.tipo)
            self._desenhar_etiqueta(frame, t, inicio)
            self._desenhar_destaques(frame, t)
            self._desenhar_assinatura(frame)
            if getattr(self, 'tema', None):
                self._desenhar_legenda_tema(frame, t)
        # The subject band sits above every scene element; only whip/flash cover it.
        self._desenhar_assunto(frame)
        if self.molde == 'S':
            params = self._whip_do_quadro(i)
            if params is not None:
                frame = aplicar_whip(frame, params)
        elif self.molde == 'T':
            info = self._clarao_do_quadro(i)
            if info is not None:
                frame = aplicar_clarao(frame, info)
        # Opening punch: captions and watermark are already in the composed frame,
        # so they zoom and blur together with the picture (like the reference reels).
        if self.entrada == 'soco' and 0 <= int(i) < SOCO_QUADROS:
            if not em_gancho:
                self._desenhar_legenda_soco(frame, t)
            escala, sigma = parametros_soco(i)
            if escala > 1.0 + 1e-9 or sigma > 1e-6:
                frame = aplicar_soco(frame, escala, sigma, self._centro_soco(t))
        return frame

    def render_video(self, codec, ass_path, saida_video):
        """Composite all frames into `saida_video`; return (ok, error_text)."""
        args = [
            self.ffmpeg, '-nostdin', '-v', 'error', '-y',
            '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', str(FPS),
            '-i', '-',
            '-vf', f"ass='{filter_path(ass_path)}'",
            *encoding.encoder_args(codec, {}, dict(width=W, height=H, fps=FPS),
                                   cpu_pix_fmt=True),
            '-an', '-r', str(FPS), '-t', f'{self.n_frames / float(FPS):.6f}',
            str(saida_video),
        ]
        if saida_video.exists():
            try:
                saida_video.unlink()
            except OSError:
                pass
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE)
        self.reiniciar_fontes()
        erro_pipe = None
        escritor = _EscritorVideo(proc.stdin)
        try:
            for i in range(self.n_frames):
                frame_camera = self.camera_pipe.ler()
                frame = self.compor_quadro(i, frame_camera)
                if not escritor.escrever(frame):
                    erro_pipe = escritor.erro or 'o encoder FFmpeg encerrou a entrada antes do fim'
                    break
        finally:
            self.fechar_fontes()
            escritor.fechar()
            if erro_pipe is None and escritor.erro:
                erro_pipe = escritor.erro
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except Exception:
                pass
        texto_erro = ''
        try:
            texto_erro = (proc.stderr.read() or b'').decode('utf-8', 'replace') if proc.stderr else ''
        except Exception:
            texto_erro = ''
        codigo = proc.wait()
        if erro_pipe:
            return False, (texto_erro or erro_pipe)
        if codigo != 0:
            return False, (texto_erro or f'código {codigo}')
        if not saida_video.is_file() or saida_video.stat().st_size == 0:
            return False, 'ffmpeg terminou sem gerar o vídeo'
        return True, ''


def total_duration_por_faixas(faixas):
    if not faixas:
        return 0.0
    return float(faixas[-1][1])


def _credito_de_fonte(caminho_fonte):
    """One credit line from a `.fonte.txt` file (ready credit when fields exist)."""
    try:
        texto = Path(caminho_fonte).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    campos = {}
    for linha in texto.splitlines():
        if ':' in linha:
            chave, valor = linha.split(':', 1)
            campos.setdefault(chave.strip().lower(), valor.strip())
    if campos.get('credito') or campos.get('crédito'):
        return campos.get('credito') or campos.get('crédito')
    titulo = campos.get('título') or campos.get('titulo')
    autor = campos.get('autor')
    licenca = campos.get('licença') or campos.get('licenca')
    if titulo and autor and licenca:
        return f'{titulo} — {autor}, {licenca}'
    for linha in texto.splitlines():
        if linha.strip():
            return linha.strip()
    return ''


def _escrever_creditos(out_dir, reel_id, caminhos):
    """Write `<id>-creditos.txt` with one deduplicated line per credited media."""
    linhas = []
    vistos_arquivos = set()
    vistos_linhas = set()
    for caminho in caminhos or []:
        if not caminho:
            continue
        caminho = Path(caminho)
        try:
            chave = str(caminho.resolve()).casefold()
        except OSError:
            chave = str(caminho).casefold()
        if chave in vistos_arquivos:
            continue
        vistos_arquivos.add(chave)
        fonte = caminho.with_suffix('.fonte.txt')
        if not fonte.is_file():
            continue
        linha = _credito_de_fonte(fonte)
        if not linha:
            continue
        chave_linha = ' '.join(linha.split()).casefold()
        if chave_linha in vistos_linhas:
            continue
        vistos_linhas.add(chave_linha)
        linhas.append(linha)
    if not linhas:
        return None
    destino = Path(out_dir) / f'{reel_id}-creditos.txt'
    destino.write_text('\n'.join(linhas) + '\n', encoding='utf-8')
    return destino


def _mux_audio(ffmpeg, video_sem_audio, audio_wav, destino, duracao):
    comando = [
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-i', str(video_sem_audio), '-i', str(audio_wav),
        '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy',
        '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2',
        '-t', f'{duracao:.6f}', '-movflags', '+faststart', str(destino),
    ]
    resultado = subprocess.run(comando, capture_output=True, text=True, encoding='utf-8',
                               errors='replace')
    if resultado.returncode != 0 or not destino.is_file() or destino.stat().st_size == 0:
        raise ReelError(
            'falha ao juntar vídeo e áudio do reel: '
            + (resultado.stderr or f'código {resultado.returncode}')[-2000:]
        )


def render_cenas(spec, reel, camera, info, pieces, corpo, palavras, gravacao,
                 out_dir, destino):
    """Render one scene-template reel (R, S or T)."""
    ffmpeg = media.binary('ffmpeg')
    duracao = total_duration(pieces)
    n_frames = max(1, int(round(duracao * FPS)))
    duracao_real = n_frames / float(FPS)

    midias_cenas = {}
    fig_paths = []
    for indice, cena in enumerate(reel.cenas):
        caminhos = {}
        if cena.tipo in ('dividida', 'tela'):
            caminhos['midia'] = spec.caminho_midia(reel, cena.midia)
        elif cena.tipo == 'comparacao':
            caminhos['midia0'] = spec.caminho_midia(reel, cena.midias[0])
            caminhos['midia1'] = spec.caminho_midia(reel, cena.midias[1])
        midias_cenas[indice] = caminhos
    for figurinha in reel.figurinhas:
        fig_paths.append(spec.caminho_midia(reel, figurinha.midia))

    gancho = getattr(reel, 'gancho', None)
    if gancho is not None and isinstance(gancho, (list, tuple, str)):
        gancho = None
    gancho_ate = float(gancho.ate) if gancho is not None else 0.0
    gancho_path = None
    if gancho is not None:
        gancho_path = spec.caminho_midia(reel, gancho.midia)
        if gancho_ate >= duracao_real - 1e-6:
            raise ReelError(
                f'reel {reel.id}: o gancho ({gancho_ate:g} s) precisa terminar antes do fim '
                f'({duracao_real:g} s)'
            )

    if (not getattr(reel, 'legenda_do_audio', False)
            and getattr(reel, 'prender_cortes', False) and palavras):
        base_cenas = gancho_ate if gancho is not None else 0.0
        cenas_ajustadas = prender_cortes_cenas(
            reel.cenas, palavras, duracao_real, base=base_cenas)
        reel = reel.model_copy(update={'cenas': cenas_ajustadas})
    amostras = camera_samples(pieces, gravacao.offset)

    if gancho is not None:
        faixas = faixas_cenas(reel.cenas, max(1e-6, duracao_real - gancho_ate))
        faixas = [(inicio + gancho_ate, fim + gancho_ate, indice)
                  for inicio, fim, indice in faixas]
    else:
        faixas = faixas_cenas(reel.cenas, duracao_real)
    if not faixas:
        raise ReelError(f'reel {reel.id}: as cenas ficaram sem duração')
    faixas[-1] = (faixas[-1][0], duracao_real, faixas[-1][2])

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    destino = Path(destino)
    indice_reel = next((i for i, item in enumerate(spec.reels) if item.id == reel.id), 0)
    escolha_musica = spec.musica_escolhida(reel, indice_reel, duracao_real)
    musica = escolha_musica.faixa if escolha_musica is not None else None
    inicio_musica = escolha_musica.inicio if escolha_musica is not None else 0.0

    with tempfile.TemporaryDirectory(prefix=f'.{reel.id}-', dir=out_dir) as pasta:
        temp = Path(pasta)
        cam_inter = temp / 'camera-corte.mp4'
        voz_wav = temp / 'voz-corte.wav'
        with etapa('render', reel=reel.id, molde=reel.molde, cenas=len(faixas)):
            _gerar_camera_cortada(ffmpeg, reel, camera, pieces, corpo, gravacao.offset,
                                  duracao_real, cam_inter, voz_wav)
        if getattr(reel, 'legenda_do_audio', False):
            from . import legenda_audio
            palavras = legenda_audio.palavras_do_audio(voz_wav, reel)
            if getattr(reel, 'prender_cortes', False) and palavras:
                base_cenas = gancho_ate if gancho is not None else 0.0
                cenas_ajustadas = prender_cortes_cenas(
                    reel.cenas, palavras, duracao_real, base=base_cenas)
                reel = reel.model_copy(update={'cenas': cenas_ajustadas})
            if gancho is not None:
                faixas = faixas_cenas(reel.cenas, max(1e-6, duracao_real - gancho_ate))
                faixas = [(inicio + gancho_ate, fim + gancho_ate, indice)
                          for inicio, fim, indice in faixas]
            else:
                faixas = faixas_cenas(reel.cenas, duracao_real)
            if not faixas:
                raise ReelError(f'reel {reel.id}: as cenas ficaram sem duração')
            faixas[-1] = (faixas[-1][0], duracao_real, faixas[-1][2])
        # Face tracking on a small proxy of the already-cut (mirrored) intermediate, so
        # the 2 samples/s never seek the long original camera and YuNet runs ~9x faster.
        # detect_centers flips the frame before detecting; mirroring the returned x puts
        # it back in the reel's (mirrored) 1920 px screen coordinates.
        proxy = temp / 'camera-deteccao.mp4'
        det_run = subprocess.run(
            [ffmpeg, '-nostdin', '-v', 'error', '-y', '-i', str(cam_inter), '-vf',
             f'scale={DETECCAO_LARGURA}:-2', '-c:v', 'libx264', '-preset', 'ultrafast',
             '-crf', '20', '-g', '10', '-bf', '0', '-an', str(proxy)],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
        )
        if det_run.returncode != 0 or not proxy.is_file():
            raise ReelError(
                f'reel {reel.id}: não foi possível preparar a câmera para detecção: '
                + (det_run.stderr or f'código {det_run.returncode}')[-2000:]
            )
        amostras_deteccao = [(tempo, tempo) for tempo, _ in amostras]
        with etapa('rosto', amostras=len(amostras_deteccao), reel=reel.id):
            detectados_original = detect_centers(proxy, amostras_deteccao)
            escala_det = 1920.0 / float(DETECCAO_LARGURA)
            detectados = [(float(t), (float(DETECCAO_LARGURA) - float(x)) * escala_det)
                          for t, x in detectados_original]
            centros = smooth_centers(detectados, 0.0, duracao_real, 960.0)

        palavras_legenda = (_palavras_apos_gancho(palavras, gancho_ate)
                           if gancho is not None else palavras)
        ass_path = _legenda_das_cenas(reel, faixas, palavras_legenda, temp)
        entrada_soco = (str(getattr(reel, 'entrada', '') or '').strip().lower() == 'soco')
        if entrada_soco:
            _recortar_ass_inicio(ass_path, SOCO_FIM_TEMPO)
        compositor = _Compositor(spec, reel, info, faixas, centros, midias_cenas, fig_paths,
                                 cam_inter, ffmpeg, gancho_path=gancho_path,
                                 palavras=palavras_legenda)
        compositor.n_frames = n_frames
        silent = temp / 'video-sem-audio.mp4'
        codec = encoding.pick_encoder()
        ok, erro = compositor.render_video(codec, ass_path, silent)
        if not ok and codec != 'libx264':
            ok, erro = compositor.render_video('libx264', ass_path, silent)
        if not ok:
            raise ReelError(f'reel {reel.id}: ffmpeg falhou ao renderizar as cenas:\n{erro}')
        audio_final, _ = _processar_audio(ffmpeg, reel, voz_wav, musica, temp, out_dir,
                                          n_frames, musica_inicio=inicio_musica,
                                          palavras=palavras)
        _mux_audio(ffmpeg, silent, audio_final, destino, duracao_real)
        caminhos_credito = [gancho_path]
        for caminhos in midias_cenas.values():
            caminhos_credito.extend(caminhos.values())
        caminhos_credito.extend(fig_paths)
        _escrever_creditos(Path(destino).parent, reel.id, caminhos_credito)

    return dict(
        id=reel.id,
        path=destino,
        duration=duracao_real,
        pieces=pieces,
        faces=len(detectados),
        musica=musica,
    )
