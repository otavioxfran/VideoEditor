"""Testes das sugestões automáticas dos moldes R/S/T (RT8: destaques.py + CLI)."""
import json

import pytest

from video_editor.reels import destaques
from video_editor.reels.spec import load_spec


def _spec_com_job(tmp_path, words, cuts=None, corrigir=None, janelas=None, **reel):
    base = tmp_path
    job = base / 'jobs' / 'job1'
    job.mkdir(parents=True, exist_ok=True)
    transcript = {'segments': [{'words': [
        {'text': texto, 'start': s, 'end': e} for texto, s, e in words
    ]}]}
    (job / 'transcript.json').write_text(json.dumps(transcript, ensure_ascii=False),
                                         encoding='utf-8')
    (job / 'edit.json').write_text(json.dumps({'cuts': cuts or []}), encoding='utf-8')
    dados = {
        'jobs': str(base / 'jobs'),
        'gravacoes': {'cam': {'job': 'job1', 'camera': 'camera.mp4', 'offset': 0.0}},
        'reels': [{
            'id': 'S01', 'gravacao': 'cam', 'molde': 'S',
            'gancho': ['LINHA UM'], 'janelas': janelas or [[0.0, 10.0]],
            'cenas': [{'ate': 99, 'tipo': 'rosto'}],
            'corrigir': corrigir or {},
            **reel,
        }],
    }
    path = base / 'spec.json'
    path.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    return load_spec(path), path, job


@pytest.mark.parametrize('entrada, esperado', [
    ('5%', '5%'),
    ('27,91%', '27,91%'),
    ('27.91%', '27,91%'),
    ('5 por cento', '5%'),
    ('5 %', '5%'),
    ('cinco por cento', '5%'),
    ('zero por cento', '0%'),
    ('um por cento', '1%'),
    ('cem por cento', '100%'),
    ('noventa e nove por cento', '99%'),
    ('cento e vinte e quatro por cento', '124%'),
    ('vinte e dois por cento', '22%'),
    ('R$ 3.000', 'R$ 3.000'),
    ('R$ 3.000,50', 'R$ 3.000,50'),
    ('R$ 3,5', 'R$ 3,5'),
    ('R$ 3 mil', 'R$ 3 MIL'),
    ('3 mil', '3 MIL'),
    ('1 milhão', '1 MILHÃO'),
    ('dois milhões', '2 MILHÕES'),
    ('três mil reais', 'R$ 3 MIL'),
    ('R$3.000', 'R$ 3.000'),
    ('10.5 por cento', '10,5%'),
])
def test_normalizacao_de_numeros(entrada, esperado):
    assert destaques.normalizar_numero(entrada) == esperado


@pytest.mark.parametrize('texto', ['canadá', '', 'R$', 'vinte', 'um cara', 'ano 2026'])
def test_normalizacao_ignora_texto_que_nao_e_numero_falado(texto):
    assert destaques.normalizar_numero(texto) is None


def test_sugerir_destaques_janela_1_6s_e_limite_antes_da_proxima():
    palavras = [
        {'t': 'o', 's': 0.0, 'e': 0.1},
        {'t': '5%.', 's': 0.2, 'e': 0.5},
        {'t': 'era', 's': 0.5, 'e': 0.55},
        {'t': '27,91%', 's': 0.6, 'e': 1.0},
        {'t': 'cinco', 's': 3.0, 'e': 3.2},
        {'t': 'por', 's': 3.2, 'e': 3.3},
        {'t': 'cento', 's': 3.3, 'e': 3.5},
        {'t': 'R$', 's': 4.0, 'e': 4.1},
        {'t': '3.000', 's': 4.1, 'e': 4.4},
        {'t': '3', 's': 5.0, 'e': 5.1},
        {'t': 'mil', 's': 5.1, 'e': 5.3},
    ]
    sugestoes = destaques.sugerir_destaques(palavras)
    assert [item['texto'] for item in sugestoes] == [
        '5%', '27,91%', '5%', 'R$ 3.000', '3 MIL']
    assert [item['de'] for item in sugestoes] == [0.2, 0.6, 3.0, 4.0, 5.0]
    # primeira sugestão para em próxima-0,1 (0,6-0,1 = 0,5), não em 0,2+1,6
    assert sugestoes[0]['ate'] == pytest.approx(0.5)
    # duras 1,6 s, mas sem passar da próxima sugestão − 0,1:
    # 27,91% (0,6) para antes de 3,0-0,1=2,9 -> 2,2; 5% (3,0) para em 4,0-0,1=3,9;
    # R$ 3.000 (4,0) para em 5,0-0,1=4,9; 3 MIL (5,0) dura até 6,6
    assert [item['ate'] for item in sugestoes[1:]] == pytest.approx([2.2, 3.9, 4.9, 6.6])


def test_carregar_palavras_usa_transcript_em_cache_sem_transcrever(tmp_path, monkeypatch):
    import video_editor.transcription as transcription

    def nao_transcreva(*args, **kwargs):
        raise AssertionError('não deve transcrever de novo quando há transcript.json')

    monkeypatch.setattr(transcription, 'transcribe', nao_transcreva)
    spec, _, _ = _spec_com_job(
        tmp_path,
        [('Boste', 0.2, 0.5), ('cortada', 1.1, 1.4), ('depois', 5.2, 5.6)],
        cuts=[{'start': 1.0, 'end': 1.5}],
        corrigir={'Boste': 'Bostil'},
        janelas=[[0.0, 2.0], [5.0, 7.0]],
    )
    reel = spec.reels[0]
    palavras = destaques.carregar_palavras(spec, reel)
    assert [p['t'] for p in palavras] == ['Bostil', 'depois']
    assert palavras[0]['s'] == pytest.approx(0.2)
    # a 1ª janela vira (0,1.0)+(1.5,2.0) = 1.5 s; a palavra em 5.2 entra 0.2 s depois -> 1.7
    assert palavras[1]['s'] == pytest.approx(1.7)
    resultado = destaques.sugerir(spec, reel)
    assert [p['t'] for p in resultado['palavras']] == ['Bostil', 'depois']
    assert resultado['cortes'] == pytest.approx([0.2, 1.7])
    assert resultado['destaques'] == []
    assert resultado['figurinhas'] == []


def test_chaves_sem_acento_sem_caixa_e_plural_simples():
    palavras = [
        {'t': 'No', 's': 0.0, 'e': 0.1},
        {'t': 'Canadá,', 's': 0.5, 'e': 0.9},
        {'t': 'os', 's': 1.0, 'e': 1.1},
        {'t': 'canadenses', 's': 1.2, 'e': 1.5},
        {'t': 'Brasil', 's': 2.0, 'e': 2.2},
    ]
    chaves = {
        'canada': 'midias/canada.jpg',
        'CANADENSE': 'midias/canadense.jpg',
        'brasil': 'midias/brasil.jpg',
        'inexistente': 'midias/x.jpg',
    }
    figurinhas = destaques.sugerir_figurinhas(palavras, chaves)
    assert figurinhas == [
        {'de': pytest.approx(0.45), 'ate': pytest.approx(1.85),
         'midia': 'midias/canada.jpg'},
        {'de': pytest.approx(1.15), 'ate': pytest.approx(2.55),
         'midia': 'midias/canadense.jpg'},
        {'de': pytest.approx(1.95), 'ate': pytest.approx(3.35),
         'midia': 'midias/brasil.jpg'},
    ]


def test_cli_reels_sugerir_imprime_json_com_chaves(tmp_path, capsys):
    spec, path, _ = _spec_com_job(
        tmp_path,
        [('Canadá', 0.5, 0.9), ('paga', 1.0, 1.2), ('5', 1.4, 1.5),
         ('por', 1.5, 1.6), ('cento', 1.6, 1.8)],
    )
    chaves = tmp_path / 'chaves.json'
    chaves.write_text(json.dumps({'canadá': 'midias/canada.jpg'}),
                      encoding='utf-8')
    codigo = destaques.run(str(path), only='S01', chaves_path=str(chaves))
    assert codigo == 0
    saida = capsys.readouterr()
    assert saida.err == ''
    dados = json.loads(saida.out)
    assert set(dados) == {'palavras', 'destaques', 'figurinhas', 'cortes'}
    assert dados['palavras'][0] == {'t': 'Canadá', 's': 0.5, 'e': 0.9}
    assert dados['destaques'] == [
        {'de': 1.4, 'ate': pytest.approx(3.0), 'texto': '5%'}]
    assert dados['figurinhas'] == [
        {'de': pytest.approx(0.45), 'ate': pytest.approx(1.85),
         'midia': 'midias/canada.jpg'}]
    assert dados['cortes'] == pytest.approx([0.5, 1.0, 1.4, 1.5, 1.6])


def test_cli_reels_sugerir_erro_em_spec_ou_reel_inexistente(tmp_path, capsys):
    spec, path, _ = _spec_com_job(tmp_path, [('a', 0.1, 0.2)])
    assert destaques.run(str(path), only='NAO') == 2
    assert 'Erro:' in capsys.readouterr().err
    assert destaques.run(str(tmp_path / 'nao-existe.json'), only='S01') == 2
    assert 'Erro:' in capsys.readouterr().err
