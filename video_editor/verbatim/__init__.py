"""Transcrição literal com o CrisperWhisper, num venv separado.

O venv principal não tem torch e não importa `crisperwhisper`: o trabalho pesado roda num
subprocesso (`worker.py`) apontado para `C:\\Dev\\video-editor\\.venv-crisper`. Quando o
ambiente não existe, quem chama decide cair para o Whisper (`VerbatimIndisponivel`).
"""
import contextlib
import json
import os
import re
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path

from video_editor.settings import BASE_DIR

VERSAO = 1
IDIOMA = 'pt'
MODELOS = ('turbo', 'small', 'medium', 'large')
MODOS = ('verbatim', 'intended')
MOTORES = ('crisper', 'cohere')
MODELO_COHERE = 'cohere-transcribe-2.0'
PRETENDIDO = 'editorial/verbatim-pretendido.json'
SEGUNDA_OPINIAO = 'editorial/segunda-opiniao.json'
WORKER = Path(__file__).with_name('worker.py')
WORKER_COHERE = Path(__file__).with_name('worker_cohere.py')
TIMEOUT = 3600.0

_CACHE = {}


class VerbatimIndisponivel(RuntimeError):
    """O ambiente do CrisperWhisper não está utilizável (venv ausente, CUDA ou worker)."""


def _python():
    """Python do venv do Crisper: variável CRISPER_PYTHON, worktree, depois o projeto principal."""
    escolhido = os.getenv('CRISPER_PYTHON')
    if escolhido:
        return Path(escolhido)
    candidatos = [
        BASE_DIR / '.venv-crisper' / 'Scripts' / 'python.exe',
        BASE_DIR.parent / 'video-editor' / '.venv-crisper' / 'Scripts' / 'python.exe',
    ]
    for candidato in candidatos:
        if candidato.exists():
            return candidato
    return candidatos[0]


def _importa_crisper(python):
    if not Path(python).exists():
        return False
    try:
        processo = subprocess.run([str(python), '-c', 'import crisperwhisper'],
                                  capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False
    return processo.returncode == 0


def disponivel():
    """O venv existe e importa `crisperwhisper`; resultado guardado por processo."""
    python = str(_python())
    if python not in _CACHE:
        _CACHE[python] = _importa_crisper(python)
    return _CACHE[python]


def _extrair_wav(origem, destino, inicio=None, fim=None):
    comando = ['ffmpeg', '-nostdin', '-v', 'error', '-y']
    if inicio is not None and float(inicio) > 0:
        comando += ['-ss', f'{float(inicio):.3f}']
    comando += ['-i', str(origem)]
    if fim is not None:
        duracao = float(fim) - (float(inicio) if inicio is not None else 0.0)
        if duracao <= 0:
            raise VerbatimIndisponivel('Trecho inválido: o fim precisa vir depois do início.')
        comando += ['-t', f'{duracao:.3f}']
    comando += ['-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', str(destino)]
    try:
        subprocess.run(comando, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError) as erro:
        detalhe = getattr(erro, 'stderr', b'') or b''
        if isinstance(detalhe, bytes):
            detalhe = detalhe.decode('utf-8', 'replace')
        raise VerbatimIndisponivel(f'Não foi possível extrair o áudio para a transcrição: {detalhe.strip()}')


# Um worker carrega o modelo inteiro (~4 GB de RAM e ~2 GB de VRAM numa RTX 2060). Dois ao
# mesmo tempo (auditorias de vídeos em paralelo) esgotam a memória e travam a máquina, então
# um trava de arquivo deixa um só rodar por vez em todo o computador.
TRAVA = Path(tempfile.gettempdir()) / 'video-editor-crisperwhisper.lock'


@contextlib.contextmanager
def _um_por_vez(caminho=None, espera=0.5):
    caminho = Path(caminho or TRAVA)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, 'a+b') as arquivo:
        if os.name == 'nt':
            import msvcrt
            arquivo.seek(0)
            while True:
                try:
                    msvcrt.locking(arquivo.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(espera)
            try:
                yield
            finally:
                arquivo.seek(0)
                msvcrt.locking(arquivo.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(arquivo.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(arquivo.fileno(), fcntl.LOCK_UN)


def _chamar_worker(python, pedido, temporario, worker=None, rotulo='CrisperWhisper'):
    with _um_por_vez():
        return _chamar_worker_livre(python, pedido, temporario, worker=worker, rotulo=rotulo)


def _chamar_worker_livre(python, pedido, temporario, worker=None, rotulo='CrisperWhisper'):
    pedido_path = Path(temporario) / 'pedido.json'
    saida_path = Path(temporario) / 'saida.json'
    pedido_path.write_text(json.dumps(pedido, ensure_ascii=False), encoding='utf-8')
    comando = [str(python), str(worker or WORKER), str(pedido_path), str(saida_path)]
    try:
        processo = subprocess.run(comando, capture_output=True, text=True, encoding='utf-8',
                                  errors='replace', timeout=TIMEOUT)
    except subprocess.TimeoutExpired as erro:
        raise VerbatimIndisponivel(f'O {rotulo} demorou demais e foi interrompido.') from erro
    except OSError as erro:
        raise VerbatimIndisponivel(f'Não consegui iniciar o {rotulo}: {erro}') from erro
    if processo.returncode != 0 or not saida_path.exists():
        detalhe = (processo.stderr or processo.stdout or '').strip().splitlines()
        fim = ' | '.join(detalhe[-3:]) if detalhe else 'sem mensagem'
        raise VerbatimIndisponivel(f'O trabalhador do {rotulo} falhou: {fim}')
    try:
        return json.loads(saida_path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as erro:
        raise VerbatimIndisponivel(f'Resposta inválida do {rotulo}: {erro}') from erro


def transcrever_arquivo(caminho, inicio=None, fim=None, modelo='turbo', modo='verbatim',
                        motor='crisper'):
    """Palavras do arquivo (ou do trecho) no relógio do arquivo de entrada."""
    if modo not in MODOS:
        raise ValueError(f'Modo de transcrição inválido: {modo}. Use {", ".join(MODOS)}.')
    if motor not in MOTORES:
        raise ValueError(f'Motor de transcrição inválido: {motor}. Use {", ".join(MOTORES)}.')
    python = _python()
    if not python.exists():
        raise VerbatimIndisponivel(
            f'Ambiente do CrisperWhisper não encontrado em {python}. '
            'Veja docs/verbatim.md para instalar o venv separado.')
    origem = Path(caminho)
    if not origem.exists():
        raise VerbatimIndisponivel(f'Mídia não encontrada para transcrever: {origem}')
    with tempfile.TemporaryDirectory(prefix='verbatim-') as temporario:
        wav = Path(temporario) / 'audio.wav'
        _extrair_wav(origem, wav, inicio, fim)
        if motor == 'cohere':
            pedido = dict(wav=str(wav), idioma=IDIOMA)
            resposta = _chamar_worker(python, pedido, temporario,
                                      worker=WORKER_COHERE, rotulo='Cohere Transcribe 2')
        else:
            pedido = dict(wav=str(wav), modelo=modelo, idioma=IDIOMA, modo=modo)
            resposta = _chamar_worker(python, pedido, temporario)
    palavras = resposta.get('palavras') or []
    deslocamento = float(inicio) if inicio is not None else 0.0
    if deslocamento:
        palavras = [dict(p, s=round(float(p['s']) + deslocamento, 3),
                         e=round(float(p['e']) + deslocamento, 3)) for p in palavras]
    return palavras


def _mesmas_condicoes(dado, fonte, tamanho, mtime, modelo, modo=None):
    try:
        return (dado.get('versao') == VERSAO and dado.get('modelo') == modelo
                and (modo is None or dado.get('modo') == modo)
                and str(dado.get('fonte')) == str(fonte)
                and int(dado.get('fonte_tamanho', -1)) == int(tamanho)
                and abs(float(dado.get('fonte_mtime', 0.0)) - float(mtime)) < 1e-6)
    except (TypeError, ValueError):
        return False


def garantir(jobs, job_id, modelo='turbo', refazer=False):
    """Gera ou reaproveita `jobs/<id>/editorial/verbatim.json` da mídia de origem do job."""
    if modelo not in MODELOS:
        raise ValueError(f'Modelo do CrisperWhisper inválido: {modelo}. Use {", ".join(MODELOS)}.')
    info = jobs.info(job_id)
    fonte = Path(info['source']['path'])
    if not fonte.exists():
        raise VerbatimIndisponivel(f'Mídia de origem do job não encontrada: {fonte}')
    estado = fonte.stat()
    relativo = 'editorial/verbatim.json'
    if not refazer:
        try:
            dado = jobs.read(job_id, relativo)
            if _mesmas_condicoes(dado, fonte, estado.st_size, estado.st_mtime, modelo):
                return dado
        except (OSError, ValueError, KeyError):
            pass
    if not disponivel():
        raise VerbatimIndisponivel(
            'O CrisperWhisper não está disponível neste computador. '
            'Instale o venv separado (docs/verbatim.md) ou use o Whisper.')
    palavras = transcrever_arquivo(fonte, modelo=modelo)
    dado = dict(versao=VERSAO, modelo=modelo, fonte=str(fonte), fonte_tamanho=estado.st_size,
                fonte_mtime=estado.st_mtime, palavras=palavras,
                texto=' '.join(p['w'] for p in palavras))
    jobs.write(job_id, relativo, dado)
    return dado


def garantir_extras(jobs, job_id, refazer=False, log=print):
    """Gera ou reaproveita as transcrições extras dos alertas (pretendido e Cohere).

    Devolve `{'pretendido': 'ok'|'cache'|'erro: ...', 'cohere': ...}`. Falha de um dos
    motores é registrada no log e não impede o outro nem levanta exceção.
    """
    try:
        info = jobs.info(job_id)
        fonte = Path(info['source']['path'])
        if not fonte.exists():
            raise VerbatimIndisponivel(f'Mídia de origem do job não encontrada: {fonte}')
        estado = fonte.stat()
    except Exception as erro:
        log(f'Transcrições extras indisponíveis: {erro}')
        return {'pretendido': f'erro: {erro}', 'cohere': f'erro: {erro}'}

    def gerar(chave, relativo, modelo, modo, motor, guardar_modo):
        try:
            if not refazer:
                try:
                    dado = jobs.read(job_id, relativo)
                    if _mesmas_condicoes(dado, fonte, estado.st_size, estado.st_mtime, modelo,
                                         modo=modo if guardar_modo else None):
                        return 'cache'
                except (OSError, ValueError, KeyError):
                    pass
            if motor == 'cohere':
                palavras = transcrever_arquivo(fonte, modelo=modelo, modo=modo, motor='cohere')
            else:
                palavras = transcrever_arquivo(fonte, modelo=modelo, modo=modo, motor=motor)
            dado = dict(versao=VERSAO, modelo=modelo)
            if guardar_modo:
                dado['modo'] = modo
            dado.update(fonte=str(fonte), fonte_tamanho=estado.st_size,
                        fonte_mtime=estado.st_mtime, palavras=palavras,
                        texto=' '.join(p.get('w', '') for p in palavras))
            jobs.write(job_id, relativo, dado)
            return 'ok'
        except Exception as erro:
            log(f'Falha ao gerar a transcrição extra {chave} ({modelo}): {erro}')
            return f'erro: {erro}'

    resultado = {
        'pretendido': gerar('pretendido', PRETENDIDO, 'turbo', 'intended', 'crisper', True),
        'cohere': gerar('cohere', SEGUNDA_OPINIAO, MODELO_COHERE, 'verbatim', 'cohere', False),
    }
    return resultado


# ---- números falados ----

_UNIDADES = {
    'zero': 0, 'um': 1, 'uma': 1, 'dois': 2, 'duas': 2, 'três': 3, 'tres': 3, 'quatro': 4,
    'cinco': 5, 'seis': 6, 'sete': 7, 'oito': 8, 'nove': 9, 'dez': 10, 'onze': 11, 'doze': 12,
    'treze': 13, 'quatorze': 14, 'catorze': 14, 'quinze': 15, 'dezesseis': 16, 'dezessete': 17,
    'dezoito': 18, 'dezenove': 19, 'vinte': 20, 'trinta': 30, 'quarenta': 40, 'cinquenta': 50,
    'sessenta': 60, 'setenta': 70, 'oitenta': 80, 'noventa': 90, 'cem': 100, 'cento': 100,
    'duzentos': 200, 'duzentas': 200, 'trezentos': 300, 'trezentas': 300, 'quatrocentos': 400,
    'quatrocentas': 400, 'quinhentos': 500, 'quinhentas': 500, 'seiscentos': 600,
    'seiscentas': 600, 'setecentos': 700, 'setecentas': 700, 'oitocentos': 800,
    'oitocentas': 800, 'novecentos': 900, 'novecentas': 900,
}
_MULTIPLICADORES = {
    'mil': 1000, 'milhão': 1000000, 'milhões': 1000000, 'milhao': 1000000,
    'milhoes': 1000000,
}
_DIGITOS = {'zero': '0', 'um': '1', 'uma': '1', 'dois': '2', 'duas': '2', 'três': '3',
            'tres': '3', 'quatro': '4', 'cinco': '5', 'seis': '6', 'sete': '7', 'oito': '8',
            'nove': '9'}
_TOKEN = re.compile(r"[0-9]+(?:[.,][0-9]+)*%?|[A-Za-zÀ-ÿ]+")


def _chave(texto):
    decomposto = unicodedata.normalize('NFKD', texto.lower())
    return ''.join(c for c in decomposto if not unicodedata.combining(c))


def _parse_inteiro(palavras, inicio):
    """Valor do número que começa em `palavras[inicio]` e o índice logo após ele."""
    if inicio >= len(palavras):
        return inicio, None
    chave = _chave(palavras[inicio])
    if chave in _MULTIPLICADORES:
        total, atual, j = float(_MULTIPLICADORES[chave]), 0.0, inicio + 1
    elif chave in _UNIDADES:
        valor = float(_UNIDADES[chave])
        seguinte = _chave(palavras[inicio + 1]) if inicio + 1 < len(palavras) else ''
        if chave in ('um', 'uma') and seguinte not in _MULTIPLICADORES and seguinte not in (
                'virgula', 'vírgula'):
            # "um por cento" é número; "um cara", "uma vez" são artigos.
            if not (seguinte == 'por' and inicio + 2 < len(palavras)
                    and _chave(palavras[inicio + 2]) in ('cento', 'cem')):
                return inicio, None
        total, atual, j = 0.0, valor, inicio + 1
    else:
        return inicio, None
    while j < len(palavras):
        chave = _chave(palavras[j])
        if chave == 'e' and j + 1 < len(palavras) and _chave(palavras[j + 1]) in _UNIDADES:
            atual += _UNIDADES[_chave(palavras[j + 1])]
            j += 2
        elif chave in _UNIDADES and _UNIDADES[chave] < atual and chave not in ('um', 'uma'):
            atual += _UNIDADES[chave]
            j += 1
        elif chave in _MULTIPLICADORES:
            total += max(atual, 1.0) * _MULTIPLICADORES[chave]
            atual = 0.0
            j += 1
            if (j + 1 < len(palavras) and _chave(palavras[j]) == 'e'
                    and _chave(palavras[j + 1]) in _UNIDADES):
                atual = float(_UNIDADES[_chave(palavras[j + 1])])
                j += 2
        else:
            break
    return j, total + atual


def _e_virgula(palavra):
    return _chave(palavra) == 'virgula'


def normalizar_numeros(texto):
    """"trinta e dois por cento" -> "32%", "dois mil" -> "2000", "um vírgula cinco" -> "1,5".

    Regra geral de zero a milhões; texto sem número volta intacto.
    """
    tokens = [(m.start(), m.end(), m.group()) for m in _TOKEN.finditer(texto)]
    trocas = []
    i = 0
    while i < len(tokens):
        palavras, indices = [tokens[i][2]], [i]
        j = i
        while j + 1 < len(tokens) and not texto[tokens[j][1]:tokens[j + 1][0]].strip():
            palavras.append(tokens[j + 1][2])
            indices.append(j + 1)
            j += 1
        fim, valor = _parse_inteiro(palavras, 0)
        if valor is None:
            i += 1
            continue
        percento = False
        if (fim + 1 < len(palavras) and _chave(palavras[fim]) == 'por'
                and _chave(palavras[fim + 1]) in ('cento', 'cem')):
            fim += 2
            percento = True
        decimal = ''
        if fim < len(palavras) and _e_virgula(palavras[fim]):
            digitos, k = [], fim + 1
            while k < len(palavras) and _chave(palavras[k]) in _DIGITOS:
                digitos.append(_DIGITOS[_chave(palavras[k])])
                k += 1
            if digitos:
                decimal = ''.join(digitos)
                fim = k
        if decimal:
            substituicao = f'{int(valor)},{decimal}'
        else:
            substituicao = str(int(round(valor)))
        if percento:
            substituicao += '%'
        ultimo = indices[fim - 1]
        trocas.append((tokens[indices[0]][0], tokens[ultimo][1], substituicao))
        i = ultimo + 1
    if not trocas:
        return texto
    pedacos, anterior = [], 0
    for inicio, fim, substituicao in trocas:
        pedacos.append(texto[anterior:inicio])
        pedacos.append(substituicao)
        anterior = fim
    pedacos.append(texto[anterior:])
    return ''.join(pedacos)
