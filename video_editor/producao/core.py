"""Orquestra a produção: processar → tropeços → exportar → acabar → auditar → thumbs.

O estado de cada vídeo fica em `<out>/<nome>-producao.json`. Na segunda execução
uma etapa concluída é pulada quando a assinatura das entradas (hash do trecho do
SPEC + tamanho/mtime dos arquivos + revisão do edit.json, de `exportar` em diante)
não mudou. `--refazer` força uma etapa; `--ate` para depois dela.

As etapas de GPU (`processar`, `tropecos`, `exportar`) rodam um vídeo por vez, com
`jobs.runtime_lock()`. As etapas finais (`acabar`, `auditar`, `thumbs`) podem rodar
em paralelo entre vídeos, no máximo duas. Nada é publicado e nada usa a rede.
"""
import json
import os
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from video_editor import settings
from video_editor.observabilidade import etapa

from .spec import (
    ETAPAS, ETAPAS_CAUDA, ETAPAS_GPU, ProducaoSpec, SpecError, assinatura_spec,
    load_spec,
)

SCHEMA_ESTADO = 1
LIMITE_PARALELO = 2
# A prévia única é opcional: só roda quando pedida (--ate previa / --refazer previa).
ETAPAS_OPCIONAIS = ('previa',)


def _agora():
    return datetime.now().astimezone().isoformat(timespec='seconds')


@dataclass
class Contexto:
    spec: ProducaoSpec
    out: Path
    jobs_dir: Path
    sem_tropecos: bool = False
    previa: bool = False
    spec_path: str | None = None
    log: object = print
    _jobs: object = field(default=None, init=False, repr=False)
    _exports: object = field(default=None, init=False, repr=False)

    @property
    def jobs(self):
        if self._jobs is None:
            from video_editor.jobs import Jobs
            self._jobs = Jobs(self.jobs_dir, settings.SOURCE_VIDEOS_DIR)
        return self._jobs

    def exports(self):
        if self._exports is None:
            from video_editor.export.service import Exports
            # request(enqueue=False) + execute() não usam o worker.
            self._exports = Exports(self.jobs, None)
        return self._exports


# ---- estado ---------------------------------------------------------------

def caminho_estado(ctx, video):
    return ctx.out / f'{video.nome}-producao.json'


def carregar_estado(ctx, video):
    path = caminho_estado(ctx, video)
    dados = {}
    try:
        valor = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(valor, dict):
            dados = valor
    except (OSError, ValueError):
        dados = {}
    dados.setdefault('schema', SCHEMA_ESTADO)
    dados['nome'] = video.nome
    if not isinstance(dados.get('etapas'), dict):
        dados['etapas'] = {}
    return dados


def salvar_estado(ctx, estado):
    estado['schema'] = SCHEMA_ESTADO
    estado['atualizado_em'] = _agora()
    path = ctx.out / f"{estado['nome']}-producao.json"
    temporario = path.with_name('.' + path.name + '.tmp')
    temporario.write_text(
        json.dumps(estado, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    os.replace(temporario, path)
    return path


def _revisao(ctx, job_id):
    """Revisão atual do edit.json de um job, ou None se o job ainda não existe."""
    if not job_id:
        return None
    caminho = Path(ctx.jobs_dir) / str(job_id) / 'edit.json'
    try:
        valor = json.loads(caminho.read_text(encoding='utf-8'))
        return int(valor['revision'])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _fonte_do_job(ctx, job_id):
    if not job_id:
        return None
    caminho = Path(ctx.jobs_dir) / str(job_id) / 'job.json'
    try:
        valor = json.loads(caminho.read_text(encoding='utf-8'))
        return valor.get('source', {}).get('path')
    except (OSError, ValueError, AttributeError):
        return None


def _assinatura_arquivo(path):
    if not path:
        return None
    try:
        estado = Path(path).stat()
    except OSError:
        return None
    return [estado.st_size, estado.st_mtime_ns]


def _artefato_valor(estado, etapa_nome, chave):
    registro = (estado.get('etapas') or {}).get(etapa_nome) or {}
    return (registro.get('artefatos') or {}).get(chave)


def _artefato(ctx, estado, etapa_nome, chave):
    valor = _artefato_valor(estado, etapa_nome, chave)
    return Path(valor) if valor else None


def _final_do_estado(ctx, video, estado):
    return _artefato(ctx, estado, 'acabar', 'final') or (
        ctx.out / f'{video.nome}-final.mp4'
    )


def _arquivos_da_etapa(ctx, video, estado, nome, job_id):
    """Arquivos cujo tamanho+mtime entram na assinatura desta etapa."""
    caminhos = []
    if nome == 'processar':
        caminhos.append(ctx.spec.caminho_video(video))
    elif nome == 'tropecos':
        caminhos.append(
            ctx.spec.caminho_video(video) or _fonte_do_job(ctx, job_id)
        )
    elif nome == 'exportar':
        caminhos.append(
            ctx.spec.caminho_video(video) or _fonte_do_job(ctx, job_id)
        )
        if job_id:
            caminhos.append(Path(ctx.jobs_dir) / str(job_id) / 'edit.json')
    elif nome == 'acabar':
        caminhos.append(_artefato(ctx, estado, 'exportar', 'export'))
    elif nome == 'auditar':
        caminhos.append(_final_do_estado(ctx, video, estado))
    elif nome == 'thumbs':
        caminhos.append(
            ctx.spec.caminho_camera(video) or _final_do_estado(ctx, video, estado)
        )
    elif nome == 'previa':
        caminhos.append(_final_do_estado(ctx, video, estado))
        if job_id:
            pasta = Path(ctx.jobs_dir) / str(job_id)
            caminhos.append(pasta / 'edit.json')
            for relativo in ('editorial/tropecos.json', 'editorial/sugestoes.json',
                             'editorial/gestos.json'):
                caminhos.append(pasta / relativo)
        caminhos.append(ctx.out / 'auditoria' / f'{video.nome}-auditoria.json')
    assinaturas = {}
    for caminho in caminhos:
        if caminho is None:
            continue
        assinaturas[str(caminho)] = _assinatura_arquivo(caminho)
    return assinaturas


def assinatura_etapa(ctx, video, estado, nome, job_id, revisao):
    dados = dict(
        jobs=str(Path(ctx.jobs_dir)),
        spec=assinatura_spec(ctx.spec, video),
        arquivos=_arquivos_da_etapa(ctx, video, estado, nome, job_id),
    )
    if nome == 'exportar' or nome in ETAPAS_CAUDA or nome in ETAPAS_OPCIONAIS:
        dados['revisao'] = revisao
    return dados


# ---- regras de pulo -------------------------------------------------------

def _motivo_ainda_vale(ctx, video, motivo):
    motivo = motivo or ''
    if motivo.startswith('sem-tropecos'):
        return bool(ctx.sem_tropecos)
    if motivo.startswith('job informado'):
        return bool(video.job)
    if motivo.startswith('etapa opcional'):
        return not bool(getattr(ctx, 'previa', False))
    return True


def pode_pular(ctx, video, nome, registro, assinatura, revisao):
    if not isinstance(registro, dict):
        return False
    if registro.get('status') not in ('ok', 'pulado'):
        return False
    if registro.get('assinatura') != assinatura:
        return False
    if nome == 'exportar' or nome in ETAPAS_CAUDA:
        if registro.get('etapa_revisao') != revisao:
            return False
    if registro.get('status') == 'pulado' and not _motivo_ainda_vale(
        ctx, video, registro.get('motivo')
    ):
        return False
    return True


def _pular_por_regra(ctx, video, nome):
    if nome == 'processar' and video.job:
        return 'job informado no SPEC'
    if nome == 'tropecos' and ctx.sem_tropecos:
        return 'sem-tropecos (--sem-tropecos)'
    if nome == 'previa' and not bool(getattr(ctx, 'previa', False)):
        return 'etapa opcional (use --ate previa)'
    return None


def _mensagem_erro(exc):
    texto = str(exc).strip() or exc.__class__.__name__
    return f'{exc.__class__.__name__}: {texto}'


# ---- uma etapa ------------------------------------------------------------

def executar_etapa(ctx, video, estado, nome, acao, job_id, revisao, refazer):
    registro = estado['etapas'].setdefault(nome, {})
    assinatura = assinatura_etapa(ctx, video, estado, nome, job_id, revisao)
    if nome not in refazer and pode_pular(
        ctx, video, nome, registro, assinatura, revisao
    ):
        ctx.log(
            f"[{video.nome}] {nome}: pulado "
            f"(concluído; entradas e revisão não mudaram)"
        )
        return False
    motivo = _pular_por_regra(ctx, video, nome)
    if motivo:
        registro.update(
            status='pulado', ok=True, erro=None, motivo=motivo, duracao_s=0.0,
            assinatura=assinatura, revisao=revisao, etapa_revisao=revisao,
            atualizado_em=_agora(),
        )
        salvar_estado(ctx, estado)
        ctx.log(f'[{video.nome}] {nome}: pulado ({motivo})')
        return False

    ctx.log(f'[{video.nome}] {nome}: iniciando')
    inicio = time.monotonic()
    try:
        with etapa(f'{video.nome}/{nome}', _diretorio=ctx.out):
            resultado = acao(ctx, video, estado) or {}
    except Exception as exc:  # noqa: BLE001 - o erro vira estado, não interrompe o lote
        duracao = round(time.monotonic() - inicio, 3)
        registro.update(
            status='erro', ok=False, erro=_mensagem_erro(exc), duracao_s=duracao,
            assinatura=assinatura, revisao=revisao, etapa_revisao=revisao,
            atualizado_em=_agora(),
        )
        salvar_estado(ctx, estado)
        ctx.log(f'[{video.nome}] {nome}: erro: {exc}')
        return True

    duracao = round(time.monotonic() - inicio, 3)
    if resultado.get('status') == 'pendente':
        registro.update(
            status='pendente', ok=False, erro=None,
            motivo=resultado.get('motivo'), duracao_s=duracao,
            assinatura=assinatura, revisao=revisao, etapa_revisao=revisao,
            resultado=resultado.get('resultado') or {},
            artefatos=resultado.get('artefatos') or {},
            atualizado_em=_agora(),
        )
        salvar_estado(ctx, estado)
        ctx.log(f"[{video.nome}] {nome}: pendente ({resultado.get('motivo')})")
        return False

    registro.update(
        status='ok', ok=True, erro=None, motivo=resultado.get('motivo'),
        duracao_s=duracao, assinatura=assinatura, revisao=revisao,
        etapa_revisao=revisao,
        resultado=resultado.get('resultado') or {},
        artefatos=resultado.get('artefatos') or {},
        atualizado_em=_agora(),
    )
    if 'final_antes' in resultado:
        registro['final_antes'] = resultado['final_antes']
    if 'final_depois' in resultado:
        registro['final_depois'] = resultado['final_depois']
    if resultado.get('job'):
        estado['job'] = resultado['job']
    if resultado.get('revisao') is not None:
        estado['revisao'] = resultado['revisao']
    elif revisao is not None:
        estado['revisao'] = revisao
    salvar_estado(ctx, estado)
    ctx.log(f'[{video.nome}] {nome}: ok em {duracao:.1f} s')
    return False


# ---- ações padrão ---------------------------------------------------------

def montar_spec_acabamento(ctx, video, job_id):
    """SPEC do acabamento derivado do SPEC de produção (caminho do cartão absoluto)."""
    cartao = ctx.spec.caminho_cartao(video)
    return dict(
        jobs=str(Path(ctx.jobs_dir)),
        videos=[dict(
            nome=video.nome,
            job=str(job_id),
            gancho=[list(trecho) for trecho in video.gancho],
            cartao=str(cartao) if cartao else None,
            desespelhar=[list(trecho) for trecho in video.desespelhar],
            capitulos=[
                {'t': float(capitulo.t), 'titulo': capitulo.titulo}
                for capitulo in video.capitulos
            ],
            whoosh=bool(video.whoosh),
            cor=video.cor,
        )],
    )


def acao_processar(ctx, video, estado):
    from video_editor.automatic import Automatic
    from video_editor.export.service import Exports
    from video_editor.learning.performance import calibration_path, selected_batch
    from video_editor.models import PrepareConfig
    from video_editor.pipeline import Pipeline
    from video_editor.transcription import release_model
    from video_editor.worker import Worker

    source = ctx.spec.caminho_video(video)
    if source is None or not Path(source).is_file():
        raise FileNotFoundError(f'gravação não encontrada: {source}')
    config = PrepareConfig()
    if config.batch_size == 1:
        config.batch_size = selected_batch(
            calibration_path(settings.LOCAL_CONFIG_DIR, config.model), config.model
        )
    config.refine_uncertain = True
    provider = settings.LOCAL_CONFIG_DIR / 'editorial_provider.local.json'
    jobs = ctx.jobs
    worker = Worker()
    try:
        with jobs.runtime_lock():
            job = jobs.create(Path(source).resolve(), config.model_dump(),
                              allow_external=True)
            automatic = Automatic(
                jobs, worker, Pipeline(jobs), Exports(jobs, worker), provider
            )
            automatic.request(
                job['job_id'], dict(send_text=False, export=True, mode='standard')
            )
            worker.queue.join()
    finally:
        worker.close()
        release_model()
    edit = jobs.read(job['job_id'], 'edit.json')
    return dict(
        job=job['job_id'],
        revisao=int(edit['revision']),
        resultado=dict(job_criado=job['job_id']),
        artefatos=dict(job_dir=str(jobs.directory(job['job_id']))),
    )


def acao_tropecos(ctx, video, estado):
    from video_editor.transcription import release_model
    from video_editor.tropecos.cli import executar as executar_tropecos

    job_id = estado.get('job')
    if not job_id:
        raise ValueError('job desconhecido; a etapa processar precisa rodar antes')
    jobs = ctx.jobs
    try:
        with jobs.runtime_lock():
            plano = executar_tropecos(
                job_id, aplicar=True, jobs=jobs, log=ctx.log,
            )
    finally:
        release_model()
    edit = jobs.read(job_id, 'edit.json')
    resumo = plano.get('resumo') or {}
    return dict(
        revisao=int(edit['revision']),
        resultado=dict(
            propostos=resumo.get('propostos'),
            aceitos=resumo.get('aceitos'),
            segundos=resumo.get('segundos'),
        ),
        artefatos=dict(plano=str(jobs.path(job_id, 'editorial/tropecos.json'))),
    )


def _revisao_do_export(item):
    meta = item.get('meta') or {}
    if 'revision' in meta:
        return meta['revision']
    snapshot = Path(item['directory']) / 'snapshot.json'
    try:
        return json.loads(snapshot.read_text(encoding='utf-8')).get('revision')
    except (OSError, ValueError):
        return None


def _zoom_do_export(item):
    """Se o export já gravado saiu com o zoom de ênfase ligado."""
    meta = item.get('meta') or {}
    zoom = meta.get('zoom_enfase')
    if isinstance(zoom, dict) and 'habilitado' in zoom:
        return bool(zoom['habilitado'])
    snapshot = Path(item['directory']) / 'snapshot.json'
    try:
        config = json.loads(snapshot.read_text(encoding='utf-8')).get('config') or {}
    except (OSError, ValueError):
        return False
    return bool(config.get('zoom_enfase')) or bool(
        (config.get('punch_in') or {}).get('zoom_enfase'))


def _zoom_esperado(ctx, video):
    if video.zoom_enfase:
        return True
    try:
        return bool(ctx.exports().current_config().get('zoom_enfase'))
    except Exception:  # leitura de perfil nunca deve impedir a reutilização
        return False


def acao_exportar(ctx, video, estado):
    from video_editor.acabamento.core import exports_completos

    job_id = estado.get('job')
    if not job_id:
        raise ValueError('job desconhecido; a etapa processar precisa rodar antes')
    revisao = _revisao(ctx, job_id)
    if revisao is None:
        raise ValueError(f'{job_id}: edit.json sem revisão')
    jobs = ctx.jobs
    completos = exports_completos(jobs.directory(job_id))
    ultimo = completos[-1] if completos else None
    if (ultimo is not None and _revisao_do_export(ultimo) == revisao
            and _zoom_do_export(ultimo) == _zoom_esperado(ctx, video)):
        destino = Path(ultimo['video'])
        render_id = ultimo['nome']
        reutilizado = True
        meta = ultimo.get('meta') or {}
    else:
        exports = ctx.exports()
        with jobs.runtime_lock():
            # O SPEC liga a ênfase só quando pedido; sem o campo, a configuração
            # do export (perfil do canal) decide.
            extra = dict(zoom_enfase=True) if video.zoom_enfase else None
            solicitado = exports.request(job_id, revisao, enqueue=False, config=extra)
            render_id = solicitado['render_id']
            meta = exports.execute(job_id, render_id) or {}
        destino = jobs.path(job_id, f'exports/{render_id}/video.mp4')
        if not Path(destino).is_file():
            raise RuntimeError(f'export {render_id} terminou sem video.mp4')
        reutilizado = False
    zoom = (meta or {}).get('zoom_enfase') or {}
    return dict(
        revisao=revisao,
        resultado=dict(render_id=render_id, reutilizado=reutilizado,
                       zoom_enfase=zoom),
        artefatos=dict(export=str(destino), render_id=render_id,
                       reutilizado=reutilizado),
    )


def acao_acabar(ctx, video, estado):
    from video_editor import media
    from video_editor.acabamento.cli import run as rodar_acabamento

    job_id = estado.get('job')
    if not job_id:
        raise ValueError('job desconhecido; a etapa processar precisa rodar antes')
    spec = montar_spec_acabamento(ctx, video, job_id)
    pasta = Path(tempfile.mkdtemp(
        prefix=f'.{video.nome}-acabamento-', dir=ctx.out
    ))
    try:
        caminho = pasta / 'acabamento.json'
        caminho.write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
        codigo = rodar_acabamento(str(caminho), only=[video.nome], out=str(ctx.out))
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
    if codigo:
        raise RuntimeError(f'o acabamento terminou com código {codigo}')
    final = ctx.out / f'{video.nome}-final.mp4'
    if not final.is_file():
        raise RuntimeError(f'o acabamento não gerou {final.name}')
    srt = ctx.out / f'{video.nome}.srt'
    capitulos = ctx.out / f'{video.nome}-capitulos.txt'
    resultado = dict(
        fonte=str(_artefato(ctx, estado, 'exportar', 'export') or ''),
        duracao_s=round(float(media.probe(final)['duration']), 3),
        srt=srt.is_file(),
        capitulos=capitulos.is_file(),
    )
    return dict(
        resultado=resultado,
        artefatos=dict(
            final=str(final),
            srt=str(srt) if srt.is_file() else None,
            capitulos=str(capitulos) if capitulos.is_file() else None,
        ),
    )


def ler_contagens(relatorio):
    """Contagens por tipo da tabela `## Resumo` do relatório de auditoria."""
    try:
        linhas = Path(relatorio).read_text(encoding='utf-8').splitlines()
    except OSError:
        return {}
    contagens, dentro = {}, False
    for linha in linhas:
        if linha.startswith('## '):
            if dentro:
                break
            dentro = linha.strip() == '## Resumo'
            continue
        if not dentro or not linha.strip().startswith('|'):
            continue
        celulas = [celula.strip() for celula in linha.strip().strip('|').split('|')]
        if len(celulas) < 2 or set(celulas[0]) <= {'-', ' '}:
            continue
        if celulas[0] == 'Item':
            continue
        contagens[celulas[0]] = celulas[1]
    return contagens


def acao_auditar(ctx, video, estado):
    from video_editor.auditoria.run import auditar
    from video_editor.transcription import release_model

    job_id = estado.get('job')
    if not job_id:
        raise ValueError('job desconhecido; a etapa processar precisa rodar antes')
    final = _final_do_estado(ctx, video, estado)
    if not final.is_file():
        raise FileNotFoundError(f'vídeo final não encontrado: {final}')
    pasta = ctx.out / 'auditoria'
    try:
        destino = auditar(
            video.nome, out=str(pasta), video=str(final), job=str(job_id),
            jobs_dir=str(ctx.jobs_dir), log=ctx.log,
        )
    finally:
        release_model()
    contagens = ler_contagens(destino)
    return dict(
        resultado=dict(contagens=contagens),
        artefatos=dict(relatorio=str(destino), contagens=contagens),
    )


def acao_thumbs(ctx, video, estado):
    from video_editor.thumbs.cli import run_frames

    camera = ctx.spec.caminho_camera(video)
    alvo = camera if camera is not None else _final_do_estado(ctx, video, estado)
    if not Path(alvo).is_file():
        raise FileNotFoundError(f'vídeo para as thumbs não encontrado: {alvo}')
    pasta = ctx.out / f'{video.nome}-thumbs'
    codigo = run_frames(str(alvo), out=str(pasta), fps=2.0, mirror=False, n=24)
    if codigo:
        raise RuntimeError(f'as thumbs terminaram com código {codigo}')
    return dict(artefatos=dict(pasta=str(pasta), alvo=str(alvo)))


def acao_previa(ctx, video, estado):
    """Monta a prévia única opcional depois da auditoria (etapa `previa`)."""
    from video_editor import previa as previa_module

    ordem = next(
        (indice for indice, item in enumerate(ctx.spec.videos) if item.nome == video.nome),
        0,
    )
    dados = previa_module.montar_video(
        ctx.spec, video, destino=ctx.out, origem_out=ctx.out,
        jobs_dir=ctx.jobs_dir, ordem=ordem, log=ctx.log,
    )
    pagina = previa_module.reconstruir_pagina(
        Path(ctx.out) / 'previa',
        spec_path=ctx.spec_path or 'SPEC.json',
    )
    return dict(
        resultado=dict(
            itens=len(dados.get('itens') or []),
            por_tipo={
                tipo: sum(1 for item in dados.get('itens') or [] if item.get('tipo') == tipo)
                for tipo in sorted({item.get('tipo') for item in dados.get('itens') or []})
            },
        ),
        artefatos=dict(html=pagina['html'], itens=pagina['itens']),
    )


ACOES_PADRAO = dict(
    processar=acao_processar,
    tropecos=acao_tropecos,
    exportar=acao_exportar,
    acabar=acao_acabar,
    auditar=acao_auditar,
    thumbs=acao_thumbs,
    previa=acao_previa,
)


# ---- fases ----------------------------------------------------------------

def _indice(nome):
    return ETAPAS.index(nome)


def fase_gpu(ctx, video, estado, limite_idx, refazer, acoes):
    """Etapas que usam GPU, um vídeo por vez. Devolve True se alguma falhou."""
    job_id = estado.get('job') or video.job
    for nome in ETAPAS_GPU:
        if _indice(nome) > limite_idx:
            return False
        revisao = _revisao(ctx, job_id)
        if executar_etapa(
            ctx, video, estado, nome, acoes[nome], job_id, revisao, refazer
        ):
            return True
        job_id = estado.get('job') or job_id
    return False


def fase_cauda(ctx, video, estado, limite_idx, refazer, acoes):
    """Acabar/auditar/thumbs de um vídeo, em sequência. Devolve True se falhou."""
    job_id = estado.get('job') or video.job
    for nome in ETAPAS_CAUDA:
        if _indice(nome) > limite_idx:
            break
        revisao = _revisao(ctx, job_id)
        if executar_etapa(
            ctx, video, estado, nome, acoes[nome], job_id, revisao, refazer
        ):
            return True
    return False


# ---- relatório e resumo ---------------------------------------------------

def _mmss(segundos):
    total = round(max(0.0, float(segundos)) * 10) / 10
    minutos, resto = divmod(total, 60)
    return f'{int(minutos)}:{resto:04.1f}'


def resumo_video(video, estado):
    etapas = estado.get('etapas') or {}
    ok = sum(1 for item in etapas.values() if item.get('status') == 'ok')
    puladas = sum(1 for item in etapas.values() if item.get('status') == 'pulado')
    pendentes = sum(1 for item in etapas.values() if item.get('status') == 'pendente')
    erro = next(
        (nome for nome in ETAPAS
         if (etapas.get(nome) or {}).get('status') == 'erro'),
        None,
    )
    if erro:
        return f'{video.nome}: erro em {erro}'
    duracao = ((etapas.get('acabar') or {}).get('resultado') or {}).get('duracao_s')
    final = _mmss(duracao) if duracao else 'sem final'
    extra = f', {pendentes} pendente(s)' if pendentes else ''
    return f'{video.nome}: {final} · {ok} ok, {puladas} pulada(s){extra}'


def executar(spec_path, only=None, out=None, ate=None, refazer=None,
             sem_tropecos=False, jobs_dir=None, acoes=None, limite=LIMITE_PARALELO,
             log=print):
    """`python cli.py produzir SPEC [--only ...]`. Devolve o código de saída."""
    try:
        spec = load_spec(spec_path)
        videos = spec.select(only)
    except SpecError as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 2
    etapas_validas = set(ETAPAS) | set(ETAPAS_OPCIONAIS)
    if ate is not None and ate not in etapas_validas:
        raise ValueError(f'etapa desconhecida em --ate: {ate}')
    forcadas = set(refazer or ())
    desconhecidas = sorted(forcadas - etapas_validas)
    if desconhecidas:
        raise ValueError('etapa desconhecida em --refazer: ' + ', '.join(desconhecidas))

    destino = spec.caminho_out(out)
    try:
        destino.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f'Erro: não foi possível criar a pasta de saída {destino}: {exc}',
              file=sys.stderr)
        return 1

    ctx = Contexto(
        spec=spec,
        out=destino,
        jobs_dir=Path(jobs_dir).expanduser().resolve() if jobs_dir else spec.jobs_dir(),
        sem_tropecos=bool(sem_tropecos),
        previa=bool(ate == 'previa' or 'previa' in forcadas),
        spec_path=str(Path(spec_path).expanduser().resolve()),
        log=log,
    )
    funcoes = dict(ACOES_PADRAO)
    funcoes.update(acoes or {})
    limite_idx = (len(ETAPAS) if ate == 'previa'
                  else _indice(ate) if ate else len(ETAPAS) - 1)

    estados = {}
    com_erro = []
    esperando_cauda = []
    for video in videos:
        estado = carregar_estado(ctx, video)
        estado['job'] = video.job or estado.get('job')
        estado['revisao'] = _revisao(ctx, estado.get('job'))
        estados[video.nome] = estado
        ctx.log(f'[{video.nome}] produção em {destino}')
        falhou = fase_gpu(ctx, video, estado, limite_idx, forcadas, funcoes)
        salvar_estado(ctx, estado)
        if falhou:
            com_erro.append(video.nome)
        elif limite_idx >= _indice('acabar'):
            esperando_cauda.append(video)

    if esperando_cauda:
        trabalhadores = max(1, min(int(limite), len(esperando_cauda)))
        with ThreadPoolExecutor(max_workers=trabalhadores) as executor:
            futuros = {
                executor.submit(
                    fase_cauda, ctx, video, estados[video.nome], limite_idx,
                    forcadas, funcoes,
                ): video
                for video in esperando_cauda
            }
            for futuro in as_completed(futuros):
                video = futuros[futuro]
                try:
                    falhou = futuro.result()
                except Exception as exc:  # noqa: BLE001
                    falhou = True
                    estados[video.nome].setdefault('etapas', {})['cauda'] = dict(
                        status='erro', ok=False, erro=_mensagem_erro(exc)
                    )
                    ctx.log(f'[{video.nome}] cauda: erro: {exc}')
                salvar_estado(ctx, estados[video.nome])
                if falhou:
                    com_erro.append(video.nome)

    if ctx.previa:
        for video in videos:
            if video.nome in com_erro:
                continue
            estado = estados[video.nome]
            job_id = estado.get('job') or video.job
            falhou = executar_etapa(
                ctx, video, estado, 'previa', funcoes['previa'], job_id,
                _revisao(ctx, job_id), forcadas,
            )
            salvar_estado(ctx, estado)
            if falhou:
                com_erro.append(video.nome)

    from .relatorio import escrever_relatorio
    relatorios = {}
    for video in videos:
        destino_md = escrever_relatorio(video.nome, estados[video.nome], destino)
        relatorios[video.nome] = destino_md
        print(resumo_video(video, estados[video.nome]))
        print(f'  relatório: {destino_md}')
    if com_erro:
        print(
            f'{len(com_erro)} vídeo(s) falharam: ' + ', '.join(dict.fromkeys(com_erro)),
            file=sys.stderr,
        )
        return 1
    return 0
