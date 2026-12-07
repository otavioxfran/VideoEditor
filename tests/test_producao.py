"""Testes rápidos do `produzir` (sem GPU, FFmpeg ou jobs/)."""
import json
import threading
import time

import pytest

from video_editor.producao import core
from video_editor.producao.spec import ETAPAS, SpecError, load_spec


def escrever_spec(tmp_path, dados):
    caminho = tmp_path / 'spec.json'
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')
    return caminho


def escrever_job(tmp_path, job_id='abc123', revisao=1):
    pasta = tmp_path / 'jobs' / job_id
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / 'job.json').write_text(json.dumps({
        'job_id': job_id, 'media': {'duration': 100.0, 'fps': 30.0},
    }), encoding='utf-8')
    (pasta / 'edit.json').write_text(json.dumps({
        'schema': 1, 'revision': revisao, 'cuts': [],
    }), encoding='utf-8')
    return pasta


def acoes(chamadas, falhas=None, resultados=None):
    falhas = falhas or {}
    resultados = resultados or {}

    def criar(nome):
        def acao(ctx, video, estado):
            chamadas.append((video.nome, nome))
            if falhas.get(video.nome) == nome:
                raise RuntimeError('falha simulada')
            return resultados.get(nome, {})
        return acao

    return {nome: criar(nome) for nome in ETAPAS}


def rodar(tmp_path, spec_path, acoes_usadas, **extra):
    out = extra.pop('out', tmp_path / 'saida')
    extra.setdefault('jobs_dir', str(tmp_path / 'jobs'))
    return core.executar(
        str(spec_path), out=str(out), acoes=acoes_usadas,
        log=lambda *_args, **_kwargs: None, **extra,
    )


# ---- SPEC -----------------------------------------------------------------

def test_spec_valido_aplica_padroes_e_resolve_caminhos(tmp_path):
    spec = load_spec(escrever_spec(tmp_path, {
        'out': 'saida',
        'cartao': 'card.mov',
        'videos': [{'nome': 'video-1', 'video': 'bruto.mp4'}],
    }))
    video = spec.videos[0]
    assert video.job is None
    assert video.camera is None
    assert video.gancho == []
    assert video.desespelhar == []
    assert video.capitulos == []
    assert video.whoosh is True
    assert spec.caminho_video(video) == (tmp_path / 'bruto.mp4').resolve()
    assert spec.caminho_cartao(video) == (tmp_path / 'card.mov').resolve()
    assert spec.caminho_out() == (tmp_path / 'saida').resolve()


def test_spec_exige_exatamente_um_de_video_ou_job(tmp_path):
    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{'nome': 'x'}],
        }))
    assert 'exatamente um' in str(erro.value)

    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{'nome': 'x', 'video': 'a.mp4', 'job': 'abc123'}],
        }))
    assert 'exatamente um' in str(erro.value)


def test_spec_recusa_nome_com_espaco_e_campo_desconhecido(tmp_path):
    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{'nome': 'meu video', 'job': 'abc123'}],
        }))
    mensagem = str(erro.value)
    assert 'SPEC inválido' in mensagem
    assert 'videos.0.nome' in mensagem
    assert 'letras' in mensagem

    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{'nome': 'x', 'job': 'abc123', 'extra': 1}],
        }))
    assert 'campo desconhecido' in str(erro.value)


def test_spec_recusa_trechos_invertidos_e_desespelhos_sobrepostos(tmp_path):
    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{'nome': 'x', 'job': 'abc123', 'gancho': [[10.0, 10.0]]}],
        }))
    assert 'fim precisa ser maior que o início' in str(erro.value)

    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [{
                'nome': 'x', 'job': 'abc123',
                'desespelhar': [[1.0, 5.0], [4.0, 6.0]],
            }],
        }))
    assert 'se sobrepor' in str(erro.value)


def test_spec_recusa_nome_repetido_videos_vazio_e_json_quebrado(tmp_path):
    with pytest.raises(SpecError) as erro:
        load_spec(escrever_spec(tmp_path, {
            'videos': [
                {'nome': 'x', 'job': 'abc123'},
                {'nome': 'x', 'job': 'def456'},
            ],
        }))
    assert 'nome repetido' in str(erro.value)

    with pytest.raises(SpecError):
        load_spec(escrever_spec(tmp_path, {'videos': []}))

    caminho = tmp_path / 'quebrado.json'
    caminho.write_text('{"videos": [}', encoding='utf-8')
    with pytest.raises(SpecError) as erro:
        load_spec(caminho)
    assert 'JSON inválido' in str(erro.value)


def test_spec_only_recusa_video_desconhecido(tmp_path):
    spec = load_spec(escrever_spec(tmp_path, {
        'videos': [
            {'nome': 'a', 'job': 'abc123'},
            {'nome': 'b', 'job': 'def456'},
        ],
    }))
    assert [video.nome for video in spec.select(['b'])] == ['b']
    with pytest.raises(SpecError) as erro:
        spec.select(['nao-existe'])
    assert 'vídeo não existe no SPEC' in str(erro.value)
    assert 'Disponíveis: a, b' in str(erro.value)


# ---- fluxo ----------------------------------------------------------------

def test_ordem_das_etapas_com_job_informado(tmp_path):
    escrever_job(tmp_path)
    spec = escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    chamadas = []
    assert rodar(tmp_path, spec, acoes(chamadas)) == 0
    # processar é pulado porque o job veio no SPEC.
    assert chamadas == [
        ('v', 'tropecos'), ('v', 'exportar'), ('v', 'acabar'),
        ('v', 'imagens'), ('v', 'auditar'), ('v', 'thumbs'),
    ]


def test_segunda_execucao_pula_tudo(tmp_path):
    escrever_job(tmp_path)
    spec = escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    chamadas = []
    assert rodar(tmp_path, spec, acoes(chamadas)) == 0
    primeira = list(chamadas)
    chamadas.clear()
    assert rodar(tmp_path, spec, acoes(chamadas)) == 0
    assert chamadas == []
    assert len(primeira) == 6
    estado = json.loads((tmp_path / 'saida' / 'v-producao.json').read_text(encoding='utf-8'))
    assert estado['etapas']['processar']['status'] == 'pulado'
    assert estado['etapas']['acabar']['status'] == 'ok'
    assert estado['etapas']['processar']['assinatura']['spec']


def test_estado_guarda_assinatura_do_arquivo(tmp_path):
    bruto = tmp_path / 'bruto.mp4'
    bruto.write_bytes(b'conteudo')
    spec = escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'video': 'bruto.mp4'}],
    })
    chamadas = []
    resultados = {'processar': {'job': 'criado1', 'revisao': 3}}
    assert rodar(tmp_path, spec, acoes(chamadas, resultados=resultados)) == 0
    estado = json.loads((tmp_path / 'saida' / 'v-producao.json').read_text(encoding='utf-8'))
    assinatura = estado['etapas']['processar']['assinatura']
    stat = bruto.stat()
    assert assinatura['arquivos'][str(bruto.resolve())] == [stat.st_size, stat.st_mtime_ns]
    assert estado['job'] == 'criado1'


def test_revisao_nova_invalida_exportar_em_diante(tmp_path):
    escrever_job(tmp_path, revisao=1)
    spec = escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    chamadas = []
    assert rodar(tmp_path, spec, acoes(chamadas)) == 0
    chamadas.clear()

    escrever_job(tmp_path, revisao=2)
    assert rodar(tmp_path, spec, acoes(chamadas)) == 0
    assert chamadas == [
        ('v', 'exportar'), ('v', 'acabar'), ('v', 'imagens'),
        ('v', 'auditar'), ('v', 'thumbs'),
    ]


def test_spec_mudado_invalida_as_etapas(tmp_path):
    escrever_job(tmp_path)
    dados = {'videos': [{'nome': 'v', 'job': 'abc123'}]}
    spec = escrever_spec(tmp_path, dados)
    chamadas = []
    assert rodar(tmp_path, spec, acoes(chamadas)) == 0
    chamadas.clear()

    dados['videos'][0]['gancho'] = [[2.0, 3.0]]
    spec = escrever_spec(tmp_path, dados)
    assert rodar(tmp_path, spec, acoes(chamadas)) == 0
    assert ('v', 'exportar') in chamadas
    assert ('v', 'tropecos') in chamadas


def test_refazer_forca_somente_a_etapa_pedida(tmp_path):
    escrever_job(tmp_path)
    spec = escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    chamadas = []
    assert rodar(tmp_path, spec, acoes(chamadas)) == 0
    chamadas.clear()
    assert rodar(tmp_path, spec, acoes(chamadas), refazer=['auditar']) == 0
    assert chamadas == [('v', 'auditar')]
    chamadas.clear()
    assert rodar(tmp_path, spec, acoes(chamadas), refazer=['acabar']) == 0
    assert chamadas == [('v', 'acabar'), ('v', 'imagens')]


def test_ate_para_depois_da_etapa(tmp_path):
    escrever_job(tmp_path)
    spec = escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    chamadas = []
    assert rodar(tmp_path, spec, acoes(chamadas), ate='exportar') == 0
    assert chamadas == [('v', 'tropecos'), ('v', 'exportar')]


def test_sem_tropecos_pula_a_etapa(tmp_path):
    escrever_job(tmp_path)
    spec = escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    chamadas = []
    assert rodar(tmp_path, spec, acoes(chamadas), sem_tropecos=True) == 0
    assert ('v', 'tropecos') not in chamadas
    estado = json.loads((tmp_path / 'saida' / 'v-producao.json').read_text(encoding='utf-8'))
    assert estado['etapas']['tropecos']['status'] == 'pulado'
    assert 'sem-tropecos' in estado['etapas']['tropecos']['motivo']


def test_erro_num_video_nao_para_o_outro(tmp_path):
    escrever_job(tmp_path, 'abc123')
    escrever_job(tmp_path, 'def456')
    spec = escrever_spec(tmp_path, {
        'videos': [
            {'nome': 'a', 'job': 'abc123'},
            {'nome': 'b', 'job': 'def456'},
        ],
    })
    chamadas = []
    codigo = rodar(
        tmp_path, spec, acoes(chamadas, falhas={'a': 'acabar'}),
    )
    assert codigo == 1
    assert ('b', 'acabar') in chamadas
    assert ('b', 'thumbs') in chamadas
    estado_a = json.loads((tmp_path / 'saida' / 'a-producao.json').read_text(encoding='utf-8'))
    estado_b = json.loads((tmp_path / 'saida' / 'b-producao.json').read_text(encoding='utf-8'))
    assert estado_a['etapas']['acabar']['status'] == 'erro'
    assert 'falha simulada' in estado_a['etapas']['acabar']['erro']
    assert estado_b['etapas']['acabar']['status'] == 'ok'


def test_limite_de_paralelismo_da_cauda(tmp_path):
    for indice in range(4):
        escrever_job(tmp_path, f'job{indice}')
    spec = escrever_spec(tmp_path, {
        'videos': [
            {'nome': f'v{indice}', 'job': f'job{indice}'} for indice in range(4)
        ],
    })
    ativo = {'agora': 0, 'pico': 0}
    trava = threading.Lock()

    def lento(nome):
        def acao(ctx, video, estado):
            with trava:
                ativo['agora'] += 1
                ativo['pico'] = max(ativo['pico'], ativo['agora'])
            time.sleep(0.15)
            with trava:
                ativo['agora'] -= 1
            return {}
        return acao

    funcoes = acoes([])
    funcoes['acabar'] = lento('acabar')
    assert rodar(tmp_path, spec, funcoes) == 0
    assert ativo['pico'] == 2


# ---- SPEC de acabamento e relatório --------------------------------------

def test_gera_spec_de_acabamento_a_partir_do_spec_de_producao(tmp_path):
    spec = load_spec(escrever_spec(tmp_path, {
        'cartao': 'card.mov',
        'videos': [{
            'nome': 'v',
            'job': 'abc123',
            'gancho': [[2.0, 3.5]],
            'desespelhar': [[10.0, 20.0]],
            'capitulos': [{'t': 0.0, 'titulo': 'Início'}, {'t': 30.0, 'titulo': 'Meio'}],
            'whoosh': False,
        }],
    }))
    ctx = core.Contexto(
        spec=spec, out=tmp_path / 'saida', jobs_dir=tmp_path / 'jobs',
        log=lambda *_args: None,
    )
    dados = core.montar_spec_acabamento(ctx, spec.videos[0], 'abc123')
    assert dados['jobs'] == str(tmp_path / 'jobs')
    video = dados['videos'][0]
    assert video['job'] == 'abc123'
    assert video['gancho'] == [[2.0, 3.5]]
    assert video['desespelhar'] == [[10.0, 20.0]]
    assert video['cartao'] == str((tmp_path / 'card.mov').resolve())
    assert video['capitulos'] == [
        {'t': 0.0, 'titulo': 'Início'}, {'t': 30.0, 'titulo': 'Meio'},
    ]
    assert video['whoosh'] is False


def test_relatorio_md_com_etapas_duracao_loudness_e_alertas(tmp_path):
    escrever_job(tmp_path)
    spec = escrever_spec(tmp_path, {
        'videos': [{'nome': 'v', 'job': 'abc123'}],
    })
    final = tmp_path / 'saida' / 'v-final.mp4'
    resultados = {
        'acabar': {
            'resultado': {'duracao_s': 123.4, 'loudness_lufs': -14.0},
            'artefatos': {'final': str(final), 'srt': None, 'capitulos': None},
        },
        'auditar': {
            'resultado': {'contagens': {
                'Alarmes visuais': '2', 'Frases repetidas': '0',
            }},
            'artefatos': {'relatorio': str(tmp_path / 'saida' / 'auditoria' / 'v-auditoria.md')},
        },
        'thumbs': {'artefatos': {'pasta': str(tmp_path / 'saida' / 'v-thumbs')}},
    }
    assert rodar(tmp_path, spec, acoes([], resultados=resultados)) == 0
    caminho = tmp_path / 'saida' / 'v-producao.md'
    texto = caminho.read_text(encoding='utf-8')
    assert texto.startswith('# Produção — v')
    assert '| exportar | ok |' in texto
    assert 'Duração final: 2:03.4 (123.4 s)' in texto
    assert 'Loudness: -14.0 LUFS' in texto
    assert '| Alarmes visuais | 2 |' in texto
    assert '| Frases repetidas | 0 |' in texto
    assert '## Falta você' in texto
    assert 'Escolher a thumb' in texto
    assert 'Aprovar a publicação' in texto


def test_ler_contagens_do_relatorio_de_auditoria(tmp_path):
    relatorio = tmp_path / 'x-auditoria.md'
    relatorio.write_text(
        '# Auditoria\n\n## Resumo\n\n'
        '| Item | Qtd |\n|---|---|\n'
        '| Alarmes visuais | 3 |\n'
        '| Emendas com problema | 1 de 20 |\n'
        '\n## 1. Alarmes visuais\n\n| Item | Qtd |\n|---|---|\n| Ignorado | 9 |\n',
        encoding='utf-8',
    )
    assert core.ler_contagens(relatorio) == {
        'Alarmes visuais': '3', 'Emendas com problema': '1 de 20',
    }
