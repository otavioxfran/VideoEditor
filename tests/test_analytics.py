import base64
import hashlib
import json
import logging
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest

from video_editor.analytics import (
    AnalyticsAuthError,
    AnalyticsConfigError,
    AnalyticsNetworkError,
    AnalyticsQuotaError,
    redact_secrets,
)
from video_editor.analytics.cli import run_coletar, run_login, run_relatorio, run_status
from video_editor.analytics.client import YouTubeClient
from video_editor.analytics.collector import classify_video, coletar, parse_iso_duration
from video_editor.analytics.oauth import (
    READONLY_SCOPES,
    TokenManager,
    generate_pkce_pair,
    load_client_config,
    login,
)
from video_editor.analytics.report import analisar_consolidado, gerar_relatorio

FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'analytics'
ROOT = Path(__file__).resolve().parents[1]


def _load_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding='utf-8'))


def _write_client_config(tmp_path, wrapper='installed'):
    cfg_path = tmp_path / 'youtube_oauth.local.json'
    inner = {
        'client_id': 'test-client-id.apps.googleusercontent.com',
        'client_secret': 'SUPER_SECRET_CLIENT_VALUE',
        'auth_uri': 'https://accounts.google.com/o/oauth2/v2/auth',
        'token_uri': 'https://oauth2.googleapis.com/token',
        'redirect_uris': ['http://127.0.0.1'],
    }
    payload = {wrapper: inner} if wrapper else inner
    cfg_path.write_text(json.dumps(payload), encoding='utf-8')
    return cfg_path


def _write_tokens(tmp_path, access_token='ya29.TEST_ACCESS_TOKEN_XYZ', refresh_token='1//TEST_REFRESH_XYZ', expires_at=2000.0):
    tok_path = tmp_path / 'youtube.local.json'
    tok_path.write_text(
        json.dumps({
            'access_token': access_token,
            'refresh_token': refresh_token,
            'token_type': 'Bearer',
            'scope': ' '.join(READONLY_SCOPES),
            'expires_at': expires_at,
        }),
        encoding='utf-8',
    )
    return tok_path


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class FakeYouTubeTransport:
    """Transporte HTTP injetável que simula OAuth + Data API v3 + Analytics API v2."""

    def __init__(self, clock=None):
        self.clock = clock or FakeClock()
        self.calls = []
        self.token_counter = 0
        self.channel = _load_fixture('channel.json')
        self.playlist_p1 = _load_fixture('playlist_page1.json')
        self.playlist_p2 = _load_fixture('playlist_page2.json')
        self.videos = _load_fixture('videos.json')
        self.an_vid_p1 = _load_fixture('analytics_videos_page1.json')
        self.an_vid_p2 = _load_fixture('analytics_videos_page2.json')
        self.an_days = _load_fixture('analytics_days.json')

    def __call__(self, method, url, headers=None, data=None, timeout=30):
        self.calls.append({'method': method, 'url': url, 'headers': headers or {}, 'data': data})
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)

        if parsed.netloc == 'oauth2.googleapis.com' and parsed.path == '/token':
            form = urllib.parse.parse_qs((data or b'').decode('utf-8'))
            grant = (form.get('grant_type') or [''])[0]
            self.token_counter += 1
            if grant == 'authorization_code':
                return 200, json.dumps({
                    'access_token': f'ya29.ACCESS_LOGIN_{self.token_counter}',
                    'refresh_token': '1//REFRESH_FROM_LOGIN_999',
                    'expires_in': 3600,
                    'token_type': 'Bearer',
                    'scope': ' '.join(READONLY_SCOPES),
                }).encode('utf-8')
            if grant == 'refresh_token':
                return 200, json.dumps({
                    'access_token': f'ya29.ACCESS_REFRESHED_{self.token_counter}',
                    'expires_in': 3600,
                    'token_type': 'Bearer',
                }).encode('utf-8')
            return 400, json.dumps({'error': 'unsupported_grant_type'}).encode('utf-8')

        if parsed.path.endswith('/channels'):
            return 200, json.dumps(self.channel).encode('utf-8')

        if parsed.path.endswith('/playlistItems'):
            token = (qs.get('pageToken') or [None])[0]
            payload = self.playlist_p2 if token == 'PAGE_2_TOKEN' else self.playlist_p1
            return 200, json.dumps(payload).encode('utf-8')

        if parsed.path.endswith('/videos'):
            ids = set((qs.get('id') or [''])[0].split(','))
            items = [v for v in self.videos['items'] if v['id'] in ids]
            return 200, json.dumps({'items': items}).encode('utf-8')

        if parsed.path.endswith('/reports'):
            dim = (qs.get('dimensions') or [''])[0]
            if dim == 'day':
                return 200, json.dumps(self.an_days).encode('utf-8')
            if dim == 'video':
                max_res = int((qs.get('maxResults') or ['200'])[0])
                start_idx = int((qs.get('startIndex') or ['1'])[0])
                all_rows = self.an_vid_p1['rows'] + self.an_vid_p2['rows']
                slice_rows = all_rows[start_idx - 1:start_idx - 1 + max_res]
                payload = {
                    'kind': 'youtubeAnalytics#resultTable',
                    'columnHeaders': self.an_vid_p1['columnHeaders'],
                    'rows': slice_rows,
                }
                return 200, json.dumps(payload).encode('utf-8')

        return 404, b'{"error": {"message": "Not Found"}}'


# --- OAuth, PKCE, Refresh & Segurança ---

def test_pkce_and_readonly_scopes_and_loopback_login(tmp_path):
    verifier, challenge = generate_pkce_pair()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
    assert challenge == expected
    assert len(verifier) >= 43

    cfg_path = _write_client_config(tmp_path)
    tok_path = tmp_path / 'tokens' / 'youtube.local.json'
    transport = FakeYouTubeTransport()
    opened_urls = []

    def fake_browser(auth_url):
        opened_urls.append(auth_url)
        parsed = urllib.parse.urlparse(auth_url)
        qs = urllib.parse.parse_qs(parsed.query)
        scopes = qs['scope'][0].split()
        assert scopes == list(READONLY_SCOPES)
        assert qs['code_challenge_method'][0] == 'S256'
        assert qs['redirect_uri'][0].startswith('http://127.0.0.1:')
        callback_url = f"{qs['redirect_uri'][0]}?code=AUTH_CODE_ABC&state={qs['state'][0]}"
        with urllib.request.urlopen(callback_url, timeout=5) as resp:
            assert resp.status == 200

    res = login(
        client_config_path=cfg_path,
        token_path=tok_path,
        http_request=transport,
        browser_opener=fake_browser,
        clock=FakeClock(5000.0),
        timeout=5,
    )
    assert res['conectado'] is True
    assert res['tem_refresh_token'] is True
    assert tok_path.is_file()
    saved = json.loads(tok_path.read_text(encoding='utf-8'))
    assert saved['access_token'] == 'ya29.ACCESS_LOGIN_1'
    assert saved['refresh_token'] == '1//REFRESH_FROM_LOGIN_999'
    assert saved['expires_at'] == 8600.0
    assert len(opened_urls) == 1

    # Confirma que code_verifier foi enviado na troca de código
    token_call = [c for c in transport.calls if 'oauth2.googleapis.com/token' in c['url']][0]
    sent_form = urllib.parse.parse_qs(token_call['data'].decode('utf-8'))
    assert sent_form['code_verifier'][0]
    assert sent_form['code'][0] == 'AUTH_CODE_ABC'


def test_loopback_rejects_mismatched_state(tmp_path):
    cfg_path = _write_client_config(tmp_path)
    tok_path = tmp_path / 'youtube.local.json'

    def bad_state_browser(auth_url):
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(auth_url).query)
        cb = f"{qs['redirect_uri'][0]}?code=CODE_1&state=ESTADO_ERRADO"
        with urllib.request.urlopen(cb, timeout=5):
            pass

    with pytest.raises(AnalyticsAuthError, match='state divergente'):
        login(
            client_config_path=cfg_path,
            token_path=tok_path,
            http_request=FakeYouTubeTransport(),
            browser_opener=bad_state_browser,
            timeout=5,
        )
    assert not tok_path.exists()


def test_client_config_errors_are_clear(tmp_path):
    with pytest.raises(AnalyticsConfigError, match='App para computador'):
        load_client_config(tmp_path / 'inexistente.json')

    web_cfg = _write_client_config(tmp_path, wrapper='web')
    with pytest.raises(AnalyticsConfigError, match='credencial "web"'):
        load_client_config(web_cfg)


def test_token_auto_refresh_with_fake_clock(tmp_path):
    cfg_path = _write_client_config(tmp_path)
    tok_path = _write_tokens(
        tmp_path,
        access_token='ya29.INICIAL_VALIDO',
        refresh_token='1//REFRESH_FIXO',
        expires_at=2000.0,
    )
    clock = FakeClock(1500.0)
    transport = FakeYouTubeTransport(clock=clock)
    tm = TokenManager(client_config_path=cfg_path, token_path=tok_path, http_request=transport, clock=clock)

    # Ainda válido (1500 < 2000 - 60) -> não chama endpoint de token
    assert tm.get_access_token() == 'ya29.INICIAL_VALIDO'
    assert len(transport.calls) == 0

    # Avança para dentro da janela de expiração (1950 >= 2000 - 60) -> renova automaticamente
    clock.advance(450.0)
    novo = tm.get_access_token()
    assert novo == 'ya29.ACCESS_REFRESHED_1'
    assert len(transport.calls) == 1

    # Persiste novo access_token e mantém refresh_token original
    saved = json.loads(tok_path.read_text(encoding='utf-8'))
    assert saved['access_token'] == 'ya29.ACCESS_REFRESHED_1'
    assert saved['refresh_token'] == '1//REFRESH_FIXO'
    assert saved['expires_at'] == 1950.0 + 3600.0


def test_no_tokens_leak_in_logs_exceptions_or_cli_output(tmp_path, capsys, caplog):
    secret_access = 'ya29.SEGREDO_ACESSO_NAO_VAZAR'
    secret_refresh = '1//SEGREDO_REFRESH_NAO_VAZAR'
    secret_client = 'SUPER_SECRET_CLIENT_VALUE'

    cfg_path = _write_client_config(tmp_path)
    tok_path = _write_tokens(
        tmp_path,
        access_token=secret_access,
        refresh_token=secret_refresh,
        expires_at=9999.0,
    )

    def leaky_error_transport(method, url, headers=None, data=None, timeout=30):
        return 500, json.dumps({
            'error': {
                'message': f'Falha com Bearer {secret_access} e refresh_token={secret_refresh} e client_secret={secret_client}'
            }
        }).encode('utf-8')

    clock = FakeClock(1000.0)
    tm = TokenManager(client_config_path=cfg_path, token_path=tok_path, http_request=leaky_error_transport, clock=clock)
    client = YouTubeClient(tm, http_request=leaky_error_transport)

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(Exception) as exc_info:
            client.get_my_channel()

    msg = str(exc_info.value)
    assert secret_access not in msg
    assert secret_refresh not in msg
    assert secret_client not in msg
    assert '[REDIGIDO]' in msg

    # Também testa erro no token endpoint (refresh) e status CLI
    with pytest.raises(AnalyticsAuthError) as auth_exc:
        tm.refresh()
    assert secret_refresh not in str(auth_exc.value)
    assert secret_client not in str(auth_exc.value)

    # CLI status não imprime tokens
    transport = FakeYouTubeTransport(clock=clock)
    rc = run_status(client_config_path=cfg_path, token_path=tok_path, http_request=transport, clock=clock)
    assert rc == 0
    captured = capsys.readouterr()
    combined = captured.out + captured.err + caplog.text
    assert secret_access not in combined
    assert secret_refresh not in combined
    assert secret_client not in combined
    assert 'Canal Exemplo Produtividade' in captured.out

    # redact_secrets direto
    redacted = redact_secrets(f'Authorization: Bearer {secret_access}&refresh_token={secret_refresh}')
    assert secret_access not in redacted
    assert secret_refresh not in redacted


# --- Paginação, Batching, Cota, Rede e Somente Leitura ---

def test_pagination_batching_and_readonly_guard(tmp_path):
    cfg_path = _write_client_config(tmp_path)
    tok_path = _write_tokens(tmp_path, expires_at=9999.0)
    clock = FakeClock(1000.0)
    transport = FakeYouTubeTransport(clock=clock)
    tm = TokenManager(client_config_path=cfg_path, token_path=tok_path, http_request=transport, clock=clock)
    client = YouTubeClient(tm, http_request=transport)

    # playlistItems com 2 páginas
    items = client.list_playlist_items('UU_EXEMPLO_CANAL_01')
    assert len(items) == 10
    pl_calls = [c for c in transport.calls if '/playlistItems' in c['url']]
    assert len(pl_calls) == 2

    # Analytics reports com paginação via startIndex (max_results=5)
    rows = client.query_analytics_reports('2026-10-01', '2026-11-01', 'video', sort='-views', max_results=5)
    assert len(rows) == 10
    rep_calls = [c for c in transport.calls if '/reports' in c['url']]
    assert len(rep_calls) == 3  # startIndex=1 (5 rows), 6 (5 rows), 11 (0 rows)

    # videos.list em lotes de 50 quando há 120 IDs
    transport.calls.clear()
    many_ids = [f'VID_{i:03d}' for i in range(120)]
    client.get_videos(many_ids)
    vid_calls = [c for c in transport.calls if '/videos' in c['url']]
    assert len(vid_calls) == 3

    # Endpoint fora da allowlist somente leitura é bloqueado
    with pytest.raises(Exception, match='somente leitura'):
        client._get_json('https://www.googleapis.com/youtube/v3', 'videos/insert', allowed_endpoints={'channels'})


def test_quota_and_network_errors_in_portuguese(tmp_path):
    cfg_path = _write_client_config(tmp_path)
    tok_path = _write_tokens(tmp_path, expires_at=9999.0)
    clock = FakeClock(1000.0)

    def quota_transport(method, url, headers=None, data=None, timeout=30):
        return 403, json.dumps({
            'error': {
                'code': 403,
                'message': 'The request cannot be completed because you have exceeded your quota.',
                'errors': [{'reason': 'quotaExceeded'}],
            }
        }).encode('utf-8')

    tm = TokenManager(client_config_path=cfg_path, token_path=tok_path, http_request=quota_transport, clock=clock)
    with pytest.raises(AnalyticsQuotaError, match='Cota'):
        YouTubeClient(tm, http_request=quota_transport).get_my_channel()

    def rate_429_transport(method, url, headers=None, data=None, timeout=30):
        return 429, b'{"error": {"message": "Too many requests"}}'

    with pytest.raises(AnalyticsQuotaError, match='Cota'):
        YouTubeClient(tm, http_request=rate_429_transport).get_my_channel()

    def network_transport(method, url, headers=None, data=None, timeout=30):
        raise urllib.error.URLError('timed out')

    with pytest.raises(AnalyticsNetworkError, match='Erro de rede'):
        YouTubeClient(tm, http_request=network_transport).get_my_channel()


# --- Classificação Short x Longo ---

@pytest.mark.parametrize('video_item, expected_tipo', [
    (
        {
            'snippet': {'title': 'Dica rápida', 'description': '', 'thumbnails': {'maxres': {'width': 720, 'height': 1280}}},
            'contentDetails': {'duration': 'PT45S'},
        },
        'short',
    ),
    (
        {
            'snippet': {'title': 'Tutorial 3 min exatos vertical', 'description': ''},
            'player': {'embedWidth': 1080, 'embedHeight': 1920},
            'contentDetails': {'duration': 'PT3M'},
        },
        'short',
    ),
    (
        {
            'snippet': {'title': 'Vídeo horizontal curto', 'description': '', 'thumbnails': {'maxres': {'width': 1280, 'height': 720}}},
            'contentDetails': {'duration': 'PT2M00S'},
        },
        'longo',
    ),
    (
        {
            'snippet': {'title': 'Vídeo de 3m01s vertical sem hashtag', 'description': '', 'thumbnails': {'maxres': {'width': 720, 'height': 1280}}},
            'contentDetails': {'duration': 'PT3M1S'},
        },
        'longo',
    ),
    (
        {
            'snippet': {'title': 'Corte de podcast #Shorts', 'description': '', 'thumbnails': {'high': {'width': 480, 'height': 360}}},
            'contentDetails': {'duration': 'PT55S'},
        },
        'short',
    ),
    (
        {
            'snippet': {'title': 'Sem hashtag no título', 'description': 'Mais dicas #shorts aqui', 'thumbnails': {'high': {'width': 480, 'height': 360}}},
            'contentDetails': {'duration': 'PT1M10S'},
        },
        'short',
    ),
])
def test_classify_short_vs_longo(video_item, expected_tipo):
    assert classify_video(video_item)['tipo'] == expected_tipo


def test_parse_iso_duration():
    assert parse_iso_duration('PT58S') == 58
    assert parse_iso_duration('PT3M') == 180
    assert parse_iso_duration('PT1H2M3S') == 3723
    assert parse_iso_duration('') == 0


# --- Coleta, Consolidado e Relatório ---

def test_coletar_e_gerar_relatorio_md_e_json(tmp_path):
    cfg_path = _write_client_config(tmp_path)
    tok_path = _write_tokens(tmp_path, expires_at=9999.0)
    analytics_dir = tmp_path / 'analytics_out'
    clock = FakeClock(1000.0)
    transport = FakeYouTubeTransport(clock=clock)
    tm = TokenManager(client_config_path=cfg_path, token_path=tok_path, http_request=transport, clock=clock)
    client = YouTubeClient(tm, http_request=transport)

    fixed_now = datetime(2026, 11, 1, 15, 0, 0, tzinfo=timezone.utc)
    res_coleta = coletar(client, dias=90, out_dir=analytics_dir, now_fn=lambda: fixed_now)

    assert res_coleta['total_videos'] == 10
    assert res_coleta['shorts'] == 5
    assert res_coleta['longos'] == 5
    assert res_coleta['total_dias'] == 4

    coleta_file = Path(res_coleta['coleta_path'])
    consolidado_file = Path(res_coleta['consolidado_path'])
    assert coleta_file.is_file()
    assert consolidado_file.is_file()
    assert coleta_file.name == 'coleta-2026-11-01_150000.json'

    # Segunda coleta atualiza consolidado sem perder histórico de coletas
    res_coleta_2 = coletar(
        client,
        dias=30,
        out_dir=analytics_dir,
        now_fn=lambda: datetime(2026, 11, 2, 15, 0, 0, tzinfo=timezone.utc),
    )
    assert Path(res_coleta_2['coleta_path']).name == 'coleta-2026-11-02_150000.json'
    consolidado = json.loads(consolidado_file.read_text(encoding='utf-8'))
    assert len(consolidado['coletas']) == 2
    assert len(consolidado['videos']) == 10
    assert len(consolidado['por_dia']) == 4

    # Relatório MD e JSON
    rel_md = gerar_relatorio(
        analytics_dir=analytics_dir,
        formato='md',
        today_fn=lambda: '2026-11-02',
    )
    md_path = Path(rel_md['arquivo_relatorio'])
    assert md_path.is_file()
    assert md_path.name == 'relatorio-2026-11-02.md'
    md_text = md_path.read_text(encoding='utf-8')
    analise = rel_md['analise']

    # Verifica rankings
    assert analise['ranking_views'][0]['video_id'] == 'VID_S01'
    assert analise['ranking_retencao'][0]['video_id'] == 'VID_S01'

    # Verifica Shorts x Longos
    svl = analise['shorts_vs_longos']
    assert svl['shorts']['quantidade'] == 5
    assert svl['longos']['quantidade'] == 5
    assert svl['shorts']['views_total'] == 26000 + 21000 + 15200 + 5100 + 4000
    assert svl['longos']['views_total'] == 13500 + 9100 + 6100 + 3800 + 1100

    # Verifica melhor dia e horário pelos dados
    sched = analise['melhor_publicacao']
    assert sched['melhor_dia']['dia'] == 'Terça-feira'
    assert sched['melhor_faixa']['faixa'] == 'Noite (18h-23h)'

    # Verifica mediana do canal e acima/abaixo
    # Views ordenadas: 26000, 21000, 15200, 13500, 9100, 6100, 5100, 4000, 3800, 1100 -> mediana = (9100+6100)/2 = 7600
    assert analise['mediana_canal']['mediana_views'] == 7600.0
    assert len(analise['mediana_canal']['acima']) == 5
    assert len(analise['mediana_canal']['abaixo_ou_igual']) == 5

    # Verifica exatamente 3 conclusões objetivas sustentadas pelos dados
    assert len(analise['conclusoes']) == 3
    assert any("gancho em pergunta ('?')" in c and 'retêm' in c for c in analise['conclusoes'])
    assert '## 3 Conclusões Objetivas' in md_text
    assert '## Shorts x Vídeos Longos' in md_text
    assert '## Ranking por Views' in md_text
    assert '## Ranking por Retenção Média' in md_text
    assert '## Acima e Abaixo da Mediana do Canal' in md_text


def test_relatorio_nao_inventa_dados_quando_vazio_ou_pequeno():
    vazio = analisar_consolidado({'canal': {'titulo': 'Vazio'}, 'videos': {}})
    assert vazio['resumo']['total_videos'] == 0
    assert vazio['conclusoes'] == ['Nenhum vídeo disponível no consolidado para extrair conclusões.']

    um_video = analisar_consolidado({
        'canal': {'titulo': 'Um'},
        'videos': {
            'V1': {
                'video_id': 'V1',
                'titulo': 'Único vídeo?',
                'tipo': 'short',
                'duracao_s': 40,
                'publicado_em': '2026-10-06T21:00:00Z',
                'analytics': {
                    'views': 500,
                    'estimatedMinutesWatched': 200,
                    'averageViewDuration': 24,
                    'averageViewPercentage': 60.0,
                    'likes': 20,
                    'comments': 2,
                    'shares': 1,
                    'subscribersGained': 3,
                },
            }
        },
    })
    assert all('retêm' not in c and 'a mais' not in c for c in um_video['conclusoes'])


def test_cli_analytics_help_and_json_report(tmp_path, capsys):
    # Testa CLI real `--help` sem rede
    proc = subprocess.run(
        [sys.executable, str(ROOT / 'cli.py'), 'analytics', '--help'],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding='utf-8',
    )
    assert proc.returncode == 0
    assert 'login' in proc.stdout
    assert 'status' in proc.stdout
    assert 'coletar' in proc.stdout
    assert 'relatorio' in proc.stdout

    # Testa pipeline CLI run_coletar + run_relatorio --formato json
    cfg_path = _write_client_config(tmp_path)
    tok_path = _write_tokens(tmp_path, expires_at=9999.0)
    out_dir = tmp_path / 'cli_out'
    clock = FakeClock(1000.0)
    transport = FakeYouTubeTransport(clock=clock)

    assert run_coletar(
        dias=90,
        out=str(out_dir),
        client_config_path=cfg_path,
        token_path=tok_path,
        http_request=transport,
        clock=clock,
    ) == 0
    capsys.readouterr()

    assert run_relatorio(formato='json', out=str(out_dir)) == 0
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert parsed['resumo']['total_videos'] == 10
    assert len(parsed['conclusoes']) == 3
    assert Path(parsed['arquivo_relatorio']).is_file()


def test_run_login_and_status_when_disconnected(tmp_path, capsys):
    cfg_path = _write_client_config(tmp_path)
    tok_path = tmp_path / 'tokens' / 'youtube.local.json'
    assert run_status(client_config_path=cfg_path, token_path=tok_path) == 0
    assert 'não conectado' in capsys.readouterr().out

    transport = FakeYouTubeTransport()

    def fake_browser(auth_url):
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(auth_url).query)
        cb = f"{qs['redirect_uri'][0]}?code=CODE_CLI&state={qs['state'][0]}"
        with urllib.request.urlopen(cb, timeout=5):
            pass

    assert run_login(
        client_config_path=cfg_path,
        token_path=tok_path,
        http_request=transport,
        browser_opener=fake_browser,
    ) == 0
    out = capsys.readouterr().out
    assert 'Canal Exemplo Produtividade' in out
    assert 'ya29.' not in out
    assert '1//REFRESH' not in out
