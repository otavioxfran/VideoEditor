"""Testes do assunto fixo e da legenda tirada do áudio final (RT10)."""
import hashlib
import json
import sys
import types
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from video_editor.reels import cenas, legenda_audio
from video_editor.reels.destaques import run as run_sugerir
from video_editor.reels.spec import Cena, SpecError, load_spec

MARGEM = 24
LIMITE = int(cenas.W * 0.88)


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


def _h_frame(frame):
    return hashlib.sha256(np.ascontiguousarray(frame).tobytes()).hexdigest()


def _cor(hex_cor):
    valor = hex_cor.lstrip('#')
    return tuple(int(valor[i:i + 2], 16) for i in (0, 2, 4))


def _tem_cor(asset, rgb, tol=18, minimo=20):
    r, g, b = rgb
    bgr, alpha = asset
    mask = ((np.abs(bgr[:, :, 2].astype(int) - r) <= tol)
            & (np.abs(bgr[:, :, 1].astype(int) - g) <= tol)
            & (np.abs(bgr[:, :, 0].astype(int) - b) <= tol)
            & (alpha > 0.5))
    return int(mask.sum()) >= minimo


def _comp(tmp_path, molde='T', assunto=None, tema=None, entrada='nenhuma'):
    cena = Cena(ate=99, tipo='rosto')
    from video_editor.reels.spec import Reel
    reel = Reel(id='X1', gravacao='cam', janelas=[[0, 5]], molde=molde,
                gancho=['LINHA UM'], cenas=[cena], assunto=assunto, tema=tema,
                entrada=entrada)
    comp = cenas._Compositor.__new__(cenas._Compositor)
    comp.reel = reel
    comp.spec = SimpleNamespace(assinatura=None, gravacoes={})
    comp.molde = molde
    comp.tema = tema
    comp.assunto = assunto
    comp.assunto_asset = (cenas._asset_assunto(assunto, tema) if assunto else None)
    comp.faixas = [(0.0, 1.0, 0)]
    comp.centros = []
    comp._tempos = []
    comp.enq = cenas.ENQUADRE_PADRAO
    comp.gancho = None
    comp.entrada = entrada
    comp.soco_foco = None
    comp.assinatura = None
    comp.figurinhas = []
    comp.ordinal_rosto = {0: 1}
    comp.posicoes_legenda = cenas._posicoes_legenda(molde)
    comp.tamanho_legenda = 100 if molde == 'R' else (84 if molde == 'S' else 86)
    comp.contorno_legenda = 8 if molde == 'R' else (6 if molde == 'S' else 7)
    comp.cortes_quadro = []
    comp.legendas_soco = []
    comp.etiqueta_assets = {}
    comp.comparacao_assets = {}
    comp.tarja = None
    comp.destaque_assets = []
    comp._rosto = lambda indice, c, cam, t, prog: cam.copy()
    return comp


# --------------------------------------------------------------------------- SPEC


def test_spec_aceita_assunto_e_legenda_do_audio(tmp_path):
    spec = _carregar(tmp_path, molde='T', assunto='  o que o vídeo explica  ',
                     legenda_do_audio=True,
                     cenas=[{'ate': 99, 'tipo': 'rosto'}])
    reel = spec.reels[0]
    assert reel.assunto == 'o que o vídeo explica'
    assert reel.legenda_do_audio is True
    # 48 caracteres é o limite
    texto48 = 'A' * 48
    spec48 = _carregar(tmp_path, molde='R', assunto=texto48,
                       cenas=[{'ate': 99, 'tipo': 'rosto'}])
    assert spec48.reels[0].assunto == texto48
    sem = _carregar(tmp_path, molde='S', cenas=[{'ate': 99, 'tipo': 'rosto'}])
    assert sem.reels[0].assunto is None and sem.reels[0].legenda_do_audio is False


@pytest.mark.parametrize('valor', ['A' * 49, '', '   ', 5, True, ['x']])
def test_spec_rejeita_assunto_invalido(tmp_path, valor):
    with pytest.raises(SpecError) as exc:
        _carregar(tmp_path, molde='S', assunto=valor,
                  cenas=[{'ate': 99, 'tipo': 'rosto'}])
    assert 'assunto' in str(exc.value)


@pytest.mark.parametrize('valor', [1, 0, 'sim', 'true', ['x']])
def test_spec_rejeita_legenda_do_audio_invalido(tmp_path, valor):
    with pytest.raises(SpecError, match='legenda_do_audio'):
        _carregar(tmp_path, molde='S', legenda_do_audio=valor,
                  cenas=[{'ate': 99, 'tipo': 'rosto'}])


def test_spec_assunto_e_legenda_do_audio_so_em_r_s_t(tmp_path):
    with pytest.raises(SpecError, match='assunto'):
        _carregar(tmp_path, molde='A', gancho=['OI'], assunto='TEXTO')
    with pytest.raises(SpecError, match='legenda_do_audio'):
        _carregar(tmp_path, molde='A', gancho=['OI'], legenda_do_audio=True)


# --------------------------------------------------------------------------- faixa


@pytest.mark.parametrize('texto, tema, fundo, tinta', [
    ('O BASICO DO MERCADO', None, '#FFFFFF', '#0B0B0B'),
    ('O BASICO DO MERCADO', 'oferta', '#D40000', '#FFE100'),
    ('O BASICO DO MERCADO', 'manchete', '#FF6A00', '#0B0B0B'),
    ('O BASICO DO MERCADO', 'nota', '#FAFAF5', '#111111'),
    ('O BASICO DO MERCADO', 'zoeira', '#6A1BFF', '#FFFFFF'),
])
def test_assunto_cores_fundo_texto_e_caixa_alta(texto, tema, fundo, tinta):
    asset = cenas._asset_assunto(texto.lower(), tema)
    assert asset is not None and asset[0].shape[:2] == asset[1].shape
    assert _tem_cor(asset, _cor(fundo), minimo=500)
    assert _tem_cor(asset, _cor(tinta), minimo=30)
    assert asset[0].shape[1] <= LIMITE
    # já nasce pronto no quadro (sem animação) e centralizado
    assert asset[0].shape[0] < 220


@pytest.mark.parametrize('texto', [
    'CURTO',
    'ASSUNTO MUITO LONGO COM 48 CARACTERES AQUI!!',
    'A' * 48,
    'R$ 1.000.000 EM 48 CARACTERES COM Ã É Ô ² % $',
])
def test_assunto_longo_cabe_em_88_por_cento_e_nao_corta(texto):
    asset = cenas._asset_assunto(texto)
    bgr, alpha = asset
    assert bgr.shape[1] <= LIMITE
    assert bgr.shape[0] <= 220
    ys, xs = np.where(alpha > 0.5)
    assert len(xs) and len(ys)
    # texto e caixa dentro do canvas (nada encostado nas bordas)
    assert xs.min() >= 1 and ys.min() >= 1
    assert xs.max() <= bgr.shape[1] - 2 and ys.max() <= bgr.shape[0] - 2
    # sombra/canvas não deixa buraco transparente no meio da caixa
    cy, cx = bgr.shape[0] // 2, bgr.shape[1] // 2
    assert alpha[cy, cx] > 0.5
    # a caixa está centralizada no próprio canvas
    assert abs((xs.min() + xs.max()) / 2.0 - bgr.shape[1] / 2.0) < 3.0
    assert abs((ys.min() + ys.max()) / 2.0 - bgr.shape[0] / 2.0) < 4.0


def test_assunto_muito_longo_vira_duas_linhas_mais_baixo_que_curto():
    curto = cenas._asset_assunto('CURTO')
    longo = cenas._asset_assunto('M' * 48)
    assert longo[0].shape[0] > curto[0].shape[0]
    # 2 linhas de 34 px: mais alto que uma linha curta de 40 px
    assert longo[0].shape[0] > int(curto[0].shape[0] * 1.3)


def test_assunto_sem_tema_usa_padding_e_raio_10():
    asset = cenas._asset_assunto('TESTE')
    bgr, alpha = asset
    # a margem da sombra fica transparente e o canto da caixa é arredondado
    assert alpha[0, 0] == 0.0 and alpha[0, -1] == 0.0
    assert alpha[-1, 0] == 0.0 and alpha[-1, -1] == 0.0
    ys, xs = np.where(alpha > 0.9)
    assert ys.min() >= 1 and xs.min() >= 1
    # gradiente do canto arredondado: pixel do canto da caixa tem alpha menor
    y0, x0 = int(ys.min()), int(xs.min())
    assert alpha[y0, x0] < 0.9


@pytest.mark.parametrize('molde', ['R', 'S', 'T'])
def test_faixa_presente_no_primeiro_meio_e_ultimo_quadro_em_r_s_t(molde):
    comp = _comp(tmp_path=None, molde=molde, assunto='RESUMO DO VIDEO')
    base = np.full((cenas.H, cenas.W, 3), 30, dtype=np.uint8)
    # os três quadros (início, meio e último) recebem a faixa fixa
    for i in (0, 60, 119):
        frame = comp.compor_quadro(i, base.copy())
        regiao = frame[80:220, :, :]
        branco = ((regiao[:, :, 0] > 240) & (regiao[:, :, 1] > 240)
                  & (regiao[:, :, 2] > 240))
        assert int(branco.sum()) > 1000, (molde, i)
        # texto escuro dentro da faixa
        escuro = ((regiao[:, :, 0] < 40) & (regiao[:, :, 1] < 40)
                  & (regiao[:, :, 2] < 40))
        assert int(escuro.sum()) > 100, (molde, i)
        # nada pintado acima da área da faixa (fora do topo seguro)
        assert np.array_equal(frame[:70], base[:70])
    # sem assunto nada é pintado
    sem = _comp(tmp_path=None, molde=molde, assunto=None)
    quadro = sem.compor_quadro(0, base.copy())
    assert np.array_equal(quadro, base)


@pytest.mark.parametrize('molde', ['R', 'S', 'T'])
def test_faixa_participa_do_soco_de_zoom(molde):
    comp = _comp(tmp_path=None, molde=molde, assunto='RESUMO DO VIDEO',
                 entrada='soco')
    base = np.full((cenas.H, cenas.W, 3), 60, dtype=np.uint8)
    quadro0 = comp.compor_quadro(0, base.copy())
    quadro3 = comp.compor_quadro(3, base.copy())
    esperado = cenas.aplicar_soco(quadro0, *cenas.parametros_soco(3),
                                  centro=(0.5, 0.5))
    assert np.array_equal(quadro3, esperado)
    assert _h_frame(quadro3) != _h_frame(quadro0)


def test_etiqueta_desce_para_215_quando_ha_assunto_no_topo():
    for molde in ('R', 'S', 'T'):
        y_sem = cenas.posicao_etiqueta(molde, 'tela', 200, 1.0, inicio=0.0)[1]
        y_com = cenas.posicao_etiqueta(molde, 'tela', 200, 1.0, inicio=0.0,
                                       com_assunto=True)[1]
        assert y_sem == 36
        assert y_com == cenas.ASSUNTO_ETIQUETA_Y == 215
    # S dividida também começa no topo (mídia 0-761)
    assert cenas.posicao_etiqueta('S', 'dividida', 200, 1.0, com_assunto=True)[1] == 215
    # R/T dividida ficam embaixo e não mudam
    assert cenas.posicao_etiqueta('R', 'dividida', 200, 1.0, com_assunto=True)[1] == 881
    assert cenas.posicao_etiqueta('T', 'dividida', 200, 1.0, com_assunto=True)[1] == 996
    assert cenas.posicao_etiqueta('T', 'dividida', 200, 1.0)[1] == 996


def test_etiqueta_desenhada_nao_encosta_na_faixa_do_assunto():
    cena = Cena(ate=99, tipo='tela', midia='a.jpg', etiqueta='CANADÁ')
    from video_editor.reels.spec import Reel
    reel = Reel(id='X1', gravacao='cam', janelas=[[0, 5]], molde='T',
                gancho=['LINHA UM'], cenas=[cena], assunto='RESUMO DO VIDEO')
    comp = _comp(tmp_path=None, molde='T', assunto='RESUMO DO VIDEO')
    comp.reel = reel
    comp.faixas = [(0.0, 1.0, 0)]
    comp.etiqueta_assets = {0: cenas._asset_etiqueta('T', 'CANADÁ')}
    frame = np.full((cenas.H, cenas.W, 3), 200, dtype=np.uint8)
    fundo = frame.copy()
    cenas._Compositor._desenhar_etiqueta(comp, frame, 1.0, 0.0)
    asset = comp.assunto_asset
    base_faixa = cenas.ASSUNTO_Y + asset[0].shape[0] / 2.0
    ys, xs = np.where(np.any(frame != fundo, axis=2))
    assert len(ys) and ys.min() >= 215
    assert ys.min() > base_faixa
    # fundo do rótulo começa em y=215
    assert ys.min() == 215


def test_rotulos_da_comparacao_descem_o_minimo_se_encostarem_na_faixa():
    comp = _comp(tmp_path=None, molde='S', assunto='RESUMO')
    # com a altura real do assunto (até 2 linhas), o rótulo do 1º monitor já não encosta
    asset = comp.assunto_asset
    base_faixa = cenas.ASSUNTO_Y + asset[0].shape[0] / 2.0
    topo_label = cenas.MONITOR_1_Y + cenas.SCREEN_MARGIN - (cenas.LABEL_CONTORNO + 2)
    assert comp._delta_rotulos_comparacao(cenas.MONITOR_1_Y) == 0
    assert topo_label > base_faixa
    # se a faixa fosse mais alta e encostasse, o conjunto desce só o necessário
    comp.assunto_asset = (np.zeros((300, 200, 3), dtype=np.uint8),
                          np.ones((300, 200), dtype=np.float32))
    delta = comp._delta_rotulos_comparacao(cenas.MONITOR_1_Y)
    assert delta == 66  # (150 + 150 + 14) - 248
    assert topo_label + delta >= cenas.ASSUNTO_Y + 150 + 14
    # o 2º monitor continua longe
    assert comp._delta_rotulos_comparacao(cenas.MONITOR_2_Y) == 0


def test_sem_assunto_quadro_identico_ao_caminho_anterior(tmp_path):
    comp = _comp(tmp_path=tmp_path, molde='T', assunto=None)
    base = np.full((cenas.H, cenas.W, 3), 80, dtype=np.uint8)
    quadro = comp.compor_quadro(15, base.copy())
    assert np.array_equal(quadro, base)
    # o modelo sem o campo tem o mesmo dicionário padrão para o render
    assert comp.reel.assunto is None
    assert not hasattr(comp.reel, 'assunto_extra')


# --------------------------------------------------------------------------- legenda do áudio


def _wav_fake(path, dados=b'\x00\x01\x02\x03'):
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(dados * 100)
    return path


def _fake_modulo_whisper(monkeypatch, classe):
    modulo = types.ModuleType('faster_whisper')
    modulo.WhisperModel = classe
    monkeypatch.setitem(sys.modules, 'faster_whisper', modulo)


def test_transcrever_usa_cuda_float16_idioma_e_argumentos_do_whisper(tmp_path, monkeypatch):
    chamadas = []
    transcricoes = []

    class ModeloFalso:
        def __init__(self, modelo, device, compute_type):
            chamadas.append((modelo, device, compute_type))

        def transcribe(self, caminho, **kwargs):
            transcricoes.append((caminho, kwargs))
            segmentos = [SimpleNamespace(words=[
                SimpleNamespace(word=' Olá', start=0.1, end=0.3),
                SimpleNamespace(word=' mundo', start=0.35, end=0.5),
            ])]
            return segmentos, SimpleNamespace(language='pt')

    _fake_modulo_whisper(monkeypatch, ModeloFalso)
    audio = _wav_fake(tmp_path / 'voz.wav')
    palavras = legenda_audio.transcrever(audio)
    assert chamadas == [(legenda_audio.MODELO, 'cuda', 'float16')]
    assert chamadas[0][0] == 'mobiuslabsgmbh/faster-whisper-large-v3-turbo'
    assert len(transcricoes) == 1
    caminho, kwargs = transcricoes[0]
    assert caminho == str(audio)
    assert kwargs['language'] == 'pt'
    assert kwargs['word_timestamps'] is True
    assert kwargs['condition_on_previous_text'] is False
    assert palavras == [{'t': 'Olá', 's': 0.1, 'e': 0.3},
                        {'t': 'mundo', 's': 0.35, 'e': 0.5}]


def test_transcrever_cai_para_cpu_int8_quando_cuda_falha(tmp_path, monkeypatch):
    chamadas = []

    class ModeloFalso:
        def __init__(self, modelo, device, compute_type):
            chamadas.append((device, compute_type))
            if device == 'cuda':
                raise RuntimeError('cuda indisponível')

        def transcribe(self, caminho, **kwargs):
            return ([SimpleNamespace(words=[SimpleNamespace(word='ok', start=0.0, end=0.2)])],
                    None)

    _fake_modulo_whisper(monkeypatch, ModeloFalso)
    palavras = legenda_audio.transcrever(_wav_fake(tmp_path / 'voz.wav'))
    assert chamadas == [('cuda', 'float16'), ('cpu', 'int8')]
    assert palavras[0]['t'] == 'ok'


def test_legenda_do_audio_cache_por_sha1_e_corrigir_depois(tmp_path, monkeypatch):
    monkeypatch.setattr(legenda_audio, 'CACHE_DIR', tmp_path / 'legendas-audio')
    chamadas = []

    def falso(caminho):
        chamadas.append(str(caminho))
        return [{'t': 'em', 's': 0.10, 'e': 0.20},
                {'t': 'bedien', 's': 0.20, 'e': 0.35},
                {'t': 'novo', 's': 0.40, 'e': 0.50}]

    monkeypatch.setattr(legenda_audio, 'transcrever', falso)
    audio = _wav_fake(tmp_path / 'voz.wav')
    digest = hashlib.sha1(audio.read_bytes()).hexdigest()
    reel = SimpleNamespace(corrigir={'em bedien': 'Embeddings'})
    palavras = legenda_audio.palavras_do_audio(audio, reel)
    assert [p['t'] for p in palavras] == ['Embeddings', 'novo']
    assert palavras[0]['s'] == pytest.approx(0.10)
    assert palavras[0]['e'] == pytest.approx(0.35)
    cache = tmp_path / 'legendas-audio' / f'{digest}.json'
    assert cache.is_file()
    assert len(chamadas) == 1

    # o cache guarda as palavras brutas; nova transcrição não acontece
    def nao_transcreva(caminho):
        raise AssertionError('não deve transcrever de novo')

    monkeypatch.setattr(legenda_audio, 'transcrever', nao_transcreva)
    reel2 = SimpleNamespace(corrigir={'em bedien': 'Embeddings'})
    de_novo = legenda_audio.palavras_do_audio(audio, reel2)
    assert de_novo == palavras
    # mudar o corrigir aplica sobre o mesmo cache, sem transcrever
    reel3 = SimpleNamespace(corrigir={'em bedien': 'Embeddings X', 'novo': 'velho'})
    corrigido = legenda_audio.palavras_do_audio(audio, reel3)
    assert [p['t'] for p in corrigido] == ['Embeddings X', 'velho']


def test_palavras_normalizadas_tempos_crescentes_sem_sobreposicao_e_minimas():
    brutas = [
        {'t': 'um', 's': 0.50, 'e': 0.52},
        {'t': 'dois', 's': 0.40, 'e': 0.45},   # veio antes e sobrepõe
        {'t': '82', 's': 0.60, 'e': 0.70},
        {'t': '%', 's': 0.70, 'e': 0.75},
        {'t': 'R', 's': 0.80, 'e': 0.85},
        {'t': '$2', 's': 0.85, 'e': 0.90},
        {'t': '34', 's': 1.00, 'e': 1.05},
        {'t': ',2', 's': 1.05, 'e': 1.10},
    ]
    palavras = legenda_audio.normalizar_palavras(brutas)
    assert [p['t'] for p in palavras] == ['um', 'dois', '82%', 'R$2', '34,2']
    for indice, palavra in enumerate(palavras):
        assert palavra['e'] - palavra['s'] >= legenda_audio.DURACAO_MINIMA - 1e-9
        if indice:
            assert palavra['s'] >= palavras[indice - 1]['e'] - 1e-9


def test_corrigir_com_varias_palavras_seguidas_preserva_pontuacao_e_tempos():
    palavras = [
        {'t': 'A', 's': 0.0, 'e': 0.1},
        {'t': 'em', 's': 0.2, 'e': 0.9},
        {'t': 'bedien,', 's': 0.9, 'e': 1.2},
        {'t': 'fim', 's': 1.3, 'e': 1.4},
    ]
    saida = legenda_audio.aplicar_corrigir(
        palavras, {'em bedien': 'Embedding', 'fim': 'final'})
    assert [p['t'] for p in saida] == ['A', 'Embedding,', 'final']
    assert saida[1]['s'] == pytest.approx(0.2) and saida[1]['e'] == pytest.approx(1.2)
    # chave mais longa tem prioridade sobre uma palavra isolada
    saida2 = legenda_audio.aplicar_corrigir(palavras, {'bedien': 'x', 'em bedien': 'Emb'})
    assert [p['t'] for p in saida2] == ['A', 'Emb,', 'fim']
    # maiúsculas/minúsculas não importam
    saida3 = legenda_audio.aplicar_corrigir(palavras, {'EM BEDIEN': 'Emb'})
    assert saida3[1]['t'] == 'Emb,'


def _spec_sugestao(tmp_path, **reel):
    job = tmp_path / 'jobs' / 'job1'
    job.mkdir(parents=True, exist_ok=True)
    (job / 'edit.json').write_text(json.dumps({'cuts': []}), encoding='utf-8')
    (job / 'transcript.json').write_text(json.dumps({'segments': [{'words': [
        {'text': 'antigo', 'start': 0.0, 'end': 0.1}]}]}), encoding='utf-8')
    dados = {
        'jobs': str(tmp_path / 'jobs'),
        'gravacoes': {'cam': {'job': 'job1', 'camera': 'camera.mp4', 'offset': 0.0}},
        'reels': [dict({
            'id': 'S01', 'gravacao': 'cam', 'molde': 'S',
            'gancho': ['LINHA UM'], 'janelas': [[0.0, 2.0]],
            'cenas': [{'ate': 99, 'tipo': 'rosto'}],
        }, **reel)],
    }
    path = tmp_path / 'spec.json'
    path.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    return path


def test_cli_reels_sugerir_devolve_palavras_do_audio_e_destaques(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(legenda_audio, 'CACHE_DIR', tmp_path / 'legendas-audio')
    chamadas_transcricao = []

    def voz_falsa(spec, reel, destino):
        destino.write_bytes(b'conteudo-da-voz-final')
        return destino

    def transcrever_falso(caminho):
        chamadas_transcricao.append(str(caminho))
        return [{'t': 'em', 's': 0.10, 'e': 0.20},
                {'t': 'bedien', 's': 0.20, 'e': 0.35},
                {'t': '5', 's': 0.50, 'e': 0.60},
                {'t': '%', 's': 0.60, 'e': 0.65}]

    monkeypatch.setattr(legenda_audio, '_voz_final', voz_falsa)
    monkeypatch.setattr(legenda_audio, 'transcrever', transcrever_falso)
    path = _spec_sugestao(
        tmp_path, legenda_do_audio=True,
        corrigir={'em bedien': 'Embeddings'})
    assert run_sugerir(str(path), only='S01') == 0
    saida = capsys.readouterr()
    assert saida.err == ''
    dados = json.loads(saida.out)
    assert [p['t'] for p in dados['palavras']] == ['Embeddings', '5%']
    assert dados['palavras'][0]['s'] == pytest.approx(0.10)
    assert [d['texto'] for d in dados['destaques']] == ['5%']
    mock_cortes = sorted({p['s'] for p in dados['palavras']})
    assert dados['cortes'] == mock_cortes
    assert len(chamadas_transcricao) == 1

    # segunda execução usa o cache e devolve o mesmo
    assert run_sugerir(str(path), only='S01') == 0
    dados2 = json.loads(capsys.readouterr().out)
    assert dados2 == dados
    assert len(chamadas_transcricao) == 1


def test_cli_reels_sugerir_sem_legenda_do_audio_continua_usando_transcript(tmp_path, monkeypatch):
    path = _spec_sugestao(tmp_path)
    def nao_chame(*args, **kwargs):
        raise AssertionError('não deve usar áudio quando legenda_do_audio é falso')
    monkeypatch.setattr(legenda_audio, 'palavras_para_reel', nao_chame)
    from video_editor.reels import destaques
    spec = load_spec(path)
    palavras = destaques.carregar_palavras(spec, spec.reels[0])
    assert [p['t'] for p in palavras] == ['antigo']
