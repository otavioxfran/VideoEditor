import json
import math
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest

from video_editor import encoding, media
from video_editor.acabamento import core
from video_editor.acabamento.spec import Capitulo, SpecError, load_spec
from video_editor.timeline import build_timeline


def escrever_spec(tmp_path, dados):
    caminho = tmp_path / 'spec.json'
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    return caminho


def test_spec_valido_aplica_padroes(tmp_path):
    spec = load_spec(escrever_spec(tmp_path, {
        'videos': [{'nome': 'video-1', 'job': 'abc123'}],
    }))
    video = spec.videos[0]
    assert video.gancho == []
    assert video.cartao is None
    assert video.desespelhar == []
    assert video.capitulos == []
    assert video.whoosh is True


def test_spec_recusa_nome_com_espaco(tmp_path):
    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{'nome': 'meu video', 'job': 'abc123'}],
        }))
    mensagem = str(erro.value)
    assert 'SPEC inválido' in mensagem
    assert 'videos.0.nome' in mensagem
    assert 'letras' in mensagem


def test_spec_recusa_trecho_invertido(tmp_path):
    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{
                'nome': 'x', 'job': 'abc123',
                'gancho': [[10.0, 10.0]],
            }],
        }))
    assert 'fim precisa ser maior que o início' in str(erro.value)


def test_spec_recusa_desespelhos_sobrepostos(tmp_path):
    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{
                'nome': 'x', 'job': 'abc123',
                'desespelhar': [[1.0, 5.0], [4.0, 6.0]],
            }],
        }))
    assert 'se sobrepor' in str(erro.value)


def test_spec_recusa_campo_desconhecido_e_nome_repetido(tmp_path):
    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{'nome': 'x', 'job': 'abc123', 'extra': 1}],
        }))
    assert 'campo desconhecido' in str(erro.value)

    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [
                {'nome': 'x', 'job': 'abc123'},
                {'nome': 'x', 'job': 'def456'},
            ],
        }))
    assert 'nome repetido' in str(erro.value)


def test_spec_recusa_json_invalido_e_only_desconhecido(tmp_path):
    caminho = tmp_path / 'quebrado.json'
    caminho.write_text('{"videos": [}', encoding='utf-8')
    with pytest.raises(SpecError) as erro:
        load_spec(caminho)
    assert 'JSON inválido' in str(erro.value)

    spec = load_spec(escrever_spec(tmp_path, {
        'videos': [{'nome': 'x', 'job': 'abc123'}],
    }))
    with pytest.raises(SpecError) as erro:
        spec.select(['nao-existe'])
    assert 'vídeo não existe no SPEC' in str(erro.value)
    assert 'Disponíveis: x' in str(erro.value)


def test_conversao_bruto_para_export_com_gancho():
    timeline = build_timeline(100, [
        {'start': 10, 'end': 20},
        {'start': 50, 'end': 55},
    ])
    assert core.trechos_para_export(timeline, [(5, 8), (25, 45), (60, 70)]) == [
        (5.0, 8.0), (15.0, 35.0), (45.0, 55.0),
    ]
    # O gancho é a soma dos pedaços já no tempo do export.
    saida = core.trechos_para_export(timeline, [(25, 45), (60, 70)])
    assert sum(fim - inicio for inicio, fim in saida) == pytest.approx(30.0)


def test_capitulos_deslocados_pelo_gancho():
    timeline = build_timeline(1000, [])
    marcas = [
        Capitulo(t=0.0, titulo='Introdução'),
        {'t': 86.45, 'titulo': 'Meio'},
        {'t': 351.583, 'titulo': 'Fim'},
    ]
    assert core.capitulos_deslocados(marcas, timeline, 4.75) == [
        '0:00 Introdução',
        '1:31 Meio',
        '5:57 Fim',
    ]


def test_ponto_de_corte_sem_desespelho():
    keyframes = [0.0, 4.1666667, 8.3333333, 12.5]
    assert core.ponto_de_corte(6.0, [], keyframes) == pytest.approx(8.3333333)


def test_ponto_de_corte_estende_ate_o_fim_do_desespelho():
    keyframes = [0.0, 4.1666667, 8.3333333, 112.0, 116.0]
    assert core.ponto_de_corte(6.0, [(100.0, 110.0)], keyframes) == pytest.approx(112.0)
    # Um desespelho curto, antes do cartão, não muda o corte.
    assert core.ponto_de_corte(6.0, [(1.0, 6.0)], keyframes) == pytest.approx(8.3333333)


def test_ponto_de_corte_sem_cartao_e_sem_keyframe():
    assert core.ponto_de_corte(None, [], [0.0, 4.1666667]) == pytest.approx(4.1666667)
    with pytest.raises(core.AcabamentoError) as erro:
        core.ponto_de_corte(6.0, [], [0.0, 4.0])
    assert 'keyframe' in str(erro.value)


def test_texto_concat_usa_cabeca_e_cauda_com_inpoint(tmp_path):
    texto = core.texto_concat(tmp_path / 'cabeca.mp4', tmp_path / 'video.mp4', 8.3333333)
    linhas = texto.splitlines()
    assert linhas[0] == f"file '{(tmp_path / 'cabeca.mp4').as_posix()}'"
    assert linhas[1] == f"file '{(tmp_path / 'video.mp4').as_posix()}'"
    assert linhas[2] == 'inpoint 8.333333'


def _export(job_dir, render_id, revision, mtime, state='complete', video=True):
    pasta = job_dir / 'exports' / render_id
    pasta.mkdir(parents=True)
    meta = {'render_id': render_id, 'state': state, 'revision': revision}
    (pasta / 'export.json').write_text(json.dumps(meta), encoding='utf-8')
    if video:
        caminho = pasta / 'video.mp4'
        caminho.write_bytes(b'video')
        import os
        os.utime(caminho, (mtime, mtime))
    return pasta


def test_recusa_export_de_revisao_antiga(tmp_path):
    job_dir = tmp_path / 'job'
    _export(job_dir, 'r1', 3, 1000)
    with pytest.raises(core.AcabamentoError) as erro:
        core.escolher_export(job_dir, 4, nome='x')
    mensagem = str(erro.value)
    assert 'revisão 3' in mensagem
    assert 'revisão 4' in mensagem
    assert 'x:' in mensagem


def test_escolhe_o_ultimo_export_completo_e_ignora_falho(tmp_path):
    job_dir = tmp_path / 'job'
    _export(job_dir, 'r1', 7, 1000)
    _export(job_dir, 'r2', 7, 2000)
    _export(job_dir, 'r3', 7, 3000, state='failed')
    escolhido = core.escolher_export(job_dir, 7)
    assert escolhido['nome'] == 'r2'


def test_recusa_quando_nao_ha_export_completo(tmp_path):
    job_dir = tmp_path / 'job'
    _export(job_dir, 'r1', 7, 1000, state='rendering')
    with pytest.raises(core.AcabamentoError) as erro:
        core.escolher_export(job_dir, 7, nome='x')
    assert 'nenhum export completo' in str(erro.value)
    assert 'Exporte' in str(erro.value)


def test_revisao_do_export_cai_no_snapshot(tmp_path):
    job_dir = tmp_path / 'job'
    pasta = _export(job_dir, 'r1', 8, 1000)
    meta = json.loads((pasta / 'export.json').read_text(encoding='utf-8'))
    meta.pop('revision')
    (pasta / 'export.json').write_text(json.dumps(meta), encoding='utf-8')
    (pasta / 'snapshot.json').write_text(json.dumps({'revision': 8}), encoding='utf-8')
    assert core.escolher_export(job_dir, 8)['nome'] == 'r1'


def test_trilha_numpy_gancho_voz_e_whoosh():
    sr = 1000
    voz = np.full((300, 2), 0.2, dtype=np.float32)
    efeito = np.full((20, 2), 0.5, dtype=np.float32)
    trilha = core.montar_trilha(
        voz, [(0.02, 0.22)], efeito, [(0.0, 0.5)], sr=sr, fade=0.08
    )
    assert trilha.shape == (500, 2)
    # 200 amostras de gancho + 300 de voz; o whoosh entra no começo da voz.
    assert np.allclose(trilha[200:220], voz[:20] + 0.25)
    assert np.allclose(trilha[220:], voz[20:])
    # O fade-out de 80 ms chega a zero no fim do pedaço do gancho.
    assert trilha[199, 0] == pytest.approx(0.0, abs=1e-6)


def test_trilha_numpy_corta_no_teto_e_recusa_mono():
    voz = np.full((10, 2), 1.5, dtype=np.float32)
    trilha = core.montar_trilha(voz, [], None, [], sr=1000)
    assert np.all(trilha == 1.0)
    with pytest.raises(ValueError):
        core.montar_trilha(np.zeros(10, dtype=np.float32), [], None, [], sr=1000)


def test_deslocar_srt_soma_o_gancho():
    texto = '1\n00:00:01,000 --> 00:00:02,500\nOlá\n'
    assert core.deslocar_srt(texto, 4.75) == (
        '1\n00:00:05,750 --> 00:00:07,250\nOlá\n'
    )
    assert core.deslocar_srt(texto, 0) == texto


def test_filtro_hflip_respeita_o_recorte():
    assert core.filtro_hflip([(1.0, 2.0)], base=0.5) == [
        "hflip=enable='between(t\\,0.500000\\,1.500000)'"
    ]
    assert core.recortar_intervalos([(0.0, 10.0)], 2.0, 5.0) == [(2.0, 5.0)]
    assert core.filtro_hflip([(1.0, 1.0)]) == []


def test_planejar_ilhas_calcula_keyframes_e_ignora_trecho_na_cabeca():
    keyframes = [float(t) for t in range(0, 62, 2)]
    corte, ilhas = core.planejar_ilhas(
        8.0, [(1.0, 5.0), (40.5, 44.5)], keyframes, duracao=60.0
    )
    assert corte == pytest.approx(8.0)
    assert len(ilhas) == 1
    assert ilhas[0]['inicio'] == pytest.approx(40.0)
    assert ilhas[0]['fim'] == pytest.approx(46.0)
    assert ilhas[0]['ate_o_fim'] is False
    assert ilhas[0]['trechos'] == [(40.5, 44.5)]

    # Trecho após o último keyframe estende a ilha até o fim do vídeo.
    _, ilhas_fim = core.planejar_ilhas(4.0, [(57.0, 59.5)], keyframes[:-1], duracao=60.0)
    assert len(ilhas_fim) == 1
    assert ilhas_fim[0]['inicio'] == pytest.approx(56.0)
    assert ilhas_fim[0]['fim'] == pytest.approx(60.0)
    assert ilhas_fim[0]['ate_o_fim'] is True


def test_planejar_ilhas_funde_trechos_proximos_e_adjacentes_a_cabeca():
    keyframes = [float(t) for t in range(0, 62, 2)]
    # Trecho colado na cabeça se funde com ela; dois trechos próximos viram uma ilha;
    # trecho distante vira outra ilha separada.
    corte, ilhas = core.planejar_ilhas(
        8.0,
        [(9.0, 11.0), (20.5, 21.5), (22.5, 23.5), (40.5, 44.5)],
        keyframes,
        duracao=60.0,
        folga=2.0,
    )
    assert corte == pytest.approx(12.0)
    assert len(ilhas) == 2
    assert ilhas[0]['inicio'] == pytest.approx(20.0)
    assert ilhas[0]['fim'] == pytest.approx(24.0)
    assert ilhas[0]['trechos'] == [(20.5, 21.5), (22.5, 23.5)]
    assert ilhas[1]['inicio'] == pytest.approx(40.0)
    assert ilhas[1]['fim'] == pytest.approx(46.0)


def test_texto_concat_ilhas_com_inpoint_outpoint(tmp_path):
    cabeca = tmp_path / 'cabeca.mp4'
    src = tmp_path / 'video.mp4'
    ilha1 = tmp_path / 'ilha_00.mp4'
    ilha2 = tmp_path / 'ilha_01.mp4'
    texto = core.texto_concat_ilhas(
        cabeca, 4.0, src, 4.0,
        [
            (ilha1, 20.0, 24.0, 120, False),
            (ilha2, 40.0, 46.0, 180, False),
        ],
        duracao_src=60.0,
        fps=30.0,
        dts_keyframes={20.0: 19.9, 40.0: 39.9},
    )
    linhas = texto.splitlines()
    assert linhas[0] == 'ffconcat version 1.0'
    assert f"file '{cabeca.as_posix()}'" in linhas
    assert 'inpoint 4.000000' in linhas
    # outpoint usa meio quadro antes do DTS do keyframe (19.9 - 1/60 = 19.883333).
    assert 'outpoint 19.883333' in linhas
    assert f"file '{ilha1.as_posix()}'" in linhas
    assert 'inpoint 24.000000' in linhas
    assert 'outpoint 39.883333' in linhas
    assert f"file '{ilha2.as_posix()}'" in linhas
    assert 'inpoint 46.000000' in linhas

    # Sem sobra após a última ilha, não há novo inpoint no fim.
    texto_fim = core.texto_concat_ilhas(
        cabeca, 4.0, src, 4.0,
        [(ilha1, 56.0, 60.0, 120, True)],
        duracao_src=60.0,
        fps=30.0,
        dts_keyframes={56.0: 55.9},
    )
    assert 'inpoint 60.000000' not in texto_fim


def test_verificar_mux_e_fallback_automatico(tmp_path, monkeypatch, capsys):
    final = tmp_path / 'out.mp4'
    monkeypatch.setattr(core, '_quadros_video', lambda _: (1800, 60.0))
    core.verificar_mux(final, 1800, 30.0)

    monkeypatch.setattr(core, '_quadros_video', lambda _: (1802, 60.067))
    with pytest.raises(core.AcabamentoError) as erro:
        core.verificar_mux(final, 1800, 30.0)
    assert 'verificação pós-mux divergente' in str(erro.value)

    # Simula falha no caminho em ilhas e verifica que executar_video cai para "desde 0".
    jobs = tmp_path / 'jobs'
    job = jobs / 'jobfb'
    export = job / 'exports' / 'r1'
    export.mkdir(parents=True)
    video = export / 'video.mp4'
    video.write_bytes(b'fake')
    (job / 'job.json').write_text(json.dumps({
        'job_id': 'jobfb', 'media': {'duration': 60.0, 'fps': 30},
    }), encoding='utf-8')
    (job / 'edit.json').write_text(json.dumps({
        'schema': 1, 'revision': 1, 'cuts': [],
    }), encoding='utf-8')
    (export / 'export.json').write_text(json.dumps({
        'render_id': 'r1', 'state': 'complete', 'revision': 1, 'actual_codec': 'libx264',
    }), encoding='utf-8')
    spec = load_spec(escrever_spec(tmp_path, {
        'jobs': str(jobs).replace('\\', '/'),
        'videos': [{
            'nome': 'fb', 'job': 'jobfb', 'desespelhar': [[40.0, 45.0]], 'whoosh': False,
        }],
    }))

    monkeypatch.setattr(core.media, 'probe', lambda p: {
        'duration': 60.0, 'video_duration': 60.0, 'fps': 30.0,
        'width': 320, 'height': 180, 'variable_frame_rate': False,
    })
    monkeypatch.setattr(core, '_propriedades_video', lambda *_: {
        'timescale': 7680, 'timescale_exato': True, 'nb_frames': 1800,
        'duration': 60.0, 'has_b_frames': 2,
    })
    monkeypatch.setattr(core, '_keyframes_no_intervalo', lambda *_: [(2.0, 1.933), (40.0, 39.933), (46.0, 45.933)])
    monkeypatch.setattr(core, 'preparar_fonte', lambda *a, **k: (tmp_path / 'w.wav', [], 0.0))
    monkeypatch.setattr(core, 'montar_audio', lambda *a, **k: None)
    monkeypatch.setattr(core.encoding, 'encoder_available', lambda *_: True)

    chamadas = []
    monkeypatch.setattr(
        core, '_executar_em_ilhas',
        lambda *a, **k: (_ for _ in ()).throw(core.AcabamentoError('divergência simulada')),
    )
    monkeypatch.setattr(
        core, 'encode_cabeca',
        lambda src, info, saida, des, corte, *a, **k: chamadas.append(('encode_cabeca', corte)),
    )
    monkeypatch.setattr(
        core, 'mux_final',
        lambda dest, cab, src, corte, *a, **k: chamadas.append(('mux_final', corte)) or dest,
    )

    resultado = core.executar_video(spec, spec.videos[0], tmp_path / 'saida')
    saida_log = capsys.readouterr().out
    assert 'refazendo desde 0' in saida_log
    assert resultado['ilhas'] == 0
    assert resultado['corte_s'] == pytest.approx(46.0)
    assert chamadas == [('encode_cabeca', 46.0), ('mux_final', 46.0)]


# --------------------------------------------------------------------------
# Teste lento: vídeo sintético de verdade, sem GPU e sem jobs/.
# --------------------------------------------------------------------------

@pytest.mark.slow
def test_acabamento_com_video_sintetico(tmp_path):
    ffmpeg = shutil.which('ffmpeg')
    ffprobe = shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        pytest.skip('FFmpeg não está no PATH')

    jobs = tmp_path / 'jobs'
    job = jobs / 'jobteste'
    export = job / 'exports' / 'r1'
    export.mkdir(parents=True)
    video = export / 'video.mp4'
    card = tmp_path / 'card.mov'

    fps = 30
    timescale = encoding.exact_timescale(fps)
    # Padrão estático e assimétrico: o hflip troca as caixas de lado.
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', f'color=c=0x334455:s=320x180:r={fps}:d=6',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=6',
        '-vf', 'drawbox=x=20:y=20:w=80:h=140:color=red@1:t=fill,'
               'drawbox=x=220:y=20:w=80:h=140:color=blue@1:t=fill',
        '-c:v', 'libx264', '-preset', 'veryfast', '-g', '30', '-keyint_min', '30',
        '-sc_threshold', '0', '-pix_fmt', 'yuv420p',
        '-video_track_timescale', str(timescale),
        '-c:a', 'aac', '-b:a', '128k', '-shortest', str(video),
    ], check=True)
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error', '-y', '-f', 'lavfi',
        '-i', 'color=c=red@1:s=80x40:r=30:d=1', '-c:v', 'qtrle', str(card),
    ], check=True)

    (job / 'job.json').write_text(json.dumps({
        'job_id': 'jobteste',
        'media': {'duration': 6.0, 'fps': fps},
    }), encoding='utf-8')
    (job / 'edit.json').write_text(json.dumps({
        'schema': 1, 'revision': 1, 'cuts': [],
    }), encoding='utf-8')
    (export / 'export.json').write_text(json.dumps({
        'render_id': 'r1', 'state': 'complete', 'revision': 1,
        'actual_codec': 'libx264',
    }), encoding='utf-8')
    (export / 'snapshot.json').write_text(json.dumps({
        'revision': 1, 'config': {},
    }), encoding='utf-8')

    spec = escrever_spec(tmp_path, {
        'jobs': str(jobs).replace('\\', '/'),
        'videos': [{
            'nome': 'teste',
            'job': 'jobteste',
            'gancho': [[2.0, 2.5]],
            'cartao': str(card).replace('\\', '/'),
            'desespelhar': [[0.5, 1.0]],
            'capitulos': [{'t': 0.0, 'titulo': 'Início'}],
            'whoosh': False,
        }],
    })
    saida = tmp_path / 'saida'
    assert core.run(str(spec), out=str(saida)) == 0

    final = saida / 'teste-final.mp4'
    info = media.probe(final)
    assert info['duration'] == pytest.approx(6.5, abs=1 / fps)
    quadros = int(subprocess.run([
        ffprobe, '-v', 'error', '-count_frames', '-select_streams', 'v',
        '-show_entries', 'stream=nb_read_frames', '-of', 'csv=p=0', str(final),
    ], capture_output=True, text=True, check=True).stdout.strip())
    assert quadros == pytest.approx(195, abs=1)

    def quadro(caminho, tempo):
        bruto = subprocess.run([
            ffmpeg, '-nostdin', '-v', 'error', '-ss', f'{tempo:.3f}',
            '-i', str(caminho), '-frames:v', '1', '-pix_fmt', 'rgb24',
            '-f', 'rawvideo', '-',
        ], capture_output=True, check=True).stdout
        return np.frombuffer(bruto, np.uint8).reshape(180, 320, 3).astype(np.int16)

    def diferenca(a, b):
        return float(np.mean(np.abs(a - b)))

    # 1,3 s no final = 0,8 s no export, dentro do trecho desespelhado.
    espelhado = quadro(final, 1.3)
    original = quadro(video, 0.8)
    assert diferenca(espelhado, original[:, ::-1]) < diferenca(espelhado, original)

    # 4,0 s no final = 3,5 s no export, fora do trecho desespelhado.
    normal = quadro(final, 4.0)
    referencia = quadro(video, 3.5)
    assert diferenca(normal, referencia) < diferenca(normal, referencia[:, ::-1])

    assert not (saida / 'teste.srt').is_file()  # export sintético não tem legenda
    capitulos = (saida / 'teste-capitulos.txt').read_text(encoding='utf-8')
    assert capitulos == '0:00 Início\n'


@pytest.mark.slow
def test_acabamento_ilha_desespelho_no_fim_com_bframes(tmp_path):
    ffmpeg = shutil.which('ffmpeg')
    ffprobe = shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        pytest.skip('FFmpeg não está no PATH')

    jobs = tmp_path / 'jobs'
    job = jobs / 'jobilha'
    export = job / 'exports' / 'r1'
    export.mkdir(parents=True)
    video = export / 'video.mp4'
    card = tmp_path / 'card.mov'

    fps = 30
    duracao = 60
    timescale = encoding.exact_timescale(fps)
    codec = encoding.pick_encoder()
    extra_kf = (
        ['-keyint_min', '60', '-sc_threshold', '0']
        if codec == 'libx264'
        else ['-no-scenecut', '1']
    )
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', f'testsrc=s=320x180:r={fps}:d={duracao}',
        '-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=48000:duration={duracao}',
        *encoding.encoder_args(codec, {}, {'width': 320, 'height': 180, 'fps': fps}),
        '-g', '60', *extra_kf, '-bf', '3', '-pix_fmt', 'yuv420p',
        '-video_track_timescale', str(timescale),
        '-c:a', 'aac', '-b:a', '128k', '-shortest', str(video),
    ], check=True)
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error', '-y', '-f', 'lavfi',
        '-i', 'color=c=red@1:s=80x40:r=30:d=1', '-c:v', 'qtrle', str(card),
    ], check=True)

    (job / 'job.json').write_text(json.dumps({
        'job_id': 'jobilha',
        'media': {'duration': float(duracao), 'fps': fps},
    }), encoding='utf-8')
    (job / 'edit.json').write_text(json.dumps({
        'schema': 1, 'revision': 1, 'cuts': [],
    }), encoding='utf-8')
    (export / 'export.json').write_text(json.dumps({
        'render_id': 'r1', 'state': 'complete', 'revision': 1,
        'actual_codec': codec,
    }), encoding='utf-8')
    (export / 'snapshot.json').write_text(json.dumps({
        'revision': 1, 'config': {},
    }), encoding='utf-8')

    spec = load_spec(escrever_spec(tmp_path, {
        'jobs': str(jobs).replace('\\', '/'),
        'videos': [{
            'nome': 'ilha',
            'job': 'jobilha',
            'gancho': [],
            'cartao': str(card).replace('\\', '/'),
            'desespelhar': [[40.0, 45.0]],
            'whoosh': False,
        }],
    }))
    saida = tmp_path / 'saida'
    resultado = core.executar_video(spec, spec.videos[0], saida)
    assert resultado['ilhas'] == 1
    assert resultado['corte_s'] == pytest.approx(4.0)

    final = Path(resultado['video'])
    pts_linhas = subprocess.run([
        ffprobe, '-v', 'error', '-select_streams', 'v',
        '-show_entries', 'frame=pts_time', '-of', 'csv=p=0', str(final),
    ], capture_output=True, text=True, check=True).stdout.strip().splitlines()
    pts = [float(item.rstrip(',')) for item in pts_linhas]
    assert len(pts) == duracao * fps
    assert pts[0] == pytest.approx(0.0, abs=1e-4)
    for anterior, proximo in zip(pts, pts[1:]):
        assert (proximo - anterior) == pytest.approx(1.0 / fps, abs=1e-3)

    def quadro(caminho, tempo):
        bruto = subprocess.run([
            ffmpeg, '-nostdin', '-v', 'error', '-ss', f'{tempo:.3f}',
            '-i', str(caminho), '-frames:v', '1', '-pix_fmt', 'rgb24',
            '-f', 'rawvideo', '-',
        ], capture_output=True, check=True).stdout
        return np.frombuffer(bruto, np.uint8).reshape(180, 320, 3)

    def psnr(a, b):
        mse = float(np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2))
        return 99.0 if mse == 0 else 10.0 * math.log10((255.0 ** 2) / mse)

    # Quadro no meio da ilha (42,5 s) deve bater com o hflip do fonte (PSNR > 40).
    assert psnr(quadro(final, 42.5), quadro(video, 42.5)[:, ::-1]) > 40.0

    # Quadros fora da cabeça e da ilha devem ser idênticos ao fonte (PSNR > 50).
    for tempo in (10.0, 30.0, 50.0):
        assert psnr(quadro(final, tempo), quadro(video, tempo)) > 50.0


def test_filtro_hflip_com_fps_inclui_o_quadro_do_inicio():
    # 60 fps: folga de 1/4 de quadro antes e depois, nunca abaixo de zero.
    assert core.filtro_hflip([(10.0, 12.0)], base=0.0, fps=60) == [
        r"hflip=enable='between(t\,9.995833\,12.004167)'"
    ]
    assert core.filtro_hflip([(0.0, 1.0)], fps=60)[0].startswith(
        r"hflip=enable='between(t\,0.000000")
