"""CrisperWhisper verbatim transcription: windows, cache, numbers and the audit fallback.

Fast tests never touch the separate venv or the GPU: the worker runs with an injected model
and the main-venv side uses a fake subprocess.
"""
import array
import json
import math
import os
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from video_editor import verbatim
from video_editor.auditoria import fala, resolver, run
from video_editor.models import PrepareConfig
from video_editor.timeline import build_timeline
from video_editor.verbatim import worker


def _palavra(texto, inicio, fim, corte=False, evento=False):
    return dict(w=texto, s=inicio, e=fim, corte=corte, evento=evento)


def _wav(caminho, segundos=1.0, taxa=16000, frequencia=440.0):
    amostras = array.array('h', (int(12000 * math.sin(2 * math.pi * frequencia * i / taxa))
                                 for i in range(int(segundos * taxa))))
    with wave.open(str(caminho), 'wb') as arquivo:
        arquivo.setnchannels(1)
        arquivo.setsampwidth(2)
        arquivo.setframerate(taxa)
        arquivo.writeframes(amostras.tobytes())
    return caminho


# ---- windows ----

def test_juntar_janelas_escolhe_a_copia_mais_longe_da_borda():
    janelas = [
        dict(inicio=0.0, fim=10.0, palavras=[_palavra('começo', 1.0, 1.3),
                                              _palavra('gesto-', 9.6, 9.9, corte=True)]),
        dict(inicio=8.0, fim=20.0, palavras=[_palavra('gesto', 9.6, 9.9),
                                              _palavra('fim', 18.0, 18.3)]),
    ]
    palavras = worker.juntar_janelas(janelas)
    assert [p['w'] for p in palavras] == ['começo', 'gesto', 'fim']
    assert palavras[1]['corte'] is False  # the copy at 1.6 s from its border won


def test_juntar_janelas_escolhe_a_copia_do_outro_lado():
    janelas = [
        dict(inicio=0.0, fim=10.0, palavras=[_palavra('borda', 1.2, 1.5)]),
        dict(inicio=8.0, fim=20.0, palavras=[_palavra('borda', 9.2, 9.5)]),
    ]
    # Same audio time would be needed to be a duplicate; these are far apart, so both stay.
    assert len(worker.juntar_janelas(janelas)) == 2


def test_juntar_janelas_nao_apaga_repeticao_da_mesma_janela():
    janelas = [dict(inicio=0.0, fim=5.0,
                    palavras=[_palavra('eu', 1.0, 1.2), _palavra('eu', 1.2, 1.4)])]
    assert [p['w'] for p in worker.juntar_janelas(janelas)] == ['eu', 'eu']


def test_processar_pedido_com_modelo_injetado(tmp_path):
    audio = _wav(tmp_path / 'tom.wav', segundos=1.0)

    class ModeloFalso:
        def __init__(self):
            self.chamadas = []

        def transcribe(self, caminho, language=None, word_timestamps=False, mode=None):
            self.chamadas.append((caminho, language, word_timestamps))
            return SimpleNamespace(text='gesto- [laughter]', words=[
                SimpleNamespace(word='gesto-', start=0.1, end=0.4),
                SimpleNamespace(word='[laughter]', start=0.5, end=0.7),
            ])

    modelo = ModeloFalso()
    dado = worker.processar_pedido(dict(wav=str(audio), modelo='turbo', idioma='pt',
                                        janelas=[[0.0, 0.8]]),
                                   carregar_modelo=lambda nome: modelo)
    assert len(modelo.chamadas) == 1
    assert modelo.chamadas[0][1:] == ('pt', True)
    assert dado['modelo'] == 'turbo' and dado['idioma'] == 'pt'
    assert dado['palavras'] == [
        dict(w='gesto-', s=0.1, e=0.4, corte=True, evento=False),
        dict(w='[laughter]', s=0.5, e=0.7, corte=False, evento=True),
    ]
    assert dado['texto'] == 'gesto- [laughter]'


# ---- cache of verbatim.json ----

def _job_com_midia(tmp_path, jobs):
    fonte = jobs.source_dir / 'media.mp4'
    fonte.write_bytes(b'conteudo da midia')
    info = jobs.create(fonte, PrepareConfig().model_dump())
    return fonte, info['job_id']


def test_garantir_formato_e_cache(tmp_path, jobs, monkeypatch):
    fonte, job_id = _job_com_midia(tmp_path, jobs)
    chamadas = []

    def falso(caminho, inicio=None, fim=None, modelo='turbo'):
        chamadas.append((str(caminho), modelo))
        return [_palavra('olá', 0.1, 0.4), _palavra('gesto-', 0.5, 0.7, corte=True)]

    monkeypatch.setattr(verbatim, 'transcrever_arquivo', falso)
    monkeypatch.setattr(verbatim, 'disponivel', lambda: True)

    dado = verbatim.garantir(jobs, job_id, modelo='turbo')
    assert set(dado) == {'versao', 'modelo', 'fonte', 'fonte_tamanho', 'fonte_mtime',
                         'palavras', 'texto'}
    assert dado['versao'] == 1 and dado['modelo'] == 'turbo'
    assert dado['fonte'] == str(fonte) and dado['fonte_tamanho'] == fonte.stat().st_size
    assert dado['texto'] == 'olá gesto-'
    assert len(chamadas) == 1

    # Same media and model: reuse without transcribing again.
    assert verbatim.garantir(jobs, job_id) == dado
    assert len(chamadas) == 1

    # Another model invalidates the cache.
    verbatim.garantir(jobs, job_id, modelo='small')
    assert chamadas[-1][1] == 'small' and len(chamadas) == 2

    # Touching the media invalidates it too.
    antes = fonte.stat()
    os.utime(fonte, (antes.st_atime + 10, antes.st_mtime + 10))
    verbatim.garantir(jobs, job_id, modelo='small')
    assert len(chamadas) == 3

    # --refazer ignores the cache.
    verbatim.garantir(jobs, job_id, modelo='small', refazer=True)
    assert len(chamadas) == 4

    assert (jobs.directory(job_id) / 'editorial' / 'verbatim.json').exists()


def test_venv_ausente_levanta_verbatim_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setattr(verbatim, '_python', lambda: tmp_path / 'nao-existe' / 'python.exe')
    verbatim._CACHE.clear()
    assert verbatim.disponivel() is False
    with pytest.raises(verbatim.VerbatimIndisponivel):
        verbatim.transcrever_arquivo(tmp_path / 'audio.wav')


def test_transcrever_arquivo_ajusta_o_relogio_do_trecho(tmp_path, monkeypatch):
    python = tmp_path / 'python.exe'
    python.write_bytes(b'x')
    audio = tmp_path / 'audio.wav'
    audio.write_bytes(b'x')
    monkeypatch.setattr(verbatim, '_python', lambda: python)
    monkeypatch.setattr(verbatim, '_extrair_wav', lambda *a, **k: None)

    def falso_run(comando, **kwargs):
        pedido = json.loads(Path(comando[2]).read_text(encoding='utf-8'))
        assert pedido == dict(wav=pedido['wav'], modelo='turbo', idioma='pt', modo='verbatim')
        Path(comando[3]).write_text(json.dumps({'palavras': [
            _palavra('oi', 1.0, 1.2)]}), encoding='utf-8')
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    monkeypatch.setattr(verbatim.subprocess, 'run', falso_run)
    palavras = verbatim.transcrever_arquivo(audio, inicio=10.0)
    assert palavras[0]['s'] == pytest.approx(11.0) and palavras[0]['e'] == pytest.approx(11.2)


# ---- numbers in speech ----

@pytest.mark.parametrize('texto,esperado', [
    ('trinta e dois por cento', '32%'),
    ('dois mil', '2000'),
    ('um vírgula cinco', '1,5'),
    ('um vírgula zero cinco', '1,05'),
    ('noventa e nove', '99'),
    ('cem', '100'),
    ('cento e vinte e três', '123'),
    ('mil', '1000'),
    ('dois milhões', '2000000'),
    ('um milhão e duzentos mil', '1200000'),
    ('zero', '0'),
    ('quarenta e cinco por cento dos brasileiros', '45% dos brasileiros'),
    ('um por cento', '1%'),
    ('dezesseis', '16'),
    ('duzentos e cinquenta', '250'),
    ('dois mil e vinte', '2020'),
    ('vinte e um mil', '21000'),
    ('novecentos e noventa e nove', '999'),
    ('o cara falou um negócio', 'o cara falou um negócio'),
    ('82%', '82%'),
])
def test_normalizar_numeros(texto, esperado):
    assert verbatim.normalizar_numeros(texto) == esperado


# ---- cut words and whole-video voice ----

def _palavras(texto, inicio=0.0, passo=0.3):
    return [dict(w=w, s=round(inicio + i * passo, 3), e=round(inicio + i * passo + passo * 0.8, 3),
                 corte=w.endswith('-'), evento=False)
            for i, w in enumerate(texto.split())]


def test_tropecos_marca_palavra_cortada_com_contexto():
    ws = _palavras('eu vou gesto- de novo')
    tipos = {(x['tipo'], x['texto']) for x in fala.tropecos(ws)}
    assert ('palavra cortada', 'gesto-') in tipos
    achado = next(x for x in fala.tropecos(ws) if x['tipo'] == 'palavra cortada')
    assert 'gesto-' in achado['contexto'] and 'novo' in achado['contexto']


def test_fragmentos_palavra_cortada_no_fim():
    segmentos = [dict(texto='Eu ia falar gesto-', s=1.0, e=2.0, corte=True),
                 dict(texto='Outra frase completa.', s=3.0, e=4.0)]
    achado, = fala.fragmentos(segmentos)
    assert achado['motivo'] == 'palavra cortada no fim (recomeço de frase)'


def test_frases_repetidas_atravessam_palavras_cortadas():
    ws = _palavras('perguntou para dois mil gesto- de tem outro lado a Robert Ralph '
                   'perguntou para dois mil gestores')
    achados = fala.frases_repetidas(ws)
    assert any(a['texto'] == 'perguntou para dois mil' for a in achados)


def test_voz_sem_palavra_inteiro_ordena_e_limita():
    voz = np.zeros(1000, bool)  # 10 s, 10 ms por quadro
    voz[100:180] = True  # 0,8 s sem palavra
    voz[300:340] = True  # 0,4 s: abaixo do mínimo
    voz[350:390] = True  # coberto por uma palavra
    voz[700:790] = True  # 0,9 s sem palavra
    out = fala.voz_sem_palavra_inteiro(voz, [dict(w='x', s=3.5, e=3.9)])
    assert [(x['t'], x['dur']) for x in out] == [(7.0, 0.9), (1.0, 0.8)]


# ---- audit fallback ----

def _job(tmp_path, job_id='abc', fonte=60.0, corte=(10.0, 20.0), revisao=7):
    jd = tmp_path / 'jobs' / job_id
    (jd / 'exports' / 'e1').mkdir(parents=True)
    (jd / 'job.json').write_text(json.dumps(dict(
        name='x', source=dict(path=str(tmp_path / 'raw.mp4')),
        media=dict(duration=fonte, fps=30))), encoding='utf-8')
    cuts = [dict(start=corte[0], end=corte[1])]
    (jd / 'edit.json').write_text(json.dumps(dict(revision=revisao, cuts=cuts)), encoding='utf-8')
    timeline = build_timeline(fonte, cuts)
    (jd / 'exports' / 'e1' / 'export.json').write_text(
        json.dumps(dict(state='complete', completed_at='2026-12-01')), encoding='utf-8')
    (jd / 'exports' / 'e1' / 'snapshot.json').write_text(
        json.dumps(dict(revision=revisao, timeline=timeline)), encoding='utf-8')
    return jd


def test_auditoria_cai_para_whisper_sem_crisper(tmp_path, monkeypatch):
    _job(tmp_path)
    final = tmp_path / 'v2' / 'teste-final.mp4'
    final.parent.mkdir()
    final.write_bytes(b'x')
    monkeypatch.setattr(resolver, 'mapa_privado', lambda repo=None: {'teste': 'abc'})
    monkeypatch.setattr(resolver, 'duracao', lambda video: 50.0)
    monkeypatch.setattr(run, 'info_video', lambda video: dict(width=320, height=180, fps=30,
                                                              duration=50.0))
    monkeypatch.setattr(run.em, 'audio_mono', lambda caminho, **k: np.zeros(16000 * 50, np.float32))
    monkeypatch.setattr(run.em, 'mascara_voz', lambda db: np.zeros(len(db), bool))
    monkeypatch.setattr(verbatim, 'disponivel', lambda: False)
    chamadas = {'whisper': 0}

    def transcrever_whisper(au, **kwargs):
        chamadas['whisper'] += 1
        return dict(modelo=fala.MODELO, palavras=_palavras('eu eu acho que'),
                    segmentos=[dict(texto='eu eu acho que', s=0.0, e=1.0)])

    monkeypatch.setattr(fala, 'transcrever', transcrever_whisper)

    def crisper_nao_deveria(*a, **k):
        raise AssertionError('não deveria chamar o Crisper sem disponibilidade')

    monkeypatch.setattr(fala, 'transcrever_crisper', crisper_nao_deveria)
    destino = run.auditar('teste', out=tmp_path / 'rel', jobs_dir=tmp_path / 'jobs',
                          finais=tmp_path / 'v2', pular={'frames', 'visual', 'emendas', 'ocr',
                                                         'removida'}, log=lambda *a: None)
    md = destino.read_text(encoding='utf-8')
    assert chamadas['whisper'] == 1
    assert 'Whisper' in md and 'eu eu' in md
    assert 'Voz sem palavra (vídeo inteiro)' in md


def test_auditoria_usa_crisper_quando_disponivel(tmp_path, monkeypatch):
    _job(tmp_path)
    final = tmp_path / 'v2' / 'teste-final.mp4'
    final.parent.mkdir()
    final.write_bytes(b'x')
    monkeypatch.setattr(resolver, 'mapa_privado', lambda repo=None: {'teste': 'abc'})
    monkeypatch.setattr(resolver, 'duracao', lambda video: 50.0)
    monkeypatch.setattr(run, 'info_video', lambda video: dict(width=320, height=180, fps=30,
                                                              duration=50.0))
    monkeypatch.setattr(run.em, 'audio_mono', lambda caminho, **k: np.zeros(16000 * 50, np.float32))
    monkeypatch.setattr(run.em, 'mascara_voz', lambda db: np.zeros(len(db), bool))
    monkeypatch.setattr(verbatim, 'disponivel', lambda: True)
    chamadas = {'crisper': 0, 'whisper': 0}

    def transcrever_crisper(video, modelo='turbo'):
        chamadas['crisper'] += 1
        return dict(modelo=f'crisper-{modelo}', palavras=_palavras('gesto- de novo'),
                    segmentos=[dict(texto='gesto- de novo', s=0.0, e=1.0, corte=True)])

    def transcrever_whisper(*a, **k):
        chamadas['whisper'] += 1
        raise AssertionError('não deveria usar o Whisper com o Crisper disponível')

    monkeypatch.setattr(fala, 'transcrever_crisper', transcrever_crisper)
    monkeypatch.setattr(fala, 'transcrever', transcrever_whisper)
    destino = run.auditar('teste', out=tmp_path / 'rel', jobs_dir=tmp_path / 'jobs',
                          finais=tmp_path / 'v2', pular={'frames', 'visual', 'emendas', 'ocr',
                                                         'removida'}, log=lambda *a: None)
    md = destino.read_text(encoding='utf-8')
    assert chamadas == {'crisper': 1, 'whisper': 0}
    assert 'CrisperWhisper' in md and 'palavra cortada' in md and 'gesto-' in md


# ---- slow: the real separate venv ----

@pytest.mark.slow
@pytest.mark.skipif(not verbatim._python().exists(), reason='venv do CrisperWhisper ausente')
def test_worker_real_devolve_lista(tmp_path):
    audio = _wav(tmp_path / 'tom.wav', segundos=5.0)
    palavras = verbatim.transcrever_arquivo(audio, modelo='turbo')
    assert isinstance(palavras, list)


def test_um_worker_por_vez(tmp_path):
    import threading
    import time as _time
    from video_editor import verbatim
    trava = tmp_path / 'trava.lock'
    dentro, maximo, lock = [0], [0], threading.Lock()

    def tarefa():
        with verbatim._um_por_vez(trava, espera=0.01):
            with lock:
                dentro[0] += 1
                maximo[0] = max(maximo[0], dentro[0])
            _time.sleep(0.05)
            with lock:
                dentro[0] -= 1

    threads = [threading.Thread(target=tarefa) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert maximo[0] == 1
