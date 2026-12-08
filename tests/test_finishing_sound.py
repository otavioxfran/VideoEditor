import json
import subprocess

import pytest

from video_editor import media
from video_editor.finishing import models, sound


def _plan(tmp_path, data):
    path = tmp_path / 'plano.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return models.load_plan(path)


def _overlay(start, mode='contain', sound_name=None):
    item = dict(start=start, end=start + 0.25, image='x.png', mode=mode)
    if sound_name is not None:
        item['sound'] = sound_name
    return item


def test_events_follow_layer_kind_and_keep_a_gap(tmp_path):
    plan = _plan(tmp_path, dict(overlays=[
        _overlay(1, sound_name='boom'),
        _overlay(1.3, mode='badge'),          # too close to the boom: dropped
        _overlay(3, mode='badge'),
        _overlay(6, mode='fill'),             # full-frame cover: silent
        _overlay(8, sound_name='none'),
    ], banners=[dict(start=10, end=12, first='a', second='b')],
       cards=[dict(at=5, label='CORREÇÃO', lines=['x'])]))
    # The card at 5 s shifts everything after it by 4 s.
    assert sound.events(plan) == [(1.0, 'boom'), (3.0, 'pop'), (5.0, 'whoosh'), (14.0, 'pop')]


def test_music_is_chosen_from_the_folder_and_stays_stable(tmp_path):
    folder = tmp_path / 'music'
    assert sound.music_file('auto', 'job-1', folder) is None
    folder.mkdir()
    for name in ('a.mp3', 'b.wav', 'notas.txt'):
        (folder / name).write_bytes(b'x')
    first = sound.music_file('auto', 'job-1', folder)
    assert first.suffix in ('.mp3', '.wav')
    assert sound.music_file('auto', 'job-1', folder) == first
    assert sound.music_file('none', 'job-1', folder) is None


def test_plans_without_sound_are_left_untouched(tmp_path):
    plan = _plan(tmp_path, dict(overlays=[_overlay(1)]))
    assert sound.mix(tmp_path / 'in.mp4', tmp_path / 'out.mp4', plan, 3, tmp_path) is None


@pytest.mark.slow
def test_mix_adds_effects_and_ducked_music_without_touching_video(tmp_path):
    video = tmp_path / 'in.mp4'
    subprocess.run([
        media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
        '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=30:duration=4',
        '-f', 'lavfi', '-i', 'sine=frequency=220:duration=4',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(video),
    ], check=True)
    music = tmp_path / 'music'
    music.mkdir()
    subprocess.run([
        media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2', str(music / 'faixa.wav'),
    ], check=True)
    plan = _plan(tmp_path, dict(overlays=[_overlay(1, mode='badge'), _overlay(2.5, sound_name='boom')],
                                sound=dict(effects=True, music='auto')))
    out = tmp_path / 'out.mp4'
    result = sound.mix(video, out, plan, 4.0, tmp_path / 'work', seed='j', music_dir=music,
                       sounds_dir=tmp_path / 'sem-sons')  # isolate from the user's config/sounds.local
    assert result['effects'] == 2 and result['music'].endswith('faixa.wav')
    probe = json.loads(media.run([
        'ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(out),
    ]))['streams']
    kinds = {stream['codec_type']: stream for stream in probe}
    assert kinds['video']['codec_name'] == 'h264' and kinds['audio']['codec_name'] == 'aac'
    assert float(kinds['audio']['duration']) == pytest.approx(4.0, abs=0.1)
    # The synthesized effects were generated once and reused.
    assert sorted(p.name for p in (tmp_path / 'work' / 'sfx').iterdir()) == ['boom.wav', 'pop.wav']


def test_loose_events_join_the_layers_and_follow_the_cards(tmp_path):
    plan = _plan(tmp_path, dict(
        overlays=[_overlay(1, sound_name='kaching')],
        cards=[dict(at=5, label='CORREÇÃO', lines=['x'])],
        sound=dict(events=[dict(at=3, kind='riser'), dict(at=7, kind='scratch'),
                           dict(at=7.2, kind='ding')])))   # too close to the scratch: dropped
    assert sound.events(plan) == [(1.0, 'kaching'), (3.0, 'riser'), (5.0, 'whoosh'),
                                  (11.0, 'scratch')]


def test_loose_events_are_validated(tmp_path):
    with pytest.raises(ValueError, match='efeito inválido'):
        _plan(tmp_path, dict(sound=dict(events=[dict(at=1, kind='fart')])))
    with pytest.raises(ValueError, match='tempo inválido'):
        _plan(tmp_path, dict(sound=dict(events=[dict(at=-1, kind='ding')])))


def test_new_kinds_use_the_users_file_or_fall_back(tmp_path):
    folder = tmp_path / 'sons'
    folder.mkdir()
    (folder / 'kaching.mp3').write_bytes(b'x')
    (folder / 'pop.wav').write_bytes(b'x')
    assert sound.effect_file('kaching', tmp_path, folder) == folder / 'kaching.mp3'
    # No ding of the user's own: the closest effect (pop) stands in.
    assert sound.effect_file('ding', tmp_path, folder) == folder / 'pop.wav'
    with pytest.raises(ValueError):
        sound.effect_file('fart', tmp_path, folder)


def _write_sine_wav(path, freq=440.0, duration=0.5, db=-12.0, sr=48000):
    import math
    import wave
    import numpy as np

    # Sine wave RMS = amplitude / sqrt(2) -> amplitude = sqrt(2) * 10^(db/20)
    amp = min(0.99, math.sqrt(2.0) * (10.0 ** (db / 20.0)))
    t = np.arange(int(round(duration * sr)), dtype=np.float64) / sr
    mono = amp * np.sin(2.0 * math.pi * freq * t)
    stereo = np.column_stack([mono, mono])
    pcm = np.clip(np.round(stereo * 32767.0), -32768, 32767).astype('<i2')
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def test_mapa_padrao_e_riser_terminando_no_inicio(tmp_path):
    sons = tmp_path / 'sons'
    sons.mkdir()
    _write_sine_wav(sons / 'riser.wav', duration=1.5, db=-29.0)

    logo = {'kind': 'overlay', 'kind_asset': 'logo', 'payload': {'mode': 'badge'}}
    img = {'kind': 'overlay', 'kind_asset': 'lugar', 'payload': {'mode': 'contain'}}
    capa = {'kind': 'cover', 'evidence': {'reference': 'obs.png'}, 'payload': {'mode': 'fill'}}
    card_dinheiro = {
        'kind': 'overlay', 'cartao_dado': True, 'kind_asset': 'cartao_dado',
        'term': 'R$ 1.200', 'evidence': {'tipo': 'dinheiro', 'numero': 'R$ 1.200'},
        'payload': {'mode': 'contain'},
    }
    card_usd = {
        'kind': 'overlay', 'cartao_dado': True, 'kind_asset': 'cartao_dado',
        'term': 'US$ 50', 'frase': 'custa cinquenta dólares',
        'payload': {'mode': 'contain'},
    }
    card_reais = {
        'kind': 'overlay', 'cartao_dado': True, 'kind_asset': 'cartao_dado',
        'term': '100 reais', 'frase': 'vale 100 reais hoje',
        'payload': {'mode': 'contain'},
    }
    card_pct = {
        'kind': 'overlay', 'cartao_dado': True, 'kind_asset': 'cartao_dado',
        'term': '82%', 'evidence': {'tipo': 'porcentagem', 'numero': '82%'},
        'payload': {'mode': 'contain'},
    }
    card_real_falso = {
        'kind': 'overlay', 'cartao_dado': True, 'kind_asset': 'cartao_dado',
        'term': '82%', 'frase': 'o problema realmente cresceu 82%',
        'payload': {'mode': 'contain'},
    }
    revelacao = {'kind': 'overlay', 'revelacao': True, 'payload': {'mode': 'contain'}}
    zoom = {'kind': 'zoom', 'payload': {}}

    assert sound.map_layer_sound(logo) == 'pop'
    assert sound.map_layer_sound(img) == 'pop'
    assert sound.map_layer_sound(capa) == 'none'
    assert sound.map_layer_sound(card_dinheiro) == 'kaching'
    assert sound.map_layer_sound(card_usd) == 'kaching'
    assert sound.map_layer_sound(card_reais) == 'kaching'
    assert sound.map_layer_sound(card_pct) == 'ding'
    assert sound.map_layer_sound(card_real_falso) == 'ding'
    assert sound.map_layer_sound(revelacao) == 'riser'
    assert sound.map_layer_sound(zoom) == 'none'
    assert sound.map_layer_sound(img, {'imagem': 'whoosh'}) == 'whoosh'

    plan = _plan(tmp_path, dict(overlays=[
        dict(start=10.0, end=13.0, image='x.png', mode='contain', revelacao=True),
    ]))
    assert sound.events(plan, sounds_dir=sons) == [(8.5, 'riser')]


def test_orcamento_teto_distancia_20s_e_prioridade():
    # Conflito < 20s: card de dado (t=30) deve vencer imagem (t=20);
    # logo (t=65) e outro card (t=120) entram; whoosh nunca conta no teto.
    candidatos = [
        {'key': 'w1', 'tempo': 10.0, 'kind': 'whoosh', 'tier': 1, 'nota': 0.5},
        {'key': 'img1', 'tempo': 20.0, 'kind': 'pop', 'tier': 1, 'nota': 0.9},
        {'key': 'card1', 'tempo': 30.0, 'kind': 'kaching', 'tier': 3, 'nota': 1.0},
        {'key': 'logo1', 'tempo': 45.0, 'kind': 'pop', 'tier': 2, 'nota': 0.9},  # 15s de card1 -> fora
        {'key': 'logo2', 'tempo': 65.0, 'kind': 'pop', 'tier': 2, 'nota': 0.8},
        {'key': 'img2', 'tempo': 95.0, 'kind': 'pop', 'tier': 1, 'nota': 0.8},
        {'key': 'card2', 'tempo': 120.0, 'kind': 'ding', 'tier': 3, 'nota': 1.0},
        {'key': 'img3', 'tempo': 155.0, 'kind': 'pop', 'tier': 1, 'nota': 0.95},
        {'key': 'w2', 'tempo': 156.0, 'kind': 'whoosh', 'tier': 1, 'nota': 0.5},
    ]
    chosen, dropped = sound.select_sound_budget(candidatos, max_especiais=3, min_gap=20.0)
    chosen_keys = [c['key'] for c in chosen]
    assert 'w1' in chosen_keys and 'w2' in chosen_keys
    especiais = [c for c in chosen if c['kind'] != 'whoosh']
    assert [c['key'] for c in especiais] == ['card1', 'logo2', 'card2']
    for left, right in zip(especiais, especiais[1:]):
        assert right['tempo'] - left['tempo'] >= 20.0
    motivos = {d['key']: d['motivo'] for d in dropped}
    assert '20 s' in motivos['img1']
    assert '20 s' in motivos['logo1']
    assert 'limite máximo de 3' in motivos['img3']


def test_orcamento_prioriza_mais_espacados_no_mesmo_nivel():
    candidatos = [
        {'key': 'a', 'tempo': 10.0, 'kind': 'pop', 'tier': 1, 'nota': 0.8},
        {'key': 'b', 'tempo': 35.0, 'kind': 'pop', 'tier': 1, 'nota': 0.8},
        {'key': 'c', 'tempo': 60.0, 'kind': 'pop', 'tier': 1, 'nota': 0.8},
        {'key': 'd', 'tempo': 90.0, 'kind': 'pop', 'tier': 1, 'nota': 0.8},
        {'key': 'e', 'tempo': 120.0, 'kind': 'pop', 'tier': 1, 'nota': 0.8},
    ]
    chosen, dropped = sound.select_sound_budget(candidatos, max_especiais=3, min_gap=20.0)
    assert [c['key'] for c in chosen] == ['a', 'c', 'e']
    assert len(dropped) == 2


def test_normalizacao_por_arquivo_e_riser_abaixo(tmp_path):
    alto = _write_sine_wav(tmp_path / 'alto.wav', db=-10.0)
    baixo = _write_sine_wav(tmp_path / 'baixo.wav', db=-40.0)
    riser = _write_sine_wav(tmp_path / 'riser.wav', db=-15.0)

    assert sound.measure_rms_db(alto) == pytest.approx(-10.0, abs=0.1)
    assert sound.measure_rms_db(baixo) == pytest.approx(-40.0, abs=0.1)

    ganho_alto = sound.normalization_gain_db(alto, target_db=-27.0, kind='pop')
    ganho_baixo = sound.normalization_gain_db(baixo, target_db=-27.0, kind='pop')
    ganho_riser = sound.normalization_gain_db(riser, target_db=-27.0, kind='riser')
    assert (-10.0 + ganho_alto) == pytest.approx(-27.0, abs=0.1)
    assert (-40.0 + ganho_baixo) == pytest.approx(-27.0, abs=0.1)
    assert (-15.0 + ganho_riser) == pytest.approx(-29.0, abs=0.1)


def test_reducao_de_4db_quando_cai_sobre_fala_forte(tmp_path, monkeypatch):
    import wave
    import numpy as np

    sr = 16000
    dur = 60.0
    amostras = np.zeros(int(dur * sr), dtype=np.float32)
    # Trecho de fala forte em 40..44 s (~ -16 dBFS) e pausa silenciosa em 10..14 s.
    t = np.arange(4 * sr, dtype=np.float32) / sr
    amostras[40 * sr:44 * sr] = 0.22 * np.sin(2.0 * np.pi * 200.0 * t)
    wav_voz = tmp_path / 'voz.wav'
    pcm = np.clip(np.round(amostras * 32767.0), -32768, 32767).astype('<i2')
    with wave.open(str(wav_voz), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    plan_dict = {
        'overlays': [
            {'start': 10.0, 'end': 13.0, 'image': 'a.png', 'mode': 'badge'},
            {'start': 41.0, 'end': 43.5, 'image': 'b.png', 'mode': 'contain'},
        ],
        'banners': [],
        'cards': [],
        'sound': {'effects': True, 'music': 'none'},
    }
    items = [
        {'kind': 'overlay', 'start': 10.0, 'end': 13.0, 'kind_asset': 'logo', 'nota': 0.9,
         'payload': {'mode': 'badge'}},
        {'kind': 'overlay', 'start': 41.0, 'end': 43.5, 'kind_asset': 'cartao_dado',
         'cartao_dado': True, 'term': 'R$ 500', 'evidence': {'tipo': 'dinheiro'},
         'nota': 1.0, 'payload': {'mode': 'contain'}},
    ]
    res = sound.planejar_sons_producao(plan_dict, items, video_path=wav_voz)
    por_tempo = {e['inicio']: e for e in res['efeitos']}
    assert por_tempo[10.0]['tipo'] == 'pop'
    assert por_tempo[10.0]['sobre_fala'] is False
    assert por_tempo[10.0]['volume_db'] == pytest.approx(-27.0)

    assert por_tempo[41.0]['tipo'] == 'kaching'
    assert por_tempo[41.0]['sobre_fala'] is True
    assert por_tempo[41.0]['volume_db'] == pytest.approx(-31.0)
    assert plan_dict['overlays'][0]['sound_db'] == pytest.approx(-27.0)
    assert plan_dict['overlays'][1]['sound_db'] == pytest.approx(-31.0)


def test_mix_aplica_ganho_normalizado_e_sem_compressao_ou_eq(tmp_path, monkeypatch):
    sounds_dir = tmp_path / 'sons'
    sounds_dir.mkdir()
    _write_sine_wav(sounds_dir / 'pop.wav', db=-12.0)

    comandos = []
    monkeypatch.setattr(sound, '_ffmpeg', lambda args: comandos.append(args))
    monkeypatch.setattr(sound, 'read_audio_mono', lambda *_a, **_kw: None)

    plan = _plan(tmp_path, dict(
        overlays=[dict(start=2.0, end=4.0, image='x.png', mode='badge')],
        sound=dict(effects=True, music='none', target_db=-27.0),
    ))
    video_in = tmp_path / 'in.mp4'
    video_in.write_bytes(b'fake')
    res = sound.mix(video_in, tmp_path / 'out.mp4', plan, 5.0, tmp_path / 'work', sounds_dir=sounds_dir)
    assert res['effects'] == 1
    assert res['applied'][0]['volume_db'] == pytest.approx(-27.0)
    fc = comandos[0][comandos[0].index('-filter_complex') + 1]
    assert 'volume=-15.0' in fc
    assert 'acompressor' not in fc and 'equalizer' not in fc and 'alimiter' not in fc
