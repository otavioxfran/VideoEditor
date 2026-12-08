"""Testes rápidos (e slow com FFmpeg) para `video_editor/auditoria/efeitos.py`."""
import json
import math
import shutil
import subprocess
import wave

import numpy as np
import pytest

from video_editor import media
from video_editor.auditoria import efeitos, relatorio


def _escrever_wav(path, duracao=6.0, eventos=(), sr=48000):
    amostras = np.zeros(int(round(duracao * sr)), dtype=np.float64)
    for inicio, seg_dur, db in eventos:
        amp = min(0.99, math.sqrt(2.0) * (10.0 ** (db / 20.0)))
        i0 = int(round(inicio * sr))
        i1 = min(len(amostras), int(round((inicio + seg_dur) * sr)))
        t = np.arange(i1 - i0, dtype=np.float64) / sr
        amostras[i0:i1] += amp * np.sin(2.0 * math.pi * 440.0 * t)
    pcm = np.clip(np.round(amostras * 32767.0), -32768, 32767).astype('<i2')
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def _plano(tmp_path, nome, sound_data, overlays=()):
    path = tmp_path / f'{nome}-imagens.json'
    path.write_text(
        json.dumps({
            'overlays': list(overlays),
            'banners': [],
            'cards': [],
            'sound': sound_data,
        }),
        encoding='utf-8',
    )
    return path


def test_auditoria_conta_especiais_ignora_whoosh_e_alerta_teto(tmp_path):
    video = _escrever_wav(
        tmp_path / 'v-final.wav',
        duracao=10.0,
        eventos=[
            (1.0, 0.5, -27.0),
            (2.0, 0.5, -27.0),
            (3.0, 0.5, -27.0),
            (4.0, 0.5, -27.0),
            (5.0, 0.5, -27.0),
            (6.0, 0.5, -27.0),
        ],
    )
    _plano(tmp_path, 'v', {
        'effects': True,
        'max_especiais': 4,
        'target_db': -27.0,
        'efeitos': [
            {'inicio': 1.0, 'tipo': 'whoosh', 'volume_db': -27.0},
            {'inicio': 2.0, 'tipo': 'pop', 'volume_db': -27.0},
            {'inicio': 3.0, 'tipo': 'kaching', 'volume_db': -27.0},
            {'inicio': 4.0, 'tipo': 'ding', 'volume_db': -27.0},
            {'inicio': 5.0, 'tipo': 'pop', 'volume_db': -27.0},
            {'inicio': 6.0, 'tipo': 'riser', 'volume_db': -29.0},
        ],
    })
    res = efeitos.auditar(video, nome='v')
    assert res['sem_plano'] is False
    assert res['whooshes'] == 1
    assert res['especiais'] == 5
    assert res['teto'] == 4
    assert any(a['tipo'] == 'teto_excedido' for a in res['alertas'])
    assert not any(a['tipo'] == 'volume_alto' for a in res['alertas'])


def test_auditoria_alerta_volume_alto_em_janela_curta(tmp_path):
    video = _escrever_wav(
        tmp_path / 'v-final.wav',
        duracao=8.0,
        eventos=[
            (1.0, 0.5, -27.0),  # dentro do alvo
            (4.0, 0.5, -12.0),  # estourado (> -22 dB)
        ],
    )
    _plano(tmp_path, 'v', {
        'effects': True,
        'max_especiais': 4,
        'target_db': -27.0,
        'efeitos': [
            {'inicio': 1.0, 'tipo': 'pop', 'volume_db': -27.0},
            {'inicio': 4.0, 'tipo': 'kaching', 'volume_db': -27.0},
        ],
    })
    res = efeitos.auditar(video, nome='v')
    assert res['especiais'] == 2
    assert len(res['alertas']) == 1
    assert res['alertas'][0]['tipo'] == 'volume_alto'
    assert res['itens'][0]['medido_db'] == pytest.approx(-27.0, abs=0.4)
    assert res['itens'][0]['alerta_volume'] is False
    assert res['itens'][1]['medido_db'] == pytest.approx(-12.0, abs=0.4)
    assert res['itens'][1]['alerta_volume'] is True


def test_auditoria_reconstroi_de_plano_bruto_e_relatorio_md(tmp_path):
    video = _escrever_wav(tmp_path / 'v-final.wav', duracao=6.0, eventos=[(2.0, 0.4, -27.0)])
    _plano(
        tmp_path,
        'v',
        {'effects': True, 'music': 'none', 'max_especiais': 4},
        overlays=[{'start': 2.0, 'end': 4.0, 'image': 'x.png', 'mode': 'badge', 'sound': 'pop'}],
    )
    res = efeitos.auditar(video, nome='v')
    assert res['especiais'] == 1
    assert res['alertas'] == []
    assert res['itens'][0]['tipo'] == 'pop'

    md = relatorio.montar({
        'resolvido': {
            'nome': 'v', 'video': video, 'duracao': 6.0, 'job_id': 'j',
            'export_id': 'e1', 'revisao': 1, 'offset': 0.0, 'avisos': [],
        },
        'pulado': {'frames': 'p', 'emendas': 'p', 'fala': 'p', 'numeros': 'p', 'espelho': 'p', 'removida': 'p'},
        'efeitos': res,
        'gerado_em': '2026-12-07',
        'segundos': 1,
    })
    assert '## 7. Efeitos sonoros' in md
    assert 'Efeitos especiais no plano: 1 (teto 4)' in md
    assert '| 0:02.0 | pop | -27.0 dB |' in md


def test_auditoria_sem_plano_nao_alerta(tmp_path):
    video = tmp_path / 'sem-final.mp4'
    video.write_bytes(b'x')
    res = efeitos.auditar(video, nome='sem')
    assert res['sem_plano'] is True
    assert res['alertas'] == []


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg ausente')
def test_slow_auditoria_efeitos_em_mp4_sintetico(tmp_path):
    wav = _escrever_wav(tmp_path / 'trilha.wav', duracao=4.0, eventos=[(1.5, 0.4, -27.0)])
    video = tmp_path / 'mp4-final.mp4'
    subprocess.run([
        media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
        '-f', 'lavfi', '-i', 'color=c=black:s=320x180:r=15:d=4',
        '-i', str(wav), '-c:v', 'libx264', '-c:a', 'aac', '-b:a', '192k', '-shortest',
        str(video),
    ], check=True)
    _plano(tmp_path, 'mp4', {
        'effects': True,
        'max_especiais': 4,
        'target_db': -27.0,
        'efeitos': [{'inicio': 1.5, 'tipo': 'pop', 'volume_db': -27.0}],
    })
    res = efeitos.auditar(video, nome='mp4')
    assert res['especiais'] == 1
    assert res['alertas'] == []
    assert res['itens'][0]['medido_db'] == pytest.approx(-27.0, abs=1.5)
