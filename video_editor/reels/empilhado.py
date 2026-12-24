"""Stacked captions: each word pops in with its own colour and stacks into the sentence.

The block is left-aligned; the strongest word of each phrase gets its own, bigger line.
When the phrase ends the block clears and the next one starts. Words are measured with
the same font libass uses, so the layout is computed here and every word is placed with
`\\pos` (top-left alignment).
"""
import os
import re
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from .captions import _escape, ass_color, ass_time, cabecalho

PALETA = ('#C6F24E', '#B8A9FF', '#FF8FD0', '#FF5A5A', '#FF9F43', '#3EC9FF', '#FFE14D')
FONTE = 'Segoe UI Black'
ARQUIVOS_FONTE = ('seguibl.ttf', 'segoeuib.ttf', 'arialbd.ttf')
MAX_PALAVRAS = 7
PAUSA = 0.6
PONTUACAO = ('.', '?', '!', ',', ';', ':')
ESPACO = 0.28  # of the font size, between words
SOBRA = 0.25  # seconds the full block stays after the last word


@lru_cache(maxsize=None)
def _fonte(tamanho):
    pasta = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    for nome in ARQUIVOS_FONTE:
        for caminho in (pasta / nome, Path(nome)):
            try:
                return ImageFont.truetype(str(caminho), int(tamanho))
            except OSError:
                continue
    return ImageFont.load_default(size=int(tamanho))


@lru_cache(maxsize=None)
def _fator():
    """libass sizes a font by ascent + descent, PIL by the em: convert between the two."""
    ascendente, descendente = _fonte(1000).getmetrics()
    return 1000.0 / max(1, ascendente + descendente)


def largura(texto, tamanho):
    """Width in pixels of `texto` drawn by libass at font size `tamanho`."""
    return _fonte(max(1, round(tamanho * _fator()))).getlength(texto)


def frases(words, max_palavras=MAX_PALAVRAS, pausa=PAUSA):
    grupos, grupo = [], []
    for palavra in words:
        texto = str(palavra.get('t') or '').strip()
        if not texto:
            continue
        if grupo and (len(grupo) >= max_palavras
                      or float(palavra['s']) - float(grupo[-1]['e']) > pausa):
            grupos.append(grupo)
            grupo = []
        grupo.append(dict(palavra, t=texto))
        if texto.endswith(PONTUACAO):
            grupos.append(grupo)
            grupo = []
    if grupo:
        grupos.append(grupo)
    return grupos


def _limpo(texto):
    return re.sub(r'[^\w%$]', '', texto)


def enfase(grupo):
    """Index of the word to enlarge: a number first, else the longest word (>= 6 letters)."""
    for i, palavra in enumerate(grupo):
        if re.search(r'\d', palavra['t']):
            return i
    candidatos = [(len(_limpo(p['t'])), i) for i, p in enumerate(grupo)]
    tamanho, indice = max(candidatos, default=(0, None))
    return indice if tamanho >= 6 else None


def diagramar(grupo, x, y, largura_max, tamanho, tamanho_enfase):
    """(x, y, size) of every word of the phrase, stacking lines downwards."""
    destaque = enfase(grupo)
    linhas, atual, usada = [], [], 0.0
    for i, palavra in enumerate(grupo):
        texto = palavra['t'].upper()
        fs = tamanho_enfase if i == destaque else tamanho
        w = largura(texto, fs)
        if w > largura_max:  # a long word alone on a line shrinks until it fits
            fs = max(24, int(fs * largura_max / w))
            w = largura(texto, fs)
        sozinha = i == destaque
        if atual and (sozinha or atual[-1][3] or usada + fs * ESPACO + w > largura_max):
            linhas.append(atual)
            atual, usada = [], 0.0
        if atual:
            usada += fs * ESPACO
        atual.append((i, usada, fs, sozinha))
        usada += w
    if atual:
        linhas.append(atual)
    posicoes = {}
    topo = y
    for linha in linhas:
        altura = max(fs for _, _, fs, _ in linha)
        for i, dx, fs, _ in linha:
            # smaller words sit on the line's baseline
            posicoes[i] = (x + dx, topo + (altura - fs) * 0.82, fs)
        topo += altura * 1.02
    return posicoes


def build_ass(words, path, x=110, y=1120, largura_max=860, tamanho=78, tamanho_enfase=128,
              paleta=PALETA):
    """Write the stacked-caption ASS file and return its path."""
    linhas = []
    grupos = frases(words)
    cor = 0
    for n, grupo in enumerate(grupos):
        fim = float(grupo[-1]['e']) + SOBRA
        if n + 1 < len(grupos):
            fim = min(fim, float(grupos[n + 1][0]['s']))
        posicoes = diagramar(grupo, x, y, largura_max, tamanho, tamanho_enfase)
        for i, palavra in enumerate(grupo):
            inicio = float(palavra['s'])
            if fim - inicio < 0.02:
                continue
            px, py, fs = posicoes[i]
            tinta = ass_color(paleta[cor % len(paleta)])
            cor += 1
            linhas.append(
                f'Dialogue: 0,{ass_time(inicio)},{ass_time(fim)},L,,0,0,0,,'
                f'{{\\an7\\pos({px:.0f},{py:.0f})\\fs{fs}\\c{tinta}\\bord0\\shad3'
                f'\\fscx70\\fscy70\\t(0,90,\\fscx100\\fscy100)}}{_escape(palavra["t"].upper())}'
            )
    destino = Path(path)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(cabecalho(tamanho) + '\n'.join(linhas) + ('\n' if linhas else ''),
                       encoding='utf-8')
    return destino
