"""Cliente somente leitura para YouTube Data API v3 e YouTube Analytics API v2."""
import json
import re
import urllib.error
import urllib.parse

from .errors import (
    AnalyticsAuthError,
    AnalyticsError,
    AnalyticsNetworkError,
    AnalyticsQuotaError,
    redact_secrets,
)
from .oauth import default_http_request

YOUTUBE_DATA_API_BASE = 'https://www.googleapis.com/youtube/v3'
YOUTUBE_ANALYTICS_API_BASE = 'https://youtubeanalytics.googleapis.com/v2'

ALLOWED_DATA_ENDPOINTS = frozenset({'channels', 'playlistItems', 'videos'})
ALLOWED_ANALYTICS_ENDPOINTS = frozenset({'reports'})

DEFAULT_ANALYTICS_METRICS = (
    'views',
    'estimatedMinutesWatched',
    'averageViewDuration',
    'averageViewPercentage',
    'likes',
    'comments',
    'shares',
    'subscribersGained',
)

RETENTION_DIMENSION = 'elapsedVideoTimeRatio'
RETENTION_METRICS = ('audienceWatchRatio', 'relativeRetentionPerformance')
VIDEO_ID_RE = re.compile(r'^[A-Za-z0-9_-]{5,64}$')

MAX_VIDEO_BATCH = 50
_QUOTA_REASONS = frozenset({
    'quotaExceeded',
    'dailyLimitExceeded',
    'userRateLimitExceeded',
    'rateLimitExceeded',
})


def _parse_google_error(body_bytes):
    try:
        payload = json.loads(body_bytes.decode('utf-8', errors='replace'))
    except ValueError:
        return '', body_bytes.decode('utf-8', errors='replace')[:200]
    if not isinstance(payload, dict):
        return '', ''
    err = payload.get('error')
    if isinstance(err, dict):
        errors = err.get('errors') or []
        reason = ''
        if errors and isinstance(errors[0], dict):
            reason = str(errors[0].get('reason') or '')
        message = str(err.get('message') or '')
        return reason, message
    return '', str(err or '')


def _chunked(items, size):
    for idx in range(0, len(items), size):
        yield items[idx:idx + size]


def _parse_report_table(payload):
    headers = [col.get('name') for col in payload.get('columnHeaders') or []]
    rows = payload.get('rows') or []
    result = []
    for row in rows:
        item = {}
        for idx, name in enumerate(headers):
            if name and idx < len(row):
                item[name] = row[idx]
        result.append(item)
    return result


class YouTubeClient:
    """Cliente HTTP somente leitura com renovação de token, paginação e proteção de cota."""

    def __init__(
        self,
        token_manager,
        http_request=None,
        max_requests=250,
    ):
        self.token_manager = token_manager
        self.http_request = http_request or getattr(token_manager, 'http_request', None) or default_http_request
        self.max_requests = int(max_requests)
        self.requests_made = 0

    def _get_json(self, base_url, endpoint, params=None, allowed_endpoints=()):
        if endpoint not in allowed_endpoints:
            raise AnalyticsError(f'Endpoint não permitido (somente leitura): {endpoint}')
        if self.requests_made >= self.max_requests:
            raise AnalyticsQuotaError(
                f'Limite local de requisições atingido ({self.max_requests}) para proteger sua cota da API.'
            )

        query = urllib.parse.urlencode(params or {}, doseq=True)
        url = f'{base_url}/{endpoint}' + (f'?{query}' if query else '')

        retried_auth = False
        while True:
            token = self.token_manager.get_access_token(force_refresh=retried_auth)
            self.requests_made += 1
            headers = {
                'Authorization': f'Bearer {token}',
                'Accept': 'application/json',
            }
            try:
                status, body = self.http_request('GET', url, headers=headers, data=None)
            except urllib.error.HTTPError as exc:
                status = exc.code
                body = exc.read() if exc.fp else b''
            except AnalyticsNetworkError:
                raise
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                raise AnalyticsNetworkError(
                    f'Erro de rede ao consultar o YouTube: {redact_secrets(exc, (token,))}'
                ) from exc

            if status == 401 and not retried_auth:
                retried_auth = True
                continue

            if status == 401:
                raise AnalyticsAuthError(
                    'Sessão OAuth inválida ou expirada. Execute: python cli.py analytics login'
                )

            if status >= 400:
                reason, message = _parse_google_error(body)
                safe_msg = redact_secrets(message, (token,))
                if status == 429 or reason in _QUOTA_REASONS:
                    raise AnalyticsQuotaError(
                        'Cota ou limite de requisições da API do YouTube atingido. '
                        'Aguarde antes de coletar novamente.'
                        + (f' ({safe_msg})' if safe_msg else '')
                    )
                if reason == 'accessNotConfigured':
                    raise AnalyticsAuthError(
                        'API do YouTube não está ativada no seu projeto Google Cloud '
                        '(veja docs/analytics.md).'
                    )
                if status == 403:
                    raise AnalyticsAuthError(
                        f'Acesso negado pela API do YouTube (HTTP 403): {safe_msg or reason or "permissão insuficiente"}.'
                    )
                raise AnalyticsError(
                    f'Erro na API do YouTube (HTTP {status}): {safe_msg or "resposta inesperada"}.'
                )

            try:
                return json.loads(body.decode('utf-8'))
            except ValueError as exc:
                raise AnalyticsError('Resposta JSON inválida recebida da API do YouTube.') from exc

    def get_my_channel(self):
        """Retorna metadados do canal autenticado."""
        data = self._get_json(
            YOUTUBE_DATA_API_BASE,
            'channels',
            params={
                'part': 'snippet,contentDetails,statistics',
                'mine': 'true',
            },
            allowed_endpoints=ALLOWED_DATA_ENDPOINTS,
        )
        items = data.get('items') or []
        if not items:
            raise AnalyticsError('Nenhum canal do YouTube encontrado para esta conta.')
        return items[0]

    def list_playlist_items(self, playlist_id, max_results=50, max_pages=100):
        """Lista todos os itens de uma playlist (ex.: uploads) respeitando paginação."""
        if not playlist_id:
            return []
        items = []
        page_token = None
        for _ in range(max_pages):
            params = {
                'part': 'snippet,contentDetails',
                'playlistId': playlist_id,
                'maxResults': min(int(max_results), 50),
            }
            if page_token:
                params['pageToken'] = page_token
            data = self._get_json(
                YOUTUBE_DATA_API_BASE,
                'playlistItems',
                params=params,
                allowed_endpoints=ALLOWED_DATA_ENDPOINTS,
            )
            items.extend(data.get('items') or [])
            page_token = data.get('nextPageToken')
            if not page_token:
                break
        return items

    def get_videos(self, video_ids):
        """Busca contentDetails, snippet e statistics em lotes de até 50 vídeos."""
        unique_ids = list(dict.fromkeys(vid for vid in video_ids if vid))
        videos = []
        for batch in _chunked(unique_ids, MAX_VIDEO_BATCH):
            data = self._get_json(
                YOUTUBE_DATA_API_BASE,
                'videos',
                params={
                    'part': 'snippet,contentDetails,statistics',
                    'id': ','.join(batch),
                },
                allowed_endpoints=ALLOWED_DATA_ENDPOINTS,
            )
            videos.extend(data.get('items') or [])
        return videos

    def query_analytics_reports(
        self,
        start_date,
        end_date,
        dimensions,
        metrics=DEFAULT_ANALYTICS_METRICS,
        sort=None,
        max_results=200,
        max_pages=50,
        filters=None,
        paginate=None,
    ):
        """Consulta YouTube Analytics API (/reports) com paginação por startIndex.

        ``filters`` é repassado como está (ex.: ``video==<id>``). ``paginate`` força
        ou desliga a paginação: a dimensão ``elapsedVideoTimeRatio`` não aceita
        ``maxResults``/``startIndex``.
        """
        metrics_str = ','.join(metrics) if isinstance(metrics, (list, tuple)) else str(metrics)
        use_pagination = dimensions == 'video' if paginate is None else bool(paginate)
        rows_all = []
        start_index = 1

        for _ in range(max_pages):
            params = {
                'ids': 'channel==MINE',
                'startDate': start_date,
                'endDate': end_date,
                'dimensions': dimensions,
                'metrics': metrics_str,
            }
            if filters:
                params['filters'] = str(filters)
            if sort:
                params['sort'] = sort
            if use_pagination:
                params['maxResults'] = int(max_results)
                params['startIndex'] = start_index

            data = self._get_json(
                YOUTUBE_ANALYTICS_API_BASE,
                'reports',
                params=params,
                allowed_endpoints=ALLOWED_ANALYTICS_ENDPOINTS,
            )
            parsed = _parse_report_table(data)
            rows_all.extend(parsed)
            if not use_pagination or len(parsed) < int(max_results):
                break
            start_index += int(max_results)

        return rows_all

    def get_video_retention(self, video_id, start_date, end_date):
        """Curva de retenção do vídeo: razão de tempo, audiência e desempenho relativo.

        A Analytics API exige ``dimensions=elapsedVideoTimeRatio`` com
        ``filters=video==<id>`` e não aceita paginação nessa dimensão.
        """
        vid = str(video_id or '').strip()
        if not VIDEO_ID_RE.match(vid):
            raise AnalyticsError(
                f'ID de vídeo inválido para a retenção: "{vid}". '
                'Use o ID de 11 caracteres que aparece na URL do YouTube.'
            )
        rows = self.query_analytics_reports(
            start_date=start_date,
            end_date=end_date,
            dimensions=RETENTION_DIMENSION,
            metrics=RETENTION_METRICS,
            filters=f'video=={vid}',
            paginate=False,
        )
        pontos = []
        for row in rows:
            ratio = row.get(RETENTION_DIMENSION)
            retencao = row.get('audienceWatchRatio')
            try:
                ratio = float(ratio)
                retencao = float(retencao)
            except (TypeError, ValueError):
                continue
            if not (0.0 <= ratio <= 1.0):
                continue
            ponto = {
                RETENTION_DIMENSION: ratio,
                'audienceWatchRatio': retencao,
            }
            relativa = row.get('relativeRetentionPerformance')
            try:
                ponto['relativeRetentionPerformance'] = float(relativa)
            except (TypeError, ValueError):
                ponto['relativeRetentionPerformance'] = None
            pontos.append(ponto)
        pontos.sort(key=lambda item: item[RETENTION_DIMENSION])
        return pontos
