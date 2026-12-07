"""Testes rápidos de `cli.py tropecos`: sem Whisper, sem jobs/ e sem rede."""
import wave
from pathlib import Path

import numpy as np
import pytest

from video_editor import editing
from video_editor.timeline import build_timeline
from video_editor.tropecos import aplicacao, cli, deteccao, verificacao
from video_editor.tropecos.audio import HOP, SR


def palavra(w, s, e):
    return dict(w=w, s=s, e=e)


def referencia(*palavras):
    return [(deteccao.norm(p['w']), p['s'], p['e']) for p in palavras]


def mascara(total, intervalos=()):
    voz = np.zeros(int(total / HOP), bool)
    for a, b in intervalos:
        voz[int(a / HOP):int(b / HOP)] = True
    return voz


def keep(total):
    return [dict(source_start=0.0, source_end=float(total))]


def candidatos(literal, ref, voz=None, protected=(), total=10.0):
    return deteccao.detectar(literal, ref, keep(total), voz if voz is not None else mascara(total),
                             protected)


def test_detecta_repeticao_de_palavra():
    got = candidatos([palavra('eu', 1.0, 1.2), palavra('eu', 1.25, 1.45),
                      palavra('acho', 1.5, 1.8)],
                     referencia(palavra('eu', 1.0, 1.2), palavra('acho', 1.5, 1.8)))
    assert [c['tipo'] for c in got] == ['repetição']
    assert got[0]['cortes'] == [(1.0, 1.25)]
    assert got[0]['texto'] == 'eu eu'


def test_detecta_repeticao_de_par():
    literal = [palavra('a', 1.0, 1.1), palavra('gente', 1.1, 1.4),
               palavra('a', 1.5, 1.6), palavra('gente', 1.6, 1.9),
               palavra('foi', 2.0, 2.2)]
    got = candidatos(literal, referencia(palavra('a', 1.0, 1.1), palavra('gente', 1.1, 1.4),
                                         palavra('foi', 2.0, 2.2)))
    assert [(c['tipo'], c['cortes']) for c in got] == [('repetição', [(1.0, 1.5)])]


def test_detecta_inicio_cortado():
    got = candidatos([palavra('tra', 1.0, 1.2), palavra('trabalho', 1.25, 1.7)],
                     referencia(palavra('trabalho', 1.25, 1.7)))
    assert [c['tipo'] for c in got] == ['começo cortado']
    assert got[0]['cortes'] == [(1.0, 1.25)]


def test_detecta_muleta():
    got = candidatos([palavra('hã', 1.0, 1.3), palavra('agora', 1.4, 1.8)],
                     referencia(palavra('agora', 1.4, 1.8)))
    assert [c['tipo'] for c in got] == ['muleta']
    assert got[0]['cortes'] == [(1.0, 1.3)]


def test_detecta_voz_sem_palavra():
    got = candidatos([palavra('bom', 0.5, 0.8), palavra('dia', 1.0, 1.3)],
                     referencia(palavra('bom', 0.5, 0.8), palavra('dia', 1.0, 1.3)),
                     voz=mascara(10, [(0.5, 0.8), (1.0, 1.3), (2.0, 2.4)]))
    assert [c['tipo'] for c in got] == ['voz sem palavra']
    assert got[0]['cortes'] == [(2.0, 2.4)]


def test_detecta_palavra_esticada():
    got = candidatos([palavra('lei', 1.0, 2.2)],
                     referencia(palavra('lei', 1.0, 2.2)),
                     voz=mascara(10, [(1.0, 1.2), (2.0, 2.2)]))
    assert [c['tipo'] for c in got] == ['palavra esticada']
    assert got[0]['cortes'] == [(1.0, 2.0), (1.2, 2.2)]


def test_detecta_palavra_segurada_curta():
    got = candidatos([palavra('a', 1.0, 1.9), palavra('lei', 2.0, 2.3)],
                     referencia(palavra('a', 1.0, 1.9), palavra('lei', 2.0, 2.3)))
    assert [c['tipo'] for c in got] == ['palavra segurada']
    assert got[0]['cortes'] == [(1.18, 1.8)]


def test_palavra_longa_nao_e_segurada():
    got = candidatos([palavra('palavra', 1.0, 1.9), palavra('seguinte', 2.0, 2.3)],
                     referencia(palavra('palavra', 1.0, 1.9), palavra('seguinte', 2.0, 2.3)))
    assert not [c for c in got if c['tipo'] == 'palavra segurada']


def test_palavra_segurada_com_digito_e_ignorada():
    got = candidatos([palavra('31', 1.0, 1.9), palavra('reais', 2.0, 2.3)],
                     referencia(palavra('31', 1.0, 1.9), palavra('reais', 2.0, 2.3)))
    assert not got


def test_voz_entre_palavras_com_porcento_e_ignorada():
    literal = [palavra('a', 1.0, 1.2), palavra('%', 1.6, 1.7), palavra('b', 2.0, 2.2)]
    got = candidatos(literal, referencia(palavra('a', 1.0, 1.2), palavra('b', 2.0, 2.2)),
                     voz=mascara(10, [(1.3, 1.9)]))
    assert not [c for c in got if c['tipo'] == 'voz entre palavras']


def test_voz_entre_palavras_pula_digito():
    literal = [palavra('a', 1.0, 1.2), palavra('3', 1.6, 1.7), palavra('b', 2.0, 2.2)]
    got = candidatos(literal, referencia(palavra('a', 1.0, 1.2), palavra('b', 2.0, 2.2)),
                     voz=mascara(10, [(1.3, 1.9)]))
    assert not [c for c in got if c['tipo'] == 'voz entre palavras']


def test_protegido_nao_recebe_corte():
    got = candidatos([palavra('eu', 1.0, 1.2), palavra('eu', 1.25, 1.45),
                      palavra('acho', 1.5, 1.8)],
                     referencia(palavra('eu', 1.0, 1.2), palavra('acho', 1.5, 1.8)),
                     protected=[dict(start=0.95, end=1.5)])
    assert not got


def test_protegido_dentro_de_palavra_esticada_nao_recebe_corte():
    got = candidatos([palavra('lei', 1.0, 2.2)], referencia(palavra('lei', 1.0, 2.2)),
                     voz=mascara(10, [(1.0, 1.2), (2.0, 2.2)]),
                     protected=[dict(start=1.1, end=1.3)])
    assert not got


def test_voz_sem_palavra_nao_corta_numero_nem_porcento_da_referencia():
    got = deteccao.detectar(
        [palavra('bom', 0.5, 0.8), palavra('dia', 1.0, 1.3)],
        referencia(palavra('bom', 0.5, 0.8), palavra('dia', 1.0, 1.3)),
        keep(10), mascara(10, [(2.0, 2.4)]),
        conteudo=[dict(start=2.1, end=2.3)])
    assert not got


class TranscritorFalso:
    """Devolve o literal para o arquivo e uma fila de respostas para as janelas."""

    def __init__(self, literal=None, respostas=()):
        self.literal = list(literal or [])
        self.respostas = list(respostas)
        self.chamadas = []

    def transcrever(self, fonte, prompt=None, vad=False):
        self.chamadas.append(dict(fonte=fonte, prompt=prompt, vad=vad))
        if vad or isinstance(fonte, (str, Path)):
            return list(self.literal)
        resposta = self.respostas.pop(0)
        return [item if isinstance(item, dict)
                else dict(w=item, s=i * 0.2, e=i * 0.2 + 0.15)
                for i, item in enumerate(resposta)]

    def fechar(self):
        pass


def candidato_repeticao():
    return dict(tipo='repetição', texto='eu eu', ini=1.0, fim=1.2,
                deteccao=(1.0, 1.3), cortes=[(1.0, 1.2)], contexto='eu eu acho')


def verificar_com(respostas, referencia_=None, protected=(), conteudo=()):
    timeline = build_timeline(10.0, [])
    amostras = np.zeros(10 * SR, np.float32)
    db = np.zeros(int(10 / HOP))
    extras = [dict(w='eu', norm='eu', s=1.0, e=1.2)]
    falso = TranscritorFalso(respostas=respostas)
    return verificacao.verificar(candidato_repeticao(),
                                 referencia_ or referencia(palavra('eu', 1.0, 1.2),
                                                           palavra('acho', 1.4, 1.6)),
                                 amostras, timeline, db, extras, falso, protected, conteudo)


def test_verificacao_rejeita_corte_que_perde_palavra():
    resultado = verificar_com([['eu', 'eu', 'acho'], ['acho']])
    assert resultado['aceito'] is False
    assert 'eu' in resultado['perdeu']
    assert 'perderia palavra' in resultado['motivo']


def test_verificacao_aceita_corte_sem_perder_palavra():
    resultado = verificar_com([['eu', 'eu', 'acho'], ['eu', 'acho']])
    assert resultado['aceito'] is True
    assert resultado['perdeu'] == []
    assert resultado['evidencia'] == ['eu']


def test_verificacao_respeita_protegido():
    resultado = verificar_com([['eu', 'eu', 'acho'], ['eu', 'acho']],
                              protected=[dict(start=0.9, end=1.3)])
    assert resultado['aceito'] is False
    assert 'protegido' in resultado['motivo']


def test_verificacao_respeita_numero_ou_porcentagem():
    resultado = verificar_com([['eu', 'eu', 'acho'], ['eu', 'acho']],
                              conteudo=[dict(start=0.9, end=1.3)])
    assert resultado['aceito'] is False
    assert 'número ou porcentagem' in resultado['motivo']


def escrever_wav(caminho, total, intervalos_voz=()):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    amostras = np.zeros(int(total * SR), dtype='<i2')
    for a, b in intervalos_voz:
        amostras[int(a * SR):int(b * SR)] = 12000
    with wave.open(str(caminho), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SR)
        wav.writeframes(amostras.tobytes())
    return amostras


def test_plano_grava_arquivo_e_aceita_corte_verificado(jobs, ready):
    jid = ready(duration=6, segments=[
        dict(start=1, end=1.8, text='eu acho',
             words=[dict(word='eu', start=1.0, end=1.2), dict(word='acho', start=1.5, end=1.8)]),
    ])['job_id']
    escrever_wav(jobs.path(jid, 'audio/extracted_16k.wav'), 6)
    falso = TranscritorFalso(
        literal=[palavra('eu', 1.0, 1.2), palavra('eu', 1.25, 1.45),
                 palavra('acho', 1.5, 1.8)],
        respostas=[['eu', 'eu', 'acho'], ['eu', 'acho']])
    plano = cli.planejar(jobs, jid, falso, log=lambda *_: None)
    assert plano['revisao'] == 0
    assert plano['resumo']['propostos'] == 1
    assert plano['resumo']['aceitos'] == 1
    assert plano['resumo']['segundos'] > 0
    assert plano['propostos'][0]['tipo'] == 'repetição'
    assert plano['propostos'][0]['aceito'] is True
    assert plano['propostos'][0]['ouvido_antes'] == 'eu eu acho'
    assert jobs.path(jid, 'editorial/tropecos.json').is_file()
    assert jobs.read(jid, 'editorial/tropecos.json')['propostos'][0]['texto'] == 'eu eu'


def test_recusa_revisao_diferente(jobs, ready):
    jid = ready()['job_id']
    with pytest.raises(cli.TropecosErro, match='revisão'):
        cli.executar(jid, revisao=7, jobs=jobs, log=lambda *_: None)
    assert not jobs.path(jid, 'editorial/tropecos.json').exists()


def test_recusa_plano_de_revisao_antiga(jobs, ready):
    jid = ready()['job_id']
    jobs.write(jid, 'editorial/tropecos.json', dict(revisao=0, propostos=[], resumo=dict(
        propostos=0, aceitos=0, segundos=0, protegidos=0)))
    editing.mutate(jobs, jid, dict(expected_revision=0, action='marker', source_time=5, label='x'))
    with pytest.raises(cli.TropecosErro, match='Rode|rode'):
        cli.executar(jid, aplicar=True, jobs=jobs, log=lambda *_: None)


def test_emenda_apertada_devolve_um_decimo(jobs, ready):
    jid = ready(duration=20)['job_id']
    voz = np.ones(int(20 / HOP), bool)
    for t in (3.0, 4.0):
        voz[int(t / HOP) - 2:int(t / HOP) + 2] = False
    resultado = aplicacao.aplicar(
        jobs, jid, [dict(inicio=3.0, fim=4.0, tipo='repetição', texto='eu eu')],
        voz=voz, log=lambda *_: None)
    assert resultado['aplicados'] == 1
    assert resultado['respirados'] == 1
    assert resultado['revisao_antes'] == 0
    assert resultado['revisao_depois'] == 2
    assert jobs.read(jid, 'edit.json')['cuts'] == [dict(start=3.0, end=3.9, origin='human',
                                                        suggestion_id=None)]


def test_aplicacao_nao_corta_protegido(jobs, ready):
    jid = ready()['job_id']
    editing.mutate(jobs, jid, dict(expected_revision=0, action='protect', start=3, end=4))
    antes = jobs.read(jid, 'edit.json')
    resultado = aplicacao.aplicar(
        jobs, jid, [dict(inicio=3.0, fim=4.0, tipo='repetição', texto='eu eu')],
        voz=np.ones(int(20 / HOP), bool), log=lambda *_: None)
    assert resultado['aplicados'] == 0
    assert jobs.read(jid, 'edit.json') == antes
