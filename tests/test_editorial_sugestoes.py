import json

import pytest

from video_editor import storage
from video_editor.editorial import sugestoes
from video_editor.transcription import normalize


def _segments(textos=None):
    textos = textos or [
        'O Brasil não cresce há 40 anos.',
        'A produtividade está parada desde 1980.',
        'Coisa que ninguém nunca te contou no Instagram.',
        'A produtividade está parada desde 1980.',
        'Minha mãe é de 1980 e ri disso.',
    ]
    resultado, t = [], 1.0
    for texto in textos:
        palavras = []
        for token in texto.split():
            palavras.append(dict(word=token, start=round(t, 2), end=round(t + .3, 2)))
            t += .35
        resultado.append(dict(start=palavras[0]['start'], end=palavras[-1]['end'],
                              text=texto, words=palavras))
        t += 1.2
    return resultado


def _transcript(textos=None):
    return normalize(_segments(textos), {})


def _roteiro(tmp_path, itens, nome='roteiro.json', formato='json'):
    path = tmp_path / nome
    if formato == 'json':
        path.write_text(json.dumps(itens, ensure_ascii=False), encoding='utf-8')
    else:
        path.write_text('\n'.join(itens) + '\n', encoding='utf-8')
    return path


def _config(tmp_path, provider='opencode'):
    path = tmp_path / 'provider.json'
    storage.write(path, dict(provider=provider, enabled=False))
    return path


def test_validate_anchors_cuts_to_sentence_boundaries_and_rejects_bad_items():
    transcript = _transcript()
    segments = transcript['segments']
    roteiro = dict(itens=['O Brasil não cresce', 'Produtividade parada'])
    raw = dict(sugestoes=[
        dict(first_id='s1', last_id='s1', tipo='digressao', confianca=.9),
        dict(first_id='s9', last_id='s9', tipo='digressao', confianca=.9),          # id inexistente
        dict(first_id='s3', last_id='s2', tipo='digressao', confianca=.9),          # invertido
        dict(first_id='s4', last_id='s4', tipo='humor', confianca=.9),              # tipo inválido
        dict(first_id='s2', last_id='s2', tipo='digressao', humor=True, confianca=.99),
        dict(first_id='s3', last_id='s4', tipo='digressao', confianca=.4),          # sobrepõe
        dict(first_id='s3', last_id='s3', tipo='digressao', confianca=.8),
        dict(first_id='s5', last_id='s5', tipo='fora_do_roteiro', confianca=.7),
    ])

    itens = sugestoes.validate(raw, segments, 60, roteiro)

    assert [(i['inicio'], i['fim']) for i in itens] == sorted(
        (i['inicio'], i['fim']) for i in itens
    )
    assert [i['tipo'] for i in itens] == ['digressao', 'digressao', 'fora_do_roteiro']
    terceiro = itens[1]
    assert terceiro['texto'] == segments[2]['text']
    assert terceiro['inicio'] >= segments[1]['end']
    assert terceiro['inicio'] <= segments[2]['words'][0]['start']
    assert terceiro['fim'] < segments[3]['words'][0]['start']
    assert all(w['end'] <= terceiro['fim'] for w in segments[2]['words'])
    assert set(terceiro) == {'inicio', 'fim', 'tipo', 'texto', 'motivo', 'confianca'}
    # O item marcado como humor (mesmo com confiança maior) não existe na saída.
    assert all(i['tipo'] != 'humor' for i in itens)
    assert not any(i['texto'] == segments[1]['text'] for i in itens)


def test_fora_do_roteiro_requires_a_script():
    segments = _transcript()['segments']
    raw = dict(sugestoes=[
        dict(first_id='s2', last_id='s2', tipo='fora_do_roteiro', confianca=.9),
    ])
    assert sugestoes.validate(raw, segments, 60) == []
    assert sugestoes.validate(raw, segments, 60, dict(itens=['gancho'])) != []


def test_suggestions_never_exceed_a_share_of_the_video():
    segments = _transcript()['segments']
    raw = dict(sugestoes=[
        dict(first_id='s1', last_id='s5', tipo='digressao', confianca=.9),
    ])
    assert sugestoes.validate(raw, segments, 20) == []


def test_validate_rejects_malformed_payload():
    with pytest.raises(ValueError):
        sugestoes.validate(['não', 'é', 'dict'], [], 10)
    with pytest.raises(ValueError):
        sugestoes.validate(dict(sugestoes='não é lista'), [], 10)


def test_prompt_instructs_humor_preservation_and_json_output():
    segments = _transcript()['segments']
    texto = sugestoes.prompt(segments, 'persona do canal')
    assert 'Humor' in texto and 'NUNCA' in texto
    assert '"humor":false' in texto
    assert '"sugestoes"' in texto
    assert '[s2]' in texto


def test_prompt_asks_about_the_planned_script_only_when_given():
    segments = _transcript()['segments']
    sem = sugestoes.prompt(segments, 'persona')
    com = sugestoes.prompt(segments, 'persona', dict(itens=[
        'Gancho: o Brasil parou', 'Miolo: produtividade',
    ]))
    assert 'falado fora do planejado e não é humor' not in sem
    assert 'falado duas vezes' not in sem
    assert 'falado fora do planejado e não é humor' in com
    assert 'falado duas vezes' in com
    assert 'Miolo: produtividade' in com


def test_script_accepts_plain_text_and_creator_os_json(tmp_path):
    texto = _roteiro(tmp_path, ['Gancho forte', 'Miolo', 'Fechamento'], 'r.txt', 'text')
    assert sugestoes.ler_roteiro(texto)['itens'] == ['Gancho forte', 'Miolo', 'Fechamento']

    lista = _roteiro(tmp_path, ['Um', 'Dois'], 'lista.json')
    assert sugestoes.ler_roteiro(lista)['itens'] == ['Um', 'Dois']

    objetos = _roteiro(tmp_path, [
        dict(titulo='Gancho', texto='A pergunta inicial'),
        dict(titulo='Miolo', texto='A tese e o dado'),
    ], 'objetos.json')
    assert sugestoes.ler_roteiro(objetos)['itens'] == [
        'Gancho: A pergunta inicial', 'Miolo: A tese e o dado',
    ]

    creator = _roteiro(tmp_path, dict(blocos=[
        dict(titulo='Gancho', texto='A pergunta inicial'),
        dict(titulo='Miolo', texto='A tese e o dado'),
    ]), 'creator.json')
    assert sugestoes.ler_roteiro(creator)['itens'] == [
        'Gancho: A pergunta inicial', 'Miolo: A tese e o dado',
    ]


def test_script_json_without_topics_is_rejected(tmp_path):
    path = _roteiro(tmp_path, dict(outra_coisa='nada'), 'vazio.json')
    with pytest.raises(ValueError, match='sem tópicos'):
        sugestoes.ler_roteiro(path)


def test_cache_is_keyed_by_transcript_script_and_model(jobs, ready, tmp_path):
    job = ready(segments=_segments())
    transcript = jobs.read(job['job_id'], 'transcript.json')
    config = _config(tmp_path)
    primeiro = _roteiro(tmp_path, ['Gancho', 'Miolo'], 'um.json')
    segundo = _roteiro(tmp_path, ['Outro gancho'], 'dois.json')
    chamadas = []

    def gerador(prompt):
        chamadas.append(prompt)
        return dict(sugestoes=[
            dict(first_id='s2', last_id='s2', tipo='digressao', confianca=.8),
        ])

    valor = sugestoes.analisar(
        jobs, job['job_id'], transcript, 60, config, roteiro=primeiro, gerador=gerador,
    )
    assert len(chamadas) == 1
    assert valor['sugestoes'][0]['tipo'] == 'digressao'
    assert jobs.read(job['job_id'], 'editorial/sugestoes.json')['sugestoes'] == valor['sugestoes']

    sugestoes.analisar(
        jobs, job['job_id'], transcript, 60, config, roteiro=primeiro, gerador=gerador,
    )
    assert len(chamadas) == 1  # cache: mesmo transcript + roteiro + modelo

    sugestoes.analisar(
        jobs, job['job_id'], transcript, 60, config, roteiro=segundo, gerador=gerador,
    )
    assert len(chamadas) == 2  # roteiro diferente

    sugestoes.analisar(
        jobs, job['job_id'], transcript, 60, config, roteiro=primeiro,
        refazer=True, gerador=gerador,
    )
    assert len(chamadas) == 3  # --refazer ignora o cache

    outro_modelo = _config(tmp_path, provider='gemini-free')
    sugestoes.analisar(
        jobs, job['job_id'], transcript, 60, outro_modelo, roteiro=primeiro, gerador=gerador,
    )
    assert len(chamadas) == 4  # modelo/provider diferente


def test_analysis_never_touches_the_edit(jobs, ready, tmp_path):
    job = ready(segments=_segments())
    transcript = jobs.read(job['job_id'], 'transcript.json')
    antes = jobs.read(job['job_id'], 'edit.json')
    config = _config(tmp_path)

    sugestoes.analisar(
        jobs, job['job_id'], transcript, 60, config,
        roteiro=dict(itens=['Gancho', 'Miolo']),
        gerador=lambda prompt: dict(sugestoes=[
            dict(first_id='s2', last_id='s2', tipo='digressao', confianca=.8),
        ]),
    )

    assert jobs.read(job['job_id'], 'edit.json') == antes
    assert jobs.path(job['job_id'], 'editorial/sugestoes.json').is_file()


def test_analysis_uses_the_configured_provider_without_injection(jobs, ready, tmp_path, monkeypatch):
    from video_editor.editorial import opencode_cli

    job = ready(segments=_segments())
    transcript = jobs.read(job['job_id'], 'transcript.json')
    config = _config(tmp_path)
    prompts = []

    def gerar(texto):
        prompts.append(texto)
        return '{"sugestoes":[{"first_id":"s2","last_id":"s2",' \
               '"tipo":"digressao","motivo":"desvio","confianca":0.8}]}'

    monkeypatch.setenv('VIDEO_EDITOR_EDITORIAL', 'opencode')
    monkeypatch.setattr(opencode_cli, 'gerar', gerar)

    value = sugestoes.analisar(jobs, job['job_id'], transcript, 60, config)

    assert len(prompts) == 1
    assert '[s2]' in prompts[0] and 'TRANSCRIÇÃO' in prompts[0]
    assert value['sugestoes'][0]['tipo'] == 'digressao'


def test_no_video_le_so_o_que_ficou_na_edicao():
    from video_editor.editorial.sugestoes import no_video
    tr = dict(segments=[
        dict(id=0, start=0.0, end=2.0, text='a b', words=[dict(word='a', start=0.0, end=1.0),
                                                           dict(word='b', start=1.0, end=2.0)]),
        dict(id=1, start=5.0, end=6.0, text='c', words=[dict(word='c', start=5.0, end=6.0)]),
    ])
    out = no_video(tr, [(0.0, 1.2)])
    assert [s['id'] for s in out['segments']] == [0]
    assert [w['word'] for w in out['segments'][0]['words']] == ['a']
    assert no_video(tr, None) is tr
