"""Prévia única: coleta tolerante, numeração, clipes, HTML e aplicação."""
import json
import subprocess
from pathlib import Path

import pytest

from video_editor import media
from video_editor.previa import aplicar, clipes, coletar, montar, pagina
from video_editor.previa.aplicar import expandir_numeros
from video_editor.producao.spec import load_spec


def _spec(tmp_path, jobs, out, nome='v'):
    dados = {
        'jobs': str(jobs.root),
        'out': str(out),
        'videos': [{'nome': nome, 'job': jobs.list()[0]['job_id']}],
    }
    caminho = tmp_path / 'spec.json'
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    return load_spec(caminho), caminho


def _item(numero, tipo='sugestao', acao='nao_aplicar', inicio=1.0, fim=2.0,
          texto=None):
    return dict(
        n=numero, tipo=tipo, origem='teste', inicio_fonte=inicio, fim_fonte=fim,
        final_t=inicio, texto=texto or f'texto {numero}', motivo='motivo',
        acao_padrao=acao, dados={}, clipe=f'clipes/{numero}.mp4', miniatura=None,
    )


def test_coleta_sem_fontes_nao_quebra(tmp_path, jobs, ready):
    job = ready()
    out = tmp_path / 'out'
    out.mkdir()
    spec, _caminho = _spec(tmp_path, jobs, out)
    dados = coletar(spec, spec.videos[0], out=out, jobs_dir=spec.jobs_dir())
    assert dados['itens'] == []
    assert dados['fontes']['tropecos'] == 'ausente'
    assert dados['fontes']['sugestoes'] == 'ausente'
    assert dados['job'] == job['job_id']


def test_coleta_normaliza_todas_as_fontes_com_numeracao_estavel(tmp_path, jobs, ready):
    job = ready(duration=30)
    jid = job['job_id']
    jobs.write(jid, 'editorial/sugestoes.json', {
        'sugestoes': [dict(inicio=1.0, fim=2.0, tipo='digressao',
                           texto='sugestão', motivo='fora do roteiro', confianca=0.7)],
    })
    edit = jobs.read(jid, 'edit.json')
    edit['cuts'] = [dict(start=10.0, end=11.0)]
    jobs.write(jid, 'edit.json', edit)
    jobs.write(jid, 'editorial/tropecos.json', {
        'revisao': 1,
        'propostos': [dict(inicio=10.0, fim=11.0, aceito=True, tipo='voz sem palavra',
                           texto='hmm', motivo='aceito pela verificação')],
    })
    jobs.write(jid, 'editorial/gestos.json', {
        'sugestoes': [dict(inicio=16.0, fim=17.0, frase='frase sem fim',
                           motivo='mão no rosto', sinais=['mao_no_rosto'])],
    })
    out = tmp_path / 'out'
    out.mkdir()
    (out / 'v-imagens.json').write_text(json.dumps({
        'aplicadas': [dict(kind='overlay', inicio=3.0, fim=4.0, termo='aplicada',
                           arquivo='a.png', motivo='ok')],
        'para_revisar': [dict(kind='overlay', inicio=5.0, fim=6.0, termo='revisar',
                              arquivo='b.png', motivo='pessoa')],
        'descartadas': [dict(kind='overlay', inicio=7.0, fim=8.0, termo='fora',
                             arquivo='c.png', motivo='fora da janela')],
        'textos': [dict(inicio=9.0, fim=9.5, texto='texto', motivo='ênfase')],
    }), encoding='utf-8')
    (out / 'auditoria').mkdir()
    (out / 'auditoria' / 'v-auditoria.json').write_text(json.dumps({
        'categorias': {
            'tropecos': [
                dict(t=5.0, texto='confirmado', status='confirmado', motivo='m'),
                dict(t=6.0, texto='descartado', status='descartado', motivo='n'),
            ],
        },
    }, ensure_ascii=False), encoding='utf-8')
    export = jobs.directory(jid) / 'exports' / 'abc'
    export.mkdir(parents=True)
    (export / 'export.json').write_text(json.dumps({
        'state': 'complete', 'revision': edit['revision'], 'created_at': '2026-01-01',
        'zoom_enfase': dict(habilitado=True, momentos=[
            dict(inicio=4.0, fim=5.0, nivel=2, motivo='pergunta'),
        ]),
    }, ensure_ascii=False), encoding='utf-8')

    spec, _caminho = _spec(tmp_path, jobs, out)
    dados = coletar(spec, spec.videos[0], out=out, jobs_dir=spec.jobs_dir())
    tipos = [item['tipo'] for item in dados['itens']]
    assert {'sugestao', 'tropeco', 'gesto', 'imagem', 'texto', 'zoom', 'auditoria'} <= set(tipos)
    assert len([item for item in dados['itens'] if item['tipo'] == 'auditoria']) == 1
    assert dados['itens'][0]['n'] == 1
    assert [item['n'] for item in dados['itens']] == list(
        range(1, len(dados['itens']) + 1)
    )
    tropeco = next(item for item in dados['itens'] if item['tipo'] == 'tropeco')
    assert tropeco['acao_padrao'] == 'aplicar'
    revisar = next(item for item in dados['itens']
                   if (item.get('dados') or {}).get('termo') == 'revisar')
    assert revisar['acao_padrao'] == 'nao_aplicar'
    aplicada = next(item for item in dados['itens']
                    if (item.get('dados') or {}).get('termo') == 'aplicada')
    assert aplicada['acao_padrao'] == 'aplicar'

    outra = coletar(spec, spec.videos[0], out=out, jobs_dir=spec.jobs_dir())
    assert [(item['n'], item['tipo'], item['inicio_fonte'], item['texto'])
            for item in dados['itens']] == [
        (item['n'], item['tipo'], item['inicio_fonte'], item['texto'])
        for item in outra['itens']
    ]


def test_segmentos_antes_depois_respeitam_os_keeps():
    keeps = [(0.0, 10.0), (11.0, 20.0)]
    item = dict(n=1, tipo='tropeco', acao_padrao='aplicar',
                inicio_fonte=10.0, fim_fonte=11.0)
    antes, depois, caixa = clipes.segmentos_do_item(item, keeps, 20.0)
    assert caixa == (8.0, 13.0)
    assert antes == [(8.0, 10.0), (11.0, 13.0)]
    assert depois == [(8.0, 13.0)]

    completo = [(0.0, 20.0)]
    sugestao = dict(item, acao_padrao='nao_aplicar')
    antes, depois, _caixa = clipes.segmentos_do_item(sugestao, completo, 20.0)
    assert antes == [(8.0, 13.0)]
    assert depois == [(8.0, 10.0), (11.0, 13.0)]


def test_comando_do_clipe_usa_trim_concat_nvenc_e_aac_48k(tmp_path):
    comando = clipes.montar_comando_clipe(
        'gravação.mp4', [(10.0, 12.0)], [(10.0, 11.0)],
        str(tmp_path / 'clipe.mp4'), str(tmp_path / 'faixa.png'),
        codec='h264_nvenc',
    )
    texto = ' '.join(comando)
    assert 'trim=start=' in texto and 'atrim=start=' in texto
    assert 'concat=n=3:v=1:a=1' in texto
    assert '-cq 28' in texto
    assert '-ar 48000' in texto
    assert comando[-1] == str(tmp_path / 'clipe.mp4')


def test_pagina_tem_todos_os_itens_e_os_comandos(tmp_path):
    dados = dict(videos=[dict(nome='v', job='abc', revisao=3, itens=[
        _item(1, texto='<b>um</b>'),
        _item(2, tipo='tropeco', acao='aplicar', inicio=10.0, fim=11.0),
        _item(3, tipo='auditoria'),
    ])])
    destino = pagina.escrever_pagina(
        tmp_path / 'previa.html', dados, spec_path='C:/spec.json'
    )
    html = destino.read_text(encoding='utf-8')
    assert 'id="item-1"' in html and 'id="item-2"' in html and 'id="item-3"' in html
    assert '<video controls' in html
    assert '&lt;b&gt;um&lt;/b&gt;' in html
    assert 'previa aplicar' in html
    assert '--desfazer 2' in html
    assert 'Alerta da auditoria' in html


def test_expressao_de_numeros():
    assert expandir_numeros('1,3,5-8') == [1, 3, 5, 6, 7, 8]
    assert expandir_numeros(' 2 ') == [2]
    with pytest.raises(ValueError):
        expandir_numeros('8-5')


def test_aplicar_corte_e_desfazer_com_job_falso(tmp_path, jobs, ready):
    job = ready()
    jid = job['job_id']
    jobs.write(jid, 'editorial/sugestoes.json', {
        'sugestoes': [dict(inicio=1.0, fim=2.0, tipo='digressao',
                           texto='sugestão', motivo='motivo', confianca=0.8)],
    })
    out = tmp_path / 'out'
    out.mkdir()
    spec, caminho = _spec(tmp_path, jobs, out)
    resultado = montar(
        str(caminho), out=str(out), jobs_dir=str(jobs.root), sem_clipes=True,
    )
    assert resultado['total'] == 1

    aplicado = aplicar(spec, 'v', itens='1', out=str(out), jobs=jobs)
    assert aplicado['alterou_cortes'] is True
    cortes = jobs.read(jid, 'edit.json')['cuts']
    assert len(cortes) == 1 and cortes[0]['start'] == 1.0 and cortes[0]['end'] == 2.0
    assert 'exportar' in aplicado['etapas']

    desfeito = aplicar(spec, 'v', desfazer='1', out=str(out), jobs=jobs)
    assert desfeito['alterou_cortes'] is True
    assert jobs.read(jid, 'edit.json')['cuts'] == []


def test_imagem_aprovada_e_recusada_no_plano(tmp_path, jobs, ready):
    ready()
    out = tmp_path / 'out'
    out.mkdir()
    plano = dict(
        overlays=[], banners=[], cards=[], aplicadas=[], descartadas=[],
        para_revisar=[dict(kind='overlay', inicio=3.0, fim=4.0, termo='gato',
                           arquivo='gato.png', motivo='pessoa')],
        textos=[],
    )
    (out / 'v-imagens.json').write_text(json.dumps(plano), encoding='utf-8')
    spec, caminho = _spec(tmp_path, jobs, out)
    montar(str(caminho), out=str(out), jobs_dir=str(jobs.root), sem_clipes=True)
    aplicar(spec, 'v', itens='1', out=str(out), jobs=jobs)
    aprovado = json.loads((out / 'v-imagens.json').read_text(encoding='utf-8'))
    assert len(aprovado['aplicadas']) == 1
    assert len(aprovado['overlays']) == 1
    assert aprovado['para_revisar'] == []
    assert aprovado['decisoes'][0]['decisao'] == 'aplicar'

    montar(str(caminho), out=str(out), jobs_dir=str(jobs.root), sem_clipes=True)
    aplicar(spec, 'v', desfazer='1', out=str(out), jobs=jobs)
    recusado = json.loads((out / 'v-imagens.json').read_text(encoding='utf-8'))
    assert recusado['aplicadas'] == []
    assert len(recusado['descartadas']) == 1
    assert recusado['overlays'] == []
    assert recusado['decisoes'][-1]['decisao'] == 'descartar'


def test_etapa_opcional_previa_roda_no_fim_da_producao(tmp_path, jobs, ready):
    ready()
    out = tmp_path / 'out'
    out.mkdir()
    spec, caminho = _spec(tmp_path, jobs, out)
    from video_editor.producao import core

    chamadas = []

    def acao(nome):
        def executar(ctx, video, estado):
            chamadas.append(nome)
            return {}
        return executar

    acoes = {nome: acao(nome) for nome in core.ETAPAS}
    acoes['previa'] = acao('previa')
    codigo = core.executar(
        str(caminho), only=['v'], out=str(out), ate='previa',
        jobs_dir=str(jobs.root), acoes=acoes, log=lambda *_a: None,
    )
    assert codigo == 0
    assert chamadas[-1] == 'previa'
    estado = json.loads((out / 'v-producao.json').read_text(encoding='utf-8'))
    assert estado['etapas']['previa']['status'] == 'ok'


@pytest.mark.slow
def test_renderiza_um_clipe_pequeno_de_verdade(tmp_path):
    origem = tmp_path / 'origem.mp4'
    subprocess.run([
        media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
        '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=30:duration=4',
        '-f', 'lavfi', '-i', 'sine=frequency=440:duration=4',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
        str(origem),
    ], check=True)
    item = _item(1)
    previa_dir = tmp_path / 'previa'
    caminhos = clipes.preparar(
        item, origem=str(origem), final=None, keeps=[(0.0, 4.0)], duracao=4.0,
        previa_dir=previa_dir, codec='libx264', log=lambda *_a: None,
    )
    assert (previa_dir / caminhos['clipe']).is_file()
    assert (previa_dir / caminhos['clipe']).stat().st_size > 0


def test_emenda_sem_problema_nao_entra_na_previa(tmp_path):
    import json
    from video_editor.previa import coleta
    (tmp_path / 'auditoria').mkdir()
    (tmp_path / 'auditoria' / 'v-auditoria.json').write_text(json.dumps(dict(categorias=dict(emendas=[
        dict(t=10.0, status='incerto', problemas=[]),
        dict(t=20.0, status='confirmado', problemas=['corta som']),
    ]))), encoding='utf-8')
    itens, fontes = [], {}
    coleta._auditoria(itens, tmp_path, 'v', fontes)
    assert len(itens) == 1
