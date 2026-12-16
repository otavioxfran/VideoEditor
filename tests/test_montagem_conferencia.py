"""Testes rápidos de `video_editor.montagem.conferencia` (sem rede, sem jobs/)."""
from video_editor.montagem import conferencia


def _fala(*itens):
    return [dict(w=w, s=s, e=e) for w, s, e in itens]


def test_conferir_detecta_palavra_faltando_com_tempo_vizinho():
    decididas = _fala(('uma', 0.0, 0.2), ('palavra', 0.2, 0.5),
                      ('importante', 0.5, 0.9), ('fica', 0.9, 1.2))
    final = _fala(('uma', 0.0, 0.2), ('palavra', 0.2, 0.5),
                  ('fica', 0.9, 1.2))
    resultado = conferencia.conferir(decididas, final)
    assert len(resultado['faltando']) == 1
    item = resultado['faltando'][0]
    assert 'importante' in item['palavra']
    assert item['tempo'] == 0.5
    assert resultado['sobrando'] == []
    assert resultado['taxa_acerto'] < 1.0


def test_conferir_detecta_palavra_sobrando_do_take_no_final():
    decididas = _fala(('a', 0.0, 0.2), ('conta', 0.2, 0.5))
    final = _fala(('a', 0.0, 0.2), ('conta', 0.2, 0.5),
                  ('conta', 0.6, 0.9), ('conta', 0.9, 1.1))
    resultado = conferencia.conferir(decididas, final)
    assert resultado['faltando'] == []
    assert len(resultado['sobrando']) == 2
    assert all('conta' in item['palavra'] for item in resultado['sobrando'])
    assert resultado['sobrando'][0]['s'] == 0.6
    assert resultado['sobrando'][0]['e'] == 0.9
    assert resultado['taxa_acerto'] < 1.0


def test_conferir_detecta_trocas():
    decididas = _fala(('casa', 0.0, 0.2), ('nova', 0.2, 0.4))
    final = _fala(('casa', 0.0, 0.2), ('velha', 0.2, 0.4))
    resultado = conferencia.conferir(decididas, final)
    assert len(resultado['trocadas']) == 1
    assert resultado['trocadas'][0]['esperado'] == 'nova'
    assert resultado['trocadas'][0]['final'] == 'velha'
    assert resultado['taxa_acerto'] == 0.5


def test_conferir_ignora_numero_por_extenso_contra_algarismo_e_contracoes():
    decididas = _fala(('quarenta', 0.0, 0.2), ('e', 0.2, 0.3),
                      ('dois', 0.3, 0.5), ('pra', 0.5, 0.7),
                      ('mim', 0.7, 0.9), ('tá', 0.9, 1.0))
    final = _fala(('42', 0.0, 0.5), ('para', 0.5, 0.7),
                  ('mim', 0.7, 0.9), ('está', 0.9, 1.0))
    resultado = conferencia.conferir(decididas, final)
    assert resultado['faltando'] == []
    assert resultado['sobrando'] == []
    assert resultado['trocadas'] == []
    assert resultado['taxa_acerto'] == 1.0


def test_conferir_ignora_muletas_isoladas():
    decididas = _fala(('hã', 0.0, 0.1), ('é', 0.1, 0.2),
                      ('hum', 0.2, 0.3), ('bom', 0.3, 0.5))
    final = _fala(('bom', 0.3, 0.5))
    resultado = conferencia.conferir(decididas, final)
    assert resultado['faltando'] == []
    assert resultado['sobrando'] == []
    assert resultado['taxa_acerto'] == 1.0


def test_conferir_gera_markdown_curto():
    resultado = conferencia.conferir(
        _fala(('uma', 0.0, 0.2), ('falta', 0.2, 0.4)),
        _fala(('uma', 0.0, 0.2)),
    )
    assert 'Conferência' in resultado['markdown']
    assert 'Taxa de acerto' in resultado['markdown']
    assert 'Faltando' in resultado['markdown']
    assert 'falta' in resultado['markdown']
    assert resultado['markdown'] == conferencia.texto_markdown(resultado)
