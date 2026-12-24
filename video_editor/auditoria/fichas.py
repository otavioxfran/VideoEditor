"""One image per join, sized for a phone: frames before/after, the waveform and the words.

The words come from the source recording (literal transcription when the job has one), mapped
through the export's keeps, so "before" and "after" are what is really heard in the final and
"cut" is what the join removed.
"""
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

LARGURA = 1080
QUADRO_W, QUADRO_H = 266, 150
ESPACO = 5
ONDA_H = 180
JANELA = 2.0  # seconds of waveform on each side of the join
CONTEXTO = 2.5  # seconds of words on each side of the join
DESLOCAMENTOS_ANTES = (1.0, 0.5, 0.2, 0.0)  # seconds before the join (0.0 = last frame)
DESLOCAMENTOS_DEPOIS = (0.0, 0.2, 0.5, 1.0)
MAX_CORTADO = 160
FUNDO = (18, 18, 22)
VERMELHO = (255, 80, 80)
CINZA = (205, 205, 205)
AZUL = (111, 211, 255)


def palavras_fonte(job_dir, transcript):
    """(text, start, end) in source time: literal transcription first, else transcript.json."""
    literal = Path(job_dir) / 'editorial' / 'verbatim.json'
    if literal.is_file():
        try:
            dados = json.loads(literal.read_text(encoding='utf-8'))
            palavras = [(str(p['w']), float(p['s']), float(p['e'])) for p in dados.get('palavras', [])]
            if palavras:
                return palavras
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if transcript and Path(transcript).is_file():
        dados = json.loads(Path(transcript).read_text(encoding='utf-8'))
        return [(str(w['text']), float(w['start']), float(w['end']))
                for s in dados.get('segments', []) for w in s.get('words', [])]
    return []


def palavras_finais(palavras, keeps, offset):
    """Kept words as (text, final_time) using each word's midpoint."""
    saida, i = [], 0
    for texto, s, e in sorted(palavras, key=lambda p: p[1]):
        meio = (s + e) / 2
        while i < len(keeps) and keeps[i]['source_end'] < meio:
            i += 1
        if i < len(keeps) and keeps[i]['source_start'] <= meio:
            k = keeps[i]
            saida.append((texto, k['output_start'] + meio - k['source_start'] + offset))
    return saida


def textos(indice, keeps, offset, palavras, finais):
    """Before / cut / after for the join that starts keep `indice`."""
    t = keeps[indice]['output_start'] + offset
    a, b = keeps[indice - 1]['source_end'], keeps[indice]['source_start']
    antes = ' '.join(w for w, tf in finais if t - CONTEXTO <= tf < t)
    depois = ' '.join(w for w, tf in finais if t <= tf < t + CONTEXTO)
    cortado = ' '.join(w for w, s, e in palavras if a <= (s + e) / 2 <= b)
    return antes, cortado, depois


def emendas_com_fala(keeps, palavras):
    """Indices (1-based, as in the audit) of joins whose cut removed at least one word."""
    return [i for i in range(1, len(keeps))
            if any(keeps[i - 1]['source_end'] <= (s + e) / 2 <= keeps[i]['source_start']
                   for _, s, e in palavras)]


def _fonte(tamanho, negrito=False):
    for nome in (('segoeuib.ttf', 'arialbd.ttf') if negrito else ('segoeui.ttf', 'arial.ttf')):
        try:
            return ImageFont.truetype(nome, tamanho)
        except OSError:
            continue
    return ImageFont.load_default(size=tamanho)


def _quadros(video, inicio, duracao):
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-ss', f'{max(inicio, 0):.4f}', '-t', f'{duracao:.4f}',
           '-i', str(video), '-vf', f'scale={QUADRO_W}:{QUADRO_H}', '-pix_fmt', 'rgb24',
           '-f', 'rawvideo', '-']
    raw = subprocess.run(cmd, capture_output=True).stdout
    n = len(raw) // (QUADRO_W * QUADRO_H * 3)
    return np.frombuffer(raw[: n * QUADRO_W * QUADRO_H * 3], np.uint8).reshape(n, QUADRO_H, QUADRO_W, 3)


def _escolher(quadros, t, inicio, fps):
    """4 frames before and 4 after the join `t`, from a block decoded from `inicio`."""
    if not len(quadros):
        return [], []
    primeiro_depois = int(round((t - inicio) * fps))

    def pegar(indice):
        return quadros[min(max(indice, 0), len(quadros) - 1)]

    antes = [pegar(primeiro_depois - 1 - int(round(d * fps))) for d in DESLOCAMENTOS_ANTES]
    depois = [pegar(primeiro_depois + int(round(d * fps))) for d in DESLOCAMENTOS_DEPOIS]
    return antes, depois


def _onda(desenho, audio, sr, t, y):
    meio = int(t * sr)
    janela = int(JANELA * sr)
    trecho = np.zeros(2 * janela, np.float32)
    a, b = max(meio - janela, 0), min(meio + janela, len(audio))
    if b > a:
        trecho[a - (meio - janela): b - (meio - janela)] = audio[a:b]
    colunas = trecho[: len(trecho) // LARGURA * LARGURA].reshape(LARGURA, -1)
    pico = float(np.abs(trecho).max()) or 1.0
    centro = y + ONDA_H / 2
    for x, coluna in enumerate(colunas):
        alto = float(np.abs(coluna).max()) / pico * (ONDA_H / 2 - 6)
        desenho.line([(x, centro - alto), (x, centro + alto)], fill=AZUL)
    desenho.line([(LARGURA / 2, y), (LARGURA / 2, y + ONDA_H)], fill=VERMELHO, width=3)


def _quebrar(desenho, texto, fonte, largura):
    linhas, atual = [], ''
    for palavra in texto.split():
        tentativa = f'{atual} {palavra}'.strip()
        if atual and desenho.textlength(tentativa, font=fonte) > largura:
            linhas.append(atual)
            atual = palavra
        else:
            atual = tentativa
    return linhas + ([atual] if atual else [])


def _minuto(t):
    m, s = divmod(max(t, 0.0), 60)
    return f'{int(m)}:{s:04.1f}'


def desenhar(destino, numero, t, removido, quadros_antes, quadros_depois, audio, sr,
             antes, cortado, depois, alertas=()):
    """Compose one card and save it as JPEG."""
    titulo, corpo = _fonte(38, negrito=True), _fonte(32)
    rascunho = ImageDraw.Draw(Image.new('RGB', (1, 1)))
    if len(cortado) > MAX_CORTADO:
        cortado = cortado[:MAX_CORTADO].rsplit(' ', 1)[0] + ' …'
    blocos = [('Antes: ', f'…{antes}' if antes else '(silêncio)', CINZA),
              ('Cortado: ', cortado or '(só silêncio ou respiração)', VERMELHO),
              ('Depois: ', f'{depois}…' if depois else '(silêncio)', CINZA)]
    linhas = []
    for rotulo, texto, cor in blocos:
        for j, linha in enumerate(_quebrar(rascunho, rotulo + texto, corpo, LARGURA - 40)):
            linhas.append((linha, cor))
        linhas.append(('', cor))
    topo = 70 + (40 if alertas else 0)
    altura = topo + 2 * (QUADRO_H + 34) + 20 + ONDA_H + 20 + 42 * len(linhas) + 10
    imagem = Image.new('RGB', (LARGURA, altura), FUNDO)
    desenho = ImageDraw.Draw(imagem)
    cabecalho = f'Emenda {numero} · {_minuto(t)} · cortou {removido:.1f} s'
    desenho.text((20, 16), cabecalho, font=titulo, fill='white')
    if alertas:
        desenho.text((20, 66), '! ' + ' · '.join(alertas), font=_fonte(28, negrito=True),
                     fill=VERMELHO)
    y = topo
    for rotulo, fila in (('ANTES', quadros_antes), ('DEPOIS', quadros_depois)):
        desenho.text((20, y), rotulo, font=_fonte(26, negrito=True), fill=(255, 220, 0))
        y += 32
        for k, quadro in enumerate(fila):
            imagem.paste(Image.fromarray(quadro), (k * (QUADRO_W + ESPACO), y))
        y += QUADRO_H + 2
    y += 20
    _onda(desenho, audio, sr, t, y)
    y += ONDA_H + 20
    for linha, cor in linhas:
        desenho.text((20, y), linha, font=corpo, fill=cor)
        y += 42
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    imagem.save(destino, quality=85)
    return destino


def gerar(video, timeline, offset, fps, palavras, pasta, audio, sr, so=None, alertas=None):
    """Write one card per join (or only those in `so`) and return the paths."""
    keeps = timeline['keeps']
    finais = palavras_finais(palavras, keeps, offset)
    alertas = alertas or {}
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    for velho in pasta.glob('emenda-*.jpg'):
        velho.unlink()
    caminhos = []
    for i in range(1, len(keeps)):
        if so is not None and i not in so:
            continue
        t = keeps[i]['output_start'] + offset
        inicio = t - max(DESLOCAMENTOS_ANTES) - 2 / fps
        quadros = _quadros(video, inicio, max(DESLOCAMENTOS_ANTES) + max(DESLOCAMENTOS_DEPOIS) + 4 / fps)
        antes_q, depois_q = _escolher(quadros, t, max(inicio, 0), fps)
        antes, cortado, depois = textos(i, keeps, offset, palavras, finais)
        removido = keeps[i]['source_start'] - keeps[i - 1]['source_end']
        caminhos.append(desenhar(pasta / f'emenda-{i:03d}-{t:07.2f}.jpg', i, t, removido,
                                 antes_q, depois_q, audio, sr, antes, cortado, depois,
                                 alertas.get(i, ())))
    return caminhos
