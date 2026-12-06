import json
import subprocess

import pytest
from PIL import Image

from video_editor.reels import face
from video_editor.reels.captions import build_ass
from video_editor.reels.hook import write_hook
from video_editor.reels.spec import SpecError, load_spec
from video_editor.reels.templates import build_filter, crop_tracks, select_expression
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
    assert 'crop@rosto=1000:1080' in filtros['C'] and 'overlay=0:840' in filtros['C']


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
    (lambda d: d['reels'][0].update(molde='Z'), 'A, B ou C'),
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


@pytest.mark.parametrize('molde', ['A', 'B', 'C'])
def test_hook_png_is_a_full_vertical_frame(tmp_path, molde):
    destino = write_hook('PRIMEIRA LINHA', 'segunda linha', molde,
                         tmp_path / f'{molde}.png', assinatura='@canal')
    with Image.open(destino) as imagem:
        assert imagem.size == (1080, 1920)
        assert imagem.mode == 'RGBA'


@pytest.mark.slow
@pytest.mark.parametrize('molde', ['A', 'B', 'C'])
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
    path = _write_spec(tmp_path, spec)

    saida = tmp_path / 'out'
    assert run(path, out=saida) == 0
    final = saida / 'R01.mp4'
    assert final.is_file()
    info = media.probe(final)
    assert info['width'] == 1080 and info['height'] == 1920
    assert 2.7 <= info['duration'] <= 3.6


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
