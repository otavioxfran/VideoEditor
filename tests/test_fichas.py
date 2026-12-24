import json

import numpy as np
from PIL import Image

from video_editor.auditoria import fichas
from video_editor.auditoria.run import _alertas_por_emenda

KEEPS = [
    dict(source_start=0.0, source_end=2.0, output_start=0.0, output_end=2.0),
    dict(source_start=5.0, source_end=8.0, output_start=2.0, output_end=5.0),
    dict(source_start=8.5, source_end=10.0, output_start=5.0, output_end=6.5),
]
PALAVRAS = [('um', 0.5, 0.8), ('dois', 1.2, 1.6), ('tres', 2.5, 2.9), ('quatro', 3.0, 3.4),
            ('cinco', 5.2, 5.6), ('seis', 6.0, 6.4), ('respira', 8.1, 8.3), ('sete', 9.0, 9.3)]


def test_palavras_finais_drop_cut_words_and_use_final_time():
    finais = fichas.palavras_finais(PALAVRAS, KEEPS, offset=1.0)
    assert [w for w, _ in finais] == ['um', 'dois', 'cinco', 'seis', 'sete']
    tempo = dict(finais)
    assert abs(tempo['cinco'] - (2.0 + 0.4 + 1.0)) < 1e-9
    assert abs(tempo['sete'] - (5.0 + 0.65 + 1.0)) < 1e-9


def test_textos_show_heard_words_around_the_join_and_what_was_cut():
    finais = fichas.palavras_finais(PALAVRAS, KEEPS, offset=0.0)
    antes, cortado, depois = fichas.textos(1, KEEPS, 0.0, PALAVRAS, finais)
    assert antes == 'um dois'
    assert cortado == 'tres quatro'
    assert depois == 'cinco seis'
    # the second join: "before" is in final time, so the earlier cut does not leak in
    assert fichas.textos(2, KEEPS, 0.0, PALAVRAS, finais) == ('seis', 'respira', 'sete')


def test_emendas_com_fala_only_lists_joins_that_removed_words():
    assert fichas.emendas_com_fala(KEEPS, PALAVRAS) == [1, 2]
    assert fichas.emendas_com_fala(KEEPS, [('um', 0.5, 0.8)]) == []


def test_palavras_fonte_prefers_the_literal_transcription(tmp_path):
    (tmp_path / 'editorial').mkdir()
    (tmp_path / 'editorial' / 'verbatim.json').write_text(
        json.dumps(dict(palavras=[dict(w='éé', s=1.0, e=1.2)])), encoding='utf-8')
    transcript = tmp_path / 'transcript.json'
    transcript.write_text(json.dumps(dict(segments=[dict(words=[dict(text='oi', start=0, end=1)])])),
                          encoding='utf-8')
    assert fichas.palavras_fonte(tmp_path, transcript) == [('éé', 1.0, 1.2)]
    (tmp_path / 'editorial' / 'verbatim.json').unlink()
    assert fichas.palavras_fonte(tmp_path, transcript) == [('oi', 0.0, 1.0)]


def test_escolher_picks_frames_on_each_side_of_the_join():
    quadros = np.arange(80, dtype=np.uint8).reshape(80, 1, 1, 1) * np.ones((1, 2, 2, 3), np.uint8)
    antes, depois = fichas._escolher(quadros, t=2.0, inicio=0.0, fps=30)
    assert [int(q[0, 0, 0]) for q in antes] == [29, 44, 53, 59]
    assert [int(q[0, 0, 0]) for q in depois] == [60, 66, 75, 79]


def test_desenhar_writes_a_phone_sized_card(tmp_path):
    quadro = np.zeros((fichas.QUADRO_H, fichas.QUADRO_W, 3), np.uint8)
    audio = np.sin(np.linspace(0, 400, 16000 * 6)).astype(np.float32)
    destino = fichas.desenhar(tmp_path / 'f.jpg', 3, 2.0, 4.6, [quadro] * 4, [quadro] * 4, audio,
                              16000, 'antes ' * 30, 'cortado ' * 40, 'depois', alertas=['buraco'])
    with Image.open(destino) as img:
        assert img.width == fichas.LARGURA
        assert img.height > 800


def test_alertas_por_emenda_maps_problems_to_the_nearest_join():
    d = dict(emendas=[dict(t=2.1, problemas=['palavra cortada'])],
             alarmes_visuais=[dict(t=5.0, tipo='pulo de rosto'), dict(t=4.0, tipo='flash')])
    assert _alertas_por_emenda(d, KEEPS, 0.0) == {1: ['palavra cortada'], 2: ['pulo de rosto']}
