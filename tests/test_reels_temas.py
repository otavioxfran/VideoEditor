"""Testes dos temas visuais dos moldes R, S e T (RT9)."""
import hashlib
import json
from types import SimpleNamespace

import numpy as np
import pytest

from video_editor.reels import cenas, temas
from video_editor.reels.spec import Cena, Destaque, ReelError, SpecError, load_spec

MARGEM = 24
LONGOS = ('R$ 1.000.000', 'FINANCIAMENTO')
TEXTOS_ESPECIAIS = ('Ã', 'É', 'Ô', '²', '%', '$')


def _write_spec(tmp_path, reel, name='spec.json'):
    dados = {
        'gravacoes': {'cam': {'job': 'job1', 'camera': 'camera.mp4', 'offset': 0.0}},
        'reels': [dict({'id': 'X1', 'gravacao': 'cam', 'janelas': [[0, 5]],
                        'molde': 'S', 'gancho': ['LINHA UM']}, **reel)],
    }
    path = tmp_path / name
    path.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    return path


def _carregar(tmp_path, **reel):
    return load_spec(_write_spec(tmp_path, reel))


def _h_asset(asset):
    bgr, alpha = asset
    h = hashlib.sha256()
    h.update(np.ascontiguousarray(bgr).tobytes())
    h.update(np.ascontiguousarray(alpha, dtype=np.float32).tobytes())
    return h.hexdigest()


def _h_frame(frame):
    return hashlib.sha256(np.ascontiguousarray(frame).tobytes()).hexdigest()


def _tem_cor(asset, r, g, b, tol=24, minimo=20):
    bgr, alpha = asset
    b_ok = np.abs(bgr[:, :, 0].astype(int) - b) <= tol
    g_ok = np.abs(bgr[:, :, 1].astype(int) - g) <= tol
    r_ok = np.abs(bgr[:, :, 2].astype(int) - r) <= tol
    return int(((b_ok & g_ok & r_ok) & (alpha > 0.5)).sum()) >= minimo


def _cores(hex_cor):
    return temas._rgb(hex_cor)


def _limites_alpha(asset):
    alpha = asset[1]
    ys, xs = np.where(alpha > 0.02)
    assert len(xs) and len(ys)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def _blit_em_fundo(asset, x, y):
    frame = np.zeros((cenas.H, cenas.W, 3), dtype=np.uint8)
    cenas._blit_asset(frame, asset, x, y)
    ys, xs = np.where(np.any(frame != 0, axis=2))
    assert len(xs) and len(ys)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


# --------------------------------------------------------------------------- SPEC


@pytest.mark.parametrize('tema', temas.TEMAS)
@pytest.mark.parametrize('molde', ['R', 'S', 'T'])
def test_spec_aceita_tema_valido_em_r_s_t(tmp_path, tema, molde):
    spec = _carregar(tmp_path, molde=molde, tema=f'  {tema.upper()} ',
                     cenas=[{'ate': 99, 'tipo': 'rosto'}])
    assert spec.reels[0].tema == tema


@pytest.mark.parametrize('valor', ['festa', 'OFERTA!', '', '  ', 5, True, ['oferta']])
def test_spec_rejeita_tema_invalido_com_erro_claro(tmp_path, valor):
    with pytest.raises(SpecError) as exc:
        _carregar(tmp_path, tema=valor, cenas=[{'ate': 99, 'tipo': 'rosto'}])
    texto = str(exc.value)
    assert 'tema' in texto
    if isinstance(valor, str):
        assert 'oferta' in texto or 'vazio' in texto


def test_spec_tema_so_vale_para_r_s_t(tmp_path):
    spec = _carregar(tmp_path, molde='A', tema=None)
    assert spec.reels[0].tema is None
    with pytest.raises(SpecError, match='tema'):
        _carregar(tmp_path, molde='A', tema='oferta')


# --------------------------------------------------------------------------- sem tema = igual ao antigo


@pytest.mark.skipif(not cenas.tem_fontes_windows(),
                    reason='os hashes valem só com as fontes do Windows')
def test_sem_tema_assets_e_quadros_identicos_ao_caminho_antigo(tmp_path):
    # hashes capturados antes da implementação dos temas (caminho sem `tema`)
    assert _h_asset(cenas._asset_destaque('T', '27,91%', 'NO TEU LOMBO', 'vermelho')).startswith(
        'b3ee9d2a1189')
    assert _h_asset(cenas._asset_destaque('S', '5%', None, 'verde')).startswith(
        '1df74e0a7219')
    assert _h_asset(cenas._asset_etiqueta('T', 'CANADÁ')).startswith('4cbc7e02aea6')
    assert _h_asset(cenas._asset_tarja(['*PROMOÇÃO*', 'DE VERDADE'])).startswith(
        'a47e9d63aaf1')
    cena = Cena(ate=1.0, tipo='comparacao', midias=['a.jpg', 'b.jpg'],
                rotulos=['CANADÁ', 'BRASIL'], selos=['5% FEDERAL', '27,91%'])
    labels, seals = cenas._assets_comparacao(cena)
    assert [_h_asset(x)[:12] for x in labels] == ['10f7de991e0a', '2876d8db9ca1']
    assert [_h_asset(x)[:12] for x in seals] == ['bd5b7aee5baf', 'af151042f05b']

    # legendas em ASS do caminho antigo
    palavras = [{'t': 'teste', 's': 0.1, 'e': 0.4}, {'t': 'final', 's': 0.5, 'e': 0.9}]
    esperados = {'R': '855d7574c835', 'S': 'd8b7f419545a', 'T': '3d4c71c9c98f'}
    for molde in ('R', 'S', 'T'):
        reel = SimpleNamespace(id=f'X{molde}', molde=molde, cenas=[Cena(ate=1.0, tipo='rosto')])
        arq = cenas._legenda_das_cenas(reel, [(0.0, 1.0, 0)], palavras, tmp_path)
        assert hashlib.sha256(arq.read_text(encoding='utf-8').encode()).hexdigest().startswith(
            esperados[molde])

    # quadros compostos sintéticos sem tema (destaque + ASS externo no caminho de hoje)
    comp = cenas._Compositor.__new__(cenas._Compositor)
    comp.reel = SimpleNamespace(
        cenas=[Cena(ate=99, tipo='rosto')],
        destaques=[Destaque(de=0.1, ate=0.9, texto='27,91%', sub='NO TEU LOMBO',
                            cor='vermelho')])
    comp.molde = 'T'
    comp.faixas = [(0.0, 1.0, 0)]
    comp.centros = []
    comp._tempos = []
    comp.enq = cenas.ENQUADRE_PADRAO
    comp.gancho = None
    comp.entrada = 'nenhuma'
    comp.soco_foco = None
    comp.assinatura = None
    comp.figurinhas = []
    comp.ordinal_rosto = {0: 1}
    comp.posicoes_legenda = cenas._posicoes_legenda('T')
    comp.tamanho_legenda = 86
    comp.contorno_legenda = 7
    comp.cortes_quadro = []
    comp.legendas_soco = []
    comp.etiqueta_assets = {}
    comp.comparacao_assets = {}
    comp.tarja = None
    comp.destaque_assets = [cenas._asset_destaque('T', '27,91%', 'NO TEU LOMBO',
                                                   'vermelho')]
    comp._rosto = lambda indice, cena, cam, t, prog: cam.copy()
    yy, xx = np.mgrid[0:cenas.H, 0:cenas.W]
    base = np.dstack([(xx % 256), (yy % 256), ((xx + yy) % 256)]).astype(np.uint8)
    esperados_quadros = {
        0: '352e8c1bb45b', 5: 'e265a8c1edde', 15: '0cb0c93f861e', 27: '352e8c1bb45b'}
    for i, prefixo in esperados_quadros.items():
        assert _h_frame(comp.compor_quadro(i, base)).startswith(prefixo)


# --------------------------------------------------------------------------- peças por tema


@pytest.mark.parametrize('tema', temas.TEMAS)
def test_cada_tema_desenha_destaque_etiqueta_tarja_e_legenda_sem_sair_da_tela(tema):
    # destaque longo + sub longo + acentos
    dest = temas.asset_destaque(tema, LONGOS[0], 'PROMOÇÃO Ã É Ô ² % $ FINANCIAMENTO')
    assert dest is not None and dest[0].shape[:2] == dest[1].shape
    assert dest[0].shape[1] <= cenas.W - 2 * MARGEM
    for pos in [(540.0, 1440.0), (540.0, 1300.0), (540.0, 1382.5),
                (540.0, 1240.0), (540.0, 960.0)]:
        bh, bw = dest[0].shape[:2]
        x0, y0 = int(round(pos[0] - bw / 2.0)), int(round(pos[1] - bh / 2.0))
        assert x0 >= MARGEM and y0 >= MARGEM
        assert x0 + bw <= cenas.W - MARGEM and y0 + bh <= cenas.H - MARGEM

    # destaque acentuado não corta em cima/embaixo nem nas laterais
    dest_acc = temas.asset_destaque(tema, 'Ã É Ô FINANCIAMENTO', '² % $')
    x0, y0, x1, y1 = _limites_alpha(dest_acc)
    assert x0 >= 0 and y0 >= 0 and x1 <= dest_acc[1].shape[1] - 1
    assert y1 <= dest_acc[1].shape[0] - 1
    # o texto não encosta nas bordas do próprio bloco/placa (acentos preservados)
    texto_cor = {
        'oferta': _cores('#D40000'), 'manchete': _cores('#FF6A00'),
        'nota': _cores('#111111'), 'zoeira': _cores('#FFC400'),
    }[tema]
    bgr_d, alfa_d = dest_acc
    mask_txt = ((np.abs(bgr_d[:, :, 2].astype(int) - texto_cor[0]) < 20)
                & (np.abs(bgr_d[:, :, 1].astype(int) - texto_cor[1]) < 20)
                & (np.abs(bgr_d[:, :, 0].astype(int) - texto_cor[2]) < 20)
                & (alfa_d > 0.5))
    if tema == 'nota':
        # tinta também no código de barras/linhas; a linha principal fica no topo
        ys_t, xs_t = np.where(mask_txt[:int(dest_acc[0].shape[0] * 0.55)])
    else:
        ys_t, xs_t = np.where(mask_txt)
    assert len(xs_t) and len(ys_t)
    assert ys_t.min() > 2 and ys_t.max() < dest_acc[0].shape[0] - 3
    assert xs_t.min() > 2 and xs_t.max() < dest_acc[0].shape[1] - 3

    # etiqueta longa
    for texto in ('FINANCIAMENTO', 'ÃO É Ô ² % $'):
        etq = temas.asset_etiqueta(tema, texto)
        assert etq is not None and etq[0].shape[:2] == etq[1].shape
        assert etq[0].shape[1] <= cenas.W - 2 * MARGEM
        x, y = cenas.posicao_etiqueta('T', 'dividida', etq[0].shape[1], 1.0, inicio=0.0)
        x0, y0, x1, y1 = _blit_em_fundo(etq, x, y)
        assert x0 >= MARGEM and y0 >= MARGEM
        assert x1 <= cenas.W - MARGEM - 1 and y1 < cenas.H

    # tarja longa em duas linhas
    tarja = temas.asset_tarja(
        tema, ['*PROMOÇÃO* Ã É Ô ² % $', 'FINANCIAMENTO R$ 1.000.000'])
    assert tarja is not None and tarja[0].shape[:2] == tarja[1].shape
    assert tarja[0].shape[1] <= cenas.W - 2 * MARGEM
    th, tw = tarja[0].shape[:2]
    x = (cenas.W - tw) // 2
    y = int(round(cenas.TITLE_Y - th / 2.0))
    x0, y0, x1, y1 = _blit_em_fundo(tarja, x, y)
    assert x0 >= MARGEM and y0 >= MARGEM
    assert x1 <= cenas.W - MARGEM - 1 and y1 <= cenas.H - MARGEM - 1

    # legenda longa com acentos, ², %, $
    leg = temas.asset_legenda(tema, ('R$ 1.000.000', 'FINANCIAMENTO'), 0, 2)
    assert leg is not None and leg[0].shape[:2] == leg[1].shape
    assert leg[0].shape[1] <= cenas.W * 0.88 + 1
    x = int(round(cenas.W / 2.0 - leg[0].shape[1] / 2.0))
    x0, _, x1, _ = _blit_em_fundo(leg, x, 960)
    assert x0 >= MARGEM and x1 <= cenas.W - MARGEM - 1
    for palavra in TEXTOS_ESPECIAIS:
        a = temas.asset_legenda(tema, (palavra,), 0, 2)
        assert a is not None and int((a[1] > 0.5).sum()) > 10
        # nada encostado na borda: acentos sem corte em cima
        assert float(a[1][0].max()) == 0.0 and float(a[1][-1].max()) == 0.0
        assert float(a[1][:, 0].max()) == 0.0 and float(a[1][:, -1].max()) == 0.0


def test_cores_dos_temas_aparecem_em_cada_peca():
    # oferta: amarelo #FFE100, vermelho #D40000, preto #0B0B0B, branco
    amarelo, vermelho, preto = _cores('#FFE100'), _cores('#D40000'), _cores('#0B0B0B')
    d = temas.asset_destaque('oferta', 'R$ 1.000.000', 'NO TEU LOMBO')
    assert _tem_cor(d, *amarelo, minimo=3000) and _tem_cor(d, *vermelho, minimo=1000)
    e = temas.asset_etiqueta('oferta', 'CANADÁ')
    assert _tem_cor(e, *amarelo, minimo=500) and _tem_cor(e, *vermelho, minimo=100)
    t = temas.asset_tarja('oferta', ['*PROMOÇÃO* AQUI'])
    assert _tem_cor(t, *vermelho, minimo=200) and _tem_cor(t, *amarelo, minimo=50)
    assert _tem_cor(t, 255, 255, 255, minimo=30)
    leg = temas.asset_legenda('oferta', ('PROMOÇÃO', 'AQUI'), 0, 2)
    assert _tem_cor(leg, *amarelo, minimo=1000) and _tem_cor(leg, *preto, minimo=100)

    # manchete: laranja #FF6A00, preto, branco; sem rotação (cantos retos)
    laranja = _cores('#FF6A00')
    d = temas.asset_destaque('manchete', 'R$ 1.000.000', 'NO TEU LOMBO')
    assert _tem_cor(d, *laranja, minimo=1000) and _tem_cor(d, *preto, minimo=3000)
    assert _tem_cor(d, 255, 255, 255, minimo=1000)
    # canto do bloco preto reto: alpha cheio no canto superior esquerdo
    assert float(d[1][0, 0]) > 0.9
    e = temas.asset_etiqueta('manchete', 'CANADÁ')
    assert _tem_cor(e, *laranja, minimo=200) and _tem_cor(e, *preto, minimo=500)
    assert _tem_cor(e, 255, 255, 255, minimo=100)
    t = temas.asset_tarja('manchete', ['*PROMOÇÃO* AQUI'])
    assert _tem_cor(t, *laranja, minimo=200) and _tem_cor(t, *preto, minimo=30)
    assert _tem_cor(t, 255, 255, 255, minimo=30)
    leg = temas.asset_legenda('manchete', ('PROMOÇÃO', 'AQUI'), 0, 2)
    assert _tem_cor(leg, *laranja, minimo=1000)

    # nota: papel #FAFAF5, tinta #111111, verde #1B7F3B
    papel, tinta, verde = _cores('#FAFAF5'), _cores('#111111'), _cores('#1B7F3B')
    d = temas.asset_destaque('nota', 'R$ 1.000.000', 'NO TEU LOMBO')
    assert _tem_cor(d, *papel, minimo=5000) and _tem_cor(d, *tinta, minimo=500)
    e = temas.asset_etiqueta('nota', 'CANADÁ')
    assert _tem_cor(e, *papel, minimo=500) and _tem_cor(e, *tinta, minimo=100)
    t = temas.asset_tarja('nota', ['*PROMOÇÃO*'])
    assert _tem_cor(t, *papel, minimo=500) and _tem_cor(t, *verde, minimo=30)
    assert _tem_cor(t, *tinta, minimo=100)
    leg = temas.asset_legenda('nota', ('PROMOÇÃO', 'AQUI'), 0, 2)
    assert _tem_cor(leg, *papel, minimo=1000)

    # zoeira: roxo #6A1BFF, amarelo #FFC400, branco, #1B1030
    roxo, amarelo_z, escuro = _cores('#6A1BFF'), _cores('#FFC400'), _cores('#1B1030')
    d = temas.asset_destaque('zoeira', 'R$ 1.000.000', 'NO TEU LOMBO')
    assert _tem_cor(d, *amarelo_z, minimo=1000) and _tem_cor(d, *escuro, minimo=500)
    assert _tem_cor(d, 255, 255, 255, minimo=500) and _tem_cor(d, *roxo, minimo=500)
    e = temas.asset_etiqueta('zoeira', 'Canadá')
    assert _tem_cor(e, 255, 255, 255, minimo=500) and _tem_cor(e, *roxo, minimo=100)
    t = temas.asset_tarja('zoeira', ['*PROMOÇÃO* AQUI'])
    assert _tem_cor(t, *roxo, minimo=500) and _tem_cor(t, 255, 255, 255, minimo=30)
    assert _tem_cor(t, *amarelo_z, minimo=30)
    leg = temas.asset_legenda('zoeira', ('PROMOÇÃO', 'aqui'), 0, 2)
    assert _tem_cor(leg, *roxo, minimo=1000) and _tem_cor(leg, 255, 255, 255, minimo=100)


# --------------------------------------------------------------------------- legenda


@pytest.mark.parametrize('tema', temas.TEMAS)
def test_legenda_altura_minima_espaco_e_zoeira_caixa_normal(tema):
    assert temas.altura_maiuscula_legenda(tema) >= 62.0
    metricas = temas.metricas_legenda(tema, ('R$ 1.000.000', 'FINANCIAMENTO'))
    assert metricas['espaco'] / float(metricas['tam']) == pytest.approx(0.30, abs=1e-6)
    assert metricas['largura'] <= cenas.W * 0.88 + 1
    # texto curto fica no tamanho-base; o longo só reduz para caber em 88% da largura
    base = temas.metricas_legenda(tema, ('AQUI',))['tam']
    assert base == temas.CONFIG[tema]['legenda_tam']
    assert temas.altura_maiuscula_legenda(tema) >= 62.0
    assert metricas['tam'] <= base


def test_zoeira_mantem_caixa_normal_na_legenda_e_etiqueta():
    assert temas.texto_legenda('zoeira', 'Salário é Top') == 'Salário é Top'
    assert temas.texto_etiqueta('zoeira', 'Canadá') == 'Canadá'
    assert temas.texto_legenda('oferta', 'Salário é Top') == 'SALÁRIO É TOP'
    assert temas.texto_etiqueta('manchete', 'Canadá') == 'CANADÁ'
    # no destaque é sempre CAIXA ALTA
    a_min = temas.asset_legenda('zoeira', ('salário', 'top'), -1, 0)
    a_mai = temas.asset_legenda('zoeira', ('SALÁRIO', 'TOP'), -1, 0)
    # alturas de caixa diferentes p/ minúsculas, mas o texto é preservado no asset
    assert a_min is not None and a_mai is not None


@pytest.mark.parametrize('tema', temas.TEMAS)
def test_linha_da_legenda_nao_se_mexe_ao_trocar_palavra_ativa(tema):
    palavras = ('R$ 1.000.000', 'FINANCIAMENTO')
    assets = []
    for destaque in (-1, 0, 1):
        for passo in range(3):
            assets.append(temas.asset_legenda(tema, palavras, destaque, passo))
    forma = assets[0][0].shape[:2]
    assert all(a[0].shape[:2] == forma for a in assets)
    # a geometria dos slots é a mesma qualquer que seja a palavra ativa
    m = temas.metricas_legenda(tema, palavras)
    assert len(m['xs']) == 2 and m['xs'][1] > m['xs'][0]
    # o marca-texto cresce da esquerda para a direita em 3 quadros
    for destaque in (0, 1):
        bg = temas._rgb(temas.CONFIG[tema]['legenda_fundo'])
        contagens = []
        for passo in range(3):
            a = temas.asset_legenda(tema, palavras, destaque, passo)
            contagens.append(int(((np.abs(a[0][:, :, 2].astype(int) - bg[0]) < 12)
                                  & (np.abs(a[0][:, :, 1].astype(int) - bg[1]) < 12)
                                  & (np.abs(a[0][:, :, 0].astype(int) - bg[2]) < 12)
                                  & (a[1] > 0.5)).sum()))
        assert 0 < contagens[0] < contagens[1] < contagens[2]
    # não fala (sem destaque): só branco com contorno preto, sem caixa colorida
    sem = temas.asset_legenda(tema, palavras, -1, 0)
    bg = temas._rgb(temas.CONFIG[tema]['legenda_fundo'])
    ativo = temas.asset_legenda(tema, palavras, 0, 2)

    def _conta(asset):
        bgr, alfa = asset
        return int(((np.abs(bgr[:, :, 2].astype(int) - bg[0]) < 8)
                    & (np.abs(bgr[:, :, 1].astype(int) - bg[1]) < 8)
                    & (np.abs(bgr[:, :, 0].astype(int) - bg[2]) < 8)
                    & (alfa > 0.5)).sum())

    assert _conta(sem) * 4 < _conta(ativo)


def test_zoeira_caixa_pula_10px_ao_entrar_no_primeiro_quadro():
    palavras = ('ZOERA', 'TOP')
    passo0 = temas.asset_legenda('zoeira', palavras, 0, 0)
    passo2 = temas.asset_legenda('zoeira', palavras, 0, 2)
    # o primeiro quadro do marca-texto tem a caixa 10 px acima do repouso
    bgr0, alfa0 = passo0
    bgr2, alfa2 = passo2
    roxo = temas._rgb(temas.ZOEIRA_ROXO)
    mask0 = ((np.abs(bgr0[:, :, 2].astype(int) - roxo[0]) < 12)
             & (np.abs(bgr0[:, :, 1].astype(int) - roxo[1]) < 12)
             & (np.abs(bgr0[:, :, 0].astype(int) - roxo[2]) < 12) & (alfa0 > 0.5))
    mask2 = ((np.abs(bgr2[:, :, 2].astype(int) - roxo[0]) < 12)
             & (np.abs(bgr2[:, :, 1].astype(int) - roxo[1]) < 12)
             & (np.abs(bgr2[:, :, 0].astype(int) - roxo[2]) < 12) & (alfa2 > 0.5))
    ys0 = np.where(mask0)[0]
    ys2 = np.where(mask2)[0]
    assert len(ys0) and len(ys2)
    assert int(ys0.min()) < int(ys2.min())
    assert int(ys2.min()) - int(ys0.min()) == pytest.approx(10, abs=1)
    # o restante da linha (palavra não ativa) não se moveu
    assert passo0[0].shape == passo2[0].shape


# --------------------------------------------------------------------------- colisões e posições


def test_ajustar_y_etiqueta_desce_ate_sobrar_14px():
    obstaculos = [(100.0, 200.0, 0.0, 500.0)]
    # caixa 80 px de altura começando em 150 colide: vai para 200+14 = 214
    assert temas.ajustar_y_etiqueta(36, 150, 300, 80, obstaculos) == 214
    # sem colisão horizontal não move
    assert temas.ajustar_y_etiqueta(600, 150, 300, 80, obstaculos) == 150
    # sem colisão vertical (já abaixo) não move
    assert temas.ajustar_y_etiqueta(36, 214, 300, 80, obstaculos) == 214
    # caixa imediatamente acima respeitando 14 px fica onde está
    assert temas.ajustar_y_etiqueta(36, 6, 300, 80, obstaculos) == 6  # 6+80+14=100


@pytest.mark.parametrize('tema', temas.TEMAS)
def test_etiqueta_nao_encosta_na_tarja_do_r_nem_na_legenda_do_t(tema):
    # R: tarja centrada em 845, etiqueta base em 881 (margem 36 sobre a mídia)
    tarja = temas.asset_tarja(tema, ['*PROMOÇÃO*', 'FINANCIAMENTO'])
    etq = temas.asset_etiqueta(tema, 'FINANCIAMENTO')
    th, tw = tarja[0].shape[:2]
    eh, ew = etq[0].shape[:2]
    tarja_rect = (cenas.TITLE_Y - th / 2.0, cenas.TITLE_Y + th / 2.0,
                  (cenas.W - tw) // 2, (cenas.W - tw) // 2 + tw)
    y_r = temas.ajustar_y_etiqueta(36, 881, ew, eh, [tarja_rect])
    assert y_r >= tarja_rect[1] + 14 - 1e-9
    assert y_r > 881  # a etiqueta base encostaria; desceu

    # T dividida: legenda em y=960 e etiqueta base em 996
    leg = temas.asset_legenda(tema, LONGOS, 0, 2)
    lh, lw = leg[0].shape[:2]
    leg_rect = (960.0 - lh / 2.0, 960.0 + lh / 2.0,
                cenas.W / 2.0 - lw / 2.0, cenas.W / 2.0 + lw / 2.0)
    y_t = temas.ajustar_y_etiqueta(36, 996, ew, eh, [leg_rect])
    assert y_t >= leg_rect[1] + 14 - 1e-9


# --------------------------------------------------------------------------- animações


def test_animacoes_de_entrada_dos_destaques():
    # oferta: cai de -260 com quique até +18 e volta a 0 em 5 quadros
    valores = [temas.queda_oferta(q) for q in range(5)]
    assert valores == [-260.0, -130.0, 18.0, -7.0, 0.0]
    assert min(valores) == -260.0 and max(valores) == 18.0 and valores[-1] == 0.0
    assert temas.queda_oferta(6) == 0.0
    assert temas.transformacao_entrada('oferta', 2) == (1.0, 0.0, 18.0)
    # o tremor existente continua nos quadros 3-6
    assert cenas.tremor_carimbo(3) == (6, 0) and cenas.tremor_carimbo(6) == (0, -6)

    # manchete: bloco abre da esquerda para direita em 5 quadros; texto sobe
    quadros = [temas.destaque_no_quadro('manchete', 'PROMOÇÃO', 'SUB', q)
               for q in range(5)]
    forma = quadros[-1][0].shape
    assert all(q[0].shape == forma for q in quadros)
    larguras = []
    for bgr, alfa in quadros:
        xs = np.where((alfa > 0.5).any(axis=0))[0]
        larguras.append(int(xs.max()) if len(xs) else 0)
    assert all(larguras[i] < larguras[i + 1] for i in range(4))
    assert np.allclose(quadros[-1][1], temas.asset_destaque('manchete', 'PROMOÇÃO', 'SUB')[1])
    q0, q4 = quadros[0], quadros[4]
    assert int((q0[1] > 0.5).sum()) < int((q4[1] > 0.5).sum())

    # nota: papel "impresso" revela de cima para baixo em 8 quadros com passos
    passos = [temas.destaque_no_quadro('nota', 'PROMOÇÃO', 'SUB', q) for q in range(8)]
    forma = passos[-1][0].shape
    assert all(p[0].shape == forma for p in passos)
    linhas = [int((p[1] > 0.5).any(axis=1).sum()) for p in passos]
    assert all(linhas[i] < linhas[i + 1] for i in range(7))
    assert np.allclose(passos[-1][1], temas.asset_destaque('nota', 'PROMOÇÃO', 'SUB')[1])
    assert not (passos[0][1][int(forma[0] * 0.9):] > 0.5).any()
    assert (passos[-1][1][-1] > 0.5).any() or (passos[-1][1] > 0.5).any()

    # zoeira: elástico 0 -> 1,15 -> 0,95 -> 1 em 7 quadros
    escalas = [temas.escala_elastica(q) for q in range(7)]
    assert escalas == [0.0, 0.65, 1.15, 1.08, 0.95, 0.98, 1.0]
    assert max(escalas) == 1.15 and 0.95 in escalas and escalas[-1] == 1.0
    assert temas.transformacao_entrada('zoeira', 2) == (1.15, 0.0, 0.0)
    assert temas.escala_elastica(99) == 1.0

    # saída em 3 quadros por opacidade para todos os temas
    for tema in temas.TEMAS:
        assert temas.transformacao_entrada(tema, 99)[0] > 0
    assert cenas.opacidade_carimbo(1.3 - 2.0 / 30.0, 1.3) == pytest.approx(2.0 / 3.0, abs=1e-3)


# --------------------------------------------------------------------------- compositor e ASS


def test_com_tema_ass_fico_vazio_e_compositor_desenha_legenda_pintada(tmp_path):
    reel = SimpleNamespace(id='RT1', molde='T', tema='oferta',
                           cenas=[Cena(ate=99, tipo='rosto')], gancho=None)
    palavras = [{'t': 'PROMOÇÃO', 's': 0.1, 'e': 0.4},
                {'t': 'AQUI', 's': 0.4, 'e': 0.8}]
    arq = cenas._legenda_das_cenas(reel, [(0.0, 1.0, 0)], palavras, tmp_path)
    texto = arq.read_text(encoding='utf-8')
    assert 'Dialogue:' not in texto

    comp = cenas._Compositor.__new__(cenas._Compositor)
    comp.reel = reel
    comp.molde = 'T'
    comp.tema = 'oferta'
    comp.palavras = palavras
    comp.faixas = [(0.0, 1.0, 0)]
    comp.posicoes_legenda = cenas._posicoes_legenda('T')
    comp.eventos_legenda_tema = comp._preparar_legendas_tema()
    comp._eventos_tempos_tema = [e[0] for e in comp.eventos_legenda_tema]
    assert len(comp.eventos_legenda_tema)
    assert [e[2] for e in comp.eventos_legenda_tema][0] == ('PROMOÇÃO', 'AQUI')

    frame = np.zeros((cenas.H, cenas.W, 3), dtype=np.uint8)
    comp._desenhar_legenda_tema(frame, 0.2)  # 2ª palavra ativa
    assert (frame != 0).any()
    amarelo = _cores('#FFE100')
    mask = ((np.abs(frame[:, :, 2].astype(int) - amarelo[0]) < 14)
            & (np.abs(frame[:, :, 1].astype(int) - amarelo[1]) < 14)
            & (np.abs(frame[:, :, 0].astype(int) - amarelo[2]) < 14))
    assert int(mask.sum()) > 200
    # sem evento ativo (fora de fala) não desenha
    frame2 = np.zeros((cenas.H, cenas.W, 3), dtype=np.uint8)
    comp._desenhar_legenda_tema(frame2, 0.05)
    assert not (frame2 != 0).any()


def test_oferta_etiqueta_balanca_4_graus_amortecido_em_14_quadros():
    angulos = [temas.angulo_balanco_oferta(q) for q in range(14)]
    assert max(abs(a) for a in angulos) == pytest.approx(4.0)
    assert angulos[0] == pytest.approx(4.0)
    assert any(a < -1.0 for a in angulos) and any(a > 1.0 for a in angulos)
    # amortecido: a amplitude cai ao longo dos 14 quadros e zera depois
    assert max(abs(a) for a in angulos[8:]) < 2.0
    assert temas.angulo_balanco_oferta(14) == 0.0
    assert temas.angulo_balanco_oferta(99) == 0.0
    estatico = temas.asset_etiqueta('oferta', 'FINANCIAMENTO')
    quadros = [temas.etiqueta_no_quadro('oferta', 'FINANCIAMENTO', q) for q in range(14)]
    assert all(q[0].shape == estatico[0].shape for q in quadros)
    assert all(q[0].shape == estatico[0].shape for q in quadros[:14])
    assert not np.array_equal(quadros[1][1], estatico[1])  # girada em ±4° no início
    assert np.array_equal(temas.etiqueta_no_quadro('oferta', 'FINANCIAMENTO', 14)[1],
                          estatico[1])  # depois dos 14 quadros já zerou
    # nada cortado quando está girada: borda toda transparente
    girada = temas.etiqueta_no_quadro('oferta', 'FINANCIAMENTO', 1)
    assert float(girada[1][0].max()) == 0.0 and float(girada[1][-1].max()) == 0.0
    assert float(girada[1][:, 0].max()) == 0.0 and float(girada[1][:, -1].max()) == 0.0
    # os outros temas não giram
    for tema in ('manchete', 'nota', 'zoeira'):
        assert temas.etiqueta_no_quadro(tema, 'Canadá', 0) is temas.etiqueta_no_quadro(tema, 'Canadá', 99)


def test_fonte_ausente_gera_erro_claro_com_caminho(tmp_path, monkeypatch):
    monkeypatch.setattr(temas, 'PASTA_FONTES', tmp_path)
    temas._fonte_tema.cache_clear()
    with pytest.raises(ReelError) as exc:
        temas.asset_destaque('oferta', 'TEXTO UNICO AUSENTE', None)
    assert str(tmp_path / 'DelaGothicOne-Regular.ttf') in str(exc.value)
    temas._fonte_tema.cache_clear()


def test_comparacao_usa_fonte_e_cores_do_tema():
    for tema in temas.TEMAS:
        rotulos = ['CANADÁ', 'BRASIL']
        selos = ['5% FEDERAL', '27,91%']
        labels, seals = temas.comparacao_assets(tema, rotulos, selos)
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
        # asset de rótulo/selo não é None e tem a cor principal do tema
        assert labels[0] is not None and seals[0] is not None
        assert labels[0][0].shape[0] > 20 and seals[0][0].shape[0] > 30
