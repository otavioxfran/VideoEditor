"""Coleta dados do YouTube Data API v3 + Analytics API v2 e consolida em ~/.video_editor/analytics/."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from video_editor.core.atomic_io import safe_atomic_write_json

from .client import DEFAULT_ANALYTICS_METRICS
from .errors import AnalyticsError
from .oauth import default_analytics_dir

_ISO_DURATION_RE = re.compile(
    r'^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?$'
)
_SHORTS_HASHTAG_RE = re.compile(r'(?<!\w)#shorts\b', re.IGNORECASE)
_THUMBNAIL_ORDER = ('maxres', 'standard', 'high', 'medium', 'default')


def parse_iso_duration(duration_str):
    """Converte duração ISO 8601 (ex.: PT1M30S) para segundos inteiros."""
    if not duration_str or not isinstance(duration_str, str):
        return 0
    match = _ISO_DURATION_RE.match(duration_str.strip())
    if not match:
        return 0
    days = int(match.group('days') or 0)
    hours = int(match.group('hours') or 0)
    minutes = int(match.group('minutes') or 0)
    seconds = float(match.group('seconds') or 0)
    return int(round(days * 86400 + hours * 3600 + minutes * 60 + seconds))


def detect_vertical(video_item):
    """Infere se o vídeo é vertical (altura > largura) a partir dos metadados da API."""
    streams = ((video_item.get('fileDetails') or {}).get('videoStreams') or [])
    if streams and isinstance(streams[0], dict):
        w = int(streams[0].get('widthPixels') or 0)
        h = int(streams[0].get('heightPixels') or 0)
        if w > 0 and h > 0:
            return h > w

    player = video_item.get('player') or {}
    pw = int(player.get('embedWidth') or 0)
    ph = int(player.get('embedHeight') or 0)
    if pw > 0 and ph > 0:
        return ph > pw

    thumbs = ((video_item.get('snippet') or {}).get('thumbnails') or {})
    for key in _THUMBNAIL_ORDER:
        thumb = thumbs.get(key)
        if not isinstance(thumb, dict):
            continue
        w = int(thumb.get('width') or 0)
        h = int(thumb.get('height') or 0)
        if w > 0 and h > 0:
            if h > w:
                return True
            if key in ('maxres', 'standard'):
                return False

    return None


def has_shorts_hashtag(snippet):
    """Verifica se título, descrição ou tags contêm #shorts."""
    if not isinstance(snippet, dict):
        return False
    for field in ('title', 'description'):
        text = str(snippet.get(field) or '')
        if _SHORTS_HASHTAG_RE.search(text):
            return True
    for tag in snippet.get('tags') or []:
        if _SHORTS_HASHTAG_RE.search(str(tag or '')):
            return True
    return False


def classify_video(video_item):
    """Classifica vídeo como 'short' (<= 3 min e vertical, ou #shorts) ou 'longo'."""
    snippet = video_item.get('snippet') or {}
    content = video_item.get('contentDetails') or {}
    duration_s = parse_iso_duration(content.get('duration'))
    vertical = detect_vertical(video_item)
    hashtag_shorts = has_shorts_hashtag(snippet)

    is_short = bool((0 < duration_s <= 180 and vertical is True) or hashtag_shorts)
    return {
        'tipo': 'short' if is_short else 'longo',
        'duracao_s': duration_s,
        'vertical': vertical,
        'hashtag_shorts': hashtag_shorts,
    }


def _to_int(value):
    try:
        return int(round(float(value or 0)))
    except (TypeError, ValueError):
        return 0


def _to_float(value):
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _normalize_analytics_row(row):
    return {
        'views': _to_int(row.get('views')),
        'estimatedMinutesWatched': round(_to_float(row.get('estimatedMinutesWatched')), 2),
        'averageViewDuration': round(_to_float(row.get('averageViewDuration')), 2),
        'averageViewPercentage': round(_to_float(row.get('averageViewPercentage')), 2),
        'likes': _to_int(row.get('likes')),
        'comments': _to_int(row.get('comments')),
        'shares': _to_int(row.get('shares')),
        'subscribersGained': _to_int(row.get('subscribersGained')),
    }


def _empty_analytics_metrics():
    return _normalize_analytics_row({})


def _load_existing_consolidado(path):
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def coletar(
    client,
    dias=90,
    out_dir=None,
    now_fn=None,
):
    """Coleta dados do canal, vídeos e métricas diárias/por vídeo e grava JSONs."""
    dias = int(dias)
    if dias < 1:
        raise AnalyticsError('O parâmetro --dias deve ser um inteiro maior ou igual a 1.')

    now = (now_fn or (lambda: datetime.now(timezone.utc)))()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    end_date = now.date().isoformat()
    start_date = (now.date() - timedelta(days=dias)).isoformat()
    coletado_em = now.isoformat()
    stamp = now.strftime('%Y-%m-%d_%H%M%S')

    canal_raw = client.get_my_channel()
    canal_snippet = canal_raw.get('snippet') or {}
    canal_stats = canal_raw.get('statistics') or {}
    uploads_id = (
        (canal_raw.get('contentDetails') or {})
        .get('relatedPlaylists', {})
        .get('uploads')
    )

    playlist_items = client.list_playlist_items(uploads_id) if uploads_id else []
    playlist_video_ids = []
    for item in playlist_items:
        vid = (
            (item.get('contentDetails') or {}).get('videoId')
            or ((item.get('snippet') or {}).get('resourceId') or {}).get('videoId')
        )
        if vid:
            playlist_video_ids.append(vid)

    video_rows = client.query_analytics_reports(
        start_date=start_date,
        end_date=end_date,
        dimensions='video',
        metrics=DEFAULT_ANALYTICS_METRICS,
        sort='-views',
    )
    day_rows = client.query_analytics_reports(
        start_date=start_date,
        end_date=end_date,
        dimensions='day',
        metrics=DEFAULT_ANALYTICS_METRICS,
        sort='day',
    )

    analytics_by_video = {}
    for row in video_rows:
        vid = row.get('video')
        if vid:
            analytics_by_video[vid] = _normalize_analytics_row(row)

    all_video_ids = list(dict.fromkeys(playlist_video_ids + list(analytics_by_video.keys())))
    raw_videos = client.get_videos(all_video_ids) if all_video_ids else []
    raw_by_id = {v.get('id'): v for v in raw_videos if v.get('id')}

    videos_out = []
    for vid in all_video_ids:
        item = raw_by_id.get(vid)
        if not item:
            continue
        snippet = item.get('snippet') or {}
        stats = item.get('statistics') or {}
        cls = classify_video(item)
        metrics = analytics_by_video.get(vid) or _empty_analytics_metrics()
        videos_out.append({
            'video_id': vid,
            'titulo': str(snippet.get('title') or ''),
            'publicado_em': str(snippet.get('publishedAt') or ''),
            'tipo': cls['tipo'],
            'duracao_s': cls['duracao_s'],
            'vertical': cls['vertical'],
            'hashtag_shorts': cls['hashtag_shorts'],
            'estatisticas_totais': {
                'views': _to_int(stats.get('viewCount')),
                'likes': _to_int(stats.get('likeCount')),
                'comments': _to_int(stats.get('commentCount')),
            },
            'analytics': metrics,
            'periodo_analytics': {
                'start_date': start_date,
                'end_date': end_date,
                'dias': dias,
            },
            'ultima_coleta': coletado_em,
        })

    por_dia_out = []
    for row in day_rows:
        day = str(row.get('day') or '')
        if not day:
            continue
        entry = {'day': day}
        entry.update(_normalize_analytics_row(row))
        por_dia_out.append(entry)

    canal_info = {
        'id': str(canal_raw.get('id') or ''),
        'titulo': str(canal_snippet.get('title') or ''),
        'estatisticas': {
            'views': _to_int(canal_stats.get('viewCount')),
            'subscribers': _to_int(canal_stats.get('subscriberCount')),
            'videos': _to_int(canal_stats.get('videoCount')),
        },
    }

    coleta_payload = {
        'versao': 1,
        'coletado_em': coletado_em,
        'periodo': {
            'dias': dias,
            'start_date': start_date,
            'end_date': end_date,
        },
        'canal': canal_info,
        'videos': videos_out,
        'por_dia': por_dia_out,
    }

    target_dir = Path(out_dir) if out_dir is not None else default_analytics_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    coleta_path = target_dir / f'coleta-{stamp}.json'
    if coleta_path.exists():
        idx = 2
        while (target_dir / f'coleta-{stamp}-{idx}.json').exists():
            idx += 1
        coleta_path = target_dir / f'coleta-{stamp}-{idx}.json'
    safe_atomic_write_json(coleta_path, coleta_payload, description='coleta YouTube Analytics')

    consolidado_path = target_dir / 'consolidado.json'
    consolidado = _load_existing_consolidado(consolidado_path)
    videos_map = dict(consolidado.get('videos') or {})
    for v in videos_out:
        videos_map[v['video_id']] = v

    por_dia_map = dict(consolidado.get('por_dia') or {})
    for d in por_dia_out:
        por_dia_map[d['day']] = d

    coletas_hist = list(consolidado.get('coletas') or [])
    coletas_hist.append({
        'arquivo': coleta_path.name,
        'coletado_em': coletado_em,
        'dias': dias,
        'start_date': start_date,
        'end_date': end_date,
        'total_videos': len(videos_out),
        'total_dias': len(por_dia_out),
    })

    consolidado_payload = {
        'versao': 1,
        'atualizado_em': coletado_em,
        'canal': canal_info,
        'periodo_mais_recente': {
            'dias': dias,
            'start_date': start_date,
            'end_date': end_date,
        },
        'videos': videos_map,
        'por_dia': dict(sorted(por_dia_map.items())),
        'coletas': coletas_hist,
    }
    safe_atomic_write_json(
        consolidado_path, consolidado_payload, description='consolidado YouTube Analytics'
    )

    shorts_count = sum(1 for v in videos_out if v['tipo'] == 'short')
    longos_count = len(videos_out) - shorts_count
    return {
        'canal': canal_info,
        'periodo': coleta_payload['periodo'],
        'total_videos': len(videos_out),
        'shorts': shorts_count,
        'longos': longos_count,
        'total_dias': len(por_dia_out),
        'coleta_path': str(coleta_path),
        'consolidado_path': str(consolidado_path),
        'requisicoes_api': client.requests_made,
    }
