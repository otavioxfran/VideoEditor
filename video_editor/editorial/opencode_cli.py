"""Texto pelo OpenCode do app desktop: assinatura, nunca API paga.

O prompt inteiro vai por stdin para o ``opencode-cli`` que o app desktop baixa em
``%APPDATA%\\ai.opencode.desktop\\cli\\<versão>\\opencode-cli.exe``. Cada chamada usa
um agente sem nenhuma ferramenta (``permission: {"*": "deny"}``), uma pasta de
trabalho temporária própria e um ambiente sem variáveis sensíveis. A saída é uma
linha JSON por evento; o texto é a soma dos eventos ``type == "text"``.

Erros de executável ausente, limite de uso da assinatura e estouro de tempo sobem
como exceções em português. O prompt nunca entra em log nem na mensagem de erro.
"""
import json
import os
import re
import signal
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

MODELO_PADRAO = 'opencode-go/deepseek-v4.1-flash'
AGENTE = 'editor-video'
TITULO = '[VideoEditor] Sugestões editoriais'
TIMEOUT_PADRAO = 300
ARQUIVO_CONFIG = 'opencode.json'

# O mesmo cuidado do Creator OS: o agente não recebe ferramenta alguma.
CONFIG_OPENCODE = json.dumps(
    {
        '$schema': 'https://opencode.ai/config.json',
        'agent': {
            AGENTE: {
                'mode': 'primary',
                'prompt': (
                    'Você responde apenas com o que a mensagem pedir. '
                    'Não use ferramentas.'
                ),
                'permission': {'*': 'deny'},
            }
        },
    },
    ensure_ascii=False,
    separators=(',', ':'),
)

_VOLTA_RE = re.compile(r'\bresets?\s+in\s+((?:\d+[dhm] ?)+)', re.IGNORECASE)
_VERSION_RE = re.compile(r'\d+')
_FENCE_RE = re.compile(
    r'^```(?:json)?[ \t]*\r?\n(?P<body>.*)\r?\n?```$',
    re.IGNORECASE | re.DOTALL,
)
_SENSIVEIS = ('KEY', 'TOKEN', 'SECRET', 'PASSWORD', 'CREDENTIAL')


class ErroOpenCode(ValueError):
    """Falha conhecida do provedor por assinatura; a mensagem é para o usuário."""


class OpenCodeIndisponivel(ErroOpenCode):
    pass


class OpenCodeLimite(ErroOpenCode):
    pass


class OpenCodeTimeout(ErroOpenCode):
    pass


class OpenCodeFalhou(ErroOpenCode):
    pass


@dataclass(frozen=True)
class ProcessResult:
    """Resultado cru do executável: código de saída e streams de texto."""

    returncode: int
    stdout: str
    stderr: str = ''


def find_opencode_cli(appdata=None):
    """Executável mais novo em ``%APPDATA%\\ai.opencode.desktop\\cli\\*``.

    A escolha é pela versão numérica da pasta (``1.10.0`` vence ``1.9.0``), não
    pela ordem textual. O ``opencode`` do npm não é procurado.
    """
    if appdata is None:
        raw = os.environ.get('APPDATA', '').strip()
        if not raw:
            return None
        appdata = Path(raw)
    root = Path(appdata) / 'ai.opencode.desktop' / 'cli'
    try:
        entries = list(root.iterdir())
    except OSError:
        return None
    candidates = []
    for entry in entries:
        for name in ('opencode-cli.exe', 'opencode-cli'):
            executable = entry / name
            if executable.is_file():
                candidates.append((_version_key(entry.name), entry.name, executable))
                break
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[-1][2]


def _version_key(name):
    return tuple(int(part) for part in _VERSION_RE.findall(name))


def executavel():
    """Caminho explícito por ``VIDEO_EDITOR_OPENCODE_CLI`` ou o mais novo do app."""
    override = os.environ.get('VIDEO_EDITOR_OPENCODE_CLI', '').strip()
    if override:
        path = Path(override)
        if path.is_file():
            return path
    return find_opencode_cli()


def run_process(argv, *, stdin, cwd, env, timeout_s):
    """Executa o CLI sem shell e, no estouro, encerra a árvore de processos."""
    options = {}
    if os.name == 'nt':
        options['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options['start_new_session'] = True
    process = subprocess.Popen(
        list(argv),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(cwd),
        env=env,
        text=True,
        encoding='utf-8',
        errors='replace',
        shell=False,
        **options,
    )
    try:
        stdout, stderr = process.communicate(input=stdin, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _encerrar_arvore(process)
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
        raise
    return ProcessResult(returncode=process.returncode, stdout=stdout or '', stderr=stderr or '')


def _encerrar_arvore(process):
    if os.name == 'nt':
        try:
            subprocess.run(
                ['taskkill', '/F', '/T', '/PID', str(process.pid)],
                check=False,
                shell=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass
        try:
            process.kill()
        except OSError:
            pass
        return
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
    except OSError:
        try:
            process.kill()
        except OSError:
            pass


def ambiente():
    """Ambiente do filho sem chaves, tokens ou configuração local do VideoEditor."""
    limpo = {}
    for chave, valor in os.environ.items():
        nome = chave.upper()
        if nome.startswith('VIDEO_EDITOR_') or any(parte in nome for parte in _SENSIVEIS):
            continue
        limpo[chave] = valor
    return limpo


def _argv(cli, modelo):
    return [
        str(cli), 'run', '--format', 'json', '-m', modelo,
        '--agent', AGENTE, '--archived', '--title', TITULO,
    ]


def gerar(prompt, modelo=MODELO_PADRAO, timeout=TIMEOUT_PADRAO, executor=None):
    """Devolve o texto respondido pelo OpenCode; levanta ``ErroOpenCode`` se falhar.

    O modelo é explícito (sem escolha por ambiente), o prompt vai por stdin e a
    pasta de trabalho temporária é apagada no fim, inclusive depois de erro.
    ``executor`` permite injetar um executor falso nos testes.
    """
    if not isinstance(prompt, str) or not prompt.strip():
        raise ErroOpenCode('Prompt vazio; nada foi enviado ao OpenCode.')
    if not isinstance(modelo, str) or not modelo.strip():
        raise ErroOpenCode('Modelo do OpenCode inválido.')
    try:
        limite = max(.1, float(timeout))
    except (TypeError, ValueError):
        raise ErroOpenCode('Tempo limite inválido para o OpenCode.') from None

    cli = executavel()
    if cli is None:
        raise OpenCodeIndisponivel(
            'OpenCode não encontrado. Instale o app OpenCode no PC, abra uma vez '
            'para baixar o executável e tente de novo.'
        )
    rodar = executor or run_process

    try:
        with tempfile.TemporaryDirectory(
            prefix='video-editor-opencode-', ignore_cleanup_errors=True
        ) as pasta:
            cwd = Path(pasta)
            (cwd / ARQUIVO_CONFIG).write_text(CONFIG_OPENCODE, encoding='utf-8')
            try:
                resultado = rodar(
                    _argv(cli, modelo.strip()),
                    stdin=prompt,
                    cwd=cwd,
                    env=ambiente(),
                    timeout_s=limite,
                )
            except (subprocess.TimeoutExpired, TimeoutError):
                raise OpenCodeTimeout(
                    f'O OpenCode demorou mais de {limite:g} s para responder. '
                    'Tente de novo ou aumente o tempo.'
                ) from None
            except OSError:
                raise OpenCodeIndisponivel(
                    'O OpenCode não abriu. Confirme que o app está instalado e '
                    'que você está com a conta conectada.'
                ) from None
    except OSError:
        raise OpenCodeIndisponivel(
            'Não foi possível preparar a pasta temporária do OpenCode.'
        ) from None

    quando = _limite_atingido(resultado)
    if quando is not None:
        raise OpenCodeLimite(
            'O limite da sua assinatura do OpenCode acabou por enquanto. '
            f'Ele volta sozinho em {quando}. Tente de novo depois disso.'
        )
    if resultado.returncode != 0:
        raise OpenCodeIndisponivel(
            'O OpenCode não respondeu. Abra o OpenCode no PC, confirme que você '
            'está com a conta conectada e tente de novo.'
        )
    texto = _texto_dos_eventos(resultado.stdout)
    if not texto.strip():
        raise OpenCodeFalhou(
            'O OpenCode não devolveu texto. Verifique se o app está aberto e se '
            'a conta está conectada.'
        )
    return _sem_cerca(texto)


def _limite_atingido(resultado):
    """Quando o limite volta; o aviso vem num evento de erro, não no texto do modelo."""
    for linha in [*resultado.stderr.splitlines(), *resultado.stdout.splitlines()]:
        if 'usage limit reached' not in linha.lower():
            continue
        if '"type":"text"' in linha.replace(' ', ''):
            continue
        volta = _VOLTA_RE.search(linha)
        return volta.group(1).strip() if volta else 'algumas horas'
    return None


def _texto_dos_eventos(stdout):
    partes = []
    for linha in stdout.splitlines():
        linha = linha.strip()
        if not linha:
            continue
        try:
            evento = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(evento, dict) or evento.get('type') != 'text':
            continue
        parte = evento.get('part')
        if isinstance(parte, dict) and isinstance(parte.get('text'), str):
            partes.append(parte['text'])
    return ''.join(partes)


def _sem_cerca(texto):
    limpo = texto.strip()
    if not limpo.startswith('```'):
        return texto
    achado = _FENCE_RE.match(limpo)
    return achado.group('body').strip() if achado else texto
