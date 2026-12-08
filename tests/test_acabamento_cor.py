"""Testes rápidos da correção leve de cor e prévia A/B (sem rede e sem jobs/)."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from video_editor import encoding
from video_editor.acabamento import cor, core as acabamento_core
from video_editor.acabamento.spec import SpecError as AcabamentoSpecError
from video_editor.acabamento.spec import load_spec as load_acabamento_spec
from video_editor.producao import core as producao_core
from video_editor.producao.spec import SpecError as ProducaoSpecError
from video_editor.producao.spec import assinatura_spec, load_spec as load_producao_spec
from video_editor.timeline import build_timeline


def _quadro_bgr(r, g, b, largura=160, altura=90):
    quadro = np.empty((altura, largura, 3), dtype=np.uint8)
    quadro[:, :, 0] = int(b)
    quadro[:, :, 1] = int(g)
    quadro[:, :, 2] = int(r)
    return quadro


def _escrever_json(caminho, dados):
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    return caminho


def test_quadro_amarelado_calcula_correcao_mais_fria():
    # Parede/fundo amarelado (R e G altos, B baixo) e luminância razoável.
    quadro = _quadro_bgr(175, 162, 102)
    res = cor.analisar_quadros([quadro], usar_yunet=False)
    assert res['corrigir'] is True
    assert res['bb'] > res['rr']
    assert 0.92 <= res['rr'] <= 1.08
    assert 0.92 <= res['gg'] <= 1.08
    assert 0.92 <= res['bb'] <= 1.08
    assert 0.90 <= res['gamma'] <= 1.10
    assert 0.95 <= res['saturation'] <= 1.08
    assert 'colorchannelmixer=' in res['filtro']
    assert 'fria' in res['resumo']


def test_quadro_escuro_calcula_aumento_de_gama():
    quadro = _quadro_bgr(55, 55, 55)
    res = cor.analisar_quadros([quadro], usar_yunet=False)
    assert res['corrigir'] is True
    assert res['rr'] == 1.0 and res['gg'] == 1.0 and res['bb'] == 1.0
    assert 1.0 < res['gamma'] <= 1.10
    assert 'eq=gamma=' in res['filtro']
    assert 'brilho' in res['resumo']
    assert '+' in res['resumo']


def test_quadro_normal_nao_corrige_nada():
    # Cinza neutro com luminância no centro da faixa normal.
    quadro = _quadro_bgr(128, 128, 128)
    res_neutro = cor.analisar_quadros([quadro], usar_yunet=False)
    assert res_neutro['corrigir'] is False
    assert res_neutro['rr'] == 1.0 and res_neutro['gg'] == 1.0 and res_neutro['bb'] == 1.0
    assert res_neutro['gamma'] == 1.0
    assert res_neutro['saturation'] == 1.0
    assert res_neutro['filtro'] == ''
    assert 'sem correção' in res_neutro['resumo']

    # Quadro equilibrado com cor natural (parede neutra + faixa colorida moderada).
    equilibrado = _quadro_bgr(128, 127, 126, largura=200, altura=120)
    equilibrado[20:100, 70:130] = (90, 120, 165)  # BGR moderado (sat ~ 115 nessa área)
    res_eq = cor.analisar_quadros([equilibrado], face_boxes=[(70, 20, 60, 80)], usar_yunet=False)
    assert res_eq['corrigir'] is False
    assert res_eq['filtro'] == ''


def test_rosto_nao_suja_balanco_do_fundo_e_guia_brilho():
    # Parede neutra (128, 128, 128), mas rosto quente e escuro no centro.
    quadro = _quadro_bgr(128, 128, 128, largura=240, altura=160)
    # Rosto escuro e alaranjado no centro (x=90, y=30, w=60, h=60) -> BGR (45, 58, 92).
    quadro[30:90, 90:150] = (45, 58, 92)
    res = cor.analisar_quadros([quadro], face_boxes=[(90, 30, 60, 60)], usar_yunet=False)
    # O fundo é neutro, então o balanço de branco não esfria por causa da pele.
    assert res['rr'] == 1.0 and res['gg'] == 1.0 and res['bb'] == 1.0
    # Porém o rosto escuro puxa a luminância de referência para baixo e levanta o gama.
    assert res['corrigir'] is True
    assert res['gamma'] > 1.0
    assert res['metricas']['luma_rosto'] is not None


@pytest.mark.parametrize(
    'r,g,b',
    [
        (240, 210, 40),   # amarelo extremo + saturado
        (30, 80, 220),    # azul extremo + saturado
        (12, 12, 12),     # breu
        (245, 245, 245),  # estourado
        (140, 125, 118),  # baixa saturação
    ],
)
def test_limites_duros_nunca_sao_ultrapassados(r, g, b):
    quadro = _quadro_bgr(r, g, b)
    res = cor.analisar_quadros([quadro], usar_yunet=False)
    assert 0.92 <= res['rr'] <= 1.08
    assert 0.92 <= res['gg'] <= 1.08
    assert 0.92 <= res['bb'] <= 1.08
    assert 0.90 <= res['gamma'] <= 1.10
    assert 0.95 <= res['saturation'] <= 1.08


def test_filtro_ffmpeg_com_e_sem_intervalos():
    correcao = dict(rr=0.95, gg=1.01, bb=1.04, gamma=1.06, saturation=1.02, corrigir=True)
    sem_intervalo = cor.filtro_ffmpeg(correcao)
    assert sem_intervalo == 'colorchannelmixer=rr=0.950:gg=1.010:bb=1.040,eq=gamma=1.060:saturation=1.020'

    com_intervalo = cor.filtro_ffmpeg(correcao, intervalos=[(10.0, 15.0), (20.0, 25.0)], base=5.0, fps=30)
    assert "enable='between(t\\,4.991667\\,10.008333)+between(t\\,14.991667\\,20.008333)'" in com_intervalo
    assert com_intervalo.count("enable='") == 2

    assert cor.filtro_ffmpeg(correcao, intervalos=[]) == ''
    assert cor.filtro_ffmpeg(dict(corrigir=False)) == ''


def test_spec_campo_cor_padrao_validacao_e_passagem(tmp_path):
    spec_padrao = load_producao_spec(_escrever_json(
        tmp_path / 'p1.json',
        {'videos': [{'nome': 'v', 'job': 'abc123'}]},
    ))
    assert spec_padrao.videos[0].cor == 'nao'

    spec_auto = load_producao_spec(_escrever_json(
        tmp_path / 'p2.json',
        {'videos': [{'nome': 'v', 'job': 'abc123', 'cor': 'AUTO'}]},
    ))
    assert spec_auto.videos[0].cor == 'auto'

    spec_acento = load_producao_spec(_escrever_json(
        tmp_path / 'p3.json',
        {'videos': [{'nome': 'v', 'job': 'abc123', 'cor': 'Não'}]},
    ))
    assert spec_acento.videos[0].cor == 'nao'

    assert assinatura_spec(spec_padrao, spec_padrao.videos[0]) != assinatura_spec(
        spec_auto, spec_auto.videos[0]
    )

    ctx = producao_core.Contexto(
        spec=spec_auto, out=tmp_path / 'out', jobs_dir=tmp_path / 'jobs',
        log=lambda *_args: None,
    )
    derivado = producao_core.montar_spec_acabamento(ctx, spec_auto.videos[0], 'abc123')
    assert derivado['videos'][0]['cor'] == 'auto'

    with pytest.raises(ProducaoSpecError) as erro:
        load_producao_spec(_escrever_json(
            tmp_path / 'pinv.json',
            {'videos': [{'nome': 'v', 'job': 'abc123', 'cor': 'instagram'}]},
        ))
    assert 'use "auto" ou "nao"' in str(erro.value)

    acab_spec = load_acabamento_spec(_escrever_json(
        tmp_path / 'a1.json',
        {'videos': [{'nome': 'v', 'job': 'abc123', 'cor': 'auto'}]},
    ))
    assert acab_spec.videos[0].cor == 'auto'

    with pytest.raises(AcabamentoSpecError):
        load_acabamento_spec(_escrever_json(
            tmp_path / 'a2.json',
            {'videos': [{'nome': 'v', 'job': 'abc123', 'cor': 'talvez'}]},
        ))


def test_intervalos_camera_do_job_respeita_keep_misto(tmp_path):
    job_dir = tmp_path / 'job1'
    visual = job_dir / 'visual'
    visual.mkdir(parents=True)
    # 0..3s camera, 3..6s tela, 6..10s camera; corte de 2..4s no edit.
    samples = [
        {'t': float(t), 'face_height': 0.30 if (t < 3 or t >= 6) else 0.05}
        for t in range(10)
    ]
    _escrever_json(visual / 'scenes.json', {'state': 'ok', 'sample_fps': 1.0, 'samples': samples})
    timeline = build_timeline(10.0, [{'start': 2.0, 'end': 4.0}], fps=30.0)
    # Keeps em saída: [0, 2] (src 0..2 = cam) e [2, 8] (src 4..6 = tela, src 6..10 = cam -> out 4..8).
    intervalos = cor.intervalos_camera_do_job(job_dir, timeline=timeline)
    assert len(intervalos) == 2
    assert intervalos[0][0] == pytest.approx(0.0)
    assert intervalos[0][1] == pytest.approx(2.0)
    assert intervalos[1][0] == pytest.approx(4.0)
    assert intervalos[1][1] == pytest.approx(8.0)


def test_acabamento_cor_auto_e_previa_ab(tmp_path, monkeypatch):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('FFmpeg não está no PATH')

    jobs = tmp_path / 'jobs'
    job = jobs / 'jobcor'
    export = job / 'exports' / 'r1'
    visual = job / 'visual'
    export.mkdir(parents=True)
    visual.mkdir(parents=True)
    video = export / 'video.mp4'

    fps = 30
    timescale = encoding.exact_timescale(fps)
    # 0..2s amarelado/escuro (cena camera simulada), 2..4s fundo azul-esverdeado (cena tela simulada).
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', f'color=c=0x887a46:s=320x180:r={fps}:d=2',
        '-f', 'lavfi', '-i', f'color=c=0x33aa66:s=320x180:r={fps}:d=2',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=4',
        '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]',
        '-map', '[v]', '-map', '2:a',
        '-c:v', 'libx264', '-preset', 'veryfast', '-g', '30', '-keyint_min', '30',
        '-sc_threshold', '0', '-pix_fmt', 'yuv420p',
        '-video_track_timescale', str(timescale),
        '-c:a', 'aac', '-b:a', '128k', '-shortest', str(video),
    ], check=True)

    _escrever_json(job / 'job.json', {
        'job_id': 'jobcor',
        'source': {'path': str(video)},
        'media': {'duration': 4.0, 'fps': fps},
    })
    _escrever_json(job / 'edit.json', {'schema': 1, 'revision': 1, 'cuts': []})
    _escrever_json(export / 'export.json', {
        'render_id': 'r1', 'state': 'complete', 'revision': 1, 'actual_codec': 'libx264',
    })
    _escrever_json(export / 'snapshot.json', {'revision': 1, 'config': {}})
    _escrever_json(visual / 'scenes.json', {
        'state': 'ok',
        'sample_fps': 1.0,
        'samples': [
            {'t': 0.0, 'face_height': 0.30},
            {'t': 1.0, 'face_height': 0.30},
            {'t': 2.0, 'face_height': 0.05},
            {'t': 3.0, 'face_height': 0.05},
        ],
    })

    # 1. Prévia A/B em 3 momentos (gerando dentro da pasta temporária).
    previa_jpg = tmp_path / 'previa.jpg'
    res_previa = cor.gerar_previa('jobcor', segundos=0.5, jobs_dir=jobs, out=previa_jpg)
    assert previa_jpg.is_file()
    assert res_previa['correcao']['corrigir'] is True
    assert len(res_previa['momentos']) >= 1
    with Image.open(previa_jpg) as im:
        assert im.width == 1924
        assert im.height == 64 + len(res_previa['momentos']) * 540 + (len(res_previa['momentos']) - 1) * 4

    # 2. Acabamento com cor: auto (codificação única, corrige só a cena câmera [0..2s]).
    spec_path = _escrever_json(tmp_path / 'spec.json', {
        'jobs': str(jobs).replace('\\', '/'),
        'videos': [{
            'nome': 'cor-teste',
            'job': 'jobcor',
            'whoosh': False,
            'cor': 'auto',
        }],
    })
    saida = tmp_path / 'saida'
    assert acabamento_core.run(str(spec_path), out=str(saida)) == 0
    final = saida / 'cor-teste-final.mp4'
    assert final.is_file()

    def _rgb_em(caminho, tempo):
        bruto = subprocess.run([
            ffmpeg, '-nostdin', '-v', 'error', '-ss', f'{tempo:.2f}',
            '-i', str(caminho), '-frames:v', '1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-',
        ], capture_output=True, check=True).stdout
        return np.frombuffer(bruto, np.uint8).reshape(180, 320, 3).mean(axis=(0, 1))

    cam_antes = _rgb_em(video, 1.0)
    cam_depois = _rgb_em(final, 1.0)
    # Na cena câmera amarelada, o vermelho cai e a distância R - B (amarelado) diminui.
    assert cam_depois[0] < cam_antes[0] - 5.0
    assert (cam_depois[0] - cam_depois[2]) < (cam_antes[0] - cam_antes[2]) - 8.0
    assert cam_depois[2] >= cam_antes[2]

    tela_antes = _rgb_em(video, 3.0)
    tela_depois = _rgb_em(final, 3.0)
    # Na cena tela, as cores permanecem preservadas (diferença apenas de codec/conversão).
    assert float(np.max(np.abs(tela_depois - tela_antes))) < 6.0


def test_nunca_mexe_no_verde():
    from video_editor.acabamento import cor
    med = dict(bg_rgb=(200.0, 170.0, 185.0), luma_geral=130.0, p95_luma=220.0, luma_rosto=None,
               pele_rgb=None, sat=40.0, face_box=None)
    c = cor.calcular_correcao([med] * 5)
    assert c['gg'] == 1.0
    assert c['rr'] < 1.0
