"""Métricas leves por etapa: tempo de parede, CPU, memória e um JSONL por job.

Uso:

    with etapa('transcrição', job_id):
        transcrever(...)

    @etapa('análise', job_id)
    def analisar(...):
        ...

Cada linha gravada tem ``etapa``, ``inicio``, ``seg``, ``cpu_seg``, ``mem_mb``,
``ok``, ``erro`` e ``extra`` (mais ``run``, que agrupa as etapas de uma mesma
execução). A gravação é sempre best-effort: uma falha de disco nunca derruba a
etapa medida. Etapas aninhadas viram ``pai/filho``.

Sem ``job_id`` as métricas vão para ``~/.video_editor/metricas.jsonl``. A CLI
``python cli.py desempenho`` lê esses arquivos e também o histórico que já
existe em ``job.json`` (timings) e ``exports/*/export.json``.
"""
import json
import sys
import threading
import time
import uuid
from contextlib import ContextDecorator
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from video_editor.settings import JOBS_DIR

try:  # opcional: não está no venv atual, mas mede RSS quando estiver
    import psutil
except ImportError:  # pragma: no cover - depende do ambiente
    psutil = None
try:  # POSIX (no Windows não existe)
    import resource
except ImportError:  # pragma: no cover - depende do ambiente
    resource = None
try:  # memória Python, disponível em qualquer plataforma
    import tracemalloc
except ImportError:  # pragma: no cover - depende do ambiente
    tracemalloc = None

ARQUIVO = 'metricas.jsonl'
SEM_JOB = Path.home() / '.video_editor' / ARQUIVO
# Duas etapas de topo com menos de dois minutos entre si fazem parte da mesma
# execução; repetir o mesmo nome (novo export, novo reel) abre outra execução.
JANELA_RUN_SEG = 120.0
_MAIS_ANTIGO = datetime.min.replace(tzinfo=timezone.utc)
_MAIS_NOVO = datetime.max.replace(tzinfo=timezone.utc)

_ESCRITA = threading.Lock()
_RUNS = {}
_RUNS_LOCK = threading.Lock()
_PILHA = ContextVar('video_editor_metricas', default=())
_MAPA_TIMINGS = (
    ('media', 'mídia'),
    ('audio', 'áudio'),
    ('asr', 'transcrição'),
    ('activity_wait', 'atividade'),
    ('preview', 'prévia'),
    ('analysis', 'análise'),
)


def _caminho(job_id=None, diretorio=None):
    if diretorio is not None:
        return Path(diretorio) / ARQUIVO
    if job_id:
        return Path(JOBS_DIR) / str(job_id) / ARQUIVO
    return SEM_JOB


def _chave(job_id=None, diretorio=None):
    if diretorio is not None:
        return str(Path(diretorio))
    return str(job_id or '')


def _agora():
    return datetime.now().astimezone().isoformat(timespec='milliseconds')


def _iniciar_memoria():
    """Devolve uma marca para `_memoria_mb`, sem instalar nada."""
    if psutil is not None:
        try:
            return 'psutil', psutil.Process().memory_info().rss
        except Exception:  # pragma: no cover - psutil pode negar acesso
            pass
    if resource is not None:
        return 'resource', None
    if tracemalloc is not None:
        if not tracemalloc.is_tracing():
            try:
                tracemalloc.start()
                return 'tracemalloc_novo', None
            except Exception:  # pragma: no cover - raro, mas nunca derruba
                return None, None
        return 'tracemalloc', None
    return None, None


def _memoria_mb(marca):
    tipo, base = marca
    try:
        if tipo == 'psutil':
            rss = psutil.Process().memory_info().rss
            return round(max(base or 0, rss) / 1048576.0, 1)
        if tipo == 'resource':
            valor = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            # Linux informa KiB; macOS informa bytes.
            return round(valor / 1048576.0 if sys.platform == 'darwin' else valor / 1024.0, 1)
        if tipo in ('tracemalloc', 'tracemalloc_novo'):
            _, pico = tracemalloc.get_traced_memory()
            if tipo == 'tracemalloc_novo':
                tracemalloc.stop()
            return round(pico / 1048576.0, 1)
    except Exception:  # pragma: no cover - medição é opcional
        pass
    return None


def _novo_run(chave, nome):
    agora = time.monotonic()
    with _RUNS_LOCK:
        estado = _RUNS.get(chave)
        if (estado is None or agora - estado['fim'] > JANELA_RUN_SEG
                or nome in estado['nomes']):
            estado = {'run': uuid.uuid4().hex[:12], 'nomes': set(), 'fim': agora}
            _RUNS[chave] = estado
        estado['nomes'].add(nome)
        estado['fim'] = agora
        return estado['run']


def _finalizar_run(chave, run):
    with _RUNS_LOCK:
        estado = _RUNS.get(chave)
        if estado is not None and estado['run'] == run:
            estado['fim'] = time.monotonic()


def novo_run(job_id=None, diretorio=None):
    """Fecha a execução corrente deste job: a próxima etapa de topo abre outra."""
    with _RUNS_LOCK:
        _RUNS.pop(_chave(job_id, diretorio), None)


def _serializavel(valor):
    try:
        json.dumps(valor, allow_nan=False)
        return valor
    except (TypeError, ValueError):
        return repr(valor)


def _gravar(caminho, linha):
    """Anexa uma linha; qualquer falha (disco, permissão, valor estranho) é ignorada."""
    try:
        caminho = Path(caminho)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        try:
            texto = json.dumps(linha, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            linha = dict(linha,
                         extra={str(k): _serializavel(v) for k, v in (linha.get('extra') or {}).items()},
                         mem_mb=None)
            texto = json.dumps(linha, ensure_ascii=False, allow_nan=False, default=str)
        with _ESCRITA:
            with open(caminho, 'a', encoding='utf-8') as arquivo:
                arquivo.write(texto + '\n')
        return True
    except Exception:
        return False


class _Etapa(ContextDecorator):
    def __init__(self, nome, job_id=None, diretorio=None, extra=None):
        self.nome = str(nome)
        self.job_id = job_id
        self.diretorio = diretorio
        self.extra = dict(extra or {})

    def _recreate_cm(self):
        return _Etapa(self.nome, self.job_id, self.diretorio, self.extra)

    def __enter__(self):
        chave = _chave(self.job_id, self.diretorio)
        pilha = _PILHA.get()
        pai = pilha[-1] if pilha else None
        if pai is not None and pai['chave'] == chave:
            caminho = f"{pai['caminho']}/{self.nome}"
            run, arquivo = pai['run'], pai['arquivo']
        else:
            caminho = self.nome
            run = _novo_run(chave, self.nome)
            arquivo = _caminho(self.job_id, self.diretorio)
        self._estado = dict(chave=chave, caminho=caminho, run=run, arquivo=arquivo,
                            inicio=_agora())
        self._token = _PILHA.set(pilha + (self._estado,))
        self._t0 = time.perf_counter()
        self._cpu0 = time.process_time()
        self._mem = _iniciar_memoria()
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            seg = max(0.0, time.perf_counter() - self._t0)
            cpu = max(0.0, time.process_time() - self._cpu0)
            linha = dict(
                etapa=self._estado['caminho'],
                inicio=self._estado['inicio'],
                seg=round(seg, 6),
                cpu_seg=round(cpu, 6),
                mem_mb=_memoria_mb(self._mem),
                ok=exc_type is None,
                erro=(f'{exc_type.__name__}: {exc}'[:500] if exc_type is not None else None),
                extra=dict(self.extra, run=self._estado['run']),
            )
            _gravar(self._estado['arquivo'], linha)
            _finalizar_run(self._estado['chave'], self._estado['run'])
        except Exception:
            # Medir nunca pode trocar o resultado da etapa.
            pass
        finally:
            try:
                _PILHA.reset(self._token)
            except (ValueError, RuntimeError):  # contexto diferente (thread)
                pass
        return False


def etapa(nome, job_id=None, _diretorio=None, **extra):
    """Context manager e decorador que mede uma etapa e grava uma linha JSON.

    ``_diretorio`` é reservado para chamadas internas: grava no diretório do job
    mesmo quando o workspace não é o ``JOBS_DIR`` padrão (testes e ferramentas).
    Os demais ``**extra`` viram o campo ``extra`` da linha.
    """
    return _Etapa(nome, job_id=job_id, diretorio=_diretorio, extra=extra)


# ---- leitura e agregação -------------------------------------------------

def _data(valor):
    try:
        return datetime.fromisoformat(str(valor).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None


def ler_metricas(caminho):
    """Linhas válidas de um metricas.jsonl; arquivo ausente ou linha torta é ignorada."""
    linhas = []
    try:
        with open(caminho, encoding='utf-8') as arquivo:
            for texto in arquivo:
                try:
                    linha = json.loads(texto)
                except (TypeError, ValueError):
                    continue
                if not isinstance(linha, dict) or not linha.get('etapa'):
                    continue
                if _data(linha.get('inicio')) is None:
                    continue
                linhas.append(linha)
    except OSError:
        pass
    return linhas


def _run_da_linha(linha):
    extra = linha.get('extra') or {}
    return str(linha.get('run') or extra.get('run') or '')


def _runs_metricas(job_dir):
    linhas = ler_metricas(Path(job_dir) / ARQUIVO)
    runs = {}
    for indice, linha in enumerate(linhas):
        run = _run_da_linha(linha)
        if not run:
            # Linhas antigas sem `run`: abre uma execução nova quando o nome
            # repete ou quando há um intervalo grande entre as linhas.
            anterior = runs.get('_ultima')
            if (anterior is None or linha['etapa'] == anterior.get('_nome')
                    or _intervalo(anterior['inicio'], linha['inicio']) > JANELA_RUN_SEG):
                run = f'auto-{indice}'
            else:
                run = anterior['run']
        if run == '_ultima':
            run = f'auto-{indice}'
        entrada = runs.setdefault(run, dict(run=run, inicio=linha['inicio'],
                                            etapas=[], origem='métricas'))
        entrada['etapas'].append(linha)
        entrada['_nome'] = linha['etapa']
        runs['_ultima'] = entrada
        if (_data(linha['inicio']) or _MAIS_NOVO) < (_data(entrada['inicio']) or _MAIS_NOVO):
            entrada['inicio'] = linha['inicio']
    runs.pop('_ultima', None)
    return list(runs.values())


def _intervalo(primeiro, segundo):
    a, b = _data(primeiro), _data(segundo)
    if a is None or b is None:
        return 0.0
    return abs((b - a).total_seconds())


def _runs_historico(job_dir, metricas):
    """Converte os logs que já existiam (job.json e export.json) em execuções."""
    job_dir = Path(job_dir)
    runs = []
    try:
        info = json.loads((job_dir / 'job.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        info = {}
    render_ids = {str((linha.get('extra') or {}).get('render_id'))
                  for linha in metricas if (linha.get('extra') or {}).get('render_id')}
    for registro in sorted((job_dir / 'exports').glob('*/export.json')) if (job_dir / 'exports').is_dir() else []:
        try:
            meta = json.loads(registro.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if meta.get('state') != 'complete':
            continue
        if str(meta.get('render_id')) in render_ids:
            continue
        inicio = meta.get('created_at')
        fim = meta.get('completed_at')
        if _data(inicio) is None or _data(fim) is None:
            continue
        seg = max(0.0, (_data(fim) - _data(inicio)).total_seconds())
        runs.append(dict(run=f"export:{meta.get('render_id')}", inicio=inicio,
                         origem='export.json',
                         etapas=[dict(etapa='export', inicio=inicio, seg=seg,
                                      cpu_seg=None, mem_mb=None, ok=True, erro=None,
                                      extra=dict(render_id=meta.get('render_id'),
                                                 revision=meta.get('revision'),
                                                 render_batches=meta.get('render_batches')))]))
    timings = info.get('timings') or {}
    etapas = [dict(etapa=nome, inicio=info.get('updated_at') or info.get('created_at'),
                   seg=float(timings[chave]), cpu_seg=None, mem_mb=None, ok=True,
                   erro=None, extra={})
              for chave, nome in _MAPA_TIMINGS
              if isinstance(timings.get(chave), (int, float)) and timings[chave] >= 0]
    if etapas and _data(etapas[0]['inicio']) is not None:
        runs.append(dict(run='preparo:' + str(info.get('updated_at') or info.get('created_at')),
                         inicio=etapas[0]['inicio'], origem='job.json', etapas=etapas))
    return runs


def _agregar(run):
    grupos = {}
    for linha in run.get('etapas') or []:
        nome = str(linha.get('etapa'))
        grupo = grupos.setdefault(nome, dict(etapa=nome, seg=0.0, cpu_seg=0.0,
                                             mem_mb=None, n=0, ok=True, erro=None))
        grupo['seg'] += float(linha.get('seg') or 0)
        if linha.get('cpu_seg') is not None:
            grupo['cpu_seg'] += float(linha.get('cpu_seg') or 0)
        if linha.get('mem_mb') is not None:
            grupo['mem_mb'] = max(grupo['mem_mb'] or 0.0, float(linha['mem_mb']))
        grupo['n'] += 1
        if not linha.get('ok', True):
            grupo['ok'] = False
            grupo['erro'] = grupo['erro'] or linha.get('erro')
    return [grupos[nome] for nome in sorted(grupos)]


def _total_processamento(etapas):
    topo = sum(e['seg'] for e in etapas if '/' not in e['etapa'])
    if topo:
        return topo
    filhos = {e['etapa'] for e in etapas}
    folhas = [e for e in etapas
              if not any(outra != e['etapa'] and outra.startswith(e['etapa'] + '/')
                         for outra in filhos)]
    return sum(e['seg'] for e in folhas)


def _texto_comparacao(etapa_nome, seg, mediana, quantidade):
    if mediana <= 0:
        return None
    variacao = (seg - mediana) / mediana * 100.0
    if abs(variacao) < 0.5:
        situacao = 'igual à mediana'
    elif variacao < 0:
        situacao = f'{abs(variacao):.0f}% mais rápido que a mediana'
    else:
        situacao = f'{variacao:.0f}% mais lento que a mediana'
    return (f'{etapa_nome} {seg:.0f} s, {situacao} '
            f'({mediana:.0f} s, {quantidade} run(s))')


def _resumo_job(job_id, job_dir):
    job_dir = Path(job_dir)
    try:
        info = json.loads((job_dir / 'job.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        info = {}
    metricas = ler_metricas(job_dir / ARQUIVO)
    runs = _runs_metricas(job_dir) + _runs_historico(job_dir, metricas)
    runs.sort(key=lambda item: _data(item.get('inicio')) or _MAIS_ANTIGO)
    resumo = dict(job_id=job_id, nome=info.get('name') or job_id,
                  duracao_video=(info.get('media') or {}).get('duration'),
                  sem_metricas=not runs)
    if not runs:
        return resumo
    ultimo = runs[-1]
    etapas = _agregar(ultimo)
    anteriores = runs[:-1]
    comparacoes = []
    for item in etapas:
        valores = [e['seg'] for run in anteriores for e in _agregar(run)
                   if e['etapa'] == item['etapa']]
        if not valores:
            continue
        mediana = median(valores)
        comparacoes.append(dict(etapa=item['etapa'], seg=item['seg'],
                                mediana=mediana, runs=len(valores),
                                texto=_texto_comparacao(item['etapa'], item['seg'],
                                                        mediana, len(valores))))
    nomes = {item['etapa'] for item in etapas}
    folhas = [item for item in etapas
              if not any(outra != item['etapa'] and outra.startswith(item['etapa'] + '/')
                         for outra in nomes)]
    mais_lenta = max(folhas or etapas, key=lambda item: item['seg'])
    processamento = _total_processamento(etapas)
    duracao = resumo['duracao_video']
    por_minuto = (processamento / (float(duracao) / 60.0)
                  if duracao and float(duracao) > 0 else None)
    resumo.update(run=ultimo.get('run'), inicio=ultimo.get('inicio'),
                  origem=ultimo.get('origem'), etapas=etapas,
                  mais_lenta=dict(etapa=mais_lenta['etapa'], seg=mais_lenta['seg']),
                  comparacoes=[item for item in comparacoes if item['texto']],
                  processamento_seg=processamento, seg_por_minuto=por_minuto,
                  runs_anteriores=len(anteriores))
    return resumo


def relatorio(jobs_dir=None, job_id=None, ultimos=None):
    """Resumo do último run de cada job (ou de um job), sem escrever nada."""
    raiz = Path(jobs_dir if jobs_dir is not None else JOBS_DIR)
    diretorios = []
    if job_id:
        candidato = raiz / str(job_id)
        if candidato.is_dir():
            diretorios.append(candidato)
    elif raiz.is_dir():
        diretorios = [item for item in raiz.iterdir()
                      if item.is_dir() and (item / 'job.json').is_file()
                      and not item.is_symlink()]
    jobs = [_resumo_job(item.name, item) for item in diretorios]
    jobs.sort(key=lambda item: _data(item.get('inicio')) or _MAIS_ANTIGO, reverse=True)
    if not job_id and ultimos:
        jobs = jobs[:max(0, int(ultimos))]
    return dict(gerado_em=_agora(), jobs=jobs)


def _formatar_segundos(valor):
    return '—' if valor is None else f'{valor:.1f} s'


def _formatar_memoria(valor):
    return '—' if valor is None else f'{valor:.1f} MB'


def texto(valor):
    """Tabela em português do Brasil, pronta para o terminal."""
    linhas = []
    jobs = valor.get('jobs') or []
    if not jobs:
        return 'Nenhuma métrica de desempenho encontrada.'
    for job in jobs:
        inicio = _data(job.get('inicio'))
        quando = inicio.astimezone().strftime('%d/%m/%Y %H:%M') if inicio else 'sem métricas'
        linhas.append(f"{job['job_id']} — {job['nome']} — último run {quando}")
        if job.get('sem_metricas'):
            linhas.append('  sem métricas nem histórico para este job')
            linhas.append('')
            continue
        if job.get('duracao_video'):
            minutos = float(job['duracao_video']) / 60.0
            linhas.append(f'  vídeo: {minutos:.1f} min ({float(job["duracao_video"]):.0f} s)')
        linhas.append(f"  {'etapa':<34} {'seg':>10} {'cpu':>10} {'mem':>11}")
        for item in job.get('etapas') or []:
            nome = item['etapa']
            if item['n'] > 1:
                nome = f"{nome} ({item['n']}x)"
            cpu = '—' if not item.get('cpu_seg') else f"{item['cpu_seg']:.1f} s"
            linhas.append(f"  {nome:<34} {item['seg']:>9.1f}s {cpu:>10} "
                          f"{_formatar_memoria(item.get('mem_mb')):>11}")
        mais = job.get('mais_lenta') or {}
        if mais:
            linhas.append(f"  mais lenta: {mais['etapa']} ({mais['seg']:.1f} s)")
        if job.get('seg_por_minuto') is not None:
            linhas.append(f"  processamento: {job['seg_por_minuto']:.1f} s por minuto de vídeo")
        for comparacao in job.get('comparacoes') or []:
            linhas.append(f"  {comparacao['texto']}")
        linhas.append('')
    return '\n'.join(linhas).rstrip()
