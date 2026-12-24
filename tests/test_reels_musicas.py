"""Testes do rodízio de músicas e do início automático (drop) dos moldes R/S/T."""
import json
import os
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from video_editor.reels import musicas
from video_editor.reels.spec import load_spec


@pytest.fixture(autouse=True)
def _config_isolado(tmp_path, monkeypatch):
    from video_editor.reels import spec as spec_mod
    cfg = tmp_path / 'config'
    monkeypatch.setattr(musicas, 'CONFIG_DIR', cfg)
    monkeypatch.setattr(musicas, 'HISTORICO_PATH', cfg / 'musicas-historico.json')
    monkeypatch.setattr(musicas, 'CACHE_PATH', cfg / 'musicas-cache.json')
    monkeypatch.setattr(spec_mod, 'MUSIC_DIR', tmp_path / 'sem-musica')


def _wav(caminho, segundos, conteudo=None, taxa=8000):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    n = int(round(segundos * taxa))
    if conteudo is None:
        t = np.arange(n, dtype=np.float32) / float(taxa)
        dados = (np.sin(2 * np.pi * 220 * t) * 0.1 * 32767).astype('<i2')
    else:
        dados = np.asarray(conteudo[:n], dtype='<i2')
        if len(dados) < n:
            dados = np.concatenate([dados, np.zeros(n - len(dados), dtype='<i2')])
    with wave.open(str(caminho), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(taxa)
        w.writeframes(dados.tobytes())
    return caminho


def _spec_com_pasta(tmp_path, pasta, **reel):
    base = {
        'id': 'M01',
        'gravacao': 'cam',
        'janelas': [[0, 5]],
        'gancho': ['LINHA UM'],
        'molde': 'T',
        'cenas': [{'ate': 99, 'tipo': 'rosto'}],
        'musica': str(pasta),
    }
    base.update(reel)
    dados = {
        'gravacoes': {'cam': {'job': 'j1', 'camera': 'camera.mp4', 'offset': 0.0}},
        'reels': [base],
    }
    path = tmp_path / f"spec-{base['id']}.json"
    path.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    return load_spec(path)


# --------------------------------------------------------------------------- rodízio


def test_rodizio_estavel_sem_repetir_ate_usar_todas_e_sem_repetir_a_anterior(tmp_path):
    pasta = tmp_path / 'mus'
    for indice in range(5):
        _wav(pasta / ('sub/' if indice == 4 else '') / f'{indice}.wav', 11.0)
    validas = [p.relative_to(pasta).as_posix() for p in musicas.listar_faixas(pasta)]
    assert validas == ['0.wav', '1.wav', '2.wav', '3.wav', 'sub/4.wav']

    historico_path = musicas.caminho_historico()
    assert not historico_path.exists()
    seq = []
    for reel in ('R1', 'R2', 'R3', 'R4', 'R5', 'R6', 'R7'):
        escolhida = musicas.escolher_faixa(pasta, reel)
        rel = escolhida.relative_to(pasta).as_posix()
        seq.append(rel)
        assert musicas.caminho_historico() == historico_path
        dados = json.loads(historico_path.read_text(encoding='utf-8'))
        registro = dados['historico'][-1]
        assert registro['id'] == reel and registro['faixa'] == rel
        assert 'inicio' in registro

    # usa todas antes de repetir qualquer faixa
    assert set(seq[:5]) == set(validas)
    assert len(set(seq[:5])) == 5
    # não repete a faixa do reel anterior (inclusive na virada e entre execuções)
    assert all(a != b for a, b in zip(seq, seq[1:]))
    assert set(seq[5:]) <= set(validas)
    # a ordem embaralhada é estável: apagar o histórico não muda a ordem
    primeira_ordem = seq[:5]
    historico_path.unlink()
    nova = []
    for reel in ('N1', 'N2', 'N3', 'N4', 'N5'):
        nova.append(musicas.escolher_faixa(pasta, reel).relative_to(pasta).as_posix())
    assert nova == primeira_ordem


def test_mesmo_reel_mantem_faixa_a_menos_que_musica_mude(tmp_path):
    pasta1 = tmp_path / 'mus1'
    pasta2 = tmp_path / 'mus2'
    for i in range(3):
        _wav(pasta1 / f'a{i}.wav', 11.0)
        _wav(pasta2 / f'b{i}.wav', 11.0)
    spec = _spec_com_pasta(tmp_path, pasta1, id='M01', musica_inicio=1.25)
    reel = spec.reels[0]
    primeira = spec.musica_de(reel)
    assert primeira.parent == pasta1.resolve()
    assert primeira.name.startswith('a')
    # outra execução/outro reel
    segunda = musicas.escolher_faixa(pasta1, 'M02')
    assert segunda != primeira
    # renderizar M01 de novo mantém a faixa original
    assert spec.musica_de(reel) == primeira
    # mudar `musica` escolhe faixa da nova pasta
    reel.musica = str(pasta2)
    nova = spec.musica_de(reel)
    assert nova.parent == pasta2.resolve()
    assert nova.name.startswith('b')
    # o início pedido (número) fica registrado no histórico
    dados = json.loads(musicas.caminho_historico().read_text(encoding='utf-8'))
    registro = next(r for r in dados['historico'] if r['id'] == 'M01')
    assert registro['inicio'] == 1.25


def test_pasta_aceita_subpastas_e_ignora_ilegiveis_e_curtas_com_aviso(tmp_path):
    pasta = tmp_path / 'mus'
    boas = []
    for nome in ('a.mp3', 'b.wav', 'c.m4a', 'd.flac', 'e.ogg', 'f.opus'):
        valida = _wav(pasta / 'sub' / (Path(nome).stem + '.wav'), 11.0)
        boas.append(valida)
    # extensões aceitas entram na busca mesmo que o conteúdo seja inválido (e aí avisam)
    for nome in ('a.mp3', 'b.wav', 'c.m4a', 'd.flac', 'e.ogg', 'f.opus'):
        (pasta / nome).write_bytes(b'nao e audio')
    _wav(pasta / 'curta.wav', 4.0)
    (pasta / 'nota.txt').write_text('ignorar', encoding='utf-8')

    with pytest.warns(UserWarning) as avisos:
        faixas = musicas.listar_faixas(pasta)
    nomes = [p.name for p in faixas]
    assert all(name.endswith('.wav') and name.startswith('sub') is False for name in nomes)
    assert sorted(nomes) == ['a.wav', 'b.wav', 'c.wav', 'd.wav', 'e.wav', 'f.wav']
    texto = ' '.join(str(a.message) for a in avisos)
    assert 'curta.wav' in texto and 'ilegível' in texto
    assert not any(p.suffix == '.txt' for p in faixas)


def test_pasta_sem_faixas_validas_gera_erro_ou_none_no_padrao(tmp_path):
    pasta = tmp_path / 'vazia'
    pasta.mkdir()
    (pasta / 'x.wav').write_bytes(b'x')
    with pytest.warns(UserWarning):
        with pytest.raises(musicas.MusicaError):
            musicas.escolher_faixa(pasta, 'R1')
    with pytest.warns(UserWarning):
        assert musicas.escolher_faixa(pasta, 'R1', padrao=True) is None


def test_escolher_musica_resolve_inicio_auto_ou_numero(tmp_path):
    pasta = tmp_path / 'mus'
    for i in range(2):
        _wav(pasta / f'{i}.wav', 30.0)
    escolha = musicas.escolher_musica(pasta, 'A1', duracao=8.0,
                                      musica_inicio='auto')
    assert escolha.de_pasta and escolha.faixa.is_file()
    assert 0.0 <= escolha.inicio <= 30.0 - 8.0
    escolha_num = musicas.escolher_musica(pasta, 'A2', duracao=8.0,
                                          musica_inicio=3.5)
    assert escolha_num.inicio == 3.5
    dados = json.loads(musicas.caminho_historico().read_text(encoding='utf-8'))
    reg = {r['id']: r for r in dados['historico']}
    assert reg['A1']['inicio'] == escolha.inicio
    assert reg['A2']['inicio'] == 3.5


# --------------------------------------------------------------------------- início automático


def _audio_com_drop(segundos=40.0, inicio_forte=12.0, duracao_forte=20.0, taxa=8000):
    n = int(segundos * taxa)
    t = np.arange(n, dtype=np.float32) / float(taxa)
    sinal = np.zeros(n, dtype=np.float32)
    forte = (t >= inicio_forte) & (t < inicio_forte + duracao_forte)
    sinal[forte] = (0.45 * np.sin(2 * np.pi * 70 * t[forte])
                    + 0.25 * np.sin(2 * np.pi * 110 * t[forte]))
    return np.round(sinal * 32767.0).astype('<i2')


def test_auto_acha_o_drop_com_erro_ate_0_3s_e_usa_cache(tmp_path):
    caminho = tmp_path / 'drop.wav'
    _wav(caminho, 40.0, _audio_com_drop(40.0, 12.0, 20.0), taxa=8000)
    inicio = musicas.inicio_automatico(caminho, 8.0)
    assert abs(inicio - 12.0) <= 0.3
    cache_path = musicas.caminho_cache()
    assert cache_path.exists()
    cache = json.loads(cache_path.read_text(encoding='utf-8'))
    chaves = list(cache['faixas'])
    assert len(chaves) == 1
    entrada = cache['faixas'][chaves[0]]
    assert entrada['caminho'] == str(caminho.resolve())
    assert entrada['tamanho'] == caminho.stat().st_size
    assert entrada['mtime'] == caminho.stat().st_mtime_ns

    # segunda chamada usa o cache e é determinística
    t0 = time.perf_counter()
    assert musicas.inicio_automatico(caminho, 8.0) == inicio
    assert time.perf_counter() - t0 < 0.5
    # mudar tamanho/mtime invalida a chave
    os.utime(caminho, ns=(caminho.stat().st_atime_ns,
                          caminho.stat().st_mtime_ns + 1_000_000_000))
    assert musicas.inicio_automatico(caminho, 8.0) == inicio
    cache2 = json.loads(cache_path.read_text(encoding='utf-8'))
    assert len(cache2['faixas']) == 2


def test_auto_respeita_duracao_do_reel_ate_o_fim_e_determinismo(tmp_path):
    # drop em 12 s, faixa de 30 s: com reel de 20 s o início máximo é 10 s
    caminho = tmp_path / 'drop-tarde.wav'
    _wav(caminho, 30.0, _audio_com_drop(30.0, 12.0, 17.0), taxa=8000)
    inicio = musicas.inicio_automatico(caminho, 20.0)
    assert inicio <= 10.0 + 1e-6
    assert musicas.inicio_automatico(caminho, 20.0) == inicio
    # reel curto: acha o drop em 12 s
    assert abs(musicas.inicio_automatico(caminho, 5.0) - 12.0) <= 0.3


def test_auto_silencio_total_ou_faixa_curta_cai_para_zero(tmp_path):
    silencio = _wav(tmp_path / 'silencio.wav', 20.0, np.zeros(20 * 8000), taxa=8000)
    assert musicas.inicio_automatico(silencio, 5.0) == 0.0
    curta = _wav(tmp_path / 'curta.wav', 11.0, _audio_com_drop(11.0, 1.0, 10.0),
                 taxa=8000)
    assert musicas.inicio_automatico(curta, 15.0) == 0.0


def test_auto_analisa_faixa_de_3min_em_menos_de_3s(tmp_path):
    taxa = 8000
    n = 180 * taxa
    t = np.arange(n, dtype=np.float32) / float(taxa)
    sinal = np.zeros(n, dtype=np.float32)
    forte = (t >= 120.0) & (t < 150.0)
    sinal[forte] = 0.5 * np.sin(2 * np.pi * 70 * t[forte])
    caminho = tmp_path / 'tres-min.wav'
    _wav(caminho, 180.0, np.round(sinal * 32767.0).astype('<i2'), taxa=taxa)
    inicio = time.perf_counter()
    resultado = musicas.inicio_automatico(caminho, 15.0)
    decorrido = time.perf_counter() - inicio
    assert abs(resultado - 120.0) <= 0.3
    assert decorrido < 3.0


def test_auto_escolhe_drop_depois_de_intro_forte_e_pausa(tmp_path):
    # intro com 2 s fortes (0-2 s), pausa (2-6 s) e drop sustentado (6-26 s)
    taxa = 8000
    segundos = 32.0
    n = int(segundos * taxa)
    t = np.arange(n, dtype=np.float32) / float(taxa)
    sinal = np.zeros(n, dtype=np.float32)
    forte = ((t >= 0.0) & (t < 2.0)) | ((t >= 6.0) & (t < 26.0))
    sinal[forte] = (0.45 * np.sin(2 * np.pi * 70 * t[forte])
                    + 0.25 * np.sin(2 * np.pi * 110 * t[forte]))
    caminho = tmp_path / 'intro-pausa-drop.wav'
    _wav(caminho, segundos, np.round(sinal * 32767.0).astype('<i2'), taxa=taxa)
    inicio = musicas.inicio_automatico(caminho, 10.0)
    assert abs(inicio - 6.0) <= 0.3


def test_cache_invalida_versao_antiga_do_algoritmo(tmp_path):
    taxa = 8000
    segundos = 32.0
    n = int(segundos * taxa)
    t = np.arange(n, dtype=np.float32) / float(taxa)
    sinal = np.zeros(n, dtype=np.float32)
    forte = (t >= 6.0) & (t < 26.0)
    sinal[forte] = (0.45 * np.sin(2 * np.pi * 70 * t[forte])
                    + 0.25 * np.sin(2 * np.pi * 110 * t[forte]))
    caminho = tmp_path / 'drop-cache.wav'
    _wav(caminho, segundos, np.round(sinal * 32767.0).astype('<i2'), taxa=taxa)
    st = caminho.stat()
    chave_antiga = f'{caminho.resolve()}|{st.st_size}|{st.st_mtime_ns}'
    cache_path = musicas.caminho_cache()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({
        'versao': 1,
        'faixas': {
            chave_antiga: {
                'caminho': str(caminho.resolve()),
                'tamanho': int(st.st_size),
                'mtime': int(st.st_mtime_ns),
                'duracao': segundos,
                'hop': 0.05,
                'baixo': [0.0] * 640,
                'total': [0.0] * 640,
            },
        },
    }), encoding='utf-8')
    inicio = musicas.inicio_automatico(caminho, 10.0)
    assert abs(inicio - 6.0) <= 0.3
    cache = json.loads(cache_path.read_text(encoding='utf-8'))
    assert cache['versao'] == musicas.VERSAO_DROP
    assert chave_antiga in cache['faixas']
    novas = [k for k in cache['faixas'] if k != chave_antiga]
    assert len(novas) == 1
    assert novas[0].endswith(f'|v{musicas.VERSAO_DROP}')


def test_rerender_com_auto_recalcula_inicio_antigo_do_historico(tmp_path):
    pasta = tmp_path / 'mus'
    taxa = 8000
    segundos = 32.0
    n = int(segundos * taxa)
    t = np.arange(n, dtype=np.float32) / float(taxa)
    sinal = np.zeros(n, dtype=np.float32)
    forte = (t >= 6.0) & (t < 26.0)
    sinal[forte] = (0.45 * np.sin(2 * np.pi * 70 * t[forte])
                    + 0.25 * np.sin(2 * np.pi * 110 * t[forte]))
    faixa = _wav(pasta / 'drop.wav', segundos,
                 np.round(sinal * 32767.0).astype('<i2'), taxa=taxa)
    hist_path = musicas.caminho_historico()
    hist_path.parent.mkdir(parents=True, exist_ok=True)
    hist_path.write_text(json.dumps({
        'historico': [{
            'id': 'T2-comparacao',
            'reel': 'T2-comparacao',
            'faixa': 'drop.wav',
            'inicio': 0.25,
            'musica': str(pasta.resolve()),
            'pasta': str(pasta.resolve()),
            'caminho': str(faixa.resolve()),
        }],
        'pastas': {},
    }), encoding='utf-8')
    escolha = musicas.escolher_musica(pasta, 'T2-comparacao', duracao=10.0,
                                      musica_inicio='auto')
    assert escolha.faixa == faixa
    assert abs(escolha.inicio - 6.0) <= 0.3
    dados = json.loads(hist_path.read_text(encoding='utf-8'))
    registro = next(r for r in dados['historico'] if r['id'] == 'T2-comparacao')
    assert registro['inicio'] == escolha.inicio
    assert registro['inicio_auto'] is True


def test_spec_musica_inicio_auto_padrao_em_pasta_e_numero_continua_valendo(tmp_path):
    pasta = tmp_path / 'mus'
    _wav(pasta / 'a.wav', 20.0)
    spec = _spec_com_pasta(tmp_path, pasta, id='M01')
    assert spec.reels[0].musica_inicio == 'auto'
    assert spec.musica_de(spec.reels[0]).is_file()
    numero = _spec_com_pasta(tmp_path, pasta, id='M02', musica_inicio=1.5)
    assert numero.reels[0].musica_inicio == 1.5
    assert numero.musica_de(numero.reels[0]).is_file()
