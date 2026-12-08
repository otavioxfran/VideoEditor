"""Auditoria de efeitos sonoros: conta especiais no plano e mede volume no vídeo final."""
import json
import math
import subprocess
from pathlib import Path

import numpy as np

from video_editor import media
from video_editor.finishing import models, sound as sound_module

DEFAULT_MAX_ESPECIAIS = sound_module.DEFAULT_MAX_ESPECIAIS
DEFAULT_ALVO_DB = sound_module.DEFAULT_EFFECT_DB
DEFAULT_MARGEM_DB = 5.0
DEFAULT_VOLUME_MAX_DB = DEFAULT_ALVO_DB + DEFAULT_MARGEM_DB
DEFAULT_JANELA_S = 0.35


def _ts(segundos):
    segundos = max(0.0, float(segundos))
    m, s = divmod(segundos, 60)
    return f'{int(m)}:{s:04.1f}'


def encontrar_plano(video, nome=None, plano=None):
    """Localiza `<nome>-imagens.json` ao lado do vídeo final (somente leitura)."""
    if plano is not None:
        caminho = Path(plano)
        return caminho if caminho.is_file() else None
    video_path = Path(video)
    nome_base = nome or video_path.stem.removesuffix('-final')
    candidato = video_path.parent / f'{nome_base}-imagens.json'
    return candidato if candidato.is_file() else None


def medir_janela_db(video, inicio, duracao=DEFAULT_JANELA_S, sr=48000):
    """Mede o RMS em dBFS de uma janela curta `[inicio, inicio + duracao]` no final."""
    inicio = max(0.0, float(inicio))
    duracao = max(0.05, float(duracao))
    comando = [
        media.binary('ffmpeg'), '-nostdin', '-v', 'error',
        '-ss', f'{inicio:.3f}', '-t', f'{duracao:.3f}',
        '-i', str(video),
        '-vn', '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-',
    ]
    resultado = subprocess.run(comando, capture_output=True)
    if resultado.returncode or not resultado.stdout:
        return None
    amostras = np.frombuffer(resultado.stdout, dtype=np.float32)
    if amostras.size == 0:
        return None
    rms = math.sqrt(float(np.mean(amostras.astype(np.float64) ** 2)))
    if rms <= 1e-9:
        return -120.0
    return 20.0 * math.log10(rms)


def ler_efeitos_plano(plano_path):
    """Lê os efeitos aplicados e limites a partir do JSON gravado pela produção."""
    caminho = Path(plano_path)
    dados = json.loads(caminho.read_text(encoding='utf-8'))
    if not isinstance(dados, dict):
        raise ValueError(f'Plano inválido em {caminho}.')

    sound_cfg = dados.get('sound') or {}
    teto = int(sound_cfg.get('max_especiais', DEFAULT_MAX_ESPECIAIS))
    alvo_db = float(sound_cfg.get('target_db', DEFAULT_ALVO_DB))

    if 'efeitos' in sound_cfg and isinstance(sound_cfg['efeitos'], list):
        itens = []
        for entry in sound_cfg['efeitos']:
            tipo = str(entry.get('tipo') or entry.get('kind') or '').strip().lower()
            if not tipo or tipo == 'none':
                continue
            itens.append({
                'inicio': float(entry.get('inicio', entry.get('at', 0.0))),
                'tipo': tipo,
                'alvo_db': (
                    float(entry['volume_db'])
                    if entry.get('volume_db') is not None
                    else alvo_db
                ),
                'sobre_fala': bool(entry.get('sobre_fala', False)),
                'termo': str(entry.get('termo') or ''),
            })
        return {'itens': itens, 'teto': teto, 'alvo_db': alvo_db}

    if sound_cfg.get('effects') is False:
        return {'itens': [], 'teto': teto, 'alvo_db': alvo_db}

    plan = models.load_plan(caminho)
    resolvidos = sound_module._resolved_events(plan)
    itens = []
    for inicio, tipo, explicit_db, _ in resolvidos:
        if tipo == 'none':
            continue
        item_alvo = float(explicit_db) if explicit_db is not None else (
            alvo_db + (sound_module.DEFAULT_RISER_OFFSET_DB if tipo == 'riser' else 0.0)
        )
        itens.append({
            'inicio': float(inicio),
            'tipo': str(tipo),
            'alvo_db': item_alvo,
            'sobre_fala': False,
            'termo': '',
        })
    return {'itens': itens, 'teto': teto, 'alvo_db': alvo_db}


def auditar(
    video,
    nome=None,
    plano=None,
    max_especiais=None,
    volume_max_db=None,
    janela=DEFAULT_JANELA_S,
):
    """Audita os efeitos aplicados: contagem de especiais (teto) e volume no final."""
    plano_path = encontrar_plano(video, nome=nome, plano=plano)
    if plano_path is None:
        teto_padrao = int(max_especiais) if max_especiais is not None else DEFAULT_MAX_ESPECIAIS
        limite_padrao = float(volume_max_db) if volume_max_db is not None else DEFAULT_VOLUME_MAX_DB
        return {
            'plano': None,
            'sem_plano': True,
            'especiais': 0,
            'whooshes': 0,
            'teto': teto_padrao,
            'alvo_db': DEFAULT_ALVO_DB,
            'volume_max_db': limite_padrao,
            'itens': [],
            'alertas': [],
        }

    info = ler_efeitos_plano(plano_path)
    teto = int(max_especiais) if max_especiais is not None else info['teto']
    alvo_db = info['alvo_db']
    limite_padrao = (
        float(volume_max_db)
        if volume_max_db is not None
        else alvo_db + DEFAULT_MARGEM_DB
    )

    especiais = [e for e in info['itens'] if e['tipo'] != 'whoosh']
    whooshes = [e for e in info['itens'] if e['tipo'] == 'whoosh']
    alertas = []
    if len(especiais) > teto:
        alertas.append({
            'tipo': 'teto_excedido',
            'mensagem': f'teto de efeitos especiais excedido: {len(especiais)} no plano (máximo {teto})',
        })

    medidos = []
    for item in info['itens']:
        t = float(item['inicio'])
        dur_janela = max(float(janela), 0.5) if item['tipo'] == 'riser' else float(janela)
        medido_db = medir_janela_db(video, t, duracao=dur_janela)
        limite_item = (
            float(volume_max_db)
            if volume_max_db is not None
            else float(item['alvo_db']) + DEFAULT_MARGEM_DB
        )
        excedeu = False
        if medido_db is not None and medido_db > limite_item:
            if item['sobre_fala']:
                pre_db = medir_janela_db(video, max(0.0, t - dur_janela), duracao=dur_janela) if t > 0.05 else None
                if medido_db > -10.0 or (pre_db is not None and medido_db > pre_db + 3.0):
                    excedeu = True
            else:
                excedeu = True
        if excedeu:
            alertas.append({
                'tipo': 'volume_alto',
                'inicio': t,
                'mensagem': (
                    f"{_ts(t)} ({item['tipo']}): volume medido {medido_db:.1f} dB "
                    f"acima do limite ({limite_item:.1f} dB)"
                ),
            })
        medidos.append({
            'inicio': t,
            'tipo': item['tipo'],
            'alvo_db': round(float(item['alvo_db']), 2),
            'medido_db': round(medido_db, 2) if medido_db is not None else None,
            'limite_db': round(limite_item, 2),
            'sobre_fala': item['sobre_fala'],
            'alerta_volume': excedeu,
            'termo': item['termo'],
        })

    return {
        'plano': str(plano_path),
        'sem_plano': False,
        'especiais': len(especiais),
        'whooshes': len(whooshes),
        'teto': teto,
        'alvo_db': round(alvo_db, 2),
        'volume_max_db': round(limite_padrao, 2),
        'itens': medidos,
        'alertas': alertas,
    }
