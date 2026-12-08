"""Testes da etapa `imagens` no `produzir` (rápidos com mocks + slow com FFmpeg)."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from video_editor import media
from video_editor.auditoria import resolver
from video_editor.finishing import models, render as finishing_render, suggest
from video_editor.producao import core
from video_editor.producao.spec import ETAPAS, SpecError, load_spec
from video_editor.timeline import build_timeline, digest


def _escrever_spec(tmp_path, dados):
    caminho = tmp_path / 'spec.json'
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    return caminho


def _preparar_job(tmp_path, job_id='abc123', duracao_fonte=100.0, revisao=1, export_id='exp1'):
    job_dir = tmp_path / 'jobs' / job_id
    (job_dir / 'exports' / export_id).mkdir(parents=True, exist_ok=True)
    transcript = {
        'segments': [
            {
                'id': 0,
                'start': 0.0,
                'end': duracao_fonte,
                'text': 'teste',
                'words': [{'text': 'teste', 'start': 1.0, 'end': 1.5}],
            }
        ]
    }
    (job_dir / 'job.json').write_text(
        json.dumps({
            'job_id': job_id,
            'source': {'path': str(tmp_path / 'raw.mp4')},
            'media': {'duration': duracao_fonte, 'fps': 30.0},
        }),
        encoding='utf-8',
    )
    (job_dir / 'transcript.json').write_text(json.dumps(transcript), encoding='utf-8')
    (job_dir / 'suggestions.json').write_text(
        json.dumps({'schema': 1, 'suggestions': []}), encoding='utf-8'
    )
    (job_dir / 'edit.json').write_text(
        json.dumps({
            'schema': 1,
            'revision': revisao,
            'transcript_hash': digest(transcript),
            'cuts': [],
            'protected': [],
            'markers': [],
            'undo': [],
            'history': [],
        }),
        encoding='utf-8',
    )
    tl = build_timeline(duracao_fonte, [], 30.0)
    (job_dir / 'exports' / export_id / 'export.json').write_text(
        json.dumps({'render_id': export_id, 'state': 'complete', 'revision': revisao}),
        encoding='utf-8',
    )
    (job_dir / 'exports' / export_id / 'snapshot.json').write_text(
        json.dumps({'revision': revisao, 'timeline': tl}),
        encoding='utf-8',
    )
    (job_dir / 'exports' / export_id / 'video.mp4').write_bytes(b'export-falso')
    return job_dir


def _acoes_ate_acabar(final_bytes=b'final-sem-camadas'):
    def ok(_ctx, _video, _estado):
        return {}

    def acabar(ctx, video, _estado):
        final = ctx.out / f'{video.nome}-final.mp4'
        final.write_bytes(final_bytes)
        return {
            'resultado': {'duracao_s': 106.5},
            'artefatos': {'final': str(final)},
        }

    return {
        'processar': ok,
        'tropecos': ok,
        'exportar': ok,
        'acabar': acabar,
        'imagens': core.acao_imagens,
        'auditar': ok,
        'thumbs': ok,
    }


def _rodar(tmp_path, spec_path, acoes, **extra):
    out = extra.pop('out', tmp_path / 'saida')
    extra.setdefault('jobs_dir', str(tmp_path / 'jobs'))
    return core.executar(
        str(spec_path), out=str(out), acoes=acoes,
        log=lambda *_args, **_kwargs: None, **extra,
    )


# ---- SPEC -----------------------------------------------------------------

def test_spec_campos_imagens_e_etapas(tmp_path):
    assert ETAPAS.index('acabar') + 1 == ETAPAS.index('imagens')
    assert ETAPAS.index('imagens') + 1 == ETAPAS.index('auditar')

    spec = load_spec(_escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    }))
    video = spec.videos[0]
    assert video.imagens == 'auto'
    assert video.imagens_biblioteca_web is False
    assert video.imagens_som == 'auto'

    for modo in ('auto', 'revisar', 'nao'):
        s = load_spec(_escrever_spec(tmp_path, {
            'videos': [{
                'nome': 'v', 'job': 'abc123',
                'imagens': modo,
                'imagens_biblioteca_web': True,
                'imagens_som': 'nenhum',
            }],
        }))
        assert s.videos[0].imagens == modo
        assert s.videos[0].imagens_biblioteca_web is True
        assert s.videos[0].imagens_som == 'nenhum'

    spec_sons = load_spec(_escrever_spec(tmp_path, {
        'sons': {'mapa': {'imagem': 'whoosh'}, 'max_especiais': 3, 'volume_db': -26.0},
        'videos': [{'nome': 'v', 'job': 'abc123', 'imagens_som': True}],
    }))
    assert spec_sons.videos[0].imagens_som == 'auto'
    assert spec_sons.config_sons(spec_sons.videos[0]) == {
        'mapa': {'imagem': 'whoosh'},
        'max_especiais': 3,
        'volume_db': -26.0,
    }

    with pytest.raises(SpecError) as erro:
        load_spec(_escrever_spec(tmp_path, {
            'videos': [{'nome': 'v', 'job': 'abc123', 'imagens': 'talvez'}],
        }))
    assert 'imagens' in str(erro.value)


# ---- política auto --------------------------------------------------------

def test_politica_auto_espacamento_45s_teto_8_e_termo_repetido_90s():
    items = []
    # Mesmo termo repetido em 10 s, 60 s (< 90 s) e 105 s (>= 90 s).
    items.append({
        'id': 'p1', 'kind': 'overlay', 'start': 10.0, 'end': 13.0,
        'payload': {'image': 'python.png', 'mode': 'badge'},
        'asset_id': 'python', 'reason': "Menção a 'python' na fala.",
    })
    items.append({
        'id': 'p2', 'kind': 'overlay', 'start': 60.0, 'end': 63.0,
        'payload': {'image': 'python.png', 'mode': 'badge'},
        'asset_id': 'python', 'reason': "Menção a 'python' na fala.",
    })
    items.append({
        'id': 'p3', 'kind': 'overlay', 'start': 105.0, 'end': 108.0,
        'payload': {'image': 'python.png', 'mode': 'badge'},
        'asset_id': 'python', 'reason': "Menção a 'python' na fala.",
    })
    # Termo muito próximo de p1 (30 s < 45 s) deve ser ignorado.
    items.append({
        'id': 'perto', 'kind': 'overlay', 'start': 40.0, 'end': 42.0,
        'payload': {'image': 'perto.png', 'mode': 'badge'},
        'asset_id': 'perto', 'reason': "Menção a 'perto' na fala.",
    })
    # Card, banner e cover de tela indevida não são menções.
    items.append({
        'id': 'card1', 'kind': 'card', 'start': 155.0, 'end': 159.0,
        'payload': {'label': 'CORREÇÃO', 'lines': ['x']},
    })
    items.append({
        'id': 'cov1', 'kind': 'cover', 'start': 160.0, 'end': 163.0,
        'payload': {'image': 'still.jpg', 'mode': 'fill'},
        'evidence': {'reference': 'hazard.png'},
        'reason': 'Tela indevida semelhante a hazard.png.',
    })
    # Muitos termos distintos espaçados de 50 s para testar o teto de 8 por vídeo.
    for idx in range(10):
        t = 160.0 + idx * 50.0
        items.append({
            'id': f'extra-{idx}', 'kind': 'overlay', 'start': t, 'end': t + 2.0,
            'payload': {'image': f'img{idx}.png', 'mode': 'contain'},
            'asset_id': f'a{idx}', 'reason': f"Menção a 'termo{idx}' na fala.",
        })

    escolhidas = suggest.select_auto_suggestions({'items': items})
    ids = [item['id'] for item in escolhidas]
    assert 'p1' in ids
    assert 'p2' not in ids  # mesmo termo em menos de 90 s (e dentro da janela)
    assert 'perto' not in ids  # menos de 45 s depois de p1
    assert 'p3' in ids  # >= 90 s após p1
    assert 'card1' not in ids
    assert 'cov1' not in ids
    assert len(escolhidas) == 8
    for left, right in zip(escolhidas, escolhidas[1:]):
        assert right['start'] - left['start'] >= 45.0


def test_politica_auto_prioriza_maior_confianca_ou_score():
    items = [
        {
            'id': 'baixo', 'kind': 'overlay', 'start': 10.0, 'end': 13.0,
            'payload': {'image': 'a.png', 'mode': 'badge'},
            'asset_id': 'a', 'reason': "Menção a 'alfa' na fala.",
            'score': 0.3,
        },
        {
            'id': 'alto', 'kind': 'overlay', 'start': 20.0, 'end': 23.0,
            'payload': {'image': 'b.png', 'mode': 'badge'},
            'asset_id': 'b', 'reason': "Menção a 'beta' na fala.",
            'confidence': 0.95,
        },
        {
            'id': 'longe', 'kind': 'overlay', 'start': 65.0, 'end': 68.0,
            'payload': {'image': 'c.png', 'mode': 'badge'},
            'asset_id': 'c', 'reason': "Menção a 'gama' na fala.",
            'score': 0.7,
        },
    ]
    escolhidas = suggest.select_auto_suggestions({'items': items})
    assert [item['id'] for item in escolhidas] == ['alto', 'longe']


# ---- deslocamento, plano e som --------------------------------------------

def test_deslocamento_gancho_plano_sem_cards_e_music_none(tmp_path, monkeypatch):
    _preparar_job(tmp_path, duracao_fonte=100.0)
    monkeypatch.setattr(resolver, 'duracao', lambda _p: 106.5)

    chamadas_suggest = []

    def fake_suggest(jobs, job_id, export_id=None, expand_library=False, **_kw):
        chamadas_suggest.append((job_id, export_id, expand_library))
        return {
            'revision': 1,
            'items': [
                {
                    'id': 'ov1', 'kind': 'overlay', 'start': 10.0, 'end': 13.0,
                    'payload': {'image': str(tmp_path / 'logo.png'), 'mode': 'badge'},
                    'asset_id': 'logo-py', 'reason': "Menção a 'python' na fala.",
                    'license': 'CC BY 4.0', 'credit': 'Autor, CC BY 4.0',
                    'status': 'pending',
                },
                {
                    'id': 'card1', 'kind': 'card', 'start': 20.0, 'end': 24.0,
                    'payload': {'label': 'CORREÇÃO', 'lines': ['x']},
                    'status': 'accepted',
                },
            ],
        }

    planos_lidos = []

    def fake_render(base, plan_path, output):
        planos_lidos.append(json.loads(Path(plan_path).read_text(encoding='utf-8')))
        Path(output).write_bytes(b'final-com-camadas-novas')
        return {'path': str(output)}

    monkeypatch.setattr(suggest, 'suggest', fake_suggest)
    monkeypatch.setattr(finishing_render, 'render', fake_render)

    spec = _escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123', 'gancho': [[1.0, 7.5]], 'imagens_som': 'nenhum'}],
    })
    assert _rodar(tmp_path, spec, _acoes_ate_acabar()) == 0

    assert chamadas_suggest == [('abc123', 'exp1', False)]
    assert len(planos_lidos) == 1
    plano_salvo = json.loads((tmp_path / 'saida' / 'v-imagens.json').read_text(encoding='utf-8'))
    assert plano_salvo == planos_lidos[0]
    assert plano_salvo['cards'] == []
    assert plano_salvo['sound'] == {'effects': False, 'music': 'none'}
    assert len(plano_salvo['overlays']) == 1
    ov = plano_salvo['overlays'][0]
    assert ov['start'] == pytest.approx(16.5)
    assert ov['end'] == pytest.approx(19.5)
    assert ov['sound'] == 'none'
    assert (tmp_path / 'saida' / 'v-final.mp4').read_bytes() == b'final-com-camadas-novas'


def test_imagens_som_padrao_auto_usa_mapa_orcamento_e_relatorio(tmp_path, monkeypatch):
    _preparar_job(tmp_path, duracao_fonte=240.0)
    monkeypatch.setattr(resolver, 'duracao', lambda _p: 240.0)

    def fake_suggest(_jobs, _job_id, **_kw):
        return {
            'revision': 1,
            'items': [
                {
                    'id': 'ov1', 'kind': 'overlay', 'start': 5.0, 'end': 8.0,
                    'payload': {'image': 'a.png', 'mode': 'badge'},
                    'asset_id': 'a', 'kind_asset': 'logo', 'nota': 0.9,
                    'reason': "Menção a 'LogoA' na fala.",
                },
                {
                    'id': 'ov2', 'kind': 'overlay', 'start': 45.0, 'end': 48.0,
                    'payload': {'image': 'b.png', 'mode': 'contain'},
                    'asset_id': 'b', 'kind_asset': 'lugar', 'nota': 0.8,
                    'reason': "Menção a 'LugarB' na fala.",
                },
                {
                    'id': 'ov3', 'kind': 'overlay', 'start': 90.0, 'end': 93.0,
                    'payload': {'image': 'c.png', 'mode': 'contain'},
                    'cartao_dado': True, 'kind_asset': 'cartao_dado', 'nota': 1.0,
                    'term': 'R$ 500', 'evidence': {'tipo': 'dinheiro', 'numero': 'R$ 500'},
                    'reason': 'Card de dado: R$ 500 — custo mensal',
                },
            ],
        }

    def fake_render(_base, _plan_path, output):
        Path(output).write_bytes(b'com-som')
        return {'path': str(output)}

    monkeypatch.setattr(suggest, 'suggest', fake_suggest)
    monkeypatch.setattr(finishing_render, 'render', fake_render)

    spec = _escrever_spec(tmp_path, {
        'sons': {'max_especiais': 2, 'volume_db': -27.0},
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    assert _rodar(tmp_path, spec, _acoes_ate_acabar()) == 0
    plano = json.loads((tmp_path / 'saida' / 'v-imagens.json').read_text(encoding='utf-8'))
    assert plano['sound']['effects'] is True
    assert plano['sound']['music'] == 'none'
    # Teto = 2: card de dado (kaching) e logo (pop) ficam; imagem genérica (ov2) entra sem som.
    assert [ov['sound'] for ov in plano['overlays']] == ['pop', 'none', 'kaching']
    assert len(plano['sound']['efeitos']) == 2
    assert len(plano['sound']['fora_orcamento']) == 1

    relatorio_md = (tmp_path / 'saida' / 'v-producao.md').read_text(encoding='utf-8')
    assert '### Efeitos sonoros' in relatorio_md
    assert 'kaching' in relatorio_md
    assert '-27.0 dB' in relatorio_md
    assert '### Camadas sem som (orçamento)' in relatorio_md
    assert 'limite máximo de 2 efeitos especiais' in relatorio_md


# ---- modos nao e revisar --------------------------------------------------

def test_imagens_nao_pula_sem_chamar_suggest_ou_render(tmp_path, monkeypatch):
    _preparar_job(tmp_path)

    def nao_chamar(*_a, **_kw):
        raise AssertionError('não deveria ser chamado quando imagens=nao')

    monkeypatch.setattr(suggest, 'suggest', nao_chamar)
    monkeypatch.setattr(finishing_render, 'render', nao_chamar)

    spec = _escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123', 'imagens': 'nao'}],
    })
    assert _rodar(tmp_path, spec, _acoes_ate_acabar(b'intocado')) == 0
    assert (tmp_path / 'saida' / 'v-final.mp4').read_bytes() == b'intocado'
    assert not (tmp_path / 'saida' / 'v-imagens.json').exists()
    estado = json.loads((tmp_path / 'saida' / 'v-producao.json').read_text(encoding='utf-8'))
    assert estado['etapas']['imagens']['status'] == 'pulado'


def test_imagens_revisar_pendente_e_depois_usa_decisoes_aceitas(tmp_path, monkeypatch):
    job_dir = _preparar_job(tmp_path, duracao_fonte=100.0)
    monkeypatch.setattr(resolver, 'duracao', lambda _p: 102.0)

    itens_base = [
        {
            'id': 's1', 'kind': 'overlay', 'start': 10.0, 'end': 13.0,
            'payload': {'image': 'aceita.png', 'mode': 'badge'},
            'reason': "Menção a 'alfa' na fala.", 'evidence': {'asset_id': 'alfa'},
            'priority': 60, 'status': 'pending', 'needs_text': False,
        },
        {
            'id': 's2', 'kind': 'overlay', 'start': 20.0, 'end': 23.0,
            'payload': {'image': 'rejeitada.png', 'mode': 'contain'},
            'reason': "Menção a 'beta' na fala.", 'evidence': {'asset_id': 'beta'},
            'priority': 60, 'status': 'pending', 'needs_text': False,
        },
        {
            'id': 's3', 'kind': 'card', 'start': 30.0, 'end': 34.0,
            'payload': {'label': 'CORREÇÃO', 'lines': ['texto']},
            'reason': 'Claim', 'evidence': {}, 'priority': 100,
            'status': 'pending', 'needs_text': False,
        },
    ]

    def fake_suggest(jobs, job_id, **_kw):
        old = suggest.load_suggestions(jobs, job_id)
        if old.get('items'):
            return old
        doc = {'schema': 1, 'revision': 1, 'items': [dict(it) for it in itens_base]}
        jobs.write(job_id, 'finishing/suggestions.json', doc)
        return doc

    render_calls = []

    def fake_render(_base, _plan_path, output):
        render_calls.append(True)
        Path(output).write_bytes(b'final-revisado')
        return {'path': str(output)}

    monkeypatch.setattr(suggest, 'suggest', fake_suggest)
    monkeypatch.setattr(finishing_render, 'render', fake_render)

    spec = _escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123', 'imagens': 'revisar'}],
    })
    assert _rodar(tmp_path, spec, _acoes_ate_acabar(b'final-inicial')) == 0
    assert render_calls == []
    assert (tmp_path / 'saida' / 'v-final.mp4').read_bytes() == b'final-inicial'
    estado = json.loads((tmp_path / 'saida' / 'v-producao.json').read_text(encoding='utf-8'))
    assert estado['etapas']['imagens']['status'] == 'pendente'
    relatorio = (tmp_path / 'saida' / 'v-producao.md').read_text(encoding='utf-8')
    assert '## Falta você' in relatorio
    assert 'Aprovar imagens no painel (job abc123)' in relatorio

    # Agora simula decisões no painel usando suggest.decide de verdade.
    from video_editor.jobs import Jobs
    sources_dir = tmp_path / 'sources'
    sources_dir.mkdir(exist_ok=True)
    jobs = Jobs(job_dir.parent, sources_dir)
    doc = suggest.decide(jobs, 'abc123', {'expected_revision': 1, 'item_id': 's1', 'action': 'accept'})
    doc = suggest.decide(jobs, 'abc123', {'expected_revision': doc['revision'], 'item_id': 's2', 'action': 'reject'})
    suggest.decide(jobs, 'abc123', {'expected_revision': doc['revision'], 'item_id': 's3', 'action': 'accept'})

    assert _rodar(tmp_path, spec, _acoes_ate_acabar(b'final-inicial')) == 0
    assert len(render_calls) == 1
    assert (tmp_path / 'saida' / 'v-final.mp4').read_bytes() == b'final-revisado'
    plano = json.loads((tmp_path / 'saida' / 'v-imagens.json').read_text(encoding='utf-8'))
    assert plano['cards'] == []
    assert len(plano['overlays']) == 1
    assert plano['overlays'][0]['image'] == 'aceita.png'
    assert plano['overlays'][0]['start'] == pytest.approx(12.0)


# ---- sem sugestão, sem reaplicação, --refazer acabar ---------------------

def test_sem_sugestao_nao_toca_no_final(tmp_path, monkeypatch):
    _preparar_job(tmp_path)
    monkeypatch.setattr(resolver, 'duracao', lambda _p: 100.0)
    monkeypatch.setattr(suggest, 'suggest', lambda *_a, **_kw: {'revision': 1, 'items': []})
    monkeypatch.setattr(
        finishing_render, 'render',
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError('render não deve rodar')),
    )

    spec = _escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    assert _rodar(tmp_path, spec, _acoes_ate_acabar(b'final-original')) == 0
    final = tmp_path / 'saida' / 'v-final.mp4'
    assert final.read_bytes() == b'final-original'
    assert not (tmp_path / 'saida' / 'v-imagens.json').exists()
    estado = json.loads((tmp_path / 'saida' / 'v-producao.json').read_text(encoding='utf-8'))
    assert estado['etapas']['imagens']['status'] == 'ok'
    assert estado['etapas']['imagens']['motivo'] == 'nenhuma imagem'


def test_nao_aplica_camadas_duas_vezes_no_mesmo_final(tmp_path, monkeypatch):
    _preparar_job(tmp_path)
    monkeypatch.setattr(resolver, 'duracao', lambda _p: 100.0)
    monkeypatch.setattr(
        suggest, 'suggest',
        lambda *_a, **_kw: {
            'revision': 1,
            'items': [{
                'id': 'ov1', 'kind': 'overlay', 'start': 5.0, 'end': 8.0,
                'payload': {'image': 'x.png', 'mode': 'contain'},
                'asset_id': 'x', 'reason': "Menção a 'x' na fala.",
            }],
        },
    )
    render_calls = []

    def fake_render(base, _plan_path, output):
        render_calls.append(Path(base).read_bytes())
        Path(output).write_bytes(b'final-com-camadas')
        return {'path': str(output)}

    monkeypatch.setattr(finishing_render, 'render', fake_render)

    spec = _escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    acoes = _acoes_ate_acabar(b'final-limpo')
    assert _rodar(tmp_path, spec, acoes) == 0
    assert len(render_calls) == 1
    estado = json.loads((tmp_path / 'saida' / 'v-producao.json').read_text(encoding='utf-8'))
    assert estado['etapas']['imagens']['final_antes'] is not None
    assert estado['etapas']['imagens']['final_depois'] is not None
    assert estado['etapas']['imagens']['final_antes'] != estado['etapas']['imagens']['final_depois']

    # Segunda execução: pula normalmente.
    assert _rodar(tmp_path, spec, acoes) == 0
    assert len(render_calls) == 1

    # Mesmo com --refazer imagens, o final atual já é o "depois": não reaplica!
    assert _rodar(tmp_path, spec, acoes, refazer=['imagens']) == 0
    assert len(render_calls) == 1
    assert (tmp_path / 'saida' / 'v-final.mp4').read_bytes() == b'final-com-camadas'


def test_refazer_acabar_refaz_imagens(tmp_path, monkeypatch):
    _preparar_job(tmp_path)
    monkeypatch.setattr(resolver, 'duracao', lambda _p: 100.0)
    monkeypatch.setattr(
        suggest, 'suggest',
        lambda *_a, **_kw: {
            'revision': 1,
            'items': [{
                'id': 'ov1', 'kind': 'overlay', 'start': 5.0, 'end': 8.0,
                'payload': {'image': 'x.png', 'mode': 'contain'},
                'asset_id': 'x', 'reason': "Menção a 'x' na fala.",
            }],
        },
    )
    versao_acabar = {'n': 0}
    render_calls = []

    def fake_render(base, _plan_path, output):
        render_calls.append(Path(base).read_bytes())
        Path(output).write_bytes(Path(base).read_bytes() + b'+camadas')
        return {'path': str(output)}

    monkeypatch.setattr(finishing_render, 'render', fake_render)

    acoes = _acoes_ate_acabar()

    def acabar(ctx, video, _estado):
        versao_acabar['n'] += 1
        final = ctx.out / f'{video.nome}-final.mp4'
        final.write_bytes(f'final-v{versao_acabar["n"]}'.encode('utf-8'))
        return {'resultado': {'duracao_s': 100.0}, 'artefatos': {'final': str(final)}}

    acoes['acabar'] = acabar

    spec = _escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    assert _rodar(tmp_path, spec, acoes) == 0
    assert render_calls == [b'final-v1']
    assert (tmp_path / 'saida' / 'v-final.mp4').read_bytes() == b'final-v1+camadas'

    assert _rodar(tmp_path, spec, acoes, refazer=['acabar']) == 0
    assert render_calls == [b'final-v1', b'final-v2']
    assert (tmp_path / 'saida' / 'v-final.mp4').read_bytes() == b'final-v2+camadas'


# ---- relatório e biblioteca web -------------------------------------------

def test_relatorio_lista_imagens_e_aviso_biblioteca_web(tmp_path, monkeypatch):
    _preparar_job(tmp_path)
    monkeypatch.setattr(resolver, 'duracao', lambda _p: 104.0)

    chamadas = []

    def fake_suggest(_jobs, _job_id, expand_library=False, **_kw):
        chamadas.append(expand_library)
        return {
            'revision': 1,
            'warning': '1 imagem(ns) nova(s) na biblioteca.',
            'items': [{
                'id': 'ov1', 'kind': 'overlay', 'start': 10.0, 'end': 13.0,
                'payload': {'image': str(tmp_path / 'nvidia-logo.png'), 'mode': 'badge'},
                'asset_id': 'auto-nvidia-1',
                'reason': "Menção a 'NVIDIA' na fala.",
                'license': 'CC BY 4.0',
                'credit': '"NVIDIA" por Autor, CC BY 4.0, https://commons.wikimedia.org/x',
            }],
        }

    def fake_render(_base, _plan_path, output):
        Path(output).write_bytes(b'com-nvidia')
        return {'path': str(output)}

    monkeypatch.setattr(suggest, 'suggest', fake_suggest)
    monkeypatch.setattr(finishing_render, 'render', fake_render)

    spec = _escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123', 'imagens_biblioteca_web': True}],
    })
    assert _rodar(tmp_path, spec, _acoes_ate_acabar()) == 0
    assert chamadas == [True]
    relatorio = (tmp_path / 'saida' / 'v-producao.md').read_text(encoding='utf-8')
    assert '| imagens | ok |' in relatorio
    assert '## Imagens' in relatorio
    assert 'NVIDIA' in relatorio
    assert 'nvidia-logo.png' in relatorio
    assert 'CC BY 4.0' in relatorio
    assert '0:14.0' in relatorio  # 10 s + 4 s de gancho
    assert 'imagens_biblioteca_web' in relatorio
    assert 'crédito' in relatorio.lower()
    assert 'descrição' in relatorio.lower()


def test_auto_producao_baixa_marca_e_palavra_mas_nao_aplica_sem_aprovacao(tmp_path, monkeypatch):
    from video_editor.finishing import assets

    job_dir = _preparar_job(tmp_path, duracao_fonte=120.0)
    transcript = {
        'segments': [
            {
                'id': 0,
                'start': 5.0,
                'end': 9.0,
                'text': 'Comentei Vortex Labs com Mateus Tavares.',
                'words': [
                    {'text': 'Comentei', 'start': 5.0, 'end': 5.5},
                    {'text': 'Vortex', 'start': 5.5, 'end': 6.0},
                    {'text': 'Labs', 'start': 6.0, 'end': 6.5},
                    {'text': 'com', 'start': 6.5, 'end': 7.0},
                    {'text': 'Mateus', 'start': 7.0, 'end': 7.5},
                    {'text': 'Tavares.', 'start': 7.5, 'end': 8.2},
                ],
            },
            {
                'id': 1,
                'start': 20.0,
                'end': 24.0,
                'text': 'Eu vi Kobra por lá.',
                'words': [
                    {'text': 'Eu', 'start': 20.0, 'end': 20.5},
                    {'text': 'vi', 'start': 20.5, 'end': 21.0},
                    {'text': 'Kobra', 'start': 21.0, 'end': 21.5},
                    {'text': 'por', 'start': 21.5, 'end': 22.0},
                    {'text': 'lá.', 'start': 22.0, 'end': 22.5},
                ],
            },
            {
                'id': 2,
                'start': 85.0,
                'end': 89.0,
                'text': 'Depois Kobra voltou.',
                'words': [
                    {'text': 'Depois', 'start': 85.0, 'end': 85.5},
                    {'text': 'Kobra', 'start': 85.5, 'end': 86.0},
                    {'text': 'voltou.', 'start': 86.0, 'end': 87.0},
                ],
            },
        ]
    }
    (job_dir / 'transcript.json').write_text(json.dumps(transcript), encoding='utf-8')
    (job_dir / 'edit.json').write_text(
        json.dumps({
            'schema': 1,
            'revision': 1,
            'transcript_hash': digest(transcript),
            'cuts': [],
            'protected': [],
            'markers': [],
            'undo': [],
            'history': [],
        }),
        encoding='utf-8',
    )

    biblioteca = tmp_path / 'finishing_library.local.json'
    biblioteca.write_text(json.dumps({'assets': [], 'webcam_rect': None}), encoding='utf-8')
    monkeypatch.setattr(suggest, 'LIBRARY_PATH', biblioteca)
    monkeypatch.setattr(suggest, 'HAZARDS_DIR', tmp_path / 'sem_hazards')
    monkeypatch.setattr(resolver, 'duracao', lambda _p: 120.0)

    def fake_get(url, request=None):
        if 'api.php' in url:
            if 'Vortex+Labs' in url:
                title, img = 'File:Vortex Labs.png', 'https://example.test/vortex.png'
            elif 'Kobra' in url:
                title, img = 'File:Kobra.png', 'https://example.test/kobra.png'
            else:
                return json.dumps({'query': {'pages': {}}}).encode()
            return json.dumps({'query': {'pages': {'1': {
                'title': title, 'index': 1,
                'imageinfo': [{
                    'width': 1000, 'thumburl': img, 'descriptionurl': img,
                    'extmetadata': {
                        'LicenseShortName': {'value': 'CC BY 4.0'},
                        'Artist': {'value': 'Autor'},
                    },
                }],
            }}}}).encode()
        return b'fake-png'

    def fake_render(base, _plan_path, output):
        Path(output).write_bytes(Path(base).read_bytes() + b'+imgs')
        return {'path': str(output)}

    monkeypatch.setattr(assets, '_get', fake_get)
    monkeypatch.setattr(finishing_render, 'render', fake_render)

    spec = _escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123', 'imagens': 'auto', 'imagens_biblioteca_web': True}],
    })
    assert _rodar(tmp_path, spec, _acoes_ate_acabar()) == 0

    # Itens de alta relevância (ex.: marca/empresa com título exato) entram no vídeo;
    # pessoas ficam pendentes e nunca entram automaticamente.
    plano = json.loads((tmp_path / 'saida' / 'v-imagens.json').read_text(encoding='utf-8'))
    assert plano['aplicadas']
    aplicadas_termos = {item['mencao'].casefold() for item in plano['aplicadas']}
    assert 'vortex labs' in aplicadas_termos
    assert 'mateus tavares' not in aplicadas_termos
    assert plano['descartadas']  # Kobra em 21 s colide com a janela de 35 s após 5,5 s

    salva = json.loads(biblioteca.read_text(encoding='utf-8'))
    baixadas = [Path(item['image']).name for item in salva['assets'] if item.get('image')]
    assert any('vortex-labs' in nome for nome in baixadas)
    assert any('kobra' in nome for nome in baixadas)
    assert not any('mateus' in nome for nome in baixadas)

    salva = json.loads(biblioteca.read_text(encoding='utf-8'))
    pessoa = next(item for item in salva['assets'] if item.get('terms') == ['Mateus Tavares'])
    assert pessoa['needs_confirmation'] is True
    assert pessoa['image'] == ''


def test_politica_densidade_35s_gancho_sobreposicao_e_prioridade():
    items = [
        # No gancho / antes do fim do cartão de abertura (min_start=12.0).
        {
            'id': 'gancho', 'kind': 'overlay', 'start': 5.0, 'end': 8.0,
            'payload': {'image': 'g.png', 'mode': 'badge'},
            'asset_id': 'g', 'kind_asset': 'logo', 'nota': 0.95,
            'reason': "Menção a 'marca' na fala.",
        },
        # Lugar (prioridade 1) próximo a Logo (prioridade 2) e Card de dado (prioridade 3).
        {
            'id': 'lugar', 'kind': 'overlay', 'start': 20.0, 'end': 23.0,
            'payload': {'image': 'l.png', 'mode': 'cover'},
            'asset_id': 'l', 'kind_asset': 'lugar', 'nota': 0.9,
            'reason': "Menção a 'Singapura' na fala.",
        },
        {
            'id': 'logo', 'kind': 'overlay', 'start': 25.0, 'end': 28.0,
            'payload': {'image': 'm.png', 'mode': 'badge'},
            'asset_id': 'm', 'kind_asset': 'logo', 'nota': 0.85,
            'reason': "Menção a 'Cursor' na fala.",
        },
        {
            'id': 'dado', 'kind': 'overlay', 'start': 30.0, 'end': 33.5,
            'payload': {'image': 'd.png', 'mode': 'contain'},
            'kind_asset': 'cartao_dado', 'categoria': 'cartao_dado', 'cartao_dado': True,
            'term': '82%', 'nota': 1.0,
            'reason': 'Card de dado: 82% — dizem se sentir sozinhos',
        },
        # Logo fora da janela de 35 s (30 + 35 = 65 s -> 66 s entra), mas não se sobrepõe a nada.
        {
            'id': 'logo2', 'kind': 'overlay', 'start': 66.0, 'end': 69.0,
            'payload': {'image': 'm2.png', 'mode': 'badge'},
            'asset_id': 'm2', 'kind_asset': 'logo', 'nota': 0.85,
            'reason': "Menção a 'Anthropic' na fala.",
        },
        # Pessoa sempre fica fora do automático.
        {
            'id': 'pessoa', 'kind': 'overlay', 'start': 120.0, 'end': 123.0,
            'payload': {'image': 'p.png', 'mode': 'cutout'},
            'asset_id': 'p', 'kind_asset': 'pessoa', 'nota': 0.95,
            'reason': "Menção a 'Fulano' na fala.",
        },
    ]
    escolhidas = suggest.select_auto_suggestions({'items': items}, min_start=12.0)
    assert [it['id'] for it in escolhidas] == ['dado', 'logo2']

    # Testando prioridade logo/marca > lugar quando não há card de dado competindo.
    sem_dado = [it for it in items if it['id'] != 'dado']
    escolhidas_sem_dado = suggest.select_auto_suggestions({'items': sem_dado}, min_start=12.0)
    assert [it['id'] for it in escolhidas_sem_dado] == ['logo', 'logo2']


def test_acao_imagens_grava_json_completo_e_folha_de_contato(tmp_path, monkeypatch):
    job_dir = _preparar_job(tmp_path, duracao_fonte=120.0)
    transcript = {
        'segments': [
            {
                'id': 0, 'start': 2.0, 'end': 5.0,
                'text': 'No começo 10% aparecem antes do cartão.',
                'words': [
                    {'text': 'No', 'start': 2.0, 'end': 2.3},
                    {'text': 'começo', 'start': 2.3, 'end': 2.7},
                    {'text': '10%', 'start': 2.7, 'end': 3.2},
                    {'text': 'aparecem', 'start': 3.2, 'end': 3.8},
                    {'text': 'antes', 'start': 3.8, 'end': 4.2},
                    {'text': 'do', 'start': 4.2, 'end': 4.4},
                    {'text': 'cartão.', 'start': 4.4, 'end': 4.9},
                ],
            },
            {
                'id': 1, 'start': 20.0, 'end': 24.0,
                'text': '82% dos brasileiros dizem se sentir sozinhos.',
                'words': [
                    {'text': '82%', 'start': 20.0, 'end': 20.6},
                    {'text': 'dos', 'start': 20.6, 'end': 20.9},
                    {'text': 'brasileiros', 'start': 20.9, 'end': 21.6},
                    {'text': 'dizem', 'start': 21.6, 'end': 22.1},
                    {'text': 'se', 'start': 22.1, 'end': 22.4},
                    {'text': 'sentir', 'start': 22.4, 'end': 22.9},
                    {'text': 'sozinhos.', 'start': 22.9, 'end': 23.8},
                ],
            },
        ]
    }
    (job_dir / 'transcript.json').write_text(json.dumps(transcript), encoding='utf-8')
    (job_dir / 'edit.json').write_text(json.dumps({
        'schema': 1, 'revision': 1, 'transcript_hash': digest(transcript),
        'cuts': [], 'protected': [], 'markers': [], 'undo': [], 'history': [],
    }), encoding='utf-8')

    img_rev = tmp_path / 'revisar.png'
    Image.new('RGB', (120, 120), (30, 120, 200)).save(img_rev)
    img_desc = tmp_path / 'descartada.png'
    Image.new('RGB', (120, 120), (200, 30, 30)).save(img_desc)
    cartao_falso = tmp_path / 'card.mov'
    cartao_falso.write_bytes(b'card')

    fontes_path = tmp_path / 'fontes.json'
    fontes_path.write_text(json.dumps([
        {'numero': '82%', 'texto': 'brasileiros sozinhos', 'fonte': 'Norton'},
    ]), encoding='utf-8')

    monkeypatch.setattr(resolver, 'duracao', lambda _p: 124.0)  # offset = 4.0 s
    from video_editor.acabamento import core as acabamento_core
    monkeypatch.setattr(acabamento_core, 'duracao_cartao', lambda _p: 5.0)  # min_start = 6.5 s

    def fake_suggest(_jobs, _job_id, **_kw):
        return {
            'revision': 1,
            'items': [
                {
                    'id': 'rev1', 'kind': 'overlay', 'start': 70.0, 'end': 73.0,
                    'payload': {'image': str(img_rev), 'mode': 'cutout'},
                    'asset_id': 'p1', 'kind_asset': 'pessoa',
                    'reason': "Menção a 'Fulano Silva' na fala.",
                    'credit': 'Foto por Autor, CC BY',
                    'auto': True,
                },
                {
                    'id': 'desc1', 'kind': 'overlay', 'start': 100.0, 'end': 103.0,
                    'payload': {'image': str(img_desc), 'mode': 'cover'},
                    'asset_id': 'g1', 'reason': "Menção a 'trabalho' na fala.",
                    'auto': True,
                },
            ],
        }

    def fake_render(_base, _plan_path, output):
        Path(output).write_bytes(b'final-com-cartao')
        return {'path': str(output)}

    monkeypatch.setattr(suggest, 'suggest', fake_suggest)
    monkeypatch.setattr(finishing_render, 'render', fake_render)

    spec = _escrever_spec(tmp_path, {
        'cartao': str(cartao_falso),
        'fontes_roteiro': str(fontes_path),
        'videos': [{'nome': 'v', 'job': 'abc123', 'gancho': [[0.0, 4.0]]}],
    })
    assert _rodar(tmp_path, spec, _acoes_ate_acabar()) == 0

    dados = json.loads((tmp_path / 'saida' / 'v-imagens.json').read_text(encoding='utf-8'))
    assert len(dados['aplicadas']) == 1
    ap = dados['aplicadas'][0]
    assert ap['mencao'] == '82%'
    assert ap['inicio'] == pytest.approx(24.0)  # 20.0 + 4.0 offset
    assert ap['credito'] == 'Fonte: Norton'
    assert Path(ap['arquivo']).is_file()
    for campo in ('tempo', 'mencao', 'frase', 'nota', 'motivo', 'arquivo', 'credito'):
        assert campo in ap

    assert any(it['mencao'] == 'Fulano Silva' for it in dados['para_revisar'])
    assert any(it['mencao'] == '10%' and 'cartão' in it['motivo'] for it in dados['descartadas'])
    assert any(it['mencao'] == 'trabalho' for it in dados['descartadas'])

    folha = tmp_path / 'saida' / 'v-imagens.jpg'
    assert folha.is_file()
    with Image.open(folha) as im:
        assert im.width > 0 and im.height > 0


# ---- slow: vídeo sintético com PIL + render real --------------------------

ffmpeg = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg ausente')


def _psnr(img_a, img_b):
    diff = img_a.astype(np.float64) - img_b.astype(np.float64)
    mse = float(np.mean(diff ** 2))
    if mse == 0.0:
        return float('inf')
    return 20.0 * math.log10(255.0 / math.sqrt(mse))


def _quadro_rgb(video, instante):
    raw = subprocess.run(
        [
            media.binary('ffmpeg'), '-nostdin', '-v', 'error',
            '-ss', f'{instante:.3f}', '-i', str(video),
            '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-',
        ],
        capture_output=True, check=True,
    ).stdout
    info = media.probe(video)
    return np.frombuffer(raw, dtype=np.uint8).reshape((info['height'], info['width'], 3))


@pytest.mark.slow
@ffmpeg
def test_slow_imagens_em_video_sintetico_com_pil_e_audio(tmp_path, monkeypatch):
    # Export de 6 s + gancho de 2 s = final de 8 s (offset = 2.0 s).
    job_id = 'sintetico1'
    job_dir = tmp_path / 'jobs' / job_id
    export_dir = job_dir / 'exports' / 'exp1'
    export_dir.mkdir(parents=True)

    export_video = export_dir / 'video.mp4'
    subprocess.run(
        [
            media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
            '-f', 'lavfi', '-i', 'testsrc=size=640x360:rate=30:duration=6',
            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6',
            '-c:v', 'libx264', '-g', '30', '-keyint_min', '30', '-sc_threshold', '0',
            '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(export_video),
        ],
        check=True,
    )

    out_dir = tmp_path / 'saida'
    out_dir.mkdir()
    final = out_dir / 'sint-final.mp4'
    subprocess.run(
        [
            media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
            '-f', 'lavfi', '-i', 'testsrc=size=640x360:rate=30:duration=8',
            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=8',
            '-c:v', 'libx264', '-g', '30', '-keyint_min', '30', '-sc_threshold', '0',
            '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(final),
        ],
        check=True,
    )
    final_copia = tmp_path / 'final-antes.mp4'
    shutil.copy2(final, final_copia)

    transcript = {
        'segments': [{
            'id': 0,
            'start': 2.0,
            'end': 3.5,
            'text': 'ProdutoX aparece aqui.',
            'words': [
                {'text': 'ProdutoX', 'start': 2.0, 'end': 2.5},
                {'text': 'aparece', 'start': 2.5, 'end': 3.0},
                {'text': 'aqui.', 'start': 3.0, 'end': 3.5},
            ],
        }]
    }
    (job_dir / 'job.json').write_text(
        json.dumps({
            'job_id': job_id,
            'source': {'path': str(export_video)},
            'media': {'duration': 6.0, 'fps': 30.0},
        }),
        encoding='utf-8',
    )
    (job_dir / 'transcript.json').write_text(json.dumps(transcript), encoding='utf-8')
    (job_dir / 'suggestions.json').write_text(
        json.dumps({'schema': 1, 'suggestions': []}), encoding='utf-8'
    )
    (job_dir / 'edit.json').write_text(
        json.dumps({
            'schema': 1, 'revision': 1, 'transcript_hash': digest(transcript),
            'cuts': [], 'protected': [], 'markers': [], 'undo': [], 'history': [],
        }),
        encoding='utf-8',
    )
    tl = build_timeline(6.0, [], 30.0)
    (export_dir / 'export.json').write_text(
        json.dumps({'render_id': 'exp1', 'state': 'complete', 'revision': 1}),
        encoding='utf-8',
    )
    (export_dir / 'snapshot.json').write_text(
        json.dumps({'revision': 1, 'timeline': tl}),
        encoding='utf-8',
    )

    imagem_pil = tmp_path / 'logo_pil.png'
    img = Image.new('RGBA', (240, 160), (240, 30, 50, 255))
    ImageDraw.Draw(img).rectangle((20, 20, 220, 140), fill=(255, 220, 40, 255))
    img.save(imagem_pil)

    biblioteca = tmp_path / 'finishing_library.json'
    biblioteca.write_text(
        json.dumps({
            'assets': [{
                'id': 'logo-px',
                'terms': ['produtox'],
                'image': str(imagem_pil),
                'mode': 'badge',
                'license': 'CC0',
            }],
            'webcam_rect': [420, 0, 220, 120],
        }),
        encoding='utf-8',
    )
    monkeypatch.setattr(suggest, 'LIBRARY_PATH', biblioteca)
    monkeypatch.setattr(suggest, 'HAZARDS_DIR', tmp_path / 'sem_hazards')

    spec = _escrever_spec(tmp_path, {
        'videos': [{'nome': 'sint', 'job': job_id}],
    })

    def ok(_ctx, _video, _estado):
        return {}

    def acabar(_ctx, _video, _estado):
        return {'resultado': {'duracao_s': 8.0}, 'artefatos': {'final': str(final)}}

    acoes = {
        'processar': ok,
        'tropecos': ok,
        'exportar': ok,
        'acabar': acabar,
        'imagens': core.acao_imagens,
        'auditar': ok,
        'thumbs': ok,
    }
    assert _rodar(tmp_path, spec, acoes, out=out_dir) == 0

    probe_antes = media.probe(final_copia)
    probe_depois = media.probe(final)
    assert probe_depois['audio_codec'] == 'aac'
    assert abs(probe_depois['duration'] - probe_antes['duration']) <= (1.0 / 30.0) + 0.02

    plano = json.loads((out_dir / 'sint-imagens.json').read_text(encoding='utf-8'))
    assert len(plano['overlays']) == 1
    ov = plano['overlays'][0]
    # Menção em t=2.0..3.5 s no export -> deslocada por +2.0 s de gancho -> 4.0..5.5 s no final.
    assert ov['start'] == pytest.approx(4.0, abs=0.05)
    assert ov['end'] == pytest.approx(5.5, abs=0.05)

    meio = (ov['start'] + ov['end']) / 2.0
    assert np.abs(
        _quadro_rgb(final, meio).astype(int) - _quadro_rgb(final_copia, meio).astype(int)
    ).max() > 30
    assert _psnr(_quadro_rgb(final, 1.0), _quadro_rgb(final_copia, 1.0)) > 40.0
    assert _psnr(_quadro_rgb(final, 7.0), _quadro_rgb(final_copia, 7.0)) > 40.0


def test_auto_policy_skips_web_images_found_by_keyword():
    from video_editor.finishing import suggest
    doc = dict(items=[
        dict(id='a', kind='overlay', start=10.0, end=12.0, status='pending', auto=True,
             asset_id='auto-x', reason="Menção a 'Xpto' na fala.", payload=dict(image='x.png')),
        dict(id='b', kind='overlay', start=80.0, end=82.0, status='pending', auto=False,
             asset_id='logo-y', reason="Menção a 'Ypsilon' na fala.", payload=dict(image='y.png')),
    ])
    assert [item['id'] for item in suggest.select_auto_suggestions(doc)] == ['b']
