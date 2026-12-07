"""Joins measured on the source audio energy, and speech removed by the cuts.

Does not trust transcript timestamps for the joins: a word cut in half shows as voice on both
sides of the edge; a "rushed" join keeps almost no pause between the two sentences.
"""
import json
import subprocess

import numpy as np

from video_editor.timeline import source_to_output

SR, HOP = 16000, 0.01  # 10 ms energy frames
ATROPELADA, BURACO = 0.12, 0.75  # s of pause kept around a join (sum before + after)
REMOVIDA_MIN = 1.0
REMOVIDA_PALAVRAS = 3  # a lone "Mas" in a pause cut is not a cut joke


def audio_mono(path, sr=SR):
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-i', str(path), '-vn', '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-']
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, np.float32)


def energia(au, sr=SR):
    n = int(sr * HOP)
    a = au[: len(au) // n * n].reshape(-1, n)
    return 20 * np.log10(np.sqrt((a.astype(np.float64) ** 2).mean(axis=1)) + 1e-7)


def mascara_voz(db):
    """Voice = within ~32 dB of the speech level (the OBS gate pushes the floor to -100 dB)."""
    return db > np.percentile(db, 90) - 32


def analisar_emendas(voz, timeline, offset):
    fr = lambda t: int(round(t / HOP))  # noqa: E731

    def pausa(i, passo):
        k = 0
        while 0 <= i + k * passo < len(voz) and not voz[i + k * passo] and k < 200:
            k += 1
        return k * HOP

    def corta_som(t):
        i = fr(t)
        return bool(voz[max(i - 2, 0):i].any() and voz[i:i + 2].any())

    saida = []
    for a, b in timeline['cuts']:
        if a <= 0.01 or b >= timeline['source_duration'] - 0.01:
            continue
        antes, depois = pausa(fr(a) - 1, -1), pausa(fr(b), +1)
        probs = []
        if corta_som(a):
            probs.append('corta palavra antes do corte')
        if corta_som(b):
            probs.append('corta palavra depois do corte')
        if antes + depois < ATROPELADA and not probs:
            probs.append('emenda atropelada')
        if antes + depois > BURACO:
            probs.append('buraco')
        saida.append(dict(t=round(source_to_output(timeline, a) + offset, 2), fonte=[round(a, 2), round(b, 2)],
                          removido=round(b - a, 2), pausa_antes=round(antes, 2), pausa_depois=round(depois, 2),
                          problemas=probs))
    return saida


def palavras_transcript(path):
    t = json.loads(path.read_text(encoding='utf-8'))
    return [(w['text'], float(w['start']), float(w['end'])) for s in t['segments'] for w in s.get('words', [])]


def fala_removida(palavras, timeline, offset, minimo=REMOVIDA_MIN, min_palavras=REMOVIDA_PALAVRAS):
    """Every cut of >= `minimo` s that removed words: final time, source range and the text."""
    out = []
    for a, b in timeline['cuts']:
        if b - a < minimo:
            continue
        ws = [w for w, s, e in palavras if a <= (s + e) / 2 <= b]
        if len(ws) < min_palavras:
            continue
        out.append(dict(t=round(source_to_output(timeline, a) + offset, 2), fonte=[round(a, 1), round(b, 1)],
                        dur=round(b - a, 1), texto=' '.join(ws)))
    return out
