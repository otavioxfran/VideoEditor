import json
import subprocess

import pytest
from PIL import Image

from video_editor.reels import face
from video_editor.reels.captions import build_ass
from video_editor.reels.hook import write_hook
from video_editor.reels.spec import SpecError, load_spec
from video_editor.reels.templates import LETRAS, build_filter, crop_tracks, select_expression
from video_editor.reels.timeline import collect_words, split_windows


def _spec_data():
    return {
        'gravacoes': {
            'cam': {'job': 'job1', 'camera': 'camera.mp4', 'offset': 0.15},
        },
        'reels': [{
            'id': 'R01',
            'gravacao': 'cam',
            'janelas': [[10, 20]],
            'gancho': ['LINHA UM', 'LINHA DOIS'],
            'molde': 'A',
        }],
    }


def _write_spec(tmp_path, data, name='spec.json'):
    path = tmp_path / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


def test_split_windows_removes_edit_cuts_inside_each_window():
    pieces = split_windows([(100, 200)], [
        {'start': 120, 'end': 130},
        {'start': 140, 'end': 150},
    ])
    assert pieces == [(100.0, 120.0), (130.0, 140.0), (150.0, 200.0)]


def test_split_windows_handles_several_windows_and_discards_short_pieces():
    pieces = split_windows([(0, 10), (20, 30)], [
        {'start': 0, 'end': 2},
        {'start': 9.95, 'end': 20.03},
    ])
    assert pieces == [(2.0, 9.95), (20.03, 30.0)]


def test_split_windows_with_everything_cut_is_an_error():
    with pytest.raises(Exception, match='vazias'):
        split_windows([(10, 20)], [{'start': 9, 'end': 21}])


def test_collect_words_rebases_survivors_and_drops_cut_words():
    transcript = {'segments': [{'words': [
        {'text': 'antes', 'start': 9.97, 'end': 10.5},
        {'text': 'dentro', 'start': 12.0, 'end': 13.0},
        {'text': 'cortada', 'start': 25.0, 'end': 26.0},
        {'text': 'depois', 'start': 32.0, 'end': 33.0},
    ]}]}
    palavras = collect_words(transcript, [(10, 20), (30, 40)])
    assert [item['t'] for item in palavras] == ['antes', 'dentro', 'depois']
    assert palavras[0]['s'] == pytest.approx(0.0)
    assert palavras[1]['s'] == pytest.approx(2.0)
    assert palavras[2]['s'] == pytest.approx(12.0)


def test_ass_highlights_only_the_word_being_spoken(tmp_path):
    words = [
        {'t': 'Olá', 's': 0.0, 'e': 0.4},
        {'t': 'mundo', 's': 0.5, 'e': 1.0},
    ]
    path = build_ass(words, tmp_path / 'r01.ass', y=1500)
    texto = path.read_text(encoding='utf-8')
    eventos = [linha for linha in texto.splitlines() if linha.startswith('Dialogue:')]
    assert len(eventos) == 3                       # word, pause, word
    assert texto.count('\\c&H4EF2C6&') == 2        # one green word per word event
    assert '{\\c&H4EF2C6&}OLÁ' in texto
    assert '{\\c&H4EF2C6&}MUNDO' in texto
    assert '{\\c&HFFFFFF&}' in texto
    assert all('{\\pos(540,1500)}' in linha for linha in eventos)


def test_ass_groups_at_most_three_words(tmp_path):
    words = [{'t': f'p{i}', 's': i * 0.3, 'e': i * 0.3 + 0.25} for i in range(7)]
    path = build_ass(words, tmp_path / 'r02.ass')
    texto = path.read_text(encoding='utf-8')
    for grupo in ('P0 P1 P2', 'P3 P4 P5', 'P6'):
        assert grupo in texto


def test_smooth_centers_removes_a_single_outlier():
    samples = [(0.0, 500), (0.5, 500), (1.0, 950), (1.5, 500), (2.0, 500)]
    points = face.smooth_centers(samples, 0.0, 2.0, 960, interval=0.5,
                                 median_window=5, max_speed=400)
    assert [round(valor) for _, valor in points] == [500, 500, 500, 500, 500]


def test_smooth_centers_limits_speed_between_samples():
    samples = [(0.0, 300), (0.5, 300), (1.0, 1200), (1.5, 1200), (2.0, 1200)]
    points = face.smooth_centers(samples, 0.0, 2.0, 960, interval=0.5,
                                 median_window=5, max_speed=100)
    for (_, antes), (_, depois) in zip(points, points[1:]):
        assert abs(depois - antes) <= 100 * 0.5 + 1e-6


def test_smooth_centers_without_faces_uses_the_frame_center():
    assert face.smooth_centers([], 0.0, 3.0, 960) == [(0.0, 960.0), (3.0, 960.0)]


def test_smooth_centers_after_a_gap_keeps_the_last_known_center():
    points = face.smooth_centers([(0.0, 700), (0.5, 700)], 0.0, 3.0, 960,
                                 interval=0.5, median_window=3, max_speed=1000)
    assert points[-1][1] == pytest.approx(700)


def test_crop_points_clamp_the_window_inside_the_frame():
    assert face.crop_points([(0.0, 10), (1.0, 2000)], 600, 1920) == [
        (0.0, 0.0), (1.0, 1320.0)
    ]


def test_sendcmd_has_one_clamped_command_per_sample(tmp_path):
    pontos = face.crop_points([(0.0, 0), (0.5, 960), (1.0, 2000)], 600, 1920)
    path = face.write_sendcmd(tmp_path / 'crop.cmd', {'rosto': pontos})
    assert path.read_text(encoding='utf-8').splitlines() == [
        '0.000 crop@rosto x 0.000;',
        '0.500 crop@rosto x 660.000;',
        '1.000 crop@rosto x 1320.000;',
    ]


def test_sendcmd_times_are_monotonic_and_cover_every_crop_instance(tmp_path):
    tracks = {
        'fundo': [(0.0, 100), (0.5, 120)],
        'rosto': [(0.0, 200), (0.5, 220)],
    }
    path = face.write_sendcmd(tmp_path / 'crop.cmd', tracks)
    linhas = path.read_text(encoding='utf-8').splitlines()
    tempos = [float(linha.split()[0]) for linha in linhas]
    assert tempos == sorted(tempos)
    assert len(linhas) == 4
    assert all(linha.endswith(';') for linha in linhas)
    assert sum('crop@fundo' in linha for linha in linhas) == 2
    assert sum('crop@rosto' in linha for linha in linhas) == 2
    assert linhas[0].startswith('0.000 ') and linhas[-1].startswith('0.500 ')


def test_sendcmd_clamps_crop_edges_and_ignores_empty_tracks(tmp_path):
    pontos = face.crop_points([(0.0, -1000), (1.0, 5000)], 600, 1920)
    path = face.write_sendcmd(tmp_path / 'crop.cmd', {'fundo': pontos, 'vazio': []})
    valores = [float(linha.rsplit(' ', 1)[1].rstrip(';')) for linha in
               path.read_text(encoding='utf-8').splitlines()]
    assert valores == [0.0, 1320.0]
    assert 'crop@vazio' not in path.read_text(encoding='utf-8')


def test_crop_tracks_cover_every_crop_in_the_template():
    centros = [(0.0, 960.0), (3.0, 960.0)]
    a = crop_tracks('A', centros, 1920, 1080)
    assert set(a) == {'fundo', 'rosto'}
    assert a['fundo'][0] == (0.0, 960.0 - 608 / 2)
    assert a['rosto'][0] == (0.0, 960.0 - 810 / 2)
    for molde, largura in (('B', 608), ('C', 1000)):
        trilhas = crop_tracks(molde, centros, 1920, 1080)
        assert set(trilhas) == {'rosto'}
        assert trilhas['rosto'][0] == (0.0, 960.0 - largura / 2)


def test_template_filter_for_each_molde():
    filtros = {
        molde: build_filter(molde, [(0, 3)], r'C:\tmp\crop.cmd', 3.0, 1920, 1080,
                            r'C:\tmp\reel.ass')
        for molde in 'ABC'
    }
    for filtro in filtros.values():
        assert 'hflip' in filtro
        assert "sendcmd=f='C\\:/tmp/crop.cmd'" in filtro
        assert 'if(lt(t,' not in filtro
        assert 'between(t,0.000,3.000)' in filtro
        assert "[aud]" in filtro
        assert "ass='C\\:/tmp/reel.ass'" in filtro

    assert 'boxblur=30:3' in filtros['A']
    assert 'crop@fundo=608:1080' in filtros['A']
    assert 'crop@rosto=810:1080' in filtros['A']
    assert 'overlay=0:300' in filtros['A']

    assert '0xC6F24E' in filtros['B']
    assert 'crop@rosto=608:1080' in filtros['B'] and 'y=1904' in filtros['B']

    assert '0x08080A' in filtros['C']
    assert 'crop@rosto=1000:1080' in filtros['C'] and 'overlay=40:840' in filtros['C']


def test_new_templates_frame_the_camera_differently():
    filtro = {m: build_filter(m, [(0, 3), (5, 8)], 'c.cmd', 6.0, 1920, 1080, 'r.ass')
              for m in LETRAS}
    assert len(set(filtro.values())) == len(LETRAS)
    # cinema: the whole frame, never wider than the camera, over a blurred 9:16 slice
    assert 'crop@rosto=1920:1080' in filtro['D'] and 'crop@fundo=608:1080' in filtro['D']
    assert 'scale=1080:608' in filtro['D']
    # close: a shorter crop placed a third of the way down
    assert 'crop@rosto=486:864:0:76' in filtro['E']
    # moldura: black border around the camera on the lime background
    assert 'pad=920:1300:10:10:black' in filtro['F'] and '0xC6F24E' in filtro['F']
    assert 'overlay=70:380' in filtro['F']
    # legendão: progress bar right under the square camera
    assert 'y=1080' in filtro['J']
    for m in LETRAS:
        assert filtro[m].count('[quadro]') == 2


def test_empilhado_punches_in_on_every_other_piece():
    from video_editor.reels.templates import zoom_expression
    assert zoom_expression([(0, 2), (5, 8), (10, 11), (20, 21.5)]) ==         'between(t,2.000,4.999)+between(t,6.000,7.499)'
    filtro = build_filter('K', [(0, 2), (5, 8)], 'c.cmd', 5.0, 1920, 1080, 'r.ass')
    assert 'crop=940:1670:70:75,scale=1080:1920[perto]' in filtro
    assert "overlay=0:0:enable='between(t,2.000,4.999)'" in filtro
    # one piece: nothing to alternate, no extra branch
    assert '[perto]' not in build_filter('K', [(0, 3)], 'c.cmd', 3.0, 1920, 1080, 'r.ass')


def test_empilhado_stacks_coloured_words_and_enlarges_one(tmp_path):
    from video_editor.reels import empilhado
    words = [dict(t=t, s=i * 0.3, e=i * 0.3 + 0.25) for i, t in
             enumerate(['e', 'está', 'passando', 'a', 'se', 'tornar', 'maior.'])]
    words += [dict(t='depois', s=4.0, e=4.4)]
    texto = empilhado.build_ass(words, tmp_path / 'e.ass').read_text(encoding='utf-8')
    eventos = [l for l in texto.splitlines() if l.startswith('Dialogue:')]
    assert len(eventos) == len(words)
    # each word keeps its own colour until the phrase ends, then the block clears
    assert eventos[0].startswith('Dialogue: 0,0:00:00.00,0:00:02.30,')
    assert eventos[-1].startswith('Dialogue: 0,0:00:04.00,')
    cores = {l.split('\\c')[1].split('\\')[0] for l in eventos}
    assert len(cores) == len(empilhado.PALETA)
    # "passando" is the longest word: its own line, bigger
    grande = next(l for l in eventos if l.endswith('PASSANDO'))
    assert '\\fs128' in grande
    assert sum('\\fs128' in l for l in eventos[:7]) == 1


def test_empilhado_layout_wraps_inside_the_width():
    from video_editor.reels import empilhado
    grupo = [dict(t=t, s=0, e=0.1) for t in ['palavra'] * 7]
    pos = empilhado.diagramar(grupo, 110, 1120, 860, 78, 128)
    linhas = sorted({round(y) for _, y, _ in pos.values()})
    assert len(linhas) >= 2
    for i, (x, y, fs) in pos.items():
        assert x + empilhado.largura('PALAVRA', fs) <= 110 + 860 + 1


def test_enfase_prefers_numbers():
    from video_editor.reels.empilhado import enfase
    assert enfase([dict(t='quarenta'), dict(t='82%')]) == 1
    assert enfase([dict(t='o'), dict(t='céu')]) is None


def test_tracks_only_for_the_crops_each_template_uses():
    centros = [(0.0, 960.0)]
    assert set(crop_tracks('D', centros, 1920, 1080)) == {'fundo', 'rosto'}
    assert crop_tracks('D', centros, 1920, 1080)['rosto'][0] == (0.0, 0.0)
    for m in 'EFGHIJ':
        assert set(crop_tracks(m, centros, 1920, 1080)) == {'rosto'}


def test_ass_template_style_box_and_single_word(tmp_path):
    words = [{'t': 'um', 's': 0.0, 'e': 0.3}, {'t': 'dois', 's': 0.35, 'e': 0.6}]
    texto = build_ass(words, tmp_path / 'p.ass', max_palavras=1, caixa=True, tamanho=132,
                      branco='#000000').read_text(encoding='utf-8')
    assert 'Segoe UI Black,132,&H00000000' in texto
    assert ',3,14,0,5,' in texto
    assert 'UM DOIS' not in texto


def test_select_expression_is_relative_to_the_camera_seek():
    assert select_expression([(10, 20)], offset=0.15, seek=8.85) == \
        'between(t,1.000,11.000)'


def test_load_spec_resolves_paths_and_accepts_the_example_format(tmp_path):
    path = _write_spec(tmp_path, _spec_data())
    spec = load_spec(path)
    assert spec.base == tmp_path.resolve()
    assert spec.reels[0].molde == 'A'
    assert spec.select(['R01'])[0].id == 'R01'
    assert spec.camera_path(spec.gravacoes['cam']) == (tmp_path / 'camera.mp4').resolve()
    with pytest.raises(SpecError, match='não existe no SPEC'):
        spec.select(['R99'])


def test_example_spec_reproduces_two_prototype_reels():
    from pathlib import Path
    exemplo = Path(__file__).resolve().parents[1] / 'examples' / 'reels-spec.example.json'
    spec = load_spec(exemplo)
    assert [reel.id for reel in spec.reels] == ['R01', 'R02']
    assert {reel.molde for reel in spec.reels} == {'A', 'B'}


@pytest.mark.parametrize('mutacao, trecho', [
    (lambda d: d.pop('gravacoes'), 'gravacoes: campo obrigatório ausente'),
    (lambda d: d['reels'][0].update(molde='Z'), 'A, B, C, D, E, F, G, H, I, J, K, L, M, N, O, P ou Q'),
    (lambda d: d['reels'][0].update(janelas=[[5, 5]]), 'fim precisa ser maior'),
    (lambda d: d['reels'][0].update(janelas=[[-1, 5]]), 'não pode ser negativo'),
    (lambda d: d['reels'][0].update(janelas=[[5, 6, 7]]), 'cada janela precisa ser'),
    (lambda d: d['reels'][0].update(gravacao='outra'), 'não existe em "gravacoes"'),
    (lambda d: d['reels'].append(dict(d['reels'][0])), 'id repetido'),
    (lambda d: d['reels'][0].update(gancho=[]), 'lista vazia'),
    (lambda d: d['reels'][0].update(extra=1), 'campo desconhecido'),
    (lambda d: d.update(molde='A'), 'campo desconhecido'),
])
def test_spec_errors_are_clear_and_in_portuguese(tmp_path, mutacao, trecho):
    data = _spec_data()
    mutacao(data)
    with pytest.raises(SpecError) as erro:
        load_spec(_write_spec(tmp_path, data))
    assert trecho in str(erro.value)


def test_invalid_json_and_missing_spec(tmp_path):
    path = tmp_path / 'quebrado.json'
    path.write_text('{', encoding='utf-8')
    with pytest.raises(SpecError, match='JSON inválido'):
        load_spec(path)
    with pytest.raises(SpecError, match='não encontrado'):
        load_spec(tmp_path / 'nao-existe.json')


@pytest.mark.parametrize('molde', LETRAS)
def test_hook_png_is_a_full_vertical_frame(tmp_path, molde):
    destino = write_hook('PRIMEIRA LINHA', 'segunda linha', molde,
                         tmp_path / f'{molde}.png', assinatura='@canal')
    with Image.open(destino) as imagem:
        assert imagem.size == (1080, 1920)
        assert imagem.mode == 'RGBA'


@pytest.mark.slow
@pytest.mark.parametrize('molde', LETRAS)
def test_render_a_three_second_reel_from_a_synthetic_video(tmp_path, molde):
    from video_editor import media
    from video_editor.reels.cli import run

    try:
        ffmpeg = media.binary('ffmpeg')
    except FileNotFoundError:
        pytest.skip('ffmpeg não está no PATH')

    camera = tmp_path / 'camera.mp4'
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=30',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-t', '5', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-shortest', str(camera),
    ], check=True)

    job = tmp_path / 'jobs' / 'job1'
    job.mkdir(parents=True)
    (job / 'edit.json').write_text(json.dumps({'cuts': []}), encoding='utf-8')
    (job / 'transcript.json').write_text(json.dumps({'segments': [{'words': [
        {'text': 'teste', 'start': 0.6, 'end': 1.0},
        {'text': 'de render', 'start': 1.1, 'end': 1.8},
    ]}]}), encoding='utf-8')

    spec = _spec_data()
    spec['jobs'] = str(tmp_path / 'jobs')
    spec['gravacoes']['cam']['camera'] = str(camera)
    spec['gravacoes']['cam']['offset'] = 0.0
    spec['reels'][0]['janelas'] = [[0.5, 3.5]]
    spec['reels'][0]['molde'] = molde
    if molde == 'Q':
        # a video clip as media, and a one-second cold open taken from later on
        spec['reels'][0].update(midia=str(camera), rosto='baixo', abertura=[2.5, 3.5])
    path = _write_spec(tmp_path, spec)

    saida = tmp_path / 'out'
    assert run(path, out=saida) == 0
    final = saida / 'R01.mp4'
    assert final.is_file()
    info = media.probe(final)
    assert info['width'] == 1080 and info['height'] == 1920
    extra = 1.0 if molde == 'Q' else 0.0
    assert 2.7 + extra <= info['duration'] <= 3.6 + extra


@pytest.fixture(scope='module')
def long_camera(tmp_path_factory):
    from video_editor import media

    try:
        ffmpeg = media.binary('ffmpeg')
    except FileNotFoundError:
        pytest.skip('ffmpeg não está no PATH')

    base = tmp_path_factory.mktemp('reels90')
    camera = base / 'camera.mp4'
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=30',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-t', '92', '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '30',
        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(camera),
    ], check=True)
    return base, camera


@pytest.mark.slow
@pytest.mark.parametrize('molde', ['A', 'B', 'C'])
def test_render_ninety_second_reel_with_two_windows(long_camera, tmp_path, molde):
    from video_editor import media
    from video_editor.reels.cli import run

    base, camera = long_camera
    job = base / 'jobs' / 'job1'
    job.mkdir(parents=True, exist_ok=True)
    (job / 'edit.json').write_text(json.dumps({'cuts': []}), encoding='utf-8')
    (job / 'transcript.json').write_text(json.dumps({'segments': [{'words': [
        {'text': 'teste', 'start': 1.0, 'end': 1.5},
        {'text': 'longo', 'start': 47.0, 'end': 47.5},
    ]}]}), encoding='utf-8')

    spec = _spec_data()
    spec['jobs'] = str(base / 'jobs')
    spec['gravacoes']['cam']['camera'] = str(camera)
    spec['gravacoes']['cam']['offset'] = 0.0
    spec['reels'][0]['janelas'] = [[0.5, 45.5], [46.5, 91.5]]
    spec['reels'][0]['molde'] = molde
    path = _write_spec(tmp_path, spec, name=f'spec-{molde}.json')

    saida = tmp_path / 'out'
    assert run(path, out=saida) == 0
    final = saida / 'R01.mp4'
    assert final.is_file()
    info = media.probe(final)
    assert info['width'] == 1080 and info['height'] == 1920
    assert abs(info['duration'] - 90.0) <= 1.0


def test_empilhado_long_word_shrinks_to_fit():
    from video_editor.reels import empilhado
    grupo = [dict(t='automaticamente', s=0, e=0.1)]
    x, y, fs = empilhado.diagramar(grupo, 110, 1120, 860, 78, 128)[0]
    assert fs < 128
    assert empilhado.largura('AUTOMATICAMENTE', fs) <= 860


@pytest.fixture(autouse=True)
def _sem_pasta_de_musica(tmp_path, monkeypatch):
    """Tests never pick up the user's own music folder."""
    from video_editor.reels import spec as spec_mod
    monkeypatch.setattr(spec_mod, 'MUSIC_DIR', tmp_path / 'sem-musica')


def test_musica_de_resolves_reel_spec_and_default_folder(tmp_path, monkeypatch):
    from video_editor.reels import spec as spec_mod
    from video_editor.reels.spec import ReelError
    pasta = tmp_path / 'musica'
    pasta.mkdir()
    for nome in ('b.mp3', 'a.wav', 'nota.txt'):
        (pasta / nome).write_bytes(b'x')
    data = _spec_data()
    data['reels'].append(dict(data['reels'][0], id='R02'))
    spec = load_spec(_write_spec(tmp_path, data))
    r1, r2 = spec.reels
    # no folder, nothing set: no music
    assert spec.musica_de(r1) is None
    # default folder: tracks in turn, one per reel
    monkeypatch.setattr(spec_mod, 'MUSIC_DIR', pasta)
    assert spec.musica_de(r1, 0).name == 'a.wav'
    assert spec.musica_de(r2, 1).name == 'b.mp3'
    assert spec.musica_de(r1, 2).name == 'a.wav'
    # SPEC-wide off, reel override back on with a file relative to the SPEC
    spec.musica = False
    assert spec.musica_de(r1) is None
    r2.musica = 'musica/b.mp3'
    assert spec.musica_de(r2) == (pasta / 'b.mp3').resolve()
    r2.musica = 'nao-existe.mp3'
    with pytest.raises(ReelError, match='música não encontrada'):
        spec.musica_de(r2)


def test_music_graph_ducks_the_track_under_the_voice():
    sem = build_filter('B', [(0, 3)], 'c.cmd', 10.0, 1920, 1080, 'r.ass')
    assert sem.endswith('asetpts=N/SR/TB[aud]') and '[2:a]' not in sem
    com = build_filter('B', [(0, 3)], 'c.cmd', 10.0, 1920, 1080, 'r.ass', musica_db=-24)
    assert 'asplit=2[voz][chave]' in com
    assert '[2:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=-24.0dB' in com
    assert 'afade=t=out:st=8.50:d=1.5' in com
    assert '[trilha][chave]sidechaincompress' in com
    assert com.endswith('[voz][abaixada]amix=inputs=2:normalize=0:duration=first[aud]')


@pytest.mark.slow
def test_render_with_background_music(tmp_path):
    from video_editor import media
    from video_editor.reels.cli import run

    ffmpeg = media.binary('ffmpeg')
    camera = tmp_path / 'camera.mp4'
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=30',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-t', '5', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-shortest', str(camera),
    ], check=True)
    musica = tmp_path / 'trilha.wav'
    subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    'sine=frequency=220:sample_rate=44100', '-t', '1.2', str(musica)], check=True)
    job = tmp_path / 'jobs' / 'job1'
    job.mkdir(parents=True)
    (job / 'edit.json').write_text(json.dumps({'cuts': []}), encoding='utf-8')
    (job / 'transcript.json').write_text(json.dumps({'segments': []}), encoding='utf-8')
    spec = _spec_data()
    spec.update(jobs=str(tmp_path / 'jobs'), musica=str(musica))
    spec['gravacoes']['cam'].update(camera=str(camera), offset=0.0)
    spec['reels'][0].update(janelas=[[0.5, 3.5]], molde='K')
    saida = tmp_path / 'out'
    assert run(_write_spec(tmp_path, spec), out=saida) == 0
    info = media.probe(saida / 'R01.mp4')
    # the 1,2 s track loops until the end; the reel keeps the voice's length
    assert 2.7 <= info['duration'] <= 3.6


def test_collect_words_joins_split_numbers():
    from video_editor.reels.timeline import collect_words
    nomes = ['82', '%', 'dos', '%', '34', ',2', 'bilhões', 'R', '$2']
    t = {'segments': [{'words': [dict(text=n, start=i, end=i + 0.5) for i, n in enumerate(nomes)]}]}
    assert [w['t'] for w in collect_words(t, [(0, 20)])] == ['82%', 'dos', '34,2', 'bilhões', 'R$2']


def test_numbers_pop_with_units_and_skip_years():
    from video_editor.reels.numeros import extract_numbers, number_events
    texto = '1,5 trilhão por ano pra dar 600 reais em 2026 e 1 trilhão e meio , 82% build 2'
    palavras = [dict(t=w, s=i * 0.5, e=i * 0.5 + 0.4) for i, w in enumerate(texto.split())]
    assert [n for _, n in extract_numbers(palavras)] == ['1,5 TRILHÃO', 'R$ 600', '1 TRILHÃO E MEIO', '82%']
    eventos = number_events(palavras)
    assert len(eventos) == 4 and all(r'\q2' in e and 'Dialogue: 2,' in e for e in eventos)


def test_molde_l_puts_the_picture_and_the_band_in_the_hook(tmp_path):
    from PIL import Image
    from video_editor.reels.hook import write_hook
    foto = tmp_path / 'f.png'
    Image.new('RGB', (400, 300), (0, 0, 255)).save(foto)
    png = Image.open(write_hook('TÍTULO', 'linha dois', 'L', tmp_path / 'g.png', foto=foto))
    assert png.getpixel((540, 300))[:3] == (0, 0, 255)   # picture on top
    assert png.getpixel((20, 900))[:3] == (122, 18, 24)  # title band
    assert png.getpixel((540, 1400))[3] == 0              # face area stays clear
    sem = Image.open(write_hook('TÍTULO', '', 'L', tmp_path / 'h.png'))
    assert sem.getpixel((540, 300))[3] == 0               # no picture: the wide shot shows


@pytest.mark.parametrize('letra,topo,rosto,fundo', [('O', 920, 1095, (17, 17, 20)),
                                                    ('P', 768, 920, (244, 241, 234))])
def test_cortes_layouts_band_sits_between_top_and_face(tmp_path, letra, topo, rosto, fundo):
    from PIL import Image
    from video_editor.reels.hook import write_hook
    png = Image.open(write_hook('SEU *CHEFE* MENTIU', 'linha dois', letra, tmp_path / 'g.png'))
    assert png.getpixel((10, (topo + rosto) // 2))[:3] == fundo
    assert png.getpixel((10, topo - 20))[3] == 0 and png.getpixel((10, rosto + 20))[3] == 0
    filtro = build_filter(letra, [(0, 3)], 'c.cmd', 3.0, 1920, 1080, 'r.ass')
    assert f'crop=1080:{topo}[topo]' in filtro and f'[rosto]overlay=0:{rosto}' in filtro


def test_band_keyword_markup_and_default():
    from video_editor.reels.hook import _marcar, _pedacos
    assert _pedacos('SEU *CHEFE* MENTIU') == [('SEU ', False), ('CHEFE', True), (' MENTIU', False)]
    assert _marcar('CONSEQUÊNCIAS DO FIM', 'NO BRASIL')[0] == '*CONSEQUÊNCIAS* DO FIM'


def test_molde_n_captions_use_the_condensed_font(tmp_path):
    from video_editor.reels.captions import build_ass
    from video_editor.reels.templates import molde
    leg = molde('N').legenda
    texto = build_ass([dict(t='oi', s=0, e=0.5)], tmp_path / 'a.ass', y=leg.y, tamanho=leg.tamanho,
                      fonte=leg.fonte, escala=leg.escala, contorno=leg.contorno).read_text(encoding='utf-8')
    assert 'Style: L,Bahnschrift,100,' in texto and ',1,0,0,0,80,100,0,0,1,5,2,' in texto
    assert molde('O').legenda is None and molde('P').legenda is None


def test_molde_q_face_on_top_band_then_picture(tmp_path):
    from PIL import Image
    from video_editor.reels.hook import write_hook
    foto = tmp_path / 'f.png'
    Image.new('RGB', (300, 300), (0, 0, 255)).save(foto)
    png = Image.open(write_hook('O GOLPE MAIS ANTIGO', 'DA *HUMANIDADE*', 'Q', tmp_path / 'g.png', foto=foto))
    assert png.getpixel((540, 500))[3] == 0                  # face area stays clear
    assert png.getpixel((10, 1000))[:3] == (138, 23, 18)     # red band 921-1090
    assert png.getpixel((540, 1500))[:3] == (0, 0, 255)      # picture below
    filtro = build_filter('Q', [(0, 3)], 'c.cmd', 3.0, 1920, 1080, 'r.ass')
    assert '[bg][rosto]overlay=0:0:' in filtro and '[midia]' not in filtro
    # face at the bottom, a video clip (input 2) on top
    filtro = build_filter('Q', [(0, 3)], 'c.cmd', 3.0, 1920, 1080, 'r.ass', invertido=True,
                          video_midia=2)
    assert '[bg][rosto]overlay=0:999:' in filtro
    assert '[2:v]scale=1080:830:force_original_aspect_ratio=increase,crop=1080:830' in filtro
    assert '[t1][midia]overlay=0:0:shortest=1[quadro]' in filtro
    baixo = Image.open(write_hook('A', '*B*', 'Q', tmp_path / 'h.png', foto=foto, invertido=True))
    assert baixo.getpixel((540, 400))[:3] == (0, 0, 255)      # picture on top
    assert baixo.getpixel((10, 900))[:3] == (138, 23, 18)     # band 830-999
    assert baixo.getpixel((540, 1500))[3] == 0                # face below


def test_molde_q_needs_media(tmp_path):
    data = _spec_data()
    data['reels'][0]['molde'] = 'Q'
    spec = load_spec(_write_spec(tmp_path, data))
    assert spec.midia_de(spec.reels[0]) is None
    data['reels'][0]['rosto'] = 'lado'
    with pytest.raises(Exception, match='cima'):
        load_spec(_write_spec(tmp_path, data))


def test_busca_keeps_clean_cc_pictures_wikimedia_first():
    from video_editor.reels.busca import bloqueado, candidatas
    itens = [
        dict(imageUrl='https://x.istockphoto.com/a.jpg', domain='istockphoto.com', imageWidth=3000, imageHeight=2000),
        dict(imageUrl='https://loja.amazon.com.br/a.jpg', domain='amazon.com.br', imageWidth=3000, imageHeight=2000),
        dict(imageUrl='https://a.org/p.jpg', domain='a.org', imageWidth=800, imageHeight=600),
        dict(imageUrl='https://b.org/grande.jpg', domain='b.org', imageWidth=4000, imageHeight=3000),
        dict(imageUrl='https://upload.wikimedia.org/c.jpg', domain='commons.wikimedia.org', imageWidth=1200, imageHeight=900),
    ]
    assert bloqueado(itens[0]) and bloqueado(itens[1]) and not bloqueado(itens[3])
    assert [i['domain'] for i in candidatas(itens)] == ['commons.wikimedia.org', 'b.org']


def test_busca_downloads_and_writes_the_source(tmp_path, monkeypatch):
    import io
    from PIL import Image
    from video_editor.reels import busca

    buf = io.BytesIO()
    Image.new('RGB', (1200, 900), (200, 0, 0)).save(buf, 'JPEG')
    foto = buf.getvalue()

    class Resposta:
        def __init__(self, status=200, dados=None, tipo='image/jpeg', js=None):
            self.status_code, self._dados, self.headers, self._js = status, dados, {'Content-Type': tipo}, js
        def json(self): return self._js
        def iter_content(self, chunk_size): yield self._dados

    class Sessao:
        def post(self, url, **kw):
            assert kw['json']['tbs'] == 'il:cl' and kw['json']['q'] == 'cobra maçã'
            return Resposta(js={'images': [
                dict(imageUrl='https://a.org/1.jpg', link='https://a.org/p', domain='a.org', imageWidth=1200, imageHeight=900),
                dict(imageUrl='https://b.org/2.jpg', domain='b.org', imageWidth=1300, imageHeight=900)]})
        def get(self, url, **kw):
            return Resposta(dados=foto) if '1.jpg' in url else Resposta(tipo='text/html', dados=b'x')

    monkeypatch.setattr(busca, '_chave', lambda: 'k')
    salvas = busca.buscar('cobra maçã', tmp_path, 'R01', sessao=Sessao())
    assert [p.name for p in salvas] == ['R01-1.jpg']
    assert 'https://a.org/p' in (tmp_path / 'R01-1.fonte.txt').read_text(encoding='utf-8')
    assert busca.ja_baixadas(tmp_path, 'R01') == salvas


def test_midia_de_searches_once_then_reuses(tmp_path, monkeypatch):
    from pathlib import Path
    from video_editor.reels import busca
    data = _spec_data()
    data['reels'][0].update(molde='Q', busca='cobra maçã')
    spec = load_spec(_write_spec(tmp_path, data))
    chamadas = []

    def falsa(consulta, pasta, nome, **kw):
        chamadas.append(consulta)
        destino = Path(pasta) / f'{nome}-1.jpg'
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b'x')
        return [destino]

    monkeypatch.setattr(busca, "buscar_com_alternativas", falsa)
    assert spec.midia_de(spec.reels[0]).name == 'R01-1.jpg'
    assert spec.midia_de(spec.reels[0]).name == 'R01-1.jpg'
    assert chamadas == ['cobra maçã']


def test_busca_options_and_shorter_forms():
    from video_editor.reels.busca import consultas
    assert consultas('robô escritório computador|robot office') == [
        'robô escritório computador', 'robô escritório', 'robô', 'robot office', 'robot']


def test_cold_open_plays_first_from_its_own_camera_input():
    from video_editor.reels.templates import build_filter
    filtro = build_filter('Q', [(50.0, 52.0), (10.0, 20.0)], 'c.cmd', 12.0, 1920, 1080, 'l.ass',
                          seek=9.0, video_midia=2, abertura=3)
    assert '[3:v]trim=duration=2.000' in filtro and '[abv][corpov]concat=n=2:v=1:a=0' in filtro
    assert '[3:a]atrim=duration=2.000' in filtro and '[aba][corpoa]concat=n=2:v=0:a=1' in filtro
    assert 'between(t,1.000,11.000)' in filtro and 'between(t,41' not in filtro


def test_abertura_must_be_a_valid_range(tmp_path):
    data = _spec_data()
    data['reels'][0]['abertura'] = [5, 3]
    with pytest.raises(SpecError, match='abertura'):
        load_spec(_write_spec(tmp_path, data))


def test_molde_q_captions_follow_the_face():
    from video_editor.reels.templates import molde
    leg = molde('Q').legenda
    assert leg.y < 921 and 999 < leg.y_baixo < 1870


def test_caption_fixes_keep_punctuation():
    from video_editor.reels.render import corrigir_palavras
    palavras = [dict(t='para'), dict(t='afogar'), dict(t='um.'), dict(t='Substituído.')]
    corrigir_palavras(palavras, {'Afogar': 'folgar', 'substituído': 'substituir'})
    assert [p['t'] for p in palavras] == ['para', 'folgar', 'um.', 'substituir.']


def test_enquadre_moves_the_crop_down():
    from video_editor.reels.templates import _camera
    padrao = _camera('Q', 1920, 1080)
    baixo = _camera('Q', 1920, 1080, 1.0)
    assert padrao.startswith('crop@rosto=821:700:0:38')
    assert baixo.startswith('crop@rosto=821:700:0:380')


def test_pergunta_card_sits_on_the_half_without_the_face(tmp_path):
    from video_editor.reels.pergunta import write_pergunta
    baixo = Image.open(write_pergunta('Você confia no ChatGPT?', tmp_path / 'a.png'))
    cima = Image.open(write_pergunta('Você confia no ChatGPT?', tmp_path / 'b.png', invertido=True))
    assert baixo.size == (1080, 1920)
    assert baixo.getpixel((540, 1440))[3] > 0 and baixo.getpixel((540, 400))[3] == 0
    assert cima.getpixel((540, 560))[3] > 0 and cima.getpixel((540, 1500))[3] == 0


def test_pergunta_filter_shows_the_card_only_at_the_end():
    from video_editor.reels.pergunta import pergunta_filter
    filtro = pergunta_filter(20.0)
    assert "enable='gte(t,17.000)'" in filtro and filtro.endswith('[v]')


def test_spec_accepts_pergunta(tmp_path):
    data = _spec_data()
    data['reels'][0]['pergunta'] = 'Você aceitaria?'
    spec = load_spec(_write_spec(tmp_path, data))
    assert spec.reels[0].pergunta == 'Você aceitaria?'


def test_render_command_caps_the_output_duration():
    # FFmpeg 8.0 would otherwise pad the audio up to the length of the input
    from video_editor.reels.render import _render_command
    comando = _render_command('ffmpeg', 0.0, 4.0, 'cam.mp4', 'hook.png', 'filtro', 'out.mp4',
                              'libx264', duracao=3.0)
    assert comando[-5:] == ['-t', '3.000', '-movflags', '+faststart', 'out.mp4']
