"""Aplica as decisões tomadas na prévia única.

Cortes e restaurações passam por `editing.mutate` — a mesma API, com
`expected_revision`, que o resto do sistema usa. O resto (auditoria, zoom, cor) fica
registrado em `previa/decisoes.json`; nada é inventado por cima do que o sistema
já sabe fazer.
"""
import json
import os
import re
from pathlib import Path

from video_editor import settings, storage
from video_editor.editing import load_edit, mutate
from video_editor.timeline import build_timeline

CORTES = frozenset({'tropeco', 'sugestao', 'gesto'})
TOLERANCIA = 0.01


class PreviaErro(ValueError):
    pass


def _numero(valor):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _ler_json(caminho):
    try:
        with open(caminho, encoding='utf-8') as arquivo:
            return json.load(arquivo)
    except (OSError, ValueError, TypeError):
        return None


def _escrever_json(caminho, valor):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_name('.' + caminho.name + '.tmp')
    temporario.write_text(
        json.dumps(valor, ensure_ascii=False, indent=2, allow_nan=False),
        encoding='utf-8',
    )
    os.replace(temporario, caminho)
    return caminho


def expandir_numeros(expressao):
    """`1,3,5-8` (ou lista de inteiros) -> [1, 3, 5, 6, 7, 8]."""
    if expressao is None:
        return []
    if isinstance(expressao, (list, tuple, set)):
        partes = list(expressao)
    else:
        partes = re.split(r'[\s,;]+', str(expressao).strip())
    numeros = set()
    for parte in partes:
        if parte in ('', None):
            continue
        texto = str(parte).strip()
        try:
            if '-' in texto:
                inicio, fim = texto.split('-', 1)
                inicio, fim = int(inicio), int(fim)
                if fim < inicio:
                    raise PreviaErro(f'intervalo de números invertido: {texto}')
                numeros.update(range(inicio, fim + 1))
            else:
                numeros.add(int(texto))
        except ValueError:
            raise PreviaErro(f'número inválido: {texto!r}') from None
    return sorted(numeros)


def _selecionar(itens, expressao):
    if not expressao:
        return []
    numeros = expandir_numeros(expressao)
    por_numero = {int(item['n']): item for item in itens}
    faltando = [numero for numero in numeros if numero not in por_numero]
    if faltando:
        raise PreviaErro(
            'números que não existem nesta prévia: '
            + ', '.join(str(numero) for numero in faltando)
        )
    return [por_numero[numero] for numero in numeros]


def _intervalo(item):
    inicio = _numero(item.get('inicio_fonte'))
    fim = _numero(item.get('fim_fonte'))
    if inicio is None or fim is None or fim <= inicio:
        raise PreviaErro(f"item {item.get('n')} não tem trecho válido na gravação")
    return inicio, fim


def _sobrepoe(keeps, inicio, fim):
    return any(inicio < b - TOLERANCIA and fim > a + TOLERANCIA for a, b in keeps)


def _coberto(keeps, inicio, fim):
    coberto = sum(max(0.0, min(fim, b) - max(inicio, a)) for a, b in keeps)
    return coberto >= (fim - inicio) - TOLERANCIA


def _keeps(jobs, job_id):
    job, edit, _transcript = load_edit(jobs, job_id)
    timeline = build_timeline(
        job['media']['duration'], edit['cuts'], job['media'].get('fps')
    )
    return [(float(keep['source_start']), float(keep['source_end']))
            for keep in timeline['keeps']]


def _mutar(jobs, job_id, revisao, action, inicio, fim, label):
    resultado = mutate(jobs, job_id, dict(
        expected_revision=revisao, action=action,
        start=float(inicio), end=float(fim), label=label,
    ))
    return int(resultado['edit']['revision'])


def aplicar_cortes(jobs, job_id, revisao, aprovados, desfeitos, log=print):
    """Aplica/restaura cortes na ordem segura: devolve primeiro, corta depois."""
    alterou = False
    registros = []
    for item in desfeitos:
        if item.get('tipo') not in CORTES:
            continue
        inicio, fim = _intervalo(item)
        keeps = _keeps(jobs, job_id)
        if _coberto(keeps, inicio, fim):
            registros.append(dict(n=item['n'], resultado='já estava devolvido'))
            continue
        revisao = _mutar(
            jobs, job_id, revisao, 'restore', inicio, fim,
            f"prévia #{item['n']}: desfazer {item.get('tipo')}",
        )
        alterou = True
        registros.append(dict(n=item['n'], resultado='trecho devolvido'))
        log(f"#{item['n']} {item.get('tipo')}: trecho {inicio:.2f}–{fim:.2f}s devolvido")

    for item in aprovados:
        if item.get('tipo') not in CORTES:
            continue
        inicio, fim = _intervalo(item)
        keeps = _keeps(jobs, job_id)
        if not _sobrepoe(keeps, inicio, fim):
            registros.append(dict(n=item['n'], resultado='já estava cortado'))
            continue
        revisao = _mutar(
            jobs, job_id, revisao, 'cut', inicio, fim,
            f"prévia #{item['n']}: {item.get('tipo')}",
        )
        alterou = True
        registros.append(dict(n=item['n'], resultado='cortado'))
        log(f"#{item['n']} {item.get('tipo')}: corta {inicio:.2f}–{fim:.2f}s")
    return revisao, alterou, registros


def _registrar(previa_dir, nome, registros):
    if not registros:
        return
    caminho = Path(previa_dir) / 'decisoes.json'
    dados = _ler_json(caminho)
    if not isinstance(dados, dict):
        dados = dict(schema=1, videos={})
    videos = dados.setdefault('videos', {})
    lista = videos.setdefault(nome, [])
    lista.extend(registros)
    dados['atualizado_em'] = storage.now()
    _escrever_json(caminho, dados)


def aplicar(spec, video, itens=None, desfazer=None, *, out=None, jobs_dir=None,
            jobs=None, log=print):
    """Aplica as decisões da prévia de um vídeo e diz o que refazer."""
    previa_dir = Path(out or spec.caminho_out()) / 'previa'
    dados = _ler_json(previa_dir / 'itens.json')
    if not isinstance(dados, dict):
        raise PreviaErro(
            f"prévia não encontrada em {previa_dir}; rode "
            f'`python cli.py previa montar` primeiro.'
        )
    videos = dados.get('videos') or {}
    video_dados = videos.get(video) if isinstance(videos, dict) else None
    if not isinstance(video_dados, dict):
        disponiveis = ', '.join(sorted(videos)) if isinstance(videos, dict) else ''
        raise PreviaErro(
            f'vídeo {video!r} não está nesta prévia'
            + (f'. Disponíveis: {disponiveis}' if disponiveis else '')
        )
    if not itens and not desfazer:
        raise PreviaErro('informe --itens e/ou --desfazer com os números da prévia')

    todos = list(video_dados.get('itens') or [])
    aprovados = _selecionar(todos, itens)
    desfeitos = _selecionar(todos, desfazer)
    repetidos = {item['n'] for item in aprovados} & {item['n'] for item in desfeitos}
    if repetidos:
        raise PreviaErro(
            'os mesmos números não podem ser aprovados e desfeitos: '
            + ', '.join(str(numero) for numero in sorted(repetidos))
        )

    job_id = video_dados.get('job')
    jobs_obj = jobs
    if any(item.get('tipo') in CORTES for item in aprovados + desfeitos) and not job_id:
        raise PreviaErro('este vídeo não tem job: não há edição para cortar')
    if job_id and jobs_obj is None:
        from video_editor.jobs import Jobs
        raiz = Path(jobs_dir or spec.jobs_dir())
        jobs_obj = Jobs(raiz, settings.SOURCE_VIDEOS_DIR)

    revisao = None
    aviso = None
    if jobs_obj is not None and job_id:
        _job, edit, _transcript = load_edit(jobs_obj, job_id)
        revisao = int(edit['revision'])
        if (video_dados.get('revisao') is not None
                and int(video_dados['revisao']) != revisao):
            aviso = (
                f"a prévia foi montada na revisão {video_dados['revisao']} e a "
                f'edição está na {revisao}; cada item é conferido no estado atual'
            )
            log(f'Aviso: {aviso}')

    alterou_cortes = False
    registros = []
    if jobs_obj is not None and job_id:
        revisao, alterou_cortes, registros = aplicar_cortes(
            jobs_obj, job_id, revisao, aprovados, desfeitos, log=log,
        )

    for item in aprovados + desfeitos:
        if item.get('tipo') in CORTES:
            continue
        registros.append(dict(
            n=item['n'], tipo=item.get('tipo'),
            decisao='aplicar' if item in aprovados else 'desfazer',
            resultado='registrado (sem ação automática)',
            em=storage.now(),
        ))
    _registrar(previa_dir, video, registros)

    if alterou_cortes:
        etapas = ['exportar', 'acabar', 'auditar', 'previa']
    else:
        etapas = []

    return dict(
        video=video,
        revisao_antes=video_dados.get('revisao'),
        revisao_depois=revisao,
        aviso=aviso,
        aprovados=[item['n'] for item in aprovados],
        desfeitos=[item['n'] for item in desfeitos],
        alterou_cortes=alterou_cortes,
        registros=registros,
        etapas=etapas,
    )
