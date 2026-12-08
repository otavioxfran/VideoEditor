"""Testes unitários sem rede para video_editor.finishing.relevancia."""
import sys
from PIL import Image

from video_editor.finishing import relevancia


def test_termo_generico_tem_nota_zero_e_descarta():
    for termo, frase in (
        ('empresa', 'Essa empresa cresceu muito.'),
        ('trabalho', 'O trabalho mudou bastante.'),
        ('ele', 'Quando ele chegou cedo.'),
        ('rapidamente', 'Tudo mudou rapidamente ontem.'),
    ):
        res = relevancia.avaliar_relevancia(
            termo, frase=frase, titulo=f'File:{termo}.png', ocorrencias=3,
        )
        assert res['nota'] == 0.0
        assert res['decisao'] == 'descartada'
        assert res['categoria'] == 'generico'
        assert res['motivo']


def test_nome_proprio_marca_com_verbatim_e_titulo_inteiro_entra_auto():
    verbatim = {
        'palavras': [
            {'w': 'Hoje', 's': 0.0, 'e': 0.4},
            {'w': 'testei', 's': 0.4, 'e': 0.8},
            {'w': 'o', 's': 0.8, 'e': 0.9},
            {'w': 'ChatGPT', 's': 0.9, 'e': 1.5},
            {'w': 'aqui.', 's': 1.5, 'e': 1.9},
        ]
    }
    res = relevancia.avaliar_relevancia(
        'ChatGPT',
        frase='Hoje testei o ChatGPT aqui.',
        titulo='File:ChatGPT logo.svg',
        mode='badge',
        kind='logo',
        ocorrencias=1,
        verbatim=verbatim,
    )
    assert res['nota'] >= relevancia.LIMIAR_AUTO
    assert res['decisao'] == 'auto'
    assert res['eh_pessoa'] is False
    assert res['categoria'] in ('logo', 'marca')


def test_verbatim_minusculo_derruba_palavra_comum_ambigua():
    verbatim = {
        'palavras': [
            {'w': 'Ele', 's': 0.0, 'e': 0.3},
            {'w': 'estava', 's': 0.3, 'e': 0.7},
            {'w': 'perplexed', 's': 0.7, 'e': 1.2},
            {'w': 'com', 's': 1.2, 'e': 1.4},
            {'w': 'isso.', 's': 1.4, 'e': 1.7},
        ]
    }
    res = relevancia.avaliar_relevancia(
        'perplexed',
        frase='Ele estava perplexed com isso.',
        titulo='File:Perplexity logo.png',
        verbatim=verbatim,
    )
    assert res['nota'] == 0.0
    assert res['decisao'] == 'descartada'


def test_nome_composto_exige_nome_inteiro_e_nao_so_pedaco():
    parcial = relevancia.avaliar_relevancia(
        'Vortex Labs',
        frase='A Vortex Labs divulgou o estudo.',
        titulo='File:Vortex tornado weather.jpg',
        descricao='Foto de tempestade',
        ocorrencias=1,
    )
    inteiro = relevancia.avaliar_relevancia(
        'Vortex Labs',
        frase='A Vortex Labs divulgou o estudo.',
        titulo='File:Vortex Labs logo.png',
        ocorrencias=1,
    )
    assert inteiro['nota'] >= relevancia.LIMIAR_AUTO
    assert inteiro['decisao'] == 'auto'
    assert parcial['nota'] < relevancia.LIMIAR_AUTO
    assert parcial['nota'] < inteiro['nota']


def test_pessoa_sempre_vai_para_revisao_mesmo_com_nota_alta():
    res = relevancia.avaliar_relevancia(
        'Mateus Tavares',
        frase='Conversei com Mateus Tavares ontem.',
        titulo='File:Mateus Tavares portrait.jpg',
        kind='pessoa',
        mode='cutout',
        ocorrencias=4,
    )
    assert res['eh_pessoa'] is True
    assert res['nota'] >= relevancia.LIMIAR_AUTO
    assert res['decisao'] == 'revisar'
    assert 'revis' in res['motivo'].lower()


def test_repeticao_aumenta_nota_entre_revisar_e_auto():
    uma_vez = relevancia.avaliar_relevancia(
        'Singapura',
        frase='Em Singapura funciona assim.',
        titulo='File:Vista panoramica.jpg',
        descricao='Skyline de Singapura à noite.',
        categoria='lugar',
        ocorrencias=1,
    )
    tres_vezes = relevancia.avaliar_relevancia(
        'Singapura',
        frase='Em Singapura funciona assim.',
        titulo='File:Vista panoramica.jpg',
        descricao='Skyline de Singapura à noite.',
        categoria='lugar',
        ocorrencias=3,
    )
    assert tres_vezes['nota'] > uma_vez['nota']
    assert relevancia.LIMIAR_REVISAR <= uma_vez['nota']
    assert tres_vezes['decisao'] == 'auto'


def test_nota_entre_limiares_vai_para_revisar_e_abaixo_descarta():
    meio = relevancia.avaliar_relevancia(
        'Kobra',
        frase='Depois Kobra apareceu.',
        titulo='File:Kobra.png',
        descricao='Imagem genérica',
        categoria='outro',
        ocorrencias=1,
    )
    assert relevancia.LIMIAR_REVISAR <= meio['nota'] < relevancia.LIMIAR_AUTO
    assert meio['decisao'] == 'revisar'

    baixo = relevancia.avaliar_relevancia(
        'Kobra',
        frase='Depois Kobra apareceu.',
        titulo='File:Foto aleatória.jpg',
        categoria='outro',
        ocorrencias=1,
    )
    assert baixo['nota'] < relevancia.LIMIAR_REVISAR
    assert baixo['decisao'] == 'descartada'
    assert baixo['motivo']


def test_clip_desligado_sem_open_clip_e_ligado_com_modelo_falso(tmp_path, monkeypatch):
    img = tmp_path / 'lugar.png'
    Image.new('RGB', (64, 64), (20, 40, 80)).save(img)

    monkeypatch.setattr(relevancia, '_CLIP_CACHE', {'checked': False, 'bundle': None})
    monkeypatch.setitem(sys.modules, 'open_clip', None)

    sem_clip = relevancia.avaliar_relevancia(
        'Singapura',
        frase='Vista de Singapura à noite.',
        titulo='File:Vista noturna.jpg',
        descricao='Panorama urbano de Singapura.',
        imagem=str(img),
        categoria='lugar',
        ocorrencias=1,
    )
    assert sem_clip['clip_usado'] is False
    assert sem_clip['clip_nota'] is None

    def fake_clip(frase, imagem):
        assert 'Singapura' in frase
        assert str(imagem) == str(img)
        return 0.9

    com_clip = relevancia.avaliar_relevancia(
        'Singapura',
        frase='Vista de Singapura à noite.',
        titulo='File:Vista noturna.jpg',
        descricao='Panorama urbano de Singapura.',
        imagem=str(img),
        categoria='lugar',
        ocorrencias=1,
        modelo_clip=fake_clip,
    )
    assert com_clip['clip_usado'] is True
    assert com_clip['clip_nota'] == 0.9
    assert com_clip['nota'] > sem_clip['nota']
