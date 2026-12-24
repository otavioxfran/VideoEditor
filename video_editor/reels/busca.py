"""Picture search for molde Q.

Google Images through Serper (https://serper.dev) with the Creative Commons filter
(`tbs=il:cl`), stock sites, news sites and shops blocked, Wikimedia first, at least 1000 px
wide. The first few clean pictures are saved next to the SPEC; the reel uses the first and
the others stay there to swap by hand. Each picture gets a `.fonte.txt` with where it came
from (CC usually asks for credit).

The API key is read from `config/serper.local.json` ({"api_key": "..."}) or from the
file named by `VIDEO_EDITOR_SERPER_KEY_FILE`; it is never printed or logged.
"""
import io
import json
import os
from pathlib import Path
from urllib.parse import urlparse

from video_editor import settings

SERPER_URL = 'https://google.serper.dev/images'
MAX_BYTES = 15 * 1024 * 1024
LARGURA_MINIMA = 1000
TIPOS = {'image/jpeg': '.jpg', 'image/jpg': '.jpg', 'image/png': '.png', 'image/webp': '.webp'}
CHAVES = tuple(Path(caminho) for caminho in (
    settings.BASE_DIR / 'config' / 'serper.local.json',
    os.environ.get('VIDEO_EDITOR_SERPER_KEY_FILE', '').strip(),
) if caminho)

BLOQUEADOS = (
    'istockphoto.com', 'shutterstock.com', 'depositphotos.com', 'dreamstime.com', '123rf.com',
    'alamy.com', 'stock.adobe.com', 'adobestock.com', 'freepik.com', 'vecteezy.com',
    'canstockphoto.com', 'bigstockphoto.com', 'pond5.com', 'agefotostock.com', 'unsplash.com',
    'youtube.com', 'ytimg.com', 'youtu.be', 'vimeo.com', 'globo.com', 'glbimg.com', 'uol.com.br',
    'estadao.com.br', 'cnnbrasil.com.br', 'metropoles.com', 'terra.com.br', 'r7.com',
    'sbt.com.br', 'istoe.com.br', 'abril.com.br', 'exame.com', 'infomoney.com.br',
    'bloomberg.com', 'bloomberglinea.com', 'bloomberglinea.com.br', 'poder360.com.br',
    'cartacapital.com.br', 'gazetadopovo.com.br', 'correiobraziliense.com.br', 'reuters.com',
    'apnews.com', 'afp.com', 'instagram.com', 'facebook.com', 'fbcdn.net', 'tiktok.com',
    'x.com', 'twimg.com', 'pngtree.com',
)
BLOQUEADOS_RAIZ = ('gettyimages', 'shopee', 'mercadolivre', 'mercadolibre', 'amazon',
                   'aliexpress', 'magazineluiza', 'magalu', 'americanas', 'casasbahia', 'kabum',
                   'pinterest')


class BuscaError(RuntimeError):
    pass


def _chave():
    for caminho in CHAVES:
        try:
            dados = json.loads(Path(caminho).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        chave = dados.get('api_key') if isinstance(dados, dict) else None
        if isinstance(chave, str) and chave:
            return chave
    raise BuscaError('chave do Serper não encontrada: crie config/serper.local.json com '
                     '{"api_key": "..."}')


def _host(valor):
    if not isinstance(valor, str) or not valor.strip():
        return ''
    texto = valor.strip()
    if texto.startswith('//'):
        texto = 'https:' + texto
    host = urlparse(texto).hostname if '://' in texto else texto.split('/', 1)[0]
    return (host or '').rstrip('.').lower()


def bloqueado(item):
    for campo in ('domain', 'link', 'imageUrl'):
        host = _host(item.get(campo))
        if not host:
            continue
        if any(host == d or host.endswith('.' + d) for d in BLOQUEADOS):
            return True
        if any(parte in BLOQUEADOS_RAIZ for parte in host.split('.')[:-1]):
            return True
    return False


def candidatas(imagens):
    """Usable results, Wikimedia first, then the biggest."""
    boas = []
    for item in imagens or []:
        if not isinstance(item, dict) or not item.get('imageUrl') or bloqueado(item):
            continue
        try:
            largura, altura = int(item.get('imageWidth')), int(item.get('imageHeight'))
        except (TypeError, ValueError):
            continue
        if largura >= LARGURA_MINIMA and altura > 0 and 0.5 <= largura / altura <= 2.2:
            boas.append(item)
    boas.sort(key=lambda i: (0 if _host(i.get('domain')).endswith('wikimedia.org') else 1,
                             -int(i['imageWidth']) * int(i['imageHeight'])))
    return boas


def _baixar(sessao, url):
    import requests
    from PIL import Image

    try:
        resposta = sessao.get(url, timeout=(10, 30), stream=True,
                              headers={'User-Agent': 'Mozilla/5.0 (video-editor reels)'})
    except (requests.ConnectionError, requests.Timeout):
        return None
    tipo = (resposta.headers.get('Content-Type') or '').split(';')[0].strip().lower()
    if resposta.status_code != 200 or tipo not in TIPOS:
        return None
    dados = bytearray()
    for pedaco in resposta.iter_content(chunk_size=1024 * 1024):
        dados += pedaco
        if len(dados) > MAX_BYTES:
            return None
    try:
        imagem = Image.open(io.BytesIO(bytes(dados)))
        imagem.verify()
        largura = Image.open(io.BytesIO(bytes(dados))).width
    except Exception:
        return None
    return (bytes(dados), TIPOS[tipo]) if largura >= LARGURA_MINIMA else None


def buscar(consulta, pasta, nome, quantas=3, sessao=None):
    """Save up to `quantas` clean CC pictures as `<nome>-1.jpg`, ... and return their paths."""
    import requests

    sessao = sessao or requests.Session()
    try:
        resposta = sessao.post(
            SERPER_URL,
            headers={'X-API-KEY': _chave(), 'Content-Type': 'application/json'},
            json={'q': consulta, 'gl': 'br', 'hl': 'pt-br', 'num': 20, 'tbs': 'il:cl'},
            timeout=(10, 30),
        )
    except (requests.ConnectionError, requests.Timeout) as exc:
        raise BuscaError(f'busca de imagem: falha de rede ({type(exc).__name__})') from None
    if resposta.status_code != 200:
        raise BuscaError(f'busca de imagem: o Serper respondeu {resposta.status_code}')
    try:
        imagens = resposta.json().get('images')
    except (ValueError, AttributeError):
        raise BuscaError('busca de imagem: resposta inválida do Serper') from None

    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    salvas = []
    for item in candidatas(imagens):
        baixada = _baixar(sessao, item['imageUrl'])
        if not baixada:
            continue
        dados, extensao = baixada
        destino = pasta / f'{nome}-{len(salvas) + 1}{extensao}'
        destino.write_bytes(dados)
        fonte = item.get('link') or item['imageUrl']
        destino.with_suffix('.fonte.txt').write_text(
            f'{fonte}\nbusca: {consulta}\nlicença: Creative Commons (filtro do Google Imagens)\n',
            encoding='utf-8')
        salvas.append(destino)
        if len(salvas) >= quantas:
            break
    if not salvas:
        raise BuscaError(f'nenhuma imagem livre e limpa para "{consulta}"')
    return salvas


def ja_baixadas(pasta, nome):
    pasta = Path(pasta)
    if not pasta.is_dir():
        return []
    return sorted(p for p in pasta.glob(f'{nome}-*') if p.suffix.lower() in set(TIPOS.values()))


def consultas(busca):
    """'robô escritório computador|robot' -> each option, then each one shortened word by word."""
    opcoes = [o.strip() for o in str(busca).split('|') if o.strip()]
    vistas, saida = set(), []
    for opcao in opcoes:
        palavras = opcao.split()
        for fim in range(len(palavras), 0, -1):
            consulta = ' '.join(palavras[:fim])
            if consulta not in vistas:
                vistas.add(consulta)
                saida.append(consulta)
    return saida


def buscar_com_alternativas(busca, pasta, nome, quantas=3, sessao=None):
    """Try the options and their shorter forms until one gives clean pictures."""
    ultimo = None
    for consulta in consultas(busca):
        try:
            return buscar(consulta, pasta, nome, quantas=quantas, sessao=sessao)
        except BuscaError as exc:
            if 'nenhuma imagem' not in str(exc):
                raise
            ultimo = exc
    raise ultimo or BuscaError(f'busca vazia: "{busca}"')
