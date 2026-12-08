"""Testes sem rede para texto animado (VE-T24): escolha, normalização, desenho, posição e produção."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from video_editor import media
from video_editor.auditoria import resolver
from video_editor.finishing import layers, models, render as finishing_render, suggest, texto
from video_editor.producao import core, relatorio
from video_editor.producao.spec import load_spec
from video_editor.timeline import build_timeline, digest


def _alpha_bbox(image):
    alpha = np.asarray(image.getchannel('A'))
    ys, xs = np.where(alpha > 10)
    if not len(xs):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _sobrepoe(box_a, box_b):
    ax0, ay0, ax1, ay1 = box_a
    bx, by, bw, bh = box_b
    bx0, by0, bx1, by1 = bx, by, bx + bw, by + bh
    return ax0 < bx1 and ax1 > bx0 and ay0 < by1 and ay1 > by0


def test_normalizar_numero_texto():
    assert texto.normalizar_numero_texto('oitenta e dois por cento') == '82%'
    assert texto.normalizar_numero_texto('82 por cento') == '82%'
    assert texto.normalizar_numero_texto('cem por cento') == '100%'
    assert texto.normalizar_numero_texto('trinta e seis vírgula dois milhões') == '36,2 milhões'
    assert texto.normalizar_numero_texto('quatorze mil pessoas') == '14 mil pessoas'
    assert texto.normalizar_numero_texto('dois mil e quinhentos reais') == '2.500 reais'
    # Artigo indefinido não vira algarismo solto
    assert texto.normalizar_numero_texto('uma pesquisa em um dia') == 'uma pesquisa em um dia'


def test_escolha_regras_numero_exclamacao_palavrao_e_tema():
    transcript = {
        'segments': [
            {
                'id': 0, 'start': 10.0, 'end': 14.0,
                'text': 'Oitenta e dois por cento concordam com isso.',
                'words': [
                    {'text': 'Oitenta', 'start': 10.0, 'end': 10.4},
                    {'text': 'e', 'start': 10.4, 'end': 10.5},
                    {'text': 'dois', 'start': 10.5, 'end': 10.8},
                    {'text': 'por', 'start': 10.8, 'end': 11.0},
                    {'text': 'cento', 'start': 11.0, 'end': 11.4},
                    {'text': 'concordam', 'start': 11.4, 'end': 12.0},
                    {'text': 'com', 'start': 12.0, 'end': 12.2},
                    {'text': 'isso.', 'start': 12.2, 'end': 12.6},
                ],
            },
            {
                'id': 1, 'start': 80.0, 'end': 82.0,
                'text': 'Absolutamente impossível!',
                'words': [
                    {'text': 'Absolutamente', 'start': 80.0, 'end': 80.9},
                    {'text': 'impossível!', 'start': 80.9, 'end': 81.8},
                ],
            },
            {
                'id': 2, 'start': 150.0, 'end': 153.0,
                'text': 'Isso deu uma treta catapimbas!',
                'words': [
                    {'text': 'Isso', 'start': 150.0, 'end': 150.4},
                    {'text': 'deu', 'start': 150.4, 'end': 150.7},
                    {'text': 'uma', 'start': 150.7, 'end': 151.0},
                    {'text': 'treta', 'start': 151.0, 'end': 151.5},
                    {'text': 'catapimbas.', 'start': 151.5, 'end': 152.2},
                ],
            },
            {
                'id': 3, 'start': 220.0, 'end': 224.0,
                'text': 'A gente estuda criptografia moderna hoje.',
                'words': [
                    {'text': 'A', 'start': 220.0, 'end': 220.2},
                    {'text': 'gente', 'start': 220.2, 'end': 220.5},
                    {'text': 'estuda', 'start': 220.5, 'end': 221.0},
                    {'text': 'criptografia', 'start': 221.0, 'end': 222.0},
                    {'text': 'moderna', 'start': 222.0, 'end': 222.5},
                    {'text': 'hoje.', 'start': 222.5, 'end': 223.0},
                ],
            },
            {
                'id': 4, 'start': 290.0, 'end': 293.0,
                'text': 'Essa criptografia protege dados.',
                'words': [
                    {'text': 'Essa', 'start': 290.0, 'end': 290.4},
                    {'text': 'criptografia', 'start': 290.4, 'end': 291.2},
                    {'text': 'protege', 'start': 291.2, 'end': 291.8},
                    {'text': 'dados.', 'start': 291.8, 'end': 292.4},
                ],
            },
            {
                'id': 5, 'start': 360.0, 'end': 363.0,
                'text': 'Sem criptografia tudo vaza.',
                'words': [
                    {'text': 'Sem', 'start': 360.0, 'end': 360.4},
                    {'text': 'criptografia', 'start': 360.4, 'end': 361.3},
                    {'text': 'tudo', 'start': 361.3, 'end': 361.8},
                    {'text': 'vaza.', 'start': 361.8, 'end': 362.4},
                ],
            },
        ]
    }
    escolhidos = texto.escolher_textos(
        transcript=transcript,
        palavroes={'catapimbas'},
    )
    por_regra = {item['regra']: item for item in escolhidos}
    assert por_regra['numero']['texto'] == '82%'
    assert por_regra['exclamacao']['texto'] == 'Absolutamente impossível'
    assert por_regra['palavrao']['texto'] == 'catapimbas'
    assert por_regra['tema']['texto'] == 'criptografia'
    for item in escolhidos:
        assert 1 <= len(item['texto'].split()) <= 4
        assert 0.8 <= item['end'] - item['start'] <= 2.1


def test_escolha_prefere_verbatim_ignora_cortes_e_eventos():
    verbatim = {
        'palavras': [
            {'w': '[lipsmack]', 's': 19.0, 'e': 19.2, 'corte': False, 'evento': True},
            {'w': 'oi-', 's': 19.3, 'e': 19.5, 'corte': True, 'evento': False},
            {'w': 'oitenta', 's': 20.0, 'e': 20.3, 'corte': False, 'evento': False},
            {'w': 'e', 's': 20.3, 'e': 20.4, 'corte': False, 'evento': False},
            {'w': 'dois', 's': 20.4, 'e': 20.7, 'corte': False, 'evento': False},
            {'w': 'por', 's': 20.7, 'e': 20.9, 'corte': False, 'evento': False},
            {'w': 'cento', 's': 20.9, 'e': 21.3, 'corte': False, 'evento': False},
            {'w': 'hoje.', 's': 21.3, 'e': 21.8, 'corte': False, 'evento': False},
        ]
    }
    # Corta 0..10 s na timeline -> t=20 vira t=10 no export.
    tl = build_timeline(40.0, [{'start': 0.0, 'end': 10.0}], 30.0)
    escolhidos = texto.escolher_textos(verbatim=verbatim, timeline=tl)
    assert len(escolhidos) == 1
    assert escolhidos[0]['texto'] == '82%'
    assert escolhidos[0]['start'] == pytest.approx(10.0, abs=0.05)


def test_escolha_limite_por_minuto_distancia_imagem_e_gancho():
    verbatim = {
        'palavras': [
            # No gancho (0..8 s) e antes de min_start=12 s: deve ficar de fora
            {'w': '50%', 's': 3.0, 'e': 3.8, 'corte': False, 'evento': False},
            # Perto da imagem em 30..33 s (< 10 s de distância): deve ficar de fora
            {'w': '70%', 's': 25.0, 'e': 25.8, 'corte': False, 'evento': False},
            # Válido em 50 s
            {'w': '80%', 's': 50.0, 'e': 50.8, 'corte': False, 'evento': False},
            # Menos de 60 s depois de 50 s (85 s): bloqueado com max_por_minuto=1
            {'w': '90%', 's': 85.0, 'e': 85.8, 'corte': False, 'evento': False},
            # >= 60 s depois de 50 s (120 s): liberado
            {'w': '95%', 's': 120.0, 'e': 120.8, 'corte': False, 'evento': False},
        ]
    }
    camadas = [{'start': 30.0, 'end': 33.0}]
    escolhidos_1pm = texto.escolher_textos(
        verbatim=verbatim,
        camadas_existentes=camadas,
        gancho=[(0.0, 8.0)],
        min_start=12.0,
        max_por_minuto=1.0,
    )
    assert [c['texto'] for c in escolhidos_1pm] == ['80%', '95%']

    # Com max_por_minuto=2.0 (intervalo mínimo 30 s), 85 s também entra
    escolhidos_2pm = texto.escolher_textos(
        verbatim=verbatim,
        camadas_existentes=camadas,
        gancho=[(0.0, 8.0)],
        min_start=12.0,
        max_por_minuto=2.0,
    )
    assert [c['texto'] for c in escolhidos_2pm] == ['80%', '90%', '95%']


def test_desenho_png_tamanho_e_posicao_sem_cobrir_rosto(tmp_path):
    # Sem rosto conhecido -> terço inferior centralizado em 1920x1080
    camada_padrao = texto.build_text_layer({'texto': '82%'})
    assert camada_padrao.size == (1920, 1080)
    assert camada_padrao.mode == 'RGBA'
    bbox_padrao = _alpha_bbox(camada_padrao)
    assert bbox_padrao is not None
    assert bbox_padrao[1] >= 700  # terço inferior

    # Rosto exatamente no terço inferior -> move para fora do rosto sem sobrepor
    face_baixo = (700.0, 680.0, 520.0, 380.0)
    camada_rosto_baixo = texto.build_text_layer({'texto': 'ABSURDO', 'face_box': face_baixo})
    assert camada_rosto_baixo.size == (1920, 1080)
    bbox_rb = _alpha_bbox(camada_rosto_baixo)
    assert bbox_rb is not None
    assert not _sobrepoe(bbox_rb, face_baixo)

    # Rosto deslocado à direita -> texto vai ao lado sem cobrir rosto nem webcam
    face_dir = (1120.0, 180.0, 440.0, 520.0)
    webcam = (1240.0, 0.0, 680.0, 366.0)
    camada_lado = texto.build_text_layer({'texto': 'HYPERGAMY', 'face_box': face_dir, 'webcam_rect': webcam})
    bbox_lado = _alpha_bbox(camada_lado)
    assert bbox_lado is not None
    assert not _sobrepoe(bbox_lado, face_dir)
    assert not _sobrepoe(bbox_lado, webcam)

    # Salvamento em disco
    out_png = tmp_path / 'txt.png'
    layers.save_text_layer(models.Text(1.0, 2.5, 'teste', face_box=face_dir), out_png)
    with Image.open(out_png) as im:
        assert im.size == (1920, 1080)


def test_animacao_entrada_escala_e_saida_fade():
    item = models.Text(start=0.0, end=1.5, text='IMPACTO')
    frame_ini = texto.build_text_layer(item, t_local=0.0, duracao=1.5)
    frame_meio = texto.build_text_layer(item, t_local=0.5, duracao=1.5)
    frame_fim = texto.build_text_layer(item, t_local=1.48, duracao=1.5)

    b_ini = _alpha_bbox(frame_ini)
    b_meio = _alpha_bbox(frame_meio)
    assert (b_ini[2] - b_ini[0]) < (b_meio[2] - b_meio[0])

    max_alpha_meio = int(np.asarray(frame_meio.getchannel('A')).max())
    max_alpha_fim = int(np.asarray(frame_fim.getchannel('A')).max())
    assert max_alpha_meio == 255
    assert max_alpha_fim < 80


def test_caixa_rosto_da_cena_e_previa_estilo(tmp_path):
    scenes = {
        'samples': [
            {'t': 10.0, 'face_height': 0.34, 'face_x': 0.60, 'face_y': 0.35},
            {'t': 11.0, 'face_height': 0.34, 'face_x': 0.60, 'face_y': 0.35},
        ]
    }
    caixa = texto.caixa_rosto_da_cena(scenes, start=10.0, end=11.5)
    assert caixa is not None
    assert caixa[2] > 200 and caixa[3] > 200

    previa = tmp_path / 'previa.png'
    res = texto.gerar_previa_estilo(destino=previa, textos=['82%', 'INACREDITÁVEL', 'HYPERGAMY'])
    assert Path(res['arquivo']).is_file()
    with Image.open(previa) as im:
        assert im.size == (1920, 1080)


def test_models_load_plan_texts_e_sobreposicao(tmp_path):
    ok_plan = tmp_path / 'ok.json'
    ok_plan.write_text(json.dumps({
        'texts': [
            {'start': 10.0, 'end': 11.5, 'text': '82%', 'face_box': [100, 100, 300, 300]},
            {'start': 75.0, 'end': 76.5, 'text': 'HYPERGAMY'},
        ]
    }), encoding='utf-8')
    plan = models.load_plan(ok_plan)
    assert len(plan.texts) == 2
    assert len(plan.layers()) == 2

    sobreposto = tmp_path / 'bad.json'
    sobreposto.write_text(json.dumps({
        'texts': [
            {'start': 10.0, 'end': 12.0, 'text': 'UM'},
            {'start': 11.5, 'end': 13.0, 'text': 'DOIS'},
        ]
    }), encoding='utf-8')
    with pytest.raises(ValueError, match='Textos sobrepostos'):
        models.load_plan(sobreposto)


def test_producao_spec_texto_animado_e_relatorio(tmp_path, monkeypatch):
    spec_padrao = tmp_path / 'spec1.json'
    spec_padrao.write_text(json.dumps({
        'videos': [{'nome': 'v1', 'job': 'abc123'}]
    }), encoding='utf-8')
    assert load_spec(spec_padrao).videos[0].texto_animado == 'nao'

    spec_auto = tmp_path / 'spec2.json'
    spec_auto.write_text(json.dumps({
        'videos': [{'nome': 'v1', 'job': 'abc123', 'imagens': 'nao', 'texto_animado': 'auto'}]
    }), encoding='utf-8')
    assert load_spec(spec_auto).videos[0].texto_animado == 'auto'

    job_dir = tmp_path / 'jobs' / 'abc123'
    (job_dir / 'exports' / 'exp1').mkdir(parents=True)
    transcript = {
        'segments': [{
            'id': 0, 'start': 15.0, 'end': 19.0,
            'text': 'Oitenta e dois por cento concordam.',
            'words': [
                {'text': 'Oitenta', 'start': 15.0, 'end': 15.4},
                {'text': 'e', 'start': 15.4, 'end': 15.5},
                {'text': 'dois', 'start': 15.5, 'end': 15.8},
                {'text': 'por', 'start': 15.8, 'end': 16.0},
                {'text': 'cento', 'start': 16.0, 'end': 16.4},
                {'text': 'concordam.', 'start': 16.4, 'end': 17.0},
            ],
        }]
    }
    (job_dir / 'job.json').write_text(json.dumps({
        'job_id': 'abc123',
        'source': {'path': str(tmp_path / 'raw.mp4')},
        'media': {'duration': 40.0, 'fps': 30.0},
    }), encoding='utf-8')
    (job_dir / 'transcript.json').write_text(json.dumps(transcript), encoding='utf-8')
    (job_dir / 'edit.json').write_text(json.dumps({
        'schema': 1, 'revision': 1, 'transcript_hash': digest(transcript),
        'cuts': [], 'protected': [], 'markers': [], 'undo': [], 'history': [],
    }), encoding='utf-8')
    tl = build_timeline(40.0, [], 30.0)
    (job_dir / 'exports' / 'exp1' / 'export.json').write_text(
        json.dumps({'render_id': 'exp1', 'state': 'complete', 'revision': 1}), encoding='utf-8'
    )
    (job_dir / 'exports' / 'exp1' / 'snapshot.json').write_text(
        json.dumps({'revision': 1, 'timeline': tl}), encoding='utf-8'
    )
    (job_dir / 'exports' / 'exp1' / 'video.mp4').write_bytes(b'exp')

    monkeypatch.setattr(resolver, 'duracao', lambda _p: 44.0)  # offset = 4.0 s
    monkeypatch.setattr(suggest, 'LIBRARY_PATH', tmp_path / 'sem_lib.json')
    monkeypatch.setattr(suggest, 'HAZARDS_DIR', tmp_path / 'sem_hazards')
    monkeypatch.setattr(finishing_render, 'render', lambda _b, _p, out: Path(out).write_bytes(b'ok') or {'path': str(out)})

    def ok(_c, _v, _e):
        return {}

    def acabar(ctx, video, _e):
        final = ctx.out / f'{video.nome}-final.mp4'
        final.write_bytes(b'antes')
        return {'resultado': {'duracao_s': 44.0}, 'artefatos': {'final': str(final)}}

    out = tmp_path / 'saida'
    rc = core.executar(
        str(spec_auto),
        out=str(out),
        jobs_dir=str(tmp_path / 'jobs'),
        acoes={
            'processar': ok, 'tropecos': ok, 'exportar': ok,
            'acabar': acabar, 'imagens': core.acao_imagens,
            'auditar': ok, 'thumbs': ok,
        },
        log=lambda *_a, **_k: None,
    )
    assert rc == 0
    plano = json.loads((out / 'v1-imagens.json').read_text(encoding='utf-8'))
    assert len(plano['texts']) == 1
    assert plano['texts'][0]['text'] == '82%'
    assert plano['texts'][0]['start'] == pytest.approx(19.0)  # 15 + 4 offset

    md = (out / 'v1-producao.md').read_text(encoding='utf-8')
    assert '## Textos animados' in md
    assert '82%' in md
    assert 'número forte com unidade' in md


ffmpeg = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg ausente')


@pytest.mark.slow
@ffmpeg
def test_slow_render_texto_animado_em_video_sintetico(tmp_path):
    base = tmp_path / 'base.mp4'
    subprocess.run([
        media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
        '-f', 'lavfi', '-i', 'color=c=black:s=640x360:r=30:d=3',
        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=3',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(base),
    ], check=True)
    out = tmp_path / 'out.mp4'
    plan = models.Plan(texts=[models.Text(start=0.5, end=2.0, text='82%')])
    res = finishing_render.render(base, plan, out, work_dir=tmp_path / 'parts', encoder='libx264')
    assert res['frames'] == 90
    raw = subprocess.run([
        media.binary('ffmpeg'), '-nostdin', '-v', 'error',
        '-ss', '1.25', '-i', str(out),
        '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-',
    ], capture_output=True, check=True).stdout
    frame = np.frombuffer(raw, dtype=np.uint8).reshape((360, 640, 3))
    assert frame.max() > 200
