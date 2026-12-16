"""Testes rápidos de `video_editor.montagem.roteiro` (OpenCode mockado, sem rede)."""
import json

import pytest

from video_editor.editorial import opencode_cli
from video_editor.montagem import frases, roteiro


def _palavras():
    palavras = []
    for base, texto in [(0.0, 'eu eu acho que sim.'), (3.0, 'frase final?')]:
        for i, token in enumerate(texto.split()):
            palavras.append(dict(w=token, s=base + i * 0.3, e=base + i * 0.3 + 0.2,
                                 corte=False, evento=False))
    return palavras


def _job_pronto(jobs, ready):
    jid = ready()['job_id']
    jobs.write(jid, 'editorial/verbatim.json',
               dict(versao=1, modelo='teste', fonte='teste', palavras=_palavras()))
    return jid


def test_validar_decisao_aceita_exemplo_e_rejeita_erros():
    lista = frases.frases(_palavras())
    valida = dict(versao=1, fonte='manual', cortar=[
        dict(frase=1, motivo='take repetido'),
        dict(frase=2, de=1, ate=1, motivo='falso começo'),
    ], pausas=[dict(depois_da_frase=1, tipo='piada')], notas='ok')
    assert roteiro.validar_decisao(valida, lista) is valida

    with pytest.raises(ValueError, match='inexistente'):
        roteiro.validar_decisao(dict(valida, cortar=[dict(frase=99)]), lista)
    with pytest.raises(ValueError, match='maior'):
        roteiro.validar_decisao(dict(valida, cortar=[
            dict(frase=2, de=2, ate=1)]), lista)
    with pytest.raises(ValueError, match='fora da frase'):
        roteiro.validar_decisao(dict(valida, cortar=[
            dict(frase=2, de=1, ate=9)]), lista)
    with pytest.raises(ValueError, match='juntos'):
        roteiro.validar_decisao(dict(valida, cortar=[
            dict(frase=2, de=1)]), lista)
    with pytest.raises(ValueError, match='piada'):
        roteiro.validar_decisao(dict(valida, pausas=[
            dict(depois_da_frase=1, tipo='outro')]), lista)


def test_preparar_grava_roteiro_com_regras_mapa_e_palavras_numeradas(jobs, ready, tmp_path):
    jid = _job_pronto(jobs, ready)
    mapa = tmp_path / 'mapa.txt'
    mapa.write_text('Tese central: planejamento financeiro.', encoding='utf-8')
    texto = roteiro.preparar(jobs, jid, mapa=mapa, log=lambda *_: None)
    assert jobs.path(jid, roteiro.ROTEIRO).is_file()
    assert 'Regras para decidir' in texto
    assert 'Tese central: planejamento financeiro.' in texto
    assert '[1] 0:00.0–0:01.4  eu eu acho que sim.' in texto
    assert '1.1 eu 1.2 eu 1.3 acho' in texto
    assert '[2] 0:03.0–0:03.5  frase final?' in texto
    assert '```json' in texto
    assert 'piada' in texto and 'respiro' in texto


def test_montar_roteiro_marca_cortada_evento_e_mapa_ausente():
    palavras = [
        dict(w='[UH]', s=0.0, e=0.2, corte=False, evento=True),
        dict(w='come', s=0.2, e=0.4, corte=False, evento=False),
        dict(w='ço-', s=0.4, e=0.6, corte=True, evento=False),
        dict(w='fim.', s=0.6, e=0.9, corte=False, evento=False),
    ]
    lista = frases.frases(palavras)
    texto = roteiro.montar_roteiro(palavras, lista)
    assert '(cortada)' in texto and '[evento]' in texto
    assert '1.1 [UH] 1.2 come 1.3 ço- 1.4 fim.' in texto
    assert 'nenhum mapa mental' in texto


def test_decidir_ia_com_cerca_json_grava_decisao(jobs, ready, monkeypatch):
    jid = _job_pronto(jobs, ready)
    resposta = '''```json
{"versao": 1, "fonte": "deepseek",
 "cortar": [{"frase": 2, "de": 1, "ate": 1, "motivo": "falso começo"}],
 "pausas": [{"depois_da_frase": 2, "tipo": "respiro"}], "notas": "ok"}
```'''
    chamada = {}

    def falso_gerar(prompt, modelo=None, timeout=None, executor=None):
        chamada.update(prompt=prompt, modelo=modelo, timeout=timeout, executor=executor)
        return resposta

    monkeypatch.setattr(opencode_cli, 'gerar', falso_gerar)
    decisao = roteiro.decidir_ia(jobs, jid, log=lambda *_: None)
    assert decisao['cortar'][0]['frase'] == 2
    assert chamada['modelo'] == opencode_cli.MODELO_PADRAO
    assert chamada['timeout'] == opencode_cli.TIMEOUT_PADRAO
    assert 'Regras para decidir' in chamada['prompt']
    assert '[1] 0:00.0–0:01.4  eu eu acho que sim.' in chamada['prompt']
    gravada = jobs.read(jid, roteiro.DECISAO)
    assert gravada['fonte'] == 'deepseek'
    assert gravada['pausas'] == [{'depois_da_frase': 2, 'tipo': 'respiro'}]


def test_decidir_ia_sem_cerca_e_com_modelo_explicito(jobs, ready, monkeypatch):
    jid = _job_pronto(jobs, ready)
    resposta = json.dumps(dict(versao=1, fonte='manual', cortar=[
        dict(frase=1, motivo='take repetido')], pausas=[]))
    chamada = {}

    def falso_gerar(prompt, modelo=None, timeout=None, executor=None):
        chamada['modelo'] = modelo
        return resposta

    monkeypatch.setattr(opencode_cli, 'gerar', falso_gerar)
    decisao = roteiro.decidir_ia(jobs, jid, modelo='claude-sonnet', log=lambda *_: None)
    assert chamada['modelo'] == 'claude-sonnet'
    assert decisao['cortar'][0]['frase'] == 1
    assert jobs.read(jid, roteiro.DECISAO)['versao'] == 1


def test_decidir_ia_erro_quando_resposta_nao_e_json_e_nada_e_gravado(
        jobs, ready, monkeypatch):
    jid = _job_pronto(jobs, ready)
    monkeypatch.setattr(opencode_cli, 'gerar', lambda *a, **k: 'não é json')
    with pytest.raises(roteiro.RoteiroErro, match='JSON'):
        roteiro.decidir_ia(jobs, jid, log=lambda *_: None)
    assert not jobs.path(jid, roteiro.DECISAO).exists()


def test_decidir_ia_erro_do_opencode_e_em_portugues_sem_decisao(
        jobs, ready, monkeypatch):
    jid = _job_pronto(jobs, ready)

    def falhar(*args, **kwargs):
        raise opencode_cli.OpenCodeTimeout('O OpenCode demorou demais.')

    monkeypatch.setattr(opencode_cli, 'gerar', falhar)
    with pytest.raises(roteiro.RoteiroErro, match='OpenCode'):
        roteiro.decidir_ia(jobs, jid, log=lambda *_: None)
    assert not jobs.path(jid, roteiro.DECISAO).exists()


def test_decidir_ia_rejeita_id_inexistente_da_ia(jobs, ready, monkeypatch):
    jid = _job_pronto(jobs, ready)
    monkeypatch.setattr(opencode_cli, 'gerar', lambda *a, **k: json.dumps(dict(
        versao=1, fonte='deepseek', cortar=[dict(frase=77)])))
    with pytest.raises(ValueError, match='inexistente'):
        roteiro.decidir_ia(jobs, jid, log=lambda *_: None)
    assert not jobs.path(jid, roteiro.DECISAO).exists()
