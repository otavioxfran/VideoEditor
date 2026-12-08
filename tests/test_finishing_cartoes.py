"""Testes unitários sem rede para video_editor.finishing.cartoes."""
import json
from PIL import Image

from video_editor.finishing import cartoes, models
from video_editor.producao.spec import load_spec
from video_editor.timeline import build_timeline


def test_extrai_porcentagem_dinheiro_e_escala_com_unidade():
    pct = cartoes.extrair_numero_e_rotulo('82% dos brasileiros dizem se sentir sozinhos.')
    assert pct is not None
    assert pct['numero'] == '82%'
    assert len(pct['rotulo'].split()) <= 6
    assert set(pct['rotulo'].split()) <= set('dos brasileiros dizem se sentir sozinhos'.split())

    pct_extenso = cartoes.extrair_numero_e_rotulo('Apenas 19 por cento acham útil.')
    assert pct_extenso is not None
    assert pct_extenso['numero'] == '19%'
    assert 'acham' in pct_extenso['rotulo']

    dinheiro = cartoes.extrair_numero_e_rotulo('O benefício paga R$ 600 por mês para cada família.')
    assert dinheiro is not None
    assert dinheiro['numero'] == 'R$ 600'
    assert len(dinheiro['rotulo'].split()) <= 6

    dinheiro_pos = cartoes.extrair_numero_e_rotulo('Cada morador recebe 1.200 dólares por ano.')
    assert dinheiro_pos is not None
    assert dinheiro_pos['numero'] == '1.200 dólares'

    escala = cartoes.extrair_numero_e_rotulo('São 36,2 milhões de vínculos de carteira no país.')
    assert escala is not None
    assert escala['numero'] == '36,2 milhões'
    assert 'vínculos' in escala['rotulo']
    assert len(escala['rotulo'].split()) <= 6


def test_ignora_numeros_fracos_como_ano_hora_e_escala():
    for frase in (
        'O orçamento de 2026 foi sancionado.',
        'Dia 16 de dezembro muda a regra.',
        'Ele acorda às 4 horas da manhã.',
        'Trabalham na escala 6x1 toda semana.',
        'São 2 mil.',
    ):
        assert cartoes.extrair_numero_e_rotulo(frase) is None


def test_casar_fonte_com_e_sem_correspondencia(tmp_path):
    fontes_path = tmp_path / 'fontes.json'
    fontes_path.write_text(json.dumps([
        {'numero': '82%', 'texto': 'brasileiros que se sentem sozinhos', 'fonte': 'Norton (2024)'},
        {'numero': '59%', 'texto': 'contra IA em relacionamento', 'fonte': 'Hapni (2025)'},
        {'numero': '59%', 'texto': 'gerentes culpam tecnologia', 'fonte': 'Robert Half (2025)'},
    ]), encoding='utf-8')
    fontes = cartoes.carregar_fontes(fontes_path)

    assert cartoes.casar_fonte('82%', '82% dizem se sentir sozinhos.', fontes) == 'Norton (2024)'
    assert cartoes.casar_fonte(
        '59%', '59% dos gerentes culpam tecnologia.', fontes
    ) == 'Robert Half (2025)'
    assert cartoes.casar_fonte('32%', '32% recontrataram depois.', fontes) == ''


def test_renderizar_cartao_png_1920x1080_com_e_sem_fonte(tmp_path):
    com_fonte = tmp_path / 'card_com_fonte.png'
    sem_fonte = tmp_path / 'card_sem_fonte.png'

    cartoes.renderizar_cartao('82%', 'dizem se sentir sozinhos', fonte='Norton', destino=com_fonte)
    cartoes.renderizar_cartao('82%', 'dizem se sentir sozinhos', fonte='', destino=sem_fonte)

    with Image.open(com_fonte) as im1, Image.open(sem_fonte) as im2:
        assert im1.size == (1920, 1080)
        assert im2.size == (1920, 1080)
        # Fundo preto no canto, texto desenhado no centro.
        assert im1.getpixel((0, 0)) == (0, 0, 0)
        assert im2.getpixel((0, 0)) == (0, 0, 0)
        assert im1.tobytes() != im2.tobytes()


def test_extrair_cartoes_respeita_cortes_duracao_e_image_modes(tmp_path):
    transcript = {
        'segments': [
            {
                'id': 0, 'start': 1.0, 'end': 4.0,
                'text': '82% dizem se sentir sozinhos.',
                'words': [
                    {'text': '82%', 'start': 1.0, 'end': 1.5},
                    {'text': 'dizem', 'start': 1.5, 'end': 2.0},
                    {'text': 'se', 'start': 2.0, 'end': 2.3},
                    {'text': 'sentir', 'start': 2.3, 'end': 2.8},
                    {'text': 'sozinhos.', 'start': 2.8, 'end': 3.8},
                ],
            },
            {
                'id': 1, 'start': 10.0, 'end': 16.0,
                'text': '63% usam aplicativo todo dia.',
                'words': [
                    {'text': '63%', 'start': 10.0, 'end': 10.6},
                    {'text': 'usam', 'start': 10.6, 'end': 11.2},
                    {'text': 'aplicativo', 'start': 11.2, 'end': 12.2},
                    {'text': 'todo', 'start': 12.2, 'end': 13.0},
                    {'text': 'dia.', 'start': 13.0, 'end': 15.8},
                ],
            },
        ]
    }
    # Corta o segmento 0 (retake), mantém o segmento 1.
    tl = build_timeline(20.0, [{'start': 0.5, 'end': 5.0}], 30.0)
    fontes = [{'numero': '63%', 'texto': 'usam aplicativo', 'fonte': 'Pesquisa X'}]
    itens = cartoes.extrair_cartoes(
        transcript, timeline=tl, fontes=fontes, out_dir=tmp_path / 'cards',
    )
    assert len(itens) == 1
    card = itens[0]
    assert card['term'] == '63%'
    assert card['start'] == 5.5  # 10.0 - 4.5 s cortados
    assert 2.5 <= card['end'] - card['start'] <= 4.0
    assert card['payload']['mode'] in models.IMAGE_MODES
    assert card['credit'] == 'Fonte: Pesquisa X'


def test_spec_aceita_fontes_roteiro(tmp_path):
    spec_path = tmp_path / 'spec.json'
    spec_path.write_text(json.dumps({
        'fontes_roteiro': 'fontes.json',
        'videos': [{'nome': 'v1', 'job': 'abc123'}],
    }), encoding='utf-8')
    spec = load_spec(spec_path)
    assert spec.caminho_fontes_roteiro(spec.videos[0]) == (tmp_path / 'fontes.json').resolve()


def test_rotulo_duvidoso_vai_para_revisao():
    from video_editor.finishing.cartoes import extrair_numero_e_rotulo, rotulo_confiavel
    casos = {
        'Uma pesquisa mostrou que 82% dizem se sentir sozinhos.': True,
        'E 59% admitiram que culpar a tecnologia pega melhor do que admitir problema de dinheiro.': False,
        'A cada 91% conta 94% do total.': False,
        'o produto ficou 5% mais cara': False,
    }
    for frase, esperado in casos.items():
        achado = extrair_numero_e_rotulo(frase)
        assert achado is not None, frase
        assert rotulo_confiavel(achado, frase)[0] is esperado, frase


def test_rotulo_tira_muleta_do_fim():
    from video_editor.finishing.cartoes import extrair_numero_e_rotulo
    achado = extrair_numero_e_rotulo('No Brasil 63% de quem usa app de namoro, sabe?')
    assert not achado['rotulo'].endswith('sabe')


def test_dinheiro_sem_fonte_e_pergunta_vao_para_revisao():
    from video_editor.finishing import cartoes
    piada = 'Então todas as pessoas do planeta vivendo com 600 reais, irmão.'
    ok, motivo = cartoes.rotulo_confiavel(cartoes.extrair_numero_e_rotulo(piada), piada)
    assert not ok and 'dinheiro' in motivo
    pergunta = 'Fica esse mil reais todo mês na sua conta?'
    ok, motivo = cartoes.rotulo_confiavel(dict(numero='mil reais', rotulo='todo mês na sua conta',
                                               tipo='dinheiro'), pergunta)
    assert not ok and 'pergunta' in motivo
    fato = 'Para 2026, o governador propôs 3.650 dólares, usando a conta antiga da lei.'
    achado = cartoes.extrair_numero_e_rotulo(fato)
    assert achado['tipo'] == 'dinheiro'
    assert cartoes.rotulo_confiavel(achado, fato)[1] != 'valor em dinheiro sem dizer de onde vem (pode ser piada ou hipótese)'


def test_ne_no_fim_nao_e_pergunta_e_sobra_de_mais_vai_para_revisao():
    from video_editor.finishing import cartoes
    assert not cartoes._e_pergunta('79% já começaram um relacionamento online, né?')
    assert cartoes._e_pergunta('Fica esse mil reais todo mês na sua conta?')
    ok, motivo = cartoes.rotulo_confiavel(
        dict(numero='8 mil', rotulo='pesquisa do Instituto Z mais jovens', tipo='escala'),
        'Uma pesquisa do Instituto Z mais 8 mil jovens.')
    assert not ok and 'sobra' in motivo
