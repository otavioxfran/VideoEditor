import json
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
