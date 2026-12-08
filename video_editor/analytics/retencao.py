"""Curva de retenção do YouTube cruzada com o que estava na tela do vídeo final.

A Analytics API entrega a retenção em ``elapsedVideoTimeRatio`` (0 a 1). A duração
vem da Data API, então a razão vira segundos. Sobre essa curva em segundos o módulo
acha as quedas anormais (mais negativas que o normal do próprio vídeo, em janelas de
5 s e depois dos primeiros 30 s) e os platôs que seguram ou sobem a audiência.

O cruzamento com a produção é opcional: lê ``<nome>-producao.json`` (o estado que
``video_editor.producao`` grava em ``Videos/Editados/<versão>/``), o ``.srt`` e o
``-capitulos.txt`` ao lado do final. Imagens/cards vêm do próprio estado; zoom e
emendas vêm do export do job (somente leitura), quando o snapshot/cache existir.
Nada aqui usa rede além do cliente que o chamador já autenticou, e nenhum token é
lido ou impresso.
"""
import json
import math
import re
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

from video_editor.core.atomic_io import safe_atomic_write, safe_atomic_write_json

from .collector import parse_iso_duration
from .errors import AnalyticsError, redact_secrets
from .oauth import default_analytics_dir

JANELA_S = 5.0
INICIO_IGNORADO_S = 30.0
SIGMAS_QUEDA = 2.0
QUEDA_MINIMA_PP = 0.5
PLATO_MINIMO_S = 10.0
TOLERANCIA_EMENDA_S = 2.5
TOLERANCIA_FALA_S = 3.0
MAX_QUEDAS_RELATORIO = 20
MAX_PLATOS_RELATORIO = 8
VIDEO_ID_RE = re.compile(r'^[A-Za-z0-9_-]{5,64}$')
_CAPITULO_RE = re.compile(r'^\s*(\d{1,2}(?::\d{1,2}){1,2})\s*[-–—:]?\s*(.+?)\s*$')
_SRT_TIME_RE = re.compile(r'(\d{1,3}):(\d{2}):(\d{2})[,.](\d{1,3})')
_SRT_TIME_CURTA_RE = re.compile(r'^(\d{1,3}):(\d{2})[,.](\d{1,3})$')
_TAG_RE = re.compile(r'<[^>]+>|\{[^}]*\}')


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value):
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return 0


def _agora(now_fn=None):
    now = (now_fn or (lambda: datetime.now(timezone.utc)))()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now


def _fmt_tempo(segundos):
    segundos = max(0, int(round(float(segundos or 0))))
    horas, resto = divmod(segundos, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f'{horas}:{minutos:02d}:{seg:02d}'
    return f'{minutos}:{seg:02d}'


def _fmt_pp(valor):
    return f'{float(valor):.1f}'.replace('.', ',')


def default_retencao_dir(analytics_dir=None):
    """Pasta das curvas: ``<analytics>/retencao`` (padrão ``~/.video_editor/analytics``)."""
    base = Path(analytics_dir) if analytics_dir is not None else default_analytics_dir()
    return base / 'retencao'


def _validar_video_id(video_id):
    vid = str(video_id or '').strip()
    if not VIDEO_ID_RE.match(vid):
        raise AnalyticsError(
            f'ID de vídeo inválido para a retenção: "{vid}". '
            'Use o ID de 11 caracteres que aparece na URL do YouTube.'
        )
    return vid


def _periodo(dias, now):
    dias = int(dias)
    if dias < 1:
        raise AnalyticsError('O parâmetro --dias deve ser um inteiro maior ou igual a 1.')
    return {
        'dias': dias,
        'start_date': (now.date() - timedelta(days=dias)).isoformat(),
        'end_date': now.date().isoformat(),
    }


def _registrar_erro(out_dir, video_id, periodo, coletado_em, mensagem, duracao_s=0, titulo=''):
    """Grava o erro no mesmo JSON da curva para não perder o que a API recusou."""
    payload = {
        'versao': 1,
        'video_id': video_id,
        'titulo': titulo,
        'duracao_s': int(duracao_s or 0),
        'coletado_em': coletado_em,
        'periodo': periodo,
        'curva': [],
        'erro': str(mensagem),
    }
    destino = Path(out_dir) / f'{video_id}.json'
    safe_atomic_write_json(destino, payload, description='erro da curva de retenção')
    return payload


def _normalizar_curva(rows, duracao_s):
    """Converte as linhas da API em pontos com razão, segundos, retenção e relativa."""
    pontos = []
    vistos = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        ratio = _to_float(row.get('elapsedVideoTimeRatio'))
        if ratio is None or not math.isfinite(ratio):
            continue
        ratio = max(0.0, min(1.0, ratio))
        if ratio in vistos:
            continue
        retencao = _to_float(row.get('audienceWatchRatio'))
        if retencao is None or not math.isfinite(retencao):
            continue
        vistos.add(ratio)
        relativa = _to_float(row.get('relativeRetentionPerformance'))
        ponto = {
            'ratio': round(ratio, 6),
            'segundos': round(ratio * float(duracao_s), 3),
            'retencao': round(retencao, 6),
        }
        if relativa is not None and math.isfinite(relativa):
            ponto['relativa'] = round(relativa, 6)
        else:
            ponto['relativa'] = None
        pontos.append(ponto)
    pontos.sort(key=lambda item: item['ratio'])
    return pontos


def coletar_retencao(client, video_id, dias=365, out_dir=None, now_fn=None):
    """Coleta a curva de um vídeo e grava ``<video_id>.json``; erro fica registrado.

    Devolve o payload salvo. Um erro da API (métrica/dimensão recusada, cota, rede)
    não interrompe o lote: fica em ``payload['erro']`` para o CLI avisar e seguir.
    """
    video_id = _validar_video_id(video_id)
    now = _agora(now_fn)
    periodo = _periodo(dias, now)
    coletado_em = now.isoformat()
    destino_dir = Path(out_dir) if out_dir is not None else default_retencao_dir()

    titulo = ''
    duracao_s = 0
    try:
        videos = client.get_videos([video_id]) or []
        item = videos[0] if videos else {}
        snippet = item.get('snippet') or {}
        titulo = str(snippet.get('title') or '')
        duracao_s = parse_iso_duration((item.get('contentDetails') or {}).get('duration'))
    except AnalyticsError as exc:
        return _registrar_erro(
            destino_dir, video_id, periodo, coletado_em,
            f'Não foi possível ler a duração do vídeo na Data API: {exc}',
        )

    if duracao_s <= 0:
        return _registrar_erro(
            destino_dir, video_id, periodo, coletado_em,
            'A Data API não informou uma duração válida para o vídeo; '
            'sem ela não dá para converter a razão de tempo em segundos.',
            titulo=titulo,
        )

    try:
        rows = client.get_video_retention(
            video_id, periodo['start_date'], periodo['end_date']
        )
    except AnalyticsError as exc:
        mensagem = redact_secrets(exc)
        return _registrar_erro(
            destino_dir, video_id, periodo, coletado_em,
            'A consulta de retenção foi recusada pela Analytics API '
            '(confira a dimensão elapsedVideoTimeRatio e as métricas '
            f'audienceWatchRatio/relativeRetentionPerformance): {mensagem}',
            duracao_s=duracao_s, titulo=titulo,
        )

    curva = _normalizar_curva(rows, duracao_s)
    payload = {
        'versao': 1,
        'video_id': video_id,
        'titulo': titulo,
        'duracao_s': int(duracao_s),
        'coletado_em': coletado_em,
        'periodo': periodo,
        'curva': curva,
        'erro': None,
    }
    destino = destino_dir / f'{video_id}.json'
    safe_atomic_write_json(destino, payload, description='curva de retenção do YouTube')
    return payload


# ---- matemática da curva ---------------------------------------------------

def _interpolar_em_ratio(curva, ratio):
    """Retenção interpolada na razão pedida; bordas usam o ponto mais próximo."""
    if not curva:
        return 0.0
    ratio = max(0.0, min(1.0, float(ratio)))
    if ratio <= curva[0]['ratio']:
        return float(curva[0]['retencao'])
    if ratio >= curva[-1]['ratio']:
        return float(curva[-1]['retencao'])
    for anterior, seguinte in zip(curva, curva[1:]):
        if anterior['ratio'] <= ratio <= seguinte['ratio']:
            largura = seguinte['ratio'] - anterior['ratio']
            if largura <= 1e-12:
                return float(seguinte['retencao'])
            peso = (ratio - anterior['ratio']) / largura
            return float(anterior['retencao']) + peso * (
                float(seguinte['retencao']) - float(anterior['retencao'])
            )
    return float(curva[-1]['retencao'])


def _interpolar_em_segundos(curva, segundos, duracao_s):
    if duracao_s <= 0:
        return 0.0
    return _interpolar_em_ratio(curva, float(segundos) / float(duracao_s))


def _janelas(curva, duracao_s, janela_s=JANELA_S, inicio_s=INICIO_IGNORADO_S):
    """Janelas regulares de ``janela_s`` com a variação de retenção em pontos percentuais."""
    if not curva or duracao_s <= 0:
        return []
    fim = min(float(duracao_s), float(curva[-1]['segundos']))
    if fim <= inicio_s + janela_s:
        return []
    janelas = []
    total = int(fim // janela_s)
    for indice in range(1, total + 1):
        inicio = (indice - 1) * janela_s
        termino = indice * janela_s
        if termino <= inicio_s:
            continue
        ret_inicio = _interpolar_em_segundos(curva, inicio, duracao_s)
        ret_fim = _interpolar_em_segundos(curva, termino, duracao_s)
        delta = (ret_fim - ret_inicio) * 100.0
        janelas.append({
            'inicio': round(inicio, 3),
            'fim': round(termino, 3),
            'retencao_inicio_pct': round(ret_inicio * 100.0, 3),
            'retencao_fim_pct': round(ret_fim * 100.0, 3),
            'delta_pp': round(delta, 4),
            'taxa_pp_s': round(delta / janela_s, 6),
        })
    return janelas


def detectar_quedas(curva, duracao_s, janela_s=JANELA_S,
                    inicio_ignorado_s=INICIO_IGNORADO_S, sigmas=SIGMAS_QUEDA):
    """Quedas mais negativas que o normal do vídeo, agrupadas em trechos contínuos.

    O limite é ``mediana - sigmas * desvio`` das variações de 5 s. Se a curva toda
    cai de forma parecida não existe queda "localizada" e o resultado é vazio.
    """
    janelas = _janelas(curva, duracao_s, janela_s, inicio_ignorado_s)
    if len(janelas) < 4:
        return []
    deltas = [item['delta_pp'] for item in janelas]
    mediana = float(statistics.median(deltas))
    desvio = float(statistics.pstdev(deltas)) if len(deltas) > 1 else 0.0
    limite = mediana - float(sigmas) * desvio
    if limite > -QUEDA_MINIMA_PP:
        return []

    candidatas = [item for item in janelas if item['delta_pp'] <= limite and item['delta_pp'] < 0]
    grupos = []
    for janela in candidatas:
        if grupos and janela['inicio'] <= grupos[-1][-1]['fim'] + 1e-6:
            grupos[-1].append(janela)
        else:
            grupos.append([janela])

    quedas = []
    for grupo in grupos:
        primeiro, ultimo = grupo[0], grupo[-1]
        inicio = float(primeiro['inicio'])
        fim = float(ultimo['fim'])
        ret_inicio = float(primeiro['retencao_inicio_pct'])
        ret_fim = float(ultimo['retencao_fim_pct'])
        queda_pp = max(0.0, ret_inicio - ret_fim)
        if queda_pp < QUEDA_MINIMA_PP:
            continue
        quedas.append({
            'inicio': round(inicio, 3),
            'fim': round(fim, 3),
            't': round((inicio + fim) / 2.0, 3),
            'duracao_s': round(fim - inicio, 3),
            'queda_pp': round(queda_pp, 3),
            'taxa_pp_s': round(queda_pp / (fim - inicio), 6) if fim > inicio else 0.0,
            'retencao_inicio_pct': round(ret_inicio, 3),
            'retencao_fim_pct': round(ret_fim, 3),
        })
    quedas.sort(key=lambda item: item['inicio'])
    return quedas


def detectar_platos(curva, duracao_s, janela_s=JANELA_S,
                    inicio_ignorado_s=INICIO_IGNORADO_S, minimo_s=PLATO_MINIMO_S):
    """Trechos de 10 s ou mais em que a retenção segura (ou sobe), como replay."""
    janelas = _janelas(curva, duracao_s, janela_s, inicio_ignorado_s)
    if not janelas:
        return []
    # Pequena tolerância para o ruído de arredondamento da própria API.
    bons = [item for item in janelas if item['delta_pp'] >= -0.1]
    grupos = []
    for janela in bons:
        if grupos and janela['inicio'] <= grupos[-1][-1]['fim'] + 1e-6:
            grupos[-1].append(janela)
        else:
            grupos.append([janela])

    platos = []
    for grupo in grupos:
        primeiro, ultimo = grupo[0], grupo[-1]
        inicio = float(primeiro['inicio'])
        fim = float(ultimo['fim'])
        if fim - inicio < minimo_s:
            continue
        variacao = 0.0
        for janela in grupo:
            variacao += float(janela['delta_pp'])
        retencoes = [
            float(janela['retencao_inicio_pct']) for janela in grupo
        ] + [float(grupo[-1]['retencao_fim_pct'])]
        platos.append({
            'inicio': round(inicio, 3),
            'fim': round(fim, 3),
            't': round((inicio + fim) / 2.0, 3),
            'duracao_s': round(fim - inicio, 3),
            'variacao_pp': round(variacao, 3),
            'retencao_media_pct': round(sum(retencoes) / len(retencoes), 3),
            'tipo': 'sobe' if variacao >= 0.5 else 'segura',
        })
    platos.sort(key=lambda item: (-item['duracao_s'], -item['variacao_pp'], item['inicio']))
    return platos


def resumo_curva(curva, duracao_s, passo_pct=10):
    """Retenção a cada ``passo_pct`` % do vídeo, em segundos."""
    resumo = []
    passo = max(1, int(passo_pct))
    for pct in range(0, 101, passo):
        retencao = _interpolar_em_ratio(curva, pct / 100.0)
        resumo.append({
            'pct': pct,
            'segundos': round(float(duracao_s) * pct / 100.0, 2),
            'retencao_pct': round(retencao * 100.0, 2),
        })
    return resumo


# ---- produção: capítulos, SRT, imagens, zoom e emendas ---------------------

def encontrar_producao(nome, editados=None):
    """Acha ``<nome>-producao.json`` em ``Videos/Editados`` (a mais recente)."""
    raiz = Path(editados).expanduser() if editados else Path.home() / 'Videos' / 'Editados'
    if not raiz.is_dir():
        return None
    try:
        candidatos = list(raiz.rglob(f'{nome}-producao.json'))
    except OSError:
        return None
    if not candidatos:
        return None
    try:
        return max(candidatos, key=lambda item: item.stat().st_mtime)
    except OSError:
        return candidatos[0]


def _ler_json(caminho):
    try:
        valor = json.loads(Path(caminho).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    return valor if isinstance(valor, dict) else {}


def _segundos_capitulo(texto):
    partes = str(texto or '').strip().split(':')
    if not 2 <= len(partes) <= 3:
        return None
    try:
        numeros = [int(parte) for parte in partes]
    except ValueError:
        return None
    if len(numeros) == 2:
        return numeros[0] * 60 + numeros[1]
    return numeros[0] * 3600 + numeros[1] * 60 + numeros[2]


def _parse_capitulos(caminho):
    try:
        texto = Path(caminho).read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return []
    capitulos = []
    vistos = set()
    for linha in texto.splitlines():
        match = _CAPITULO_RE.match(linha)
        if not match:
            continue
        segundos = _segundos_capitulo(match.group(1))
        if segundos is None or segundos in vistos:
            continue
        vistos.add(segundos)
        capitulos.append({'t': segundos, 'titulo': match.group(2).strip()})
    capitulos.sort(key=lambda item: item['t'])
    return capitulos


def _srt_segundos(texto):
    match = _SRT_TIME_RE.search(texto or '')
    if match:
        hora, minuto, segundo, milesimo = match.groups()
        return (int(hora) * 3600 + int(minuto) * 60 + int(segundo)
                + int(milesimo.ljust(3, '0')) / 1000.0)
    match = _SRT_TIME_CURTA_RE.search(str(texto or '').strip())
    if match:
        minuto, segundo, milesimo = match.groups()
        return (int(minuto) * 60 + int(segundo)
                + int(milesimo.ljust(3, '0')) / 1000.0)
    return None


def _limpar_legenda(texto):
    return _TAG_RE.sub('', str(texto or '')).replace('\n', ' ').strip()


def _parse_srt(caminho):
    try:
        texto = Path(caminho).read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return []
    texto = texto.replace('\r\n', '\n').replace('\r', '\n')
    falas = []
    for bloco in re.split(r'\n\s*\n', texto):
        linhas = [linha for linha in bloco.splitlines() if linha.strip()]
        indice = next((i for i, linha in enumerate(linhas) if '-->' in linha), None)
        if indice is None:
            continue
        esquerda, _, direita = linhas[indice].partition('-->')
        inicio = _srt_segundos(esquerda)
        fim = _srt_segundos(direita)
        if inicio is None or fim is None or fim <= inicio:
            continue
        corpo = _limpar_legenda(' '.join(linhas[indice + 1:]))
        if not corpo:
            continue
        falas.append({
            'inicio': round(inicio, 3),
            'fim': round(fim, 3),
            'texto': corpo,
        })
    falas.sort(key=lambda item: item['inicio'])
    return falas


def _normalizar_imagens(itens):
    imagens = []
    for item in itens or []:
        if not isinstance(item, dict):
            continue
        inicio = _to_float(item.get('inicio', item.get('start')))
        fim = _to_float(item.get('fim', item.get('end')))
        if inicio is None or fim is None or fim <= inicio:
            continue
        genero = str(item.get('kind') or item.get('tipo') or 'overlay')
        if genero in ('banner', 'card', 'cartao', 'cartão'):
            tipo = 'card'
        elif genero in ('overlay', 'cover', 'imagem', 'image'):
            tipo = 'imagem'
        else:
            tipo = genero
        termo = str(item.get('termo') or item.get('first') or '').strip()
        arquivo = str(item.get('arquivo') or item.get('image') or '')
        if not termo and arquivo:
            termo = Path(arquivo).stem
        imagens.append({
            'tipo': tipo,
            'inicio': round(float(inicio), 3),
            'fim': round(float(fim), 3),
            'termo': termo,
            'arquivo': arquivo,
        })
    imagens.sort(key=lambda item: (item['inicio'], item['fim']))
    return imagens


def _imagens_do_plano(caminho):
    plano = _ler_json(caminho)
    itens = []
    for chave, tipo in (('overlays', 'overlay'), ('banners', 'banner'), ('cards', 'cover')):
        for item in plano.get(chave) or []:
            if isinstance(item, dict):
                item = dict(item)
                item.setdefault('kind', tipo)
                itens.append(item)
    return _normalizar_imagens(itens)


def _job_dir_do_estado(estado, export):
    if export:
        caminho = Path(export)
        if len(caminho.parents) >= 3:
            candidato = caminho.parents[2]
            if (candidato / 'job.json').is_file():
                return candidato
    job_id = estado.get('job')
    if not job_id:
        return None
    etapas = estado.get('etapas') or {}
    assinatura = ((etapas.get('processar') or {}).get('assinatura') or {})
    base = assinatura.get('jobs')
    if not base:
        return None
    candidato = Path(base) / str(job_id)
    return candidato if (candidato / 'job.json').is_file() else None


def _timeline_do_job(job_dir):
    from video_editor.timeline import build_timeline

    meta = _ler_json(Path(job_dir) / 'job.json')
    edit = _ler_json(Path(job_dir) / 'edit.json')
    media = meta.get('media') or {}
    duracao = _to_float(media.get('duration'))
    if not duracao or duracao <= 0:
        return None
    try:
        return build_timeline(duracao, edit.get('cuts') or [], media.get('fps'))
    except (ValueError, TypeError):
        return None


def _zooms_do_export(snapshot, export, job_dir, timeline, offset):
    """Intervalos com punch-in no tempo final, a partir do cache de cenas do export.

    Devolve ``None`` quando não há informação confiável (sem cache/config), para o
    relatório dizer "sem dados" em vez de inventar "sem zoom".
    """
    if not snapshot:
        return None
    config = (snapshot.get('config') or {}).get('punch_in')
    if not isinstance(config, dict) or not config.get('enabled'):
        return []
    amostras = None
    caminhos = []
    if export:
        caminhos.append(Path(export).parent / 'visual' / 'scenes.json')
    if job_dir:
        caminhos.append(Path(job_dir) / 'visual' / 'scenes.json')
    for caminho in caminhos:
        dados = _ler_json(caminho)
        if dados.get('state') == 'ok' and isinstance(dados.get('samples'), list):
            amostras = dados['samples']
            break
    if amostras is None:
        return None
    transcript = snapshot.get('transcript')
    if not transcript and job_dir:
        transcript = _ler_json(Path(job_dir) / 'transcript.json')
    if not transcript:
        return None
    try:
        from video_editor.analysis import framing

        cenas = framing.classify(amostras, timeline['keeps'])
        escalas = framing.plan(timeline, transcript, config, cenas)
    except Exception:  # noqa: BLE001 - classificação é só um extra do relatório
        return None
    zooms = []
    for keep, escala in zip(timeline['keeps'], escalas):
        if float(escala) <= 1.0:
            continue
        zooms.append({
            'inicio': round(float(keep['output_start']) + offset, 3),
            'fim': round(float(keep['output_end']) + offset, 3),
            'escala': round(float(escala), 4),
        })
    return zooms


def _contexto_tecnico(producao):
    """Emendas e zooms do job do final; tudo somente leitura, sem ffprobe."""
    estado = producao.get('_estado') or {}
    etapas = estado.get('etapas') or {}
    export = ((etapas.get('exportar') or {}).get('artefatos') or {}).get('export')
    snapshot = None
    if export:
        snapshot = _ler_json(Path(export).with_name('snapshot.json')) or None
    timeline = (snapshot or {}).get('timeline')
    job_dir = _job_dir_do_estado(estado, export)
    if not timeline and job_dir:
        timeline = _timeline_do_job(job_dir)
    if not timeline:
        return {'emendas': None, 'zooms': None}

    offset = _to_float(((etapas.get('imagens') or {}).get('resultado') or {}).get('offset_s'))
    duracao_final = _to_float(((etapas.get('acabar') or {}).get('resultado') or {}).get('duracao_s'))
    if offset is None and duracao_final is not None:
        offset = max(0.0, duracao_final - float(timeline.get('duration') or 0.0))
    if offset is None:
        offset = 0.0

    from video_editor.timeline import source_to_output

    emendas = []
    for inicio, fim in timeline.get('cuts') or []:
        try:
            momento = source_to_output(timeline, inicio) + offset
        except (TypeError, ValueError):
            continue
        emendas.append({
            't': round(float(momento), 3),
            'removido_s': round(float(fim) - float(inicio), 3),
            'fonte': [round(float(inicio), 3), round(float(fim), 3)],
        })
    emendas.sort(key=lambda item: item['t'])
    zooms = _zooms_do_export(snapshot, export, job_dir, timeline, offset)
    return {'emendas': emendas, 'zooms': zooms}


def carregar_producao(caminho):
    """Lê o ``<nome>-producao.json`` e os arquivos ao lado do vídeo final."""
    source = Path(caminho).expanduser()
    estado = _ler_json(source)
    if not estado:
        raise AnalyticsError(f'Não foi possível ler a produção em {source}.')
    nome = str(estado.get('nome') or '').strip()
    if not nome:
        nome = source.name.removesuffix('-producao.json')
    base = source.parent
    etapas = estado.get('etapas') or {}
    acabar = etapas.get('acabar') or {}
    artefatos = acabar.get('artefatos') or {}
    resultado = acabar.get('resultado') or {}

    final = artefatos.get('final') or str(base / f'{nome}-final.mp4')
    srt = artefatos.get('srt') or str(base / f'{nome}.srt')
    capitulos = artefatos.get('capitulos') or str(base / f'{nome}-capitulos.txt')
    if not Path(srt).is_file():
        alternativo = base / f'{nome}.srt'
        srt = str(alternativo) if alternativo.is_file() else srt
    if not Path(capitulos).is_file():
        alternativo = base / f'{nome}-capitulos.txt'
        capitulos = str(alternativo) if alternativo.is_file() else capitulos

    imagens = ((etapas.get('imagens') or {}).get('resultado') or {}).get('imagens')
    if isinstance(imagens, list):
        imagens = _normalizar_imagens(imagens)
    else:
        plano = ((etapas.get('imagens') or {}).get('artefatos') or {}).get('plano')
        imagens = _imagens_do_plano(plano) if plano else []

    return {
        'nome': nome,
        'caminho': str(source),
        'final': final,
        'srt': srt,
        'capitulos_arquivo': capitulos,
        'duracao_s': _to_int(resultado.get('duracao_s')),
        'imagens': imagens,
        'capitulos': _parse_capitulos(capitulos),
        'falas': _parse_srt(srt),
        '_estado': estado,
        '_tecnico': None,
    }


def _capitulo_no_tempo(capitulos, t):
    anterior = None
    for capitulo in capitulos:
        if capitulo['t'] <= t:
            anterior = capitulo
        else:
            break
    return anterior


def _fala_no_tempo(falas, t, tolerancia=TOLERANCIA_FALA_S):
    for fala in falas:
        if fala['inicio'] <= t <= fala['fim']:
            return fala
    anteriores = [fala for fala in falas if fala['fim'] < t]
    if anteriores and t - anteriores[-1]['fim'] <= tolerancia:
        return anteriores[-1]
    return None


def _imagens_no_tempo(imagens, t):
    ativas = [item for item in imagens if item['inicio'] <= t < item['fim']]
    anteriores = [item for item in imagens if item['fim'] <= t]
    ultima = max(anteriores, key=lambda item: item['fim']) if anteriores else None
    return ativas, ultima


def _emenda_no_tempo(emendas, t, tolerancia=TOLERANCIA_EMENDA_S):
    if not emendas:
        return None
    melhor = min(emendas, key=lambda item: abs(item['t'] - t))
    return melhor if abs(melhor['t'] - t) <= tolerancia else None


def _zoom_no_tempo(zooms, t):
    for zoom in zooms:
        if zoom['inicio'] <= t < zoom['fim']:
            return zoom
    return None


def contexto_no_tempo(producao, t):
    """O que estava no final em ``t``: capítulo, imagem, zoom, emenda e fala."""
    contexto = {
        'capitulo': None,
        'imagem_na_tela': None,
        'imagens': [],
        'ultima_imagem_fim': None,
        'desde_ultima_imagem_s': None,
        'zoom': None,
        'zoom_escala': None,
        'emenda': None,
        'fala': None,
        'fala_inicio_s': None,
        'fala_fim_s': None,
    }
    if not producao:
        return contexto
    t = float(t or 0.0)
    capitulo = _capitulo_no_tempo(producao.get('capitulos') or [], t)
    if capitulo:
        contexto['capitulo'] = dict(capitulo)

    ativas, ultima = _imagens_no_tempo(producao.get('imagens') or [], t)
    contexto['imagem_na_tela'] = bool(ativas)
    contexto['imagens'] = [dict(item) for item in ativas]
    if ultima:
        contexto['ultima_imagem_fim'] = ultima['fim']
        contexto['desde_ultima_imagem_s'] = round(max(0.0, t - ultima['fim']), 3)

    fala = _fala_no_tempo(producao.get('falas') or [], t)
    if fala:
        contexto['fala'] = fala['texto']
        contexto['fala_inicio_s'] = fala['inicio']
        contexto['fala_fim_s'] = fala['fim']

    tecnico = producao.get('_tecnico')
    if tecnico is None:
        tecnico = _contexto_tecnico(producao)
        producao['_tecnico'] = tecnico
    if tecnico.get('emendas') is not None:
        contexto['emenda'] = _emenda_no_tempo(tecnico['emendas'], t)
    if tecnico.get('zooms') is not None:
        zoom = _zoom_no_tempo(tecnico['zooms'], t)
        contexto['zoom'] = zoom is not None
        contexto['zoom_escala'] = zoom['escala'] if zoom else None
    return contexto


# ---- análise e relatório ---------------------------------------------------

def analisar_retencao(payload, producao=None, nome=None, avisos=None):
    """Junta a curva, as quedas/platôs e o contexto de produção de um vídeo."""
    if not isinstance(payload, dict):
        raise AnalyticsError('Coleta de retenção inválida: esperado um objeto JSON.')
    if payload.get('erro'):
        raise AnalyticsError(str(payload['erro']))
    curva = payload.get('curva') or []
    duracao_s = _to_int(payload.get('duracao_s'))
    if duracao_s <= 0 and curva:
        duracao_s = _to_int(curva[-1].get('segundos'))

    quedas = detectar_quedas(curva, duracao_s)
    platos = detectar_platos(curva, duracao_s)

    for queda in quedas:
        contexto = contexto_no_tempo(producao, queda['t'])
        queda.update(contexto)

    queda_total = 0.0
    if len(curva) >= 2:
        queda_total = max(
            0.0,
            (float(curva[0]['retencao']) - float(curva[-1]['retencao'])) * 100.0,
        )

    return {
        'nome': str(nome or payload.get('video_id') or ''),
        'video_id': str(payload.get('video_id') or ''),
        'titulo': str(payload.get('titulo') or ''),
        'duracao_s': int(duracao_s),
        'coletado_em': str(payload.get('coletado_em') or ''),
        'periodo': payload.get('periodo') or {},
        'curva_resumo': resumo_curva(curva, duracao_s),
        'total_pontos': len(curva),
        'queda_total_pp': round(queda_total, 3),
        'quedas': quedas,
        'platos': platos,
        'producao': producao.get('caminho') if producao else None,
        'avisos': list(avisos or []),
    }


def analisar_padroes(analises):
    """Frases só quando há 3+ vídeos e números que sustentam cada uma."""
    analises = [item for item in analises or [] if isinstance(item, dict)]
    if len(analises) < 3:
        return []
    quedas = [queda for analise in analises for queda in analise.get('quedas') or []]
    if not quedas:
        return []

    padroes = []
    com_imagem_anterior = [
        queda for queda in quedas
        if queda.get('desde_ultima_imagem_s') is not None
    ]
    if com_imagem_anterior:
        media = sum(
            float(queda['desde_ultima_imagem_s']) for queda in com_imagem_anterior
        ) / len(com_imagem_anterior)
        padroes.append(
            f'Quedas ocorrem em média {media:.0f} s depois da última imagem'
            f' (n={len(com_imagem_anterior)} quedas em {len(analises)} vídeos).'
        )

    com_contexto = [queda for queda in quedas if queda.get('imagem_na_tela') is not None]
    if len(com_contexto) >= 3:
        sem_imagem = sum(1 for queda in com_contexto if not queda['imagem_na_tela'])
        pct = sem_imagem / len(com_contexto) * 100.0
        padroes.append(
            f'Em {pct:.0f}% das {len(com_contexto)} quedas não havia imagem nem card '
            'na tela naquele momento.'
        )

    if len(quedas) >= 3:
        media_queda = sum(float(queda['queda_pp']) for queda in quedas) / len(quedas)
        padroes.append(
            f'A queda média é de {_fmt_pp(media_queda)} pontos percentuais '
            f'em janelas de {JANELA_S:.0f} s (n={len(quedas)}).'
        )

    platos = [plato for analise in analises for plato in analise.get('platos') or []]
    if platos:
        maior = max(platos, key=lambda item: item['duracao_s'])
        padroes.append(
            f'Foram encontrados {len(platos)} platôs bons; o maior dura '
            f'{_fmt_tempo(maior["duracao_s"])} e segura '
            f'{_fmt_pp(maior["retencao_media_pct"])}% da audiência.'
        )

    return padroes


def _resumo_imagens(queda):
    if queda.get('imagem_na_tela') is None:
        return 'sem dados'
    ativas = queda.get('imagens') or []
    if not ativas:
        return 'não'
    partes = []
    for item in ativas[:2]:
        rotulo = 'card' if item.get('tipo') == 'card' else 'imagem'
        termo = item.get('termo') or Path(str(item.get('arquivo') or '')).stem
        partes.append(f'{rotulo} {termo}'.strip())
    return ', '.join(partes)


def _resumo_desde_imagem(queda):
    valor = queda.get('desde_ultima_imagem_s')
    if valor is None:
        return '-' if queda.get('imagem_na_tela') is not None else 'sem dados'
    return _fmt_tempo(valor)


def _celula(texto, limite=80):
    texto = str(texto or '').replace('|', '\\|').replace('\n', ' ').strip()
    if len(texto) > limite:
        texto = texto[:limite - 1].rstrip() + '…'
    return texto


def render_markdown(analise, padroes=None):
    """Relatório pt-BR de um vídeo, com a curva, as quedas/platôs e o contexto."""
    titulo = analise.get('titulo') or '(sem título)'
    periodo = analise.get('periodo') or {}
    linhas = [
        f"# Retenção — {analise.get('nome') or analise.get('video_id')}",
        '',
        f"- **Vídeo:** {titulo} (`{analise.get('video_id')}`)",
        f"- **Duração:** {_fmt_tempo(analise.get('duracao_s'))}",
        f"- **Curva coletada em:** {analise.get('coletado_em') or '?'}",
        f"- **Período:** {periodo.get('start_date') or '?'} a {periodo.get('end_date') or '?'}",
        f"- **Queda total:** {_fmt_pp(analise.get('queda_total_pp'))} p.p. "
        f"({analise.get('total_pontos')} pontos)",
        f"- **Produção:** {analise.get('producao') or 'não encontrada'}",
    ]
    for aviso in analise.get('avisos') or []:
        linhas.append(f'- **Aviso:** {aviso}')
    linhas.append('')

    linhas.extend(['## Curva resumida (a cada 10%)', ''])
    linhas.append('| Posição | Tempo | Retenção |')
    linhas.append('| ---: | ---: | ---: |')
    for ponto in analise.get('curva_resumo') or []:
        linhas.append(
            f"| {ponto['pct']}% | {_fmt_tempo(ponto['segundos'])} | "
            f"{_fmt_pp(ponto['retencao_pct'])}% |"
        )

    linhas.extend(['', '## Quedas', ''])
    quedas = (analise.get('quedas') or [])[:MAX_QUEDAS_RELATORIO]
    if quedas:
        linhas.append('| # | Tempo | Queda | Capítulo | Imagem | Desde a última | Zoom | Emenda | Fala |')
        linhas.append('| ---: | ---: | ---: | --- | --- | ---: | --- | --- | --- |')
        for indice, queda in enumerate(quedas, 1):
            capitulo = (queda.get('capitulo') or {}).get('titulo') or '-'
            zoom = '-' if queda.get('zoom') is None else ('sim' if queda['zoom'] else 'não')
            emenda = 'sim' if queda.get('emenda') else 'não'
            linhas.append(
                f"| {indice} | {_fmt_tempo(queda['t'])} | "
                f"−{_fmt_pp(queda['queda_pp'])} p.p. | {_celula(capitulo, 40)} | "
                f"{_celula(_resumo_imagens(queda), 30)} | "
                f"{_resumo_desde_imagem(queda)} | {zoom} | {emenda} | "
                f"{_celula(queda.get('fala'), 60)} |"
            )
        for indice, queda in enumerate(quedas, 1):
            linhas.extend(['', f"### {indice}. {_fmt_tempo(queda['t'])} — "
                                f"queda de {_fmt_pp(queda['queda_pp'])} p.p. "
                                f"em {_fmt_tempo(queda['duracao_s'])}"])
            capitulo = queda.get('capitulo')
            linhas.append(
                f"- **Capítulo:** {capitulo['titulo']} "
                f"(desde {_fmt_tempo(capitulo['t'])})" if capitulo
                else '- **Capítulo:** não informado'
            )
            if queda.get('imagem_na_tela') is None:
                linhas.append('- **Imagem/card na tela:** sem dados de produção')
            elif queda.get('imagem_na_tela'):
                nomes = ', '.join(
                    (item.get('termo') or Path(str(item.get('arquivo') or '')).stem)
                    for item in queda.get('imagens') or []
                )
                linhas.append(f'- **Imagem/card na tela:** sim ({nomes})')
            else:
                desde = queda.get('desde_ultima_imagem_s')
                linhas.append(
                    '- **Imagem/card na tela:** não'
                    + (f'; a última terminou {_fmt_tempo(desde)} antes' if desde is not None else '')
                )
            if queda.get('zoom') is None:
                linhas.append('- **Zoom:** sem dados do export')
            else:
                linhas.append(
                    '- **Zoom:** ' + ('sim' if queda['zoom'] else 'não')
                    + (f" (escala {queda['zoom_escala']:.2f})"
                       if queda.get('zoom_escala') else '')
                )
            emenda = queda.get('emenda')
            if emenda:
                linhas.append(
                    f"- **Emenda:** sim, em {_fmt_tempo(emenda['t'])} "
                    f"(removeu {_fmt_tempo(emenda['removido_s'])})"
                )
            else:
                linhas.append('- **Emenda:** não')
            if queda.get('fala'):
                linhas.append(
                    f"- **Fala:** “{_celula(queda['fala'], 220)}” "
                    f"({_fmt_tempo(queda['fala_inicio_s'])}–{_fmt_tempo(queda['fala_fim_s'])})"
                )
            else:
                linhas.append('- **Fala:** não há legenda nesse instante')
    else:
        linhas.append('Nenhuma queda relevante depois dos primeiros 30 s.')

    linhas.extend(['', '## Platôs bons (seguram ou sobem)', ''])
    platos = (analise.get('platos') or [])[:MAX_PLATOS_RELATORIO]
    if platos:
        linhas.append('| Início | Fim | Duração | Variação | Retenção média | Tipo |')
        linhas.append('| ---: | ---: | ---: | ---: | ---: | --- |')
        for plato in platos:
            sinal = '+' if plato['variacao_pp'] > 0 else ''
            linhas.append(
                f"| {_fmt_tempo(plato['inicio'])} | {_fmt_tempo(plato['fim'])} | "
                f"{_fmt_tempo(plato['duracao_s'])} | {sinal}{_fmt_pp(plato['variacao_pp'])} p.p. | "
                f"{_fmt_pp(plato['retencao_media_pct'])}% | {plato['tipo']} |"
            )
    else:
        linhas.append('Nenhum platô de 10 s ou mais.')

    if padroes:
        linhas.extend(['', '## Padrões', ''])
        for padrao in padroes:
            linhas.append(f'- {padrao}')

    linhas.append('')
    return '\n'.join(linhas)


def escrever_relatorio(nome, markdown, analises_dir=None):
    """Grava ``retencao-<nome>.md`` na pasta de analytics."""
    base = Path(analises_dir) if analises_dir is not None else default_analytics_dir()
    seguro = re.sub(r'[^A-Za-z0-9._-]+', '-', str(nome or 'video')).strip('-') or 'video'
    destino = base / f'retencao-{seguro}.md'
    safe_atomic_write(destino, markdown, encoding='utf-8',
                      description='relatório de retenção do YouTube')
    return destino
