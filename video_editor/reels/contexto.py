"""Motor de contexto: busca mídia com licença livre no Wikimedia Commons.

Uso::

    python cli.py reels-contexto plano.json --out pasta

O plano é uma lista de itens ``{"id", "termos", "tipo", "min_s"}``. Para cada item o
motor procura arquivos no namespace 6 do Commons (vídeo ou bitmap), descarta licenças
NC/ND/fair use/sem licença, baixa até 4 candidatos (preferindo vídeo >=720p, duração
>= ``min_s`` e arquivo <=150 MB, usando a versão transcodificada 720p/480p quando o
original é maior), sugere o melhor trecho de ``min_s`` segundos de cada vídeo, gera
miniaturas e grava ``contexto.json``, ``folha.jpg`` e um ``.fonte.txt`` por mídia.

As funções aceitam um ``ClienteCommons`` opcional, o que permite testes sem rede.
"""
import html
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import cv2
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

USER_AGENT = 'video-search-script/1.0'
API_URL = 'https://commons.wikimedia.org/w/api.php'
PEXELS_VIDEO_URL = 'https://api.pexels.com/videos/search'
PEXELS_IMAGE_URL = 'https://api.pexels.com/v1/search'
PEXELS_LICENCA = 'Pexels License'
PEXELS_LICENCA_URL = 'https://www.pexels.com/license/'
PEXELS_PER_PAGE = 15
PEXELS_INTERVALO_REQUISICOES = 1.0
PEXELS_ESPERA_429 = 30.0
ENV_PATH = Path(__file__).resolve().parents[2] / '.env'
INTERVALO_REQUISICOES = 8.0
MAX_TENTATIVAS_429 = 5
MAX_BYTES = 150 * 1024 * 1024
MAX_CANDIDATOS = 4
EXTENSOES_VIDEO = ('.mp4', '.webm', '.ogv', '.mov', '.mkv', '.avi', '.m4v')
EXTENSOES_IMAGEM = ('.jpg', '.jpeg', '.png', '.webp', '.gif', '.tif', '.tiff')
_TIPOS_POR_MIME = {
    'video/webm': '.webm', 'video/mp4': '.mp4', 'video/ogg': '.ogv',
    'application/ogg': '.ogv', 'video/x-matroska': '.mkv', 'video/quicktime': '.mov',
    'image/jpeg': '.jpg', 'image/jpg': '.jpg', 'image/png': '.png',
    'image/webp': '.webp', 'image/gif': '.gif', 'image/tiff': '.tif',
}


class ContextoError(RuntimeError):
    """Falha ao executar o motor de contexto."""


def _limpar_chave(valor):
    if valor is None:
        return None
    texto = str(valor).strip()
    if len(texto) >= 2 and texto[0] == texto[-1] and texto[0] in ('"', "'"):
        texto = texto[1:-1].strip()
    return texto or None


def carregar_chave_pexels(env=None, env_path=None):
    """Read PEXELS_API_KEY from the environment or the repo root .env (utf-8-sig)."""
    ambiente = os.environ if env is None else env
    valor = _limpar_chave(ambiente.get('PEXELS_API_KEY'))
    if valor:
        return valor
    caminho = Path(env_path) if env_path is not None else ENV_PATH
    try:
        texto = caminho.read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        return None
    for linha in texto.splitlines():
        linha = linha.strip()
        if not linha or linha.startswith('#'):
            continue
        if linha.startswith('export '):
            linha = linha[7:].lstrip()
        if '=' not in linha:
            continue
        nome, bruto = linha.split('=', 1)
        if nome.strip() != 'PEXELS_API_KEY':
            continue
        valor = _limpar_chave(bruto)
        if valor:
            return valor
    return None


def _sanitizar_texto(texto, chave):
    if chave:
        texto = str(texto).replace(str(chave), '***')
    return str(texto)


# --------------------------------------------------------------------------- HTTP


def _retry_after(resposta, padrao=INTERVALO_REQUISICOES):
    bruto = None
    try:
        headers = resposta.headers
        for chave in ('Retry-After', 'retry-after', 'RETRY-AFTER'):
            try:
                valor = headers.get(chave)
            except Exception:
                valor = None
            if valor is not None:
                bruto = valor
                break
    except Exception:
        bruto = None
    if bruto is None:
        return float(padrao)
    try:
        return max(0.0, float(str(bruto).strip()))
    except (TypeError, ValueError):
        try:
            quando = parsedate_to_datetime(str(bruto))
            if quando.tzinfo is None:
                quando = quando.replace(tzinfo=timezone.utc)
            return max(0.0, (quando - datetime.now(timezone.utc)).total_seconds())
        except Exception:
            return float(padrao)


def _json_resposta(resposta):
    try:
        return resposta.json()
    except Exception:
        pass
    texto = getattr(resposta, 'text', None)
    if texto is None:
        conteudo = getattr(resposta, 'content', b'')
        texto = conteudo.decode('utf-8', 'replace') if isinstance(conteudo, (bytes, bytearray)) else str(conteudo)
    return json.loads(texto)


class ClienteCommons:
    """Cliente sequencial: uma requisição por vez, >=3 s entre elas e retry de 429."""

    def __init__(self, sessao=None, intervalo=INTERVALO_REQUISICOES,
                 max_tentativas_429=MAX_TENTATIVAS_429):
        self.sessao = sessao
        self.intervalo = float(intervalo)
        self.max_tentativas_429 = int(max_tentativas_429)
        self._ultimo = None
        self.requisicoes = 0
        self.esperas = []

    def _relogio(self):
        return time.monotonic()

    def _dormir(self, segundos):
        if segundos > 0:
            self.esperas.append(float(segundos))
            time.sleep(float(segundos))

    def _esperar_intervalo(self):
        if self._ultimo is None:
            return
        falta = self.intervalo - (self._relogio() - self._ultimo)
        if falta > 0:
            self._dormir(falta)

    def _get(self, url, **kwargs):
        cabecalhos = dict(kwargs.pop('headers', {}) or {})
        cabecalhos.setdefault('User-Agent', USER_AGENT)
        if self.sessao is not None:
            return self.sessao.get(url, headers=cabecalhos, **kwargs)
        return requests.get(url, headers=cabecalhos, **kwargs)

    def obter(self, url, params=None, stream=False, timeout=60):
        tentativas = 0
        while True:
            self._esperar_intervalo()
            self.requisicoes += 1
            kwargs = {'params': params, 'stream': stream, 'timeout': timeout}
            try:
                resposta = self._get(url, **kwargs)
            except requests.RequestException as exc:
                raise ContextoError(f'falha de rede ao acessar {url}: {exc}') from None
            self._ultimo = self._relogio()
            bruto_codigo = getattr(resposta, 'status_code', 200)
            codigo = 200 if bruto_codigo in (None, 0) else int(bruto_codigo)
            if codigo == 429:
                if tentativas >= self.max_tentativas_429:
                    raise ContextoError(
                        f'HTTP 429 persistente em {url} depois de {tentativas} tentativas'
                    )
                espera = min(120.0, max(_retry_after(resposta, self.intervalo), 20.0))
                print(f'  429: esperando {espera:.0f} s', file=sys.stderr, flush=True)
                tentativas += 1
                self._ultimo = None  # the Retry-After wait already spaces the next call
                self._dormir(espera)
                continue
            if codigo < 200 or codigo >= 400:
                raise ContextoError(f'HTTP {codigo} em {url}')
            return resposta


class ClientePexels:
    """Cliente sequencial da API Pexels: >=1 s entre chamadas e retry de 429."""

    def __init__(self, chave=None, sessao=None, intervalo=PEXELS_INTERVALO_REQUISICOES,
                 max_tentativas_429=MAX_TENTATIVAS_429, espera_429=PEXELS_ESPERA_429):
        chave = _limpar_chave(chave)
        if not chave:
            raise ContextoError('chave da API Pexels ausente (defina PEXELS_API_KEY)')
        self._chave = chave
        self.sessao = sessao
        self.intervalo = float(intervalo)
        self.max_tentativas_429 = int(max_tentativas_429)
        self.espera_429 = float(espera_429)
        self._ultimo = None
        self.requisicoes = 0
        self.esperas = []

    def _relogio(self):
        return time.monotonic()

    def _dormir(self, segundos):
        if segundos > 0:
            self.esperas.append(float(segundos))
            time.sleep(float(segundos))

    def _esperar_intervalo(self):
        if self._ultimo is None:
            return
        falta = self.intervalo - (self._relogio() - self._ultimo)
        if falta > 0:
            self._dormir(falta)

    def _get(self, url, headers, params=None, stream=False, timeout=60):
        if self.sessao is not None:
            try:
                return self.sessao.get(url, headers=headers, params=params,
                                       stream=stream, timeout=timeout)
            except TypeError:
                return self.sessao.get(url, headers=headers, params=params, timeout=timeout)
        return requests.get(url, headers=headers, params=params,
                            stream=stream, timeout=timeout)

    def obter(self, url, params=None, stream=False, timeout=60):
        tentativas = 0
        cabecalhos = {'Authorization': self._chave, 'User-Agent': USER_AGENT}
        while True:
            self._esperar_intervalo()
            self.requisicoes += 1
            try:
                resposta = self._get(url, cabecalhos, params=params, stream=stream, timeout=timeout)
            except requests.RequestException as exc:
                raise ContextoError(_sanitizar_texto(
                    f'falha de rede ao acessar {url}: {exc}', self._chave)) from None
            self._ultimo = self._relogio()
            bruto_codigo = getattr(resposta, 'status_code', 200)
            codigo = 200 if bruto_codigo in (None, 0) else int(bruto_codigo)
            if codigo == 429:
                if tentativas >= self.max_tentativas_429:
                    raise ContextoError(
                        f'HTTP 429 persistente em {url} depois de {tentativas} tentativas'
                    )
                espera = _retry_after(resposta, self.espera_429)
                print(f'  429: esperando {espera:.0f} s', file=sys.stderr, flush=True)
                tentativas += 1
                self._dormir(espera)
                continue
            if codigo < 200 or codigo >= 400:
                raise ContextoError(f'HTTP {codigo} em {url}')
            return resposta

    def obter_cdn(self, url, stream=True, timeout=180):
        """CDN download: no artificial pause and no API key sent."""
        cabecalhos = {'User-Agent': USER_AGENT}
        try:
            if self.sessao is not None:
                resposta = self.sessao.get(url, headers=cabecalhos, stream=stream, timeout=timeout)
            else:
                resposta = requests.get(url, headers=cabecalhos, stream=stream, timeout=timeout)
        except requests.RequestException as exc:
            raise ContextoError(_sanitizar_texto(
                f'falha de rede ao baixar {url}: {exc}', self._chave)) from None
        bruto_codigo = getattr(resposta, 'status_code', 200)
        codigo = 200 if bruto_codigo in (None, 0) else int(bruto_codigo)
        if codigo < 200 or codigo >= 400:
            raise ContextoError(f'HTTP {codigo} em {url}')
        return resposta


class _ClienteCdnPexels:
    """Adapter passed to ``baixar_url`` for unthrottled Pexels CDN downloads."""

    def __init__(self, cliente):
        self.cliente = cliente

    def obter(self, url, params=None, stream=False, timeout=180):
        if hasattr(self.cliente, 'obter_cdn'):
            return self.cliente.obter_cdn(url, stream=stream, timeout=timeout)
        return self.cliente.obter(url, params=params, stream=stream, timeout=timeout)


# --------------------------------------------------------------------------- licença


def _texto_ext(extmetadata, chave):
    if not isinstance(extmetadata, dict):
        return ''
    valor = extmetadata.get(chave)
    if isinstance(valor, dict):
        valor = valor.get('value')
    if valor is None:
        return ''
    return str(valor)


def _limpar_html(texto):
    texto = str(texto or '')
    texto = re.sub(r'<[^>]+>', ' ', texto)
    texto = html.unescape(texto)
    return ' '.join(texto.split()).strip()


def _normalizar_licenca(texto):
    texto = _limpar_html(texto).lower()
    texto = texto.replace('_', ' ').replace('-', ' ')
    return ' '.join(texto.split())


def licenca_aceita(extmetadata):
    """True only for CC0, Public domain, CC BY and CC BY-SA (no NC/ND/fair use)."""
    textos = [
        _texto_ext(extmetadata, 'LicenseShortName'),
        _texto_ext(extmetadata, 'License'),
        _texto_ext(extmetadata, 'UsageTerms'),
    ]
    textos = [t for t in textos if _limpar_html(t)]
    if not textos:
        return False
    for texto in textos:
        norm = _normalizar_licenca(texto)
        tokens = set(norm.split())
        if tokens & {'nc', 'nd', 'noncommercial', 'noderivs', 'fairuse'}:
            return False
        if ('non commercial' in norm or 'no derivatives' in norm or 'fair use' in norm):
            return False
        if 'all rights reserved' in norm:
            return False
    for texto in textos:
        norm = _normalizar_licenca(texto)
        if not norm:
            continue
        if norm.startswith('cc0') or norm in ('cc0', 'cc zero', 'zero') or 'public domain' in norm \
                or norm in ('pd', 'pdm') or norm.startswith('pd ') or norm.startswith('publicdomain'):
            return True
        if re.search(r'\bcc\s*by(?:\s*sa)?\b', norm) or \
                re.search(r'\bcreative commons attribution(?:\s*share ?alike)?\b', norm) or \
                re.search(r'\bcc\s*by(?:\s*sa)?\b', texto.lower()):
            return True
        if norm.startswith('cc by') or norm.startswith('cc-by'):
            return True
    return False


def _licenca_de(extmetadata):
    for chave in ('LicenseShortName', 'License', 'UsageTerms'):
        valor = _limpar_html(_texto_ext(extmetadata, chave))
        if valor:
            url = _limpar_html(_texto_ext(extmetadata, 'LicenseUrl'))
            return valor, url
    return '', ''


# --------------------------------------------------------------------------- API Commons


def _requisitar_paginas(cliente, termo, tipo_busca):
    """One generator=search call in namespace 6 (video or bitmap)."""
    filetype = 'video' if tipo_busca == 'video' else 'bitmap'
    if tipo_busca == 'video':
        prop = 'videoinfo'
        info_prop = 'viprop'
        info_valor = 'url|size|mime|extmetadata|dimensions|derivatives'
    else:
        prop = 'imageinfo'
        info_prop = 'iiprop'
        info_valor = 'url|size|mime|extmetadata|dimensions'
    params = {
        'action': 'query',
        'format': 'json',
        'generator': 'search',
        'gsrsearch': f'{termo} filetype:{filetype}',
        'gsrnamespace': 6,
        'gsrlimit': 20,
        'prop': prop,
        info_prop: info_valor,
    }
    resposta = cliente.obter(API_URL, params=params, timeout=60)
    dados = _json_resposta(resposta)
    paginas = ((dados or {}).get('query') or {}).get('pages') or {}
    if isinstance(paginas, dict):
        return list(paginas.values())
    if isinstance(paginas, list):
        return paginas
    return []


def _duracao_de(info):
    for chave in ('duration', 'length', 'playtime_seconds'):
        valor = info.get(chave)
        if valor is not None:
            try:
                numero = float(valor)
                if math.isfinite(numero) and numero > 0:
                    return numero
            except (TypeError, ValueError):
                pass
    metadados = info.get('metadata') or []
    if isinstance(metadados, list):
        for item in metadados:
            if isinstance(item, dict) and str(item.get('name', '')).lower() == 'length':
                try:
                    return float(item.get('value'))
                except (TypeError, ValueError):
                    pass
    return 0.0


def _extensao_url(url, mime='', tipo=''):
    caminho = urlparse(str(url or '')).path
    sufixo = Path(caminho).suffix.lower()
    if sufixo in EXTENSOES_VIDEO or sufixo in EXTENSOES_IMAGEM:
        return sufixo
    mime_base = str(mime or '').split(';')[0].strip().lower()
    if mime_base in _TIPOS_POR_MIME:
        return _TIPOS_POR_MIME[mime_base]
    if 'video' in mime_base:
        return '.webm'
    if 'image' in mime_base:
        return '.jpg'
    return '.mp4' if tipo == 'video' else '.jpg'


def _altura_derivada(derivado):
    for chave in ('height', 'altura', 'h'):
        try:
            valor = int(derivado.get(chave))
            if valor > 0:
                return valor
        except (TypeError, ValueError, AttributeError):
            pass
    src = str(derivado.get('src') or '')
    m = re.search(r'(\d{3,4})p', src)
    if m:
        return int(m.group(1))
    try:
        return int(derivado.get('width')) * 9 // 16
    except (TypeError, ValueError, AttributeError):
        return 0


def _escolher_download(candidato):
    """URL/extensão to download: original if <=150 MB, else Commons 720p/480p transcode."""
    url_original = candidato.get('url') or ''
    tamanho = int(candidato.get('tamanho') or candidato.get('size') or 0)
    if candidato.get('tipo') != 'video':
        if url_original and (tamanho <= 0 or tamanho <= MAX_BYTES):
            return url_original, _extensao_url(url_original, candidato.get('mime'), 'imagem')
        return None, None
    if url_original and (tamanho <= 0 or tamanho <= MAX_BYTES):
        return url_original, _extensao_url(url_original, candidato.get('mime'), 'video')
    derivados = candidato.get('derivatives') or []
    if isinstance(derivados, dict):
        derivados = list(derivados.values())
    opcoes = []
    for derivado in derivados:
        if not isinstance(derivado, dict):
            continue
        src = derivado.get('src') or derivado.get('url')
        if not src:
            continue
        tipo_mime = str(derivado.get('type') or derivado.get('mime') or '').lower()
        if tipo_mime.startswith('audio/'):
            continue
        altura = _altura_derivada(derivado)
        opcoes.append((altura, str(src), tipo_mime))
    if not opcoes:
        # Special:Redirect/file can serve the original filename as a last resource.
        if url_original and tamanho > MAX_BYTES and 'Special:Redirect/file' in url_original:
            return url_original, _extensao_url(url_original, candidato.get('mime'), 'video')
        return None, None
    def _chave(opcao):
        altura = opcao[0]
        if altura == 720:
            return (0, 0, 0)
        if altura == 480:
            return (1, 0, 0)
        if 0 < altura <= 720:
            return (2, abs(altura - 720), 0)
        return (3, abs(altura - 720), 0)
    opcoes.sort(key=_chave)
    altura, src, mime = opcoes[0]
    return src, _extensao_url(src, mime, 'video')


def _candidato_de_pagina(page, tipo_pedido):
    if not isinstance(page, dict):
        return None
    info_lista = page.get('videoinfo') or page.get('imageinfo') or []
    if isinstance(info_lista, dict):
        info_lista = [info_lista]
    if not info_lista:
        return None
    info = info_lista[0] or {}
    ext = info.get('extmetadata') or page.get('extmetadata') or {}
    if not licenca_aceita(ext):
        return None
    licenca, licenca_url = _licenca_de(ext)
    if not licenca:
        return None
    mime = str(info.get('mime') or '').split(';')[0].strip().lower()
    url = info.get('url') or ''
    titulo_bruto = str(page.get('title') or info.get('title') or '').strip()
    if titulo_bruto.lower().startswith('file:'):
        titulo_bruto = titulo_bruto[5:]
    titulo = titulo_bruto.replace('_', ' ').strip()
    if not titulo:
        titulo = Path(urlparse(str(url)).path).name or 'sem título'
    tipo = 'video' if (mime.startswith('video/') or 'videoinfo' in page
                       or Path(urlparse(str(url)).path).suffix.lower() in EXTENSOES_VIDEO) else 'imagem'
    if tipo_pedido == 'video' and tipo != 'video':
        return None
    if tipo_pedido == 'imagem' and tipo != 'imagem':
        return None
    try:
        largura = int(info.get('width') or 0)
    except (TypeError, ValueError):
        largura = 0
    try:
        altura = int(info.get('height') or 0)
    except (TypeError, ValueError):
        altura = 0
    try:
        tamanho = int(info.get('size') or 0)
    except (TypeError, ValueError):
        tamanho = 0
    pagina = (info.get('descriptionurl') or info.get('descriptionUrl')
              or page.get('canonicalurl') or page.get('fullurl') or '')
    if not pagina and titulo:
        pagina = 'https://commons.wikimedia.org/wiki/File:' + quote(titulo.replace(' ', '_'))
    autor = _limpar_html(_texto_ext(ext, 'Artist') or _texto_ext(ext, 'Credit')) or 'desconhecido'
    if autor.startswith('http') and ' ' not in autor:
        autor = Path(urlparse(autor).path).name or autor
    derivados = info.get('derivatives') or info.get('viderivatives') or []
    candidato = dict(
        titulo=titulo,
        pagina=pagina,
        autor=autor,
        licenca=licenca,
        licenca_url=licenca_url,
        url=url,
        url_download=None,
        extensao=None,
        tipo=tipo,
        largura=largura,
        altura=altura,
        duracao=_duracao_de(info),
        tamanho=tamanho,
        mime=mime,
        derivatives=derivados,
        credito=f'{titulo} — {autor}, {licenca}',
    )
    url_dl, ext = _escolher_download(candidato)
    if not url_dl:
        return None
    candidato['url_download'] = url_dl
    candidato['extensao'] = ext
    return candidato


# --------------------------------------------------------------------------- Pexels


def _titulo_slug(url):
    caminho = urlparse(str(url or '')).path
    partes = [p for p in caminho.split('/') if p]
    slug = ''
    if partes:
        ultima = partes[-1]
        if ultima.lower() not in ('video', 'videos', 'photo', 'photos'):
            slug = ultima
        elif len(partes) >= 2:
            slug = partes[-2]
    slug = unquote(slug)
    slug = re.sub(r'[-_]+', ' ', slug)
    slug = re.sub(r'\s+\d+$', '', slug.strip())
    slug = ' '.join(slug.split()).strip()
    return slug


def _arquivo_video_pexels(video_files, vertical):
    opcoes = []
    for ordem, arquivo in enumerate(video_files or []):
        if not isinstance(arquivo, dict):
            continue
        link = arquivo.get('link') or arquivo.get('url')
        if not link:
            continue
        try:
            largura = int(arquivo.get('width') or 0)
            altura = int(arquivo.get('height') or 0)
        except (TypeError, ValueError):
            largura = altura = 0
        if largura <= 0 or altura <= 0:
            continue
        qualidade = str(arquivo.get('quality') or '').strip().lower()
        eh_4k = qualidade == 'uhd' or largura >= 3840 or altura >= 2160
        opcoes.append({
            'link': str(link),
            'largura': largura,
            'altura': altura,
            'mime': str(arquivo.get('file_type') or arquivo.get('mime') or 'video/mp4'),
            'ordem': ordem,
            'eh_4k': eh_4k,
        })
    if not opcoes:
        return None
    sem_4k = [o for o in opcoes if not o['eh_4k']]
    base = sem_4k or opcoes
    if vertical:
        elegiveis = [o for o in base if o['altura'] >= 1080]
    else:
        elegiveis = [o for o in base if o['largura'] >= 1280]
    if elegiveis:
        elegiveis.sort(key=lambda o: (o['largura'] * o['altura'],
                                      o['largura'] + o['altura'], o['ordem']))
        return elegiveis[0]
    base.sort(key=lambda o: (-(o['largura'] * o['altura']), o['ordem']))
    return base[0]


def _autor_pexels(obj):
    if not isinstance(obj, dict):
        return 'desconhecido'
    usuario = obj.get('user')
    if isinstance(usuario, dict) and usuario.get('name'):
        return str(usuario.get('name')).strip()
    for chave in ('photographer', 'author', 'autor'):
        valor = obj.get(chave)
        if valor:
            return str(valor).strip()
    return 'desconhecido'


def _candidato_pexels_video(video, orientacao=None):
    if not isinstance(video, dict):
        return None
    pagina = str(video.get('url') or '').strip()
    if not pagina and video.get('id') is not None:
        pagina = f"https://www.pexels.com/video/{video.get('id')}/"
    if not pagina:
        return None
    titulo = _titulo_slug(pagina) or str(video.get('title') or '').strip() or 'pexels'
    autor = _autor_pexels(video)
    try:
        largura_video = int(video.get('width') or 0)
        altura_video = int(video.get('height') or 0)
    except (TypeError, ValueError):
        largura_video = altura_video = 0
    if orientacao == 'portrait':
        vertical = True
    elif orientacao == 'landscape':
        vertical = False
    else:
        vertical = altura_video > largura_video
    arquivo = _arquivo_video_pexels(video.get('video_files'), vertical)
    if not arquivo:
        return None
    try:
        duracao = float(video.get('duration') or 0)
    except (TypeError, ValueError):
        duracao = 0.0
    link = arquivo['link']
    mime = arquivo['mime'] or 'video/mp4'
    candidato = dict(
        titulo=titulo,
        pagina=pagina,
        autor=autor,
        licenca=PEXELS_LICENCA,
        licenca_url=PEXELS_LICENCA_URL,
        url=link,
        url_download=link,
        extensao=_extensao_url(link, mime, 'video'),
        tipo='video',
        largura=int(arquivo['largura'] or largura_video or 0),
        altura=int(arquivo['altura'] or altura_video or 0),
        duracao=duracao,
        tamanho=0,
        mime=mime,
        derivatives=[],
        credito=f'{titulo} — {autor} (Pexels)',
        _origem='pexels',
    )
    return candidato


def _candidato_pexels_imagem(photo):
    if not isinstance(photo, dict):
        return None
    src = photo.get('src')
    if not isinstance(src, dict):
        return None
    link = src.get('large2x')
    if not link:
        return None
    pagina = str(photo.get('url') or '').strip()
    if not pagina and photo.get('id') is not None:
        pagina = f"https://www.pexels.com/photo/{photo.get('id')}/"
    if not pagina:
        return None
    titulo = _titulo_slug(pagina) or str(photo.get('title') or photo.get('alt') or '').strip() or 'pexels'
    autor = _autor_pexels(photo)
    try:
        largura = int(photo.get('width') or 0)
        altura = int(photo.get('height') or 0)
    except (TypeError, ValueError):
        largura = altura = 0
    link = str(link)
    candidato = dict(
        titulo=titulo,
        pagina=pagina,
        autor=autor,
        licenca=PEXELS_LICENCA,
        licenca_url=PEXELS_LICENCA_URL,
        url=link,
        url_download=link,
        extensao=_extensao_url(link, 'image/jpeg', 'imagem'),
        tipo='imagem',
        largura=largura,
        altura=altura,
        duracao=0.0,
        tamanho=0,
        mime='image/jpeg',
        derivatives=[],
        credito=f'{titulo} — {autor} (Pexels)',
        _origem='pexels',
    )
    return candidato


def _requisitar_pexels(cliente, termo, tipo_busca, orientacao=None):
    if tipo_busca == 'video':
        url = PEXELS_VIDEO_URL
        params = {'query': str(termo), 'per_page': PEXELS_PER_PAGE, 'size': 'medium'}
        chave_lista = 'videos'
    else:
        url = PEXELS_IMAGE_URL
        params = {'query': str(termo), 'per_page': PEXELS_PER_PAGE}
        chave_lista = 'photos'
    if orientacao in ('portrait', 'landscape'):
        params['orientation'] = orientacao
    resposta = cliente.obter(url, params=params, timeout=60)
    dados = _json_resposta(resposta)
    if not isinstance(dados, dict):
        return []
    itens = dados.get(chave_lista)
    return itens if isinstance(itens, list) else []


def _selecionar_candidatos_pexels(por_termo, min_s):
    tem_curto = any(not cand.get('_longo') for _termo, lista in por_termo for cand in lista)
    listas_ok = []
    listas_ruins = []
    for _termo, lista in por_termo:
        filtrados = []
        for cand in lista:
            if tem_curto and cand.get('_longo'):
                continue
            filtrados.append(cand)
        filtrados.sort(key=lambda cand: int(cand.get('_ordem') or 0))
        ok = []
        ruins = []
        for cand in filtrados:
            duracao = float(cand.get('duracao') or 0)
            if cand.get('tipo') != 'video' or duracao <= 0 or duracao >= min_s:
                ok.append(cand)
            else:
                ruins.append(cand)
        listas_ok.append(ok)
        listas_ruins.append(ruins)
    selecionados = []
    vistos = set()
    def _rodadas(listas):
        maior = max((len(lista) for lista in listas), default=0)
        for indice in range(maior):
            for lista in listas:
                if indice >= len(lista):
                    continue
                cand = lista[indice]
                chave = (cand.get('pagina') or cand.get('url_download') or
                         cand.get('titulo') or '').casefold()
                if chave in vistos:
                    continue
                if chave:
                    vistos.add(chave)
                selecionados.append(cand)
                if len(selecionados) >= MAX_CANDIDATOS:
                    return
    _rodadas(listas_ok)
    if len(selecionados) < MAX_CANDIDATOS:
        _rodadas(listas_ruins)
    return selecionados


# --------------------------------------------------------------------------- download


def baixar_url(cliente, url, destino, max_bytes=MAX_BYTES, timeout=180):
    """Stream `url` to `destino`, refusing files above max_bytes; returns bytes written."""
    resposta = cliente.obter(url, stream=True, timeout=timeout)
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_suffix(destino.suffix + '.part')
    total = 0
    try:
        iterador = None
        if hasattr(resposta, 'iter_content'):
            try:
                iterador = resposta.iter_content(chunk_size=1024 * 256)
            except TypeError:
                iterador = resposta.iter_content(1024 * 256)
        with open(temporario, 'wb') as arquivo:
            if iterador is not None:
                for pedaco in iterador:
                    if not pedaco:
                        continue
                    total += len(pedaco)
                    if total > max_bytes:
                        raise ContextoError(
                            f'arquivo maior que {max_bytes // (1024 * 1024)} MB: {url}')
                    arquivo.write(pedaco)
            else:
                conteudo = getattr(resposta, 'content', b'')
                if isinstance(conteudo, str):
                    conteudo = conteudo.encode('latin-1', 'replace')
                total = len(conteudo)
                if total > max_bytes:
                    raise ContextoError(
                        f'arquivo maior que {max_bytes // (1024 * 1024)} MB: {url}')
                arquivo.write(conteudo)
        if total <= 0:
            raise ContextoError(f'download vazio: {url}')
        temporario.replace(destino)
        return total
    except Exception:
        try:
            if temporario.exists():
                temporario.unlink()
        except OSError:
            pass
        raise
    finally:
        try:
            if hasattr(resposta, 'close'):
                resposta.close()
        except Exception:
            pass


def _fonte_txt(candidato):
    return (
        f"título: {candidato.get('titulo', '')}\n"
        f"página: {candidato.get('pagina', '')}\n"
        f"autor: {candidato.get('autor', '')}\n"
        f"licença: {candidato.get('licenca', '')}\n"
        f"licença_url: {candidato.get('licenca_url', '')}\n"
    )


# --------------------------------------------------------------------------- vídeo


def _quadros_para_analise(caminho, largura_analise=160, max_quadros=3600, fps_analise=6.0, max_s=240.0):
    """Low-fps grayscale frames via ffmpeg (fast even for long 4K files)."""
    try:
        sonda = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                                'stream=width,height', '-of', 'csv=p=0', str(caminho)],
                               capture_output=True, text=True, timeout=30)
        w, h = [int(x) for x in sonda.stdout.strip().split(',')[:2]]
    except Exception:
        return [], 0.0
    nh = max(2, int(round(h * largura_analise / float(max(1, w)) / 2)) * 2)
    cmd = ['ffmpeg', '-v', 'error', '-t', str(max_s), '-i', str(caminho), '-vf',
           f'fps={fps_analise},scale={largura_analise}:{nh}', '-f', 'rawvideo', '-pix_fmt', 'gray', '-']
    try:
        bruto = subprocess.run(cmd, capture_output=True, timeout=120).stdout
    except Exception:
        return [], 0.0
    tam = largura_analise * nh
    n = min(len(bruto) // tam, max_quadros)
    quadros = [np.frombuffer(bruto[i * tam:(i + 1) * tam], dtype=np.uint8).reshape(nh, largura_analise).astype(np.float32)
               for i in range(n)]
    return quadros, float(fps_analise)


def escolher_trecho(quadros, fps, min_s, limite_corte=40.0,
                    limiar_preto=12.0, limiar_branco=243.0):
    """Start (s) of the min_s window with most motion, no scene cut and no black/white."""
    n = len(quadros)
    if n <= 0 or fps <= 0:
        return 0.0
    difs = np.zeros(n, dtype=np.float64)
    invalido = np.zeros(n, dtype=bool)
    anterior = None
    for i, quadro in enumerate(quadros):
        arr = np.asarray(quadro, dtype=np.float32)
        media = float(np.mean(arr)) if arr.size else 0.0
        invalido[i] = media <= limiar_preto or media >= limiar_branco
        if anterior is not None:
            difs[i] = float(np.mean(np.abs(arr - anterior)))
        anterior = arr
    corte = difs > float(limite_corte)
    w = max(1, int(round(float(min_s) * float(fps))))
    if w > n:
        w = n
    melhor_inicio = None
    melhor_nota = -1.0
    for inicio in range(0, n - w + 1):
        if bool(invalido[inicio:inicio + w].any()):
            continue
        if w > 1 and bool(corte[inicio + 1:inicio + w].any()):
            continue
        nota = float(np.mean(difs[inicio + 1:inicio + w])) if w > 1 else 0.0
        if nota > melhor_nota + 1e-12:
            melhor_nota = nota
            melhor_inicio = inicio
    if melhor_inicio is None:
        # No clean window: still avoid black/white frames and cuts when possible.
        for inicio in range(0, n - w + 1):
            inval = int(invalido[inicio:inicio + w].sum())
            cortes = int(corte[inicio + 1:inicio + w].sum()) if w > 1 else 0
            nota = float(np.mean(difs[inicio + 1:inicio + w])) if w > 1 else 0.0
            chave = (-(inval + cortes * 2), nota)
            if melhor_inicio is None or chave > melhor_nota:
                melhor_nota = chave
                melhor_inicio = inicio
    return round(float(melhor_inicio) / float(fps), 3)


def melhor_trecho_video(caminho, min_s):
    quadros, fps = _quadros_para_analise(caminho)
    if not quadros or fps <= 0:
        return 0.0
    return escolher_trecho(quadros, fps, min_s)


def _ler_quadro_video(caminho, tempo_s):
    cap = cv2.VideoCapture(str(caminho))
    if not cap.isOpened():
        return None
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, float(tempo_s) * 1000.0))
        ok, frame = cap.read()
        if not ok or frame is None:
            frame_idx = int(max(0, round(float(tempo_s) * fps)))
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
        if not ok or frame is None:
            return None
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    finally:
        cap.release()


def _quadro_placeholder(texto):
    imagem = Image.new('RGB', (320, 180), (28, 30, 34))
    desenho = ImageDraw.Draw(imagem)
    desenho.text((160, 90), str(texto)[:32], fill=(230, 230, 230), anchor='mm')
    return imagem


def gerar_miniatura_video(caminho, inicio, min_s):
    """3 frames of the chosen segment side by side -> JPG."""
    inicio = max(0.0, float(inicio))
    dur = max(0.1, float(min_s))
    tempos = [inicio + dur * f for f in (0.15, 0.5, 0.85)]
    paineis = []
    for tempo in tempos:
        rgb = _ler_quadro_video(caminho, tempo)
        if rgb is None:
            paineis.append(_quadro_placeholder(f'{tempo:.1f}s'))
        else:
            imagem = Image.fromarray(rgb)
            paineis.append(ImageOps.fit(imagem, (320, 180), method=Image.LANCZOS))
    folha = Image.new('RGB', (320 * 3, 180), (0, 0, 0))
    for indice, painel in enumerate(paineis):
        folha.paste(painel, (indice * 320, 0))
    return folha


def gerar_miniatura_imagem(caminho):
    try:
        with Image.open(caminho) as original:
            imagem = original.convert('RGB')
        return ImageOps.fit(imagem, (320, 180), method=Image.LANCZOS)
    except Exception:
        return _quadro_placeholder(Path(caminho).name)


def _salvar_jpg(imagem, destino):
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    imagem.convert('RGB').save(destino, 'JPEG', quality=86)
    return destino


# --------------------------------------------------------------------------- folha


def _fonte_folha(tamanho):
    for arquivo in ('segoeuib.ttf', 'arialbd.ttf'):
        for pasta in (Path('C:/Windows/Fonts'), Path('/usr/share/fonts/truetype/dejavu')):
            caminho = pasta / arquivo
            if caminho.is_file():
                try:
                    return ImageFont.truetype(str(caminho), int(tamanho))
                except OSError:
                    pass
    try:
        return ImageFont.load_default(size=int(tamanho))
    except TypeError:
        return ImageFont.load_default()


def montar_folha(entradas, destino):
    """Grid of thumbnails labelled `id/n`; entradas = [(id, n, caminho_jpg)]."""
    colunas = min(4, max(1, len(entradas)))
    linhas = max(1, int(math.ceil(len(entradas) / float(colunas))))
    celula_w, celula_h = 340, 220
    rotulo_h = 32
    largura = colunas * celula_w
    altura = linhas * celula_h
    folha = Image.new('RGB', (largura, altura), (18, 20, 24))
    desenho = ImageDraw.Draw(folha)
    fonte = _fonte_folha(22)
    for indice, (item_id, numero, caminho) in enumerate(entradas):
        col = indice % colunas
        lin = indice // colunas
        x0 = col * celula_w
        y0 = lin * celula_h
        try:
            with Image.open(caminho) as imagem:
                miniatura = ImageOps.contain(imagem.convert('RGB'),
                                             (celula_w - 8, celula_h - rotulo_h - 8),
                                             method=Image.LANCZOS)
        except Exception:
            miniatura = Image.new('RGB', (celula_w - 8, celula_h - rotulo_h - 8), (50, 50, 50))
        px = x0 + (celula_w - miniatura.width) // 2
        py = y0 + rotulo_h + (celula_h - rotulo_h - miniatura.height) // 2
        folha.paste(miniatura, (px, py))
        rotulo = f'{item_id}/{numero}'
        desenho.rectangle((x0, y0, x0 + celula_w - 1, y0 + rotulo_h - 1), fill=(8, 10, 14))
        desenho.text((x0 + 8, y0 + rotulo_h // 2), rotulo, fill=(255, 230, 0), font=fonte,
                     anchor='lm')
    _salvar_jpg(folha, destino)
    return destino


# --------------------------------------------------------------------------- fluxo principal


def _dados_item(item):
    item_id = str(item.get('id') or '').strip()
    if not item_id:
        raise ContextoError('item do plano sem "id"')
    termos = item.get('termos') or []
    if isinstance(termos, str):
        termos = [termos]
    tipo = str(item.get('tipo') or 'video').strip().lower()
    if tipo == 'imagem':
        tipos_busca = ['bitmap']
        tipos_pexels = ['imagem']
        tipo_pedido = 'imagem'
    elif tipo == 'ambos':
        tipos_busca = ['video', 'bitmap']
        tipos_pexels = ['video', 'imagem']
        tipo_pedido = 'ambos'
    else:
        tipo = 'video'
        tipos_busca = ['video']
        tipos_pexels = ['video']
        tipo_pedido = 'video'
    try:
        min_s = float(item.get('min_s') or 3)
    except (TypeError, ValueError):
        min_s = 3.0
    return item_id, tipo, termos, min_s, tipos_busca, tipos_pexels, tipo_pedido


def _buscar_candidatos_commons(cliente, item):
    item_id, tipo, termos, min_s, tipos_busca, _tipos_pexels, tipo_pedido = _dados_item(item)
    vistos = set()
    candidatos = []
    for termo in termos:
        for tb in tipos_busca:
            paginas = _requisitar_paginas(cliente, str(termo), tb)
            for pagina in paginas:
                cand = _candidato_de_pagina(pagina, tipo_pedido)
                if not cand:
                    continue
                chave = (cand.get('pagina') or cand.get('titulo') or '').casefold()
                if chave and chave in vistos:
                    continue
                if chave:
                    vistos.add(chave)
                cand['_origem'] = 'commons'
                candidatos.append(cand)

    def _nota(cand):
        faltas = 0
        if cand.get('tipo') == 'video':
            altura = int(cand.get('altura') or 0)
            dur = float(cand.get('duracao') or 0)
            tamanho = int(cand.get('tamanho') or 0)
            hd = altura >= 720
            dur_ok = dur <= 0 or dur >= min_s
            pequeno = tamanho <= 0 or tamanho <= MAX_BYTES or \
                cand.get('url_download') != cand.get('url')
            faltas = sum(0 if ok else 1 for ok in (hd, dur_ok, pequeno))
            return (faltas, 0 if hd else 1, 0 if dur_ok else 1, 0 if pequeno else 1,
                    -(int(cand.get('largura') or 0) * max(1, altura)), -dur)
        largura = int(cand.get('largura') or 0)
        altura = int(cand.get('altura') or 0)
        return (0 if largura >= 1000 else 1, -(largura * max(1, altura)), 0)

    candidatos.sort(key=_nota)
    return item_id, tipo, min_s, candidatos


def _buscar_candidatos_pexels(cliente, item, orientacao=None):
    item_id, tipo, termos, min_s, _tipos_busca, tipos_pexels, _tipo_pedido = _dados_item(item)
    por_termo = []
    vistos_global = set()
    termos_vistos = set()
    for termo in termos:
        termo_txt = str(termo)
        if termo_txt in termos_vistos:
            continue
        termos_vistos.add(termo_txt)
        cands_termo = []
        for tp in tipos_pexels:
            itens = _requisitar_pexels(cliente, termo_txt, tp, orientacao)
            for ordem, obj in enumerate(itens or []):
                if tp == 'video':
                    cand = _candidato_pexels_video(obj, orientacao)
                else:
                    cand = _candidato_pexels_imagem(obj)
                if not cand:
                    continue
                chave = (cand.get('pagina') or cand.get('url_download') or
                         cand.get('titulo') or '').casefold()
                if not chave or chave in vistos_global:
                    continue
                vistos_global.add(chave)
                cand['_ordem'] = ordem
                cand['_termo'] = termo_txt
                cand['_longo'] = (cand.get('tipo') == 'video'
                                  and float(cand.get('duracao') or 0) > 60.0)
                cands_termo.append(cand)
        por_termo.append((termo_txt, cands_termo))
    selecionados = _selecionar_candidatos_pexels(por_termo, min_s)
    return item_id, tipo, min_s, selecionados


def _buscar_candidatos_item(cliente, item, cliente_pexels=None, orientacao=None,
                            chave_pexels=None):
    if not isinstance(item, dict):
        raise ContextoError('cada item do plano precisa ser um objeto')
    fonte = str(item.get('fonte') or 'auto').strip().lower() or 'auto'
    if fonte not in ('auto', 'pexels', 'commons'):
        raise ContextoError(
            f'fonte inválida no item {item.get("id")!r}: {fonte!r} '
            '(use "pexels", "commons" ou "auto")')
    if fonte == 'commons' or cliente_pexels is None:
        return _buscar_candidatos_commons(cliente, item)
    try:
        item_id, tipo, min_s, cands_pexels = _buscar_candidatos_pexels(
            cliente_pexels, item, orientacao=orientacao)
    except ContextoError as exc:
        if fonte == 'pexels':
            raise
        chave = chave_pexels or getattr(cliente_pexels, '_chave', None)
        print('  pexels falhou; usando Commons: ' +
              _sanitizar_texto(str(exc), chave), file=sys.stderr, flush=True)
        return _buscar_candidatos_commons(cliente, item)
    if fonte == 'pexels':
        return item_id, tipo, min_s, cands_pexels
    if len(cands_pexels) >= 2:
        return item_id, tipo, min_s, cands_pexels
    item_id_c, tipo_c, min_s_c, cands_commons = _buscar_candidatos_commons(cliente, item)
    combinados = list(cands_pexels)
    vistos = {(c.get('pagina') or c.get('titulo') or '').casefold() for c in combinados}
    for cand in cands_commons:
        chave = (cand.get('pagina') or cand.get('titulo') or '').casefold()
        if chave and chave in vistos:
            continue
        if chave:
            vistos.add(chave)
        combinados.append(cand)
        if len(combinados) >= MAX_CANDIDATOS:
            break
    return item_id_c, tipo_c, min_s_c, combinados[:MAX_CANDIDATOS]


def _normalizar_orientacao(valor):
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ContextoError('orientacao deve ser "portrait", "landscape" ou "any"')
    texto = valor.strip().lower()
    if not texto or texto == 'any':
        return None
    if texto not in ('portrait', 'landscape'):
        raise ContextoError(
            f'orientacao inválida: {valor!r} (use "portrait", "landscape" ou "any")')
    return texto


def processar_plano(plano, out, cliente=None, baixador=None, pausa_requisicoes=None,
                    cliente_pexels=None, chave_pexels=None, env_path=None):
    """Run the context search for a plan list; returns (resultado, folha_path)."""
    orientacao = None
    if isinstance(plano, dict) and 'itens' in plano:
        orientacao = _normalizar_orientacao(plano.get('orientacao'))
        plano = plano.get('itens') or []
    if not isinstance(plano, list):
        raise ContextoError('plano.json precisa ser uma lista de itens')
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cliente = cliente or ClienteCommons()
    if pausa_requisicoes is not None:
        cliente.intervalo = float(pausa_requisicoes)
    chave = chave_pexels if chave_pexels is not None else carregar_chave_pexels(env_path=env_path)
    if cliente_pexels is None and chave:
        cliente_pexels = ClientePexels(chave)
    if cliente_pexels is not None and not chave:
        chave = getattr(cliente_pexels, '_chave', None)
    cliente_cdn = _ClienteCdnPexels(cliente_pexels) if cliente_pexels is not None else None
    baixador = baixador or baixar_url
    resultado = []
    entradas_folha = []
    n_baixados_total = 0
    for item in plano:
        print(f'contexto: {item.get("id")}...', file=sys.stderr, flush=True)
        if not isinstance(item, dict):
            raise ContextoError('cada item do plano precisa ser um objeto')
        item_id, tipo, min_s, candidatos = _buscar_candidatos_item(
            cliente, item, cliente_pexels=cliente_pexels, orientacao=orientacao,
            chave_pexels=chave)
        pasta = out / item_id
        pasta.mkdir(parents=True, exist_ok=True)
        saidos = []
        numero = 0
        for cand in candidatos:
            if len(saidos) >= MAX_CANDIDATOS:
                break
            extensao = cand.get('extensao') or _extensao_url(
                cand.get('url_download'), cand.get('mime'), cand.get('tipo'))
            proximo = numero + 1
            arquivo = pasta / f'{proximo}{extensao}'
            print(f'baixando {item_id}/{proximo} …', file=sys.stderr, flush=True)
            cliente_baixada = cliente_cdn if (
                cand.get('_origem') == 'pexels' and cliente_cdn is not None) else cliente
            try:
                try:
                    baixador(cliente_baixada, cand['url_download'], arquivo,
                             max_bytes=MAX_BYTES)
                except TypeError:
                    baixador(cliente_baixada, cand['url_download'], arquivo)
            except Exception:
                try:
                    if arquivo.exists():
                        arquivo.unlink()
                except OSError:
                    pass
                continue
            numero = proximo
            n_baixados_total += 1
            # Local media probe fills dimensions/duration when the API omitted them.
            if cand.get('tipo') == 'video':
                inicio = 0.0
                try:
                    quadros, fps = _quadros_para_analise(arquivo)
                    if quadros and fps > 0:
                        duracao_local = len(quadros) / float(fps)
                        if not cand.get('duracao'):
                            cand['duracao'] = round(duracao_local, 3)
                        inicio = escolher_trecho(quadros, fps, min_s)
                        h, w = quadros[0].shape[:2]
                        if not cand.get('largura') or not cand.get('altura'):
                            cap = cv2.VideoCapture(str(arquivo))
                            try:
                                w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or w)
                                h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or h)
                            finally:
                                cap.release()
                            cand['largura'] = w
                            cand['altura'] = h
                    else:
                        inicio = 0.0
                except Exception:
                    inicio = 0.0
                cand['inicio'] = round(float(inicio), 3)
                miniatura = gerar_miniatura_video(arquivo, cand['inicio'], min_s)
            else:
                cand['inicio'] = None
                try:
                    with Image.open(arquivo) as imagem:
                        if not cand.get('largura') or not cand.get('altura'):
                            cand['largura'], cand['altura'] = imagem.size
                except Exception:
                    pass
                miniatura = gerar_miniatura_imagem(arquivo)
            miniatura_path = pasta / f'{numero}.jpg'
            _salvar_jpg(miniatura, miniatura_path)
            fonte_path = pasta / f'{numero}.fonte.txt'
            fonte_path.write_text(_fonte_txt(cand), encoding='utf-8')
            candidato_saida = {
                'n': numero,
                'caminho': str(arquivo),
                'arquivo': str(arquivo),
                'miniatura': str(miniatura_path),
                'fonte': str(fonte_path),
                'tipo': cand.get('tipo'),
                'largura': int(cand.get('largura') or 0),
                'altura': int(cand.get('altura') or 0),
                'w': int(cand.get('largura') or 0),
                'h': int(cand.get('altura') or 0),
                'duracao': round(float(cand.get('duracao') or 0.0), 3),
                'inicio': cand.get('inicio'),
                'titulo': cand.get('titulo', ''),
                'pagina': cand.get('pagina', ''),
                'autor': cand.get('autor', ''),
                'licenca': cand.get('licenca', ''),
                'licenca_url': cand.get('licenca_url', ''),
                'credito': cand.get('credito', ''),
            }
            saidos.append(candidato_saida)
            entradas_folha.append((item_id, numero, str(miniatura_path)))
        resultado.append({
            'id': item_id,
            'termos': item.get('termos') or [],
            'tipo': tipo,
            'min_s': min_s,
            'candidatos': saidos,
        })
    folha_path = montar_folha(entradas_folha, out / 'folha.jpg')
    (out / 'contexto.json').write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2), encoding='utf-8')
    return resultado, folha_path


def run(plano_path, out):
    """CLI entry point: python cli.py reels-contexto plano.json --out pasta."""
    caminho = Path(plano_path).expanduser()
    try:
        plano = json.loads(caminho.read_text(encoding='utf-8'))
    except FileNotFoundError:
        print(f'Erro: plano não encontrado: {caminho}', file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f'Erro: não foi possível ler o plano {caminho}: {exc}', file=sys.stderr)
        return 2
    if not out:
        print('Erro: informe --out PASTA', file=sys.stderr)
        return 2
    try:
        resultado, folha = processar_plano(plano, out)
    except (ContextoError, OSError, ValueError, RuntimeError) as exc:
        chave = carregar_chave_pexels()
        print(f'Erro: {_sanitizar_texto(exc, chave)}', file=sys.stderr)
        return 1
    total = sum(len(item['candidatos']) for item in resultado)
    print(f'contexto: {len(resultado)} item(ns), {total} candidato(s) em {Path(out)}')
    print(f'json: {Path(out) / "contexto.json"}')
    print(f'folha: {folha}')
    return 0
