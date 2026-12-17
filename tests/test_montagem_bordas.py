"""Testes rápidos de `video_editor.montagem.bordas` e `aplicar` (áudio sintético)."""
import numpy as np
import pytest

from video_editor import editing
from video_editor.montagem import aplicar, bordas, frases
from video_editor.tropecos.audio import SR

SEM_CORTES = {'versao': 1, 'fonte': 'manual', 'cortar': [], 'pausas': [], 'notas': ''}


def _tom(total, intervalos, amplitude=0.2):
    """Senoide nos trechos de "voz" e silêncio digital no resto."""
    amostras = np.zeros(int(round(total * SR)), dtype=np.float32)
    for inicio, fim in intervalos:
        i0, i1 = int(round(inicio * SR)), int(round(fim * SR))
        n = max(0, i1 - i0)
        if n:
            t = np.arange(n, dtype=np.float64) / SR
            amostras[i0:i1] = amplitude * np.sin(2 * np.pi * 220.0 * t)
    return amostras


def _p(w, s, e, **extra):
    item = dict(w=w, s=s, e=e, corte=False, evento=False)
    item.update(extra)
    return item


def _decisao(*itens, pausas=()):
    return dict(versao=1, fonte='manual', cortar=list(itens), pausas=list(pausas), notas='')


def _internos(cortes, total_inicio, total_fim):
    return [c for c in cortes if c['start'] >= total_inicio and c['end'] <= total_fim]


def test_corte_nunca_comeca_dentro_da_voz_real_quando_transcrito_acaba_antes():
    # A voz de A acaba em 1,15 s, mas o tempo transcrito da palavra termina em 1,0 s.
    palavras = [_p('primeira,', 0.8, 1.0), _p('segunda.', 1.8, 2.0)]
    audio = _tom(3.0, [(0.8, 1.15), (1.8, 2.0)])
    lista = frases.frases(palavras)
    cortes = bordas.planejar_cortes(palavras, lista, SEM_CORTES, audio, SR)
    interno = _internos(cortes, 0.8, 1.8)
    assert len(interno) == 1
    assert interno[0]['start'] >= 1.15
    pausa_restante = (interno[0]['start'] - 1.15) + (1.8 - interno[0]['end'])
    assert pausa_restante == pytest.approx(0.18, abs=0.02)


def test_corte_de_trecho_removido_respeita_fim_real_da_voz_de_a():
    palavras = [_p('fica', 0.8, 1.0), _p('sai', 1.2, 1.3), _p('volta.', 1.8, 2.0)]
    audio = _tom(3.0, [(0.8, 1.15), (1.2, 1.3), (1.8, 2.0)])
    lista = frases.frases(palavras)
    decisao = _decisao(dict(frase=1, de=2, ate=2, motivo='take repetido'))
    cortes = bordas.planejar_cortes(palavras, lista, decisao, audio, SR)
    removido = [c for c in cortes if c['start'] >= 1.15 and c['end'] <= 1.8]
    assert removido and removido[0]['start'] >= 1.15
    assert removido[0]['end'] <= 1.8


@pytest.mark.parametrize('palavra, esperado', [
    ('fim,', 0.18),
    ('fim', 0.18),
    ('fim.', 0.32),
    ('fim?', 0.38),
    ('fim!', 0.38),
])
def test_pausa_alvo_por_pontuacao(palavra, esperado):
    palavras = [_p(palavra, 0.5, 0.8), _p('depois', 2.0, 2.3)]
    lista = frases.frases(palavras)
    audio = _tom(3.0, [(0.5, 0.8), (2.0, 2.3)])
    cortes = bordas.planejar_cortes(palavras, lista, SEM_CORTES, audio, SR)
    interno = _internos(cortes, 0.8, 2.0)
    assert len(interno) == 1
    restante = (interno[0]['start'] - 0.8) + (2.0 - interno[0]['end'])
    assert restante == pytest.approx(esperado, abs=0.02)


@pytest.mark.parametrize('tipo, esperado', [('respiro', 0.45), ('piada', 0.70)])
def test_pausa_editorial_manda_sobre_a_pontuacao(tipo, esperado):
    palavras = [_p('fim.', 0.5, 0.8), _p('depois', 2.2, 2.5)]
    lista = frases.frases(palavras)
    decisao = _decisao(pausas=[dict(depois_da_frase=1, tipo=tipo)])
    audio = _tom(3.0, [(0.5, 0.8), (2.2, 2.5)])
    cortes = bordas.planejar_cortes(palavras, lista, decisao, audio, SR)
    interno = _internos(cortes, 0.8, 2.2)
    assert len(interno) == 1
    restante = (interno[0]['start'] - 0.8) + (2.2 - interno[0]['end'])
    assert restante == pytest.approx(esperado, abs=0.02)


def test_silencio_curto_nunca_aumenta_e_trecho_removido_preserva_silencio_original():
    palavras = [_p('a', 0.5, 0.8), _p('b', 0.9, 1.2)]
    audio = _tom(2.0, [(0.5, 0.8), (0.9, 1.2)])
    lista = frases.frases(palavras)
    cortes = bordas.planejar_cortes(palavras, lista, SEM_CORTES, audio, SR)
    assert not _internos(cortes, 0.8, 0.9)

    palavras = [_p('a', 0.5, 0.8), _p('sai', 0.9, 1.0), _p('b', 1.05, 1.3)]
    audio = _tom(2.5, [(0.5, 0.8), (0.9, 1.0), (1.05, 1.3)])
    lista = frases.frases(palavras)
    decisao = _decisao(dict(frase=1, de=2, ate=2, motivo='muleta'))
    cortes = bordas.planejar_cortes(palavras, lista, decisao, audio, SR)
    removido = _internos(cortes, 0.8, 1.05)
    assert len(removido) == 1
    assert removido[0]['start'] == pytest.approx(0.9, abs=0.02)
    assert removido[0]['end'] == pytest.approx(1.0, abs=0.02)


def test_fala_grudada_corta_no_vale_e_marca_motivo():
    palavras = [_p('a', 0.5, 0.8), _p('sai', 0.8, 1.1), _p('b', 1.1, 1.4)]
    audio = _tom(2.0, [(0.5, 1.4)])
    lista = frases.frases(palavras)
    decisao = _decisao(dict(frase=1, de=2, ate=2, motivo='take repetido'))
    cortes = bordas.planejar_cortes(palavras, lista, decisao, audio, SR)
    assert len(cortes) == 3
    assert 'grudado' in cortes[1]['motivo']
    assert cortes[1]['start'] >= 0.8
    assert cortes[1]['end'] <= 1.1


def test_falso_comeco_dentro_da_frase_corta_so_de_ate():
    palavras = [
        _p('E', 0.5, 0.6), _p('quem', 0.7, 0.9), _p('pagou', 1.0, 1.2),
        _p('a', 1.3, 1.4), _p('conta.', 1.5, 1.8),
    ]
    audio = _tom(2.0, [(0.5, 0.6), (0.7, 0.9), (1.0, 1.2), (1.3, 1.4), (1.5, 1.8)])
    lista = frases.frases(palavras)
    decisao = _decisao(dict(frase=1, de=2, ate=3, motivo='falso começo'))
    cortes = bordas.planejar_cortes(palavras, lista, decisao, audio, SR)
    interno = _internos(cortes, 0.6, 1.3)
    assert len(interno) == 1
    assert interno[0]['start'] >= 0.6
    assert interno[0]['end'] <= 1.3
    assert interno[0]['start'] <= 0.7
    assert interno[0]['end'] >= 1.2
    for corte in cortes:
        for inicio_voz, fim_voz in [(0.5, 0.6), (1.3, 1.4), (1.5, 1.8)]:
            assert not (inicio_voz + 1e-3 < corte['start'] < fim_voz - 1e-3)
            assert not (inicio_voz + 1e-3 < corte['end'] < fim_voz - 1e-3)


def test_sobra_menor_que_oitenta_ms_entre_cortes_vira_corte():
    palavras = [
        _p('a', 0.5, 0.8), _p('sai1', 0.8, 1.1), _p('curta', 1.1, 1.15),
        _p('sai2', 1.15, 1.45), _p('b.', 1.45, 1.75),
    ]
    audio = _tom(2.5, [(0.5, 1.75)])
    lista = frases.frases(palavras)
    decisao = _decisao(
        dict(frase=1, de=2, ate=2, motivo='take repetido'),
        dict(frase=1, de=4, ate=4, motivo='take repetido'),
    )
    cortes = bordas.planejar_cortes(palavras, lista, decisao, audio, SR)
    internos = _internos(cortes, 0.8, 1.45)
    assert len(internos) == 1
    assert internos[0]['start'] == pytest.approx(0.8, abs=0.02)
    assert internos[0]['end'] == pytest.approx(1.45, abs=0.02)


def test_evento_entre_duas_palavras_removidas_sai_junto():
    palavras = [
        _p('fica', 0.5, 0.8), _p('sai1', 0.9, 1.0),
        _p('[UH]', 1.0, 1.1, evento=True), _p('sai2', 1.1, 1.2),
        _p('volta.', 1.3, 1.6),
    ]
    audio = _tom(2.5, [(0.5, 0.8), (0.9, 1.0), (1.1, 1.2), (1.3, 1.6)])
    lista = frases.frases(palavras)
    decisao = _decisao(
        dict(frase=1, de=2, ate=2, motivo='muleta'),
        dict(frase=1, de=4, ate=4, motivo='muleta'),
    )
    cortes = bordas.planejar_cortes(palavras, lista, decisao, audio, SR)
    interno = _internos(cortes, 0.8, 1.3)
    assert len(interno) == 1
    assert interno[0]['start'] <= 0.9
    assert interno[0]['end'] >= 1.2


def test_aplicar_seco_nao_muda_nada_e_mostra_plano(jobs, ready):
    jid = ready()['job_id']
    jobs.write(jid, 'editorial/verbatim.json', dict(
        palavras=[_p('sai', 3.0, 3.4), _p('fica', 4.0, 4.5)]))
    antes = jobs.read(jid, 'edit.json')
    logs = []
    resultado = aplicar.aplicar(
        jobs, jid, [dict(start=3.0, end=3.5, motivo='take repetido')],
        log=logs.append, seco=True,
    )
    assert resultado['seco'] is True
    assert jobs.read(jid, 'edit.json') == antes
    assert not jobs.path(jid, aplicar.BACKUP).exists()
    texto = '\n'.join(logs)
    assert '0:03.0–0:03.5 take repetido · sai' in texto
    assert '--seco' in texto


def test_aplicar_restaura_grava_backup_e_rotula_cortes(jobs, ready):
    jid = ready()['job_id']
    editing.mutate(jobs, jid, dict(expected_revision=0, action='cut', start=5, end=6))
    anterior = jobs.read(jid, 'edit.json')
    logs = []
    resultado = aplicar.aplicar(
        jobs, jid, [dict(start=3.0, end=4.0, motivo='take repetido')],
        log=logs.append,
    )
    assert jobs.read(jid, aplicar.BACKUP) == anterior
    edit = jobs.read(jid, 'edit.json')
    assert [dict(start=c['start'], end=c['end']) for c in edit['cuts']] == [
        dict(start=3.0, end=4.0)
    ]
    assert edit['revision'] == resultado['revisao_nova']
    assert resultado['revisao_anterior'] == 1
    rotulos = [h.get('label', '') for h in edit['history']]
    assert any(r.startswith('montagem:') for r in rotulos)
    assert any('take repetido' in r for r in rotulos)
    texto = '\n'.join(logs)
    assert '1 corte(s)' in texto and 'revisão' in texto


def test_aplicar_respeita_trechos_protegidos(jobs, ready):
    jid = ready()['job_id']
    editing.mutate(jobs, jid, dict(expected_revision=0, action='protect',
                                  start=3.5, end=4.0))
    resultado = aplicar.aplicar(
        jobs, jid, [dict(start=3.0, end=4.0, motivo='take repetido')],
        log=lambda *_: None,
    )
    edit = jobs.read(jid, 'edit.json')
    assert [dict(start=c['start'], end=c['end']) for c in edit['cuts']] == [
        dict(start=3.0, end=3.5)
    ]
    assert edit['protected'] == [dict(start=3.5, end=4.0)]
    assert resultado['cortes'] == 1


def test_palavra_removida_sobreposta_a_mantida_nao_leva_a_mantida():
    """CrisperWhisper às vezes dá o mesmo tempo ao tropeço e à palavra certa."""
    from video_editor.montagem import bordas, frases as mod_frases
    import numpy as np
    sr = 16000
    audio = np.zeros(int(4.0 * sr), dtype=np.float32)
    t = np.arange(int(1.6 * sr)) / sr
    audio[int(1.0 * sr):int(2.6 * sr)] = 0.3 * np.sin(2 * np.pi * 220 * t)
    palavras = [
        dict(w='a', s=1.0, e=1.3), dict(w='próxima', s=1.3, e=1.9),
        dict(w='Po,', s=1.95, e=2.55), dict(w='palavra.', s=2.0, e=2.6),
    ]
    lista = mod_frases.frases(palavras)
    decisao = {'versao': 1, 'cortar': [{'frase': 1, 'de': 3, 'ate': 3, 'motivo': 'tropeço'}]}
    cortes = bordas.planejar_cortes(palavras, lista, decisao, audio, sr)
    for c in cortes:
        assert not (c['start'] < 2.5 and c['end'] > 2.1), c
