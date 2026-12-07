"""Testes rápidos do `publicacao` (sem FFmpeg: o probe do vídeo é injetado)."""
import json
import os
import sys
from pathlib import Path

import pytest
from PIL import Image

from video_editor.publicacao import core, regras
from video_editor.publicacao.spec import (
    Metadados, PublicacaoError, carregar_metadados,
)

TITULO = 'Rotina simples'
DESCRICAO = 'Rotina simples: um método de organização.\n\nMais detalhes abaixo.'
DURACAO = 300.0


def probe_mapa(mapa=None, padrao=None):
    padrao = padrao or {'duration': DURACAO, 'width': 1920, 'height': 1080}
    mapa = mapa or {}

    def medir(caminho):
        return dict(mapa.get(Path(caminho).name, padrao))

    return medir


def escrever_spec(tmp_path, out, nomes=('video-teste',)):
    caminho = tmp_path / 'spec.json'
    caminho.write_text(json.dumps({
        'out': str(out),
        'videos': [{'nome': nome, 'job': 'abc123'} for nome in nomes],
    }, ensure_ascii=False), encoding='utf-8')
    return caminho


def preparar_saida(tmp_path, nome='video-teste', *, duracao=DURACAO,
                   titulo=TITULO, descricao=DESCRICAO, tags=None,
                   conteudo=True, audit_counts=None, reels=None,
                   criar_thumb=True, thumb_size=(1280, 720)):
    out = tmp_path / 'saida'
    out.mkdir(exist_ok=True)
    (out / f'{nome}-final.mp4').write_bytes(b'video-falso')
    (out / f'{nome}.srt').write_text(
        '1\n00:00:00,000 --> 00:00:01,000\nOi.\n', encoding='utf-8'
    )
    (out / f'{nome}-capitulos.txt').write_text(
        '0:00 Introdução\n1:00 Meio\n2:00 Fim\n', encoding='utf-8'
    )
    etapas = {
        'acabar': {'status': 'ok', 'resultado': {'duracao_s': duracao}},
        'auditar': {
            'status': 'ok',
            'resultado': {
                'contagens': audit_counts or {'Alarmes visuais': '0'},
            },
        },
    }
    (out / f'{nome}-producao.json').write_text(
        json.dumps({'nome': nome, 'etapas': etapas}, ensure_ascii=False),
        encoding='utf-8',
    )
    thumbs = out / f'{nome}-thumbs'
    thumbs.mkdir(exist_ok=True)
    if criar_thumb:
        Image.new('RGB', thumb_size, '#C6F24E').save(thumbs / 'melhor-01.png')
    dados = {
        'titulo': titulo,
        'descricao': descricao,
        'tags': tags if tags is not None else ['rotina', 'organização', 'produtividade'],
        'playlist': 'Rotina',
        'agendar_para': None,
        'thumb': f'{nome}-thumbs/melhor-01.png' if criar_thumb else None,
        'idioma': 'pt-BR',
        'categoria': 'Entretenimento',
        'feito_para_criancas': False,
        'conteudo_alterado_ou_sintetico': conteudo,
        'reels': reels or [],
    }
    (out / f'{nome}-publicacao.json').write_text(
        json.dumps(dados, ensure_ascii=False), encoding='utf-8'
    )
    return out


def montar(out, tmp_path, *, probe=None, mensagens=None):
    if mensagens is None:
        mensagens = []
    codigo = core.montar(
        str(escrever_spec(tmp_path, out)),
        probe=probe or probe_mapa(),
        log=mensagens.append,
    )
    return codigo, mensagens


# ---- pacote completo ------------------------------------------------------

def test_monta_pacote_completo(tmp_path):
    out = preparar_saida(tmp_path)
    codigo, mensagens = montar(out, tmp_path)
    pacote = out / 'video-teste-publicar'

    assert codigo == 0
    assert mensagens == [f'[video-teste] pacote pronto: {pacote}']
    for nome in ('video.mp4', 'legenda.pt-BR.srt', 'thumb.jpg', 'titulo.txt',
                 'descricao.txt', 'tags.txt', 'CHECKLIST.md'):
        assert (pacote / nome).is_file(), nome

    assert os.path.samefile(out / 'video-teste-final.mp4', pacote / 'video.mp4')
    assert (pacote / 'titulo.txt').read_text(encoding='utf-8') == TITULO + '\n'
    assert (pacote / 'descricao.txt').read_text(encoding='utf-8') == (
        DESCRICAO + '\n\n0:00 Introdução\n1:00 Meio\n2:00 Fim\n'
    )
    # O limite do YouTube é em bytes e o arquivo não pode ganhar CRLF no Windows.
    bytes_descricao = (pacote / 'descricao.txt').read_bytes()
    assert b'\r' not in bytes_descricao
    assert (pacote / 'tags.txt').read_text(encoding='utf-8') == (
        'rotina, organização, produtividade\n'
    )
    assert (pacote / 'legenda.pt-BR.srt').read_bytes() == (
        out / 'video-teste.srt'
    ).read_bytes()

    with Image.open(pacote / 'thumb.jpg') as imagem:
        assert imagem.format == 'JPEG'
        assert imagem.size == (1280, 720)
    assert (pacote / 'thumb.jpg').stat().st_size <= 2 * 1024 * 1024

    checklist = (pacote / 'CHECKLIST.md').read_text(encoding='utf-8')
    assert f'{len(bytes_descricao)} byte(s)' in checklist
    ordem = [
        '1. **Enviar o vídeo**', '2. **Título**', '3. **Descrição**',
        '4. **Thumb**', '5. **Playlist**', '6. **Público-alvo**',
        '7. **Conteúdo alterado ou sintético**', '8. **Legenda**',
        '9. **Telas finais**', '10. **Visibilidade e agendamento**',
    ]
    posicoes = [checklist.index(item) for item in ordem]
    assert posicoes == sorted(posicoes)
    assert 'Nenhuma: o pacote passa nas regras do YouTube.' in checklist
    assert 'Nada foi enviado ao YouTube' in checklist


def test_cria_modelo_quando_falta_o_json(tmp_path):
    out = preparar_saida(tmp_path)
    (out / 'video-teste-publicacao.json').unlink()

    codigo, mensagens = montar(out, tmp_path)
    modelo = json.loads(
        (out / 'video-teste-publicacao.json').read_text(encoding='utf-8')
    )
    assert codigo == 1
    assert any('criei um modelo' in mensagem for mensagem in mensagens)
    assert modelo['titulo'] == ''
    assert modelo['descricao'] == ''
    assert modelo['tags'] == []
    assert modelo['thumb'] is None
    assert modelo['idioma'] == 'pt-BR'
    assert modelo['categoria'] == 'Entretenimento'
    assert modelo['feito_para_criancas'] is False
    assert modelo['conteudo_alterado_ou_sintetico'] is None
    assert modelo['reels'] == []
    checklist = (out / 'video-teste-publicar' / 'CHECKLIST.md').read_text(
        encoding='utf-8'
    )
    assert 'falta preencher' in checklist
    assert '**título:**' in checklist
    assert '4. **Thumb**: escolha um arquivo' in checklist


def test_metadados_recusam_campo_desconhecido(tmp_path):
    caminho = tmp_path / 'x-publicacao.json'
    caminho.write_text('{"titulo": "a", "extra": 1}', encoding='utf-8')
    with pytest.raises(PublicacaoError) as erro:
        carregar_metadados(caminho)
    assert 'campo desconhecido' in str(erro.value)


# ---- regras de título, descrição e tags ----------------------------------

def test_titulo_100_aceita_e_101_recusa():
    assert regras.validar_titulo('a' * 100) == []
    assert regras.validar_titulo('a' * 101)
    assert regras.validar_titulo('')
    problemas = regras.validar_titulo('a < b')
    assert problemas and 'não pode conter' in problemas[0].mensagem


def test_descricao_no_limite_de_bytes():
    assert regras.validar_descricao('é' * 2500) == []
    assert regras.validar_descricao('é' * 2500 + 'a')
    problemas = regras.validar_descricao('a > b')
    assert problemas and 'não pode conter' in problemas[0].mensagem


def test_tags_com_espaco_contam_aspas():
    tag = 'a' * 496 + ' b'
    assert len(tag) == 498
    assert regras.custo_tag(tag) == 500
    assert regras.validar_tags([tag]) == []
    # 499 caracteres crus, mas 501 na contagem do YouTube (aspas da tag com espaço).
    assert regras.validar_tags(['a' * 497 + ' b'])
    assert regras.validar_tags(['a' * 501])


def test_sugestao_do_titulo_na_descricao_e_so_aviso():
    problemas = regras.sugerir_titulo_na_descricao(
        'Rotina simples', 'Outro assunto qualquer.'
    )
    assert problemas and problemas[0].nivel == 'aviso'
    assert regras.sugerir_titulo_na_descricao(
        'Rotina simples', 'Rotina simples: o método.'
    ) == []
    # "parcialmente": uma primeira linha contida no título já basta.
    assert regras.sugerir_titulo_na_descricao(
        'Rotina simples de verdade', 'Rotina simples'
    ) == []


# ---- capítulos ------------------------------------------------------------

def test_ler_capitulos_aceita_minutos_e_horas():
    capitulos, problemas = regras.ler_capitulos('0:00 Introdução\n1:02:03 Fim\n')
    assert problemas == []
    assert [capitulo.t for capitulo in capitulos] == [0.0, 3723.0]
    assert capitulos[1].titulo == 'Fim'

    capitulos, problemas = regras.ler_capitulos('00:00 A\nxx B\n0:90 C\n')
    assert [capitulo.t for capitulo in capitulos] == [0.0]
    assert len(problemas) == 2
    assert 'formato esperado' in problemas[0].mensagem
    assert 'menores que 60' in problemas[1].mensagem


def test_capitulos_regras_do_youtube():
    validos = [
        regras.Capitulo(0, 'A'), regras.Capitulo(60, 'B'),
        regras.Capitulo(120, 'C'),
    ]
    assert regras.validar_capitulos(validos, 300) == []
    assert regras.validar_capitulos(validos[:2], 300)          # menos de 3
    assert regras.validar_capitulos([                           # 1º fora do 0:00
        regras.Capitulo(5, 'A'), regras.Capitulo(60, 'B'),
        regras.Capitulo(120, 'C'),
    ], 300)
    assert regras.validar_capitulos([                           # 9,9 s de intervalo
        regras.Capitulo(0, 'A'), regras.Capitulo(10, 'B'),
        regras.Capitulo(19.9, 'C'),
    ], 300)
    assert regras.validar_capitulos([                           # fora de ordem
        regras.Capitulo(0, 'A'), regras.Capitulo(60, 'B'),
        regras.Capitulo(50, 'C'),
    ], 300)
    assert regras.validar_capitulos(validos, 129)               # último perto do fim


def test_anexa_capitulos_a_descricao():
    texto = regras.compor_descricao(
        'Descrição livre.',
        [regras.Capitulo(0, 'A'), regras.Capitulo(65, 'B')],
    )
    assert texto == 'Descrição livre.\n\n0:00 A\n1:05 B\n'
    assert regras.compor_descricao('', [regras.Capitulo(0, 'A')]) == '0:00 A\n'
    assert regras.compor_descricao('', []) == ''


# ---- thumb ----------------------------------------------------------------

def test_converte_thumb_para_jpeg_1280x720(tmp_path):
    origem = tmp_path / 'quadrada.png'
    Image.new('RGB', (1000, 1000), '#EB4034').save(origem)
    problemas = regras.validar_thumb_origem(origem)
    assert any('16:9' in problema.mensagem for problema in problemas)

    destino = tmp_path / 'thumb.jpg'
    regras.converter_thumb(origem, destino)
    with Image.open(destino) as imagem:
        assert imagem.format == 'JPEG'
        assert imagem.size == (1280, 720)
    assert destino.stat().st_size <= 2 * 1024 * 1024
    assert regras.validar_thumb_final(destino) == []


def test_thumb_redimensionada_avisa_mas_monta(tmp_path):
    out = preparar_saida(tmp_path, thumb_size=(1600, 900))
    codigo, mensagens = montar(out, tmp_path)
    assert codigo == 0
    assert any('redimensionada' in mensagem for mensagem in mensagens)
    with Image.open(out / 'video-teste-publicar' / 'thumb.jpg') as imagem:
        assert imagem.size == (1280, 720)


def test_thumb_pode_ser_so_o_nome_dentro_da_pasta_de_thumbs(tmp_path):
    out = preparar_saida(tmp_path)
    caminho = out / 'video-teste-publicacao.json'
    dados = json.loads(caminho.read_text(encoding='utf-8'))
    dados['thumb'] = 'melhor-01.png'
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding='utf-8')

    codigo, _ = montar(out, tmp_path)
    assert codigo == 0
    assert (out / 'video-teste-publicar' / 'thumb.jpg').is_file()


def test_hardlink_cai_para_copia(monkeypatch, tmp_path):
    out = preparar_saida(tmp_path)

    def sem_hardlink(origem, destino):
        raise OSError('esse volume não aceita hardlink')

    monkeypatch.setattr(core.os, 'link', sem_hardlink)
    codigo, _ = montar(out, tmp_path)
    pacote = out / 'video-teste-publicar'
    assert codigo == 0
    assert (pacote / 'video.mp4').read_bytes() == b'video-falso'
    assert not os.path.samefile(out / 'video-teste-final.mp4', pacote / 'video.mp4')


# ---- validações do pacote -------------------------------------------------

def test_duracao_divergente_da_producao(tmp_path):
    out = preparar_saida(tmp_path)
    probe = probe_mapa(padrao={'duration': 290.0, 'width': 1920, 'height': 1080})
    codigo, mensagens = montar(out, tmp_path, probe=probe)
    assert codigo == 1
    assert any('não bate' in mensagem for mensagem in mensagens)
    assert (out / 'video-teste-publicar' / 'video.mp4').is_file()


def test_conteudo_alterado_obrigatorio(tmp_path):
    out = preparar_saida(tmp_path, conteudo=None)
    codigo, mensagens = montar(out, tmp_path)
    assert codigo == 1
    assert any('conteudo_alterado_ou_sintetico' in mensagem for mensagem in mensagens)


def test_aviso_de_auditoria_com_alertas(tmp_path):
    out = preparar_saida(
        tmp_path,
        audit_counts={'Alarmes visuais': '3', 'Texto espelhado': '0'},
    )
    codigo, mensagens = montar(out, tmp_path)
    assert codigo == 0
    assert any('3 alerta(s) não revisado(s)' in mensagem for mensagem in mensagens)
    checklist = (out / 'video-teste-publicar' / 'CHECKLIST.md').read_text(
        encoding='utf-8'
    )
    assert 'alerta(s) não revisado(s)' in checklist


# ---- reels ----------------------------------------------------------------

def test_reel_vertical_valido(tmp_path):
    out = preparar_saida(
        tmp_path,
        reels=[{'arquivo': 'reels/short.mp4', 'titulo': 'Short de teste'}],
    )
    (out / 'reels').mkdir()
    (out / 'reels' / 'short.mp4').write_bytes(b'reel')
    probe = probe_mapa({
        'short.mp4': {'duration': 30.0, 'width': 1080, 'height': 1920},
    })
    codigo, mensagens = montar(out, tmp_path, probe=probe)
    assert codigo == 0
    assert not mensagens or 'pacote pronto' in mensagens[0]


@pytest.mark.parametrize('info, trecho', [
    ({'duration': 30.0, 'width': 1920, 'height': 1080}, '9:16'),
    ({'duration': 181.0, 'width': 1080, 'height': 1920}, '3:00'),
])
def test_reel_invalido(tmp_path, info, trecho):
    out = preparar_saida(
        tmp_path,
        reels=[{'arquivo': 'reels/short.mp4', 'titulo': 'Short de teste'}],
    )
    (out / 'reels').mkdir()
    (out / 'reels' / 'short.mp4').write_bytes(b'reel')
    codigo, mensagens = montar(
        out, tmp_path, probe=probe_mapa({'short.mp4': info}),
    )
    assert codigo == 1
    assert any(trecho in mensagem for mensagem in mensagens)


def test_reel_sem_arquivo_e_titulo_longo(tmp_path):
    dados = Metadados(reels=[{
        'arquivo': 'nao-existe.mp4', 'titulo': 'a' * 101,
    }])
    problemas = regras.validar_reels(dados.reels, tmp_path, probe_mapa())
    mensagens = ' '.join(problema.mensagem for problema in problemas)
    assert 'não encontrado' in mensagens
    assert 'o máximo é 100' in mensagens


# ---- status e CLI ---------------------------------------------------------

def test_status_nao_gera_nada_e_mostra_o_que_falta(tmp_path, capsys):
    out = preparar_saida(tmp_path)
    spec = escrever_spec(tmp_path, out)
    assert core.status(str(spec), probe=probe_mapa()) == 0
    tabela = capsys.readouterr().out
    assert 'video-teste' in tabela
    assert 'pronto' in tabela
    assert not (out / 'video-teste-publicar').exists()

    (out / 'video-teste-publicacao.json').unlink()
    assert core.status(str(spec), probe=probe_mapa()) == 0
    tabela = capsys.readouterr().out
    assert 'falta metadados' in tabela
    assert not (out / 'video-teste-publicacao.json').exists()
    assert not (out / 'video-teste-publicar').exists()


def test_status_lista_titulo_ausente(tmp_path, capsys):
    out = preparar_saida(tmp_path, titulo='', descricao='')
    spec = escrever_spec(tmp_path, out)
    assert core.status(str(spec), probe=probe_mapa()) == 0
    assert 'falta título' in capsys.readouterr().out


def test_cli_publicacao_status(monkeypatch, tmp_path, capsys):
    out = preparar_saida(tmp_path)
    spec = escrever_spec(tmp_path, out)
    from video_editor import media
    monkeypatch.setattr(media, 'probe', probe_mapa())
    import cli
    monkeypatch.setattr(sys, 'argv', ['cli.py', 'publicacao', 'status', str(spec)])
    with pytest.raises(SystemExit) as erro:
        cli.main()
    assert erro.value.code == 0
    assert 'pronto' in capsys.readouterr().out


def test_custo_tags_conta_as_virgulas():
    assert regras.custo_tags(['a', 'b c', 'd']) == 1 + 5 + 1 + 2
    assert regras.custo_tags([]) == 0


def test_titulo_parcial_no_inicio_da_descricao_basta():
    titulo = 'O fim da 6x1 vai sair caro (pra você e pra mim)'
    assert regras.sugerir_titulo_na_descricao(titulo, 'O fim da 6x1 vai sair caro. Não porque...') == []
    assert regras.sugerir_titulo_na_descricao(titulo, 'Um vídeo sobre trabalho.')
