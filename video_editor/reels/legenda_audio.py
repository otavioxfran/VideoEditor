"""Words from the final voice track for scene-template reels (RT10).

When a reel has ``legenda_do_audio: true`` the captions, highlighted words and the
punchline timing must follow what is actually spoken in the edited reel, not the
timings kept in ``transcript.json`` (which can be off when a line was repeated and
the cut removed the first attempt). The voice is extracted with the same cuts as the
render and transcribed with faster-whisper; the raw words are cached by the audio
content sha1 in ``config/legendas-audio/`` (outside git by ``config/.gitignore``).
"""
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
from pathlib import Path

from video_editor import media, settings

from .spec import ReelError

MODELO = 'mobiuslabsgmbh/faster-whisper-large-v3-turbo'
IDIOMA = 'pt'
DURACAO_MINIMA = 0.08
VERSAO_CACHE = 1
CACHE_DIR = settings.BASE_DIR / 'config' / 'legendas-audio'


# --------------------------------------------------------------------------- cache


def sha1_arquivo(caminho):
    """sha1 of the audio file content (the cache key)."""
    digest = hashlib.sha1()
    with open(caminho, 'rb') as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b''):
            digest.update(bloco)
    return digest.hexdigest()


def caminho_cache(chave, cache_dir=None):
    """Path ``<cache>/<sha1>.json`` for one audio content."""
    pasta = Path(cache_dir) if cache_dir is not None else Path(CACHE_DIR)
    return pasta / f'{chave}.json'


def _ler_cache(caminho):
    try:
        dados = json.loads(Path(caminho).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if isinstance(dados, dict):
        dados = dados.get('palavras')
    if not isinstance(dados, list):
        return None
    saida = []
    for item in dados:
        if not isinstance(item, dict):
            return None
        try:
            texto = str(item.get('t', item.get('text', ''))).strip()
            s = float(item.get('s', item.get('start')))
            e = float(item.get('e', item.get('end')))
        except (TypeError, ValueError):
            return None
        if not texto or not math.isfinite(s) or not math.isfinite(e):
            return None
        saida.append({'t': texto, 's': s, 'e': e})
    return saida


def _salvar_cache(caminho, palavras):
    caminho = Path(caminho)
    temporario = None
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        dados = {
            'versao': VERSAO_CACHE,
            'modelo': MODELO,
            'palavras': [{'t': p['t'], 's': float(p['s']), 'e': float(p['e'])}
                         for p in palavras],
        }
        fd, nome = tempfile.mkstemp(prefix=caminho.stem + '-', suffix='.tmp',
                                    dir=str(caminho.parent))
        temporario = Path(nome)
        with os.fdopen(fd, 'w', encoding='utf-8') as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False, indent=2)
        os.replace(temporario, caminho)
        temporario = None
    except OSError:
        pass
    finally:
        if temporario is not None:
            try:
                temporario.unlink()
            except OSError:
                pass


# --------------------------------------------------------------------------- word cleanup


def _coletar_segmentos(segmentos):
    """Raw word dicts from faster-whisper segments (objects or dictionaries)."""
    palavras = []
    for segmento in segmentos or []:
        if isinstance(segmento, dict):
            itens = segmento.get('words') or []
        else:
            itens = getattr(segmento, 'words', None) or []
        for item in itens:
            if isinstance(item, dict):
                texto = item.get('word', item.get('text', item.get('t', '')))
                inicio = item.get('start', item.get('s'))
                fim = item.get('end', item.get('e'))
            else:
                texto = getattr(item, 'word', getattr(item, 'text', getattr(item, 't', '')))
                inicio = getattr(item, 'start', getattr(item, 's', None))
                fim = getattr(item, 'end', getattr(item, 'e', None))
            try:
                inicio = float(inicio)
                fim = float(fim)
            except (TypeError, ValueError):
                continue
            if not (math.isfinite(inicio) and math.isfinite(fim)):
                continue
            texto = str(texto or '').strip()
            if not texto:
                continue
            palavras.append({'t': texto, 's': inicio, 'e': fim})
    return palavras


def _cola(anterior, texto):
    """Same joining rule as ``timeline.collect_words`` for numbers/currency/percent."""
    if re.match(r'^%|^[,.]\d', texto):
        return bool(re.search(r'\d$', anterior))
    if texto.startswith('$'):
        return anterior.upper() in ('R', 'US')
    if re.match(r'^\d', texto) and anterior.upper() in ('R$', 'US$'):
        return True
    return False


def _juntar_numeros(palavras):
    """Join ``82 %``, ``R $2``/``R$ 3`` and ``34 ,2`` as one word, like collect_words."""
    saida = []
    for palavra in palavras:
        texto = str(palavra.get('t', '')).strip()
        if not texto:
            continue
        try:
            s = float(palavra.get('s'))
            e = float(palavra.get('e'))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(s) and math.isfinite(e)):
            continue
        if saida and _cola(saida[-1]['t'], texto):
            saida[-1]['t'] += texto
            saida[-1]['e'] = e
            continue
        if texto.strip(' .,!?') == '%':
            continue  # lone "%" without the number before it means nothing
        saida.append({'t': texto, 's': s, 'e': e})
    return saida


def _normalizar_tempos(palavras):
    """Increasing starts, no overlap and every word at least 0.08 s long."""
    saida = []
    anterior_fim = 0.0
    for palavra in palavras:
        texto = str(palavra.get('t', '')).strip()
        if not texto:
            continue
        try:
            s = float(palavra.get('s'))
            e = float(palavra.get('e'))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(s) and math.isfinite(e)):
            continue
        s = max(0.0, s)
        if saida and s < anterior_fim:
            s = anterior_fim
        if e < s + DURACAO_MINIMA - 1e-9:
            e = s + DURACAO_MINIMA
        saida.append({'t': texto, 's': float(s), 'e': float(e)})
        anterior_fim = e
    return saida


def normalizar_palavras(palavras):
    """Join split numbers then enforce increasing, non-overlapping timings."""
    return _normalizar_tempos(_juntar_numeros(palavras))


# --------------------------------------------------------------------------- corrigir


def _padroes_corrigir(trocas):
    padroes = []
    for chave, valor in (trocas or {}).items():
        partes = [p.strip('.,!?;:').lower() for p in str(chave).split() if p.strip('.,!?;:')]
        if not partes:
            continue
        padroes.append((tuple(partes), str(valor)))
    # longer phrases first, so a single word never hides a multi-word key
    padroes.sort(key=lambda item: (-len(item[0]), str(item[1])))
    return padroes


def aplicar_corrigir(palavras, trocas):
    """Apply single- or multi-word caption fixes (``"em bedien": "Embeddings"``)."""
    padroes = _padroes_corrigir(trocas)
    base = [dict(p) for p in (palavras or [])]
    if not padroes:
        return _normalizar_tempos(base)
    saida = []
    i = 0
    n = len(base)
    while i < n:
        combinou = None
        for partes, valor in padroes:
            m = len(partes)
            if i + m > n:
                continue
            ok = True
            for j, parte in enumerate(partes):
                texto = str(base[i + j].get('t', ''))
                if texto.strip('.,!?;:').lower() != parte:
                    ok = False
                    break
            if ok:
                combinou = (m, valor)
                break
        if combinou is None:
            saida.append(dict(base[i]))
            i += 1
            continue
        quantidade, valor = combinou
        primeiro = base[i]
        ultimo = base[i + quantidade - 1]
        texto_primeiro = str(primeiro.get('t', ''))
        nucleo_primeiro = texto_primeiro.strip('.,!?;:')
        if nucleo_primeiro and nucleo_primeiro in texto_primeiro:
            prefixo = texto_primeiro[:texto_primeiro.find(nucleo_primeiro)]
        else:
            prefixo = ''
        texto_ultimo = str(ultimo.get('t', ''))
        nucleo_ultimo = texto_ultimo.strip('.,!?;:')
        if nucleo_ultimo and nucleo_ultimo in texto_ultimo:
            pos = texto_ultimo.rfind(nucleo_ultimo)
            sufixo = texto_ultimo[pos + len(nucleo_ultimo):]
        else:
            sufixo = ''
        novo = dict(primeiro)
        novo['t'] = f'{prefixo}{valor}{sufixo}'
        novo['s'] = float(primeiro.get('s', 0.0))
        novo['e'] = float(ultimo.get('e', novo['s']))
        saida.append(novo)
        i += quantidade
    return _normalizar_tempos(saida)


# --------------------------------------------------------------------------- faster-whisper


def _retorno_para_palavras(resultado):
    """Accept words, segments or ``(segments, info)`` from an injected transcriber."""
    if isinstance(resultado, tuple) and len(resultado) == 2:
        candidato = resultado[0]
        if not isinstance(candidato, (str, bytes)) and hasattr(candidato, '__iter__'):
            resultado = candidato
    itens = list(resultado or [])
    if not itens:
        return []
    primeiro = itens[0]
    if isinstance(primeiro, dict):
        tem_words = 'words' in primeiro
        eh_palavra = any(k in primeiro for k in ('t', 'word', 'text'))
    else:
        tem_words = hasattr(primeiro, 'words')
        eh_palavra = any(hasattr(primeiro, k) for k in ('word', 'text'))
    if tem_words:
        return _coletar_segmentos(itens)
    if eh_palavra:
        return _coletar_segmentos([{'words': itens}])
    return _coletar_segmentos(itens)


def transcrever(caminho, modelo=MODELO):
    """Transcribe the final voice with faster-whisper; CUDA float16, else CPU int8."""
    from faster_whisper import WhisperModel

    def executar(dispositivo, compute_type):
        whisper = WhisperModel(modelo, device=dispositivo, compute_type=compute_type)
        resultado = whisper.transcribe(
            str(caminho), language=IDIOMA, word_timestamps=True,
            condition_on_previous_text=False,
        )
        return _retorno_para_palavras(resultado)

    try:
        brutas = executar('cuda', 'float16')
    except Exception:
        try:
            brutas = executar('cpu', 'int8')
        except Exception as exc:
            raise ReelError(f'não foi possível transcrever a legenda do áudio: {exc}') from None
    return normalizar_palavras(brutas)


def palavras_do_audio(caminho, reel=None, transcritor=None, cache_dir=None):
    """Raw audio words (cached by sha1), corrected by ``reel.corrigir`` afterwards."""
    caminho = Path(caminho)
    chave = sha1_arquivo(caminho)
    cache = caminho_cache(chave, cache_dir)
    palavras = _ler_cache(cache)
    if palavras is None:
        if transcritor is None:
            brutas = transcrever(caminho)
        else:
            if hasattr(transcritor, 'transcrever'):
                resultado = transcritor.transcrever(str(caminho))
            else:
                resultado = transcritor(str(caminho))
            brutas = normalizar_palavras(_retorno_para_palavras(resultado))
        palavras = normalizar_palavras(brutas)
        _salvar_cache(cache, palavras)
    else:
        palavras = _normalizar_tempos([dict(p) for p in palavras])
    trocas = getattr(reel, 'corrigir', None) if reel is not None else None
    if trocas:
        return aplicar_corrigir(palavras, trocas)
    return palavras


# --------------------------------------------------------------------------- final voice / CLI


def _voz_final(spec, reel, destino):
    """Extract the voice with the same pieces, cuts, offset and trim as render_cenas."""
    from .spec import ReelError as _ReelError
    from .templates import select_expression
    from .timeline import split_windows, total_duration

    gravacao = spec.gravacoes[reel.gravacao]
    camera = spec.camera_path(gravacao)
    if not camera.is_file():
        raise _ReelError(
            f'reel {reel.id}: arquivo da câmera não encontrado: {camera}')
    job_dir = spec.job_dir(gravacao)
    if not job_dir.is_dir():
        raise _ReelError(
            f'reel {reel.id}: job {gravacao.job!r} não encontrado em {spec.jobs_dir()}')
    try:
        edit = json.loads((job_dir / 'edit.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise _ReelError(
            f'reel {reel.id}: edit.json não encontrado em {job_dir / "edit.json"}') from None
    except (OSError, ValueError) as exc:
        raise _ReelError(
            f'reel {reel.id}: não foi possível ler {job_dir / "edit.json"}: {exc}') from None
    try:
        corpo = split_windows(reel.janelas, edit.get('cuts') or [])
    except _ReelError as exc:
        raise _ReelError(f'reel {reel.id}: {exc}') from None
    pieces = ([tuple(reel.abertura)] + corpo) if reel.abertura else corpo
    duracao = total_duration(pieces)
    n_frames = max(1, int(round(duracao * 30)))
    duracao_real = n_frames / 30.0

    offset = float(gravacao.offset or 0.0)
    seek = max(0.0, min(inicio for inicio, _ in corpo) - offset - 1.0)
    comprimento = max(0.05, max(fim for _, fim in corpo) - offset - seek + 0.5)
    entradas = ['-ss', f'{seek:.3f}', '-t', f'{comprimento:.3f}', '-i', str(camera)]
    if len(pieces) > len(corpo):
        inicio_ab, fim_ab = pieces[0]
        a_seek = max(0.0, inicio_ab - offset)
        a_len = fim_ab - inicio_ab + 0.5
        entradas += ['-ss', f'{a_seek:.3f}', '-t', f'{a_len:.3f}', '-i', str(camera)]
        frase = fim_ab - inicio_ab
        selecao = select_expression(pieces[1:], offset=offset, seek=seek)
        filtro = (
            f'[1:a]atrim=duration={frase:.6f},asetpts=PTS-STARTPTS[aba];'
            f"[0:a]aselect='{selecao}',asetpts=N/SR/TB[corpoa];"
            f'[aba][corpoa]concat=n=2:v=0:a=1,aresample=48000,'
            f'atrim=duration={duracao_real:.6f}[a]'
        )
    else:
        selecao = select_expression(pieces, offset=offset, seek=seek)
        filtro = (
            f"[0:a]aselect='{selecao}',asetpts=N/SR/TB,aresample=48000,"
            f'atrim=duration={duracao_real:.6f}[a]'
        )
    try:
        ffmpeg = media.binary('ffmpeg')
    except FileNotFoundError:
        ffmpeg = 'ffmpeg'
    comando = [
        ffmpeg, '-nostdin', '-v', 'error', '-y', *entradas,
        '-filter_complex', filtro, '-map', '[a]', '-vn',
        '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2',
        '-t', f'{duracao_real:.6f}', str(destino),
    ]
    resultado = subprocess.run(comando, capture_output=True, text=True,
                               encoding='utf-8', errors='replace')
    destino = Path(destino)
    if resultado.returncode != 0 or not destino.is_file() or destino.stat().st_size == 0:
        raise _ReelError(
            f'reel {reel.id}: não foi possível preparar a voz para a legenda: '
            + (resultado.stderr or f'código {resultado.returncode}')[-2000:]
        )
    return destino


def palavras_para_reel(spec, reel, transcritor=None, cache_dir=None):
    """Words from the reel's final voice (used by the renderer and reels-sugerir)."""
    with tempfile.TemporaryDirectory(prefix='.legenda-audio-') as pasta:
        voz = Path(pasta) / 'voz.wav'
        _voz_final(spec, reel, voz)
        return palavras_do_audio(voz, reel, transcritor=transcritor, cache_dir=cache_dir)


def instalar_em_destaques():
    """Make ``reels-sugerir`` use the audio words when the reel asks for them."""
    from . import destaques

    atual = destaques.carregar_palavras
    if getattr(atual, '_legenda_audio', False):
        return
    original = atual

    def carregar_palavras(spec, reel):
        if getattr(reel, 'legenda_do_audio', False):
            return palavras_para_reel(spec, reel)
        return original(spec, reel)

    carregar_palavras._legenda_audio = True
    destaques.carregar_palavras = carregar_palavras
