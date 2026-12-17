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

def test_divergencia_ignora_numeros_por_extenso_e_algarismos():
    palavras = [
        _w('quatro', 0.0, 0.2),
        _w('mil', 0.2, 0.4),
    ]
    whisper = [dict(w='4.650', s=0.0, e=0.4)]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))

    whisper = [
        dict(w='4', s=0.0, e=0.2),
        dict(w='.650', s=0.2, e=0.4),
    ]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))

    palavras = [
        _w('quarenta', 0.0, 0.2),
        _w('e', 0.2, 0.25),
        _w('dois', 0.25, 0.35),
        _w('por', 0.35, 0.4),
        _w('cento.', 0.4, 0.5),
    ]
    whisper = [dict(w='42%', s=0.0, e=0.5)]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))

    palavras = [_w('42', 0.0, 0.2), _w('por', 0.2, 0.3), _w('cento.', 0.3, 0.5)]
    whisper = [dict(w='42%', s=0.0, e=0.5)]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))

    palavras = [
        _w('vinte', 0.0, 0.2),
        _w('por', 0.2, 0.3),
        _w('cento.', 0.3, 0.5),
    ]
    whisper = [dict(w='20%', s=0.0, e=0.5)]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))

    palavras = [
        _w('três', 0.0, 0.2),
        _w('mil', 0.2, 0.3),
        _w('oitocentos', 0.3, 0.5),
        _w('e', 0.5, 0.55),
        _w('doze.', 0.55, 0.7),
    ]
    whisper = [dict(w='3.812', s=0.0, e=0.7)]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))


def test_divergencia_ignora_equivalencias_faladas():
    palavras = [_w('pro', 0.0, 0.2), _w('mercado.', 0.2, 0.5)]
    whisper = [
        dict(w='para', s=0.0, e=0.1),
        dict(w='o', s=0.1, e=0.2),
        dict(w='mercado.', s=0.2, e=0.5),
    ]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))

    palavras = [_w('Porque', 0.0, 0.3), _w('sim.', 0.3, 0.5)]
    whisper = [
        dict(w='Por', s=0.0, e=0.15),
        dict(w='que', s=0.15, e=0.3),
        dict(w='sim.', s=0.3, e=0.5),
    ]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))

    palavras = [_w('tá', 0.0, 0.2), _w('certo.', 0.2, 0.5)]
    whisper = [
        dict(w='está', s=0.0, e=0.2),
        dict(w='certo.', s=0.2, e=0.5),
    ]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))


def test_divergencia_ignora_juncao_e_separacao_de_palavras():
    palavras = [
        _w('no', 0.0, 0.2),
        _w('bank', 0.2, 0.4),
    ]
    whisper = [dict(w='nubank', s=0.0, e=0.4)]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))

    palavras = [_w('nubank', 0.0, 0.4)]
    whisper = [
        dict(w='no', s=0.0, e=0.2),
        dict(w='bank', s=0.2, e=0.4),
    ]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))


def test_divergencia_separa_pontuacao_grudada_e_ignora_palavra_curta():
    palavras = [
        _w('assim:"Ah,', 0.0, 0.2),
        _w('E', 0.2, 0.25),
        _w('o', 0.25, 0.3),
        _w('a', 0.3, 0.35),
        _w('na', 0.35, 0.4),
        _w('um', 0.4, 0.45),
        _w('os', 0.45, 0.5),
        _w('tá', 0.5, 0.55),
        _w('ó', 0.55, 0.6),
        _w('só', 0.6, 0.65),
        _w('são', 0.65, 0.7),
        _w('eu', 0.7, 0.75),
        _w('te', 0.75, 0.8),
    ]
    whisper = [dict(w='assim', s=0.0, e=0.2)]
    resultado, _ = _alertas(palavras, [dict(nome='whisper', palavras=whisper)])
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))


def test_divergencia_com_duas_alternativas_concordando_gera_um_alerta():
    palavras = [_w('dois', 0.0, 0.3)]
    outras = [
        dict(nome='whisper', palavras=[dict(w='12', s=0.0, e=0.3)]),
        dict(nome='cohere', palavras=[dict(w='doze', s=0.0, e=0.3)]),
    ]
    resultado, _ = _alertas(palavras, outras)
    divs = [a for a in resultado.get(1, []) if a['tipo'] == 'divergencia']
    assert len(divs) == 1
    assert divs[0]['texto'] == '"dois" — whisper e cohere ouviram "12"'


def test_divergencia_palavra_errada_confirmada_por_duas_fontes():
    palavras = [
        _w('iPhone', 0.0, 0.2),
        _w('em', 0.2, 0.3),
        _w('dois', 0.3, 0.5),
        _w('vezes.', 0.5, 0.8),
    ]
    whisper = [
        dict(w='iPhone', s=0.0, e=0.2),
        dict(w='em', s=0.2, e=0.3),
        dict(w='12', s=0.3, e=0.5),
        dict(w='vezes.', s=0.5, e=0.8),
    ]
    cohere = [
        dict(w='iPhone', s=0.0, e=0.2),
        dict(w='em', s=0.2, e=0.3),
        dict(w='doze', s=0.3, e=0.5),
        dict(w='vezes.', s=0.5, e=0.8),
    ]
    resultado, _ = _alertas(palavras, [
        dict(nome='whisper', palavras=whisper),
        dict(nome='cohere', palavras=cohere),
    ])
    divs = [a for a in resultado.get(1, []) if a['tipo'] == 'divergencia']
    assert len(divs) == 1
    assert divs[0]['texto'] == '"dois" — whisper e cohere ouviram "12"'


def test_divergencia_com_duas_alternativas_discordando_nao_gera():
    palavras = [_w('dois', 0.0, 0.3)]
    outras = [
        dict(nome='whisper', palavras=[dict(w='12', s=0.0, e=0.3)]),
        dict(nome='cohere', palavras=[dict(w='13', s=0.0, e=0.3)]),
    ]
    resultado, _ = _alertas(palavras, outras)
    assert not any(a['tipo'] == 'divergencia' for a in resultado.get(1, []))


def test_pretendido_agrupa_trecho_sumido():
    palavras = [
        _w('todo', 0.0), _w('mundo', 0.2), _w('tem', 0.4),
        _w('um', 0.6), _w('tio.', 0.8, 1.0),
    ]
    pretendido = [dict(w='nada', s=10.0, e=10.2)]
    resultado, _ = _alertas(
        palavras, [dict(nome='pretendido', palavras=pretendido)])
    pretendidos = [a for a in resultado[1] if a['tipo'] == 'pretendido']
    assert len(pretendidos) == 1
    assert pretendidos[0]['texto'] == (
        'trecho "todo mundo tem um tio" some na versão pretendida')


def test_pretendido_suprimido_no_take_posterior_de_retomada():
    palavras = [
        _w('Eu', 0.0), _w('acho', 0.2), _w('que', 0.4),
        _w('de', 0.6), _w('todos', 0.8, 1.0),
        _w('Eu', 2.0), _w('acho', 2.2), _w('que', 2.4),
        _w('de', 2.6), _w('todos', 2.8), _w('assim,', 3.0),
        _w('muita', 3.2), _w('gente…', 3.4),
    ]
    pretendido = [dict(w='nada', s=50.0, e=50.2)]
    resultado, _ = _alertas(
        palavras, [dict(nome='pretendido', palavras=pretendido)])
    assert any(a['tipo'] == 'retomada' for a in resultado[1])
    assert not any(a['tipo'] == 'pretendido' for a in resultado.get(2, []))


def test_pretendido_mantem_praze_amplamente():
    palavras = [_w('Praze', 0.0, 0.3), _w('amplamente', 0.3, 0.8)]
    pretendido = [dict(w='nada', s=10.0, e=10.2)]
    resultado, _ = _alertas(
        palavras, [dict(nome='pretendido', palavras=pretendido)])
    pretendidos = [a['texto'] for a in resultado[1]
                   if a['tipo'] == 'pretendido']
    assert 'trecho "Praze amplamente" some na versão pretendida' in pretendidos


def test_palavra_com_corte_sempre_conta_mesmo_sendo_curta():
    palavras = [
        _w('de-', 0.0, 0.2, corte=True),
        _w('verdade.', 0.2, 0.5),
    ]
    pretendido = [dict(w='verdade.', s=0.2, e=0.5)]
    resultado, _ = _alertas(
        palavras, [dict(nome='pretendido', palavras=pretendido)])
    assert any(a['tipo'] == 'pretendido' for a in resultado.get(1, []))


def test_limite_de_tres_alertas_por_tipo_vale_para_confianca():
    palavras = [_w(f'palavra{i}', i * 0.2, i * 0.2 + 0.2, p=0.1)
                for i in range(5)]
    resultado, _ = _alertas(palavras)
    confiancas = [a for a in resultado[1] if a['tipo'] == 'confianca']
    assert len(confiancas) == 4
    assert confiancas[-1]['texto'] == '+2'
