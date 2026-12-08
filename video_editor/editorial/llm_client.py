"""Exactly one optional provider. No environmental key autodetection or paid fallback.

The default approved path is the OpenCode desktop subscription: text goes from stdin
to a tool-less agent, and the API key never exists. The legacy free Gemini provider is
still accepted when the existing configuration names it. The choice comes from the
``editorial_provider`` configuration (``provider`` field) and may be forced with
``VIDEO_EDITOR_EDITORIAL=opencode`` / ``VIDEO_EDITOR_EDITORIAL=gemini-free``.
"""
import json
import os
import time
from pathlib import Path
from video_editor import storage

OPENCODE = 'opencode'
GEMINI = 'gemini-free'
OPENCODE_MODEL = 'opencode-go/deepseek-v4.1-flash'

# Free-tier text models, newest first (checked against the API on 2026-10-27).
FREE_MODELS = ('gemini-3.5-flash', 'gemini-flash-latest', 'gemini-flash-lite-latest')
# Saved configurations may still name these; they fall through to FREE_MODELS.
RETIRED_MODELS = ('gemini-2.5-flash', 'gemini-2.5-flash-lite')
TRANSIENT = (404, 429, 500, 502, 503, 504)
# Long editorial prompts take 30-60 s on the flash model; 30 s cut them off with a 504.
REQUEST_TIMEOUT_MS = 120_000
COOLDOWN_SECONDS = 300
QUOTA_WAIT_SECONDS = 30
MAX_PROMPT_CHARS = 500000
_COOLDOWN = {}


class ManualFallback(ValueError):
    pass


def _normalizar(nome):
    nome = str(nome or '').strip().lower().replace('_', '-')
    if nome in ('gemini', 'gemini-free', 'google'):
        return GEMINI
    if nome in ('opencode', 'opencode-cli'):
        return OPENCODE
    return nome


def provider_escolhido(config_path=None, provider=None):
    """Provider efetivo: parâmetro > ``VIDEO_EDITOR_EDITORIAL`` > configuração.

    Sem arquivo de configuração não há provider (falha explícita, nunca uma chamada
    de rede por adivinhação). Com arquivo e sem o campo ``provider``, o padrão novo é
    o OpenCode.
    """
    forcado = provider if provider is not None else os.environ.get('VIDEO_EDITOR_EDITORIAL')
    forcado = str(forcado or '').strip()
    if forcado:
        return _normalizar(forcado)
    path = Path(config_path) if config_path else None
    if path is None or not path.exists():
        return None
    try:
        config = storage.read(path)
    except (ValueError, OSError):
        return 'invalid_configuration'
    if not isinstance(config, dict):
        return 'invalid_configuration'
    nome = str(config.get('provider') or '').strip()
    return _normalizar(nome) if nome else OPENCODE


# Compatibility name for callers that only want to inspect the choice.
provider = provider_escolhido


def cache_signature(config_path):
    """Only non-secret settings participate in the response identity."""
    path = Path(config_path) if config_path else None
    escolhido = provider_escolhido(path)
    if escolhido is None:
        return dict(provider='unconfigured')
    if escolhido == 'invalid_configuration':
        return dict(provider='invalid_configuration')
    config = {}
    if path is not None and path.exists():
        try:
            valor = storage.read(path)
            config = valor if isinstance(valor, dict) else {}
        except (ValueError, OSError):
            return dict(provider='invalid_configuration')
    value = {k: config.get(k) for k in ('enabled', 'free_tier_confirmed')}
    value['provider'] = escolhido
    value['model'] = (
        OPENCODE_MODEL if escolhido == OPENCODE else config.get('model')
    )
    return value


def generate(config_path, prompt, provider=None):
    escolhido = provider_escolhido(config_path, provider)
    if escolhido is None:
        raise ManualFallback('Provider não configurado. Copie o prompt local.')
    if escolhido == 'invalid_configuration':
        raise ManualFallback('Configuração do provider inválida. Copie o prompt local.')
    if escolhido == OPENCODE:
        return _generate_opencode(prompt)
    if escolhido == GEMINI:
        return _generate_gemini(config_path, prompt)
    raise ManualFallback(
        f'Provider editorial desconhecido ({escolhido}). Use opencode ou gemini-free.'
    )


def _validar_prompt(prompt):
    if not isinstance(prompt, str) or len(prompt) > MAX_PROMPT_CHARS:
        raise ManualFallback('Pacote textual muito grande; use exportação manual.')


def _generate_opencode(prompt):
    _validar_prompt(prompt)
    from video_editor.editorial import opencode_cli
    try:
        text = opencode_cli.gerar(prompt)
    except opencode_cli.ErroOpenCode as error:
        raise ManualFallback(str(error)) from None
    except Exception:
        # Never stringify unexpected exceptions: they may carry credentials or text.
        raise ManualFallback(
            'OpenCode indisponível ou resposta inválida. Verifique o app e tente de novo.'
        ) from None
    try:
        return _load_json(text)
    except _BadJson:
        raise ManualFallback(
            'Resposta inválida do OpenCode. Limpeza local mantida.'
        ) from None


def _generate_gemini(config_path, prompt):
    path = Path(config_path)
    if not path.exists():
        raise ManualFallback('Provider não configurado. Copie o prompt local.')
    config = storage.read(path)
    if config.get('enabled') is not True or not config.get('api_key'):
        raise ManualFallback('Provider desabilitado. Copie o prompt local.')
    if config.get('free_tier_confirmed') is not True:
        raise ManualFallback('Confirme uma chave sem faturamento no arquivo de configuração.')
    _validar_prompt(prompt)
    # Model is explicit: no provider/model selection based on ambient environment.
    model = config.get('model')
    if model not in FREE_MODELS + RETIRED_MODELS:
        raise ManualFallback('Configure um modelo com tier gratuito suportado.')
    # Google retires free-tier models over time (404), overloads them (503), lets big
    # prompts run past the deadline (504) and rate-limits each model separately (429).
    # Each model in this short free list gets one try with the same key, a model that just
    # failed is skipped for a few minutes, and one bounded wait follows when every model
    # was rate-limited: never an unbounded wait, never a paid tier.
    chain = [m for m in [model] + list(FREE_MODELS) if m not in RETIRED_MODELS]
    chain = list(dict.fromkeys(chain))
    healthy = [m for m in chain if _COOLDOWN.get(m, 0) <= time.monotonic()]
    order = healthy + [m for m in chain if m not in healthy]
    for attempt in range(2):
        limited = False
        for candidate in order:
            try:
                return _call(config['api_key'], candidate, prompt)
            except _BadJson:
                raise ManualFallback(
                    'Resposta inválida do provider. Limpeza local mantida.') from None
            except Exception as error:
                # Never stringify SDK exceptions: credentials or transcript can be present.
                code = getattr(error, 'code', None)
                if code in TRANSIENT:
                    _COOLDOWN[candidate] = time.monotonic() + COOLDOWN_SECONDS
                    limited = limited or code == 429
                    continue
                raise ManualFallback(
                    'API indisponível, sem quota ou resposta inválida. Limpeza local mantida.'
                ) from None
        if not limited or attempt:
            break
        time.sleep(QUOTA_WAIT_SECONDS)
    # Quota failures do not cause an unbounded wait or a paid fallback.
    raise ManualFallback('API indisponível, sem quota ou resposta inválida. Limpeza local mantida.')


class _BadJson(ValueError):
    pass


def _load_json(text):
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        pass
    if isinstance(text, str):
        limpo = text.strip()
        if limpo.startswith('```') and limpo.endswith('```'):
            linhas = limpo.splitlines()
            if len(linhas) >= 2:
                try:
                    return json.loads('\n'.join(linhas[1:-1]))
                except ValueError:
                    pass
    raise _BadJson()


def _call(api_key, model, prompt):
    from google import genai
    with genai.Client(api_key=api_key, vertexai=False,
                      http_options={'timeout': REQUEST_TIMEOUT_MS, 'retry_options': {'attempts': 1}}) as client:
        result = client.models.generate_content(model=model, contents=prompt,
            config={'response_mime_type': 'application/json', 'temperature': .2, 'max_output_tokens': 16384})
    try:
        return json.loads(result.text)
    except (TypeError, ValueError):
        raise _BadJson() from None
