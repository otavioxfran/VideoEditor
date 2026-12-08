"""Triagem dos alertas: cada regra com dados sintéticos, a degradação e a contagem da publicação."""
import json

import numpy as np
import pytest

from video_editor.auditoria import relatorio, triagem
from video_editor.publicacao import core as publicacao_core
from video_editor.timeline import build_timeline


def palavras(pares):
    """[(texto, início, fim)] -> palavras do transcritor."""
    return [dict(w=texto, s=float(inicio), e=float(fim),
                 corte=texto.rstrip().endswith('-')) for texto, inicio, fim in pares]


def sequencia(texto, inicio=0.0, passo=0.3, duracao=0.22):
    return palavras([(w, inicio + i * passo, inicio + i * passo + duracao)
                     for i, w in enumerate(texto.split())])


def ctx(palavras_final=(), **extra):
    base = dict(timeline=build_timeline(600.0, []), offset=0.0, emendas=[],
                gravacao=[], referencia=[], palavras_final=list(palavras_final),
                voz=None, hop=0.01, falados=[], planos={}, rostos={})
    base.update(extra)
    return base


# ---- caso 1: repetição que não existe na gravação --------------------------

def test_repeticao_inventada_pelo_transcritor_e_descartada():
    final = sequencia('Claro Claro que sim')
    item = dict(tipo='repetição', t=0.0, texto='Claro Claro', contexto='Claro Claro que sim')
    gravacao = sequencia('claro que sim', passo=0.3)
    status, motivo = triagem.triar_repeticao(item, ctx(final, gravacao=gravacao))
    assert status == triagem.DESCARTADO and 'uma vez só' in motivo


def test_repeticao_que_existe_na_gravacao_continua_confirmada():
    final = sequencia('mesmo mesmo falei isso')
    item = dict(tipo='repetição', t=0.0, texto='mesmo mesmo', contexto='mesmo mesmo falei')
    gravacao = sequencia('mesmo mesmo falei isso')
    status, motivo = triagem.triar_repeticao(item, ctx(final, gravacao=gravacao))
    assert status == triagem.CONFIRMADO and 'gravação também repete' in motivo


def test_repeticao_com_emenda_entre_as_ocorrencias_e_confirmada():
    final = palavras([('Claro', 0.0, 0.3), ('Claro', 0.7, 1.0), ('que', 1.0, 1.3)])
    item = dict(tipo='repetição', t=0.0, texto='Claro Claro', contexto='Claro Claro que')
    status, motivo = triagem.triar_repeticao(item, ctx(final, emendas=[0.5],
                                                       gravacao=sequencia('claro que')))
    assert status == triagem.CONFIRMADO and 'emenda' in motivo


# ---- caso 2: lista dita de propósito --------------------------------------

def test_enumeração_com_final_diferente_e_descartada():
    prefixo = 'a gente vai falar do item'
    final = sequencia(f'{prefixo} alfa {prefixo} beta {prefixo} gama')
    item = dict(tipo='frase repetida', t=0.0, t2=0.3 * 7, texto=prefixo, palavras=6,
                contexto='')
    status, motivo = triagem.triar_repeticao(item, ctx(final, gravacao=sequencia('nada aqui')))
    assert status == triagem.DESCARTADO and 'lista' in motivo


# ---- caso 3: anadiplose ---------------------------------------------------

def test_anadiplose_e_descartada():
    final = sequencia('quem decide aqui. Quem decide aqui sou eu')
    item = dict(tipo='frase repetida', t=0.0, t2=0.3 * 3, texto='quem decide aqui', palavras=3,
                contexto='')
    status, motivo = triagem.triar_repeticao(item, ctx(final, gravacao=sequencia('nada aqui')))
    assert status == triagem.DESCARTADO and 'ênfase' in motivo


# ---- caso 4: pulo de rosto que é zoom planejado ---------------------------

def test_pulo_de_rosto_planejado_e_descartado():
    item = dict(tipo='pulo de rosto', t=5.0, detalhe='')
    status, motivo = triagem.triar_pulo_rosto(item, ctx(planos={5.0: (1.0, 1.1)}))
    assert status == triagem.DESCARTADO and 'planejada' in motivo
    # o zoom também pode voltar (1,1 -> 1,0)
    status, _ = triagem.triar_pulo_rosto(item, ctx(planos={5.0: (1.1, 1.0)}))
    assert status == triagem.DESCARTADO


def test_pulo_de_rosto_medido_no_final():
    item = dict(tipo='pulo de rosto', t=5.0, detalhe='')
    assert triagem.triar_pulo_rosto(item, ctx(rostos={5.0: (0.20, 0.22)}))[0] == triagem.DESCARTADO
    status, motivo = triagem.triar_pulo_rosto(item, ctx(rostos={5.0: (0.20, 0.20)}))
    assert status == triagem.CONFIRMADO and 'sem troca' in motivo
    status, motivo = triagem.triar_pulo_rosto(item, ctx())
    assert status == triagem.INCERTO and 'medir' in motivo


# ---- emendas: só é problema se cortar palavra no final --------------------

def test_emenda_em_silencio_da_gravacao_e_descartada():
    item = dict(t=5.0, problemas=['corta palavra antes do corte'], fonte=[10.0, 11.0],
                pausa_antes=0.0, pausa_depois=0.0, removido=1.0)
    status, motivo = triagem.triar_emenda(
        item, ctx(gravacao=palavras([('antes', 8.0, 9.0), ('depois', 12.0, 13.0)]),
                  palavras_final=sequencia('antes depois')))
    assert status == triagem.DESCARTADO and 'silêncio' in motivo


def test_emenda_que_corta_palavra_no_final_e_confirmada():
    item = dict(t=5.0, problemas=['corta palavra depois do corte'], fonte=[10.0, 11.0],
                pausa_antes=0.0, pausa_depois=0.0, removido=1.0)
    final = palavras([('ela', 4.7, 5.0), ('me-', 5.0, 5.1)])
    status, motivo = triagem.triar_emenda(
        item, ctx(gravacao=palavras([('melhor', 9.9, 10.8)]), palavras_final=final))
    assert status == triagem.CONFIRMADO and 'corta a palavra' in motivo


def test_emenda_com_palavra_inteira_no_final_e_descartada():
    item = dict(t=5.0, problemas=['corta palavra antes do corte'], fonte=[10.0, 11.0],
                pausa_antes=0.0, pausa_depois=0.0, removido=1.0)
    final = palavras([('gosto', 4.5, 4.95), ('cada', 5.0, 5.3)])
    status, motivo = triagem.triar_emenda(
        item, ctx(gravacao=palavras([('gosto', 9.8, 10.4)]), palavras_final=final))
    assert status == triagem.DESCARTADO and 'inteiras' in motivo


# ---- caso 5: voz sem palavra que tem palavra ------------------------------
def test_voz_sem_palavra_com_palavra_na_gravação_e_descartada():
    item = dict(t=1.0, dur=0.4)
    voz = np.ones(1000, bool)
    status, motivo = triagem.triar_voz_sem_palavra(
        item, ctx(gravacao=palavras([('oi', 0.8, 1.5)]), voz=voz))
    assert status == triagem.DESCARTADO and 'palavra' in motivo


def test_voz_sem_palavra_sem_palavra_na_gravação_continua():
    item = dict(t=1.0, dur=0.4)
    voz = np.ones(1000, bool)
    status, motivo = triagem.triar_voz_sem_palavra(
        item, ctx(gravacao=palavras([('oi', 4.0, 4.5)]), voz=voz))
    assert status == triagem.CONFIRMADO


# ---- caso 6: número da tela também falado --------------------------------

def test_numero_da_tela_também_falado_e_descartado():
    item = dict(t=10.0, t_fala=11.0, valor_tela=82.0, valor_fala=72.0, tela='82%', fala='72%')
    falados = [(82.0, 12.0, 'oitenta e dois'), (72.0, 11.0, 'setenta e dois')]
    status, motivo = triagem.triar_numero(item, ctx(falados=falados))
    assert status == triagem.DESCARTADO and 'falado' in motivo


def test_numero_da_tela_que_ninguem_falou_continua():
    item = dict(t=10.0, t_fala=11.0, valor_tela=82.0, valor_fala=72.0, tela='82%', fala='72%')
    status, _ = triagem.triar_numero(item, ctx(falados=[(72.0, 11.0, 'setenta e dois')]))
    assert status == triagem.CONFIRMADO


# ---- marcação, degradação e resumo ---------------------------------------

def _d():
    return dict(
        alarmes_visuais=[dict(tipo='pulo de rosto', t=5.0, detalhe=''),
                         dict(tipo='flash', t=3.0, detalhe='')],
        emendas=[dict(t=1.0, problemas=['buraco'], pausa_antes=0.1, pausa_depois=0.9,
                      removido=2.0, fonte=[1.0, 3.0]),
                 dict(t=2.0, problemas=[], pausa_antes=0.1, pausa_depois=0.1,
                      removido=1.0, fonte=[2.0, 3.0])],
        tropecos=[dict(tipo='repetição', t=0.0, texto='eu eu', contexto='eu eu')],
        frases_repetidas=[],
        sons_sem_palavra_inteiro=[dict(t=1.0, dur=0.6)],
        numeros=[], espelhado=[], fragmentos=[], fala_removida=[],
    )


def test_marcar_pula_os_itens_sem_regra_e_conta_o_resumo():
    d = _d()
    total = triagem.marcar(d, ctx(palavras_final=sequencia('eu eu falei'),
                                  gravacao=sequencia('eu falei isso'),
                                  planos={5.0: (1.0, 1.1)}, voz=np.ones(1000, bool)))
    assert d['alarmes_visuais'][0]['status'] == triagem.DESCARTADO
    assert d['alarmes_visuais'][1]['status'] == triagem.INCERTO
    assert d['tropecos'][0]['status'] == triagem.DESCARTADO
    assert total[triagem.DESCARTADO] == 2 and total[triagem.INCERTO] == 3
    resumo = {linha['item']: linha for linha in triagem.resumo(d)}
    assert resumo['Alarmes visuais'] == dict(item='Alarmes visuais', a_revisar=1, descartados=1)
    # a emenda sem problema não entra na conta do resumo
    assert resumo['Emendas com problema']['a_revisar'] == 1


def test_sem_verbatim_nem_transcript_tudo_fica_incerto_e_avisa():
    d = _d()
    avisos = []
    total = triagem.marcar(d, ctx(), log=avisos.append)
    assert total[triagem.DESCARTADO] == 0
    assert total[triagem.INCERTO] == 6
    assert any(item.get('status') == triagem.INCERTO for item in d['alarmes_visuais'])
    assert any('sem verbatim/transcript' in aviso for aviso in avisos)


def test_referencia_sozinha_basta_para_conferir():
    d = _d()
    triagem.marcar(d, ctx(palavras_final=sequencia('eu eu falei'),
                          referencia=sequencia('eu falei')))
    assert d['tropecos'][0]['status'] == triagem.DESCARTADO
    assert 'uma vez só' in d['tropecos'][0]['motivo']


def test_degradar_marca_tudo_incerto():
    d = _d()
    triagem.degradar(d, motivo='triagem não rodou (erro)')
    assert all(item['motivo'] == 'triagem não rodou (erro)'
               for chave, _ in triagem.CATEGORIAS for item in d.get(chave) or [])


# ---- relatório -----------------------------------------------------------

def test_relatorio_mostra_a_revisar_primeiro_e_descartados_recolhidos():
    r = dict(nome='v', video='v.mp4', duracao=61.0, job_id='j', export_id=None, revisao=1,
             offset=0.0, avisos=[])
    d = dict(resolvido=r, pulado={}, gerado_em='hoje', segundos=1,
             alarmes_visuais=[dict(tipo='pulo de rosto', t=5.0, detalhe='', status='descartado',
                                   motivo='troca de enquadramento planejada'),
                              dict(tipo='flash', t=3.0, detalhe='', status='incerto',
                                   motivo='sem regra automática para este item')])
    md = relatorio.montar(d)
    assert '| Item | A revisar | Descartados |' in md
    assert md.index('| 0:03.0 | flash') < md.index('<details>')
    assert 'troca de enquadramento planejada' in md
    assert '| 0:05.0 | pulo de rosto |  |  |' not in md.split('<details>')[0]


# ---- publicação ----------------------------------------------------------

def _estado(itens_json=None, contagens=None):
    artefatos = dict(contagens=contagens or {})
    if itens_json is not None:
        artefatos['itens_json'] = str(itens_json)
    return dict(etapas=dict(auditar=dict(status='ok', resultado=dict(contagens=contagens or {}),
                                         artefatos=artefatos)))


def test_publicacao_conta_so_os_a_revisar_do_json(tmp_path):
    caminho = tmp_path / 'v-auditoria.json'
    caminho.write_text(json.dumps(dict(resumo=[
        dict(item='Alarmes visuais', a_revisar=2, descartados=10),
        dict(item='Tropeços (palavra)', a_revisar=0, descartados=8),
    ])), encoding='utf-8')
    estado = _estado(itens_json=caminho, contagens={'Alarmes visuais': '12'})
    assert publicacao_core._alertas_auditoria(estado) == [('Alarmes visuais', 2)]


def test_publicacao_sem_json_mantem_as_contagens_antigas(tmp_path):
    estado = _estado(contagens={'Alarmes visuais': '12'})
    assert publicacao_core._alertas_auditoria(estado) == [('Alarmes visuais', 12)]


def test_publicacao_acha_o_json_ao_lado_do_relatorio(tmp_path):
    caminho = tmp_path / 'v-auditoria.json'
    caminho.write_text(json.dumps(dict(resumo=[
        dict(item='Alarmes visuais', a_revisar=2, descartados=10),
    ])), encoding='utf-8')
    (tmp_path / 'v-auditoria.md').write_text('# Auditoria\n', encoding='utf-8')
    estado = dict(etapas=dict(auditar=dict(
        status='ok', resultado=dict(contagens={'Alarmes visuais': '12'}),
        artefatos=dict(relatorio=str(tmp_path / 'v-auditoria.md')),
    )))
    assert publicacao_core._alertas_auditoria(estado) == [('Alarmes visuais', 2)]


def test_publicacao_com_json_ilegivel_cai_nas_contagens(tmp_path):
    caminho = tmp_path / 'v-auditoria.json'
    caminho.write_text('não é json', encoding='utf-8')
    estado = _estado(itens_json=caminho, contagens={'Alarmes visuais': '5'})
    assert publicacao_core._alertas_auditoria(estado) == [('Alarmes visuais', 5)]


def test_fala_removida_e_so_informativa():
    from video_editor.auditoria import triagem
    status, motivo = triagem._regra(dict(t=10.0, dur=1.5), 'fala_removida', {})
    assert status == triagem.DESCARTADO and 'informativo' in motivo


def test_gestos_entram_no_resumo_e_mantem_a_triagem_da_visao():
    from video_editor.auditoria import triagem
    d = dict(gestos=[dict(t=1.0, dur=1.2, tipo='cabeça virada', status=triagem.CONFIRMADO, motivo='m'),
                     dict(t=5.0, dur=0.3, tipo='cabeça virada', status=triagem.DESCARTADO, motivo='curto')])
    triagem.marcar(d, dict(gravacao=[dict(text='a', start=0, end=1)]))
    assert [g['status'] for g in d['gestos']] == [triagem.CONFIRMADO, triagem.DESCARTADO]
    linha = [r for r in triagem.resumo(d) if r['item'].startswith('Gestos')][0]
    assert linha['a_revisar'] == 1 and linha['descartados'] == 1


def test_jump_cut_pequeno_e_muleta_longe_de_emenda_sao_descartados():
    from video_editor.auditoria import triagem
    ctx = dict(emendas=[50.0], planos={}, rostos={10.0: (100, 100), 20.0: (100, 100)})
    pequeno = dict(tipo='pulo de rosto', t=10.0, detalhe='salto 0.08, diff 25')
    grande = dict(tipo='pulo de rosto', t=20.0, detalhe='salto 0.40, diff 25')
    assert triagem._regra(pequeno, 'alarmes_visuais', ctx)[0] == triagem.DESCARTADO
    assert triagem._regra(grande, 'alarmes_visuais', ctx)[0] == triagem.CONFIRMADO
    assert triagem._regra(dict(tipo='muleta', t=30.0), 'tropecos', ctx)[0] == triagem.DESCARTADO
    assert triagem._regra(dict(tipo='muleta', t=50.2), 'tropecos', ctx)[0] == triagem.CONFIRMADO
    assert triagem._regra(dict(tipo='palavra cortada', t=49.9), 'tropecos', ctx)[0] == triagem.CONFIRMADO
    assert triagem._regra(dict(tipo='palavra cortada', t=10.0), 'tropecos', ctx)[0] == triagem.INCERTO
