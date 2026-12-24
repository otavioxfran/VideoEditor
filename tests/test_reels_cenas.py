"""Testes dos moldes R, S e T (compositor de cenas, legendas, música e SPEC)."""
import hashlib
import json
import math
import subprocess
import wave

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

from video_editor.reels import cenas
from video_editor.reels.captions import build_ass, dividir_intervalo
from video_editor.reels.spec import Cena, ReelError, SpecError, load_spec


# --------------------------------------------------------------------------- helpers


def _write_spec(tmp_path, data, name='spec.json'):
    path = tmp_path / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


def _spec_base(**reel):
    base = {
        'id': 'R01',
        'gravacao': 'cam',
        'janelas': [[0, 5]],
        'gancho': ['LINHA UM'],
        'molde': 'S',
    }
    base.update(reel)
    return {
        'gravacoes': {'cam': {'job': 'job1', 'camera': 'camera.mp4', 'offset': 0.0}},
        'reels': [base],
    }


def _carregar(tmp_path, **reel):
    return load_spec(_write_spec(tmp_path, _spec_base(**reel)))


# --------------------------------------------------------------------------- SPEC


def test_spec_aceita_cenas_nos_moldes_r_s_t_e_musica_lu_padrao_10(tmp_path):
    cenas_r = [{'ate': 2.0, 'tipo': 'dividida', 'midia': 'a.jpg'},
               {'ate': 99, 'tipo': 'tela', 'midia': 'b.jpg', 'zoom': [1.0, 1.1],
                'foco': [0.5, 0.4]}]
    spec = _carregar(tmp_path, molde='R', cenas=cenas_r)
    reel = spec.reels[0]
    assert reel.musica_lu == 10.0
    assert [c.tipo for c in reel.cenas] == ['dividida', 'tela']
    assert reel.cenas[1].zoom == (1.0, 1.1) and reel.cenas[1].foco == (0.5, 0.4)

    spec = _carregar(tmp_path, molde='S', cenas=[
        {'ate': 1.0, 'tipo': 'rosto'},
        {'ate': 99, 'tipo': 'comparacao', 'midias': ['a.jpg', 'b.jpg'],
         'rotulos': ['A', 'B']},
    ], musica_lu=6.0)
    assert spec.reels[0].cenas[1].selos is None
    assert spec.reels[0].musica_lu == 6.0

    spec = _carregar(tmp_path, molde='T', cenas=[
        {'ate': 1.0, 'tipo': 'rosto'},
        {'ate': 99, 'tipo': 'dividida', 'midia': 'a.jpg'},
    ], figurinhas=[{'de': 0.2, 'ate': 0.8, 'midia': 'fig.png'}], musica_lu=30.0)
    assert spec.reels[0].figurinhas[0].midia == 'fig.png'
    assert spec.reels[0].musica_lu == 30.0


@pytest.mark.parametrize('valor', [5.9, 30.1, float('nan')])
def test_spec_musica_lu_limites(tmp_path, valor):
    with pytest.raises(SpecError, match='musica_lu'):
        _carregar(tmp_path, molde='R', cenas=[{'ate': 99, 'tipo': 'rosto'}],
                  musica_lu=valor)


@pytest.mark.parametrize('dados, trecho', [
    ({'molde': 'A', 'cenas': [{'ate': 99, 'tipo': 'rosto'}]}, 'cenas'),
    ({'molde': 'Q', 'midia': 'a.jpg', 'cenas': [{'ate': 99, 'tipo': 'rosto'}]}, 'cenas'),
    ({'molde': 'Q', 'midia': 'a.jpg',
      'figurinhas': [{'de': 0.1, 'ate': 0.2, 'midia': 'f.png'}]}, 'figurinhas'),
    ({'molde': 'R'}, 'cenas'),
    ({'molde': 'S', 'cenas': []}, 'cenas'),
    ({'molde': 'S', 'cenas': [{'ate': 2, 'tipo': 'rosto'},
                              {'ate': 2, 'tipo': 'rosto'}]}, 'maior'),
    ({'molde': 'S', 'cenas': [{'ate': 0, 'tipo': 'rosto'}]}, 'positivo'),
    ({'molde': 'S', 'cenas': [{'ate': 1, 'tipo': 'inventado'}]}, 'tipos'),
    ({'molde': 'S', 'cenas': [{'ate': 1, 'tipo': 'dividida'}]}, 'midia'),
    ({'molde': 'S', 'cenas': [{'ate': 1, 'tipo': 'tela'}]}, 'midia'),
    ({'molde': 'S', 'cenas': [{'ate': 1, 'tipo': 'comparacao',
                               'midias': ['a.jpg'], 'rotulos': ['A', 'B']}]}, 'midias'),
    ({'molde': 'S', 'cenas': [{'ate': 1, 'tipo': 'comparacao',
                               'midias': ['a.jpg', 'b.jpg'], 'rotulos': ['A']}]}, 'rotulos'),
    ({'molde': 'S', 'cenas': [{'ate': 1, 'tipo': 'comparacao',
                               'midias': ['a.jpg', 'b.jpg'], 'rotulos': ['A', 'B'],
                               'selos': ['1%']}]}, 'selos'),
    ({'molde': 'S', 'cenas': [{'ate': 1, 'tipo': 'rosto', 'sobra': 1}]}, 'desconhecido'),
    ({'molde': 'T', 'cenas': [{'ate': 99, 'tipo': 'rosto'}],
      'figurinhas': [{'de': 0.5, 'ate': 0.5, 'midia': 'f.png'}]}, 'maior'),
    ({'molde': 'T', 'cenas': [{'ate': 99, 'tipo': 'rosto'}],
      'figurinhas': [{'de': 0.1, 'ate': 0.5, 'midia': ' '}]}, 'vazia'),
])
def test_spec_rejeita_cenas_invalidas(tmp_path, dados, trecho):
    with pytest.raises(SpecError) as exc:
        _carregar(tmp_path, **dados)
    assert trecho in str(exc.value)


def test_caminho_midia_ausente_gera_reel_error_com_id(tmp_path):
    spec = _carregar(tmp_path, id='S42', molde='S', cenas=[
        {'ate': 1.0, 'tipo': 'dividida', 'midia': 'nao-existe.jpg'},
        {'ate': 99, 'tipo': 'rosto'},
    ])
    reel = spec.reels[0]
    with pytest.raises(ReelError) as exc:
        spec.caminho_midia(reel, reel.cenas[0].midia)
    assert 'S42' in str(exc.value) and 'não encontrada' in str(exc.value)


# --------------------------------------------------------------------------- funções puras


def test_easing_e_clamp():
    assert cenas.easing(-1) == 0.0
    assert cenas.easing(0) == 0.0
    assert cenas.easing(0.5) == pytest.approx(0.5)
    assert cenas.easing(1) == 1.0
    assert cenas.easing(3) == 1.0
    assert 0.0 < cenas.easing(0.25) < 0.25


def test_faixas_cenas_estende_corta_e_descarta():
    cenas_lista = [Cena(ate=2.4, tipo='rosto'),
                   Cena(ate=5.0, tipo='dividida', midia='a.jpg'),
                   Cena(ate=99, tipo='tela', midia='b.jpg')]
    faixas = cenas.faixas_cenas(cenas_lista, 6.2)
    assert faixas == [(0.0, 2.4, 0), (2.4, 5.0, 1), (5.0, 6.2, 2)]
    # the reel ends before the third scene: it is dropped
    assert cenas.faixas_cenas(cenas_lista, 4.5) == [(0.0, 2.4, 0), (2.4, 4.5, 1)]
    # the reel is longer than the last `ate`: the last scene is extended
    assert cenas.faixas_cenas(cenas_lista, 12.0)[-1] == (5.0, 12.0, 2)
    assert cenas.faixas_cenas([], 5.0) == []


def test_cena_no_instante_nos_limites_e_depois_do_fim():
    cenas_lista = [Cena(ate=2.0, tipo='rosto'),
                   Cena(ate=4.0, tipo='tela', midia='b.jpg'),
                   Cena(ate=99, tipo='rosto')]
    assert cenas.cena_no_instante(cenas_lista, 0.0, 5.0).tipo == 'rosto'
    assert cenas.cena_no_instante(cenas_lista, 1.999, 5.0).tipo == 'rosto'
    assert cenas.cena_no_instante(cenas_lista, 2.0, 5.0).tipo == 'tela'
    assert cenas.cena_no_instante(cenas_lista, 4.0, 5.0).tipo == 'rosto'
    assert cenas.cena_no_instante(cenas_lista, 50.0, 5.0).tipo == 'rosto'


def test_retangulo_rosto_preserva_proporcao_e_fica_dentro_do_quadro():
    for zoom, altura_base, enq, out_w, out_h in [
        (1.0, 1080.0, 0.35, 1080, 1920),
        (1.04, 1080.0, 0.0, 1080, 1920),
        (1.10, 1080.0, 0.0, 1080, 1920),
        (1.0, 920.0, 0.35, 1080, 845),
        (1.0, 900.0, 0.9, 1080, 990),
    ]:
        x0, y0, x1, y1 = cenas.retangulo_rosto(960, 1920, 1080, out_w, out_h,
                                               altura_base, enq, zoom)
        cw, ch = x1 - x0, y1 - y0
        assert 0 <= x0 < x1 <= 1920 and 0 <= y0 < y1 <= 1080
        assert abs((cw / ch) / (out_w / out_h) - 1.0) < 0.01
        assert ch <= math.ceil(altura_base / zoom) + 1
        if zoom <= 1.0 + 1e-9 and altura_base >= 1080.0:
            assert y0 == 0 and ch == 1080  # tall enough to use every camera line


def test_retangulo_rosto_segue_centro_e_enquadre_com_teto_seguro():
    esq = cenas.retangulo_rosto(0.0, 1920, 1080, 1080, 1920, 900.0, 0.35, 1.0)
    dir_ = cenas.retangulo_rosto(5000.0, 1920, 1080, 1080, 1920, 900.0, 0.35, 1.0)
    assert esq[0] == 0 and dir_[2] == 1920 and esq[0] < dir_[0]
    baixo = cenas.retangulo_rosto(960, 1920, 1080, 1080, 1920, 900.0, 1.0, 1.0)
    cima = cenas.retangulo_rosto(960, 1920, 1080, 1080, 1920, 900.0, 0.0, 1.0)
    assert cima[1] == 0 and 0 < baixo[1]
    # o enquadre nunca empurra o corte além da faixa segura do topo
    assert baixo[1] <= math.ceil(cenas.TOPO_SEGURO_FRACAO * 1080)


def test_recortar_rosto_e_midia_devolvem_tamanho_pedido():
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    quadro = cenas.recortar_rosto(frame, 960, 1080, 1920, 1080.0, 0.0, 1.04)
    assert quadro.shape == (1920, 1080, 3)
    imagem = np.zeros((600, 800, 3), dtype=np.uint8)
    for zoom in (1.0, 1.08):
        assert cenas.recortar_midia(imagem, 540, 960, zoom=zoom).shape == (960, 540, 3)


def test_zoom_rosto_s_e_t_conforme_rt1b():
    assert [cenas.zoom_rosto('S', 1, p) for p in (0.0, 0.5, 1.0)] == [1.0, 1.02, 1.04]
    assert [cenas.zoom_rosto('S', 2, p) for p in (0.0, 0.5, 1.0)] == [1.06, 1.08, 1.10]
    assert cenas.zoom_rosto('S', 4, 0.0) == pytest.approx(1.06)
    assert [cenas.zoom_rosto('T', 1, p) for p in (0.0, 0.5, 1.0)] == [1.04, 1.06, 1.08]
    assert cenas.zoom_rosto('T', 2, 0.0) == pytest.approx(1.04)


def test_whip_params_e_aplicar_whip():
    corte = 30
    assert cenas.whip_params(corte - 4, corte) is None
    assert cenas.whip_params(corte + 3, corte) is None
    saida = [cenas.whip_params(i, corte) for i in range(corte - 3, corte + 3)]
    assert all(p is not None for p in saida)
    assert [p[0] for p in saida] == ['sai'] * 3 + ['entra'] * 3
    assert saida[2][2] == -cenas.WHIP_MAX_SHIFT and saida[2][3] == cenas.WHIP_BLUR
    assert saida[3][2] > 0 and saida[3][3] > 1
    assert saida[-1][2] == 0 and saida[-1][3] == 1
    frame = np.arange(64 * 48 * 3, dtype=np.uint8).reshape(64, 48, 3)
    girado = cenas.aplicar_whip(frame, saida[1])
    assert girado.shape == frame.shape


def test_flash_clarao_e_aplicar_clarao():
    corte = 20
    assert cenas.flash_clarao(corte - 5, corte) is None
    assert cenas.flash_clarao(corte + 4, corte) is None
    infos = [cenas.flash_clarao(i, corte) for i in range(corte - 4, corte + 4)]
    assert all(info is not None for info in infos)
    assert max(info[0] for info in infos) <= cenas.FLASH_MAX + 1e-9
    assert infos[0][0] > 0 and infos[-1][0] > 0
    # laranja nas pontas, creme no meio (passa pelo meio sem chegar a 100%)
    assert infos[0][1][2] < 100 < infos[3][1][2]
    assert all(info[0] <= cenas.FLASH_MAX for info in infos)
    assert sum(infos[3][1]) > sum(infos[0][1]) >= sum(cenas.FLASH_LARANJA)
    frame = np.zeros((30, 20, 3), dtype=np.uint8)
    quente = cenas.aplicar_clarao(frame, infos[3])
    assert quente.shape == frame.shape and quente.mean() > 0  # nunca fica tudo preto
    assert cenas.aplicar_clarao(frame, None) is frame


def test_escala_figurinha_entrada_pop_e_saida():
    assert cenas.escala_figurinha(0.9, 1.0, 2.0) == 0.0
    assert cenas.escala_figurinha(2.0, 1.0, 2.0) == 0.0
    assert cenas.escala_figurinha(1.0 + 3.0 / 30.0, 1.0, 2.0) == pytest.approx(1.12, abs=1e-3)
    assert cenas.escala_figurinha(1.0 + 6.0 / 30.0, 1.0, 2.0) == pytest.approx(1.0)
    assert cenas.escala_figurinha(1.5, 1.0, 2.0) == pytest.approx(1.0)
    assert cenas.escala_figurinha(2.0 - 2.0 / 30.0, 1.0, 2.0) == pytest.approx(0.5)


def test_escala_pop_segundo_selo():
    assert cenas.escala_pop(0) == 0.0
    assert cenas.escala_pop(8) == 0.0
    pico = max(cenas.escala_pop(q) for q in range(8, 21))
    assert pico == pytest.approx(1.15, abs=1e-2)
    assert cenas.escala_pop(20) == 1.0
    assert cenas.escala_pop(99) == 1.0


def test_dividir_intervalo_e_build_ass_na_troca_de_cena(tmp_path):
    assert dividir_intervalo(0.2, 2.0, [0.5, 0.5, 2.0, 0.1, 3.0]) == \
        [(0.2, 0.5), (0.5, 2.0)]
    assert dividir_intervalo(1.0, 1.0, [1.0]) == []
    palavras = [{'t': 'teste', 's': 0.2, 'e': 1.6}]
    arq = build_ass(palavras, tmp_path / 's.ass', tamanho=84, max_palavras=3,
                    y_por_tempo=lambda t: 1500 if t < 1.0 else 863,
                    trocas=[1.0])
    texto = arq.read_text(encoding='utf-8')
    eventos = [linha for linha in texto.splitlines() if linha.startswith('Dialogue:')]
    assert len(eventos) == 2
    assert '\\pos(540,1500)' in eventos[0] and '\\pos(540,863)' in eventos[1]
    assert eventos[0].split(',')[1] == '0:00:00.20' and eventos[0].split(',')[2] == '0:00:01.00'
    assert eventos[1].split(',')[1] == '0:00:01.00' and eventos[1].split(',')[2] == '0:00:01.60'
    assert 'TESTE' in eventos[0] and 'TESTE' in eventos[1]


def test_legenda_das_cenas_posicoes_por_molde_e_cena(tmp_path):
    palavras = [{'t': 'teste', 's': 0.05, 'e': 1.45}]
    casos = [
        ('S', [{'ate': 0.4, 'tipo': 'rosto'},
               {'ate': 0.7, 'tipo': 'dividida', 'midia': 'a.jpg'},
               {'ate': 1.0, 'tipo': 'comparacao', 'midias': ['a.jpg', 'b.jpg'],
                'rotulos': ['A', 'B']},
               {'ate': 1.2, 'tipo': 'tela', 'midia': 'b.jpg'},
               {'ate': 99, 'tipo': 'rosto'}],
         1500, [1500, 806, 863, 900, 1500]),
        ('T', [{'ate': 0.5, 'tipo': 'rosto'},
               {'ate': 0.9, 'tipo': 'dividida', 'midia': 'a.jpg'},
               {'ate': 1.2, 'tipo': 'tela', 'midia': 'b.jpg'},
               {'ate': 99, 'tipo': 'rosto'}],
         1560, [1560, 960, 1365, 1560]),
    ]
    for molde, cenas_spec, _, esperados in casos:
        spec = _carregar(tmp_path, molde=molde, cenas=cenas_spec)
        reel = spec.reels[0]
        faixas = cenas.faixas_cenas(reel.cenas, 1.5)
        arq = cenas._legenda_das_cenas(reel, faixas, palavras, tmp_path)
        texto = arq.read_text(encoding='utf-8')
        achados = []
        for linha in texto.splitlines():
            if linha.startswith('Dialogue:') and '\\pos(540,' in linha:
                achados.append(int(linha.split('\\pos(540,')[1].split(')')[0]))
        assert achados == esperados
    assert cenas._posicoes_legenda('S')['rosto'] == 1500
    assert cenas._posicoes_legenda('T')['rosto'] == 1560
    assert cenas._posicoes_legenda('R')['rosto'] == 690


def test_comparacao_rotulos_e_selos_dentro_das_telas():
    assert (cenas.MONITOR_X, cenas.MONITOR_X + cenas.MONITOR_W) == (50, 1030)
    assert (cenas.MONITOR_1_Y, cenas.MONITOR_1_Y + cenas.MONITOR_H) == (230, 781)
    assert (cenas.MONITOR_2_Y, cenas.MONITOR_2_Y + cenas.MONITOR_H) == (945, 1496)
    assert cenas._tamanhos_comparacao(['CANADÁ', 'BRASIL'],
                                      ['5% FEDERAL', '27,91%']) == (96, 60)
    tam_label, tam_selo = cenas._tamanhos_comparacao(
        ['UM RÓTULO MUITO COMPRIDO MESMO', 'OUTRO IGUALMENTE LONGO'],
        ['SELO GRANDE', '99,99%'])
    assert tam_label < 96 and tam_selo < 60
    cena = Cena(ate=1.0, tipo='comparacao', midias=['a.jpg', 'b.jpg'],
                rotulos=['CANADÁ', 'BRASIL'], selos=['5% FEDERAL', '27,91%'])
    labels, seals = cenas._assets_comparacao(cena)
    for indice in (0, 1):
        midia = np.full((cenas.MONITOR_H, cenas.MONITOR_W, 3), 80, dtype=np.uint8)
        limpo = np.zeros((cenas.H, cenas.W, 3), dtype=np.uint8)
        pintado = np.zeros((cenas.H, cenas.W, 3), dtype=np.uint8)
        cenas._Compositor._desenhar_monitor(None, limpo, cenas.MONITOR_1_Y, midia,
                                            labels[indice], None)
        cenas._Compositor._desenhar_monitor(None, pintado, cenas.MONITOR_1_Y, midia,
                                            labels[indice], seals[indice])
        ys, xs = np.where(np.any(pintado != limpo, axis=2))
        assert len(xs) and len(ys)
        assert ys.min() >= cenas.MONITOR_1_Y + cenas.SCREEN_MARGIN
        assert xs.min() >= cenas.MONITOR_X + cenas.SCREEN_MARGIN
        assert xs.max() <= cenas.MONITOR_X + cenas.MONITOR_W - cenas.SCREEN_MARGIN
        # o selo tem canto arredondado (raio 12): o primeiro pixel da caixa é transparente
        assert seals[indice][1][0, 0] == 0.0
    # o selo fica no canto superior direito da tela
    if cenas.tem_fontes_windows():  # medidas exatas da Bahnschrift
        assert seals[0][0].shape[0] == 90 and seals[0][0].shape[1] == 407
        assert seals[1][0].shape[0] == 90 and seals[1][0].shape[1] == 227


def test_posicao_da_figurinha_t():
    posicoes = cenas._posicoes_legenda('T')
    assert posicoes['dividida'] == 960 and posicoes['rosto'] == 1560
    assert posicoes['tela'] == 1365
    limite_460 = 460 * 1.12
    assert cenas.centro_figurinha('dividida', limite_460, posicoes, 86, 7) == \
        pytest.approx(1310.0, abs=1.0)
    # imagem paisagem no rosto fica centrada em 1250
    assert cenas.centro_figurinha('rosto', 258 * 1.12, posicoes, 86, 7) == 1250.0
    # imagem retrato sobe o mínimo para não cobrir a legenda
    y = cenas.centro_figurinha('rosto', limite_460, posicoes, 86, 7)
    topo_legenda = 1560 - (0.5 * 86 + 7 + 2)
    assert y + limite_460 / 2 <= topo_legenda - 12 + 1e-6
    # na tela (legenda em 1365) nunca cobre a legenda
    y_tela = cenas.centro_figurinha('tela', limite_460, posicoes, 86, 7)
    topo_tela = 1365 - (0.5 * 86 + 7 + 2)
    assert y_tela + limite_460 / 2 <= topo_tela - 12 + 1e-6


def test_asset_figurinha_lado_maior_460(tmp_path):
    rgb = tmp_path / 'foto.jpg'
    Image.new('RGB', (800, 600), (200, 50, 30)).save(rgb)
    bgr, alpha = cenas._asset_figurinha(rgb)
    assert max(bgr.shape[:2]) == cenas.FIGURINHA_LADO == 460
    assert bgr.shape[1] == 460 and alpha.shape == bgr.shape[:2]
    assert alpha[0, 0] == 0.0 and alpha[alpha.shape[0] // 2, alpha.shape[1] // 2] == 1.0

    png = tmp_path / 'fig.png'
    fig = Image.new('RGBA', (300, 600), (0, 0, 0, 0))
    ImageDraw.Draw(fig).ellipse((50, 100, 250, 500), fill=(20, 180, 240, 255))
    fig.save(png)
    bgr, alpha = cenas._asset_figurinha(png)
    assert max(bgr.shape[:2]) == 460
    assert alpha.min() == 0.0 and alpha.max() == 1.0


def test_sidechain_abaixa_na_fala_e_solta_em_pausas():
    fs = cenas.FS
    rng = np.random.default_rng(7)
    fala = (rng.standard_normal(int(0.5 * fs)) * 0.1).astype(np.float32)
    curta = (rng.standard_normal(int(0.15 * fs)) * 0.1).astype(np.float32)
    pausa = np.zeros(int(0.6 * fs), dtype=np.float32)
    silencio = np.zeros(int(0.15 * fs), dtype=np.float32)
    sinal = np.concatenate([silencio, fala, curta, pausa, fala, silencio])
    env = cenas._envelope_sidechain(sinal)
    assert env.max() == pytest.approx(1.0, abs=0.02)
    assert env[int(0.35 * fs)] > 0.95  # no meio da fala
    # o release de 280 ms não fecha a música no vão curto entre palavras
    assert env[int((0.15 + 0.5 + 0.15 + 0.1) * fs)] > 0.35
    # em pausa longa a música volta (perto de 0)
    assert env[int((0.15 + 0.5 + 0.15 + 0.55) * fs)] < 0.05
    ganho = cenas._ganho_sidechain(sinal)
    assert 20 * np.log10(float(ganho.min())) == pytest.approx(-5.0, abs=0.1)
    assert ganho.max() == pytest.approx(1.0, abs=0.01)


def test_filtro_musica_passa_alta_e_sino():
    fs = cenas.FS
    t = np.arange(fs * 2, dtype=np.float32) / fs
    grave = np.sin(2 * np.pi * 20 * t).astype(np.float32)
    agudo = np.sin(2 * np.pi * 2000 * t).astype(np.float32)
    estereo = np.stack([grave, agudo], axis=1)
    filtrado = cenas._filtro_musica(estereo)
    assert filtrado.shape == estereo.shape
    def rms(x):
        return float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))

    # passa-alta de 35 Hz derruba bastante o grave de 20 Hz
    assert rms(filtrado[fs // 2:, 0]) < 0.5 * rms(estereo[fs // 2:, 0])
    # sino de -5 dB em 2 kHz reduz o agudo
    queda_db = 20 * math.log10(rms(filtrado[fs:, 1]) / rms(estereo[fs:, 1]))
    assert -7.0 < queda_db < -3.0


def test_master_da_midia_bate_com_recorte_direto():
    h, w = 600, 800
    yy, xx = np.mgrid[0:h, 0:w]
    imagem = np.dstack([(xx % 256).astype(np.uint8), (yy % 256).astype(np.uint8),
                        ((xx + yy) % 256).astype(np.uint8)])
    for out_w, out_h, foco, zoom, zmax in [
        (540, 960, (0.5, 0.45), 1.05, 1.12),
        (540, 495, (0.5, 0.5), 1.04, 1.08),
        (490, 275, (0.3, 0.7), 1.0, 1.0),
    ]:
        direto = cenas.recortar_midia(imagem, out_w, out_h, zoom=zoom, foco=foco)
        master = cenas.preparar_master(imagem, out_w, out_h, foco, zmax)
        pelo_master = cenas.recortar_master(master, zoom=zoom, foco=foco)
        assert pelo_master.shape == (out_h, out_w, 3)
        assert np.abs(direto.astype(np.float32) - pelo_master.astype(np.float32)).mean() < 2.0


def test_build_filter_do_molde_q_nao_mudou():
    from video_editor.reels.templates import build_filter

    filtro = build_filter('Q', [(0, 3)], r'C:\tmp\crop.cmd', 3.0, 1920, 1080,
                          r'C:\tmp\reel.ass')
    assert len(filtro) == 336
    assert hashlib.sha256(filtro.encode('utf-8')).hexdigest() == \
        '36e786c64b1f3a9444b4b301213f4779d6f75fbe2c3973ed8947217c5e846b83'


# --------------------------------------------------------------------------- render sintético


@pytest.fixture(scope='module')
def midias_sinteticas(tmp_path_factory):
    from video_editor import media

    try:
        ffmpeg = media.binary('ffmpeg')
    except FileNotFoundError:
        pytest.skip('ffmpeg não está no PATH')
    base = tmp_path_factory.mktemp('cenas-sinteticas')
    camera = base / 'camera.mp4'
    subprocess.run([
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-f', 'lavfi', '-i', 'testsrc2=size=1920x1080:rate=30',
        '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
        '-t', '3', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-shortest', str(camera),
    ], check=True)
    a = base / 'a.jpg'
    b = base / 'b.jpg'
    Image.new('RGB', (800, 600), (20, 120, 200)).save(a)
    im = Image.new('RGB', (600, 800), (200, 80, 30))
    ImageDraw.Draw(im).ellipse((100, 100, 500, 700), fill=(250, 240, 200))
    im.save(b)
    fig = base / 'fig.png'
    sticker = Image.new('RGBA', (300, 360), (0, 0, 0, 0))
    ImageDraw.Draw(sticker).ellipse((20, 20, 280, 340), fill=(40, 220, 90, 255))
    sticker.save(fig)
    musica = base / 'musica.wav'
    with wave.open(str(musica), 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        t = np.arange(96000, dtype=np.float32) / 48000.0
        tom = (np.sin(2 * np.pi * 220 * t) * 0.2 * 32767).astype('<i2')
        w.writeframes(np.repeat(tom, 2))
    job = base / 'jobs' / 'job1'
    job.mkdir(parents=True)
    (job / 'edit.json').write_text(json.dumps({'cuts': []}), encoding='utf-8')
    (job / 'transcript.json').write_text(json.dumps({'segments': [{'words': [
        {'text': 'teste', 'start': 0.55, 'end': 0.85},
        {'text': 'de cena', 'start': 0.95, 'end': 1.55},
        {'text': 'final', 'start': 1.7, 'end': 1.95},
    ]}]}), encoding='utf-8')
    return dict(base=base, camera=camera, a=a, b=b, fig=fig, musica=musica,
                jobs=base / 'jobs')


def _spec_sintetica(midias, molde):
    a, b = str(midias['a']), str(midias['b'])
    if molde == 'R':
        cenas_spec = [
            {'ate': 0.4, 'tipo': 'dividida', 'midia': a},
            {'ate': 1.0, 'tipo': 'tela', 'midia': b, 'zoom': [1.0, 1.06]},
            {'ate': 99, 'tipo': 'dividida', 'midia': a},
        ]
        figurinhas = []
    elif molde == 'S':
        cenas_spec = [
            {'ate': 0.2, 'tipo': 'rosto'},
            {'ate': 0.8, 'tipo': 'comparacao', 'midias': [a, b],
             'rotulos': ['A', 'B'], 'selos': ['1%', '2%']},
            {'ate': 1.1, 'tipo': 'dividida', 'midia': a},
            {'ate': 99, 'tipo': 'tela', 'midia': b, 'zoom': [1.0, 1.05],
             'foco': [0.5, 0.45]},
        ]
        figurinhas = []
    else:
        cenas_spec = [
            {'ate': 0.35, 'tipo': 'dividida', 'midia': str(midias['camera'])},
            {'ate': 0.7, 'tipo': 'rosto'},
            {'ate': 1.1, 'tipo': 'dividida', 'midia': a},
            {'ate': 99, 'tipo': 'tela', 'midia': b, 'zoom': [1.0, 1.05]},
        ]
        figurinhas = [
            {'de': 0.4, 'ate': 0.6, 'midia': str(midias['fig'])},
            {'de': 0.75, 'ate': 0.95, 'midia': str(midias['fig'])},
        ]
    dados = _spec_base(id=f'X{molde}', molde=molde, cenas=cenas_spec,
                       musica=str(midias['musica']), musica_inicio=0.0,
                       janelas=[[0.5, 2.0]])
    dados['jobs'] = str(midias['jobs'])
    dados['gravacoes']['cam']['camera'] = str(midias['camera'])
    dados['assinatura'] = '@teste'
    if figurinhas:
        dados['reels'][0]['figurinhas'] = figurinhas
    return dados


# --------------------------------------------------------------------------- vídeo (trecho/corte/foco) e presença

def test_spec_aceita_inicio_inicios_e_corte(tmp_path):
    spec = _carregar(tmp_path, molde='T', cenas=[
        {'ate': 1.0, 'tipo': 'dividida', 'midia': 'clipe.mp4', 'inicio': 1.5},
        {'ate': 2.0, 'tipo': 'tela', 'midia': 'a.jpg', 'corte': [0.1, 0.05, 0.9, 0.95]},
        {'ate': 99, 'tipo': 'comparacao', 'midias': ['v1.mp4', 'v2.mp4'],
         'rotulos': ['A', 'B'], 'inicios': [0.5, None],
         'cortes': [[0, 0.1, 1, 0.9], None]},
    ])
    reel = spec.reels[0]
    assert reel.cenas[0].inicio == 1.5
    assert reel.cenas[1].corte == (0.1, 0.05, 0.9, 0.95)
    assert reel.cenas[2].inicios == [0.5, None]
    assert reel.musica_inicio == 'auto'
    spec2 = _carregar(tmp_path, molde='R', cenas=[{'ate': 99, 'tipo': 'rosto'}],
                      musica_inicio=2.5)
    assert spec2.reels[0].musica_inicio == 2.5
    spec3 = _carregar(tmp_path, molde='R', cenas=[{'ate': 99, 'tipo': 'rosto'}],
                      musica_inicio='auto')
    assert spec3.reels[0].musica_inicio == 'auto'


@pytest.mark.parametrize('dados', [
    {'cenas': [{'ate': 1, 'tipo': 'tela', 'midia': 'a.mp4', 'inicio': -1}]},
    {'cenas': [{'ate': 1, 'tipo': 'tela', 'midia': 'a.mp4',
                'corte': [0.6, 0, 0.5, 1]}]},
    {'cenas': [{'ate': 1, 'tipo': 'tela', 'midia': 'a.mp4',
                'corte': [0, 0, 1]}]},
    {'cenas': [{'ate': 1, 'tipo': 'comparacao', 'midias': ['a.jpg', 'b.jpg'],
                'rotulos': ['A', 'B'], 'inicios': [0.5]}]},
    {'cenas': [{'ate': 1, 'tipo': 'dividida', 'midia': 'a.mp4',
                'inicios': [0.5, 1]}]},
    {'cenas': [{'ate': 99, 'tipo': 'rosto'}], 'musica_inicio': -0.1},
    {'cenas': [{'ate': 99, 'tipo': 'rosto'}], 'musica_inicio': 'talvez'},
])
def test_spec_rejeita_inicio_corte_e_musica_inicio_invalidos(tmp_path, dados):
    with pytest.raises(SpecError):
        _carregar(tmp_path, molde='T', **dados)


def _fazer_video_cinza(caminho, fps, quadros, w=160, h=90):
    from video_editor import media
    ffmpeg = media.binary('ffmpeg')
    passo = max(1, min(4, 230 // max(1, quadros - 1)))
    proc = subprocess.Popen([
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{w}x{h}', '-r', str(fps),
        '-i', '-', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '10',
        '-pix_fmt', 'yuv420p', str(caminho),
    ], stdin=subprocess.PIPE)
    for i in range(quadros):
        frame = np.full((h, w, 3), 8 + i * passo, dtype=np.uint8)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    assert proc.wait() == 0
    return passo


def _indice_do_quadro(frame, passo):
    # o encode H.264 yuv420p em faixa limitada desloca o cinza uniforme em ~2,75
    return int(round((float(frame.mean()) + 2.75 - 8.0) / float(passo)))


@pytest.mark.parametrize('fps,quadros', [(24, 48), (25, 50), (60, 120)])
def test_video_trecho_inicio_velocidade_normal_e_volta_ao_inicio(tmp_path, fps, quadros):
    from video_editor import media
    try:
        media.binary('ffmpeg')
    except FileNotFoundError:
        pytest.skip('ffmpeg não está no PATH')
    caminho = tmp_path / f'contador-{fps}.mp4'
    passo = _fazer_video_cinza(caminho, fps, quadros)
    midia = cenas._Midia(caminho, 'T', dict(inicio=0.5, ancora=None))
    try:
        midia.configurar_video(160, 90, (0.5, 0.5), 1.0, None)
        inicio_quadro = int(math.floor(0.5 * fps + 1e-6))
        for k in range(10):
            t = k / 30.0
            frame = midia.quadro_master(t, None)
            esperado = inicio_quadro + int(math.floor(t * fps + 1e-6))
            assert midia._frame_idx == esperado
            assert _indice_do_quadro(frame, passo) == pytest.approx(esperado, abs=1)
        # acabou o clipe (2 s): volta ao `inicio` (0,5 s), não ao começo do arquivo
        clipe_quadros = quadros - inicio_quadro
        t_depois = clipe_quadros / float(fps) + 2.0 / 30.0
        frame = midia.quadro_master(t_depois, None)
        esperado = inicio_quadro + int(math.floor((2.0 / 30.0) * fps + 1e-6))
        assert midia._frame_idx == esperado
        assert _indice_do_quadro(frame, passo) == pytest.approx(esperado, abs=1)
        assert midia._frame_idx != int(math.floor((2.0 / 30.0) * fps + 1e-6))
    finally:
        midia.fechar()


def test_video_mesmo_arquivo_sem_inicio_continua_no_tempo_do_reel(tmp_path):
    from video_editor import media
    try:
        media.binary('ffmpeg')
    except FileNotFoundError:
        pytest.skip('ffmpeg não está no PATH')
    caminho = tmp_path / 'jogo.mp4'
    passo = _fazer_video_cinza(caminho, 30, 90)
    spec = _carregar(tmp_path, id='C1', molde='T', cenas=[
        {'ate': 0.5, 'tipo': 'dividida', 'midia': str(caminho)},
        {'ate': 0.8, 'tipo': 'rosto'},
        {'ate': 1.6, 'tipo': 'dividida', 'midia': str(caminho)},
    ])
    reel = spec.reels[0]
    faixas = cenas.faixas_cenas(reel.cenas, 1.6)
    comp = cenas._Compositor.__new__(cenas._Compositor)
    comp.reel = reel
    comp.faixas = faixas
    comp.midias_cenas = {0: {'midia': caminho}, 2: {'midia': caminho}}
    cfg = comp._montar_tempos_video()
    assert cfg[(0, 'midia')]['inicio'] is None
    assert cfg[(2, 'midia')]['inicio'] is None
    assert cfg[(2, 'midia')]['ancora'] == 0.0
    m0 = cenas._Midia(caminho, 'C1', cfg[(0, 'midia')])
    m2 = cenas._Midia(caminho, 'C1', cfg[(2, 'midia')])
    try:
        m0.configurar_video(160, 90, (0.5, 0.5), 1.0, None)
        m2.configurar_video(160, 90, (0.5, 0.5), 1.0, None)
        f0 = m0.quadro_master(0.3, 0.3)
        assert m0._frame_idx == 9
        assert _indice_do_quadro(f0, passo) == pytest.approx(9, abs=1)
        # na segunda cena (t=1,1, local 0,3) o jogo seguiu rodando: quadro 33, não 9
        f2 = m2.quadro_master(0.3, 1.1)
        assert m2._frame_idx == 33
        assert _indice_do_quadro(f2, passo) == pytest.approx(33, abs=1)
    finally:
        m0.fechar()
        m2.fechar()
    # com `inicio` explícito em cada cena, cada uma recomeça do zero/início pedido
    spec2 = _carregar(tmp_path, id='C2', molde='T', cenas=[
        {'ate': 0.5, 'tipo': 'dividida', 'midia': str(caminho), 'inicio': 0},
        {'ate': 0.8, 'tipo': 'rosto'},
        {'ate': 1.6, 'tipo': 'dividida', 'midia': str(caminho), 'inicio': 0},
    ])
    reel2 = spec2.reels[0]
    comp2 = cenas._Compositor.__new__(cenas._Compositor)
    comp2.reel = reel2
    comp2.faixas = cenas.faixas_cenas(reel2.cenas, 1.6)
    comp2.midias_cenas = {0: {'midia': caminho}, 2: {'midia': caminho}}
    cfg2 = comp2._montar_tempos_video()
    assert cfg2[(0, 'midia')]['inicio'] == 0.0
    assert cfg2[(2, 'midia')]['inicio'] == 0.0


def test_corte_letterbox_e_foco_em_imagem_e_video(tmp_path):
    from video_editor import media
    # imagem 400x300 com barras pretas de 75 px em cima/baixo
    imagem = np.zeros((300, 400, 3), dtype=np.uint8)
    imagem[75:225] = 180
    recorte = cenas.aplicar_corte(imagem, (0.0, 0.25, 1.0, 0.75))
    assert recorte.shape == (150, 400, 3)
    assert recorte.mean() == pytest.approx(180.0, abs=1.0)
    assert cenas.aplicar_corte(imagem, None) is imagem

    # vídeo com barras pretas: `corte` é aplicado antes do enquadramento
    try:
        media.binary('ffmpeg')
    except FileNotFoundError:
        pytest.skip('ffmpeg não está no PATH')
    caminho = tmp_path / 'barras.mp4'
    ffmpeg = media.binary('ffmpeg')
    w, h, fps, quadros = 160, 120, 30, 30
    proc = subprocess.Popen([
        ffmpeg, '-nostdin', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24',
        '-s', f'{w}x{h}', '-r', str(fps), '-i', '-', '-c:v', 'libx264',
        '-preset', 'ultrafast', '-crf', '10', '-pix_fmt', 'yuv420p', str(caminho),
    ], stdin=subprocess.PIPE)
    for i in range(quadros):
        frame = np.zeros((h, w, 3), dtype=np.uint8)
        frame[30:90, :] = 160
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    assert proc.wait() == 0
    sem = cenas._Midia(caminho, 'T', dict(inicio=0.0, ancora=None))
    com = cenas._Midia(caminho, 'T', dict(inicio=0.0, ancora=None))
    try:
        sem.configurar_video(120, 120, (0.5, 0.5), 1.0, None)
        com.configurar_video(120, 120, (0.5, 0.5), 1.0, (0.0, 0.25, 1.0, 0.75))
        fsem = sem.quadro_master(0.0, 0.0)
        fcom = com.quadro_master(0.0, 0.0)
        assert fsem.mean() < 100  # barras pretas ocupam parte do quadro
        assert fcom.mean() > 140  # recorte tirou as barras antes de enquadrar
    finally:
        sem.fechar()
        com.fechar()


def test_queda_extra_de_presenca_so_na_musica_durante_a_fala():
    fs = cenas.FS
    t = np.arange(fs * 2, dtype=np.float32) / fs
    tom_2k = np.sin(2 * np.pi * 2000 * t).astype(np.float32) * 0.2
    tom_80 = np.sin(2 * np.pi * 80 * t).astype(np.float32) * 0.2
    musica = np.stack([tom_2k, tom_80], axis=1)
    env = np.zeros(fs * 2, dtype=np.float32)
    env[fs // 2:fs] = 1.0  # fala só entre 0,5 s e 1,0 s
    saida = cenas._aplicar_queda_presenca(musica, env, queda_db=3.0)
    def rms(x):
        return float(np.sqrt(np.mean(np.asarray(x, dtype=np.float64) ** 2)))

    # em 2 kHz, durante a fala, cai ~3 dB
    antes = rms(musica[fs // 2 + 2000:fs - 2000, 0])
    durante = rms(saida[fs // 2 + 2000:fs - 2000, 0])
    assert 20 * math.log10(durante / antes) == pytest.approx(-3.0, abs=0.25)
    # na pausa (sem fala) não muda nada
    assert np.allclose(saida[fs + 2000:fs * 2 - 2000], musica[fs + 2000:fs * 2 - 2000],
                       atol=1e-5)
    # grave (80 Hz) fora da banda 1–4 kHz não recebe a queda extra
    assert rms(saida[fs // 2 + 2000:fs - 2000, 1]) == pytest.approx(
        rms(musica[fs // 2 + 2000:fs - 2000, 1]), rel=0.02)


# --------------------------------------------------------------------------- RT5: gancho, piada, pausas, créditos


def test_spec_aceita_gancho_visual_e_piada(tmp_path):
    spec = _carregar(
        tmp_path, id='G1', molde='S',
        gancho={'midia': 'hook.mp4', 'inicio': 1.5, 'texto': 'TEU SALÁRIO EM 2026',
                'ate': 1.2, 'foco': [0.4, 0.3]},
        piada=2.1,
        cenas=[{'ate': 99, 'tipo': 'rosto'}],
    )
    reel = spec.reels[0]
    assert reel.gancho.midia == 'hook.mp4'
    assert reel.gancho.inicio == 1.5
    assert reel.gancho.texto == 'TEU SALÁRIO EM 2026'
    assert reel.gancho.ate == 1.2
    assert reel.gancho.foco == (0.4, 0.3)
    assert reel.piada == 2.1

    # sem gancho em R/S/T é permitido (campo opcional)
    spec2 = _carregar(tmp_path, id='G2', molde='T', gancho=None, piada=None,
                      cenas=[{'ate': 99, 'tipo': 'rosto'}])
    assert spec2.reels[0].gancho is None and spec2.reels[0].piada is None


@pytest.mark.parametrize('dados', [
    {'gancho': {'midia': 'h.jpg', 'texto': 'OI', 'ate': 0.5}},
    {'gancho': {'midia': 'h.jpg', 'texto': 'OI', 'ate': 2.1}},
    {'gancho': {'midia': '', 'texto': 'OI', 'ate': 1.0}},
    {'gancho': {'midia': 'h.jpg', 'texto': '   ', 'ate': 1.0}},
    {'gancho': {'midia': 'h.jpg', 'texto': 'OI', 'ate': 1.0, 'foco': [1.2, 0.5]}},
    {'gancho': {'midia': 'h.jpg', 'texto': 'OI', 'ate': 1.0, 'inicio': -1}},
    {'gancho': {'midia': 'h.jpg', 'texto': 'OI', 'ate': 1.0, 'sobra': 1}},
    {'piada': -0.1},
    {'piada': float('nan')},
])
def test_spec_rejeita_gancho_visual_e_piada_invalidos(tmp_path, dados):
    with pytest.raises(SpecError):
        _carregar(tmp_path, molde='T', cenas=[{'ate': 99, 'tipo': 'rosto'}], **dados)


def test_gancho_visual_so_vale_para_moldes_r_s_t(tmp_path):
    with pytest.raises(SpecError, match='gancho'):
        _carregar(tmp_path, molde='A',
                  gancho={'midia': 'h.jpg', 'texto': 'OI', 'ate': 1.0})


def test_escala_do_pop_do_gancho_e_texto_amarelo_em_ate_duas_linhas():
    assert cenas.escala_gancho(0) == pytest.approx(0.6)
    valores = [cenas.escala_gancho(q) for q in range(6)]
    assert max(valores) == pytest.approx(1.05, abs=1e-6)
    assert valores[-1] == pytest.approx(1.0)
    assert cenas.escala_gancho(99) == pytest.approx(1.0)

    asset_min = cenas._asset_texto_gancho('teu salário em 2026', 'T')
    asset_mai = cenas._asset_texto_gancho('TEU SALÁRIO EM 2026', 'T')
    bgr, alpha = asset_mai
    assert bgr.shape[:2] == asset_min[0].shape[:2]
    assert np.allclose(bgr, asset_min[0]) and np.allclose(alpha, asset_min[1])
    assert bgr.shape[1] <= int(cenas.W * 0.90)
    assert bgr.shape[0] <= int(cenas.H * 0.90)
    pintados = alpha > 0.5
    assert pintados.any()
    # amarelo #FFE600 (BGR 0,230,255) e contorno preto
    assert np.any((bgr[:, :, 2] > 200) & (bgr[:, :, 1] > 180) & (bgr[:, :, 0] < 60)
                  & pintados)
    assert np.any((bgr.max(axis=2) < 25) & pintados)
    # texto curto numa linha e texto longo quebrado em duas
    bgr_curto, _ = cenas._asset_texto_gancho('PARE', 'S')
    assert bgr_curto.shape[0] < bgr.shape[0]


def test_legenda_fica_escondida_durante_o_gancho():
    palavras = [
        {'t': 'antes', 's': 0.1, 'e': 0.5},
        {'t': 'atravessa', 's': 0.8, 'e': 1.3},
        {'t': 'depois', 's': 1.4, 'e': 1.8},
    ]
    saida = cenas._palavras_apos_gancho(palavras, 1.0)
    assert [p['t'] for p in saida] == ['atravessa', 'depois']
    assert saida[0]['s'] == 1.0 and saida[0]['e'] == 1.3
    assert cenas._palavras_apos_gancho(palavras, 0) == palavras


def test_nivel_relativo_estavel_em_tres_densidades_e_pausa_sobe_3_a_5_db():
    fs = cenas.FS
    dur = 6.0
    n = int(dur * fs)
    t = np.arange(n, dtype=np.float32) / fs
    rng = np.random.default_rng(42)
    voz_mono = np.zeros(n, dtype=np.float32)
    for a, b in [(0.3, 1.5), (2.2, 3.6), (4.4, 5.7)]:
        i, j = int(a * fs), int(b * fs)
        tt = t[i:j]
        voz_mono[i:j] = (0.22 * (np.sin(2 * np.pi * 190 * tt)
                                 + 0.4 * np.sin(2 * np.pi * 380 * tt))
                         + 0.015 * rng.standard_normal(j - i)).astype(np.float32)
    voz = np.stack([voz_mono, voz_mono], axis=1)
    from scipy import signal as _signal
    musicas = {
        'esparsa': (0.16 * np.sin(2 * np.pi * 110 * t)
                    + 0.08 * np.sin(2 * np.pi * 220 * t)).astype(np.float32),
        'media': sum(amp * np.sin(2 * np.pi * (150 * k) * t + 0.3 * k)
                     for k, amp in [(1, .08), (2, .06), (3, .05), (5, .04), (8, .03)]
                     ).astype(np.float32) * (0.7 + 0.3 * np.sin(2 * np.pi * 2 * t)),
    }
    ruido = rng.standard_normal(n).astype(np.float32) * 0.07
    b, a = _signal.butter(2, 0.25, btype='lowpass')
    ruido = _signal.lfilter(b, a, ruido).astype(np.float32)
    musicas['densa'] = (0.06 * np.sign(np.sin(2 * np.pi * 100 * t))
                        * np.abs(np.sin(2 * np.pi * 3 * t)) + ruido * 0.8
                        ).astype(np.float32)

    for nome, mono in musicas.items():
        musica = np.stack([mono, mono], axis=1)
        processada = np.asarray(cenas._filtro_musica(musica), dtype=np.float32)
        env = cenas._envelope_sidechain(voz)
        ganho_sc = (10.0 ** (-5.0 * env / 20.0)).astype(np.float32)
        processada = (processada * ganho_sc[:, None]).astype(np.float32)
        processada = cenas._aplicar_queda_presenca(processada, env, queda_db=3.0)
        fade_in = int(round(0.15 * fs))
        fade_out = int(round(0.70 * fs))
        processada[:fade_in] *= np.linspace(0.0, 1.0, fade_in, endpoint=False,
                                            dtype=np.float32)[:, None]
        processada[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, endpoint=False,
                                              dtype=np.float32)[:, None]
        processada, ganho_db, diff = cenas._ajustar_nivel_musica(voz, processada, 10.0)
        assert diff == pytest.approx(10.0, abs=0.7), nome
        medido = cenas._diferenca_fala_db(voz, processada)
        assert medido is not None and medido[2] == pytest.approx(10.0, abs=0.7), nome
        final_musica, info_pausa = cenas._aplicar_pausas(voz, processada)
        assert info_pausa['pausas_s'] > 0
        # mede blocks de 100 ms como o script de auditoria
        niveis_v, bloco = cenas._niveis_por_bloco(voz, bloco_ms=100.0)
        niveis_m, _ = cenas._niveis_por_bloco(final_musica, bloco_ms=100.0)
        ativo = niveis_v > -32.0
        assert ativo.any() and (~ativo).any()
        subida = float(np.mean(niveis_m[~ativo]) - np.mean(niveis_m[ativo]))
        assert 3.0 <= subida <= 5.0, (nome, subida)
        # nunca durante fala: no meio da fala o ganho extra é 1 (amostra intacta)
        meio_fala = int(0.9 * fs)
        assert np.allclose(final_musica[meio_fala], processada[meio_fala], atol=1e-6)


def test_envelope_de_pausa_ataque_150ms_soltura_250ms_e_zero_na_fala():
    fs = cenas.FS
    voz = np.zeros((int(3.0 * fs), 2), dtype=np.float32)
    # fala 0,2-0,8 s; pausa 0,8-2,0 s (>=0,4); fala 2,0-2,8 s
    for a, b in [(0.2, 0.8), (2.0, 2.8)]:
        i, j = int(a * fs), int(b * fs)
        sinal = np.sin(2 * np.pi * 200 * np.arange(j - i) / fs) * 0.2
        voz[i:j] = np.stack([sinal, sinal], axis=1).astype(np.float32)
    pausas = cenas._intervalos_pausa(voz, min_pausa_s=0.4)
    assert len(pausas) == 1
    p0, p1 = pausas[0]
    assert p0 / fs == pytest.approx(0.8, abs=0.02)
    assert p1 / fs == pytest.approx(2.0, abs=0.02)
    env = cenas._envelope_pausas(len(voz), pausas, ataque_ms=150, soltura_ms=250)
    assert env[p0] == pytest.approx(0.0, abs=0.01)
    assert env[min(p0 + int(0.15 * fs), p1 - 1)] == pytest.approx(1.0, abs=0.02)
    assert env[p1 - 1] == pytest.approx(0.0, abs=0.01)
    assert env[p0 + int(0.25 * fs)] > 0.9
    # fala intocada
    assert np.all(env[:p0] == 0.0)
    assert np.all(env[p1:] == 0.0)


def test_curva_da_piada_cai_14_db_e_volta_3_db_por_1_5s():
    p = 3.0
    dur = 0.5
    tempos = np.arange(0.0, 8.0, 0.001)
    curva = cenas._ganho_piada_db(tempos, p, dur)
    def em(t):
        return float(curva[int(round(t * 1000))])
    assert em(2.0) == pytest.approx(0.0)
    assert em(2.49) == pytest.approx(0.0)
    assert em(2.50 - 1e-4) <= 0.0
    assert em(2.5 + 0.12 + 0.01) == pytest.approx(-14.0, abs=0.1)
    assert em(3.2) == pytest.approx(-14.0, abs=0.01)
    assert em(3.5 + 0.12 + 0.05) == pytest.approx(3.0, abs=0.05)
    assert em(3.62 + 1.0) == pytest.approx(3.0, abs=0.05)
    inicio_descida = 3.5 + 0.12 + 1.5
    assert em(inicio_descida + 0.4) == pytest.approx(1.5, abs=0.1)
    assert em(inicio_descida + 0.81) == pytest.approx(0.0, abs=0.05)
    assert float(curva.min()) == pytest.approx(-14.0, abs=0.05)
    assert float(curva.max()) == pytest.approx(3.0, abs=0.05)
    # sem piada não muda nada
    assert np.all(cenas._ganho_piada_db(tempos, None, dur) == 0.0)
    # duração da palavra-chave (ou 0,6 s quando não sabe)
    palavras = [{'t': 'boom', 's': 3.0, 'e': 3.7}]
    assert cenas._duracao_palavra_chave(3.2, palavras) == pytest.approx(0.7)
    assert cenas._duracao_palavra_chave(3.2, []) == pytest.approx(0.6)


def test_creditos_uma_linha_por_midia_com_fonte_dedup(tmp_path):
    a = tmp_path / 'a.jpg'
    a.write_bytes(b'x')
    (tmp_path / 'a.fonte.txt').write_text(
        'título: Toronto\nautor: Ana\nlicença: CC BY-SA 4.0\n'
        'página: https://commons.example/a\nlicença_url: https://x\n',
        encoding='utf-8')
    b = tmp_path / 'b.png'
    b.write_bytes(b'x')
    (tmp_path / 'b.fonte.txt').write_text('Fonte B https://exemplo/b\n', encoding='utf-8')
    sem = tmp_path / 'c.jpg'
    sem.write_bytes(b'x')
    destino = cenas._escrever_creditos(tmp_path, 'R01', [a, b, a, sem])
    assert destino is not None and destino.name == 'R01-creditos.txt'
    linhas = destino.read_text(encoding='utf-8').splitlines()
    assert linhas == ['Toronto — Ana, CC BY-SA 4.0', 'Fonte B https://exemplo/b']
    # sem nenhum .fonte.txt não cria arquivo vazio
    assert cenas._escrever_creditos(tmp_path, 'R02', [sem]) is None


@pytest.mark.slow
def test_render_com_gancho_visual_e_creditos(tmp_path, midias_sinteticas, monkeypatch):
    from video_editor import media
    from video_editor.reels.cli import run

    monkeypatch.setenv('REELS_STEMS', '1')
    hook = tmp_path / 'hook.jpg'
    Image.new('RGB', (600, 800), (30, 90, 160)).save(hook)
    (tmp_path / 'hook.fonte.txt').write_text(
        'título: Gancho Toronto\nautor: Ana Silva\nlicença: CC BY 4.0\n'
        'página: https://commons.example/gancho\n'
        'licença_url: https://creativecommons.org/licenses/by/4.0/\n', encoding='utf-8')
    a = str(midias_sinteticas['a'])
    b = str(midias_sinteticas['b'])
    dados = _spec_base(
        id='XG1', molde='T',
        gancho={'midia': str(hook), 'texto': 'TEU SALÁRIO EM 2026', 'ate': 0.6,
                'foco': [0.5, 0.5]},
        piada=0.9,
        cenas=[
            {'ate': 0.35, 'tipo': 'rosto'},
            {'ate': 0.7, 'tipo': 'dividida', 'midia': a},
            {'ate': 99, 'tipo': 'tela', 'midia': b},
        ],
        musica=str(midias_sinteticas['musica']), musica_inicio=0.0,
        janelas=[[0.5, 2.0]],
    )
    dados['jobs'] = str(midias_sinteticas['jobs'])
    dados['gravacoes']['cam']['camera'] = str(midias_sinteticas['camera'])
    path = _write_spec(tmp_path, dados, name='spec-gancho.json')
    saida = tmp_path / 'saida-gancho'
    assert run(path, out=saida) == 0
    final = saida / 'XG1.mp4'
    assert final.is_file()
    info = media.probe(final)
    assert abs(float(info['duration']) - 1.5) < 0.05
    creditos = saida / 'XG1-creditos.txt'
    assert creditos.is_file()
    assert creditos.read_text(encoding='utf-8').splitlines() == [
        'Gancho Toronto — Ana Silva, CC BY 4.0']

    cap = cv2.VideoCapture(str(final))
    try:
        ok0, frame0 = cap.read()
        assert ok0
        # procura o amarelo do texto do gancho perto do centro nos primeiros quadros
        centro = frame0[cenas.H // 2 - 260:cenas.H // 2 + 260,
                        cenas.W // 2 - 500:cenas.W // 2 + 500]
        amarelo = ((centro[:, :, 2] > 200) & (centro[:, :, 1] > 180)
                   & (centro[:, :, 0] < 80))
        assert int(amarelo.sum()) > 500
        cap.set(cv2.CAP_PROP_POS_FRAMES, 35)  # depois do gancho (1,17 s): cena
        ok1, frame1 = cap.read()
        assert ok1 and float(np.abs(frame1.astype(np.float32)
                                    - frame0.astype(np.float32)).mean()) > 10
    finally:
        cap.release()


@pytest.mark.slow
@pytest.mark.parametrize('molde', ['R', 'S', 'T'])
def test_render_curto_sintetico_por_molde(tmp_path, midias_sinteticas, monkeypatch, molde):
    from video_editor import media
    from video_editor.reels.cli import run

    monkeypatch.setenv('REELS_STEMS', '1')
    dados = _spec_sintetica(midias_sinteticas, molde)
    path = _write_spec(tmp_path, dados, name=f'spec-{molde}.json')
    saida = tmp_path / f'saida-{molde}'
    assert run(path, out=saida) == 0
    final = saida / f'X{molde}.mp4'
    assert final.is_file()
    info = media.probe(final)
    assert info['width'] == 1080 and info['height'] == 1920
    assert abs(float(info['fps']) - 30.0) < 0.1
    assert abs(float(info['duration']) - 1.5) < 1.0 / 30.0 + 0.05
    streams = json.loads(subprocess.check_output([
        media.binary('ffprobe'), '-v', '0', '-show_entries',
        'stream=codec_type,width,height,nb_frames,duration', '-of', 'json', str(final),
    ], text=True))['streams']
    video = next(s for s in streams if s['codec_type'] == 'video')
    audio = next(s for s in streams if s['codec_type'] == 'audio')
    assert video['width'] == 1080 and video['height'] == 1920
    assert int(video['nb_frames']) == 45
    assert abs(float(video['duration']) - float(audio['duration'])) <= 1.0 / 30.0 + 0.03
    for sufixo in ('voz', 'musica'):
        stem = saida / f'X{molde}-{sufixo}.wav'
        assert stem.is_file()
        with wave.open(str(stem), 'rb') as w:
            assert w.getframerate() == 48000 and w.getnchannels() == 2
            assert w.getnframes() == 45 * 1600

# --------------------------------------------------------------------------- RT7: entrada soco


def test_spec_entrada_soco_padrao_e_validacoes(tmp_path):
    def carregar(**kw):
        dados = {'molde': 'S', 'cenas': [{'ate': 99, 'tipo': 'rosto'}]}
        dados.update(kw)
        return _carregar(tmp_path, **dados)

    sem_gancho = carregar(gancho=None)
    assert sem_gancho.reels[0].entrada == 'soco'
    lista = carregar()
    assert lista.reels[0].entrada == 'soco'
    objeto = carregar(gancho={'midia': 'h.jpg', 'texto': 'OI', 'ate': 1.0})
    assert objeto.reels[0].entrada == 'nenhuma'
    objeto_soco = carregar(entrada=' SOCO ',
                           gancho={'midia': 'h.jpg', 'texto': 'OI', 'ate': 1.0})
    assert objeto_soco.reels[0].entrada == 'soco'
    nenhuma = carregar(entrada='nenhuma')
    assert nenhuma.reels[0].entrada == 'nenhuma'
    for molde in ('R', 'S', 'T'):
        spec = carregar(molde=molde, entrada=None)
        assert spec.reels[0].entrada == 'soco'
    with pytest.raises(SpecError, match='entrada'):
        _carregar(tmp_path, molde='A', entrada='soco')
    for valor in ('pulo', '', True, 1):
        with pytest.raises(SpecError, match='entrada'):
            carregar(entrada=valor)


def test_spec_gravacao_aceita_foco_para_o_soco(tmp_path):
    dados = _spec_base(id='F1', molde='T', cenas=[{'ate': 99, 'tipo': 'rosto'}])
    dados['gravacoes']['cam']['foco'] = [0.4, 0.3]
    spec = load_spec(_write_spec(tmp_path, dados, name='spec-foco.json'))
    assert spec.gravacoes['cam'].foco == (0.4, 0.3)
    dados['gravacoes']['cam']['foco'] = [1.2, 0.3]
    with pytest.raises(SpecError, match='foco'):
        load_spec(_write_spec(tmp_path, dados, name='spec-foco-ruim.json'))


def test_curva_soco_e_aplicar_soco():
    assert cenas.parametros_soco(0) == (1.0, 0.0)
    assert cenas.parametros_soco(1) == (1.0, 0.0)
    assert cenas.parametros_soco(2) == (1.0, 0.0)
    assert cenas.parametros_soco(3) == (1.16, 7.0)
    assert cenas.parametros_soco(4) == (1.10, 3.5)
    assert cenas.parametros_soco(5) == (1.04, 1.0)
    assert cenas.parametros_soco(6) == (1.0, 0.0)
    assert cenas.parametros_soco(99) == (1.0, 0.0)

    yy, xx = np.mgrid[0:240, 0:360]
    frame = np.dstack([(xx % 256), (yy % 256), ((xx + yy) % 256)]).astype(np.uint8)
    assert cenas.aplicar_soco(frame, 1.0, 0.0) is frame
    saida = cenas.aplicar_soco(frame, *cenas.parametros_soco(3), centro=(0.5, 0.5))
    assert saida.shape == frame.shape and saida.dtype == np.uint8
    assert not np.array_equal(saida, frame)
    # o zoom de 1,16 puxa para perto do centro: um ponto vizinho ao centro se desloca
    centro = cenas.aplicar_soco(frame, 1.16, 0.0, centro=(0.5, 0.5))
    canto = cenas.aplicar_soco(frame, 1.16, 0.0, centro=(0.1, 0.1))
    assert not np.array_equal(centro, canto)
    # o borrão reduz a energia de alta frequência (diferença para o original)
    suave = cenas.aplicar_soco(frame, 1.0, 7.0, centro=(0.5, 0.5))
    assert float(np.abs(suave.astype(float) - frame.astype(float)).mean()) > 1.0
    assert np.var(np.diff(suave.astype(float), axis=1)) < np.var(
        np.diff(frame.astype(float), axis=1))


def test_legenda_soco_e_recorte_do_ass_inicio(tmp_path):
    asset = cenas._asset_legenda_soco([('TESTE', '#FFE600')], 'seguibli.ttf', None,
                                      86, 7, 100)
    assert asset[0].shape[:2] == asset[1].shape
    assert (asset[1] > 0.5).any()
    ass = build_ass([{'t': 'antes', 's': 0.0, 'e': 0.1},
                     {'t': 'depois', 's': 0.0, 'e': 0.6}],
                    tmp_path / 'soco.ass', y=1500, max_palavras=1)
    cenas._recortar_ass_inicio(ass, 0.2)
    texto = ass.read_text(encoding='utf-8')
    eventos = [linha for linha in texto.splitlines() if linha.startswith('Dialogue:')]
    assert len(eventos) == 1
    partes = eventos[0].split(',', 9)
    assert partes[1] == '0:00:00.20' and partes[2] == '0:00:00.60'


def test_compor_quadro_aplica_soco_depois_da_legenda_e_assinatura():
    from types import SimpleNamespace

    comp = cenas._Compositor.__new__(cenas._Compositor)
    comp.spec = SimpleNamespace(assinatura='@teste', gravacoes={})
    comp.reel = SimpleNamespace(cenas=[Cena(ate=99, tipo='rosto')])
    comp.molde = 'T'
    comp.faixas = [(0.0, 1.0, 0)]
    comp.centros = []
    comp._tempos = []
    comp.enq = cenas.ENQUADRE_PADRAO
    comp.gancho = None
    comp.entrada = 'soco'
    comp.soco_foco = None
    comp.assinatura = cenas._asset_assinatura('@teste')
    comp.figurinhas = []
    comp.ordinal_rosto = {0: 1}
    comp.posicoes_legenda = {'rosto': 1560}
    comp.cortes_quadro = []
    asset = cenas._asset_legenda_soco([('TESTE', '#FFE600')], 'seguibli.ttf', None,
                                      86, 7, 100)
    comp.legendas_soco = [(0.0, 1.0, asset)]
    comp._rosto = lambda indice, cena, cam, t, prog: cam.copy()
    base = np.full((cenas.H, cenas.W, 3), 70, dtype=np.uint8)
    quadro0 = comp.compor_quadro(0, base)
    assert not np.array_equal(quadro0, base)  # legenda e assinatura já entraram
    quadro3 = comp.compor_quadro(3, base)
    esperado = cenas.aplicar_soco(quadro0, 1.16, 7.0, centro=(0.5, 0.5))
    assert np.array_equal(quadro3, esperado)
    comp.entrada = 'nenhuma'
    comp.legendas_soco = []
    sem_soco = comp.compor_quadro(3, base)
    assert np.array_equal(sem_soco, comp.compor_quadro(0, base))


# --------------------------------------------------------------------------- RT8: destaques, etiqueta, prender cortes


def test_spec_aceita_destaques_etiqueta_e_prender_cortes(tmp_path):
    spec = _carregar(
        tmp_path, molde='T', prender_cortes=True,
        cenas=[{'ate': 2.0, 'tipo': 'dividida', 'midia': 'a.jpg', 'etiqueta': 'CANADÁ'},
               {'ate': 99, 'tipo': 'rosto'}],
        destaques=[
            {'de': 0.5, 'ate': 2.0, 'texto': '27,91%', 'sub': 'NO TEU LOMBO',
             'cor': 'vermelho'},
            {'de': 2.5, 'ate': 3.0, 'texto': '5%'},
        ],
    )
    reel = spec.reels[0]
    assert reel.prender_cortes is True
    assert reel.cenas[0].etiqueta == 'CANADÁ'
    assert reel.destaques[0].texto == '27,91%'
    assert reel.destaques[0].sub == 'NO TEU LOMBO'
    assert reel.destaques[0].cor == 'vermelho'
    assert reel.destaques[1].cor == 'amarelo' and reel.destaques[1].sub is None


@pytest.mark.parametrize('dados, trecho', [
    ({'cenas': [{'ate': 2.0, 'tipo': 'rosto', 'etiqueta': 'X'}]}, 'etiqueta'),
    ({'cenas': [{'ate': 2.0, 'tipo': 'comparacao', 'midias': ['a.jpg', 'b.jpg'],
                 'rotulos': ['A', 'B'], 'etiqueta': 'X'}]}, 'rotulos'),
    ({'cenas': [{'ate': 2.0, 'tipo': 'dividida', 'midia': 'a.jpg', 'etiqueta': ' '}]},
     'etiqueta'),
    ({'destaques': [{'de': 0.5, 'ate': 0.5, 'texto': '5%'}]}, 'maior'),
    ({'destaques': [{'de': -1, 'ate': 1, 'texto': '5%'}]}, 'positivo'),
    ({'destaques': [{'de': 0.5, 'ate': 1, 'texto': ' '}]}, 'vazio'),
    ({'destaques': [{'de': 0.5, 'ate': 1, 'texto': '5%', 'cor': 'azul'}]}, 'vermelho'),
    ({'prender_cortes': 'sim'}, 'verdadeiro'),
    ({'molde': 'A', 'cenas': None,
      'destaques': [{'de': 0.5, 'ate': 1, 'texto': '5%'}]}, 'destaques'),
    ({'molde': 'A', 'cenas': None, 'prender_cortes': True}, 'prender_cortes'),
])
def test_spec_rejeita_destaques_etiqueta_e_prender_cortes_invalidos(tmp_path, dados, trecho):
    base = {'molde': 'S', 'cenas': [{'ate': 99, 'tipo': 'rosto'}]}
    base.update(dados)
    with pytest.raises(SpecError) as exc:
        _carregar(tmp_path, **base)
    assert trecho in str(exc.value)


def test_animacao_carimbo_posicao_e_saida():
    assert cenas.escala_carimbo(0) == pytest.approx(1.7)
    assert cenas.escala_carimbo(1) == pytest.approx(1.32)
    assert cenas.escala_carimbo(2) == pytest.approx(0.94)
    assert cenas.escala_carimbo(4) == pytest.approx(1.0)
    assert cenas.escala_carimbo(99) == pytest.approx(1.0)
    for quadro in (3, 4, 5, 6):
        dx, dy = cenas.tremor_carimbo(quadro)
        assert (dx != 0 or dy != 0) and max(abs(dx), abs(dy)) == 6
    assert cenas.tremor_carimbo(0) == (0, 0) and cenas.tremor_carimbo(7) == (0, 0)
    assert cenas.posicao_destaque('T', 'dividida') == (540.0, 1440.0)
    assert cenas.posicao_destaque('T', 'tela') == (540.0, 960.0)
    assert cenas.posicao_destaque('T', 'rosto', {'rosto': 1560}) == (540.0, 1300.0)
    assert cenas.posicao_destaque('R', 'dividida') == (540.0, (845.0 + 1920.0) / 2.0)
    assert cenas.posicao_destaque('R', 'rosto', {'rosto': 690}) == (540.0, 430.0)
    assert cenas.posicao_destaque('S', 'comparacao') == (540.0, 960.0)
    assert cenas.posicao_destaque('S', 'rosto', {'rosto': 1500}) == (540.0, 1240.0)
    estado = cenas.estado_destaque(0.5, 0.5, 1.3)
    assert estado is not None and estado[0] == pytest.approx(1.7)
    assert cenas.estado_destaque(1.3, 0.5, 1.3) is None
    assert cenas.estado_destaque(0.49, 0.5, 1.3) is None
    saida = cenas.estado_destaque(1.3 - 1.0 / 30.0, 0.5, 1.3)
    assert saida is not None and saida[3] == pytest.approx(1.0 / 3.0, abs=0.02)


def test_asset_destaque_rotacionado_cores_e_sub():
    bgr, alpha = cenas._asset_destaque('T', '27,91%', 'NO TEU LOMBO', 'vermelho')
    assert cenas.DESTAQUE_ROTACAO == -5.0
    assert bgr.shape[:2] == alpha.shape
    # rotação de -5 graus deixa os cantos da caixa transparentes
    assert float(alpha[0, 0]) == 0.0 and float(alpha[0, -1]) == 0.0
    assert float(alpha[-1, 0]) == 0.0 and float(alpha[-1, -1]) == 0.0
    assert float(alpha.max()) > 0.9
    vermelho = ((bgr[:, :, 2] > 230) & (bgr[:, :, 1] < 80) & (bgr[:, :, 0] < 80)
                & (alpha > 0.5))
    branco = ((bgr[:, :, 0] > 230) & (bgr[:, :, 1] > 230) & (bgr[:, :, 2] > 230)
              & (alpha > 0.5))
    assert int(vermelho.sum()) > 5000 and int(branco.sum()) > 500
    bgr_v, alpha_v = cenas._asset_destaque('S', '5%', None, 'verde')
    verde = ((bgr_v[:, :, 1] > 220) & (bgr_v[:, :, 2] < 120) & (bgr_v[:, :, 0] < 100)
             & (alpha_v > 0.5))
    assert int(verde.sum()) > 500
    # texto mais longo reduz até caber em 86% da largura (antes da rotação)
    bgr_longo, _ = cenas._asset_destaque('T', 'R$ 123.456.789,00', None, 'branco')
    assert bgr_longo.shape[1] <= cenas.W


def test_asset_etiqueta_pilula_e_posicao():
    bgr, alpha = cenas._asset_etiqueta('T', 'CANADÁ')
    assert bgr.shape[:2] == alpha.shape and bgr.shape[0] >= 60
    assert float(alpha[0, 0]) == 0.0  # canto arredondado
    fundo = (alpha > 0.70) & (alpha < 0.80)
    assert int(fundo.sum()) > 0.4 * alpha.size
    branco = ((bgr[:, :, 0] > 230) & (bgr[:, :, 1] > 230) & (bgr[:, :, 2] > 230)
              & (alpha > 0.9))
    assert int(branco.sum()) > 100
    x0, y0 = cenas.posicao_etiqueta('T', 'dividida', 292, 0.0, inicio=0.0)
    x6, y6 = cenas.posicao_etiqueta('T', 'dividida', 292, 6.0 / 30.0, inicio=0.0)
    assert x0 == -292 and x6 == 36 and y6 == 960 + 36
    assert cenas.posicao_etiqueta('R', 'dividida', 292, 1.0, inicio=0.0)[1] == 845 + 36
    assert cenas.posicao_etiqueta('S', 'tela', 292, 1.0, inicio=0.0)[1] == 36


def test_prender_cortes_move_ate_para_palavra_mais_proxima_e_respeita_0_6():
    cenas_lista = [Cena(ate=1.0, tipo='rosto'), Cena(ate=2.0, tipo='rosto'),
                   Cena(ate=99, tipo='rosto')]
    palavras = [{'t': 'a', 's': 0.8, 'e': 0.9}, {'t': 'b', 's': 2.1, 'e': 2.2},
                {'t': 'c', 's': 2.8, 'e': 2.9}]
    ajustadas = cenas.prender_cortes_cenas(cenas_lista, palavras, duracao=3.5)
    assert [c.ate for c in ajustadas] == [0.8, 2.1, 99.0]
    # fora de ±0,35 s não move
    assert [c.ate for c in cenas.prender_cortes_cenas(
        cenas_lista, [{'t': 'x', 's': 1.5, 'e': 1.6}], duracao=3.5)] == [1.0, 2.0, 99.0]
    # nunca cria cena < 0,6 s
    c2 = [Cena(ate=1.0, tipo='rosto'), Cena(ate=1.6, tipo='rosto'),
          Cena(ate=99, tipo='rosto')]
    p2 = [{'t': 'a', 's': 1.35, 'e': 1.4}, {'t': 'b', 's': 2.0, 'e': 2.1}]
    r = cenas.prender_cortes_cenas(c2, p2, duracao=3.0)
    anteriores = [0.0] + [c.ate for c in r[:-1]]
    assert all(r[i].ate - anteriores[i] >= 0.6 - 1e-9 for i in range(len(r) - 1))
    assert r[-1].ate == 99.0


@pytest.mark.slow
def test_render_sintetico_com_destaque_e_etiqueta(tmp_path, midias_sinteticas):
    from video_editor.reels.cli import run

    a, b = str(midias_sinteticas['a']), str(midias_sinteticas['b'])
    dados = _spec_base(
        id='XD1', molde='T', entrada='nenhuma', musica=False,
        cenas=[
            {'ate': 0.8, 'tipo': 'dividida', 'midia': a, 'etiqueta': 'CANADÁ'},
            {'ate': 99, 'tipo': 'tela', 'midia': b},
        ],
        destaques=[{'de': 0.5, 'ate': 1.1, 'texto': '27,91%',
                    'sub': 'NO TEU LOMBO', 'cor': 'vermelho'}],
        prender_cortes=True,
        janelas=[[0.0, 2.0]],
    )
    dados['jobs'] = str(midias_sinteticas['jobs'])
    dados['gravacoes']['cam']['camera'] = str(midias_sinteticas['camera'])
    path = _write_spec(tmp_path, dados, name='spec-destaque.json')
    saida = tmp_path / 'saida-destaque'
    assert run(path, out=saida) == 0
    final = saida / 'XD1.mp4'
    assert final.is_file()

    def branco(frame):
        return ((frame[:, :, 0] > 230) & (frame[:, :, 1] > 230)
                & (frame[:, :, 2] > 230))

    def vermelho(frame):
        return ((frame[:, :, 2] > 220) & (frame[:, :, 1] < 90)
                & (frame[:, :, 0] < 90))

    cap = cv2.VideoCapture(str(final))
    try:
        def quadro(indice):
            cap.set(cv2.CAP_PROP_POS_FRAMES, indice)
            ok, frame = cap.read()
            assert ok
            return frame

        rotulo = (slice(990, 1150), slice(30, 620))
        f0 = quadro(0)
        assert int(branco(f0)[rotulo].sum()) < 20  # etiqueta ainda fora (desliza em 6)
        f9 = quadro(9)
        assert int(branco(f9)[rotulo].sum()) > 100  # etiqueta no canto da mídia
        assert int(vermelho(f9)[900:1920].sum()) < 50  # destaque ainda não entrou

        f15 = quadro(15)  # t = 0,5 = de do destaque
        regiao = (slice(1100, 1800), slice(100, 980))
        assert int(vermelho(f15)[regiao].sum()) > 5000
        assert int(vermelho(f15)[:900].sum()) < 20  # centro da metade de baixo (T)
        assert int(branco(f15)[rotulo].sum()) > 100  # etiqueta convive

        # prender_cortes: a palavra em 0,95 s prendeu o `ate` 0,8 -> 0,95; no quadro
        # 24 (t=0,80, antes do clarão) a cena ainda é a dividida azul, não a tela laranja
        f24 = quadro(24)
        pixel_azul = f24[1500, 30]
        assert int(pixel_azul[0]) > int(pixel_azul[2]) + 80  # BGR azul (mídia a)

        f34 = quadro(34)  # depois de ate=1,1 s: destaque sumiu
        assert int(vermelho(f34).sum()) < 50
    finally:
        cap.release()
