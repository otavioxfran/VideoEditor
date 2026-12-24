"""Rodízio de músicas e escolha automática do início (drop) para os moldes R/S/T.

O histórico fica em ``config/musicas-historico.json`` e a análise de áudio em
``config/musicas-cache.json`` (ambos fora do git pelo ``config/.gitignore``).
"""
import hashlib
import json
import math
import os
import random
import shutil
import subprocess
import sys
import wave
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from video_editor import media, settings

EXTENSOES = ('.mp3', '.wav', '.m4a', '.flac', '.ogg', '.opus')
DURACAO_MINIMA = 10.0
DURACAO_JANELA_FORTE = 15.0
ANALISE_TAXA = 8000
ANALISE_HOP = 0.05
PISO_DB = -240.0  # silêncio digital bem abaixo de qualquer música real
# Versão do algoritmo de escolha do drop; entra na chave do cache para invalidar
# análises calculadas com regras antigas.
VERSAO_DROP = 2

CONFIG_DIR = settings.BASE_DIR / 'config'
HISTORICO_PATH = CONFIG_DIR / 'musicas-historico.json'
CACHE_PATH = CONFIG_DIR / 'musicas-cache.json'

_CONFIG_INICIAL = CONFIG_DIR
_HISTORICO_INICIAL = HISTORICO_PATH
_CACHE_INICIAL = CACHE_PATH


class MusicaError(RuntimeError):
    """Falha ao escolher/ler uma música da pasta."""


@dataclass
class Escolha:
    faixa: Path
    inicio: float
    de_pasta: bool = False


def _config_dir():
    if Path(CONFIG_DIR) != Path(_CONFIG_INICIAL):
        return Path(CONFIG_DIR)
    return Path(_CONFIG_INICIAL)


def caminho_historico():
    """Caminho efetivo do histórico (respeita monkeypatch de CONFIG_DIR/HISTORICO_PATH)."""
    if Path(HISTORICO_PATH) != Path(_HISTORICO_INICIAL):
        return Path(HISTORICO_PATH)
    return _config_dir() / 'musicas-historico.json'


def caminho_cache():
    """Caminho efetivo do cache (respeita monkeypatch de CONFIG_DIR/CACHE_PATH)."""
    if Path(CACHE_PATH) != Path(_CACHE_INICIAL):
        return Path(CACHE_PATH)
    return _config_dir() / 'musicas-cache.json'


def _ler_json(caminho):
    try:
        return json.loads(Path(caminho).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _salvar_json(caminho, dados):
    caminho = Path(caminho)
    try:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        temporario = caminho.with_suffix(caminho.suffix + f'.tmp-{os.getpid()}')
        temporario.write_text(json.dumps(dados, ensure_ascii=False, indent=2),
                              encoding='utf-8')
        os.replace(temporario, caminho)
    except OSError as exc:  # histórico/cache são auxiliares; não derrubam o render
        try:
            if temporario.exists():
                temporario.unlink()
        except Exception:
            pass
        warnings.warn(f'músicas: não foi possível salvar {caminho}: {exc}', RuntimeWarning)


def _avisar(mensagem):
    warnings.warn(mensagem, UserWarning, stacklevel=3)
    try:
        print(mensagem, file=sys.stderr)
    except Exception:
        pass


def _duracao_audio(caminho):
    caminho = Path(caminho)
    try:
        ffprobe = media.binary('ffprobe')
    except FileNotFoundError:
        ffprobe = shutil.which('ffprobe')
    if ffprobe:
        try:
            resultado = subprocess.run(
                [ffprobe, '-v', 'error', '-show_entries', 'format=duration',
                 '-show_entries', 'stream=duration', '-of', 'json', str(caminho)],
                capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=20,
            )
            if resultado.returncode == 0 and resultado.stdout.strip():
                dados = json.loads(resultado.stdout)
                candidatos = []
                formato = float((dados.get('format') or {}).get('duration') or 0)
                if formato > 0 and math.isfinite(formato):
                    candidatos.append(formato)
                for stream in dados.get('streams') or []:
                    try:
                        valor = float(stream.get('duration') or 0)
                    except (TypeError, ValueError):
                        valor = 0
                    if valor > 0 and math.isfinite(valor):
                        candidatos.append(valor)
                if candidatos:
                    return max(candidatos)
                return 0.0
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    # fallback para WAV quando ffprobe não está disponível
    if caminho.suffix.lower() == '.wav':
        try:
            with wave.open(str(caminho), 'rb') as w:
                taxa = w.getframerate()
                if taxa > 0:
                    return w.getnframes() / float(taxa)
        except Exception:
            return 0.0
    return 0.0


def listar_faixas(pasta, minimo=DURACAO_MINIMA):
    """Todas as faixas válidas da pasta (recursivo), ignorando ilegíveis/curtas com aviso."""
    pasta = Path(pasta)
    if not pasta.is_dir():
        return []
    encontrados = []
    try:
        for caminho in pasta.rglob('*'):
            if not caminho.is_file():
                continue
            if caminho.suffix.lower() not in EXTENSOES:
                continue
            encontrados.append(caminho)
    except OSError:
        return []
    encontrados.sort(key=lambda p: p.relative_to(pasta).as_posix().casefold())
    validas = []
    for caminho in encontrados:
        duracao = _duracao_audio(caminho)
        rel = caminho.relative_to(pasta).as_posix()
        if not duracao or duracao <= 0:
            _avisar(f'músicas: ignorando arquivo ilegível {rel}')
            continue
        if duracao < float(minimo):
            _avisar(f'músicas: ignorando {rel} com menos de {minimo:g} s '
                    f'({duracao:.1f} s)')
            continue
        validas.append(caminho)
    return validas


# --------------------------------------------------------------------------- histórico


def _historico_vazio():
    return {'historico': [], 'pastas': {}}


def _carregar_historico():
    dados = _ler_json(caminho_historico())
    if isinstance(dados, list):  # formato antigo simples: lista de entradas
        dados = {'historico': dados, 'pastas': {}}
    if not isinstance(dados, dict):
        return _historico_vazio()
    if not isinstance(dados.get('historico'), list):
        dados['historico'] = []
    if not isinstance(dados.get('pastas'), dict):
        dados['pastas'] = {}
    return dados


def _chave_pasta(pasta):
    return os.path.normcase(str(Path(pasta).resolve()))


def _seed_pasta(pasta):
    chave = _chave_pasta(pasta).encode('utf-8')
    return int.from_bytes(hashlib.sha256(chave).digest()[:8], 'big')


def _ordem_estavel(pasta, rels, estado):
    """Ordem embaralhada determinística; preserva a ordem salva entre execuções."""
    existentes = [r for r in (estado.get('ordem') or []) if r in rels]
    vistos = set()
    base = []
    for rel in existentes:
        if rel not in vistos:
            vistos.add(rel)
            base.append(rel)
    novos = sorted((r for r in rels if r not in vistos), key=lambda s: s.casefold())
    if not base:
        base = sorted(rels, key=lambda s: s.casefold())
        random.Random(_seed_pasta(pasta)).shuffle(base)
    elif novos:
        random.Random(_seed_pasta(pasta) ^ len(base)).shuffle(novos)
        base.extend(novos)
    return base


def _registro_para(reel_id, pasta, rel, inicio, caminho, inicio_auto=False):
    return {
        'id': reel_id,
        'reel': reel_id,
        'faixa': rel,
        'inicio': inicio,
        'inicio_auto': bool(inicio_auto),
        'musica': str(Path(pasta).resolve()),
        'pasta': str(Path(pasta).resolve()),
        'caminho': str(Path(caminho).resolve()),
    }


def _caminho_do_registro(registro):
    caminho = registro.get('caminho')
    if caminho:
        return Path(caminho)
    faixa = registro.get('faixa')
    pasta = registro.get('pasta')
    if faixa and pasta:
        return Path(pasta) / faixa
    return None


def _mesmo_caminho(a, b):
    try:
        return os.path.normcase(str(Path(a).resolve())) == \
            os.path.normcase(str(Path(b).resolve()))
    except OSError:
        return str(a) == str(b)


def escolher_faixa(pasta, reel_id, *, padrao=False, inicio='auto', minimo=DURACAO_MINIMA):
    """Escolhe a faixa do reel na pasta, atualizando o histórico e o rodízio.

    - mesma id de reel com a mesma pasta de música mantém a faixa escolhida;
    - ordem embaralhada estável, sem repetir faixa até usar todas;
    - não repete a faixa do reel anterior (inclusive entre execuções).
    """
    pasta = Path(pasta)
    faixas = listar_faixas(pasta, minimo=minimo)
    if not faixas:
        if padrao:
            return None
        raise MusicaError(f'nenhuma música válida em {pasta}')
    rels = {caminho.relative_to(pasta).as_posix(): caminho for caminho in faixas}
    fonte = str(pasta.resolve())
    hist = _carregar_historico()
    entradas = hist['historico']

    anterior = None
    for registro in reversed(entradas):
        if isinstance(registro, dict) and registro.get('id') == reel_id:
            anterior = registro
            break

    pediu_auto = isinstance(inicio, str) and inicio.strip().lower() == 'auto'
    if (anterior is not None and anterior.get('musica') == fonte
            and anterior.get('faixa') in rels):
        rel = anterior['faixa']
        caminho = rels[rel]
        if pediu_auto:
            # Re-render com "auto": o início é recalculado pelo algoritmo atual
            # (não reaproveita um valor numérico antigo gravado no histórico).
            inicio_reg = 'auto'
        else:
            inicio_reg = anterior.get('inicio', inicio)
            if inicio_reg is None or (
                    isinstance(inicio_reg, str)
                    and inicio_reg.strip().lower() == 'auto'):
                inicio_reg = inicio
        # Re-render do mesmo reel mantém a faixa, mas conta como o último renderizado.
        entradas[:] = [r for r in entradas
                       if not (isinstance(r, dict) and r.get('id') == reel_id)]
        entradas.append(_registro_para(reel_id, pasta, rel, inicio_reg, caminho,
                                       inicio_auto=pediu_auto))
        _salvar_json(caminho_historico(), hist)
        return caminho

    chave = _chave_pasta(pasta)
    estado = hist['pastas'].get(chave)
    if not isinstance(estado, dict):
        estado = {}
    ordem = _ordem_estavel(pasta, rels, estado)
    usadas = []
    for rel in estado.get('usadas') or []:
        if rel in rels and rel not in usadas:
            usadas.append(rel)
    if len(usadas) >= len(rels):
        usadas = []

    ultimo = entradas[-1] if entradas else None
    anterior_path = _caminho_do_registro(ultimo) if isinstance(ultimo, dict) else None

    nao_usadas = [rel for rel in ordem if rel in rels and rel not in usadas]
    if not nao_usadas:
        usadas = []
        nao_usadas = [rel for rel in ordem if rel in rels]

    escolhida = None
    if anterior_path is not None:
        for rel in nao_usadas:
            if not _mesmo_caminho(rels[rel], anterior_path):
                escolhida = rel
                break
    if escolhida is None:
        escolhida = nao_usadas[0]
        if len(rels) > 1 and anterior_path is not None and \
                _mesmo_caminho(rels[escolhida], anterior_path):
            # Só ocorre com uma única faixa disponível; avisa para não silenciar o loop.
            _avisar(f'músicas: só há uma faixa válida em {pasta}; repetindo {escolhida}')
    usadas.append(escolhida)
    hist['pastas'][chave] = {'ordem': ordem, 'usadas': usadas}

    caminho = rels[escolhida]
    entradas[:] = [r for r in entradas
                   if not (isinstance(r, dict) and r.get('id') == reel_id)]
    entradas.append(_registro_para(reel_id, pasta, escolhida, inicio, caminho,
                                   inicio_auto=pediu_auto))
    _salvar_json(caminho_historico(), hist)
    return caminho


def registrar_inicio(reel_id, faixa, inicio, *, auto=None):
    """Atualiza o campo ``inicio`` do registro do reel no histórico."""
    caminho_hist = caminho_historico()
    if not caminho_hist.exists():
        return
    hist = _carregar_historico()
    alterado = False
    for registro in reversed(hist['historico']):
        if not isinstance(registro, dict) or registro.get('id') != reel_id:
            continue
        alvo = _caminho_do_registro(registro)
        if alvo is None or _mesmo_caminho(alvo, faixa) or \
                registro.get('faixa') == Path(faixa).name:
            registro['inicio'] = inicio
            if auto is not None:
                registro['inicio_auto'] = bool(auto)
            alterado = True
            break
    if alterado:
        _salvar_json(caminho_hist, hist)


def esquecer_reel(reel_id):
    """Remove o registro de um reel (quando a música deixou de ser uma pasta)."""
    caminho_hist = caminho_historico()
    if not caminho_hist.exists():
        return
    hist = _carregar_historico()
    antes = len(hist['historico'])
    hist['historico'] = [r for r in hist['historico']
                         if not (isinstance(r, dict) and r.get('id') == reel_id)]
    if len(hist['historico']) != antes:
        _salvar_json(caminho_hist, hist)


# --------------------------------------------------------------------------- análise do drop


def _chave_cache(caminho, tamanho, mtime_ns):
    return (f'{Path(caminho).resolve()}|{int(tamanho)}|{int(mtime_ns)}'
            f'|v{VERSAO_DROP}')


def _analisar_faixa(caminho):
    """Decodifica em mono 8 kHz e devolve perfis de energia (baixo 30-150 Hz e total)."""
    try:
        ffmpeg = media.binary('ffmpeg')
    except FileNotFoundError:
        ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise MusicaError('ffmpeg não encontrado para analisar a música')
    comando = [
        ffmpeg, '-nostdin', '-v', 'error', '-i', str(caminho),
        '-vn', '-map', '0:a:0', '-ac', '1', '-ar', str(ANALISE_TAXA),
        '-f', 'f32le', '-',
    ]
    try:
        resultado = subprocess.run(comando, capture_output=True, timeout=90)
    except (OSError, subprocess.SubprocessError) as exc:
        raise MusicaError(f'não foi possível analisar {caminho}: {exc}') from None
    if resultado.returncode != 0 or not resultado.stdout:
        erro = (resultado.stderr or b'').decode('utf-8', 'replace')[-500:]
        raise MusicaError(f'não foi possível analisar {caminho}: {erro}')
    x = np.frombuffer(resultado.stdout, dtype='<f4').astype(np.float32)
    if x.size == 0:
        return None
    try:
        from scipy import signal as _signal
        sos = _signal.butter(4, [30.0 / (ANALISE_TAXA / 2.0),
                                 150.0 / (ANALISE_TAXA / 2.0)],
                             btype='bandpass', output='sos')
        baixo = _signal.sosfilt(sos, x).astype(np.float32)
    except Exception:
        # Fallback simples (sem scipy): média móvel de um filtro IIR de primeira ordem.
        baixo = np.diff(x, prepend=x[:1]).astype(np.float32)
    hop = max(1, int(round(ANALISE_TAXA * ANALISE_HOP)))
    n_blocos = int(math.ceil(len(x) / float(hop)))
    pad = n_blocos * hop - len(x)
    if pad:
        x = np.concatenate([x, np.zeros(pad, dtype=np.float32)])
        baixo = np.concatenate([baixo, np.zeros(pad, dtype=np.float32)])
    blocos_baixo = baixo[:n_blocos * hop].reshape(n_blocos, hop)
    blocos_total = x[:n_blocos * hop].reshape(n_blocos, hop)
    e_baixo = np.mean(blocos_baixo.astype(np.float64) ** 2, axis=1)
    e_total = np.mean(blocos_total.astype(np.float64) ** 2, axis=1)
    piso = 10.0 ** (PISO_DB / 10.0)
    baixo_db = 10.0 * np.log10(np.maximum(e_baixo, piso))
    total_db = 10.0 * np.log10(np.maximum(e_total, piso))
    return {
        'caminho': str(Path(caminho).resolve()),
        'duracao': len(x) / float(ANALISE_TAXA),
        'hop': ANALISE_HOP,
        'baixo': [round(float(v), 2) for v in baixo_db],
        'total': [round(float(v), 2) for v in total_db],
    }


def _perfil_em_cache(caminho, tamanho, mtime_ns):
    cache = _ler_json(caminho_cache())
    if not isinstance(cache, dict):
        cache = {}
    faixas = cache.get('faixas')
    if not isinstance(faixas, dict):
        faixas = {}
    chave = _chave_cache(caminho, tamanho, mtime_ns)
    entrada = faixas.get(chave)
    if isinstance(entrada, dict) and entrada.get('baixo') and \
            entrada.get('duracao', 0) > 0:
        if (entrada.get('caminho') == str(Path(caminho).resolve())
                and int(entrada.get('tamanho', -1)) == int(tamanho)
                and int(entrada.get('mtime', -1)) == int(mtime_ns)):
            return cache, faixas, chave, entrada
    return cache, faixas, chave, None


def _salvar_cache_perfil(cache, faixas, chave, entrada):
    if not isinstance(cache, dict):
        cache = {}
    if not isinstance(faixas, dict):
        faixas = {}
    faixas[chave] = entrada
    if len(faixas) > 200:
        for antiga in list(faixas.keys())[:len(faixas) - 200]:
            faixas.pop(antiga, None)
    cache['versao'] = VERSAO_DROP
    cache['faixas'] = faixas
    _salvar_json(caminho_cache(), cache)


def _inicio_do_perfil(entrada, duracao_reel):
    """Escolhe o início (drop) pela regra do RT7 sobre o perfil de grave (30-150 Hz).

    Em blocos de 0,05 s (dB): ``alto`` é o percentil 80 da faixa inteira; candidato é
    o t mais cedo cuja janela [t, t+duração do reel] tem média >= alto-3 dB, pelo menos
    85% dos blocos >= alto-8 dB, e cuja média dos 1,0 s anteriores fica <= alto-8 dB
    (pausa/build) — ou t = início da faixa. Sem candidato, usa a janela de maior média.
    Depois alinha ao ataque mais próximo (<= 0,3 s) e nunca passa de duração-reel
    antes do fim da faixa.
    """
    baixo_db = np.asarray(entrada.get('baixo') or [], dtype=np.float64)
    total_db = np.asarray(entrada.get('total') or [], dtype=np.float64)
    if baixo_db.size < 2:
        return 0.0
    # Perfis antigos usavam piso -120 dB para silêncio digital: normaliza para o
    # piso bem mais baixo (senão a média em dB "perdoa" silêncio demais).
    baixo_db = np.where(baixo_db <= -110.0, PISO_DB, baixo_db)
    total_db = np.where(total_db <= -110.0, PISO_DB, total_db)
    hop = float(entrada.get('hop') or ANALISE_HOP)
    duracao = float(entrada.get('duracao') or (baixo_db.size * hop))
    duracao_reel = max(0.0, float(duracao_reel or 0.0))
    if duracao <= 0:
        return 0.0

    n = int(baixo_db.size)
    if duracao_reel > duracao + 1e-6:
        # Faixa curta demais para o reel: toca em loop desde o início.
        return 0.0
    if duracao_reel > 0:
        janela = duracao_reel
        max_tempo = max(0.0, duracao - duracao_reel)
    else:
        janela = min(duracao, DURACAO_JANELA_FORTE)
        max_tempo = max(0.0, duracao - janela)
    post_n = max(1, min(int(round(janela / hop)), n))
    max_i = min(int(math.floor(max_tempo / hop + 1e-6)), n - post_n)
    if max_i < 0:
        return 0.0

    # Piso de segurança para faixas com mais de 80% de silêncio digital: o
    # percentil 80 cairia no piso (-240 dB) e qualquer janela silenciosa passaria.
    p80 = float(np.percentile(baixo_db, 80.0))
    if p80 <= PISO_DB + 1.0:
        alto = float(np.max(baixo_db))
    else:
        alto = p80
    limiar_media = alto - 3.0
    limiar_bloco = alto - 8.0
    pref = np.concatenate([[0.0], np.cumsum(baixo_db)])
    acima = (baixo_db >= limiar_bloco).astype(np.int64)
    pref_acima = np.concatenate([[0], np.cumsum(acima)])
    pre_n = max(1, int(round(1.0 / hop)))

    escolhido = None
    for i in range(0, max_i + 1):
        media = (pref[i + post_n] - pref[i]) / float(post_n)
        if media < limiar_media - 1e-9:
            continue
        fracao = (pref_acima[i + post_n] - pref_acima[i]) / float(post_n)
        if fracao < 0.85 - 1e-9:
            continue
        if i > 0:
            pre_ini = max(0, i - pre_n)
            pre_media = (pref[i] - pref[pre_ini]) / float(i - pre_ini)
            if pre_media > limiar_bloco + 1e-9:
                continue
        escolhido = i
        break
    if escolhido is None:
        # Sem candidato: t de maior média sustentada na janela (desempate no mais cedo).
        melhor_media = None
        for i in range(0, max_i + 1):
            media = (pref[i + post_n] - pref[i]) / float(post_n)
            if melhor_media is None or media > melhor_media[0] + 1e-9:
                melhor_media = (media, i)
        escolhido = melhor_media[1] if melhor_media is not None else 0
    tempo = escolhido * hop

    # Alinha ao início de ataque/beat mais próximo dentro de 0,3 s.
    if total_db.size == n and n >= 3:
        perfil = total_db
    else:
        perfil = baixo_db
    ataques = []
    for i in range(1, n):
        antes = float(np.mean(perfil[max(0, i - 3):i]))
        depois = float(np.mean(perfil[i:min(n, i + 3)]))
        forca = depois - antes
        if forca >= 3.0:
            ataques.append((i * hop, forca))
    if ataques:
        # picos locais: mantém o maior numa vizinhança de 0,15 s
        picos = []
        for tempo_a, forca in ataques:
            if picos and abs(tempo_a - picos[-1][0]) <= 0.15 + 1e-9:
                if forca > picos[-1][1]:
                    picos[-1] = (tempo_a, forca)
            else:
                picos.append((tempo_a, forca))
        candidatos = [t for t, _ in picos if abs(t - tempo) <= 0.3 + 1e-9]
        if candidatos:
            alinhado = min(candidatos, key=lambda t: (abs(t - tempo), t))
            if alinhado <= max_tempo + 1e-6:
                tempo = alinhado

    tempo = max(0.0, min(float(tempo), float(max_tempo)))
    return round(tempo, 3)


def inicio_automatico(caminho, duracao_reel=0.0):
    """Início (s) do drop pela regra do RT7 (energia grave em blocos de 0,05 s).

    Determinístico; cache em ``config/musicas-cache.json`` por caminho+tamanho+mtime
    e versão do algoritmo.
    """
    caminho = Path(caminho)
    try:
        st = caminho.stat()
    except OSError:
        return 0.0
    cache, faixas, chave, entrada = _perfil_em_cache(caminho, st.st_size,
                                                      st.st_mtime_ns)
    if entrada is None:
        try:
            perfil = _analisar_faixa(caminho)
        except MusicaError as exc:
            _avisar(f'músicas: {exc}')
            return 0.0
        if not perfil:
            return 0.0
        entrada = dict(perfil)
        entrada['tamanho'] = int(st.st_size)
        entrada['mtime'] = int(st.st_mtime_ns)
        _salvar_cache_perfil(cache, faixas, chave, entrada)
    return _inicio_do_perfil(entrada, duracao_reel)


def escolher_musica(pasta, reel_id, *, duracao=None, musica_inicio='auto', padrao=False,
                    minimo=DURACAO_MINIMA):
    """Seleciona a faixa (rodízio) e resolve o ``inicio`` (número ou ``auto``)."""
    auto = musica_inicio is None or (
        isinstance(musica_inicio, str) and musica_inicio.strip().lower() == 'auto')
    inicio_pedido = 'auto' if auto else float(musica_inicio)
    faixa = escolher_faixa(pasta, reel_id, padrao=padrao, inicio=inicio_pedido,
                           minimo=minimo)
    if faixa is None:
        return None
    if auto:
        if duracao is not None and float(duracao) > 0:
            inicio = inicio_automatico(faixa, float(duracao))
        else:
            inicio = 'auto'
    else:
        inicio = float(inicio_pedido)
    if not isinstance(inicio, str):
        registrar_inicio(reel_id, faixa, inicio, auto=bool(auto))
    elif caminho_historico().exists():
        registrar_inicio(reel_id, faixa, inicio, auto=bool(auto))
    return Escolha(faixa=faixa, inicio=inicio if not isinstance(inicio, str) else 0.0,
                   de_pasta=True)


# aliases usados por integrações/testes
selecionar_faixa = escolher_faixa
inicio_drop = inicio_automatico
