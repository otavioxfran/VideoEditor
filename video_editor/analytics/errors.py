"""Exceções e sanitização de credenciais do módulo de analytics."""
import re


class AnalyticsError(RuntimeError):
    """Erro base do módulo de analytics do YouTube."""


class AnalyticsConfigError(AnalyticsError):
    """Erro de configuração ausente ou inválida."""


class AnalyticsAuthError(AnalyticsError):
    """Erro de autenticação ou autorização OAuth."""


class AnalyticsQuotaError(AnalyticsError):
    """Erro de cota ou limite de requisições da API do YouTube."""


class AnalyticsNetworkError(AnalyticsError):
    """Erro de rede ou falha de comunicação com a API."""


_SENSITIVE_PATTERNS = (
    (re.compile(r'(Bearer\s+)[A-Za-z0-9._\-+/=]+', re.IGNORECASE), r'\1[REDIGIDO]'),
    (
        re.compile(
            r'(["\']?(?:access_token|refresh_token|client_secret|id_token|code_verifier)["\']?\s*[:=]\s*["\']?)[^"\'&\s,}]+',
            re.IGNORECASE,
        ),
        r'\1[REDIGIDO]',
    ),
    (re.compile(r'\bya29\.[A-Za-z0-9._\-]+'), '[REDIGIDO]'),
    (re.compile(r'\b1//[A-Za-z0-9._\-]+'), '[REDIGIDO]'),
)


def redact_secrets(text, extra_secrets=()):
    """Remove tokens e segredos de mensagens de erro ou log."""
    result = str(text or '')
    for secret in extra_secrets:
        if isinstance(secret, str) and len(secret) >= 4:
            result = result.replace(secret, '[REDIGIDO]')
    for pattern, replacement in _SENSITIVE_PATTERNS:
        result = pattern.sub(replacement, result)
    return result
