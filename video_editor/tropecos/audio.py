"""Áudio do plano de tropeços: leitura, energia e montagem do áudio de saída.

A verificação sempre ouve o áudio como ele sai (trechos mantidos concatenados, com
fades curtos nas emendas), nunca o tempo bruto da transcrição literal.
"""
import subprocess
import wave
from pathlib import Path

import numpy as np

from video_editor.timeline import source_to_output

SR, HOP = 16000, 0.01
FADE = 0.012  # s de fade nas emendas do áudio de saída


def audio_mono(caminho, sr=SR):
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-i', str(caminho), '-vn',
           '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-']
    processo = subprocess.run(cmd, capture_output=True)
    if processo.returncode:
        erro = processo.stderr.decode('utf-8', 'replace').strip()
        raise RuntimeError(f'ffmpeg não leu o áudio de {caminho}: {erro}')
    return np.frombuffer(processo.stdout, np.float32)


def ler_audio(caminho, sr=SR):
    """WAV PCM mono é lido direto; qualquer outro formato passa pelo ffmpeg."""
    try:
        with wave.open(str(caminho), 'rb') as wav:
            if (wav.getframerate() == sr and wav.getnchannels() == 1
                    and wav.getsampwidth() == 2):
                dados = np.frombuffer(wav.readframes(wav.getnframes()), '<i2')
                return dados.astype(np.float32) / 32768
    except (wave.Error, OSError):
        pass
    return audio_mono(caminho, sr)


def extrair_audio(video, destino, sr=SR):
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    cmd = ['ffmpeg', '-nostdin', '-y', '-v', 'error', '-i', str(video), '-vn',
           '-ac', '1', '-ar', str(sr), '-c:a', 'pcm_s16le', str(destino)]
    processo = subprocess.run(cmd, capture_output=True)
    if processo.returncode:
        erro = processo.stderr.decode('utf-8', 'replace').strip()
        raise RuntimeError(f'ffmpeg não extraiu o áudio de {video}: {erro}')
    return destino


def caminho_audio(jobs, job_id, job):
    """Áudio 16 kHz do job; extrai da fonte quando a pasta veio de outro lugar."""
    destino = jobs.path(job_id, 'audio/extracted_16k.wav')
    if not destino.is_file():
        extrair_audio(job['source']['path'], destino)
    return destino


def obter_audio(jobs, job_id, job):
    return ler_audio(caminho_audio(jobs, job_id, job))


def energia(amostras, sr=SR):
    n = int(sr * HOP)
    if not n:
        return np.zeros(0)
    janelas = amostras[: len(amostras) // n * n].astype(np.float64).reshape(-1, n)
    if not len(janelas):
        return np.zeros(0)
    return 20 * np.log10(np.sqrt((janelas ** 2).mean(axis=1)) + 1e-7)


def mascara_voz(db):
    """Voz = até ~32 dB abaixo do nível de fala (o gate do OBS empurra o piso a -100)."""
    if not len(db):
        return np.zeros(0, bool)
    if np.percentile(db, 90) - np.percentile(db, 10) < 1:
        # Nível constante (silêncio digital ou tom único): não há fala para separar.
        return np.zeros(len(db), bool)
    return db > np.percentile(db, 90) - 32


def _fade(pedaco):
    f = min(len(pedaco) // 2, int(FADE * SR))
    if f:
        pedaco[:f] *= np.linspace(0, 1, f)
        pedaco[-f:] *= np.linspace(1, 0, f)
    return pedaco


def audio_saida(amostras, timeline, sr=SR):
    """Áudio como sai: trechos mantidos concatenados, 12 ms de fade em cada emenda."""
    partes = []
    for keep in timeline['keeps']:
        pedaco = amostras[int(keep['source_start'] * sr):int(keep['source_end'] * sr)].copy()
        partes.append(_fade(pedaco))
    return np.concatenate(partes).astype(np.float32) if partes else np.zeros(0, np.float32)


def _posicoes(timeline, ini, fim, margem):
    """Trechos (início, fim na fonte) do áudio de saída entre ini-margem e fim+margem."""
    oa, ob = source_to_output(timeline, ini), source_to_output(timeline, fim)
    o0 = max(0.0, oa - margem)
    o1 = min(timeline['duration'], ob + margem)
    pos = []
    for keep in timeline['keeps']:
        esquerda = max(o0, keep['output_start'])
        direita = min(o1, keep['output_end'])
        if direita > esquerda:
            deslocamento = keep['source_start'] - keep['output_start']
            pos.append((esquerda + deslocamento, direita + deslocamento))
    return pos


def janela(amostras, timeline, ini, fim, corte=None, margem=1.6, sr=SR):
    """Áudio de saída em volta de [ini, fim] (tempo da fonte), opcionalmente sem `corte`."""
    pos = _posicoes(timeline, ini, fim, margem)
    if corte:
        a, b = corte
        novo = []
        for s, e in pos:
            if s < b and e > a:
                if s < a:
                    novo.append((s, min(a, e)))
                if b < e:
                    novo.append((max(b, s), e))
            else:
                novo.append((s, e))
        pos = novo
    pedacos = [_fade(amostras[int(s * sr):int(e * sr)].copy()) for s, e in pos if e > s]
    audio = np.concatenate(pedacos).astype(np.float32) if pedacos else np.zeros(0, np.float32)
    return audio, pos


def fonte_de(pos, t):
    """Tempo dentro da janela de saída -> tempo na fonte."""
    acumulado = 0.0
    for s, e in pos:
        if t <= acumulado + (e - s):
            return s + (t - acumulado)
        acumulado += e - s
    return pos[-1][1] if pos else 0.0


def neutro(db, t, raio=0.04, hop=HOP):
    """Move a borda do corte para o quadro mais silencioso por perto (sem clique)."""
    i0 = max(int((t - raio) / hop), 0)
    i1 = max(int((t + raio) / hop) + 1, i0 + 1)
    trecho = db[i0:i1]
    if not len(trecho):
        return float(t)
    return (i0 + int(np.argmin(trecho))) * hop


def pausa(voz, indice, passo, limite=200):
    k = 0
    while 0 <= indice + k * passo < len(voz) and not voz[indice + k * passo] and k < limite:
        k += 1
    return k * HOP


def emendas_apertadas(timeline, voz, limite=0.12, hop=HOP):
    """Emendas cuja pausa mantida antes + depois é curta demais (frases atropeladas)."""
    frame = lambda t: int(round(t / hop))  # noqa: E731

    def corta_som(t):
        i = frame(t)
        return bool(voz[max(i - 2, 0):i].any() and voz[i:i + 2].any())

    saida = []
    for a, b in timeline['cuts']:
        if a <= 0.01 or b >= timeline['source_duration'] - 0.01:
            continue
        antes = pausa(voz, frame(a) - 1, -1)
        depois = pausa(voz, frame(b), +1)
        apertada = (antes + depois < limite and not corta_som(a) and not corta_som(b))
        saida.append(dict(fonte=[round(a, 3), round(b, 3)], pausa_antes=round(antes, 3),
                          pausa_depois=round(depois, 3), apertada=bool(apertada)))
    return saida
