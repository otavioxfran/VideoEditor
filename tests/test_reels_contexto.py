"""Testes sem rede do motor de contexto (Wikimedia Commons)."""
import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from video_editor.reels import contexto


@pytest.fixture(autouse=True)
def _sem_chave_pexels_por_padrao(monkeypatch, tmp_path):
    monkeypatch.delenv('PEXELS_API_KEY', raising=False)
    monkeypatch.setattr(contexto, 'ENV_PATH', tmp_path / 'sem.env')


# --------------------------------------------------------------------------- licença


@pytest.mark.parametrize('licenca', [
    'CC0', 'CC0 1.0', 'Public domain', 'CC BY 4.0', 'CC BY-SA 4.0',
    'cc-by-sa-3.0', 'Creative Commons Attribution 4.0',
])
def test_licenca_aceita_cc0_dominio_publico_ccby_e_ccbysa(licenca):
    ext = {'LicenseShortName': {'value': licenca},
           'LicenseUrl': {'value': 'https://creativecommons.org/licenses/by-sa/4.0/'}}
    assert contexto.licenca_aceita(ext)


@pytest.mark.parametrize('licenca', [
    'CC BY-NC 4.0', 'CC BY-ND 4.0', 'CC BY-NC-SA 4.0', 'Fair use', 'fair use',
    'All rights reserved', 'GFDL', '', 'Copyrighted',
])
def test_licenca_rejeita_nc_nd_fair_use_e_sem_licenca(licenca):
    ext = {'LicenseShortName': {'value': licenca}}
    assert not contexto.licenca_aceita(ext)


def test_licenca_rejeita_quando_um_campo_tem_nc_mesmo_com_shortname_ccby():
    ext = {'LicenseShortName': {'value': 'CC BY 4.0'},
           'UsageTerms': {'value': 'Creative Commons Attribution-NonCommercial 4.0'}}
    assert not contexto.licenca_aceita(ext)


def test_licenca_sem_extmetadata_e_rejeitada():
    assert not contexto.licenca_aceita({})
    assert not contexto.licenca_aceita(None)


# --------------------------------------------------------------------------- 429 e ritmo


class _RespostaFalsa:
    def __init__(self, status=200, headers=None, dados=None, conteudo=b''):
        self.status_code = status
        self.headers = headers or {}
        self._dados = dados if dados is not None else {}
        self.content = conteudo
        self.text = json.dumps(self._dados)

    def json(self):
        return self._dados

    def iter_content(self, chunk_size=1024):
        yield self.content

    def close(self):
        pass


def test_cliente_429_respeita_retry_after_e_limita_tentativas(monkeypatch):
    relogio = {'t': 100.0, 'dormiu': []}

    def dormir(seg):
        relogio['dormiu'].append(seg)
        relogio['t'] += seg

    monkeypatch.setattr(contexto.time, 'sleep', dormir)
    monkeypatch.setattr(contexto.time, 'monotonic', lambda: relogio['t'])

    respostas = [
        _RespostaFalsa(429, {'Retry-After': '25'}),
        _RespostaFalsa(200, dados={'ok': True}),
    ]
    chamadas = []

    class Sessao:
        def get(self, url, headers=None, **kwargs):
            chamadas.append((relogio['t'], url, headers))
            return respostas.pop(0)

    cliente = contexto.ClienteCommons(sessao=Sessao())
    resposta = cliente.obter(contexto.API_URL, params={'a': 1})
    assert resposta.status_code == 200
    assert len(chamadas) == 2
    assert chamadas[0][2]['User-Agent'] == 'video-search-script/1.0'
    # esperou o Retry-After (25 s > 20 s) e a requisição seguinte saiu depois disso
    assert relogio['dormiu'] == [25.0]
    assert chamadas[1][0] - chamadas[0][0] == pytest.approx(25.0)

    # sempre 429: no máximo 3 novas tentativas (4 chamadas) e depois erro
    class Sessao429:
        def __init__(self):
            self.n = 0

        def get(self, url, headers=None, **kwargs):
            self.n += 1
            return _RespostaFalsa(429, {'Retry-After': '1'})

    sessao = Sessao429()
    relogio['dormiu'].clear()
    cliente2 = contexto.ClienteCommons(sessao=sessao)
    with pytest.raises(contexto.ContextoError, match='429'):
        cliente2.obter(contexto.API_URL)
    assert sessao.n == 6
    assert len(relogio['dormiu']) == 5
    assert all(espera >= 3.0 for espera in relogio['dormiu'])


def test_cliente_espaca_requisicoes_normais_em_pelo_menos_3s(monkeypatch):
    relogio = {'t': 0.0, 'dormiu': [], 'inicios': []}

    def dormir(seg):
        relogio['dormiu'].append(seg)
        relogio['t'] += seg

    monkeypatch.setattr(contexto.time, 'sleep', dormir)
    monkeypatch.setattr(contexto.time, 'monotonic', lambda: relogio['t'])

    class Sessao:
        def get(self, url, headers=None, **kwargs):
            relogio['inicios'].append(relogio['t'])
            return _RespostaFalsa(200, dados={'query': {'pages': {}}})

    cliente = contexto.ClienteCommons(sessao=Sessao())
    cliente.obter(contexto.API_URL)
    cliente.obter(contexto.API_URL)
    cliente.obter(contexto.API_URL)
    assert len(relogio['inicios']) == 3
    assert relogio['inicios'][1] - relogio['inicios'][0] == pytest.approx(8.0)
    assert relogio['inicios'][2] - relogio['inicios'][1] == pytest.approx(8.0)
    assert relogio['dormiu'] == [8.0, 8.0]


# --------------------------------------------------------------------------- preferência


def _pagina_video(titulo, url, tamanho, largura, altura, duracao, derivados=None,
                  licenca='CC BY-SA 4.0'):
    info = {
        'url': url, 'size': tamanho, 'width': largura, 'height': altura,
        'mime': 'video/webm', 'duration': duracao,
        'descriptionurl': f'https://commons.wikimedia.org/wiki/File:{titulo}',
        'extmetadata': {
            'LicenseShortName': {'value': licenca},
            'LicenseUrl': {'value': 'https://creativecommons.org/licenses/by-sa/4.0/'},
            'Artist': {'value': '<a href="x">Ana Silva</a>'},
        },
    }
    if derivados:
        info['derivatives'] = derivados
    return {'title': f'File:{titulo}', 'videoinfo': [info]}


def test_preferencia_escolhe_720p_transcodificado_quando_original_e_maior():
    derivados = [
        {'src': 'https://upload.example/arquivo.480p.webm', 'height': 480,
         'type': 'video/webm'},
        {'src': 'https://upload.example/arquivo.720p.webm', 'height': 720,
         'type': 'video/webm'},
        {'src': 'https://upload.example/arquivo.1080p.webm', 'height': 1080,
         'type': 'video/webm'},
    ]
    pag = _pagina_video('Grande.webm', 'https://upload.example/original.webm',
                        200 * 1024 * 1024, 3840, 2160, 20.0, derivados)
    cand = contexto._candidato_de_pagina(pag, 'video')
    assert cand is not None
    assert cand['url_download'].endswith('arquivo.720p.webm')
    assert cand['extensao'] == '.webm'
    assert cand['credito'] == 'Grande.webm — Ana Silva, CC BY-SA 4.0'


def test_original_pequeno_usa_o_proprio_original():
    pag = _pagina_video('Pequeno.mp4', 'https://upload.example/pequeno.mp4',
                        5 * 1024 * 1024, 1280, 720, 8.0)
    cand = contexto._candidato_de_pagina(pag, 'video')
    assert cand['url_download'] == 'https://upload.example/pequeno.mp4'


def test_preferencia_ordena_video_720p_longo_pequeno_primeiro():
    bons = _pagina_video('Bom.mp4', 'https://x/bom.mp4', 10_000_000, 1280, 720, 8.0)
    ruins = _pagina_video('Ruim.mp4', 'https://x/ruim.mp4', 300_000_000, 640, 360, 1.0)
    cliente = _ClienteFalso({
        'filetype:video': [ {'title': 'File:Ruim.mp4', 'videoinfo': ruins['videoinfo']},
                            {'title': 'File:Bom.mp4', 'videoinfo': bons['videoinfo']} ]
    })
    _id, _tipo, _min_s, candidatos = contexto._buscar_candidatos_item(
        cliente, {'id': 'x', 'termos': ['teste'], 'tipo': 'video', 'min_s': 3})
    assert candidatos[0]['titulo'] == 'Bom.mp4'


# --------------------------------------------------------------------------- trecho de vídeo


def _quadro_movimento(i, w=160, h=90):
    img = np.full((h, w), 70, dtype=np.float32)
    x = (i * 7) % (w - 40)
    img[20:70, x:x + 40] = 220
    img[10:80, (x + 50) % (w - 20):(x + 50) % (w - 20) + 15] = 160
    return img


def test_melhor_trecho_evita_quadros_pretos_corte_e_prefere_movimento():
    fps = 10.0
    quadros = []
    # 0-0.9 s: preto (inválido)
    for _ in range(10):
        quadros.append(np.zeros((90, 160), dtype=np.float32))
    # 1.0-1.9 s: parado (válido, sem movimento)
    for _ in range(10):
        quadros.append(np.full((90, 160), 100, dtype=np.float32))
    # 2.0-3.4 s: movimento
    for i in range(15):
        quadros.append(_quadro_movimento(i))
    # 3.5-4.9 s: outro plano parado (corte > 40 na entrada)
    for _ in range(15):
        quadros.append(np.full((90, 160), 210, dtype=np.float32))
    inicio = contexto.escolher_trecho(quadros, fps, min_s=1.0)
    assert 2.0 <= inicio <= 2.5
    assert inicio + 1.0 <= 3.5 + 1e-6


def test_melhor_trecho_nao_atravessa_corte_de_cena():
    fps = 10.0
    quadros = []
    # 0-0.4 s: movimento curto (não cabe 1 s sem cruzar o corte)
    for i in range(5):
        quadros.append(_quadro_movimento(i))
    # corte para outro padrão de movimento por 1.6 s
    for i in range(16):
        img = np.full((90, 160), 40, dtype=np.float32)
        x = int((i * 9) % 90)
        img[:, x:x + 50] = 240
        quadros.append(img)
    inicio = contexto.escolher_trecho(quadros, fps, min_s=1.0)
    assert inicio >= 0.5 - 1e-6
    assert inicio + 1.0 <= 2.1 + 1e-6


def _criar_video_sintetico(caminho, fps=10, w=160, h=90):
    writer = cv2.VideoWriter(str(caminho), cv2.VideoWriter_fourcc(*'mp4v'),
                             fps, (w, h))
    assert writer.isOpened(), 'VideoWriter indisponível neste ambiente'
    for i in range(60):  # 6 s
        if i < 15:
            frame = np.full((h, w, 3), 100, dtype=np.uint8)  # parado
        elif i < 45:
            frame = np.full((h, w, 3), 60, dtype=np.uint8)
            x = (i * 7) % (w - 40)
            frame[20:70, x:x + 40] = (230, 230, 230)  # movimento
            frame[10:80, (x + 50) % (w - 20):(x + 50) % (w - 20) + 15] = (160, 160, 160)
        else:
            frame = np.full((h, w, 3), 205, dtype=np.uint8)  # outro plano parado
        writer.write(frame)
    writer.release()
    return caminho


def test_melhor_trecho_e_miniatura_de_video_sintetico_em_arquivo(tmp_path):
    video = _criar_video_sintetico(tmp_path / 'sintetico.mp4')
    inicio = contexto.melhor_trecho_video(video, 2.0)
    assert 1.5 <= inicio <= 2.5
    assert inicio + 2.0 <= 4.5 + 0.2
    miniatura = contexto.gerar_miniatura_video(video, inicio, 2.0)
    assert miniatura.width == 320 * 3 and miniatura.height == 180


# --------------------------------------------------------------------------- fluxo e JSON


class _ClienteFalso:
    intervalo = 0.0

    def __init__(self, paginas_por_busca):
        self.paginas_por_busca = paginas_por_busca
        self.chamadas = []

    def obter(self, url, params=None, stream=False, timeout=60):
        self.chamadas.append(dict(params or {}))
        chave = ''
        busca = str((params or {}).get('gsrsearch') or '')
        for nome in self.paginas_por_busca:
            if nome in busca:
                chave = nome
                break
        return _RespostaFalsa(200, dados={'query': {'pages': {
            str(i): pagina for i, pagina in
            enumerate(self.paginas_por_busca.get(chave, []))
        }}})


def test_processar_plano_salva_midia_fonte_miniatura_json_e_folha(tmp_path):
    fonte_dir = tmp_path / 'origem'
    fonte_dir.mkdir()
    video = _criar_video_sintetico(fonte_dir / 'video.mp4')
    imagem = fonte_dir / 'foto.jpg'
    Image.new('RGB', (800, 600), (80, 150, 210)).save(imagem)

    paginas_video = [
        {
            'title': 'File:Proibido.mp4',
            'videoinfo': [{
                'url': 'https://upload.example/proibido.mp4', 'size': 1000,
                'width': 1280, 'height': 720, 'mime': 'video/mp4', 'duration': 6.0,
                'descriptionurl': 'https://commons.example/proibido',
                'extmetadata': {
                    'LicenseShortName': {'value': 'CC BY-NC 4.0'},
                    'Artist': {'value': 'Nao Pode'},
                },
            }],
        },
        _pagina_video('Toronto street.mp4', 'https://upload.example/video.mp4',
                      5_000_000, 1280, 720, 6.0),
    ]
    paginas_imagem = [{
        'title': 'File:Toronto skyline.jpg',
        'imageinfo': [{
            'url': 'https://upload.example/foto.jpg', 'size': 500_000,
            'width': 1600, 'height': 1000, 'mime': 'image/jpeg',
            'descriptionurl': 'https://commons.example/foto',
            'extmetadata': {
                'LicenseShortName': {'value': 'CC0'},
                'LicenseUrl': {'value': 'https://creativecommons.org/publicdomain/zero/1.0/'},
                'Artist': {'value': 'Bia Foto'},
            },
        }],
    }]
    cliente = _ClienteFalso({
        'Toronto street': paginas_video,
        'Toronto skyline': paginas_imagem,
    })
    urls_baixadas = []

    def baixador(_cliente, url, destino, max_bytes=contexto.MAX_BYTES):
        urls_baixadas.append(url)
        origem = video if url.endswith('.mp4') else imagem
        Path(destino).write_bytes(origem.read_bytes())
        return Path(destino).stat().st_size

    plano = [
        {'id': 'canada', 'termos': ['Toronto street'], 'tipo': 'video', 'min_s': 2},
        {'id': 'foto', 'termos': ['Toronto skyline'], 'tipo': 'imagem', 'min_s': 1},
    ]
    saida = tmp_path / 'saida'
    resultado, folha = contexto.processar_plano(plano, saida, cliente=cliente,
                                                 baixador=baixador)
    assert folha.is_file() and (saida / 'folha.jpg').is_file()
    item_video = resultado[0]
    assert item_video['id'] == 'canada' and len(item_video['candidatos']) == 1
    cand = item_video['candidatos'][0]
    assert cand['tipo'] == 'video'
    assert cand['largura'] == 1280 and cand['altura'] == 720
    assert cand['w'] == 1280 and cand['h'] == 720
    assert cand['duracao'] == pytest.approx(6.0, abs=0.3)
    assert 1.5 <= cand['inicio'] <= 2.5
    assert cand['licenca'] == 'CC BY-SA 4.0'
    assert cand['autor'] == 'Ana Silva'
    assert cand['credito'] == 'Toronto street.mp4 — Ana Silva, CC BY-SA 4.0'
    assert Path(cand['caminho']).is_file()
    assert Path(cand['caminho']).name == '1.mp4'
    assert Path(cand['miniatura']).is_file()
    fonte = saida / 'canada' / '1.fonte.txt'
    texto_fonte = fonte.read_text(encoding='utf-8')
    for trecho in ('título: Toronto street.mp4', 'página: https://commons',
                   'autor: Ana Silva', 'licença: CC BY-SA 4.0',
                   'licença_url: https://creativecommons.org/licenses/by-sa/4.0/'):
        assert trecho in texto_fonte
    assert 'https://upload.example/proibido.mp4' not in urls_baixadas

    item_foto = resultado[1]
    assert len(item_foto['candidatos']) == 1
    foto = item_foto['candidatos'][0]
    assert foto['tipo'] == 'imagem' and foto['inicio'] is None
    assert foto['credito'] == 'Toronto skyline.jpg — Bia Foto, CC0'
    assert (saida / 'foto' / '1.jpg').is_file()
    assert (saida / 'foto' / '1.fonte.txt').is_file()

    dados = json.loads((saida / 'contexto.json').read_text(encoding='utf-8'))
    assert isinstance(dados, list) and [d['id'] for d in dados] == ['canada', 'foto']
    for chave in ('caminho', 'tipo', 'largura', 'altura', 'duracao', 'inicio',
                  'licenca', 'autor', 'credito'):
        assert chave in dados[0]['candidatos'][0]
    assert len(cliente.chamadas) == 2
    assert all(c['generator'] == 'search' and c['gsrnamespace'] == 6
               and c['action'] == 'query' for c in cliente.chamadas)
    assert 'filetype:video' in cliente.chamadas[0]['gsrsearch']
    assert 'filetype:bitmap' in cliente.chamadas[1]['gsrsearch']


def test_processar_plano_limita_a_quatro_candidatos(tmp_path):
    fonte = tmp_path / 'f.png'
    Image.new('RGB', (400, 300), (200, 80, 40)).save(fonte)
    paginas = []
    for i in range(7):
        paginas.append({
            'title': f'File:Foto {i}.jpg',
            'imageinfo': [{
                'url': f'https://upload.example/foto{i}.jpg', 'size': 1000,
                'width': 1000, 'height': 800, 'mime': 'image/jpeg',
                'descriptionurl': f'https://commons.example/foto{i}',
                'extmetadata': {'LicenseShortName': {'value': 'Public domain'},
                                'Artist': {'value': f'Autor {i}'}},
            }],
        })
    cliente = _ClienteFalso({'teste': paginas})

    def baixador(_cliente, url, destino, max_bytes=contexto.MAX_BYTES):
        Path(destino).write_bytes(fonte.read_bytes())
        return Path(destino).stat().st_size

    resultado, _ = contexto.processar_plano(
        [{'id': 'muitas', 'termos': ['teste'], 'tipo': 'imagem', 'min_s': 1}],
        tmp_path / 'saida', cliente=cliente, baixador=baixador)
    assert len(resultado[0]['candidatos']) == 4
    assert [c['n'] for c in resultado[0]['candidatos']] == [1, 2, 3, 4]
    assert sorted(p.name for p in (tmp_path / 'saida' / 'muitas').iterdir()) == sorted(
        ['1.jpg', '1.fonte.txt', '2.jpg', '2.fonte.txt',
         '3.jpg', '3.fonte.txt', '4.jpg', '4.fonte.txt'])


# --------------------------------------------------------------------------- Pexels


def test_chave_pexels_le_do_ambiente_com_aspas_e_espacos(monkeypatch):
    monkeypatch.setenv('PEXELS_API_KEY', '  "chave-do-ambiente"  ')
    assert contexto.carregar_chave_pexels() == 'chave-do-ambiente'


def test_chave_pexels_le_do_dotenv_com_bom(monkeypatch, tmp_path):
    arq = tmp_path / '.env'
    arq.write_bytes(
        b'\xef\xbb\xbfOUTRA_VAR=1\r\nPEXELS_API_KEY="chave-do-dotenv"  \r\n')
    monkeypatch.setattr(contexto, 'ENV_PATH', arq)
    assert contexto.carregar_chave_pexels() == 'chave-do-dotenv'


def test_chave_pexels_do_ambiente_tem_prioridade_sobre_dotenv(monkeypatch, tmp_path):
    arq = tmp_path / '.env'
    arq.write_text('PEXELS_API_KEY=chave-arquivo\n', encoding='utf-8')
    monkeypatch.setattr(contexto, 'ENV_PATH', arq)
    monkeypatch.setenv('PEXELS_API_KEY', 'chave-env')
    assert contexto.carregar_chave_pexels() == 'chave-env'


def test_sem_chave_pexels_continua_so_commons(tmp_path):
    assert contexto.carregar_chave_pexels() is None
    pag = _pagina_video('So Commons.mp4', 'https://upload.example/so.mp4',
                        1000, 1280, 720, 6.0)
    commons = _ClienteFalso({'teste': [pag]})
    pexels = _ClientePexelsFalso({})
    resultado = contexto._buscar_candidatos_item(
        commons, {'id': 'x', 'termos': ['teste'], 'tipo': 'video', 'min_s': 2},
        cliente_pexels=None)
    assert len(resultado[3]) == 1
    assert pexels.chamadas == []


def _video_pexels(vid, slug, duracao, arquivos=None, autor='Fulano Pexels'):
    if arquivos is None:
        arquivos = [
            {'quality': 'uhd', 'file_type': 'video/mp4', 'width': 3840, 'height': 2160,
             'link': f'https://cdn.pexels.com/{vid}-4k.mp4'},
            {'quality': 'hd', 'file_type': 'video/mp4', 'width': 1920, 'height': 1080,
             'link': f'https://cdn.pexels.com/{vid}-hd.mp4'},
        ]
    return {
        'id': vid, 'width': 1920, 'height': 1080, 'duration': duracao,
        'url': f'https://www.pexels.com/video/{slug}-{vid}/',
        'user': {'name': autor},
        'video_files': arquivos,
    }


def _foto_pexels(pid, slug, autor='Ana Foto'):
    return {
        'id': pid, 'width': 1600, 'height': 1000,
        'url': f'https://www.pexels.com/photo/{slug}-{pid}/',
        'photographer': autor,
        'src': {
            'original': f'https://images.pexels.com/photos/{pid}/original.jpg',
            'large2x': f'https://images.pexels.com/photos/{pid}/large2x.jpg?auto=compress',
            'large': f'https://images.pexels.com/photos/{pid}/large.jpg',
        },
    }


class _ClientePexelsFalso:
    intervalo = 0.0

    def __init__(self, respostas):
        self.respostas = respostas
        self.chamadas = []
        self._chave = 'chave-fake'

    def obter(self, url, params=None, stream=False, timeout=60):
        params = dict(params or {})
        self.chamadas.append((url, params))
        return _RespostaFalsa(200, dados=self.respostas.get((url, params.get('query')), {}))


def test_pexels_escolhe_arquivo_hd_e_nunca_4k_quando_ha_hd():
    vertical = _video_pexels(1, 'city-street', 10, arquivos=[
        {'quality': 'uhd', 'file_type': 'video/mp4', 'width': 2160, 'height': 3840,
         'link': 'https://cdn.pexels.com/1-4k.mp4'},
        {'quality': 'hd', 'file_type': 'video/mp4', 'width': 1080, 'height': 1920,
         'link': 'https://cdn.pexels.com/1-hd.mp4'},
    ])
    cand_v = contexto._candidato_pexels_video(vertical, orientacao='portrait')
    assert cand_v['url_download'] == 'https://cdn.pexels.com/1-hd.mp4'
    assert cand_v['largura'] == 1080 and cand_v['altura'] == 1920
    assert cand_v['titulo'] == 'city street'
    assert cand_v['autor'] == 'Fulano Pexels'
    assert cand_v['licenca'] == 'Pexels License'
    assert cand_v['licenca_url'] == 'https://www.pexels.com/license/'
    assert cand_v['credito'] == 'city street — Fulano Pexels (Pexels)'

    horizontal = _video_pexels(2, 'wide road', 12)
    cand_h = contexto._candidato_pexels_video(horizontal, orientacao='landscape')
    assert cand_h['url_download'] == 'https://cdn.pexels.com/2-hd.mp4'
    assert cand_h['largura'] == 1920 and cand_h['altura'] == 1080


def test_pexels_imagem_usa_large2x_e_credito():
    cand = contexto._candidato_pexels_imagem(_foto_pexels(7, 'city-skyline'))
    assert cand['url_download'].startswith(
        'https://images.pexels.com/photos/7/large2x.jpg')
    assert cand['titulo'] == 'city skyline'
    assert cand['autor'] == 'Ana Foto'
    assert cand['credito'] == 'city skyline — Ana Foto (Pexels)'
    assert cand['pagina'] == 'https://www.pexels.com/photo/city-skyline-7/'


def test_pexels_ordena_por_min_s_relevancia_limite_e_um_por_termo():
    videos_um = [
        _video_pexels(1, 'curto', 2),       # < min_s, mas vem primeiro na API
        _video_pexels(2, 'bom-um', 8),
        _video_pexels(3, 'longo-demais', 90),
    ]
    videos_dois = [
        _video_pexels(4, 'bom-dois-a', 10),
        _video_pexels(5, 'bom-dois-b', 11),
        _video_pexels(6, 'bom-dois-c', 12),
        _video_pexels(7, 'bom-dois-d', 13),
    ]
    pexels = _ClientePexelsFalso({
        (contexto.PEXELS_VIDEO_URL, 'um'): {'videos': videos_um},
        (contexto.PEXELS_VIDEO_URL, 'dois'): {'videos': videos_dois},
    })
    item = {'id': 'ordem', 'termos': ['um', 'dois'], 'tipo': 'video',
            'min_s': 3, 'fonte': 'pexels'}
    _id, _tipo, _min_s, cands = contexto._buscar_candidatos_item(
        None, item, cliente_pexels=pexels, orientacao='landscape',
        chave_pexels='fake')
    ids = [c['pagina'].rsplit('-', 1)[-1].strip('/') for c in cands]
    assert ids == ['2', '4', '5', '6']
    assert len(cands) == 4
    assert all('longo-demais' not in c['titulo'] for c in cands)
    for url, params in pexels.chamadas:
        assert url == contexto.PEXELS_VIDEO_URL
        assert params['per_page'] == 15
        assert params['size'] == 'medium'
        assert params['orientation'] == 'landscape'


def test_pexels_mantem_video_longo_quando_nao_ha_alternativa():
    videos = [_video_pexels(9, 'unico-longo', 90)]
    pexels = _ClientePexelsFalso({
        (contexto.PEXELS_VIDEO_URL, 'so'): {'videos': videos},
    })
    _id, _tipo, _min_s, cands = contexto._buscar_candidatos_item(
        None, {'id': 'x', 'termos': ['so'], 'tipo': 'video', 'min_s': 3,
               'fonte': 'pexels'},
        cliente_pexels=pexels, chave_pexels='fake')
    assert [c['titulo'] for c in cands] == ['unico longo']


def test_auto_cai_no_commons_quando_pexels_da_menos_de_dois(monkeypatch):
    monkeypatch.setenv('PEXELS_API_KEY', 'chave-auto')
    pag = _pagina_video('Commons Carro.mp4', 'https://upload.example/carro.mp4',
                        1000, 1280, 720, 6.0)
    commons = _ClienteFalso({'carro': [pag]})
    pexels = _ClientePexelsFalso({
        (contexto.PEXELS_VIDEO_URL, 'carro'): {
            'videos': [_video_pexels(10, 'unico-pexels', 5)]},
    })
    _id, _tipo, _min_s, cands = contexto._buscar_candidatos_item(
        commons, {'id': 'carro', 'termos': ['carro'], 'tipo': 'video', 'min_s': 2},
        cliente_pexels=pexels, orientacao='landscape')
    assert len(cands) == 2
    assert cands[0]['_origem'] == 'pexels'
    assert cands[1]['_origem'] == 'commons'
    assert len(commons.chamadas) == 1


def test_auto_nao_chama_commons_quando_pexels_da_dois_ou_mais(monkeypatch):
    monkeypatch.setenv('PEXELS_API_KEY', 'chave-auto')
    commons = _ClienteFalso({})
    pexels = _ClientePexelsFalso({
        (contexto.PEXELS_VIDEO_URL, 'carro'): {
            'videos': [_video_pexels(10, 'primeiro', 5),
                       _video_pexels(11, 'segundo', 6)]},
    })
    _id, _tipo, _min_s, cands = contexto._buscar_candidatos_item(
        commons, {'id': 'carro', 'termos': ['carro'], 'tipo': 'video', 'min_s': 2},
        cliente_pexels=pexels, orientacao='landscape')
    assert len(cands) == 2
    assert all(c['_origem'] == 'pexels' for c in cands)
    assert commons.chamadas == []


def test_cliente_pexels_429_respeita_retry_after_e_espera_30s_sem_header(monkeypatch):
    relogio = {'t': 0.0, 'dormiu': []}

    def dormir(seg):
        relogio['dormiu'].append(seg)
        relogio['t'] += seg

    monkeypatch.setattr(contexto.time, 'sleep', dormir)
    monkeypatch.setattr(contexto.time, 'monotonic', lambda: relogio['t'])

    respostas = [
        _RespostaFalsa(429, {'Retry-After': '2'}),
        _RespostaFalsa(200, dados={'videos': []}),
    ]
    chamadas = []

    class Sessao:
        def get(self, url, headers=None, **kwargs):
            chamadas.append((relogio['t'], url, headers))
            return respostas.pop(0)

    cliente = contexto.ClientePexels('segredo-429', sessao=Sessao())
    resposta = cliente.obter(contexto.PEXELS_VIDEO_URL, params={'query': 'x'})
    assert resposta.status_code == 200
    assert chamadas[0][2]['Authorization'] == 'segredo-429'
    assert relogio['dormiu'] == [2.0]
    assert chamadas[1][0] - chamadas[0][0] == pytest.approx(2.0)

    # sem Retry-After: espera o padrão de 30 s
    relogio['t'] = 100.0
    relogio['dormiu'].clear()
    respostas_30 = [
        _RespostaFalsa(429, {}),
        _RespostaFalsa(200, dados={'videos': []}),
    ]

    class Sessao30:
        def get(self, url, headers=None, **kwargs):
            return respostas_30.pop(0)

    cliente30 = contexto.ClientePexels('segredo-30', sessao=Sessao30())
    cliente30.obter(contexto.PEXELS_VIDEO_URL)
    assert relogio['dormiu'] == [30.0]


def test_chave_pexels_nunca_aparece_em_saida_fonte_ou_json(tmp_path, capsys):
    chave = 'SEGREDO-PEXELS-NAO-VAZAR-987'
    foto_dir = tmp_path / 'origem'
    foto_dir.mkdir()
    imagem = foto_dir / 'foto.jpg'
    Image.new('RGB', (800, 600), (80, 150, 210)).save(imagem)

    chamadas = []

    class SessaoPexels:
        def get(self, url, headers=None, params=None, stream=False, timeout=60):
            chamadas.append((url, dict(params or {}), dict(headers or {})))
            return _RespostaFalsa(200, dados={'photos': [_foto_pexels(77, 'toronto-skyline')]})

    urls_baixadas = []

    def baixador(_cliente, url, destino, max_bytes=contexto.MAX_BYTES):
        urls_baixadas.append(url)
        Path(destino).write_bytes(imagem.read_bytes())
        return Path(destino).stat().st_size

    cliente_pexels = contexto.ClientePexels(chave, sessao=SessaoPexels(), intervalo=0)
    plano = {
        'itens': [
            {'id': 'canada', 'termos': ['toronto'], 'tipo': 'imagem', 'min_s': 1,
             'fonte': 'pexels'},
        ],
        'orientacao': 'portrait',
    }
    saida = tmp_path / 'saida'
    resultado, _folha = contexto.processar_plano(
        plano, saida, cliente=_ClienteFalso({}), cliente_pexels=cliente_pexels,
        baixador=baixador, chave_pexels=chave, env_path=tmp_path / 'nao-existe.env')

    capturado = capsys.readouterr()
    assert chave not in capturado.out
    assert chave not in capturado.err
    assert 'contexto: canada...' in capturado.err
    assert 'baixando canada/1 …' in capturado.err
    assert chamadas == [(contexto.PEXELS_IMAGE_URL, {'query': 'toronto', 'per_page': 15,
                                                     'orientation': 'portrait'},
                         {'Authorization': chave, 'User-Agent': contexto.USER_AGENT})]
    assert urls_baixadas and urls_baixadas[0].startswith(
        'https://images.pexels.com/photos/77/large2x.jpg')
    for arquivo in saida.rglob('*'):
        if arquivo.is_file():
            assert chave.encode('utf-8') not in arquivo.read_bytes()
    fonte = (saida / 'canada' / '1.fonte.txt').read_text(encoding='utf-8')
    assert 'título: toronto skyline' in fonte
    assert 'página: https://www.pexels.com/photo/toronto-skyline-77/' in fonte
    assert 'autor: Ana Foto' in fonte
    assert 'licença: Pexels License' in fonte
    assert 'licença_url: https://www.pexels.com/license/' in fonte
    dados = json.loads((saida / 'contexto.json').read_text(encoding='utf-8'))
    assert dados[0]['candidatos'][0]['credito'] == 'toronto skyline — Ana Foto (Pexels)'
