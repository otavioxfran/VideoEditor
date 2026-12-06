import io
import json

import numpy as np
import pytest
from PIL import Image, ImageDraw

from video_editor.thumbs import cutout, frames, scoring
from video_editor.thumbs.draw import draw_object, fit_font
from video_editor.thumbs.spec import Objeto, Spec, SpecError, ThumbError, load_spec


def _spec_data():
    return {
        'thumbs': [{
            'imagem': 'frame.png',
            'linhas': ['TEM', 'PEGADINHA'],
            'layout': 'pessoa-direita',
            'cor': '#C6F24E',
            'objeto': {'tipo': 'nenhum'},
            'saida': 'mesada-a.jpg',
        }]
    }


def _write_spec(tmp_path, data, name='spec.json'):
    path = tmp_path / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


def _row(t, conf=0.8, nitidez=100.0, area=0.1, boca=1.0):
    return dict(t=t, conf=conf, nitidez=nitidez, area=area, boca=boca)


def test_example_spec_reproduces_two_prototype_thumbs():
    from pathlib import Path
    exemplo = Path(__file__).resolve().parents[1] / 'examples' / 'thumbs-spec.example.json'
    spec = load_spec(exemplo)
    assert [thumb.saida for thumb in spec.thumbs] == ['mesada-a.jpg', '6x1-a.jpg']
    assert spec.thumbs[0].linhas == ['TEM', 'PEGADINHA']
    assert spec.thumbs[1].layout == 'pessoa-esquerda'
    assert spec.thumbs[1].tema == '#EB4034'
    assert spec.thumbs[0].objeto.tipo == 'notificacao'
    assert spec.thumbs[1].objeto.tipo == 'calendario'


def test_load_spec_accepts_a_bare_list_and_relative_paths(tmp_path):
    path = _write_spec(tmp_path, _spec_data()['thumbs'])
    spec = load_spec(path)
    assert spec.base == tmp_path.resolve()
    assert spec.imagem_path(spec.thumbs[0]) == (tmp_path / 'frame.png').resolve()
    assert spec.thumbs[0].tema is None
    assert spec.thumbs[0].tema_efetivo == '#C6F24E'


def test_load_spec_accepts_a_video_frame(tmp_path):
    data = _spec_data()
    data['thumbs'][0]['imagem'] = {'video': 'camera.mp4', 't': 12.5, 'espelhar': True}
    spec = load_spec(_write_spec(tmp_path, data))
    quadro = spec.thumbs[0].imagem
    assert quadro.espelhar is True
    assert spec.video_path(quadro) == (tmp_path / 'camera.mp4').resolve()


@pytest.mark.parametrize('mutacao, trecho', [
    (lambda d: d.pop('thumbs'), 'thumbs: campo obrigatório ausente'),
    (lambda d: d.update(thumbs=[]), 'lista vazia'),
    (lambda d: d['thumbs'][0].update(layout='lado'), 'pessoa-direita'),
    (lambda d: d['thumbs'][0].update(cor='verde'), 'cor hexadecimal'),
    (lambda d: d['thumbs'][0].update(tema='vermelho'), 'cor hexadecimal'),
    (lambda d: d['thumbs'][0].pop('imagem'), 'imagem: campo obrigatório ausente'),
    (lambda d: d['thumbs'][0].update(linhas=[]), 'lista vazia'),
    (lambda d: d['thumbs'][0].update(linhas=['A', 'B', 'C']), 'no máximo 2 linhas'),
    (lambda d: d['thumbs'][0].update(saida='sub/x.jpg'), 'sem pastas'),
    (lambda d: d['thumbs'][0].update(saida='x.gif'), 'extensão'),
    (lambda d: d['thumbs'][0].update(saida='folha.jpg'), 'reservado'),
    (lambda d: d['thumbs'].append(dict(d['thumbs'][0])), 'nome de saída repetido'),
    (lambda d: d['thumbs'][0].update(extra=1), 'campo desconhecido'),
    (lambda d: d.update(extra=1), 'campo desconhecido'),
    (lambda d: d['thumbs'][0].update(objeto={'tipo': 'video'}), 'notificacao'),
    (lambda d: d['thumbs'][0].update(objeto={'tipo': 'notificacao'}),
     'exige "titulo"'),
    (lambda d: d['thumbs'][0].update(objeto={'tipo': 'chat', 'nome': 'Ana',
                                              'status': 'online'}), 'exige "mensagens"'),
    (lambda d: d['thumbs'][0].update(imagem={'video': 'v.mp4', 't': -1}),
     'não pode ser negativo'),
    (lambda d: d['thumbs'][0].update(imagem={'video': 'v.mp4', 't': 'abc'}),
     'precisa ser numérico'),
    (lambda d: d['thumbs'][0].update(imagem={'video': '', 't': 1}), 'não pode ficar vazio'),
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


def test_rank_prefers_sharp_big_confident_face():
    linhas = [
        _row(0, conf=0.55, nitidez=20, area=0.04, boca=0.70),
        _row(20, conf=0.96, nitidez=220, area=0.22, boca=1.20),
        _row(40, conf=0.50, nitidez=10, area=0.02, boca=0.50),
    ]
    ranking = scoring.rank(linhas)
    melhor = max(ranking, key=lambda item: item['nota'])
    assert melhor['t'] == 20
    assert all('nota' in item for item in ranking)


def test_choose_respects_the_minimum_distance_between_frames():
    linhas = [_row(t, conf=1.0 - indice * 0.08, nitidez=200 - indice,
                   area=0.2 - indice * 0.01, boca=1.2 - indice * 0.02)
              for indice, t in enumerate(range(0, 50, 5))]
    escolhidos = scoring.choose(linhas, n=10, min_distance=12)
    tempos = sorted(item['t'] for item in escolhidos)
    assert tempos
    assert all(depois - antes >= 12 for antes, depois in zip(tempos, tempos[1:]))


def test_choose_limits_n_and_handles_empty_or_single_samples():
    linhas = [_row(t, conf=1.0 - t / 100.0) for t in range(0, 100, 10)]
    assert len(scoring.choose(linhas, n=2, min_distance=0)) == 2
    assert scoring.choose([], n=10) == []
    unico = scoring.choose([_row(3.0)], n=5)
    assert [item['t'] for item in unico] == [3.0]


def test_rank_ignores_samples_with_non_finite_metrics():
    linhas = [_row(1.0), _row(2.0, conf=float('nan')), _row(3.0, nitidez=float('inf'))]
    ranking = scoring.rank(linhas)
    assert [item['t'] for item in ranking] == [1.0]


def test_row_from_face_computes_area_mouth_and_center_on_a_synthetic_frame():
    rng = np.random.default_rng(0)
    frame = rng.integers(0, 255, size=(200, 300, 3), dtype=np.uint8)
    face = np.array([
        100, 40, 100, 100,
        130, 80, 170, 80,
        150, 100,
        130, 130, 170, 130,
        0.9,
    ], dtype=float)
    linha = scoring.row_from_face(frame, face, t=2.5)
    assert linha['t'] == 2.5
    assert linha['conf'] == pytest.approx(0.9)
    assert linha['area'] == pytest.approx(100 * 100 / (300 * 200))
    assert linha['boca'] == pytest.approx(1.0)
    assert linha['cx'] == pytest.approx((100 + 50) / 300)
    assert linha['nitidez'] > 0
    assert scoring.row_from_face(frame, np.array([400, 40, 10, 10, 0, 0, 0, 0, 0, 0,
                                                  0, 0, 0, 0, 0.5])) is None


def test_iter_raw_frames_reads_bgr_frames_from_a_stream():
    largura, altura = 2, 2
    dados = bytes(range(largura * altura * 3 * 2))
    quadros = list(frames.iter_raw_frames(io.BytesIO(dados), largura, altura))
    assert len(quadros) == 2
    assert quadros[0].shape == (altura, largura, 3)
    assert quadros[0][0, 0, 0] == 0
    assert quadros[1][0, 0, 0] == 12


def test_iter_raw_frames_rejects_an_incomplete_frame():
    with pytest.raises(ThumbError, match='incompleto'):
        list(frames.iter_raw_frames(io.BytesIO(b'12345'), 2, 2))


def test_run_frames_writes_the_best_frames_contact_sheet_and_notes(tmp_path, monkeypatch):
    video = tmp_path / 'video.mp4'
    video.write_bytes(b'fake')
    info = dict(width=320, height=180, fps=30.0, duration=40.0)
    linhas = [_row(0), _row(20), _row(40)]
    quadros = {tempo: Image.new('RGB', (320, 180), (tempo, 40, 60))
               for tempo in (0, 20, 40)}

    monkeypatch.setattr(frames, 'score_video', lambda *a, **k: (linhas, info))
    monkeypatch.setattr(
        frames, 'extract_frame',
        lambda _video, t, mirror=False, info=None: quadros[t],
    )

    resultado = frames.run_frames(video, out=tmp_path / 'out', fps=2, n=2)

    assert resultado['total'] == 3
    assert [item['t'] for item in resultado['melhores']] == [0.0, 20.0]
    assert (tmp_path / 'out' / 'melhor-01.jpg').is_file()
    assert (tmp_path / 'out' / 'melhor-02.jpg').is_file()
    assert resultado['folha'].is_file()
    notas = json.loads(resultado['notas'].read_text(encoding='utf-8'))
    assert notas['quadros_com_rosto'] == 3
    assert [item['arquivo'] for item in notas['melhores']] == [
        'melhor-01.jpg', 'melhor-02.jpg',
    ]


def test_largest_blob_keeps_only_the_biggest_component():
    alfa = np.zeros((100, 100), dtype=np.uint8)
    alfa[10:30, 10:30] = 255       # 400 px
    alfa[60:70, 60:70] = 255       # 100 px
    mantido = cutout.keep_largest_blob(alfa)
    assert mantido[20, 20] == 255
    assert mantido[65, 65] == 0
    assert mantido.sum() == alfa[10:30, 10:30].sum()


def test_fit_font_shrinks_the_text_to_the_available_width():
    desenho = ImageDraw.Draw(Image.new('RGB', (1280, 720)))
    texto = 'PALAVRA GRANDE PARA CABER'
    fonte = fit_font(desenho, texto, 400, tamanho_max=150, tamanho_min=50)
    assert desenho.textlength(texto, font=fonte) <= 400 or fonte.size == 50


@pytest.mark.parametrize('objeto', [
    {'tipo': 'nenhum'},
    {'tipo': 'notificacao', 'titulo': 'TITULO', 'valor': 'VALOR',
     'linha': 'LINHA', 'quando': 'agora'},
    {'tipo': 'calendario', 'titulo': 'TITULO', 'rodape': 'RODAPE',
     'dias': ['S', 'T', 'Q', 'Q', 'S', 'S', 'D'], 'livres': [6]},
    {'tipo': 'chat', 'nome': 'Ana', 'status': 'online', 'mensagens': ['oi', 'tudo bem?'],
     'destaque': 'Assinatura renovada'},
])
def test_each_object_draws_without_error_on_a_blank_canvas(objeto):
    canvas = Image.new('RGBA', (1280, 720), (0, 0, 0, 0))
    draw_object(canvas, Objeto.model_validate(objeto), (100, 100), -5, (198, 242, 78))
    if objeto['tipo'] == 'nenhum':
        assert canvas.getbbox() is None
    else:
        assert canvas.getbbox() is not None
        assert canvas.size == (1280, 720)


def test_tema_drives_background_and_glow_while_cor_keeps_the_text(tmp_path, monkeypatch):
    from video_editor.thumbs import render

    visto = {}

    def fundo(cor, centro, semente=7):
        visto['fundo'] = cor
        return Image.new('RGBA', (render.W, render.H), (0, 0, 0, 255))

    def texto(_tela, _linhas, _x, _y, _largura, cor, tamanho_max=150):
        visto['texto'] = cor
        return _y

    def colar(_tela, _pessoa, _altura, _x, _topo, contorno=(255, 255, 255),
              brilho=(198, 242, 78)):
        visto['brilho'] = brilho
        return _tela

    monkeypatch.setattr(render, 'background', fundo)
    monkeypatch.setattr(render, 'draw_text', texto)
    monkeypatch.setattr(render, 'paste_person', colar)
    monkeypatch.setattr(
        render, 'person_cutout',
        lambda _imagem: Image.new('RGBA', (20, 40), (10, 10, 10, 255)),
    )
    foto = tmp_path / 'foto.png'
    Image.new('RGB', (900, 1600), (40, 80, 120)).save(foto)
    spec = Spec(thumbs=[dict(
        imagem=str(foto), linhas=['A', 'B'], cor='#C6F24E', tema='#EB4034',
        objeto={'tipo': 'nenhum'}, saida='tema.jpg',
    )])
    spec._base = tmp_path

    imagem, avisos = render.build_thumb(spec, spec.thumbs[0])

    assert visto == {
        'fundo': (235, 64, 52),
        'brilho': (235, 64, 52),
        'texto': (198, 242, 78),
    }
    assert imagem.size == (1280, 720)
    assert avisos == []


@pytest.mark.parametrize('tamanho', [(900, 1600), (1600, 900)])
def test_render_falls_back_to_the_whole_frame_when_cutout_fails(
    tmp_path, monkeypatch, tamanho
):
    from video_editor.thumbs import render

    def falha(_imagem):
        raise cutout.CutoutUnavailable('rembg não está instalado')

    monkeypatch.setattr(render, 'person_cutout', falha)
    foto = tmp_path / 'celular.jpg'
    Image.new('RGB', tamanho, (40, 80, 120)).save(foto)
    spec = Spec(thumbs=[dict(
        imagem=str(foto), linhas=['TESTE', 'SEM RECORTE'], saida='fallback.jpg',
    )])
    spec._base = tmp_path
    resultado = render.render_thumb(spec, spec.thumbs[0], tmp_path / 'out')
    assert resultado['path'].is_file()
    with Image.open(resultado['path']) as imagem:
        assert imagem.size == (1280, 720)
    assert resultado['warnings']
    assert 'sem recorte' in resultado['warnings'][0]


def test_render_spec_writes_every_thumb_and_the_comparison_sheet(tmp_path, monkeypatch):
    from video_editor.thumbs import render

    monkeypatch.setattr(render, 'person_cutout', lambda _: (_ for _ in ()).throw(
        cutout.CutoutUnavailable('sem rembg')
    ))
    foto = tmp_path / 'foto.png'
    Image.new('RGB', (1920, 1080), (80, 40, 20)).save(foto)
    spec = Spec(thumbs=[
        dict(imagem=str(foto), linhas=['UM'], saida='a.jpg'),
        dict(imagem=str(foto), linhas=['DOIS'], layout='pessoa-esquerda',
             objeto={'tipo': 'chat', 'nome': 'Ana', 'status': 'online',
                     'mensagens': ['oi']}, saida='b.png'),
    ])
    spec._base = tmp_path
    resultado = render.render_spec(spec, out_dir=tmp_path / 'saida')
    assert resultado['folha'].is_file()
    assert [item['path'].name for item in resultado['resultados']] == ['a.jpg', 'b.png']
    with Image.open(resultado['folha']) as folha:
        assert folha.size == (1280, 360)


@pytest.mark.slow
def test_render_one_thumb_with_rembg(tmp_path):
    from video_editor.thumbs import render

    if not cutout.available():
        pytest.skip('rembg não está instalado')

    quadro = Image.new('RGB', (480, 640), (25, 35, 45))
    desenho = ImageDraw.Draw(quadro)
    desenho.ellipse((180, 80, 300, 210), fill=(226, 181, 143))   # cabeça
    desenho.ellipse((130, 210, 350, 560), fill=(70, 130, 190))   # corpo
    foto = tmp_path / 'sintetica.png'
    quadro.save(foto)
    spec = Spec(thumbs=[dict(
        imagem=str(foto), linhas=['THUMB', 'REAL'], objeto={'tipo': 'nenhum'},
        saida='rembg.jpg',
    )])
    spec._base = tmp_path
    resultado = render.render_thumb(spec, spec.thumbs[0], tmp_path / 'out')
    with Image.open(resultado['path']) as imagem:
        assert imagem.size == (1280, 720)
