"""OAuth 2.0 (aplicativo instalado, loopback 127.0.0.1 e PKCE) somente leitura para YouTube."""
import base64
import hashlib
import http.server
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from video_editor.core.atomic_io import safe_atomic_write_json

from .errors import (
    AnalyticsAuthError,
    AnalyticsConfigError,
    AnalyticsNetworkError,
    redact_secrets,
)

READONLY_SCOPES = (
    'https://www.googleapis.com/auth/youtube.readonly',
    'https://www.googleapis.com/auth/yt-analytics.readonly',
)
DEFAULT_AUTH_URI = 'https://accounts.google.com/o/oauth2/v2/auth'
DEFAULT_TOKEN_URI = 'https://oauth2.googleapis.com/token'


def default_client_config_path():
    from video_editor.settings import LOCAL_CONFIG_DIR
    return LOCAL_CONFIG_DIR / 'youtube_oauth.local.json'


def default_token_path():
    from video_editor.settings import DATA_DIR
    return DATA_DIR / 'tokens' / 'youtube.local.json'


def default_analytics_dir():
    return Path.home() / '.video_editor' / 'analytics'


def default_http_request(method, url, headers=None, data=None, timeout=30):
    """Executa uma requisição HTTP via urllib da biblioteca padrão."""
    req = urllib.request.Request(
        url,
        data=data,
        headers=headers or {},
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp else b''
        return exc.code, body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AnalyticsNetworkError(
            f'Falha de rede ao acessar o YouTube/Google: {redact_secrets(exc)}'
        ) from exc


def generate_pkce_pair():
    """Gera (code_verifier, code_challenge) PKCE S256 (RFC 7636)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode('ascii')).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b'=').decode('ascii')
    return verifier, challenge


def load_client_config(path=None):
    """Carrega config/youtube_oauth.local.json para aplicativo instalado."""
    target = Path(path) if path is not None else default_client_config_path()
    if not target.is_file():
        raise AnalyticsConfigError(
            f'Arquivo de cliente OAuth não encontrado: {target}. '
            'Crie um cliente OAuth tipo "App para computador" no Google Cloud '
            'e salve o JSON em config/youtube_oauth.local.json (veja docs/analytics.md).'
        )
    try:
        raw = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise AnalyticsConfigError(
            f'Não foi possível ler {target}: JSON inválido ({exc}).'
        ) from exc
    if not isinstance(raw, dict):
        raise AnalyticsConfigError(f'Formato inválido em {target}: esperado objeto JSON.')

    if 'installed' in raw and isinstance(raw['installed'], dict):
        cfg = raw['installed']
    elif 'web' in raw and 'client_id' not in raw:
        raise AnalyticsConfigError(
            f'O arquivo {target} usa credencial "web". '
            'Crie um cliente do tipo "App para computador" (installed) no Google Cloud.'
        )
    else:
        cfg = raw

    client_id = str(cfg.get('client_id') or '').strip()
    if not client_id:
        raise AnalyticsConfigError(
            f'Campo "client_id" ausente ou vazio em {target}.'
        )
    return {
        'client_id': client_id,
        'client_secret': str(cfg.get('client_secret') or '').strip(),
        'auth_uri': str(cfg.get('auth_uri') or DEFAULT_AUTH_URI).strip(),
        'token_uri': str(cfg.get('token_uri') or DEFAULT_TOKEN_URI).strip(),
    }


def load_tokens(token_path=None):
    """Lê o arquivo de tokens se existir; retorna None se ausente."""
    target = Path(token_path) if token_path is not None else default_token_path()
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise AnalyticsConfigError(
            f'Arquivo de token inválido em {target}. Execute: python cli.py analytics login'
        ) from exc
    if not isinstance(data, dict):
        raise AnalyticsConfigError(
            f'Formato de token inválido em {target}. Execute: python cli.py analytics login'
        )
    return data


def save_tokens(token_data, token_path=None):
    """Salva tokens atomicamente sem expor segredos."""
    target = Path(token_path) if token_path is not None else default_token_path()
    saved = safe_atomic_write_json(
        target, token_data, description='tokens OAuth do YouTube'
    )
    try:
        os.chmod(saved, 0o600)
    except OSError:
        pass
    return saved


def build_auth_url(client_config, redirect_uri, code_challenge, state, scopes=READONLY_SCOPES):
    """Monta a URL de consentimento OAuth 2.0 com escopos somente leitura e PKCE."""
    params = {
        'client_id': client_config['client_id'],
        'redirect_uri': redirect_uri,
        'response_type': 'code',
        'scope': ' '.join(scopes),
        'code_challenge': code_challenge,
        'code_challenge_method': 'S256',
        'state': state,
        'access_type': 'offline',
        'prompt': 'consent',
    }
    return f"{client_config['auth_uri']}?{urllib.parse.urlencode(params)}"


def _extract_oauth_error(body_bytes, secrets_to_redact=()):
    try:
        payload = json.loads(body_bytes.decode('utf-8', errors='replace'))
        err = payload.get('error_description') or payload.get('error') or ''
        if isinstance(err, dict):
            err = err.get('message') or json.dumps(err, ensure_ascii=False)
        return redact_secrets(str(err), secrets_to_redact)
    except ValueError:
        return redact_secrets(
            body_bytes.decode('utf-8', errors='replace')[:200],
            secrets_to_redact,
        )


def _post_token_form(token_uri, form_data, http_request, secrets_to_redact=()):
    encoded = urllib.parse.urlencode(form_data).encode('utf-8')
    headers = {'Content-Type': 'application/x-www-form-urlencoded'}
    try:
        status, body = http_request('POST', token_uri, headers=headers, data=encoded)
    except AnalyticsNetworkError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AnalyticsNetworkError(
            f'Falha de rede ao obter token OAuth: {redact_secrets(exc, secrets_to_redact)}'
        ) from exc

    if status >= 400:
        detail = _extract_oauth_error(body, secrets_to_redact)
        raise AnalyticsAuthError(
            f'Falha na autenticação OAuth (HTTP {status}): {detail or "credenciais recusadas"}.'
        )
    try:
        payload = json.loads(body.decode('utf-8'))
    except ValueError as exc:
        raise AnalyticsAuthError('Resposta de token OAuth inválida (JSON malformado).') from exc
    if not isinstance(payload, dict) or not payload.get('access_token'):
        raise AnalyticsAuthError('Resposta de token OAuth sem access_token.')
    return payload


class _LoopbackServer(http.server.HTTPServer):
    allow_reuse_address = True


def _run_loopback_auth(auth_url_builder, timeout=180, browser_opener=None):
    """Abre servidor HTTP local em 127.0.0.1 para capturar o código OAuth."""
    done = threading.Event()
    result = {'code': None, 'error': None, 'state': None}

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path not in ('/', '/callback'):
                self.send_response(404)
                self.end_headers()
                return
            qs = urllib.parse.parse_qs(parsed.query)
            result['code'] = (qs.get('code') or [None])[0]
            result['error'] = (qs.get('error') or [None])[0]
            result['state'] = (qs.get('state') or [None])[0]

            ok = bool(result['code']) and not result['error']
            self.send_response(200 if ok else 400)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            if ok:
                html = (
                    '<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
                    '<body><h2>Autenticação concluída.</h2>'
                    '<p>Você pode fechar esta aba e voltar ao terminal.</p></body></html>'
                )
            else:
                html = (
                    '<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
                    '<body><h2>Autenticação não concluída.</h2>'
                    '<p>Volte ao terminal para ver os detalhes.</p></body></html>'
                )
            self.wfile.write(html.encode('utf-8'))
            done.set()

        def log_message(self, format, *args):
            # Nunca registrar query strings com ?code= em logs.
            return

    server = _LoopbackServer(('127.0.0.1', 0), CallbackHandler)
    redirect_uri = f'http://127.0.0.1:{server.server_port}/callback'
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
    thread.start()
    try:
        auth_url = auth_url_builder(redirect_uri)
        opener = browser_opener or webbrowser.open
        opener(auth_url)
        if not done.wait(timeout=timeout):
            raise AnalyticsAuthError(
                'Tempo esgotado aguardando o login no navegador. Tente novamente.'
            )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    return result, redirect_uri


class TokenManager:
    """Gerencia acesso e renovação automática do token OAuth sem expor credenciais."""

    def __init__(
        self,
        client_config_path=None,
        token_path=None,
        http_request=None,
        clock=None,
        refresh_margin=60,
    ):
        self.client_config_path = (
            Path(client_config_path) if client_config_path is not None else default_client_config_path()
        )
        self.token_path = Path(token_path) if token_path is not None else default_token_path()
        self.http_request = http_request or default_http_request
        self.clock = clock or time.time
        self.refresh_margin = refresh_margin

    def load_client(self):
        return load_client_config(self.client_config_path)

    def load_tokens(self):
        return load_tokens(self.token_path)

    def get_access_token(self, force_refresh=False):
        tokens = self.load_tokens()
        if not tokens:
            raise AnalyticsAuthError(
                'Não conectado ao YouTube. Execute: python cli.py analytics login'
            )
        access_token = tokens.get('access_token')
        expires_at = float(tokens.get('expires_at') or 0)
        if force_refresh or not access_token or self.clock() >= (expires_at - self.refresh_margin):
            refreshed = self.refresh(tokens=tokens)
            return refreshed['access_token']
        return access_token

    def refresh(self, tokens=None):
        current = tokens if tokens is not None else self.load_tokens()
        if not current or not current.get('refresh_token'):
            raise AnalyticsAuthError(
                'Token expirado e sem refresh_token. Execute: python cli.py analytics login'
            )
        client = self.load_client()
        secrets_list = (
            client.get('client_secret', ''),
            current.get('refresh_token', ''),
            current.get('access_token', ''),
        )
        form = {
            'client_id': client['client_id'],
            'refresh_token': current['refresh_token'],
            'grant_type': 'refresh_token',
        }
        if client.get('client_secret'):
            form['client_secret'] = client['client_secret']

        payload = _post_token_form(
            client['token_uri'], form, self.http_request, secrets_to_redact=secrets_list
        )
        now = float(self.clock())
        expires_in = int(payload.get('expires_in') or 3600)
        updated = {
            'access_token': payload['access_token'],
            'refresh_token': payload.get('refresh_token') or current['refresh_token'],
            'token_type': payload.get('token_type') or current.get('token_type') or 'Bearer',
            'scope': payload.get('scope') or current.get('scope') or ' '.join(READONLY_SCOPES),
            'expires_at': now + expires_in,
            'updated_at': now,
        }
        save_tokens(updated, self.token_path)
        return updated


def login(
    client_config_path=None,
    token_path=None,
    http_request=None,
    browser_opener=None,
    clock=None,
    timeout=180,
    on_url=None,
):
    """Executa o fluxo OAuth 2.0 loopback + PKCE e salva o token em tokens/youtube.local.json."""
    client = load_client_config(client_config_path)
    verifier, challenge = generate_pkce_pair()
    expected_state = secrets.token_urlsafe(24)
    request_fn = http_request or default_http_request
    now_fn = clock or time.time
    target_token_path = Path(token_path) if token_path is not None else default_token_path()

    def _build(redirect_uri):
        url = build_auth_url(client, redirect_uri, challenge, expected_state, READONLY_SCOPES)
        if on_url:
            on_url(url)
        return url

    result, redirect_uri = _run_loopback_auth(
        _build, timeout=timeout, browser_opener=browser_opener
    )

    if result.get('error'):
        raise AnalyticsAuthError(
            f'Autorização negada pelo usuário ou provedor: {redact_secrets(result["error"])}.'
        )
    if result.get('state') != expected_state:
        raise AnalyticsAuthError('Falha de validação OAuth (state divergente).')
    if not result.get('code'):
        raise AnalyticsAuthError('Código de autorização OAuth não recebido.')

    form = {
        'code': result['code'],
        'client_id': client['client_id'],
        'redirect_uri': redirect_uri,
        'grant_type': 'authorization_code',
        'code_verifier': verifier,
    }
    if client.get('client_secret'):
        form['client_secret'] = client['client_secret']

    secrets_list = (client.get('client_secret', ''), result['code'], verifier)
    payload = _post_token_form(
        client['token_uri'], form, request_fn, secrets_to_redact=secrets_list
    )
    now = float(now_fn())
    expires_in = int(payload.get('expires_in') or 3600)
    token_record = {
        'access_token': payload['access_token'],
        'refresh_token': payload.get('refresh_token') or '',
        'token_type': payload.get('token_type') or 'Bearer',
        'scope': payload.get('scope') or ' '.join(READONLY_SCOPES),
        'expires_at': now + expires_in,
        'updated_at': now,
    }
    save_tokens(token_record, target_token_path)
    return {
        'conectado': True,
        'token_path': str(target_token_path),
        'escopos': token_record['scope'].split(),
        'tem_refresh_token': bool(token_record['refresh_token']),
    }
