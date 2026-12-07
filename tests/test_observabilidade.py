"""Métricas por etapa: gravação, aninhamento, falhas, agregação e CLI."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from video_editor import observabilidade as obs

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def metricas_isoladas(tmp_path, monkeypatch):
    monkeypatch.setattr(obs, 'JOBS_DIR', tmp_path / 'jobs')
    monkeypatch.setattr(obs, 'SEM_JOB', tmp_path / 'sem-job' / 'metricas.jsonl')
    obs.novo_run()


def _job(root, job_id='abc', nome='Teste', duracao=600):
    pasta = root / job_id
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / 'job.json').write_text(json.dumps(
        dict(job_id=job_id, name=nome, media=dict(duration=duracao))), encoding='utf-8')
    return pasta


def _linha(pasta, run, inicio, etapa, seg, **extra):
    with (pasta / obs.ARQUIVO).open('a', encoding='utf-8') as arquivo:
        arquivo.write(json.dumps(dict(
            etapa=etapa, inicio=inicio, seg=seg, cpu_seg=seg / 2, mem_mb=10.0,
            ok=True, erro=None, extra=extra, run=run), ensure_ascii=False) + '\n')


def _iso(segundos):
    return (datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
            + timedelta(seconds=segundos)).isoformat()


def test_grava_uma_linha_com_os_campos_e_extra(tmp_path):
    with obs.etapa('teste', job_id='abc', detalhe=3):
        pass
    caminho = tmp_path / 'jobs' / 'abc' / obs.ARQUIVO
    linha = json.loads(caminho.read_text(encoding='utf-8').strip())
    for campo in ('etapa', 'inicio', 'seg', 'cpu_seg', 'mem_mb', 'ok', 'erro', 'extra'):
        assert campo in linha
    assert linha['etapa'] == 'teste'
    assert linha['ok'] is True and linha['erro'] is None
    assert linha['extra']['detalhe'] == 3 and linha['extra']['run']
    assert 'run' not in linha
    assert linha['seg'] >= 0 and linha['cpu_seg'] >= 0
    assert isinstance(linha['mem_mb'], (int, float)) and linha['mem_mb'] >= 0


def test_sem_job_grava_no_caminho_do_usuario(tmp_path):
    with obs.etapa('sem job'):
        pass
    assert obs.SEM_JOB.is_file()
    linha = json.loads(obs.SEM_JOB.read_text(encoding='utf-8').strip())
    assert linha['etapa'] == 'sem job' and linha['ok'] is True


def test_aninhamento_vira_pai_filho_e_compartilha_o_run(tmp_path):
    with obs.etapa('pai', job_id='abc'):
        with obs.etapa('filho', job_id='abc'):
            pass
    linhas = obs.ler_metricas(tmp_path / 'jobs' / 'abc' / obs.ARQUIVO)
    assert {linha['etapa'] for linha in linhas} == {'pai', 'pai/filho'}
    assert len({linha['extra']['run'] for linha in linhas}) == 1


def test_decorador_mede_a_funcao(tmp_path):
    @obs.etapa('decorada', job_id='abc')
    def somar(a, b):
        return a + b

    assert somar(2, 3) == 5
    linha = json.loads((tmp_path / 'jobs' / 'abc' / obs.ARQUIVO)
                       .read_text(encoding='utf-8').strip())
    assert linha['etapa'] == 'decorada' and linha['ok'] is True


def test_erro_dentro_da_etapa_grava_ok_false_e_repropaga(tmp_path):
    with pytest.raises(RuntimeError, match='quebrou'):
        with obs.etapa('falha', job_id='abc'):
            raise RuntimeError('quebrou')
    linha = json.loads((tmp_path / 'jobs' / 'abc' / obs.ARQUIVO)
                       .read_text(encoding='utf-8').strip())
    assert linha['ok'] is False
    assert 'RuntimeError' in linha['erro'] and 'quebrou' in linha['erro']


def test_falha_de_disco_nao_derruba_a_etapa(tmp_path, monkeypatch):
    raiz = tmp_path / 'jobs'
    raiz.mkdir()
    (raiz / 'abc').write_text('não é uma pasta', encoding='utf-8')
    monkeypatch.setattr(obs, 'JOBS_DIR', raiz)
    with obs.etapa('sem disco', job_id='abc'):
        valor = 42
    assert valor == 42
    assert not (raiz / 'abc' / obs.ARQUIVO).exists()


def test_relatorio_agrega_ultimo_run_e_compara_com_a_mediana(tmp_path):
    pasta = _job(tmp_path, 'abc', duracao=600)
    _linha(pasta, 'r1', _iso(0), 'export', 140)
    _linha(pasta, 'r2', _iso(60), 'export', 120)
    _linha(pasta, 'r3', _iso(120), 'transcrição', 10)
    _linha(pasta, 'r3', _iso(121), 'export', 100)

    valor = obs.relatorio(tmp_path, job_id='abc')
    resumo = valor['jobs'][0]
    assert resumo['run'] == 'r3'
    etapas = {item['etapa']: item['seg'] for item in resumo['etapas']}
    assert etapas == {'transcrição': 10, 'export': 100}
    assert resumo['mais_lenta'] == {'etapa': 'export', 'seg': 100}
    assert resumo['processamento_seg'] == 110
    assert resumo['seg_por_minuto'] == pytest.approx(11.0)
    comparacao = next(item for item in resumo['comparacoes'] if item['etapa'] == 'export')
    assert comparacao['mediana'] == 130 and comparacao['runs'] == 2
    assert '23% mais rápido que a mediana' in comparacao['texto']
    assert 'export 100 s' in comparacao['texto']


def test_relatorio_usa_o_historico_de_job_e_export(tmp_path):
    pasta = _job(tmp_path, 'abc', duracao=300)
    info = json.loads((pasta / 'job.json').read_text(encoding='utf-8'))
    info['timings'] = dict(media=1, asr=60, analysis=5)
    info['created_at'] = _iso(0)
    info['updated_at'] = _iso(70)
    (pasta / 'job.json').write_text(json.dumps(info), encoding='utf-8')

    valor = obs.relatorio(tmp_path, job_id='abc')
    resumo = valor['jobs'][0]
    nomes = {item['etapa']: item['seg'] for item in resumo['etapas']}
    assert nomes['transcrição'] == 60 and nomes['análise'] == 5
    assert resumo['origem'] == 'job.json'

    export = pasta / 'exports' / 'r1'
    export.mkdir(parents=True)
    (export / 'export.json').write_text(json.dumps(dict(
        render_id='r1', state='complete', revision=1, render_batches=2,
        created_at=_iso(100), completed_at=_iso(220),
        media=dict(duration=280))), encoding='utf-8')
    valor = obs.relatorio(tmp_path, job_id='abc')
    resumo = valor['jobs'][0]
    assert resumo['origem'] == 'export.json'
    assert resumo['etapas'][0]['etapa'] == 'export'
    assert resumo['etapas'][0]['seg'] == pytest.approx(120)


def test_relatorio_limita_os_jobs_mais_recentes(tmp_path):
    antigo = _job(tmp_path, 'antigo', nome='Antigo')
    novo = _job(tmp_path, 'novo', nome='Novo')
    _linha(antigo, 'r1', _iso(0), 'export', 10)
    _linha(novo, 'r1', _iso(100), 'export', 10)
    valor = obs.relatorio(tmp_path, ultimos=1)
    assert [job['job_id'] for job in valor['jobs']] == ['novo']


def test_cli_desempenho_json_e_texto(tmp_path):
    pasta = _job(tmp_path / 'jobs', 'abc', nome='Cli', duracao=120)
    _linha(pasta, 'r1', _iso(0), 'export', 60)
    env = dict(os.environ, JOBS_DIR=str(tmp_path / 'jobs'))
    executavel = sys.executable

    json_out = subprocess.run(
        [executavel, 'cli.py', 'desempenho', '--json'], cwd=RAIZ, env=env,
        capture_output=True, text=True, encoding='utf-8', timeout=120,
    )
    assert json_out.returncode == 0, json_out.stderr
    valor = json.loads(json_out.stdout)
    assert valor['jobs'][0]['job_id'] == 'abc'
    assert valor['jobs'][0]['etapas'][0]['seg'] == pytest.approx(60)

    texto = subprocess.run(
        [executavel, 'cli.py', 'desempenho'], cwd=RAIZ, env=env,
        capture_output=True, text=True, encoding='utf-8', timeout=120,
    )
    assert texto.returncode == 0, texto.stderr
    assert 'mais lenta: export' in texto.stdout
    assert 'por minuto de vídeo' in texto.stdout
