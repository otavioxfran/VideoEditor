"""Zooms de ênfase: regras, ritmo, plano de enquadramento e divisão do keep."""
import json

import pytest

from video_editor.analysis import enfase, framing
from video_editor.export import renderer
from video_editor.timeline import build_timeline

ON = dict(enabled=True, scale=1.1, scene_aware=True, zoom_enfase=True)


def _fala(texto, inicio=0.0, duracao=.18, pausa=.05):
    """Palavras sintéticas no relógio da gravação (formato do verbatim)."""
    palavras = []
    for indice, token in enumerate(texto.split()):
        comeco = inicio + indice * (duracao + pausa)
        palavras.append(dict(w=token, s=comeco, e=comeco + duracao))
    return palavras


def _keep(inicio, fim):
    return dict(source_start=inicio, source_end=fim,
                output_start=inicio, output_end=fim)


def _timeline(duracao=60, cortes=()):
    return build_timeline(duracao, cortes, 30)


def _scenes(*tipos):
    return [dict(kind=tipo, x=.5, y=.4) for tipo in tipos]


def _motivos(palavras, config=None, keeps=None, duracao=60):
    keeps = keeps or [_keep(0, duracao)]
    return enfase.momentos(palavras, keeps, config)


def test_frase_curta_exclamativa_depois_de_pausa_entra_no_tempo_da_frase():
    palavras = _fala('Essa parte ficou boa', inicio=0)
    palavras += _fala('É isso!', inicio=palavras[-1]['e'] + .9)
    momentos = _motivos(palavras)
    assert [m['motivo'] for m in momentos] == ['frase curta de impacto']
    assert momentos[0]['inicio'] == pytest.approx(palavras[-2]['s'])
    # A frase dura pouco, mas o zoom tem o mínimo de 1,2 s.
    assert momentos[0]['fim'] - momentos[0]['inicio'] == pytest.approx(1.2)
    assert momentos[0]['nivel'] == enfase.NIVEL


def test_pergunta_retorica_curta_usa_o_nivel_padrao():
    momentos = _motivos(_fala('Sabe por quê?'))
    assert [m['motivo'] for m in momentos] == ['pergunta retórica']
    assert momentos[0]['nivel'] == enfase.NIVEL


def test_riso_depois_de_evento_usa_o_nivel_forte():
    palavras = _fala('Olha essa')
    palavras.append(dict(w='[laughter]', s=palavras[-1]['e'] + .1,
                         e=palavras[-1]['e'] + .5, evento=True))
    palavras += _fala('Boa!', inicio=palavras[-1]['e'] + .4)
    momentos = _motivos(palavras)
    assert [m['motivo'] for m in momentos] == ['depois de riso']
    assert momentos[0]['nivel'] == enfase.NIVEL_FORTE
    # O marcador também conta como evento mesmo sem a flag `evento`.
    marcador = _fala('Olha essa')
    marcador.append(dict(w='[risos]', s=marcador[-1]['e'] + .1,
                         e=marcador[-1]['e'] + .5))
    marcador += _fala('Boa!', inicio=marcador[-1]['e'] + .4)
    assert [m['motivo'] for m in _motivos(marcador)] == ['depois de riso']


def test_palavrao_usa_o_nivel_forte_e_intensificador_o_padrao():
    assert [m['motivo'] for m in _motivos(_fala('Que porra é essa?'))] == ['palavrão']
    assert _motivos(_fala('Que porra é essa?'))[0]['nivel'] == enfase.NIVEL_FORTE
    assert [m['motivo'] for m in _motivos(_fala('Isso é surreal'))] == [
        'intensificador de punchline']
    assert _motivos(_fala('Isso é surreal'))[0]['nivel'] == enfase.NIVEL


def test_lista_de_palavras_fortes_e_configuravel():
    assert _motivos(_fala('Isso é fantástico')) == []
    assert [m['motivo'] for m in _motivos(_fala('Isso é fantástico'),
                                          dict(palavroes=['fantastico']))] == ['palavrão']


def test_numero_forte_numa_frase_curta():
    assert [m['motivo'] for m in _motivos(_fala('Foram 82% dos casos.'))] == ['número forte']
    assert [m['motivo'] for m in _motivos(_fala('Custou mil reais.'))] == ['número forte']
    # Um número dentro de uma frase longa não é punchline.
    longa = _fala('Essa frase continua por muitas e muitas palavras seguidas sem parar 82%')
    assert _motivos(longa) == []


def test_zoom_tem_teto_de_quatro_segundos():
    palavras = _fala('Isso é uma porra de frase bem longa demais para caber no teto!',
                     duracao=.5, pausa=.05)
    momento = _motivos(palavras)[0]
    assert momento['fim'] - momento['inicio'] == pytest.approx(enfase.DURACAO_MAXIMA)


def test_limite_por_minuto_e_distancia_minima():
    primeira = _fala('Sabe por quê?', inicio=0)
    segunda = _fala('Sabe por quê?', inicio=10)
    terceira = _fala('Sabe por quê?', inicio=20)
    assert len(_motivos(primeira + segunda + terceira)) == 2
    assert len(_motivos(primeira + segunda + terceira,
                        dict(max_por_minuto=10))) == 3
    perto = _fala('Sabe por quê?', inicio=3)
    assert len(_motivos(primeira + perto, dict(max_por_minuto=10))) == 1


def test_frase_cortada_por_um_corte_nao_gera_zoom():
    # A segunda metade da frase caiu no corte: a frase não está inteira no keep.
    palavras = _fala('Sabe por quê?', inicio=4)
    keeps = [_keep(0, 4.3), _keep(5, 60)]
    assert _motivos(palavras, keeps=keeps) == []


def test_zoom_que_nao_cabe_no_keep_e_ignorado():
    palavras = _fala('Sabe por quê?', inicio=4.6)
    assert _motivos(palavras, keeps=[_keep(0, 5.6)]) == []


def test_palavras_do_transcript_sao_aceitas():
    palavras = [dict(text=token, start=palavra['s'], end=palavra['e'])
                for palavra in _fala('Sabe por quê?') for token in [palavra['w']]]
    assert [m['motivo'] for m in _motivos(palavras)] == ['pergunta retórica']


def test_plan_so_muda_enquadramento_em_cena_camera():
    palavras = _fala('Sabe por quê?', inicio=2)
    timeline = _timeline(40)
    tela = framing.plan(timeline, dict(segments=[]), ON, _scenes('tela'), palavras=palavras)
    assert tela['changes'] == [[]]
    camera = framing.plan(timeline, dict(segments=[]), ON, _scenes('camera'), palavras=palavras)
    assert len(camera['changes'][0]) == 1
    assert camera['scales'] == [1.0]


def test_plan_nao_troca_o_enquadramento_em_menos_de_min_hold():
    timeline = _timeline(40, [dict(start=10, end=13)])
    assert len(timeline['keeps']) == 2 and timeline['keeps'][1]['output_start'] == 10
    # Palavra 0,5 s depois do corte: o zoom entraria menos de MIN_HOLD após a troca.
    cedo = framing.plan(timeline, dict(segments=[]), ON, _scenes('camera', 'camera'),
                        palavras=_fala('Que porra!', inicio=13.5))
    assert cedo['scales'] == [1.0, 1.1] and cedo['changes'] == [[], []]
    # 3 s depois do corte: cabe, mantendo a duração da frase e somando à emenda.
    tarde = framing.plan(timeline, dict(segments=[]), ON, _scenes('camera', 'camera'),
                         palavras=_fala('Que porra!', inicio=16))
    mudanca = tarde['changes'][1][0]
    assert mudanca['inicio'] == pytest.approx(13)
    assert mudanca['fim'] - mudanca['inicio'] == pytest.approx(1.2)
    # 1,1 (emenda) + 0,25 (palavrão), limitado por MAX_SCALE.
    assert mudanca['nivel'] == pytest.approx(framing.MAX_SCALE)


def test_plan_sem_enfase_mantem_as_escalas_antigas():
    timeline = _timeline(40, [dict(start=10, end=13)])
    desligado = dict(ON, zoom_enfase=False)
    plano = framing.plan(timeline, dict(segments=[]), desligado,
                         _scenes('camera', 'camera'), palavras=_fala('Que porra!', 14))
    assert plano['scales'] == [1.0, 1.1] and plano['changes'] == [[], []]


def test_filtro_identico_quando_nao_ha_troca_interna():
    keeps = [_keep(0, 5), _keep(6, 10)]
    filtros = ['crop=1', '']
    sem_parametro = renderer._graph(keeps, .015, framing_filters=filtros)
    com_vazio = renderer._graph(keeps, .015, framing_filters=filtros,
                                video_pieces=[None, None])
    assert sem_parametro == com_vazio


def test_keep_com_enfase_divide_so_o_video_e_mantem_o_audio_inteiro():
    keeps = [_keep(0, 12)]
    filtros, pedacos = renderer._framing_pieces(
        keeps, [1.0], [[dict(inicio=2.0, fim=4.0, nivel=1.12, motivo='teste')]],
        [(.5, .4)], 1920, 1080, any_zoom=True)
    assert len(pedacos[0]) == 3
    assert pedacos[0][1]['filter'].startswith('crop=')
    grafo = renderer._graph(keeps, .015, origin=0, fps=30, framing_filters=filtros,
                            video_pieces=pedacos)
    assert grafo.count('atrim=') == 1
    assert grafo.count('[0:v:0]') == 3
    assert 'concat=n=3:v=1:a=0[v0]' in grafo
    # O áudio continua um trecho só, sem emenda nova.
    assert 'n=2:v=0:a=1' not in grafo


def test_carregar_prefere_o_verbatim_ao_transcript(tmp_path):
    pasta = tmp_path / 'job'
    (pasta / 'editorial').mkdir(parents=True)
    (pasta / 'editorial' / 'verbatim.json').write_text(
        json.dumps(dict(palavras=[dict(w='literal', s=0, e=.2), dict(w='fim!', s=.3, e=.5)])),
        encoding='utf-8')
    transcript = dict(segments=[dict(words=[dict(text='referencia', start=0, end=.4)])])
    assert enfase.carregar(pasta, transcript) == [
        dict(w='literal', s=0, e=.2), dict(w='fim!', s=.3, e=.5)]


def test_carregar_cai_no_transcript_sem_verbatim(tmp_path):
    transcript = dict(segments=[dict(words=[dict(text='referencia', start=0, end=.4)])])
    assert enfase.carregar(tmp_path / 'vazio', transcript) == [
        dict(w='referencia', s=0, e=.4)]


def test_previa_recebe_as_mesmas_trocas(jobs, ready, monkeypatch):
    from video_editor.editing import view
    job = ready(duration=20, segments=[
        dict(start=1, end=2, text='Primeira fala.',
             words=[dict(word='Primeira', start=1, end=1.5),
                    dict(word='fala.', start=1.5, end=2)]),
        dict(start=5, end=6.5, text='Sabe por quê?',
             words=[dict(word='Sabe', start=5, end=5.3),
                    dict(word='por', start=5.3, end=5.7),
                    dict(word='quê?', start=5.7, end=6.5)]),
    ])
    monkeypatch.setattr(framing, 'settings', lambda *a, **k: dict(
        enabled=False, scale=1.0, scene_aware=True, zoom_enfase=True))
    monkeypatch.setattr(framing, 'scenes', lambda *a, **k: dict(
        state='ok', scenes=[dict(kind='camera', x=.3, y=.2)]))
    keep = view(jobs, job['job_id'])['timeline']['keeps'][0]
    assert keep['enfase'] and keep['enfase'][0]['motivo'] == 'pergunta retórica'


def test_spec_liga_o_zoom_de_enfase_por_video(tmp_path):
    from video_editor.producao.spec import load_spec
    caminho = tmp_path / 'spec.json'
    caminho.write_text(json.dumps(dict(videos=[
        dict(nome='com', job='abc', zoom_enfase=True),
        dict(nome='sem', job='abc'),
    ])), encoding='utf-8')
    spec = load_spec(caminho)
    assert spec.videos[0].zoom_enfase is True
    assert spec.videos[1].zoom_enfase is False


def test_configuracao_do_export_leva_o_campo_para_o_snapshot(jobs, ready):
    from video_editor.export.renderer import DEFAULT_CONFIG
    from video_editor.export.service import Exports
    job = ready()
    exports = Exports(jobs, None, config=dict(DEFAULT_CONFIG))
    item = exports.request(job['job_id'], 0, enqueue=False,
                           config=dict(zoom_enfase=True))
    snapshot = jobs.read(job['job_id'], f"exports/{item['render_id']}/snapshot.json")
    assert snapshot['config']['zoom_enfase'] is True
    assert 'punch_in' in snapshot['config']


def test_relatorio_da_producao_lista_os_zooms_e_os_motivos():
    from video_editor.producao.relatorio import montar
    estado = dict(job='abc', etapas=dict(exportar=dict(resultado=dict(
        zoom_enfase=dict(habilitado=True, total=1, momentos=[
            dict(inicio=12.5, fim=14.0, nivel=1.12, motivo='número forte')])))))
    texto = montar('v', estado)
    assert '## Zoom de ênfase' in texto
    assert '1 zoom(s)' in texto and 'número forte' in texto


def test_producao_reconhece_export_com_e_sem_zoom(tmp_path):
    from video_editor.producao import core
    item = dict(directory=tmp_path, meta=dict(zoom_enfase=dict(habilitado=True)))
    assert core._zoom_do_export(item) is True
    pasta = tmp_path / 'snapshot'
    pasta.mkdir()
    (pasta / 'snapshot.json').write_text(
        json.dumps(dict(config=dict(zoom_enfase=False))), encoding='utf-8')
    assert core._zoom_do_export(dict(directory=pasta, meta={})) is False

