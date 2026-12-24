"""Detecção de trocas de cena e aplicação de whoosh por baixo da voz."""
import json
import math
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from video_editor import media
from video_editor.finishing import sound
from video_editor.settings import DATA_DIR

SAMPLE_FPS = 5.0
WIDTH = 160
HEIGHT = 90
FRAME_BYTES = WIDTH * HEIGHT

MOTION_THRESHOLD = 12.0
STILL_THRESHOLD = 4.0
MIN_STILL_SECONDS = 1.0
RAMP_TOLERANCE = 0.4
MERGE_GAP = 1.5
WHOOSH_LEAD = 0.15
MIN_WHOOSH_INTERVAL = 4.0
REFINE_FPS = 30.0
REFINE_BEFORE = 1.0 / SAMPLE_FPS + 0.05  # the 5 fps sample only says the change is in the last 0,2 s
REFINE_AFTER = 0.05
DEFAULT_VOLUME = 0.25


def _validar_volume(volume):
    if isinstance(volume, bool) or not isinstance(volume, (int, float)):
        raise ValueError('Volume precisa ser numérico.')
    valor = float(volume)
    if not math.isfinite(valor) or valor <= 0:
        raise ValueError('Volume precisa ser um número positivo.')
    return valor


def _normalizar_diferencas(diferencas, fps):
    """Converte uma sequência de diferenças (números, tuplas ou dicts) em pares (t, diff)."""
    if fps <= 0:
        raise ValueError('Taxa de amostragem precisa ser positiva.')
    pares = []
    for indice, item in enumerate(diferencas):
        if isinstance(item, dict):
            t = float(item['t'])
            diff = float(item['diff'])
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            t = float(item[0])
            diff = float(item[1])
        else:
            t = indice / float(fps)
            diff = float(item)
        pares.append((t, diff))
    return pares


def _frames(video, fps=SAMPLE_FPS, inicio=0.0, duracao=None):
    """Lê quadros em escala de cinza (WIDTHxHEIGHT) via stdout do ffmpeg e gera (t, diff)."""
    caminho = Path(video)
    if not caminho.is_file():
        raise FileNotFoundError(f'Vídeo não encontrado: {caminho}')
    trecho = []
    if inicio > 0:
        trecho += ['-ss', f'{inicio:.3f}']
    if duracao is not None:
        trecho += ['-t', f'{duracao:.3f}']
    comando = [
        media.binary('ffmpeg'),
        '-nostdin',
        '-v',
        'error',
        # GPU decode when available (ffmpeg falls back to the CPU on its own): reading the whole
        # video was the slowest part of placing the whooshes.
        '-hwaccel',
        'auto',
        *trecho,
        '-i',
        str(caminho),
        '-vf',
        f'fps={fps},scale={WIDTH}:{HEIGHT}',
        '-pix_fmt',
        'gray',
        '-f',
        'rawvideo',
        '-',
    ]
    processo = subprocess.Popen(
        comando, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    anterior = None
    indice = 0
    interrompido = False
    try:
        while True:
            bruto = processo.stdout.read(FRAME_BYTES)
            if len(bruto) < FRAME_BYTES:
                break
            quadro = (
                np.frombuffer(bruto, dtype=np.uint8)
                .reshape((HEIGHT, WIDTH))
                .astype(np.float32)
            )
            diff = 0.0 if anterior is None else float(np.mean(np.abs(quadro - anterior)))
            yield inicio + indice / float(fps), diff
            anterior = quadro
            indice += 1
    except BaseException:
        interrompido = True
        raise
    finally:
        if processo.stdout:
            processo.stdout.close()
        if interrompido and processo.poll() is None:
            processo.kill()
        stderr = processo.stderr.read() if processo.stderr else b''
        try:
            processo.wait(timeout=30)
        except subprocess.TimeoutExpired:
            processo.kill()
            processo.wait(timeout=10)
            raise
        if not interrompido and processo.returncode:
            raise RuntimeError(
                (stderr.decode('utf-8', 'replace') or 'ffmpeg falhou ao ler o vídeo.')[-1000:]
            )


def juntar_trocas(trocas, folga=MERGE_GAP):
    """Junta trocas separadas por menos que `folga` segundos, mantendo a maior intensidade."""
    ordenadas = sorted(
        (
            {
                't': round(float(item['t']), 3),
                'movimento': round(float(item['movimento']), 2),
            }
            for item in trocas
        ),
        key=lambda item: item['t'],
    )
    resultado = []
    for item in ordenadas:
        if resultado and item['t'] - resultado[-1]['t'] < folga - 1e-9:
            resultado[-1]['movimento'] = max(resultado[-1]['movimento'], item['movimento'])
            continue
        resultado.append(item)
    return resultado


def detectar_trocas_por_diferencas(
    diferencas,
    fps=SAMPLE_FPS,
    limiar=MOTION_THRESHOLD,
    limiar_parado=STILL_THRESHOLD,
    min_parado=MIN_STILL_SECONDS,
    tolerancia_rampa=RAMP_TOLERANCE,
    folga_juncao=MERGE_GAP,
):
    """Detecta inícios de movimento grande após período parado a partir das diferenças."""
    pares = _normalizar_diferencas(diferencas, fps)
    brutas = []
    t_anterior = None
    parado_segundos = 0.0
    rampa_segundos = 0.0
    em_movimento = False
    atual = None

    for t, diff in pares:
        dt = (t - t_anterior) if t_anterior is not None else (1.0 / float(fps))
        if dt < 0:
            dt = 0.0

        if diff >= limiar:
            if em_movimento and atual is not None:
                atual['movimento'] = round(max(atual['movimento'], diff), 2)
            else:
                if parado_segundos + 1e-6 >= min_parado:
                    atual = {'t': round(t, 3), 'movimento': round(diff, 2)}
                    brutas.append(atual)
                else:
                    atual = None
                em_movimento = True
            parado_segundos = 0.0
            rampa_segundos = 0.0
        else:
            em_movimento = False
            atual = None
            if diff <= limiar_parado:
                parado_segundos += dt
                rampa_segundos = 0.0
            else:
                rampa_segundos += dt
                if rampa_segundos > tolerancia_rampa + 1e-6:
                    parado_segundos = 0.0

        t_anterior = t

    return juntar_trocas(brutas, folga=folga_juncao)


def limitar_trocas(trocas, intervalo_minimo=MIN_WHOOSH_INTERVAL):
    """Mantém no máximo 1 troca a cada `intervalo_minimo` s, priorizando maior movimento."""
    candidatas = sorted(
        (
            {
                't': round(float(item['t']), 3),
                'movimento': round(float(item['movimento']), 2),
            }
            for item in trocas
        ),
        key=lambda item: (-item['movimento'], item['t']),
    )
    escolhidas = []
    for item in candidatas:
        if any(abs(item['t'] - existente['t']) < intervalo_minimo - 1e-9 for existente in escolhidas):
            continue
        escolhidas.append(item)
    return sorted(escolhidas, key=lambda item: item['t'])


def refinar_troca(video, t, fps=REFINE_FPS):
    """Exact time of a change found at 5 fps: the frame right after the biggest jump nearby."""
    inicio = max(0.0, t - REFINE_BEFORE)
    try:
        pares = list(_frames(video, fps=fps, inicio=inicio, duracao=t + REFINE_AFTER - inicio))
    except (OSError, RuntimeError):
        return t
    if len(pares) < 2:
        return t
    melhor_t, melhor_diff = max(pares[1:], key=lambda par: par[1])
    return round(melhor_t, 3) if melhor_diff > 0 else t


def refinar_trocas(video, trocas, fps=REFINE_FPS):
    """`refinar_troca` for every change, in parallel (each one decodes ~0,3 s of video)."""
    if not trocas:
        return []
    with ThreadPoolExecutor(4) as executor:
        tempos = list(executor.map(lambda item: refinar_troca(video, item['t'], fps), trocas))
    return [dict(item, t=novo) for item, novo in zip(trocas, tempos)]


def selecionar_whooshes(
    trocas,
    antecedencia=WHOOSH_LEAD,
    intervalo_minimo=MIN_WHOOSH_INTERVAL,
):
    """Seleciona as trocas dentro do limite de frequência e calcula o início de cada whoosh."""
    limitadas = limitar_trocas(trocas, intervalo_minimo=intervalo_minimo)
    return [
        {
            't': item['t'],
            'whoosh_t': round(max(0.0, item['t'] - antecedencia), 3),
            'movimento': item['movimento'],
        }
        for item in limitadas
    ]


def detectar_trocas(
    video,
    fps=SAMPLE_FPS,
    limiar=MOTION_THRESHOLD,
    limiar_parado=STILL_THRESHOLD,
    min_parado=MIN_STILL_SECONDS,
    tolerancia_rampa=RAMP_TOLERANCE,
    folga_juncao=MERGE_GAP,
):
    """Amostra o vídeo (~5 qps, cinza, 160x90) e detecta as trocas de cena."""
    diferencas = list(_frames(video, fps=fps))
    return detectar_trocas_por_diferencas(
        diferencas,
        fps=fps,
        limiar=limiar,
        limiar_parado=limiar_parado,
        min_parado=min_parado,
        tolerancia_rampa=tolerancia_rampa,
        folga_juncao=folga_juncao,
    )


def montar_filtro_mixagem(tempos_whoosh, volume=DEFAULT_VOLUME):
    """Monta a string de `filter_complex` do FFmpeg mantendo o volume original da voz."""
    volume = _validar_volume(volume)
    tempos = [max(0.0, float(t)) for t in tempos_whoosh]
    if not tempos:
        raise ValueError('É necessário ao menos um tempo de whoosh para montar o filtro.')

    vol_str = f'{volume:.4f}'.rstrip('0').rstrip('.')
    grafo = ['[0:a]anull[voice]']
    if len(tempos) == 1:
        atraso = int(round(tempos[0] * 1000))
        grafo.append(
            f'[1:a]aformat=sample_rates=48000:channel_layouts=stereo,'
            f'adelay={atraso}|{atraso},volume={vol_str}[sfx]'
        )
    else:
        saidas = ''.join(f'[w{i}]' for i in range(len(tempos)))
        grafo.append(
            f'[1:a]aformat=sample_rates=48000:channel_layouts=stereo,'
            f'asplit={len(tempos)}{saidas}'
        )
        rotulos = []
        for i, tempo in enumerate(tempos):
            atraso = int(round(tempo * 1000))
            rotulo = f'[ew{i}]'
            grafo.append(f'[w{i}]adelay={atraso}|{atraso},volume={vol_str}{rotulo}')
            rotulos.append(rotulo)
        grafo.append(''.join(rotulos) + f'amix=inputs={len(rotulos)}:normalize=0[sfx]')

    # normalize=0 soma os efeitos sem atenuar a voz em nenhum momento.
    grafo.append('[voice][sfx]amix=inputs=2:normalize=0:duration=first[aout]')
    return ';'.join(grafo)


def montar_comando_mixagem(
    video_in,
    video_out,
    whoosh_wav,
    tempos_whoosh,
    volume=DEFAULT_VOLUME,
    ffmpeg_bin=None,
):
    """Monta a lista de argumentos do FFmpeg para mixar whooshes copiando o vídeo."""
    filtro = montar_filtro_mixagem(tempos_whoosh, volume=volume)
    executavel = ffmpeg_bin or media.binary('ffmpeg')
    return [
        executavel,
        '-nostdin',
        '-y',
        '-v',
        'error',
        '-i',
        str(video_in),
        '-i',
        str(whoosh_wav),
        '-filter_complex',
        filtro,
        '-map',
        '0:v?',
        '-map',
        '[aout]',
        '-c:v',
        'copy',
        '-c:a',
        'aac',
        '-b:a',
        '192k',
        '-ar',
        '48000',
        '-movflags',
        '+faststart',
        str(video_out),
    ]


def _tem_audio(video):
    saida = media.run([
        'ffprobe', '-v', 'error', '-select_streams', 'a:0',
        '-show_entries', 'stream=codec_type', '-of', 'json', str(video),
    ])
    streams = json.loads(saida).get('streams') or []
    return bool(streams)


def aplicar_whoosh(
    video_in,
    video_out,
    volume=DEFAULT_VOLUME,
    work_dir=None,
    sounds_dir=None,
):
    """Detecta trocas, posiciona whooshes ~0,15 s antes e mixa sem reencodar o vídeo."""
    volume = _validar_volume(volume)
    entrada = Path(video_in)
    saida = Path(video_out)
    if not entrada.is_file():
        raise FileNotFoundError(f'Vídeo não encontrado: {entrada}')

    trocas = detectar_trocas(entrada)
    selecionadas = selecionar_whooshes(trocas)
    saida.parent.mkdir(parents=True, exist_ok=True)

    if not selecionadas:
        if entrada.resolve() != saida.resolve():
            parcial = saida.with_name(f'.{saida.stem}.whoosh.tmp{saida.suffix}')
            shutil.copy2(entrada, parcial)
            parcial.replace(saida)
        return {
            'video_in': str(entrada),
            'video_out': str(saida),
            'trocas': [],
            'whooshes': [],
            'volume': volume,
            'copiado_sem_alteracoes': True,
        }

    if not _tem_audio(entrada):
        raise ValueError('O vídeo precisa ter faixa de áudio para mixar whoosh.')

    pasta_trabalho = Path(work_dir) if work_dir is not None else (DATA_DIR / 'scratch' / 'whoosh')
    whoosh_wav = sound.effect_file('whoosh', pasta_trabalho, sounds_dir=sounds_dir)
    tempos_whoosh = [item['whoosh_t'] for item in selecionadas]

    parcial = saida.with_name(f'.{saida.stem}.whoosh.tmp{saida.suffix}')
    comando = montar_comando_mixagem(
        entrada,
        parcial,
        whoosh_wav,
        tempos_whoosh,
        volume=volume,
    )
    resultado = subprocess.run(
        comando, capture_output=True, text=True, encoding='utf-8', errors='replace'
    )
    if resultado.returncode:
        if parcial.exists():
            parcial.unlink()
        raise RuntimeError(resultado.stderr[-2000:] or 'ffmpeg falhou ao mixar whoosh.')
    parcial.replace(saida)
    return {
        'video_in': str(entrada),
        'video_out': str(saida),
        'trocas': trocas,
        'whooshes': selecionadas,
        'volume': volume,
        'efeito': str(whoosh_wav),
        'copiado_sem_alteracoes': False,
    }
