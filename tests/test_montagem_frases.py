"""Testes rápidos de `video_editor.montagem.frases` (sem áudio, rede ou jobs/)."""
from video_editor.montagem import frases


def _w(texto, s, e=None, **extra):
    item = dict(w=texto, s=s, e=s + 0.2 if e is None else e,
                corte=False, evento=False)
    item.update(extra)
    return item


def test_quebra_por_pontuacao_pausa_e_maximo():
    palavras = [
        _w('Primeira', 0.0, 0.4), _w('frase.', 0.4, 0.8),
        _w('Outra', 0.9, 1.1), _w('frase?', 1.1, 1.4),
        _w('Depois', 2.5, 2.8), _w('da', 2.8, 3.0), _w('pausa!', 3.0, 3.4),
    ]
    lista = frases.frases(palavras, pausa=0.7)
    assert [f['id'] for f in lista] == [1, 2, 3]
    assert lista[0]['texto'] == 'Primeira frase.'
    assert lista[1]['texto'] == 'Outra frase?'
    assert lista[2]['texto'] == 'Depois da pausa!'
    assert lista[2]['palavras'] == [4, 5, 6]
    assert lista[2]['s'] == 2.5 and lista[2]['e'] == 3.4

    por_maximo = frases.frases(palavras[:4] + [_w('sem', 4.0), _w('fim', 4.1)],
                               pausa=0.7, maximo=2)
    assert [len(f['palavras']) for f in por_maximo] == [2, 2, 2]


def test_marcadores_de_corte_evento_e_indices_originais():
    palavras = [
        _w('[UH]', 0.0, 0.2, evento=True),
        _w('come', 0.2, 0.5), _w('ço-', 0.5, 0.7, corte=True),
        _w('fim.', 0.7, 1.0),
    ]
    lista = frases.frases(palavras)
    assert len(lista) == 1
    frase = lista[0]
    assert frase['palavras'] == [0, 1, 2, 3]
    assert frase['cortada'] is True
    assert frase['eventos'] == ['[UH]']


def test_candidatos_take_acham_tres_tentativas_e_normalizam():
    palavras = []
    for inicio, texto in enumerate([
        'Eu acho que de todos assim',
        'eu acho que de todos, assim',
        'EU ACHO QUE DE TODOS ASSIM, muita gente vai falar',
    ]):
        base = inicio * 5.0
        for i, token in enumerate(texto.split()):
            palavras.append(_w(token, base + i * 0.25))
        palavras.append(_w('.', base + len(texto.split()) * 0.25))
    lista = frases.frases(palavras)
    grupos = frases.candidatos_take(lista)
    assert grupos == [[1, 2, 3]]


def test_candidato_por_prefixo_e_distancia_maior_que_sessenta():
    palavras = [
        _w('uma', 0.0), _w('ideia', 0.2), _w('completa', 0.4), _w('aqui.', 0.6),
        _w('uma', 1.0), _w('ideia', 1.2), _w('completa', 1.4), _w('aqui', 1.6),
        _w('e', 1.8), _w('mais.', 2.0),
        _w('uma', 80.0), _w('ideia', 80.2), _w('completa', 80.4), _w('aqui.', 80.6),
    ]
    lista = frases.frases(palavras)
    assert frases.candidatos_take(lista) == [[1, 2]]
    assert frases.candidatos_take(lista, distancia=100.0) == [[1, 2, 3]]


def test_repeticao_interna_um_a_quatro_palavras_e_palavra_cortada():
    palavras = [
        _w('a', 0.0), _w('gente', 0.2), _w('a', 0.4), _w('gente', 0.6),
        _w('vai.', 0.8),
    ]
    lista = frases.frases(palavras)
    assert frases.tem_repeticao_interna(lista[0], palavras) is True
    sem_repeticao = frases.frases([_w('tudo', 0.0), _w('bem.', 0.2)])
    assert frases.tem_repeticao_interna(sem_repeticao[0], [_w('tudo', 0.0),
                                                          _w('bem.', 0.2)]) is False
    cortada = frases.frases([_w('tra-', 0.0, corte=True), _w('balho', 0.2)])
    assert frases.tem_repeticao_interna(cortada[0], [_w('tra-', 0.0, corte=True),
                                                     _w('balho', 0.2)]) is True
