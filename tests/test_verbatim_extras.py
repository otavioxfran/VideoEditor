"""Testes rápidos das transcrições extras: Crisper intended, Cohere e orquestração.

Sem GPU, rede ou jobs reais: os workers usam modelos falsos injetados via `carregar_modelo`
e a orquestração usa a mídia sintética do fixture isolado.
"""
import array
import json
import math
import os
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from video_editor import verbatim
from video_editor.models import PrepareConfig
from video_editor.verbatim import worker, worker_cohere


def _wav(caminho, segundos=1.0, taxa=16000, frequencia=440.0):
    amostras = array.array('h', (int(12000 * math.sin(2 * math.pi * frequencia * i / taxa))
                                 for i in range(int(segundos * taxa))))
    with wave.open(str(caminho), 'wb') as arquivo:
        arquivo.setnchannels(1)
        arquivo.setsampwidth(2)
        arquivo.setframerate(taxa)
        arquivo.writeframes(amostras.tobytes())
    return caminho


def _palavra(texto, inicio, fim, corte=False, evento=False):
    return dict(w=texto, s=inicio, e=fim, corte=corte, evento=evento)


# ---- worker do Crisper: modo ----

def test_worker_crisper_passa_modo_ao_transcribe_e_devolve_modo(tmp_path):
    audio = _wav(tmp_path / 'tom.wav', segundos=1.0)

    class ModeloFalso:
        def __init__(self):
            self.modos = []

        def transcribe(self, caminho, language=None, word_timestamps=False, mode=None):
            self.modos.append(mode)
            return SimpleNamespace(text='oi', words=[
                SimpleNamespace(word='oi', start=0.1, end=0.3),
            ])

    modelo = ModeloFalso()
    dado = worker.processar_pedido(
        dict(wav=str(audio), modelo='turbo', idioma='pt', modo='intended', janelas=[[0.0, 0.8]]),
        carregar_modelo=lambda nome: modelo)
    assert modelo.modos == ['intended']
    assert dado['modo'] == 'intended'
    assert dado['palavras'] == [_palavra('oi', 0.1, 0.3)]

    padrao = worker.processar_pedido(
        dict(wav=str(audio), modelo='turbo', idioma='pt', janelas=[[0.0, 0.8]]),
        carregar_modelo=lambda nome: modelo)
    assert modelo.modos[-1] == 'verbatim'
    assert padrao['modo'] == 'verbatim'


# ---- worker do Cohere ----

class _EntradaFalsa(dict):
    def to(self, device=None, dtype=None):
        self['dispositivo'] = (device, dtype)
        return self


class _ProcessadorFalso:
    def __init__(self, chunks):
        self.chunks = chunks
        self.pedidos = []
        self.alinhamentos = []

    def apply_transcription_request(self, amostras, language=None, transcript_mode=None):
        self.pedidos.append(dict(amostras=amostras, language=language,
                                 transcript_mode=transcript_mode))
        return _EntradaFalsa(attention_mask='mascara', audio_chunk_index=0)

    def decode(self, sequencias, skip_special_tokens=True):
        return 'Frase pronta'

    def align_word_timestamps(self, txt, logits, mascara, language=None, audio_chunk_index=None):
        self.alinhamentos.append(dict(txt=txt, mascara=mascara, language=language,
                                      audio_chunk_index=audio_chunk_index))
        return [dict(chunks=self.chunks)]


class _ModeloCohereFalso:
    device = 'cuda'
    dtype = 'float16'

    def __init__(self):
        self.chamadas = []

    def generate(self, **kwargs):
        self.chamadas.append(kwargs)
        return SimpleNamespace(sequences='sequencias', alignment_logits='logits')


def test_worker_cohere_converte_chunks_com_deslocamento_da_janela(tmp_path):
    audio = _wav(tmp_path / 'tom.wav', segundos=2.0)
    proc = _ProcessadorFalso([
        dict(text='Frase', timestamp=(0.10, 0.35)),
        dict(text='gesto-', timestamp=(0.5, 0.7)),
        dict(text='[laughter]', timestamp=(0.8, 1.0)),
    ])
    modelo = _ModeloCohereFalso()
    visto = []
    dado = worker_cohere.processar_pedido(
        dict(wav=str(audio), idioma='pt', janelas=[[1.0, 1.5]]),
        carregar_modelo=lambda nome: (visto.append(nome) or (proc, modelo)))
    assert visto == [worker_cohere.MODELO_ID]
    assert dado['modelo'] == 'cohere-transcribe-2.0'
    assert dado['idioma'] == 'pt' and dado['wav'] == str(audio)
    assert dado['palavras'] == [
        _palavra('Frase', 1.1, 1.35),
        _palavra('gesto-', 1.5, 1.7, corte=True),
        _palavra('[laughter]', 1.8, 2.0, evento=True),
    ]
    assert dado['texto'] == 'Frase gesto- [laughter]'
    assert proc.pedidos[0]['language'] == 'pt'
    assert proc.pedidos[0]['transcript_mode'] == 'verbatim'
    assert len(proc.pedidos[0]['amostras']) == 8000  # 0,5 s a 16 kHz
    assert proc.alinhamentos[0]['language'] == 'pt'
    assert modelo.chamadas[0]['return_alignment_logits'] is True


# ---- orquestração e cache ----

def _job_com_midia(jobs):
    fonte = jobs.source_dir / 'media.mp4'
    fonte.write_bytes(b'conteudo da midia')
    info = jobs.create(fonte, PrepareConfig().model_dump())
    return fonte, info['job_id']


def test_garantir_extras_gera_os_dois_e_reaproveita_cache(jobs, monkeypatch):
    fonte, job_id = _job_com_midia(jobs)
    chamadas = []

    def falso_transcrever(caminho, inicio=None, fim=None, modelo='turbo', modo='verbatim',
                          motor='crisper'):
        chamadas.append(dict(caminho=str(caminho), modelo=modelo, modo=modo, motor=motor))
        if motor == 'cohere':
            return [_palavra('Frase', 0.1, 0.3)]
        return [_palavra('praze-', 0.1, 0.3, corte=True)]

    monkeypatch.setattr(verbatim, 'transcrever_arquivo', falso_transcrever)
    resultado = verbatim.garantir_extras(jobs, job_id, log=lambda *_: None)
    assert resultado == {'pretendido': 'ok', 'cohere': 'ok'}
    assert chamadas == [
        dict(caminho=str(fonte), modelo='turbo', modo='intended', motor='crisper'),
        dict(caminho=str(fonte), modelo='cohere-transcribe-2.0', modo='verbatim', motor='cohere'),
    ]

    pretendido = jobs.read(job_id, verbatim.PRETENDIDO)
    assert set(pretendido) == {'versao', 'modelo', 'modo', 'fonte', 'fonte_tamanho',
                               'fonte_mtime', 'palavras', 'texto'}
    assert pretendido['versao'] == 1 and pretendido['modelo'] == 'turbo'
    assert pretendido['modo'] == 'intended'
    assert pretendido['fonte'] == str(fonte)
    assert pretendido['palavras'] == [_palavra('praze-', 0.1, 0.3, corte=True)]
    assert pretendido['texto'] == 'praze-'

    cohere = jobs.read(job_id, verbatim.SEGUNDA_OPINIAO)
    assert set(cohere) == {'versao', 'modelo', 'fonte', 'fonte_tamanho', 'fonte_mtime',
                           'palavras', 'texto'}
    assert cohere['modelo'] == 'cohere-transcribe-2.0'
    assert cohere['texto'] == 'Frase'

    # Same source, model and mode: both files come from cache.
    assert verbatim.garantir_extras(jobs, job_id, log=lambda *_: None) == {
        'pretendido': 'cache', 'cohere': 'cache'}
    assert len(chamadas) == 2

    # Touching the source invalidates the cache.
    antes = fonte.stat()
    os.utime(fonte, (antes.st_atime + 10, antes.st_mtime + 10))
    assert verbatim.garantir_extras(jobs, job_id, log=lambda *_: None) == {
        'pretendido': 'ok', 'cohere': 'ok'}
    assert len(chamadas) == 4

    # --refazer ignores the cache.
    assert verbatim.garantir_extras(jobs, job_id, refazer=True, log=lambda *_: None) == {
        'pretendido': 'ok', 'cohere': 'ok'}
    assert len(chamadas) == 6

    # A cached file with the wrong mode is not reused.
    dado = jobs.read(job_id, verbatim.PRETENDIDO)
    dado['modo'] = 'verbatim'
    jobs.write(job_id, verbatim.PRETENDIDO, dado)
    assert verbatim.garantir_extras(jobs, job_id, log=lambda *_: None)['pretendido'] == 'ok'
    assert len(chamadas) == 7


def test_garantir_extras_uma_falha_nao_derruba_a_outra(jobs, monkeypatch):
    _fonte, job_id = _job_com_midia(jobs)
    mensagens = []

    def falha_no_pretendido(caminho, inicio=None, fim=None, modelo='turbo', modo='verbatim',
                            motor='crisper'):
        if modo == 'intended':
            raise verbatim.VerbatimIndisponivel('Crisper quebrou')
        return [_palavra('Frase', 0.1, 0.3)]

    monkeypatch.setattr(verbatim, 'transcrever_arquivo', falha_no_pretendido)
    resultado = verbatim.garantir_extras(jobs, job_id, log=mensagens.append)
    assert resultado['pretendido'].startswith('erro:')
    assert 'Crisper quebrou' in resultado['pretendido']
    assert resultado['cohere'] == 'ok'
    assert jobs.path(job_id, verbatim.SEGUNDA_OPINIAO).is_file()
    assert not jobs.path(job_id, verbatim.PRETENDIDO).exists()
    assert any('Crisper quebrou' in m for m in mensagens)


def test_garantir_extras_falha_do_cohere_nao_impede_pretendido(jobs, monkeypatch):
    _fonte, job_id = _job_com_midia(jobs)

    def falha_no_cohere(caminho, inicio=None, fim=None, modelo='turbo', modo='verbatim',
                        motor='crisper'):
        if motor == 'cohere':
            raise RuntimeError('sem VRAM')
        return [_palavra('oi', 0.1, 0.3)]

    monkeypatch.setattr(verbatim, 'transcrever_arquivo', falha_no_cohere)
    resultado = verbatim.garantir_extras(jobs, job_id, log=lambda *_: None)
    assert resultado['pretendido'] == 'ok'
    assert resultado['cohere'] == 'erro: sem VRAM'
    assert jobs.path(job_id, verbatim.PRETENDIDO).is_file()
    assert not jobs.path(job_id, verbatim.SEGUNDA_OPINIAO).exists()


def test_transcrever_arquivo_motor_cohere_usa_worker_cohere(tmp_path, monkeypatch):
    python = tmp_path / 'python.exe'
    python.write_bytes(b'x')
    audio = tmp_path / 'audio.wav'
    audio.write_bytes(b'x')
    monkeypatch.setattr(verbatim, '_python', lambda: python)
    monkeypatch.setattr(verbatim, '_extrair_wav', lambda *a, **k: None)
    monkeypatch.setattr(verbatim, '_um_por_vez', lambda *a, **k: __import__('contextlib').nullcontext())
    comandos = []

    def falso_run(comando, **kwargs):
        comandos.append(comando)
        pedido = json.loads(Path(comando[2]).read_text(encoding='utf-8'))
        assert Path(comando[1]) == verbatim.WORKER_COHERE
        assert pedido == dict(wav=pedido['wav'], idioma='pt')
        Path(comando[3]).write_text(json.dumps({'palavras': [
            _palavra('oi', 1.0, 1.2)]}), encoding='utf-8')
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    monkeypatch.setattr(verbatim.subprocess, 'run', falso_run)
    palavras = verbatim.transcrever_arquivo(audio, inicio=5.0, motor='cohere')
    assert palavras[0]['s'] == pytest.approx(6.0) and palavras[0]['e'] == pytest.approx(6.2)
    assert len(comandos) == 1

    with pytest.raises(ValueError, match='Motor'):
        verbatim.transcrever_arquivo(audio, motor='desconhecido')


# ---- CLI da montagem ----

def test_preparar_sem_extras_nao_chama_transcricoes_extras(jobs, ready, monkeypatch):
    from video_editor.montagem import __main__ as cli

    jid = ready()['job_id']
    jobs.write(jid, 'editorial/verbatim.json', dict(palavras=[
        _palavra('Olá', 0.0, 0.3), _palavra('mundo.', 0.3, 0.6),
    ]))
    jobs.path(jid, 'transcript.json').unlink()

    def nao_deveria(*a, **k):
        raise AssertionError('não deveria gerar extras com --sem-extras')

    monkeypatch.setattr(verbatim, 'garantir_extras', nao_deveria)
    monkeypatch.setattr(cli, '_jobs', lambda args: jobs)
    assert cli.main(['preparar', jid, '--sem-extras']) == 0


def test_preparar_e_extras_chamam_garantir_extras(jobs, ready, monkeypatch, capsys):
    from video_editor.montagem import __main__ as cli

    jid = ready()['job_id']
    jobs.write(jid, 'editorial/verbatim.json', dict(palavras=[
        _palavra('Olá', 0.0, 0.3), _palavra('mundo.', 0.3, 0.6),
    ]))
    jobs.path(jid, 'transcript.json').unlink()
    chamadas = []

    def falso_garantir(jobs_arg, job_id, refazer=False, log=print):
        chamadas.append((jobs_arg, job_id, refazer))
        return {'pretendido': 'cache', 'cohere': 'cache'}

    monkeypatch.setattr(verbatim, 'garantir_extras', falso_garantir)
    monkeypatch.setattr(cli, '_jobs', lambda args: jobs)
    assert cli.main(['preparar', jid]) == 0
    assert chamadas[-1] == (jobs, jid, False)
    assert cli.main(['extras', jid, '--refazer']) == 0
    assert chamadas[-1] == (jobs, jid, True)
    saida = capsys.readouterr().out
    assert 'pretendido=cache' in saida and 'cohere=cache' in saida
