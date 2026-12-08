import subprocess

import pytest

from video_editor.finishing import cutout, sound


def test_new_kinds_use_the_users_file_or_fall_back(tmp_path):
    folder = tmp_path / 'sons'
    folder.mkdir()
    (folder / 'kaching.mp3').write_bytes(b'x')
    (folder / 'pop.wav').write_bytes(b'x')
    assert sound.effect_file('kaching', tmp_path, folder) == folder / 'kaching.mp3'
    # No ding of the user's own: the closest effect (pop) stands in.
    assert sound.effect_file('ding', tmp_path, folder) == folder / 'pop.wav'
    with pytest.raises(ValueError):
        sound.effect_file('fart', tmp_path, folder)


@pytest.mark.slow
def test_whoosh_is_synthesized_once_and_reused(tmp_path):
    vazio = tmp_path / 'sem-sons'
    primeiro = sound.effect_file('whoosh', tmp_path / 'work', vazio)
    assert primeiro.is_file() and primeiro.name == 'whoosh.wav'
    import wave
    with wave.open(str(primeiro)) as wav:
        dur = wav.getnframes() / wav.getframerate()
    assert dur == pytest.approx(0.55, abs=0.05)
    antes = primeiro.stat().st_mtime_ns
    assert sound.effect_file('whoosh', tmp_path / 'work', vazio).stat().st_mtime_ns == antes


def test_cutout_reuses_the_cache_beside_the_image(tmp_path):
    imagem = tmp_path / 'foto.png'
    imagem.write_bytes(b'png')
    cache = cutout.cache_path(imagem)
    assert cache.name == 'foto.cutout.png'
    cache.write_bytes(b'recorte')
    assert cutout.cutout(imagem) == cache
