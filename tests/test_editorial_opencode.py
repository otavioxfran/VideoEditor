import json
import subprocess
from pathlib import Path

import pytest

from video_editor import storage
from video_editor.editorial import llm_client, opencode_cli


class _Chamada:
    def __init__(self, argv, stdin, cwd, env, timeout_s, config):
        self.argv = argv
        self.stdin = stdin
        self.cwd = cwd
        self.env = env
        self.timeout_s = timeout_s
        self.config = config


class _Executor:
    """Executor falso: registra a chamada e devolve (ou levanta) o resultado."""

    def __init__(self, *resultados):
        self._resultados = list(resultados)
        self.calls = []

    def __call__(self, argv, *, stdin, cwd, env, timeout_s):
        config_path = Path(cwd) / 'opencode.json'
        config = json.loads(config_path.read_text(encoding='utf-8')) if config_path.is_file() else None
        self.calls.append(_Chamada(list(argv), stdin, Path(cwd), dict(env), timeout_s, config))
        resultado = self._resultados.pop(0)
        if isinstance(resultado, Exception):
            raise resultado
        return resultado


def _eventos(texto):
    linhas = [
        json.dumps({'type': 'step_start', 'part': {'type': 'step-start'}}),
        json.dumps({'type': 'text', 'part': {'type': 'text', 'text': texto}}),
        json.dumps({'type': 'step_finish', 'part': {'type': 'step_finish'}}),
    ]
    return '\n'.join(linhas) + '\n'


@pytest.fixture
def cli(tmp_path, monkeypatch):
    executavel = tmp_path / 'opencode-cli.exe'
    executavel.write_bytes(b'')
    monkeypatch.setattr(opencode_cli, 'find_opencode_cli', lambda appdata=None: executavel)
    monkeypatch.setattr(opencode_cli, 'run_process', _Executor())
    return executavel


def test_prompt_goes_through_stdin_with_tool_less_agent(cli, monkeypatch):
    executor = _Executor(opencode_cli.ProcessResult(0, _eventos('{"sugestoes":[]}')))
    monkeypatch.setattr(opencode_cli, 'run_process', executor)

    texto = opencode_cli.gerar('prompt confidencial')

    chamada = executor.calls[0]
    assert chamada.argv == [
        str(cli), 'run', '--format', 'json', '-m',
        'opencode-go/deepseek-v4.1-flash', '--agent', 'editor-video',
        '--archived', '--title', '[VideoEditor] Sugestões editoriais',
    ]
    assert chamada.stdin == 'prompt confidencial'
    assert chamada.timeout_s == 300
    assert chamada.config['agent']['editor-video']['mode'] == 'primary'
    assert chamada.config['agent']['editor-video']['permission'] == {'*': 'deny'}
    assert texto == '{"sugestoes":[]}'


def test_model_and_timeout_are_explicit(cli, monkeypatch):
    executor = _Executor(opencode_cli.ProcessResult(0, _eventos('ok')))
    monkeypatch.setattr(opencode_cli, 'run_process', executor)

    opencode_cli.gerar('oi', modelo='opencode-go/outro', timeout=42)

    chamada = executor.calls[0]
    assert chamada.argv[chamada.argv.index('-m') + 1] == 'opencode-go/outro'
    assert chamada.timeout_s == 42


def test_events_are_read_as_one_text_and_code_fence_is_removed(cli, monkeypatch):
    saida = _eventos('```json\n{"ok": true}\n```')
    executor = _Executor(opencode_cli.ProcessResult(0, saida))
    monkeypatch.setattr(opencode_cli, 'run_process', executor)

    assert opencode_cli.gerar('oi') == '{"ok": true}'


def test_sensitive_environment_is_not_passed_to_the_child(cli, monkeypatch):
    monkeypatch.setenv('VIDEO_EDITOR_EDITORIAL', 'opencode')
    monkeypatch.setenv('OPENAI_API_KEY', 'segredo-openai')
    monkeypatch.setenv('GEMINI_API_KEY', 'segredo-gemini')
    monkeypatch.setenv('MEU_TOKEN', 'segredo-token')
    monkeypatch.setenv('MARCADOR_OK', 'sim')
    executor = _Executor(opencode_cli.ProcessResult(0, _eventos('ok')))
    monkeypatch.setattr(opencode_cli, 'run_process', executor)

    opencode_cli.gerar('oi')

    env = executor.calls[0].env
    assert env['MARCADOR_OK'] == 'sim'
    assert not any(chave.startswith('VIDEO_EDITOR_') for chave in env)
    assert not any(
        'KEY' in chave or 'TOKEN' in chave or 'SECRET' in chave for chave in env
    )


def test_missing_executable_has_a_clear_message_without_the_prompt(monkeypatch):
    monkeypatch.setattr(opencode_cli, 'find_opencode_cli', lambda appdata=None: None)
    monkeypatch.delenv('VIDEO_EDITOR_OPENCODE_CLI', raising=False)

    with pytest.raises(opencode_cli.OpenCodeIndisponivel) as erro:
        opencode_cli.gerar('trecho secreto da gravação')

    assert 'OpenCode' in str(erro.value) and 'app' in str(erro.value)
    assert 'trecho secreto' not in str(erro.value)


def test_usage_limit_says_when_it_comes_back(cli, monkeypatch):
    erro = '{"type":"error","message":"5-hour usage limit reached. It resets in 2h 40m."}'
    executor = _Executor(opencode_cli.ProcessResult(1, erro))
    monkeypatch.setattr(opencode_cli, 'run_process', executor)

    with pytest.raises(opencode_cli.OpenCodeLimite, match='2h 40m'):
        opencode_cli.gerar('prompt')

    assert len(executor.calls) == 1


def test_timeout_is_reported(cli, monkeypatch):
    executor = _Executor(subprocess.TimeoutExpired(cmd='opencode-cli', timeout=5))
    monkeypatch.setattr(opencode_cli, 'run_process', executor)

    with pytest.raises(opencode_cli.OpenCodeTimeout, match='demorou'):
        opencode_cli.gerar('prompt', timeout=5)


def test_empty_or_non_json_output_is_reported(cli, monkeypatch):
    executor = _Executor(opencode_cli.ProcessResult(0, 'isto não é um evento JSON\n'))
    monkeypatch.setattr(opencode_cli, 'run_process', executor)

    with pytest.raises(opencode_cli.OpenCodeFalhou, match='não devolveu texto'):
        opencode_cli.gerar('prompt')


def test_newest_executable_is_chosen_by_numeric_version(tmp_path):
    raiz = tmp_path / 'ai.opencode.desktop' / 'cli'
    for versao in ('1.9.0', '1.10.0', '1.2.3'):
        pasta = raiz / versao
        pasta.mkdir(parents=True)
        (pasta / 'opencode-cli.exe').write_bytes(b'')

    assert opencode_cli.find_opencode_cli(appdata=tmp_path) == raiz / '1.10.0' / 'opencode-cli.exe'


def test_missing_executable_is_none(tmp_path):
    assert opencode_cli.find_opencode_cli(appdata=tmp_path) is None


def _config(tmp_path, **valores):
    path = tmp_path / 'provider.json'
    storage.write(path, dict(**valores))
    return path


def test_configuration_can_select_opencode(tmp_path, monkeypatch):
    monkeypatch.delenv('VIDEO_EDITOR_EDITORIAL', raising=False)
    path = _config(tmp_path, provider='opencode')
    chamadas = []

    def gerar(prompt):
        chamadas.append(prompt)
        return '{"sugestoes": []}'

    monkeypatch.setattr(opencode_cli, 'gerar', gerar)
    monkeypatch.setattr(llm_client, '_call', lambda *args: pytest.fail('Gemini não deveria ser usado'))

    assert llm_client.generate(path, 'só texto') == {'sugestoes': []}
    assert chamadas == ['só texto']


def test_environment_override_has_priority_over_gemini_config(tmp_path, monkeypatch):
    monkeypatch.setenv('VIDEO_EDITOR_EDITORIAL', 'opencode')
    path = _config(
        tmp_path, enabled=True, provider='gemini-free', api_key='chave',
        free_tier_confirmed=True, model='gemini-3.5-flash',
    )
    monkeypatch.setattr(opencode_cli, 'gerar', lambda prompt: '{"ok": true}')
    monkeypatch.setattr(llm_client, '_call', lambda *args: pytest.fail('Gemini não deveria ser usado'))

    assert llm_client.generate(path, 'oi') == {'ok': True}


def test_config_without_provider_uses_the_new_default(tmp_path, monkeypatch):
    monkeypatch.delenv('VIDEO_EDITOR_EDITORIAL', raising=False)
    path = _config(tmp_path, enabled=False)
    monkeypatch.setattr(opencode_cli, 'gerar', lambda prompt: '{"ok": true}')

    assert llm_client.generate(path, 'oi') == {'ok': True}


def test_missing_config_still_fails_without_calling_opencode(tmp_path, monkeypatch):
    monkeypatch.delenv('VIDEO_EDITOR_EDITORIAL', raising=False)

    def proibido(*args):
        pytest.fail('OpenCode não deveria ser chamado sem configuração')

    monkeypatch.setattr(opencode_cli, 'gerar', proibido)

    with pytest.raises(llm_client.ManualFallback, match='não configurado'):
        llm_client.generate(tmp_path / 'nao-existe.json', 'só texto')


def test_invalid_json_from_opencode_falls_back(tmp_path, monkeypatch):
    monkeypatch.setenv('VIDEO_EDITOR_EDITORIAL', 'opencode')
    monkeypatch.setattr(opencode_cli, 'gerar', lambda prompt: 'não é JSON')

    with pytest.raises(llm_client.ManualFallback, match='Resposta inválida'):
        llm_client.generate(tmp_path / 'nao-existe.json', 'só texto')


def test_opencode_errors_become_manual_fallback_without_leaking_prompt(tmp_path, monkeypatch):
    monkeypatch.setenv('VIDEO_EDITOR_EDITORIAL', 'opencode')

    def falhar(prompt):
        raise opencode_cli.OpenCodeIndisponivel('O OpenCode não respondeu.')

    monkeypatch.setattr(opencode_cli, 'gerar', falhar)

    with pytest.raises(llm_client.ManualFallback) as erro:
        llm_client.generate(tmp_path / 'nao-existe.json', 'trecho confidencial')

    assert 'OpenCode' in str(erro.value)
    assert 'trecho confidencial' not in str(erro.value)
