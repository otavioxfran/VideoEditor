"""`cli.py auditar`: pure checks on synthetic data, plus slow ones on a synthetic video (no network)."""
import json
import shutil
import subprocess
import sys

import numpy as np
import pytest

from video_editor.auditoria import emendas, fala, frames, relatorio, resolver, run, tela
from video_editor import verbatim
from video_editor.timeline import build_timeline


def palavras(texto, inicio=0.0, passo=0.3):
    return [dict(w=w, s=round(inicio + i * passo, 3), e=round(inicio + i * passo + passo * 0.8, 3), p=0.9)
            for i, w in enumerate(texto.split())]


# ---- numbers ----

@pytest.mark.parametrize('texto,valor', [
    ('82%', 82), ('oitenta e dois por cento', 82), ('14 mil pessoas', 14000), ('três milhões', 3e6),
    ('R$ 1.200', 1200), ('1,5 bilhão', 1.5e9), ('um milhão', 1e6), ('cento e vinte e três', 123),
    ('dois mil e vinte', 2020), ('14.000', 14000),
])
def test_numeros_digitos_e_por_extenso(texto, valor):
    achados = fala.numeros([(w, 0.0) for w in texto.split()])
    assert [v for v, _, _ in achados] == [pytest.approx(valor)]


def test_numeros_ignora_artigo_um():
    assert fala.numeros([(w, 0) for w in 'um cara falou com uma amiga'.split()]) == []


def test_comparar_numeros_acusa_card_diferente_da_fala():
    tela_ = [(82.0, 10, '82% dizem se sentir sozinhos')]
    falados = fala.numeros([(w['w'], w['s']) for w in palavras('setenta e dois por cento dos brasileiros', 11)])
    achado, = fala.comparar_numeros(tela_, falados)
    assert achado['valor_tela'] == 82 and achado['valor_fala'] == 72 and achado['t'] == 10


def test_comparar_numeros_aceita_igual_e_ignora_numero_de_outro_assunto():
    tela_ = [(82.0, 10, '82%'), (14.0, 30, '14 países')]
    falados = [(82.0, 11, 'oitenta e dois'), (14000.0, 31, '14 mil'), (3.0, 32, 'três')]
    assert fala.comparar_numeros(tela_, falados) == []
    assert fala.comparar_numeros([(40.0, 5, '40 anos')], [(2.0, 6, 'dois')]) == []


# ---- speech ----

def test_frases_repetidas_acha_retomada_e_ignora_distante():
    frase = 'desconfie de quem demite pelo celular sem explicar'
    ws = palavras(f'olha {frase} e depois {frase} acabou')
    achado, = fala.frases_repetidas(ws)
    assert achado['texto'] == frase and achado['palavras'] == 8
    longe = palavras(f'olha {frase}') + palavras(f'{frase} fim', inicio=200)
    assert fala.frases_repetidas(longe) == []


def test_frases_repetidas_ignora_ngrama_so_de_palavras_vazias():
    assert fala.frases_repetidas(palavras('e que a gente e que a gente')) == []


def test_tropecos_repeticao_e_comeco_cortado():
    tipos = {(x['tipo'], x['texto']) for x in fala.tropecos(palavras('então eu eu acho que o tra trabalho cansa'))}
    assert ('repetição', 'eu eu') in tipos
    assert ('começo cortado', 'tra trabalho') in tipos


def test_tropecos_nao_acusa_repeticao_enfatica():
    assert fala.tropecos(palavras('não não é isso')) == []


def test_fragmentos_reticencias_e_retomada():
    segs = [dict(texto='Acho que o país mais...', s=14.7, e=16.0),
            dict(texto='Por que a taxa de incels está aumentando?', s=16.5, e=21.0),
            dict(texto='A lei Felca', s=30.0, e=31.0),
            dict(texto='A lei Felca proíbe isso tudo.', s=31.5, e=34.0)]
    out = fala.fragmentos(segs, emendas=[16.2])
    assert [(x['t'], x['emenda']) for x in out] == [(14.7, 16.2), (30.0, None)]
    assert 'retomada' in out[1]['motivo']


def test_voz_sem_palavra():
    voz = np.zeros(500, bool)
    voz[100:150] = True  # 0.5 s of voice, no word
    voz[300:340] = True  # covered by a word
    achado, = fala.voz_sem_palavra(voz, [dict(w='oi', s=3.0, e=3.4)])
    assert achado['t'] == 1.0 and achado['dur'] == 0.5


# ---- joins and removed speech ----

def test_emendas_corta_palavra_atropelada_e_buraco():
    voz = np.zeros(3000, bool)  # 30 s, 10 ms frames
    voz[0:900] = True  # cut 1 at 5.00-5.03 lands inside voice (word cut in half)
    voz[1000:1195] = voz[1205:1400] = True  # cut 2 at 11.97-12.03 keeps only 0.02 s of pause on each side
    voz[1500:1600] = voz[2400:2500] = True  # cut 3 at 17-23 keeps 1.0 s of silence on each side
    tl = build_timeline(30, [dict(start=5.0, end=5.03), dict(start=11.97, end=12.03), dict(start=17.0, end=23.0)])
    out = emendas.analisar_emendas(voz, tl, offset=2.0)
    probs = [e['problemas'] for e in out]
    assert probs[0] and 'corta palavra' in probs[0][0]
    assert probs[1] == ['emenda atropelada']
    assert probs[2] == ['buraco']
    assert out[0]['t'] == pytest.approx(7.0)


def test_fala_removida_lista_cortes_com_fala():
    ws = [('Acho', 10.1, 10.4), ('que', 10.4, 10.5), ('é', 10.5, 10.6), ('o', 10.6, 10.7), ('Japão.', 10.7, 11.2),
          ('Mas', 20.2, 20.4), ('fica', 30.0, 30.3)]
    tl = build_timeline(40, [dict(start=10.0, end=11.5), dict(start=20.0, end=22.0), dict(start=29.9, end=30.4)])
    item, = emendas.fala_removida(ws, tl, offset=4.0)
    assert item['texto'] == 'Acho que é o Japão.' and item['t'] == pytest.approx(14.0) and item['dur'] == 1.5


# ---- on-screen text ----

PT = ('a pesquisa da norton com mais de catorze mil pessoas diz que os brasileiros se sentem sozinhos '
      'como fazer amigos no trabalho um cara influente vai anunciar').split() * 2


def test_texto_espelhado_so_quando_espelho_le_palavras_novas():
    ocr = {10: ['82% dizem se sentir sozinhos'], 11: [], 12: []}
    esp = {11: ['pesquisa norton pessoas'], 12: ['pesquisa norton pessoas'], 10: ['somnizos ritnes es mezid']}
    grupo, = tela.texto_espelhado(ocr, esp, PT)
    assert (grupo['t'], grupo['fim']) == (11, 12) and grupo['textos'] == ['pesquisa norton pessoas']


def test_texto_espelhado_capa_de_livro_quebrada_em_linhas():
    # "influenciar" is never said: its letter trigrams ("influente", "anunciar") carry it.
    # Mirrored text read straight ("dBOB", "sgJot") is not Portuguese and does not count.
    esp = {486: ['Como fazer', 'amigos e', 'influenciar', 'pessoas'], 492: ['7411$'], 493: ['pessoas'],
           57: ['Bia', 'dBOB', 'esib', 'sgJot', '9jnA']}
    grupo, = tela.texto_espelhado({486: ['ornoO 9 eopirns'], 492: [], 493: [], 57: []}, esp, PT)
    assert grupo['t'] == 486 and grupo['textos'] == ['Como fazer', 'amigos e', 'influenciar', 'pessoas']
    assert not tela.plausivel('sgjot', tela.trigramas(PT)) and tela.plausivel('influenciar', tela.trigramas(PT))


def test_numeros_novos_so_quando_aparecem():
    ocr = {0: ['82% dos brasileiros'], 1: ['82% dos brasileiros'], 2: [], 3: ['14 mil pessoas'], 20: ['82%']}
    assert [(v, t) for v, t, _ in tela.numeros_novos(ocr)] == [(82.0, 0), (14000.0, 3), (82.0, 20)]


def test_ler_e_gravar_tsv(tmp_path):
    p = tmp_path / 'ocr.tsv'
    tela.gravar_tsv(p, {3: ['linha um', 'linha dois'], 1: []}, cabecalho='sig')
    assert tela.ler_tsv(p) == {1: [], 3: ['linha um', 'linha dois']}


# ---- frame alarms (arrays) ----

def test_alarmes_congelado_webcam_preto_flash():
    fps = 10
    n = 100
    luma, lw = np.full(n, 100.0), np.full(n, 100.0)
    d1, dw = np.full(n, 3.0), np.full(n, 3.0)
    d1[20:30] = dw[20:30] = 0.0  # 1 s whole picture frozen, webcam too
    dw[50:55] = 0.0  # webcam alone frozen 0.5 s
    d1[85:95] = 0.0  # mind map still while the webcam talks: normal
    luma[70:80] = lw[70:80] = 2.0  # 1 s black
    luma[60:66] = 2.0  # dark mind map with the webcam on: not black
    out = frames.alarmes(luma, lw, d1, dw, [(40, 1, 50.0)], fps)
    tipos = [(a['tipo'], a['t']) for a in out]
    assert tipos == [('imagem congelada', 2.0), ('flash', 4.0), ('webcam parada', 5.0), ('preto', 7.0)]


# ---- resolver ----

def _job(tmp_path, job_id='abc', fonte=120.0, corte=(10, 30), revisao=7, edit_rev=7):
    jd = tmp_path / 'jobs' / job_id
    (jd / 'exports' / 'e1').mkdir(parents=True)
    (jd / 'job.json').write_text(json.dumps(dict(name='x', source=dict(path=str(tmp_path / 'raw.mp4')),
                                                 media=dict(duration=fonte, fps=30))), encoding='utf-8')
    cuts = [dict(start=corte[0], end=corte[1])]
    (jd / 'edit.json').write_text(json.dumps(dict(revision=edit_rev, cuts=cuts)), encoding='utf-8')
    tl = build_timeline(fonte, cuts)
    (jd / 'exports' / 'e1' / 'export.json').write_text(json.dumps(dict(state='complete', completed_at='2026-12-01')),
                                                       encoding='utf-8')
    (jd / 'exports' / 'e1' / 'snapshot.json').write_text(json.dumps(dict(revision=revisao, timeline=tl)), encoding='utf-8')
    return jd


def test_resolver_casa_export_e_calcula_gancho(tmp_path, monkeypatch):
    _job(tmp_path, edit_rev=9)
    final = tmp_path / 'v2' / 'meu-video-final.mp4'
    final.parent.mkdir()
    final.write_bytes(b'x')
    monkeypatch.setattr(resolver, 'duracao', lambda v: 104.5)
    monkeypatch.setattr(resolver, 'mapa_privado', lambda repo=None: {})
    r = resolver.resolver('meu-video', jobs_dir=tmp_path / 'jobs', finais=tmp_path / 'v2')
    assert r['job_id'] == 'abc' and r['export_id'] == 'e1' and r['offset'] == pytest.approx(4.5)
    assert any('deduzido' in a for a in r['avisos']) and any('revisão 7' in a for a in r['avisos'])


def test_resolver_erro_sem_job(tmp_path, monkeypatch):
    (tmp_path / 'jobs').mkdir()
    (tmp_path / 'v2').mkdir()
    (tmp_path / 'v2' / 'nada-final.mp4').write_bytes(b'x')
    monkeypatch.setattr(resolver, 'duracao', lambda v: 50.0)
    monkeypatch.setattr(resolver, 'mapa_privado', lambda repo=None: {})
    with pytest.raises(resolver.AuditoriaErro):
        resolver.resolver('nada', jobs_dir=tmp_path / 'jobs', finais=tmp_path / 'v2')


def test_mapa_privado_le_sem_importar(tmp_path):
    pasta = tmp_path / 'private' / 'fase1'
    pasta.mkdir(parents=True)
    (pasta / 'gancho.py').write_text('import nao_existe\nGANCHOS = {"a": ("job-a", [(1, 2)])}\n', encoding='utf-8')
    (pasta / 'fase1.py').write_text('VIDEOS = {"b": "job-b"}\n', encoding='utf-8')
    assert resolver.mapa_privado(tmp_path) == {'a': 'job-a', 'b': 'job-b'}


def test_relatorio_mostra_etapas_puladas(tmp_path):
    r = dict(nome='v', video=tmp_path / 'v.mp4', duracao=61.0, job_id='j', export_id=None, revisao=1, offset=0.0,
             avisos=['cuidado'])
    md = relatorio.montar(dict(resolvido=r, pulado=dict(fala='pulado (--pular fala)'), gerado_em='hoje', segundos=1,
                               fala_removida=[dict(t=65.0, dur=2.0, fonte=[1.0, 3.0], texto='piada boa')]))
    assert '# Auditoria — v' in md and '**Aviso:** cuidado' in md and 'Não rodou: pulado (--pular fala)' in md
    assert '| 1:05.0 | 2.0 s | 1.0–3.0 | piada boa |' in md


# ---- slow: synthetic video ----

def _video_sintetico(path, fps=30):
    """6 s: smoothly moving picture, 1 s frozen at 2 s, one white frame at 4 s, 0.5 s black at 5 s; with a tone."""
    w, h = 320, 180
    xs = np.arange(w)[None, :, None]
    quadros = []
    for i in range(6 * fps):
        t = i / fps
        k = i if not 2.0 <= t < 3.0 else 2 * fps
        img = ((xs + 2 * k + np.arange(h)[:, None, None]) % 256).astype(np.uint8).repeat(3, axis=2)
        if i == 4 * fps:
            img = np.full((h, w, 3), 255, np.uint8)
        if 5.0 <= t < 5.5:
            img = np.zeros((h, w, 3), np.uint8)
        quadros.append(img)
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}',
           '-r', str(fps), '-i', '-', '-f', 'lavfi', '-i', 'sine=frequency=440:duration=6', '-shortest',
           '-c:v', 'libx264', '-qp', '0', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(path)]
    subprocess.run(cmd, input=b''.join(q.tobytes() for q in quadros), check=True)
    return path


ffmpeg = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg ausente')


@pytest.mark.slow
@ffmpeg
def test_frames_no_video_sintetico(tmp_path):
    video = _video_sintetico(tmp_path / 'v.mp4')
    info = resolver.info_video(video)
    out = frames.medir(video, info)
    assert out['frames'] == 180
    tipos = {a['tipo']: a['t'] for a in out['alarmes']}
    assert tipos['imagem congelada'] == pytest.approx(2.033, abs=0.05)
    assert tipos['flash'] == pytest.approx(4.0, abs=0.05)
    assert tipos['preto'] == pytest.approx(5.0, abs=0.05)


@pytest.mark.slow
@ffmpeg
def test_auditar_ponta_a_ponta_sem_whisper_nem_ocr(tmp_path, monkeypatch):
    jd = _job(tmp_path, fonte=8.0, corte=(3, 5))  # export = 6 s, the length of the synthetic final
    (tmp_path / 'v2').mkdir()
    video = _video_sintetico(tmp_path / 'v2' / 'teste-final.mp4')
    (jd / 'transcript.json').write_text(json.dumps(dict(segments=[dict(words=[
        dict(text=w, start=3.2 + i * 0.3, end=3.4 + i * 0.3) for i, w in enumerate('uma piada que foi cortada'.split())])])),
        encoding='utf-8')
    (jd / 'audio').mkdir()
    shutil.copy(video, jd / 'audio' / 'extracted_16k.wav')  # any audio ffmpeg can read
    monkeypatch.setattr(resolver, 'mapa_privado', lambda repo=None: {'teste': 'abc'})
    monkeypatch.setattr(verbatim, 'disponivel', lambda: False)  # this test covers the Whisper path
    monkeypatch.setattr(fala, 'transcrever', lambda au, **k: dict(
        modelo=fala.MODELO, palavras=palavras('o card diz setenta e dois por cento e eu eu repito'),
        segmentos=[dict(texto='o card diz setenta e dois por cento', s=0.0, e=2.0)]))
    monkeypatch.setattr(tela, 'ocr_disponivel', lambda: True)
    monkeypatch.setattr(tela, 'ler_tela', lambda video, cache=None, cabecalho='': (
        {0: ['82% dizem'], 1: ['82% dizem']}, {}, set()))
    antes = sorted(p.name for p in jd.rglob('*'))
    destino = run.auditar('teste', out=tmp_path / 'rel', jobs_dir=tmp_path / 'jobs', finais=tmp_path / 'v2', log=lambda *a: None)
    md = destino.read_text(encoding='utf-8')
    assert sorted(p.name for p in jd.rglob('*')) == antes  # jobs/ untouched
    assert 'imagem congelada' in md and 'flash' in md and 'preto' in md
    assert 'eu eu' in md  # stumble from the final transcription
    assert '82% dizem' in md and '72%' in md  # card x speech, spoken number normalized
    assert 'uma piada que foi cortada' in md  # removed speech
    assert (tmp_path / 'rel' / 'teste-fala.json').exists()


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != 'win32' or not tela.ocr_disponivel(), reason='OCR do Windows só no Windows')
def test_ocr_windows_le_texto_e_acha_espelhado(tmp_path):
    import cv2
    img = np.full((360, 1280, 3), 255, np.uint8)
    cv2.putText(img, 'PESQUISA COM PESSOAS', (40, 200), cv2.FONT_HERSHEY_SIMPLEX, 2.4, (0, 0, 0), 6)
    normal, espelho = tmp_path / 'n', tmp_path / 'e'
    normal.mkdir()
    espelho.mkdir()
    cv2.imwrite(str(normal / '00001.png'), cv2.flip(img, 1))  # on screen it is mirrored
    cv2.imwrite(str(espelho / '00001.png'), img)  # flipped back, it reads
    ocr = tela.rodar_ocr(normal, tmp_path / 'n.tsv')
    esp = tela.rodar_ocr(espelho, tmp_path / 'e.tsv')
    assert 'PESQUISA' in ' '.join(esp[1]).upper()
    grupo, = tela.texto_espelhado(ocr, esp, ['pesquisa', 'com', 'pessoas'] * 2)
    assert grupo['t'] == 1
