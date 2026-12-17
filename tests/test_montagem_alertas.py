"""Testes rápidos de `video_editor.montagem.alertas` (sem rede, sem jobs/)."""
from video_editor.montagem import alertas, frases, roteiro


def _w(texto, inicio, fim=None, **extras):
    base = dict(w=texto, s=inicio, e=inicio + 0.2 if fim is None else fim,
                corte=False, evento=False)
    base.update(extras)
    return base


def _alertas(palavras, outras=None):
    lista = frases.frases(palavras)
    return alertas.calcular(palavras, lista, outras), lista


def test_abandono_frase_curta_com_evento_e_pausa_longa():
    palavras = [
        _w('Frase', 0.0, 0.3),
        _w('amplamente', 0.3, 0.8),
        _w('[throatclearing]', 0.9, 1.1, evento=True),
        _w('você', 8.8, 9.0),
        _w('nunca', 9.0, 9.2),
        _w('vai.', 9.2, 9.4),
    ]
    resultado, _lista = _alertas(palavras)
    tipos = [a['tipo'] for a in resultado[1]]
    assert 'abandono' in tipos
    texto = [a['texto'] for a in resultado[1] if a['tipo'] == 'abandono'][0]
    assert 'pausa de 8.0 s depois' in texto


def test_abandono_nao_dispara_com_ponto_final_nem_pausa_curta():
    terminada = [
        _w('Frase', 0.0, 0.3),
        _w('curta.', 0.3, 0.7),
        _w('Depois', 5.0, 5.2),
        _w('segue.', 5.2, 5.4),
    ]
    resultado, _ = _alertas(terminada)
    assert all(a['tipo'] != 'abandono' for a in resultado.get(1, []))

    pausa_curta = [
        _w('Frase', 0.0, 0.3),
        _w('curta', 0.3, 0.8),
        _w('Depois', 1.8, 2.0),
        _w('segue.', 2.0, 2.2),
    ]
    resultado, _ = _alertas(pausa_curta)
    assert all(a['tipo'] != 'abandono' for a in resultado.get(1, []))


def test_abandono_tambem_quando_ha_palavra_cortada():
    palavras = [
        _w('come', 0.0, 0.2),
        _w('ço-', 0.2, 0.35, corte=True),
        _w('fim.', 0.35, 0.6),
    ]
    resultado, _ = _alertas(palavras)
    assert any(a['tipo'] == 'abandono' for a in resultado[1])


def test_retomada_quando_a_frase_seguinte_recomeca_igual():
    palavras = [
        _w('Eu', 0.0), _w('acho', 0.2), _w('que', 0.4),
        _w('de', 0.6), _w('todos', 0.8, 1.0),
        _w('Eu', 2.0), _w('acho', 2.2), _w('que', 2.4),
        _w('de', 2.6), _w('todos', 2.8), _w('assim,', 3.0),
        _w('muita', 3.2), _w('gente…', 3.4),
    ]
    resultado, lista = _alertas(palavras)
    assert len(lista) >= 2
    retomada = [a for a in resultado[1] if a['tipo'] == 'retomada']
    assert retomada
    assert 'a frase 2 recomeça igual' in retomada[0]['texto']


def test_divergencia_aponta_o_que_a_alternativa_ouviu():
    palavras = [
        _w('Praze', 1.0, 1.2),
        _w('sim.', 1.2, 1.5),
    ]
    whisper = [
        dict(w='Frase', s=1.0, e=1.2),
        dict(w='sim.', s=1.2, e=1.5),
    ]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    divergencias = [a for a in resultado[1] if a['tipo'] == 'divergencia']
    assert len(divergencias) == 1
    assert 'não aparece em whisper' in divergencias[0]['texto']
    assert '(ouviu: "Frase")' in divergencias[0]['texto']


def test_divergencia_ignora_numero_por_extenso_e_muleta_ausente():
    palavras = [_w('42.', 2.0, 2.4)]
    whisper = [
        dict(w='quarenta', s=2.0, e=2.2),
        dict(w='e', s=2.2, e=2.3),
        dict(w='dois.', s=2.3, e=2.5),
    ]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))

    palavras = [_w('sim', 0.0, 0.3), _w('né?', 0.3, 0.6)]
    whisper = [dict(w='sim', s=0.0, e=0.3)]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))


def test_divergencia_suprimida_quando_outra_alternativa_concorda():
    palavras = [_w('Praze', 1.0, 1.2)]
    outras = [
        dict(nome='whisper', palavras=[dict(w='Frase', s=1.0, e=1.2)]),
        dict(nome='outra', palavras=[dict(w='Praze', s=1.0, e=1.2)]),
    ]
    resultado, _ = _alertas(palavras, outras)
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))


def test_divergencia_limita_a_tres_com_resto_em_mais_n():
    palavras = [_w(f'palavra{i}', i * 0.2, i * 0.2 + 0.2)
                for i in range(5)]
    whisper = [dict(w=f'outra{i}', s=i * 0.2, e=i * 0.2 + 0.2)
               for i in range(5)]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    divs = [a for a in resultado[1] if a['tipo'] == 'divergencia']
    assert len(divs) == 4
    assert divs[-1]['texto'] == '+2'


def test_confianca_baixa_e_ausencia_de_p():
    palavras = [
        _w('Praze', 0.0, 0.3, p=0.2),
        _w('sim.', 0.3, 0.6, p=0.9),
    ]
    resultado, _ = _alertas(palavras)
    confianca = [a for a in resultado[1] if a['tipo'] == 'confianca']
    assert len(confianca) == 1
    assert 'confiança baixa (0.20)' in confianca[0]['texto']

    sem_p = [_w('Praze', 0.0, 0.3), _w('sim.', 0.3, 0.6)]
    resultado, _ = _alertas(sem_p)
    assert not any(a['tipo'] == 'confianca' for a in resultado.get(1, []))


def test_pretendido_alerta_quando_palavra_some():
    palavras = [
        _w('Frase', 0.0, 0.4),
        _w('amplamente', 0.4, 0.9),
        _w('clara.', 0.9, 1.2),
    ]
    pretendido = [
        dict(w='Frase', s=0.0, e=0.4),
        dict(w='clara.', s=0.9, e=1.2),
    ]
    resultado, _ = _alertas(
        palavras, [dict(nome='pretendido', palavras=pretendido)])
    pretendidos = [a for a in resultado[1] if a['tipo'] == 'pretendido']
    assert len(pretendidos) == 1
    assert 'amplamente' in pretendidos[0]['texto']
    assert 'some na versão pretendida' in pretendidos[0]['texto']
    assert not any(a['tipo'] == 'divergencia' for a in resultado[1])


def test_roteiro_markdown_mostra_alerta_sob_a_frase_e_resumo():
    palavras = [
        _w('Eu', 0.0), _w('acho', 0.2), _w('que', 0.4),
        _w('de', 0.6), _w('todos', 0.8, 1.0),
        _w('Eu', 2.0), _w('acho', 2.2), _w('que', 2.4),
        _w('de', 2.6), _w('todos', 2.8), _w('assim…', 3.0),
    ]
    lista = frases.frases(palavras)
    texto = roteiro.montar_roteiro(palavras, lista)
    linhas = texto.splitlines()
    indice_frase = next(i for i, linha in enumerate(linhas) if linha.startswith('[1]'))
    assert linhas[indice_frase + 1].startswith('   ⚠ ')
    assert 'recomeça igual' in linhas[indice_frase + 1]
    assert 'regra 8' in texto
    resumo = alertas.resumo({'1': [dict(tipo='abandono', texto='x'),
                                   dict(tipo='retomada', texto='y')]})
    assert resumo == 'Alertas: 1 abandono, 1 retomada.'


def test_preparar_le_fontes_opcionais_e_grava_alertas(jobs, ready, monkeypatch):
    jid = ready()['job_id']
    palavras = [
        _w('Praze', 1.0, 1.2),
        _w('sim.', 1.2, 1.5),
    ]
    jobs.write(jid, 'editorial/verbatim.json', dict(palavras=palavras))
    jobs.write(jid, 'transcript.json', dict(segments=[dict(words=[
        dict(text='Frase', start=1.0, end=1.2),
        dict(text='sim.', start=1.2, end=1.5),
    ])]))
    jobs.write(jid, 'editorial/verbatim-pretendido.json', dict(palavras=[
        dict(w='Frase', s=1.0, e=1.2),
        dict(w='sim.', s=1.2, e=1.5),
    ]))
    jobs.write(jid, 'editorial/segunda-opiniao.json', dict(
        modelo='modelo-teste',
        palavras=[dict(w='Frase', s=1.0, e=1.2),
                  dict(w='sim.', s=1.2, e=1.5)]))
    mensagens = []
    texto = roteiro.preparar(jobs, jid, log=mensagens.append)
    assert '⚠' in texto
    assert any(m.startswith('Alertas:') for m in mensagens)
    gravado = jobs.read(jid, alertas.ALERTAS)
    assert gravado['versao'] == 1
    assert gravado['fontes'] == ['whisper', 'pretendido', 'modelo-teste']
    assert any(a['tipo'] == 'divergencia'
               for a in gravado['alertas']['1'])


def test_cli_preparar_funciona_sem_fontes_opcionais(jobs, ready, monkeypatch, capsys):
    from video_editor.montagem import __main__ as cli

    jid = ready()['job_id']
    jobs.write(jid, 'editorial/verbatim.json', dict(palavras=[
        _w('Olá', 0.0, 0.3), _w('mundo.', 0.3, 0.6),
    ]))
    jobs.path(jid, 'transcript.json').unlink()
    monkeypatch.setattr(cli, '_jobs', lambda args: jobs)
    assert cli.main(['preparar', jid]) == 0
    saida = capsys.readouterr().out
    assert 'Alertas:' in saida
    assert jobs.path(jid, roteiro.ROTEIRO).is_file()
    gravado = jobs.read(jid, alertas.ALERTAS)
    assert gravado == dict(versao=1, fontes=[], alertas={})


def test_decidir_inclui_alertas_no_prompt_e_no_json(jobs, ready, monkeypatch):
    from video_editor.editorial import opencode_cli

    jid = ready()['job_id']
    jobs.write(jid, 'editorial/verbatim.json', dict(palavras=[
        _w('Eu', 0.0), _w('acho', 0.2), _w('que', 0.4),
        _w('de', 0.6), _w('todos', 0.8, 1.0),
        _w('Eu', 2.0), _w('acho', 2.2), _w('que', 2.4),
        _w('de', 2.6), _w('todos', 2.8), _w('assim…', 3.0),
    ]))
    jobs.path(jid, 'transcript.json').unlink()
    chamada = {}

    def falso_gerar(prompt, modelo=None, timeout=None, executor=None):
        chamada['prompt'] = prompt
        return '{"versao": 1, "fonte": "deepseek", "cortar": [], "pausas": []}'

    monkeypatch.setattr(opencode_cli, 'gerar', falso_gerar)
    roteiro.decidir_ia(jobs, jid, log=lambda *_: None)
    assert '⚠' in chamada['prompt']
    assert 'recomeça igual' in chamada['prompt']
    assert jobs.path(jid, alertas.ALERTAS).is_file()
