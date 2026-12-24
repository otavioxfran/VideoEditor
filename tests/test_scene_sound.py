import sys

import pytest

import cli
from video_editor.finishing import scene_sound


def test_detecta_troca_apos_um_segundo_parado_e_ignora_movimento_precoce():
    # 0.0..0.4 (0.6s parado) -> pico precoce em 0.6s deve ser ignorado.
    # 0.8..1.6 (1.0s parado) -> movimento em 1.8s..2.0s deve ser detectado com pico 34.0.
    diferencas = [
        0.0, 1.0, 1.0,   # 0.0, 0.2, 0.4 (0.6s parado)
        25.0,            # 0.6 (precoce: menos de 1s parado)
        1.0, 1.0, 1.0, 1.0, 1.0,  # 0.8, 1.0, 1.2, 1.4, 1.6 (1.0s parado)
        18.0, 34.0, 15.0,         # 1.8, 2.0, 2.2 (uma única troca iniciando em 1.8s)
        0.5, 0.5,
    ]
    trocas = scene_sound.detectar_trocas_por_diferencas(diferencas, fps=5.0)
    assert trocas == [{'t': 1.8, 'movimento': 34.0}]


def test_ignora_movimento_continuo_sem_pausa_e_aceita_rampa_curta():
    # Movimento contínuo acima do limiar de parado não acumula pausa.
    continuo = [0.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 25.0, 0.5]
    assert scene_sound.detectar_trocas_por_diferencas(continuo, fps=5.0) == []

    # 1.0s parado + 1 quadro de rampa intermediária (0.2s) + movimento grande deve detectar.
    com_rampa = [0.5, 0.5, 0.5, 0.5, 0.5, 7.0, 22.0, 0.5]
    assert scene_sound.detectar_trocas_por_diferencas(com_rampa, fps=5.0) == [
        {'t': 1.2, 'movimento': 22.0}
    ]


def test_junta_trocas_a_menos_de_um_segundo_e_meio():
    # Trocas em 2.0s e 3.2s (< 1.5s) viram uma só em 2.0s com o maior movimento.
    # Troca em 4.7s está a 2.7s de 2.0s (e 1.5s de 3.2s), então permanece separada.
    trocas = [
        {'t': 2.0, 'movimento': 18.0},
        {'t': 3.2, 'movimento': 31.5},
        {'t': 4.7, 'movimento': 24.0},
    ]
    juntas = scene_sound.juntar_trocas(trocas)
    assert juntas == [
        {'t': 2.0, 'movimento': 31.5},
        {'t': 4.7, 'movimento': 24.0},
    ]

    # Via sequência de diferenças: 1.0s parado -> pico em 1.0s; 1.0s parado -> pico em 2.2s (<1.5s).
    diferencas = [
        0.5, 0.5, 0.5, 0.5, 0.5,  # 0.0..0.8 (1.0s)
        20.0,                     # 1.0s
        0.5, 0.5, 0.5, 0.5, 0.5,  # 1.2..2.0 (1.0s)
        35.0,                     # 2.2s (1.2s após 1.0s -> junta)
        0.5,
    ]
    assert scene_sound.detectar_trocas_por_diferencas(diferencas, fps=5.0) == [
        {'t': 1.0, 'movimento': 35.0}
    ]


def test_limita_a_no_maximo_um_whoosh_a_cada_quatro_segundos():
    trocas = [
        {'t': 2.0, 'movimento': 15.0},
        {'t': 4.2, 'movimento': 42.0},
        {'t': 6.5, 'movimento': 22.0},
    ]
    assert scene_sound.limitar_trocas(trocas) == [{'t': 4.2, 'movimento': 42.0}]

    # Quando os extremos não conflitam entre si, ambos ficam se vencerem o do meio.
    trocas2 = [
        {'t': 2.0, 'movimento': 30.0},
        {'t': 4.5, 'movimento': 15.0},
        {'t': 6.0, 'movimento': 25.0},
    ]
    selecionadas = scene_sound.selecionar_whooshes(trocas2)
    assert selecionadas == [
        {'t': 2.0, 'whoosh_t': 1.85, 'movimento': 30.0},
        {'t': 6.0, 'whoosh_t': 5.85, 'movimento': 25.0},
    ]


def test_selecionar_whooshes_limita_inicio_em_zero():
    assert scene_sound.selecionar_whooshes([{'t': 0.05, 'movimento': 20.0}]) == [
        {'t': 0.05, 'whoosh_t': 0.0, 'movimento': 20.0}
    ]


def test_montagem_do_filtro_e_comando_de_mixagem():
    filtro_unico = scene_sound.montar_filtro_mixagem([1.85], volume=0.25)
    assert '[0:a]anull[voice]' in filtro_unico
    assert 'adelay=1850|1850,volume=0.25[sfx]' in filtro_unico
    assert '[voice][sfx]amix=inputs=2:normalize=0:duration=first[aout]' in filtro_unico
    assert 'asplit' not in filtro_unico

    filtro_varios = scene_sound.montar_filtro_mixagem([1.85, 6.05], volume=0.3)
    assert 'asplit=2[w0][w1]' in filtro_varios
    assert '[w0]adelay=1850|1850,volume=0.3[ew0]' in filtro_varios
    assert '[w1]adelay=6050|6050,volume=0.3[ew1]' in filtro_varios
    assert '[ew0][ew1]amix=inputs=2:normalize=0[sfx]' in filtro_varios
    assert '[voice][sfx]amix=inputs=2:normalize=0:duration=first[aout]' in filtro_varios

    comando = scene_sound.montar_comando_mixagem(
        'in.mp4', 'out.mp4', 'whoosh.wav', [1.85, 6.05], volume=0.3, ffmpeg_bin='ffmpeg'
    )
    assert comando[0] == 'ffmpeg'
    assert '-c:v' in comando and comando[comando.index('-c:v') + 1] == 'copy'
    assert '-map' in comando and '0:v?' in comando and '[aout]' in comando
    assert filtro_varios in comando


def test_aplicar_whoosh_sem_ffmpeg_copia_sem_trocas_e_chama_mixagem(tmp_path, monkeypatch):
    entrada = tmp_path / 'entrada.mp4'
    entrada.write_bytes(b'video-bytes')
    saida_vazia = tmp_path / 'sub' / 'vazia.mp4'

    monkeypatch.setattr(scene_sound, 'detectar_trocas', lambda path: [])
    res_vazio = scene_sound.aplicar_whoosh(entrada, saida_vazia)
    assert res_vazio['copiado_sem_alteracoes'] is True
    assert res_vazio['whooshes'] == []
    assert saida_vazia.read_bytes() == b'video-bytes'

    saida_mix = tmp_path / 'mix.mp4'
    whoosh_wav = tmp_path / 'whoosh.wav'
    whoosh_wav.write_bytes(b'wav')
    executados = []

    monkeypatch.setattr(
        scene_sound,
        'detectar_trocas',
        lambda path: [{'t': 2.0, 'movimento': 28.0}, {'t': 7.5, 'movimento': 30.0}],
    )
    monkeypatch.setattr(scene_sound, '_tem_audio', lambda path: True)
    monkeypatch.setattr(scene_sound.sound, 'effect_file', lambda kind, work_dir, sounds_dir=None: whoosh_wav)
    monkeypatch.setattr(scene_sound.media, 'binary', lambda name: name)

    def fake_run(cmd, **kwargs):
        executados.append(cmd)
        # Cria o arquivo parcial esperado pelo aplicar_whoosh.
        tmp_path_out = scene_sound.Path(cmd[-1])
        tmp_path_out.write_bytes(b'mixed-bytes')
        return type('Result', (), {'returncode': 0, 'stderr': ''})()

    monkeypatch.setattr(scene_sound.subprocess, 'run', fake_run)

    res_mix = scene_sound.aplicar_whoosh(entrada, saida_mix, volume=0.25, work_dir=tmp_path / 'w')
    assert res_mix['copiado_sem_alteracoes'] is False
    assert [w['whoosh_t'] for w in res_mix['whooshes']] == [1.85, 7.35]
    assert saida_mix.read_bytes() == b'mixed-bytes'
    assert '-c:v' in executados[0] and executados[0][executados[0].index('-c:v') + 1] == 'copy'

    with pytest.raises(ValueError):
        scene_sound.montar_filtro_mixagem([], volume=0.25)
    with pytest.raises(ValueError):
        scene_sound.montar_filtro_mixagem([1.0], volume=0)
    with pytest.raises(ValueError):
        scene_sound.montar_filtro_mixagem([1.0], volume=-0.5)


def test_cli_finish_whoosh_dry_run_e_validacao(tmp_path, monkeypatch, capsys):
    video = tmp_path / 'exportado.mp4'
    video.write_bytes(b'fake')

    monkeypatch.setattr(
        scene_sound,
        'detectar_trocas',
        lambda path: [
            {'t': 2.0, 'movimento': 16.0},
            {'t': 4.5, 'movimento': 38.0},
            {'t': 10.0, 'movimento': 25.0},
        ],
    )
    monkeypatch.setattr(
        sys,
        'argv',
        ['cli.py', 'finish', 'whoosh', str(video), '--dry-run'],
    )
    cli.main()
    saida = capsys.readouterr().out
    assert '2 troca(s)' in saida
    assert '4.50s' in saida and '4.35s' in saida
    assert '10.00s' in saida and '9.85s' in saida
    assert '2.00s' not in saida

    monkeypatch.setattr(sys, 'argv', ['cli.py', 'finish', 'whoosh', str(video)])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2

    monkeypatch.setattr(
        sys,
        'argv',
        ['cli.py', 'finish', 'whoosh', str(video), '--dry-run', '--volume', '-0.2'],
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert 'positivo' in capsys.readouterr().err.lower()


def _video_que_troca(caminho, troca=1.5, total=3.0):
    """Synthetic 30 fps video: black, then white from `troca` seconds on."""
    import subprocess
    filtro = (f"color=c=black:s=320x180:r=30:d={total}[a];"
              f"color=c=white:s=320x180:r=30:d={total}[b];"
              f"[a][b]overlay=enable='gte(t,{troca})'")
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=mono',
                    '-filter_complex', filtro, '-t', str(total), '-c:v', 'libx264', '-g', '15',
                    '-pix_fmt', 'yuv420p', '-shortest', str(caminho)], check=True)
    return caminho


@pytest.mark.slow
def test_refinar_troca_acha_o_quadro_exato(tmp_path):
    video = _video_que_troca(tmp_path / 'troca.mp4', troca=1.5)
    # the 5 fps detector only knows the change happened in (1.4, 1.6]
    assert abs(scene_sound.refinar_troca(video, 1.6) - 1.5) <= 1 / 30 + 1e-6
    refinadas = scene_sound.refinar_trocas(video, [{'t': 1.6, 'movimento': 80.0}])
    assert abs(refinadas[0]['t'] - 1.5) <= 1 / 30 + 1e-6
    assert refinadas[0]['movimento'] == 80.0


def test_refinar_troca_sem_video_mantem_o_tempo(tmp_path, monkeypatch):
    def falha(*args, **kwargs):
        raise RuntimeError('sem ffmpeg')
        yield  # pragma: no cover

    monkeypatch.setattr(scene_sound, '_frames', falha)
    assert scene_sound.refinar_troca(tmp_path / 'x.mp4', 2.0) == 2.0
    assert scene_sound.refinar_trocas(tmp_path / 'x.mp4', []) == []


@pytest.mark.slow
def test_pico_do_whoosh_sintetizado(tmp_path):
    from video_editor.finishing import sound
    pico = sound.peak_time(sound.effect_file('whoosh', tmp_path, sounds_dir=tmp_path / 'vazio'))
    # the synthesized whoosh fades in for 0,30 s, so it peaks around there
    assert 0.2 <= pico <= 0.4


def test_pico_de_arquivo_ilegivel_e_zero(tmp_path):
    from video_editor.finishing import sound
    ruim = tmp_path / 'ruim.wav'
    ruim.write_bytes(b'nada')
    assert sound.peak_time(ruim) == 0.0
