"""Testes rápidos de takes repetidos, recomeços, reformulações e fonte literal."""
import sys
import types
import wave
from pathlib import Path

import numpy as np
import pytest

from video_editor.tropecos import cli, deteccao, fonte_literal, recomecos, verificacao
from video_editor.tropecos.audio import HOP, SR


def lista(*itens, passo=0.30):
    """Palavras sintéticas; um item `(palavra, pausa_antes)` abre uma pausa maior."""
    saida, t = [], 0.0
    for item in itens:
        w, pausa = item if isinstance(item, tuple) else (item, 0.0)
        t += pausa
        saida.append(dict(w=w, s=round(t, 3), e=round(t + 0.22, 3),
                          corte=str(w).rstrip().endswith('-')))
        t += passo
    return saida


def mascara(total, intervalos=()):
    voz = np.zeros(int(total / HOP), bool)
    for a, b in intervalos:
        voz[int(a / HOP):int(b / HOP)] = True
    return voz


def keep(total):
    return [dict(source_start=0.0, source_end=float(total))]


def detectar(literal, total=None):
    total = total or max(w['e'] for w in literal) + 2
    return deteccao.detectar(literal, [], keep(total), mascara(total))


def tipos(literal):
    return [c['tipo'] for c in detectar(literal)]


def test_take_repetido_com_palavra_cortada():
    literal = lista('ela', 'revisou', 'o', 'painel', 'completo', 'certo-', 'de-',
                    'ela', 'revisou', 'o', 'painel', 'completo', 'certo', 'hoje')
    got = detectar(literal)
    assert [c['tipo'] for c in got] == ['take repetido']
    assert got[0]['cortes'] == [(literal[0]['s'], literal[7]['s'])]
    assert 'certo-' in got[0]['texto']


def test_take_repetido_sem_palavra_cortada():
    literal = lista('o', 'time', 'todo', 'mudou', 'e',
                    'o', 'time', 'todo', 'mudou', 'de', 'ideia')
    got = detectar(literal)
    assert [c['tipo'] for c in got] == ['take repetido']
    assert got[0]['cortes'] == [(literal[0]['s'], literal[5]['s'])]


def test_take_de_tres_palavras_precisa_de_cortada_ou_muleta():
    com_marca = detectar(lista('o', 'time', 'inteiro', 'revisou-',
                               'o', 'time', 'inteiro', 'aprovou'))
    assert [c['tipo'] for c in com_marca] == ['take repetido']
    com_muleta = detectar(lista('o', 'time', 'inteiro', 'hã',
                                'o', 'time', 'inteiro', 'aprovou'))
    assert [c['tipo'] for c in com_muleta] == ['take repetido']
    sem_marca = detectar(lista('o', 'time', 'inteiro', 'mudou',
                               'o', 'time', 'inteiro', 'aprovou'))
    assert not sem_marca


def test_candidatos_sobrepostos_nao_duplicam():
    literal = lista('então', 'eu', 'eu', 'acho', 'que', 'vale',
                    'então', 'eu', 'eu', 'acho', 'que', 'vale')
    got = detectar(literal)
    assert 'take repetido' in [c['tipo'] for c in got]
    cortes = [c['cortes'][0] for c in got]
    assert all(not (a < d and c < b)
               for a, b in cortes for c, d in cortes if (a, b) != (c, d))


def test_take_repetido_com_pontuacao_e_tropeco_no_meio():
    literal = lista('ela', 'revisou', 'o', 'painel', 'completo', 'certo-', 'de-.',
                    'ela', 'revisou', 'o', 'painel', 'completo', 'hoje')
    literal[6]['corte'] = True
    got = detectar(literal)
    assert [c['tipo'] for c in got] == ['take repetido']


def test_recomeco_de_frase():
    literal = lista('bom', 'dia', 'a', 'todos', 'vocês.',
                    ('bom', 0.45), 'dia', 'a', 'todos', 'que', 'chegaram', 'agora')
    got = detectar(literal)
    assert [c['tipo'] for c in got] == ['recomeço']
    assert got[0]['cortes'] == [(literal[0]['s'], literal[5]['s'])]
    assert got[0]['deteccao'][1] >= literal[-1]['e']


def test_reformulacao_com_prefixo():
    literal = lista('a', 'gente', 'olha', 'pras', 'métricas', 'né',
                    'pras', 'métricasdetalhadas', 'no', 'caso')
    got = detectar(literal)
    assert [c['tipo'] for c in got] == ['reformulação']
    assert got[0]['cortes'] == [(literal[3]['s'], literal[6]['s'])]


@pytest.mark.parametrize('itens', [
    ('ele', 'culpou', 'os', 'caras.', 'os', 'caras', 'sempre', 'souberam'),
    ('você', 'acha', 'que', 'é', 'o', 'patrão.', 'o', 'patrão', 'acha', 'que',
     'é', 'você'),
    ('ele', 'culpa', 'a', 'máquina.', 'a', 'máquina', 'não', 'assina', 'nada'),
])
def test_enfase_anadiplose_nunca_vira_candidato(itens):
    assert not detectar(lista(*itens))


def test_enfase_com_pausa_em_vez_de_pontuacao():
    literal = lista('ele', 'elogiou', 'o', 'time', ('o', 0.4), 'time', 'venceu')
    assert not detectar(literal)


@pytest.mark.parametrize('itens', [
    ('não', 'não', 'não'),
    ('muito', 'muito', 'bem'),
    ('tá', 'tá', 'tá'),
])
def test_repetições_uteis_continuam_fora(itens):
    assert not detectar(lista(*itens))


def test_numero_por_extenso_repetido_pode_ser_cortado():
    literal = lista('o', 'canal', 'cresceu', 'dois', 'mil', 'por', 'cento', 'no', 'ano',
                    'passado',
                    'o', 'canal', 'cresceu', 'dois', 'mil', 'por', 'cento', 'de', 'novo')
    got = detectar(literal)
    assert [c['tipo'] for c in got] == ['take repetido']
    assert 'dois mil' in got[0]['texto']


def test_numero_por_extenso_que_a_segunda_ocorrencia_nao_repete_nao_e_cortado():
    literal = lista('no', 'ano', 'passado', 'foram', 'três', 'mil', 'pedidos',
                    'no', 'ano', 'passado', 'foram', 'dois', 'mil', 'pedidos')
    assert not detectar(literal)


def test_numero_com_digito_nunca_e_cortado():
    literal = lista('o', 'canal', '2000', 'cresceu', 'o', 'canal', '2000', 'cresceu')
    assert not detectar(literal)


class TranscritorFalso:
    def __init__(self, palavras=(), respostas=()):
        self.palavras = list(palavras)
        self.respostas = list(respostas)
        self.chamadas = []

    def transcrever(self, fonte, prompt=None, vad=False):
        self.chamadas.append(dict(fonte=fonte, prompt=prompt, vad=vad))
        if vad or isinstance(fonte, str):
            return list(self.palavras)
        resposta = self.respostas.pop(0)
        return [item if isinstance(item, dict)
                else dict(w=item, s=i * 0.2, e=i * 0.2 + 0.15)
                for i, item in enumerate(resposta)]

    def fechar(self):
        pass


def modulo_verbatim(monkeypatch, palavras=(), erro=None):
    modulo = types.ModuleType('video_editor.verbatim')

    class VerbatimIndisponivel(Exception):
        pass

    def garantir(jobs, job_id, modelo='turbo'):
        if erro is not None:
            raise VerbatimIndisponivel(erro)
        jobs.write(job_id, 'editorial/verbatim.json', dict(
            versao=1, modelo=modelo, palavras=list(palavras)))
        return dict(palavras=list(palavras))

    modulo.garantir = garantir
    modulo.VerbatimIndisponivel = VerbatimIndisponivel
    monkeypatch.setitem(sys.modules, 'video_editor.verbatim', modulo)


def test_fonte_literal_sem_modulo_verbatim_cai_no_whisper(jobs, ready, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, 'video_editor.verbatim', None)
    jid = ready()['job_id']
    caminho = tmp_path / 'entrada.wav'
    caminho.write_bytes(b'audio')
    falso = TranscritorFalso([dict(w='oi', s=0.0, e=0.3)])
    logs = []
    got = fonte_literal.obter_literal(jobs, jid, caminho, falso, 'large-v3-turbo', logs.append)
    assert got['fonte'] == 'whisper'
    assert got['palavras'][0]['w'] == 'oi'
    assert falso.chamadas[0]['vad'] is True
    assert any('Whisper' in linha and 'ausente' in linha for linha in logs)


def test_fonte_literal_usa_verbatim_quando_disponivel(jobs, ready, tmp_path, monkeypatch):
    jid = ready()['job_id']
    modulo_verbatim(monkeypatch, palavras=[
        dict(w='teste-', s=1.0, e=1.4, corte=True, evento=False),
        dict(w='[risos]', s=1.4, e=1.6, corte=False, evento=True),
        dict(w='fim', s=1.6, e=2.0, corte=False, evento=False),
    ])
    falso = TranscritorFalso([dict(w='não devia', s=0.0, e=0.1)])
    logs = []
    got = fonte_literal.obter_literal(jobs, jid, tmp_path / 'x.wav', falso,
                                      'large-v3-turbo', logs.append)
    assert got['fonte'] == 'crisperwhisper'
    assert [w['w'] for w in got['palavras']] == ['teste-', 'fim']
    assert got['palavras'][0]['corte'] is True
    assert not falso.chamadas
    assert any('CrisperWhisper' in linha for linha in logs)


def test_fonte_literal_cai_no_whisper_com_verbatim_indisponivel(jobs, ready, tmp_path,
                                                               monkeypatch):
    jid = ready()['job_id']
    modulo_verbatim(monkeypatch, erro='CUDA fora do ar')
    caminho = tmp_path / 'entrada.wav'
    caminho.write_bytes(b'audio')
    falso = TranscritorFalso([dict(w='oi', s=0.0, e=0.3)])
    logs = []
    got = fonte_literal.obter_literal(jobs, jid, caminho, falso, 'large-v3-turbo', logs.append)
    assert got['fonte'] == 'whisper'
    assert any('CrisperWhisper indisponível' in linha for linha in logs)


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


def job_com_take(jobs, ready):
    jid = ready(duration=8, segments=[dict(
        start=1.0, end=2.4, text='ela revisou o painel completo',
        words=[dict(word='ela', start=1.0, end=1.2),
               dict(word='revisou', start=1.2, end=1.6),
               dict(word='o', start=1.6, end=1.7),
               dict(word='painel', start=1.7, end=2.0),
               dict(word='completo', start=2.0, end=2.4)])])['job_id']
    escrever_wav(jobs.path(jid, 'audio/extracted_16k.wav'), 8)
    return jid


def literal_do_take():
    return [
        dict(w='ela', s=1.0, e=1.2), dict(w='revisou', s=1.3, e=1.6),
        dict(w='o', s=1.6, e=1.7), dict(w='painel', s=1.8, e=2.0),
        dict(w='completo', s=2.1, e=2.4), dict(w='certo-', s=2.4, e=2.6, corte=True),
        dict(w='de-', s=2.6, e=2.8, corte=True), dict(w='ela', s=2.8, e=3.0),
        dict(w='revisou', s=3.1, e=3.4), dict(w='o', s=3.4, e=3.5),
        dict(w='painel', s=3.6, e=3.8), dict(w='completo', s=3.9, e=4.2),
        dict(w='certo', s=4.2, e=4.4), dict(w='hoje', s=4.4, e=4.7),
    ]


def test_planejar_aceita_take_repetido_pela_verificacao(jobs, ready, monkeypatch):
    monkeypatch.setitem(sys.modules, 'video_editor.verbatim', None)
    jid = job_com_take(jobs, ready)
    falso = TranscritorFalso(
        palavras=literal_do_take(),
        respostas=[['ela', 'revisou', 'o', 'painel', 'completo',
                    'ela', 'revisou', 'o', 'painel', 'completo'],
                   ['ela', 'revisou', 'o', 'painel', 'completo']])
    plano = cli.planejar(jobs, jid, falso, log=lambda *_: None)
    assert plano['fonte_literal'] == 'whisper'
    assert plano['resumo']['propostos'] == 1
    assert plano['resumo']['aceitos'] == 1
    assert plano['propostos'][0]['tipo'] == 'take repetido'
    assert plano['propostos'][0]['aceito'] is True
    assert plano['propostos'][0]['fim'] - plano['propostos'][0]['inicio'] > 1.5


def test_planejar_registra_crisperwhisper(jobs, ready, monkeypatch):
    jid = job_com_take(jobs, ready)
    modulo_verbatim(monkeypatch, palavras=literal_do_take())
    falso = TranscritorFalso(respostas=[
        ['ela', 'revisou', 'o', 'painel', 'completo'],
        ['ela', 'revisou', 'o', 'painel', 'completo']])
    plano = cli.planejar(jobs, jid, falso, log=lambda *_: None)
    assert plano['fonte_literal'] == 'crisperwhisper'
    assert all(not c['vad'] for c in falso.chamadas)


def test_protecao_de_enfase_vale_para_a_deteccao_existente():
    literal = lista('ele', 'culpou', 'os', 'caras.', 'os', 'caras', 'sempre')
    assert not deteccao.detectar(
        literal, [], keep(10), mascara(10))
    assert recomecos.enfase(literal, 2, 4, 2) is True
    assert verificacao.CORTE_MAX_POR_TIPO['take repetido'] > verificacao.CORTE_MAX


def test_reformulacao_aceita_abreviacao_com_plural():
    from video_editor.tropecos.recomecos import _reformula
    assert _reformula('fotos', 'fotografias')
    assert _reformula('apto', 'apartamento') is False  # prefixo comum curto
    assert _reformula('bicicleta', 'bicicletas')
    assert not _reformula('casaco', 'casamento')


def _lit(texto, inicio=0.0, passo=0.3, pausas=()):
    palavras, t = [], inicio
    for k, w in enumerate(texto.split()):
        if k in pausas:
            t += 0.8
        palavras.append(dict(w=w, s=round(t, 2), e=round(t + passo - 0.05, 2),
                             corte=w.endswith('-')))
        t += passo
    return palavras


def test_take_com_palavra_cortada_e_pausa_interna_vira_take():
    from video_editor.tropecos import recomecos
    texto = ('Olha só, existe na Câmara, o deputado e o médico Fulano Silv- '
             'Olha só, existe na Câmara, o deputado e o médico Fulano Silveira falou')
    lit = _lit(texto, pausas=(4, 15))
    achados = [c for c in recomecos.detectar(lit) if c['tipo'] == 'take repetido']
    assert achados and achados[0]['inicio'] == lit[0]['s']
    assert achados[0]['fim'] == lit[12]['s']


def test_verificacao_aceita_take_que_a_referencia_ouviu_duas_vezes():
    from video_editor.tropecos.verificacao import decidir
    ref = 'é ali quem votou é ali quem votou a regra'.split()
    base = list(ref)
    depois = 'é ali quem votou a regra'.split()
    d = decidir(base, depois, ref, [], 'take repetido', 'é ali quem votou')
    assert d['ok'] and d['perdeu'] == []
    # Palavra que some de vez continua sendo perda.
    d = decidir(base, 'é ali quem a regra'.split(), ref, [], 'take repetido', 'é ali quem votou')
    assert 'votou' in d['perdeu']


def test_verificacao_tolera_palavra_de_borda_engolida_no_take():
    from video_editor.tropecos.verificacao import decidir
    ref = 'a semana cai de quarenta e oito para quarenta e duas horas em'.split()
    base = 'a semana cai de quarenta e a semana cai de quarenta e oito para quarenta e duas horas em'.split()
    depois = 'a semana cai de quarenta e oito para quarenta e duas horas'.split()
    d = decidir(base, depois, ref, [], 'take repetido', 'a semana cai de quarenta e qu-')
    assert d['ok']
    # Fora dos tipos de repetição, a borda continua contando.
    assert not decidir(base, depois, ref, [], 'palavra cortada', 'qu-')['ok']
