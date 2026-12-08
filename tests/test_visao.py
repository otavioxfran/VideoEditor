"""`cli.py visao`: sinais sintéticos, cache, backend, juiz e a junção gesto + frase.

Nada aqui abre vídeo: as séries de detecção são montadas à mão e o detector é
injetado, como manda a tarefa. Os tempos e frases são de exemplo, não de um job real.
"""
import pytest

from video_editor.auditoria import relatorio, run
from video_editor.timeline import build_timeline
from video_editor.tropecos import gestos as g
from video_editor.visao import juiz, sinais

PASSO = 1.0 / sinais.SAMPLE_FPS


def pontos(caixa=(.4, .2, .2, .3), yaw=0.0, boca_y=.75):
    x, y, w, h = caixa
    olho_d = [x + .3 * w, y + .4 * h]
    olho_e = [x + .7 * w, y + .4 * h]
    distancia = olho_e[0] - olho_d[0]
    meio = (olho_d[0] + olho_e[0]) / 2
    return [olho_d, olho_e, [meio + yaw * distancia, y + .55 * h],
            [x + .4 * w, y + boca_y * h], [x + .6 * w, y + boca_y * h]]


def amostra(t, caixa=(.4, .2, .2, .3), conf=.95, rosto=True, yaw=0.0, **extra):
    """Uma amostra de detecção; com `rosto=False` a caixa e os pontos somem."""
    base = dict(t=round(t, 3), rosto=rosto, conf=conf,
                caixa=list(caixa) if rosto else None, pontos=None)
    base['pontos'] = extra.pop('pontos', pontos(caixa, yaw) if rosto else None)
    base.update(extra)
    return base


def serie(*trechos, passo=PASSO):
    """Amostras contínuas: cada item é (n, kwargs) e n conta amostras."""
    saida, t = [], 0.0
    for n, kwargs in trechos:
        for _ in range(n):
            saida.append(amostra(t, **kwargs))
            t += passo
    return saida


# ---- sinais do YuNet ------------------------------------------------------


def test_so_mudanca_vira_sinal():
    constante = serie((20, {}))
    assert sinais.trechos_yunet(constante) == []


def test_rosto_encoberto_quando_os_pontos_somem():
    amostras = serie((12, {}), (8, dict(pontos=[[0.0, 0.0]] * 5)), (8, {}))
    achado, = sinais.trechos_yunet(amostras)
    assert achado['tipo'] == 'rosto encoberto'
    assert achado['inicio'] == pytest.approx(3.0)
    assert achado['duracao'] == pytest.approx(2.0)
    assert achado['camera'] is True


def test_rosto_sumiu_quando_a_caixa_desaparece():
    amostras = serie((12, {}), (8, dict(rosto=False)), (8, {}))
    achado, = sinais.trechos_yunet(amostras)
    assert achado['tipo'] == 'rosto sumiu' and achado['duracao'] == pytest.approx(2.0)


def test_confianca_baixa_com_rosto_em_quadro():
    amostras = serie((12, {}), (8, dict(conf=.65)), (8, {}))
    achado, = sinais.trechos_yunet(amostras)
    assert achado['tipo'] == 'confiança baixa' and achado['camera'] is True


def test_cabeca_virada_pelo_yaw_dos_cinco_pontos():
    amostras = serie((12, {}), (8, dict(yaw=.5)), (8, {}))
    achado, = sinais.trechos_yunet(amostras)
    assert achado['tipo'] == 'cabeça virada' and achado['duracao'] == pytest.approx(2.0)


def test_movimento_brusco_do_rosto():
    a = amostra(0.0, caixa=(.40, .2, .2, .3))
    b = amostra(PASSO, caixa=(.62, .2, .2, .3))
    c = amostra(2 * PASSO, caixa=(.62, .2, .2, .3))
    achado, = sinais.trechos_yunet([a, b, c])
    assert achado['tipo'] == 'movimento brusco'
    assert achado['inicio'] == pytest.approx(0.0)


def test_saiu_do_quadro_quando_o_rosto_encosta_na_borda():
    amostras = serie((12, {}), (8, dict(caixa=(.94, .3, .1, .2))), (8, {}))
    trechos = sinais.trechos_yunet(amostras)
    borda = [trecho for trecho in trechos if trecho['tipo'] == 'saiu do quadro']
    assert borda and borda[0]['duracao'] == pytest.approx(2.0) and borda[0]['camera']


def test_deteccao_globalmente_fraca_nao_vira_um_trecho_do_video_inteiro():
    # Pontos sempre inválidos: não há "antes normal", então não é gesto nenhum.
    amostras = serie((40, dict(pontos=[[0.0, 0.0]] * 5)))
    assert sinais.trechos_yunet(amostras) == []


# ---- sinais do MediaPipe e detector falso --------------------------------


def test_mediapipe_mao_no_rosto_piscada_e_bocejo():
    amostras = serie((8, dict(mao_no_rosto=True)), (8, dict(olho_fechado=True)),
                     (8, dict(boca_aberta=True)))
    tipos = {trecho['tipo'] for trecho in sinais.trechos_mediapipe(amostras)}
    assert tipos == {'mão no rosto', 'piscada longa', 'bocejo'}


def test_coletar_usa_detector_falso_e_quadros_injetados():
    class DetectorFalso:
        def amostrar(self, imagem):
            assert imagem is None
            return dict(rosto=False, conf=0.0, caixa=None, pontos=None)

    amostras = sinais.coletar('nao-existe.mp4', 'yunet',
                              quadros=lambda source: [(0.0, None), (0.25, None)],
                              detector=DetectorFalso())
    assert [item['t'] for item in amostras] == [0.0, 0.25]
    assert amostras[0]['rosto'] is False
    assert sinais.coletar('nao-existe.mp4', 'mediapipe',
                          quadros=lambda source: [(1.0, None)],
                          detector=DetectorFalso())[0]['t'] == 1.0


def test_trechos_de_escolhe_o_backend():
    amostras = serie((8, dict(mao_no_rosto=True)), (8, {}), (8, {}))
    assert 'mão no rosto' in {t['tipo'] for t in sinais.trechos_de(amostras, 'mediapipe')}
    assert 'mão no rosto' not in {t['tipo'] for t in sinais.trechos_de(amostras, 'yunet')}


# ---- escolha de backend e cache ------------------------------------------


def test_escolha_de_backend_cai_para_yunet_sem_mediapipe_ou_modelos():
    assert sinais.escolher_backend('yunet') == ('yunet', None)
    assert sinais.escolher_backend('mediapipe', importar=lambda: False) == (
        'yunet', 'mediapipe não está instalado')
    escolhido, motivo = sinais.escolher_backend('mediapipe', importar=lambda: True, modelos=False)
    assert escolhido == 'yunet' and 'modelos do MediaPipe' in motivo
    assert sinais.escolher_backend('mediapipe', importar=lambda: True, modelos=True) == (
        'mediapipe', None)


def test_escolha_de_backend_invalido():
    with pytest.raises(ValueError):
        sinais.escolher_backend('opencv')


def test_cache_por_fonte_backend_e_refazer(tmp_path):
    chamadas = []

    def coletor(source, backend):
        chamadas.append((source, backend))
        return serie((12, {}))

    cache = tmp_path / 'visual' / 'gestos.json'
    identidade = dict(path='raw.mp4', size=1, mtime_ns=2)
    primeiro = sinais.analisar('raw.mp4', identidade, cache, coletor=coletor)
    segundo = sinais.analisar('raw.mp4', identidade, cache, coletor=coletor)
    assert primeiro['state'] == segundo['state'] == 'ok'
    assert segundo['samples'] == primeiro['samples']
    assert len(chamadas) == 1
    sinais.analisar('raw.mp4', dict(identidade, mtime_ns=3), cache, coletor=coletor)
    assert len(chamadas) == 2
    sinais.analisar('raw.mp4', dict(identidade, mtime_ns=3), cache, refazer=True, coletor=coletor)
    assert len(chamadas) == 3


def test_falha_na_coleta_nao_grava_cache(tmp_path):
    def coletor(source, backend):
        raise RuntimeError('ffmpeg falhou')

    cache = tmp_path / 'visual' / 'gestos.json'
    valor = sinais.analisar('raw.mp4', dict(path='raw.mp4'), cache, coletor=coletor)
    assert valor['state'] == 'failed' and 'ffmpeg' in valor['reason']
    assert not cache.exists()


# ---- juiz opcional --------------------------------------------------------


def test_juiz_nenhum_nao_chama_nada(monkeypatch):
    def proibido(*args, **kwargs):
        raise AssertionError('o juiz desligado não pode rodar')

    monkeypatch.setattr(juiz, '_rodar', proibido)
    assert juiz.julgar([], 'A mão encosta no rosto?') == dict(
        ok=False, motivo='juiz desligado', backend='nenhum')


def test_juiz_smolvlm_sem_modelo_local_cai_para_nenhum(monkeypatch):
    monkeypatch.setattr(juiz, 'modelo_local', lambda: False)
    valor = juiz.julgar([], 'A mão encosta no rosto?', backend='smolvlm')
    assert valor['ok'] is False and valor['backend'] == 'nenhum'
    assert 'cache local' in valor['motivo']
    assert juiz.escolher_backend('smolvlm', disponivel=True,
                                 python='C:/nao/existe/python.exe')[0] == 'nenhum'


def test_juiz_interpreta_resposta_curta():
    assert juiz._sim('Sim, a mão está no rosto.') is True
    assert juiz._sim('não há gesto') is False
    assert juiz._sim('') is False


# ---- junção gesto + frase sem fim ----------------------------------------


def falas():
    return g.palavras_de([
        dict(w='Primeira', s=0.0, e=.4), dict(w='frase.', s=.4, e=1.0),
        dict(w='e', s=1.2, e=1.3), dict(w='a', s=1.3, e=1.4),
        dict(w='segunda', s=1.4, e=1.9), dict(w='ideia', s=1.9, e=2.5),
        dict(w='Outra', s=4.0, e=4.3), dict(w='coisa.', s=4.3, e=4.8),
    ])


def test_gesto_com_frase_sem_fim_vira_sugestao():
    trechos = [dict(inicio=2.6, fim=3.4, duracao=.8, tipo='rosto encoberto', camera=True)]
    sugestao, = g.juntar(trechos, falas())
    assert sugestao['inicio'] == pytest.approx(1.2)
    assert sugestao['fim'] == pytest.approx(3.4)
    assert sugestao['frase'] == 'e a segunda ideia'
    assert sugestao['sinais'] == ['rosto encoberto']
    assert 'sem fim' in sugestao['motivo']


def test_corte_nunca_pega_palavra_da_frase_seguinte():
    trechos = [dict(inicio=2.4, fim=4.4, duracao=2.0, tipo='movimento brusco', camera=True)]
    sugestao, = g.juntar(trechos, falas())
    assert sugestao['fim'] == pytest.approx(4.0 - g.MARGEM_FIM)
    assert sugestao['fim'] < 4.0


def test_gesto_no_meio_da_pausa_da_frase_sem_fim_conta():
    palavras = g.palavras_de([
        dict(w='Ele', s=0.0, e=.3), dict(w='parou', s=.3, e=.8),
        dict(w='aqui', s=.8, e=1.5),
        dict(w='Depois', s=6.0, e=6.4), dict(w='voltou.', s=6.4, e=7.0),
    ])
    sugestao, = g.juntar(
        [dict(inicio=3.4, fim=4.2, duracao=.8, tipo='cabeça virada', camera=True)], palavras)
    assert sugestao['inicio'] == pytest.approx(0.0)
    assert sugestao['fim'] == pytest.approx(4.2)
    # gesto depois da palavra seguinte não é o gesto que travou a frase
    assert g.juntar(
        [dict(inicio=6.6, fim=7.4, duracao=.8, tipo='cabeça virada', camera=True)], palavras) == []


def test_evento_do_transcritor_nao_separa_a_frase_da_pausa():
    palavras = g.palavras_de([
        dict(w='Ele', s=0.0, e=.3), dict(w='parou', s=.3, e=.8),
        dict(w='aqui', s=.8, e=1.5),
        dict(w='[ruído]', s=3.0, e=3.02, evento=True),
        dict(w='Depois', s=6.0, e=6.4), dict(w='voltou.', s=6.4, e=7.0),
    ])
    assert [palavra['texto'] for palavra in palavras] == ['Ele', 'parou', 'aqui', 'Depois', 'voltou.']
    sugestao, = g.juntar(
        [dict(inicio=3.4, fim=4.2, duracao=.8, tipo='cabeça virada', camera=True)], palavras)
    assert sugestao['inicio'] == pytest.approx(0.0) and sugestao['fim'] == pytest.approx(4.2)


def test_gesto_curto_ou_fora_de_camera_nao_sugere():
    curto = [dict(inicio=2.6, fim=3.1, duracao=.5, tipo='rosto encoberto', camera=True)]
    fora = [dict(inicio=2.6, fim=3.4, duracao=.8, tipo='rosto encoberto', camera=False)]
    assert g.juntar(curto, falas()) == []
    assert g.juntar(fora, falas()) == []


def test_frase_com_pontuacao_ou_pausa_curta_nao_sugere():
    completa = g.palavras_de([
        dict(w='Frase', s=0.0, e=.4), dict(w='completa.', s=.4, e=1.0),
        dict(w='Outra', s=1.3, e=1.6),
    ])
    gesto = [dict(inicio=1.0, fim=1.8, duracao=.8, tipo='rosto encoberto', camera=True)]
    assert g.juntar(gesto, completa) == []


def test_recomeco_da_frase_entra_como_frase_sem_fim():
    repetida = g.palavras_de([
        dict(w='A', s=0.0, e=.2), dict(w='lei', s=.2, e=.5), dict(w='muda', s=.5, e=.8),
        dict(w='A', s=1.3, e=1.5), dict(w='lei', s=1.5, e=1.8),
        dict(w='muda', s=1.8, e=2.1), dict(w='tudo.', s=2.1, e=2.5),
    ])
    trechos = [dict(inicio=.5, fim=1.2, duracao=.7, tipo='cabeça virada', camera=True)]
    sugestao, = g.juntar(trechos, repetida)
    assert sugestao['inicio'] == pytest.approx(0.0)
    assert sugestao['fim'] == pytest.approx(1.2)
    assert 'recomeço' in sugestao['motivo']


def test_sugestao_para_no_fim_do_trecho_mantido():
    timeline = build_timeline(10, [dict(start=3.0, end=4.0)])
    trechos = [dict(inicio=2.6, fim=3.5, duracao=.9, tipo='rosto encoberto', camera=True)]
    sugestao, = g.juntar(trechos, falas(), timeline)
    assert sugestao['fim'] == pytest.approx(3.0)
    assert sugestao['final_inicio'] == pytest.approx(1.2)
    assert sugestao['final_fim'] == pytest.approx(3.0)


def test_sugerir_grava_o_arquivo_do_job(jobs, ready, monkeypatch):
    job = ready(duration=10)
    job_id = job['job_id']
    jobs.write(job_id, 'editorial/verbatim.json', dict(palavras=[
        dict(w='Primeira', s=0.0, e=.4, corte=False),
        dict(w='frase.', s=.4, e=1.0, corte=False),
        dict(w='e', s=1.2, e=1.3, corte=False),
        dict(w='a', s=1.3, e=1.4, corte=False),
        dict(w='segunda', s=1.4, e=1.9, corte=False),
        dict(w='ideia', s=1.9, e=2.5, corte=False),
        dict(w='Outra', s=4.0, e=4.3, corte=False),
    ]))
    monkeypatch.setattr(sinais, 'analisar', lambda *a, **k: dict(
        state='ok', backend='yunet', trechos=[
            dict(inicio=2.6, fim=3.4, duracao=.8, tipo='rosto encoberto',
                 camera=True, detalhe='teste')]))
    plano = g.sugerir(jobs, job_id, log=lambda *_: None)
    assert plano['estado'] == 'ok' and plano['resumo']['sugestoes'] == 1
    assert plano['fonte_palavras'] == 'editorial/verbatim.json'
    gravado = jobs.read(job_id, g.ARQUIVO)
    assert gravado['sugestoes'][0]['inicio'] == pytest.approx(1.2)
    assert set(gravado['sugestoes'][0]) >= {'inicio', 'fim', 'sinais', 'frase', 'motivo'}
    assert 'nada aplicado' in g.texto_resumo(plano)


# ---- auditoria: seção Gestos ---------------------------------------------


def test_gestos_no_final_mapeia_tempo_e_tria():
    timeline = build_timeline(20, [dict(start=5, end=8)])
    trechos = [
        dict(inicio=1.0, fim=2.0, duracao=1.0, tipo='rosto encoberto', camera=True, detalhe=''),
        dict(inicio=6.0, fim=7.0, duracao=1.0, tipo='cabeça virada', camera=True, detalhe=''),
        dict(inicio=9.0, fim=9.5, duracao=.5, tipo='movimento brusco', camera=False, detalhe=''),
        dict(inicio=10.0, fim=10.4, duracao=.4, tipo='confiança baixa', camera=True, detalhe=''),
    ]
    itens = run.gestos_no_final(trechos, timeline, offset=2.0)
    assert [item['t'] for item in itens] == [3.0, 8.0, 9.0]
    assert [item['status'] for item in itens] == ['confirmado', 'descartado', 'descartado']
    assert itens[1]['motivo'] == 'fora de cena câmera'
    assert 'mínimo' in itens[2]['motivo']


def test_relatorio_mostra_gestos_e_descartados(tmp_path):
    r = dict(nome='v', video=tmp_path / 'v.mp4', duracao=61.0, job_id='j', export_id=None,
             revisao=1, offset=0.0, avisos=[])
    md = relatorio.montar(dict(
        resolvido=r, pulado={}, gerado_em='hoje', segundos=1,
        gestos=[
            dict(t=65.0, tipo='rosto encoberto', dur=1.2, detalhe='mão no rosto',
                 status='confirmado', motivo='gesto em cena câmera'),
            dict(t=70.0, tipo='cabeça virada', dur=0.3, detalhe='',
                 status='descartado', motivo='gesto mais curto que o mínimo'),
        ]))
    assert '## 8. Gestos' in md
    assert '| 1:05.0 | rosto encoberto | 1.20 s | mão no rosto |' in md
    assert 'Descartados pela triagem (1)' in md
    assert 'gesto mais curto que o mínimo' in md


def test_relatorio_mostra_gestos_pulados(tmp_path):
    r = dict(nome='v', video=tmp_path / 'v.mp4', duracao=61.0, job_id='j', export_id=None,
             revisao=1, offset=0.0, avisos=[])
    md = relatorio.montar(dict(resolvido=r, pulado=dict(gestos='pulado (--pular gestos)'),
                               gerado_em='hoje', segundos=1))
    assert '_Não rodou: pulado (--pular gestos)._'


def test_gesto_curto_de_fala_so_conta_se_cair_em_frase_sem_fim():
    timeline = build_timeline(30, [])
    trechos = [
        dict(inicio=2.0, fim=2.8, duracao=.8, tipo='movimento brusco', camera=True, detalhe=''),
        dict(inicio=6.0, fim=6.8, duracao=.8, tipo='cabeça virada', camera=True, detalhe=''),
        dict(inicio=10.0, fim=12.0, duracao=2.0, tipo='cabeça virada', camera=True, detalhe=''),
    ]
    itens = run.gestos_no_final(trechos, timeline, offset=0.0, sugestoes=[(5.5, 6.5)])
    assert [i['status'] for i in itens] == ['descartado', 'confirmado', 'confirmado']
    assert 'curto' in itens[0]['motivo'] and 'frase sem fim' in itens[1]['motivo']
