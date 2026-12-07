"""Testes do export em lotes paralelos (rápidos com mock e slow com vídeo sintético)."""
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from video_editor import encoding, media, observabilidade as obs
from video_editor.export import renderer
from video_editor.timeline import build_timeline


def _snapshot(tmp_path, keeps, **config_extra):
    source = tmp_path / 'source.mp4'
    if not source.exists():
        source.write_bytes(b'raw')
    duration = sum(k['source_end'] - k['source_start'] for k in keeps)
    config = dict(renderer.DEFAULT_CONFIG, hardware_decode=False)
    config.update(config_extra)
    return dict(
        source=dict(path=str(source)),
        protected_sources=[],
        media=dict(width=1920, height=1080, fps=30, origin=0, timing_contract=2, tail_padding=0),
        timeline=dict(keeps=keeps, duration=duration),
        transcript=dict(segments=[]),
        config=config,
    )


def _keeps_em_lotes(quantidade):
    # Gaps >= 10 s forçam um lote por trecho mantido.
    return [
        dict(source_start=i * 15.0, source_end=i * 15.0 + 1.0, output_start=float(i), output_end=float(i + 1))
        for i in range(quantidade)
    ]


def _lote_do_argumento(arguments):
    for arg in arguments:
        m = re.search(r'part-(\d{4})\.mov$', str(arg))
        if m:
            return int(m.group(1))
    return None


def _stub_probe(duration):
    return lambda path: dict(duration=duration, width=1920, height=1080, fps=30)


def test_ordem_do_manifest_e_graphs_preservada_quando_lotes_terminam_fora_de_ordem(tmp_path, monkeypatch):
    keeps = _keeps_em_lotes(4)
    snapshot = _snapshot(tmp_path, keeps, export_parallel=4)
    output = tmp_path / 'exports' / 'run1' / 'video.mp4'
    output.parent.mkdir(parents=True)
    lock = threading.Lock()
    concluidos = []

    def fake_execute(arguments):
        lote = _lote_do_argumento(arguments)
        if lote is not None:
            # Lote 0 demora mais, lote 3 termina primeiro.
            time.sleep((3 - lote) * 0.03)
            with lock:
                concluidos.append(lote)
        Path(arguments[-1]).write_bytes(b'ok')
        return SimpleNamespace(returncode=0, stderr='')

    monkeypatch.setattr(renderer, '_execute', fake_execute)
    monkeypatch.setattr(renderer.media, 'probe', _stub_probe(4.0))

    info = renderer.render(snapshot, output, tmp_path)
    assert info['render_batches'] == 4
    assert concluidos != [0, 1, 2, 3]

    manifest = (output.parent / 'concat.txt').read_text(encoding='utf-8').splitlines()
    arquivos = [linha for linha in manifest if linha.startswith('file ')]
    assert arquivos == [
        "file 'part-0000.mov'",
        "file 'part-0001.mov'",
        "file 'part-0002.mov'",
        "file 'part-0003.mov'",
    ]
    graph = (output.parent / 'filtergraph.txt').read_text(encoding='utf-8').splitlines()
    assert graph[1:] == [
        'filtergraph-0000.txt',
        'filtergraph-0001.txt',
        'filtergraph-0002.txt',
        'filtergraph-0003.txt',
    ]

    linhas = obs.ler_metricas(tmp_path / obs.ARQUIVO)
    export_linha = next(item for item in linhas if item['etapa'] == 'export')
    lote_linhas = [item for item in linhas if item['etapa'] == 'export/lote']
    assert export_linha['extra']['paralelo'] == 4
    assert len(lote_linhas) == 4
    assert {item['extra']['run'] for item in [export_linha, *lote_linhas]} == {export_linha['extra']['run']}


def test_export_parallel_1_mantem_execucao_em_serie(tmp_path, monkeypatch):
    keeps = _keeps_em_lotes(4)
    snapshot = _snapshot(tmp_path, keeps, export_parallel=1)
    output = tmp_path / 'exports' / 'run1' / 'video.mp4'
    output.parent.mkdir(parents=True)
    lock = threading.Lock()
    ativos = 0
    max_ativos = 0
    ordem = []

    def fake_execute(arguments):
        nonlocal ativos, max_ativos
        lote = _lote_do_argumento(arguments)
        with lock:
            ativos += 1
            max_ativos = max(max_ativos, ativos)
        try:
            time.sleep(0.01)
            if lote is not None:
                ordem.append(lote)
                if lote == 1:
                    return SimpleNamespace(returncode=1, stderr='erro simples')
            Path(arguments[-1]).write_bytes(b'ok')
            return SimpleNamespace(returncode=0, stderr='')
        finally:
            with lock:
                ativos -= 1

    monkeypatch.setattr(renderer, '_execute', fake_execute)
    with pytest.raises(RuntimeError, match='erro simples'):
        renderer.render(snapshot, output, tmp_path)

    assert max_ativos == 1
    assert ordem == [0, 1]
    linhas = obs.ler_metricas(tmp_path / obs.ARQUIVO)
    export_linha = next(item for item in linhas if item['etapa'] == 'export')
    assert export_linha['extra']['paralelo'] == 1


@pytest.mark.parametrize('limite', [2, 3])
def test_limite_de_n_processos_simultaneos(tmp_path, monkeypatch, limite):
    keeps = _keeps_em_lotes(6)
    snapshot = _snapshot(tmp_path, keeps, export_parallel=limite)
    output = tmp_path / 'exports' / f'run-{limite}' / 'video.mp4'
    output.parent.mkdir(parents=True)
    lock = threading.Lock()
    ativos = 0
    max_ativos = 0
    barreira = threading.Barrier(limite, timeout=5)

    def fake_execute(arguments):
        nonlocal ativos, max_ativos
        lote = _lote_do_argumento(arguments)
        with lock:
            ativos += 1
            max_ativos = max(max_ativos, ativos)
        try:
            if lote is not None and lote < limite:
                barreira.wait()
            time.sleep(0.02)
            Path(arguments[-1]).write_bytes(b'ok')
            return SimpleNamespace(returncode=0, stderr='')
        finally:
            with lock:
                ativos -= 1

    monkeypatch.setattr(renderer, '_execute', fake_execute)
    monkeypatch.setattr(renderer.media, 'probe', _stub_probe(6.0))
    renderer.render(snapshot, output, tmp_path)
    assert max_ativos == limite


def test_falha_num_lote_cancela_pendentes_espera_em_curso_e_devolve_primeiro_erro(tmp_path, monkeypatch):
    keeps = _keeps_em_lotes(5)
    snapshot = _snapshot(tmp_path, keeps, export_parallel=2, video_codec='libx264')
    output = tmp_path / 'exports' / 'run1' / 'video.mp4'
    output.parent.mkdir(parents=True)
    lote0_entrou = threading.Event()
    lote1_falhou = threading.Event()
    lote0_terminou = threading.Event()
    chamados = []
    lock = threading.Lock()

    def fake_execute(arguments):
        lote = _lote_do_argumento(arguments)
        with lock:
            chamados.append(lote)
        if lote == 0:
            lote0_entrou.set()
            assert lote1_falhou.wait(timeout=5)
            time.sleep(0.05)
            lote0_terminou.set()
            return SimpleNamespace(returncode=2, stderr='falha lote 0')
        if lote == 1:
            assert lote0_entrou.wait(timeout=5)
            lote1_falhou.set()
            return SimpleNamespace(returncode=3, stderr='falha lote 1')
        pytest.fail(f'Lote pendente {lote} não deveria ter iniciado')

    monkeypatch.setattr(renderer, '_execute', fake_execute)
    with pytest.raises(RuntimeError, match='falha lote 0'):
        renderer.render(snapshot, output, tmp_path)

    assert lote0_terminou.is_set()
    assert sorted(chamados) == [0, 1]


def test_erro_gpu_em_paralelo_mantem_recuo_para_cpu(tmp_path, monkeypatch):
    keeps = _keeps_em_lotes(3)
    snapshot = _snapshot(tmp_path, keeps, export_parallel=2, video_codec='h264_nvenc')
    output = tmp_path / 'exports' / 'run1' / 'video.mp4'
    output.parent.mkdir(parents=True)

    def fake_execute(arguments):
        if 'h264_nvenc' in arguments:
            return SimpleNamespace(returncode=1, stderr='CUDA error: no capable devices')
        Path(arguments[-1]).write_bytes(b'ok')
        return SimpleNamespace(returncode=0, stderr='')

    monkeypatch.setattr(renderer, '_execute', fake_execute)
    monkeypatch.setattr(renderer.media, 'probe', _stub_probe(3.0))
    info = renderer.render(snapshot, output, tmp_path)
    assert info['actual_codec'] == 'libx264'


@pytest.mark.parametrize('mensagem_nvenc', [
    'OpenEncodeSessionEx failed: out of memory (10)',
    'OpenEncodeSessionEx failed: incompatible client key (21)',
    'Generic CUDA out of memory during encode',
])
def test_recuo_em_serie_no_erro_de_sessao_nvenc(tmp_path, monkeypatch, caplog, mensagem_nvenc):
    keeps = _keeps_em_lotes(4)
    snapshot = _snapshot(tmp_path, keeps, export_parallel=2, video_codec='h264_nvenc')
    output = tmp_path / 'exports' / 'run1' / 'video.mp4'
    output.parent.mkdir(parents=True)
    monkeypatch.setattr(os, 'cpu_count', lambda: 16)

    lock = threading.Lock()
    ativos = 0
    max_ativos_serie = 0
    chamadas = []
    threads_por_chamada = []
    lote0_entrou = threading.Event()
    lote1_falhou = threading.Event()

    def fake_execute(arguments):
        nonlocal ativos, max_ativos_serie
        lote = _lote_do_argumento(arguments)
        threads = renderer.filter_threads()
        with lock:
            chamadas.append(lote)
            threads_por_chamada.append((lote, threads))
            primeira_vez_lote1 = lote == 1 and chamadas.count(1) == 1
        if lote == 0:
            lote0_entrou.set()
            assert lote1_falhou.wait(timeout=5)
            time.sleep(0.02)
            Path(arguments[-1]).write_bytes(b'ok')
            return SimpleNamespace(returncode=0, stderr='')
        if primeira_vez_lote1:
            assert lote0_entrou.wait(timeout=5)
            lote1_falhou.set()
            return SimpleNamespace(returncode=1, stderr=mensagem_nvenc)
        # Na repetição em série (ou concat final), só um processo por vez.
        with lock:
            ativos += 1
            max_ativos_serie = max(max_ativos_serie, ativos)
        try:
            time.sleep(0.01)
            Path(arguments[-1]).write_bytes(b'ok')
            return SimpleNamespace(returncode=0, stderr='')
        finally:
            with lock:
                ativos -= 1

    monkeypatch.setattr(renderer, '_execute', fake_execute)
    monkeypatch.setattr(renderer.media, 'probe', _stub_probe(4.0))

    with caplog.at_level(logging.WARNING, logger=renderer.__name__):
        info = renderer.render(snapshot, output, tmp_path)

    assert info['actual_codec'] == 'h264_nvenc'
    assert max_ativos_serie == 1
    # Lote 0 rodou só uma vez (não foi refeito); 1 falhou no paralelo e refez em série junto com 2 e 3.
    assert chamadas.count(0) == 1
    assert chamadas.count(1) == 2
    assert chamadas[-4:] == [1, 2, 3, None]
    assert any('NVENC' in reg.message and 'série' in reg.message for reg in caplog.records)
    # Na passada paralela (N=2, 16 núcleos) -> 8 threads; na série e encode final -> 15 threads.
    assert threads_por_chamada[:2] == [(0, '8'), (1, '8')] or (1, '8') in threads_por_chamada[:2]
    assert threads_por_chamada[-4:] == [(1, '15'), (2, '15'), (3, '15'), (None, '15')]


def test_divisao_de_filter_threads(tmp_path, monkeypatch):
    for nucleos, esperado_1, esperado_2, esperado_4 in [
        (16, '15', '8', '4'),
        (8, '7', '4', '2'),
        (4, '3', '2', '2'),
        (2, '2', '2', '2'),
    ]:
        monkeypatch.setattr(os, 'cpu_count', lambda n=nucleos: n)
        assert renderer.filter_threads() == esperado_1
        assert renderer.filter_threads(1) == esperado_1
        assert renderer.filter_threads(2) == esperado_2
        assert renderer.filter_threads(4) == esperado_4

    monkeypatch.setattr(os, 'cpu_count', lambda: 16)
    comandos = []

    def fake_run(cmd, **kwargs):
        comandos.append(cmd)
        Path(cmd[-1]).write_bytes(b'ok')
        return SimpleNamespace(returncode=0, stderr='')

    monkeypatch.setattr(renderer.subprocess, 'run', fake_run)
    monkeypatch.setattr(renderer.media, 'probe', _stub_probe(2.0))
    snapshot = _snapshot(tmp_path, _keeps_em_lotes(2), export_parallel=2)
    output = tmp_path / 'exports' / 'run-threads' / 'video.mp4'
    output.parent.mkdir(parents=True)
    renderer.render(snapshot, output, tmp_path)

    threads_usadas = [cmd[cmd.index('-filter_complex_threads') + 1] for cmd in comandos]
    assert threads_usadas == ['8', '8', '15']


def _probe_frames_e_duracao(path):
    raw = subprocess.check_output([
        media.binary('ffprobe'), '-v', 'error', '-select_streams', 'v:0',
        '-count_frames', '-show_entries', 'stream=nb_read_frames',
        '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1',
        str(path),
    ], text=True, encoding='utf-8')
    dados = dict(linha.split('=', 1) for linha in raw.strip().splitlines() if '=' in linha)
    return int(dados['nb_read_frames']), float(dados['duration'])


def _psnr_db(atual, referencia):
    proc = subprocess.run([
        media.binary('ffmpeg'), '-nostdin', '-v', 'info',
        '-i', str(atual), '-i', str(referencia),
        '-lavfi', 'psnr', '-f', 'null', '-',
    ], capture_output=True, text=True, encoding='utf-8', errors='replace', check=True)
    match = re.search(r'average:(inf|[0-9]+(?:\.[0-9]+)?)', proc.stderr)
    assert match, proc.stderr
    valor = match.group(1)
    return float('inf') if valor == 'inf' else float(valor)


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='FFmpeg requerido')
def test_export_paralelo_video_sintetico_equivalencia_e_psnr(tmp_path):
    source = tmp_path / 'sintetico.mp4'
    subprocess.run([
        media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
        '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=30:duration=90',
        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=90',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-shortest', str(source),
    ], check=True)

    # 40 cortes ao longo de 90 s (38 cortes de 0,5 s + 2 cortes longos de 10 s -> 41 trechos e 4 lotes).
    cuts = []
    pos = 1.2
    for i in range(40):
        corte = 10.0 if i in (13, 27) else 0.5
        cuts.append(dict(start=pos, end=pos + corte))
        pos += corte + 1.2
    assert pos < 90.0

    timeline = build_timeline(90.0, cuts, fps=30)
    assert len(renderer.batch_ranges(timeline['keeps'])) >= 2
    codec = encoding.pick_encoder()

    tempos = {}
    saidas = {}
    for paralelo in (1, 2):
        run_dir = tmp_path / f'run_{paralelo}'
        export_dir = run_dir / 'exports' / f'n{paralelo}'
        export_dir.mkdir(parents=True)
        out = export_dir / 'video.mp4'
        snapshot = dict(
            source=dict(path=str(source)),
            protected_sources=[],
            media=dict(width=320, height=180, fps=30, origin=0, timing_contract=2, tail_padding=0, video_codec='h264'),
            timeline=timeline,
            transcript=dict(segments=[]),
            config=dict(renderer.DEFAULT_CONFIG, video_codec=codec, hardware_decode=False, export_parallel=paralelo),
        )
        t0 = time.perf_counter()
        renderer.render(snapshot, out, run_dir)
        tempos[paralelo] = time.perf_counter() - t0
        saidas[paralelo] = out

    quadros_1, dur_1 = _probe_frames_e_duracao(saidas[1])
    quadros_2, dur_2 = _probe_frames_e_duracao(saidas[2])
    psnr = _psnr_db(saidas[2], saidas[1])
    print(f'Sintético 90s (~40 cortes, {codec}): N=1={tempos[1]:.2f}s, N=2={tempos[2]:.2f}s, '
          f'quadros={quadros_1}/{quadros_2}, PSNR={psnr:.2f} dB')

    assert quadros_2 == quadros_1
    assert abs(dur_2 - dur_1) <= (1 / 30) + 1e-6
    assert psnr > 45.0
