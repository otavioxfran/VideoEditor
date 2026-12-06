import json
import sys

import pytest

import cli
from video_editor.export.chapters import converter, formatar, validar
from video_editor.timeline import build_timeline


def test_corte_antes_desloca_marcas_para_tempo_exportado():
    timeline = build_timeline(120, [{'start': 10, 'end': 25}])
    marcas = [
        {'t': 0.0, 'titulo': 'Abertura'},
        {'t': 40.0, 'titulo': 'Desenvolvimento'},
        {'t': 98.0, 'titulo': 'Conclusão'},
    ]
    convertidos = converter(marcas, timeline)
    validados, avisos = validar(convertidos, duracao=timeline['duration'])
    assert avisos == []
    assert [c['t'] for c in validados] == [0.0, 25.0, 83.0]
    assert formatar(validados) == (
        '0:00 Abertura\n'
        '0:25 Desenvolvimento\n'
        '1:23 Conclusão'
    )


def test_corte_por_cima_da_marca_usa_comeco_do_proximo_trecho_mantido():
    timeline = build_timeline(120, [{'start': 30, 'end': 50}])
    marcas = [
        {'t': 0.0, 'titulo': 'Abertura'},
        {'t': 40.0, 'titulo': 'Ponto principal'},
        {'t': 90.0, 'titulo': 'Fechamento'},
    ]
    convertidos = converter(marcas, timeline)
    validados, avisos = validar(convertidos, duracao=timeline['duration'])
    assert avisos == []
    assert [c['t'] for c in validados] == [0.0, 30.0, 70.0]
    assert formatar(validados) == (
        '0:00 Abertura\n'
        '0:30 Ponto principal\n'
        '1:10 Fechamento'
    )


def test_video_com_mais_de_uma_hora_formata_horas_e_minutos_sem_zero_a_esquerda():
    timeline = build_timeline(4500, [{'start': 100, 'end': 200}])
    marcas = [
        {'t': 0.0, 'titulo': 'Introdução'},
        {'t': 83.0, 'titulo': 'Contexto'},
        {'t': 3823.0, 'titulo': 'Encerramento'},
    ]
    convertidos = converter(marcas, timeline)
    validados, avisos = validar(convertidos, duracao=timeline['duration'])
    assert avisos == []
    assert formatar(validados) == (
        '0:00 Introdução\n'
        '1:23 Contexto\n'
        '1:02:03 Encerramento'
    )


def test_primeiro_capitulo_diferente_de_zero_e_forcado_para_zero_com_aviso():
    timeline = build_timeline(120, [])
    marcas = [
        {'t': 12.5, 'titulo': 'Quem paga a conta'},
        {'t': 45.0, 'titulo': 'Segunda parte'},
        {'t': 90.0, 'titulo': 'Fim'},
    ]
    convertidos = converter(marcas, timeline)
    validados, avisos = validar(convertidos, duracao=timeline['duration'])
    assert validados[0]['t'] == 0.0
    assert len(avisos) == 1
    assert '0:00' in avisos[0]
    assert formatar(validados).startswith('0:00 Quem paga a conta\n')


def test_capitulo_curto_demais_rejeitado():
    timeline = build_timeline(90, [{'start': 15, 'end': 28}])
    marcas = [
        {'t': 0.0, 'titulo': 'Abertura'},
        {'t': 10.0, 'titulo': 'Rápido'},
        {'t': 30.0, 'titulo': 'Restante'},
    ]
    convertidos = converter(marcas, timeline)
    # No bruto eram 20 s entre 10 e 30; depois do corte [15, 28], sobram 7 s.
    with pytest.raises(ValueError, match='10 s'):
        validar(convertidos, duracao=timeline['duration'])


def test_ultimo_capitulo_curto_demais_rejeitado():
    capitulos = [
        {'t': 0.0, 'titulo': 'Abertura'},
        {'t': 20.0, 'titulo': 'Meio'},
        {'t': 45.0, 'titulo': 'Final'},
    ]
    with pytest.raises(ValueError, match='10 s'):
        validar(capitulos, duracao=52.0)


def test_menos_de_tres_capitulos_rejeitado():
    with pytest.raises(ValueError, match='3 capítulos'):
        validar(
            [{'t': 0.0, 'titulo': 'Abertura'}, {'t': 30.0, 'titulo': 'Fim'}],
            duracao=60.0,
        )


def test_titulo_vazio_rejeitado():
    capitulos = [
        {'t': 0.0, 'titulo': 'Abertura'},
        {'t': 20.0, 'titulo': '   '},
        {'t': 40.0, 'titulo': 'Fim'},
    ]
    with pytest.raises(ValueError, match='título vazio'):
        validar(capitulos, duracao=60.0)


def test_ordem_nao_crescente_rejeitada():
    capitulos = [
        {'t': 0.0, 'titulo': 'Abertura'},
        {'t': 40.0, 'titulo': 'Depois'},
        {'t': 20.0, 'titulo': 'Antes'},
    ]
    with pytest.raises(ValueError, match='ordem crescente'):
        validar(capitulos, duracao=80.0)


def test_duas_marcas_no_mesmo_corte_falham_validacao():
    timeline = build_timeline(100, [{'start': 20, 'end': 40}])
    marcas = [
        {'t': 0.0, 'titulo': 'Abertura'},
        {'t': 25.0, 'titulo': 'Marca A'},
        {'t': 35.0, 'titulo': 'Marca B'},
    ]
    convertidos = converter(marcas, timeline)
    with pytest.raises(ValueError, match='ordem crescente'):
        validar(convertidos, duracao=timeline['duration'])


def test_cli_capitulos_sucesso_e_aviso_de_primeiro_capitulo(
    jobs, ready, tmp_path, monkeypatch, capsys
):
    job = ready(duration=120)
    edit = jobs.read(job['job_id'], 'edit.json')
    edit['cuts'] = [{'start': 20, 'end': 30, 'origin': 'manual', 'kind': 'manual'}]
    edit['revision'] = 2
    jobs.write(job['job_id'], 'edit.json', edit)

    marcas_path = tmp_path / 'marcas.json'
    marcas_path.write_text(
        json.dumps([
            {'t': 12.5, 'titulo': 'Quem paga a conta'},
            {'t': 50.0, 'titulo': 'Virada'},
            {'t': 90.0, 'titulo': 'Encerramento'},
        ]),
        encoding='utf-8',
    )

    monkeypatch.setattr(cli.app.state, 'jobs', jobs)
    monkeypatch.setattr(
        sys, 'argv',
        ['cli.py', 'capitulos', job['job_id'], str(marcas_path), '--revision', '2'],
    )
    cli.main()

    captured = capsys.readouterr()
    assert '0:00' in captured.err
    assert captured.out.strip() == (
        '0:00 Quem paga a conta\n'
        '0:40 Virada\n'
        '1:20 Encerramento'
    )


def test_cli_capitulos_sai_com_codigo_1_em_revisao_divergente_ou_invalido(
    jobs, ready, tmp_path, monkeypatch, capsys
):
    job = ready(duration=90)
    marcas_path = tmp_path / 'marcas.json'
    marcas_path.write_text(
        json.dumps([
            {'t': 0.0, 'titulo': 'Um'},
            {'t': 20.0, 'titulo': 'Dois'},
        ]),
        encoding='utf-8',
    )

    monkeypatch.setattr(cli.app.state, 'jobs', jobs)
    monkeypatch.setattr(
        sys, 'argv',
        ['cli.py', 'capitulos', job['job_id'], str(marcas_path)],
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert '3 capítulos' in capsys.readouterr().err

    marcas_path.write_text(
        json.dumps([
            {'t': 0.0, 'titulo': 'Um'},
            {'t': 20.0, 'titulo': 'Dois'},
            {'t': 50.0, 'titulo': 'Três'},
        ]),
        encoding='utf-8',
    )
    monkeypatch.setattr(
        sys, 'argv',
        ['cli.py', 'capitulos', job['job_id'], str(marcas_path), '--revision', '99'],
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert 'edição mudou' in capsys.readouterr().err.lower()
