"""Aplica as decisões tomadas na prévia única.

Cortes e restaurações passam por `editing.mutate` — a mesma API, com
`expected_revision`, que o resto do sistema usa. Imagens aprovadas/recusadas são
movidas no plano `<nome>-imagens.json`. O resto (auditoria, zoom, cor) fica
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
CAMADAS = frozenset({'imagem', 'card'})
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


def _chave(item):
    dados = item.get('dados') or {}
    inicio = _numero(dados.get('inicio', item.get('final_t')))
    fim = _numero(dados.get('fim'))
    return (
        round(inicio, 3) if inicio is not None else None,
        round(fim, 3) if fim is not None else None,
        str(dados.get('kind') or ''),
        str(dados.get('termo') or dados.get('frase') or '').strip().lower(),
    )


def _mesma_entrada(entrada, chave):
    inicio = _numero(entrada.get('inicio', entrada.get('start')))
    fim = _numero(entrada.get('fim', entrada.get('end')))
    return (
        (chave[0] is None or inicio is None or abs(inicio - chave[0]) <= TOLERANCIA)
        and (chave[1] is None or fim is None or abs(fim - chave[1]) <= TOLERANCIA)
        and (not chave[2] or str(entrada.get('kind') or '') == chave[2])
        and (not chave[3] or str(
            entrada.get('termo') or entrada.get('frase') or ''
        ).strip().lower() == chave[3])
    )


def _camada(entrada, tipo):
    inicio = _numero(entrada.get('inicio', entrada.get('start')))
    fim = _numero(entrada.get('fim', entrada.get('end')))
    termo = str(entrada.get('termo') or entrada.get('frase') or '')
    kind = str(entrada.get('kind') or '')
    if kind == 'banner':
        return dict(start=inicio, end=fim, first=termo, second='')
    return dict(
        start=inicio, end=fim,
        image=entrada.get('arquivo') or '',
        mode='fill' if kind == 'cover' else 'contain',
        webcam_rect=None, sound='none',
    )


def _remover_camada(plano, entrada):
    inicio = _numero(entrada.get('inicio'))
    fim = _numero(entrada.get('fim'))
    arquivo = Path(str(entrada.get('arquivo') or '')).name.lower()
    termo = str(entrada.get('termo') or entrada.get('frase') or '').strip().lower()
    for chave in ('overlays', 'banners'):
        lista = plano.get(chave)
        if not isinstance(lista, list):
            continue
        restantes = []
        for camada in lista:
            mesmo_tempo = (
                abs(float(camada.get('start') or 0) - (inicio or 0)) <= TOLERANCIA
                and abs(float(camada.get('end') or 0) - (fim or 0)) <= TOLERANCIA
            )
            mesmo_arquivo = (
                not arquivo or Path(str(camada.get('image') or '')).name.lower() == arquivo
            )
            mesmo_termo = (
                chave != 'banners' or not termo
                or str(camada.get('first') or '').strip().lower() == termo
            )
            if mesmo_tempo and mesmo_arquivo and mesmo_termo:
                continue
            restantes.append(camada)
        plano[chave] = restantes


def _sincronizar_sugestao(jobs, job_id, sugestao_id, aprovado, log=print):
    if not jobs or not job_id or not sugestao_id:
        return False
    caminho = jobs.path(job_id, 'finishing/suggestions.json')
    documento = _ler_json(caminho)
    if not isinstance(documento, dict):
        return False
    item = next((valor for valor in documento.get('items') or []
                 if valor.get('id') == sugestao_id), None)
    if item is None:
        return False
    item['status'] = 'accepted' if aprovado else 'rejected'
    documento['revision'] = int(documento.get('revision') or 0) + 1
    jobs.write(job_id, 'finishing/suggestions.json', documento)
    log(f"  sugestão de imagem {sugestao_id}: {item['status']}")
    return True


def aplicar_imagens(video, aprovados, desfeitos, *, jobs=None, log=print):
    """Move aprovações/recusas no plano `<nome>-imagens.json`."""
    itens = [item for item in (aprovados + desfeitos)
             if item.get('tipo') in CAMADAS]
    if not itens:
        return False, []
    caminho = video.get('imagens_plano')
    if not caminho:
        raise PreviaErro('esta prévia não achou o plano de imagens da produção')
    plano = _ler_json(caminho)
    if not isinstance(plano, dict):
        raise PreviaErro(f'plano de imagens ilegível: {caminho}')

    alterou = False
    registros = []
    decisoes = plano.setdefault('decisoes', [])
    for item in aprovados:
        if item.get('tipo') not in CAMADAS:
            continue
        chave = _chave(item)
        entrada = None
        for lista in ('para_revisar', 'descartadas'):
            valores = plano.get(lista)
            if not isinstance(valores, list):
                continue
            for candidato in valores:
                if isinstance(candidato, dict) and _mesma_entrada(candidato, chave):
                    entrada = candidato
                    valores.remove(candidato)
                    break
            if entrada is not None:
                break
        if entrada is None:
            ja_aplicada = any(
                isinstance(candidato, dict) and _mesma_entrada(candidato, chave)
                for candidato in plano.get('aplicadas') or []
            )
            registros.append(dict(
                n=item['n'],
                resultado='já estava aplicado' if ja_aplicada
                else 'não está mais no plano',
            ))
            continue
        plano.setdefault('aplicadas', []).append(entrada)
        plano.setdefault('overlays' if str(entrada.get('kind')) != 'banner' else 'banners',
                         []).append(_camada(entrada, item.get('tipo')))
        decisoes.append(dict(n=item['n'], tipo=item.get('tipo'), decisao='aplicar',
                             inicio=entrada.get('inicio'), fim=entrada.get('fim'),
                             em=storage.now()))
        _sincronizar_sugestao(
            jobs, video.get('job'), (item.get('dados') or {}).get('sugestao_id'),
            True, log=log,
        )
        alterou = True
        registros.append(dict(n=item['n'], resultado='aprovada no plano'))
        log(f"#{item['n']} {item.get('tipo')}: aprovada no plano de imagens")

    for item in desfeitos:
        if item.get('tipo') not in CAMADAS:
            continue
        chave = _chave(item)
        entrada = None
        for candidato in plano.get('aplicadas') or []:
            if isinstance(candidato, dict) and _mesma_entrada(candidato, chave):
                entrada = candidato
                plano['aplicadas'].remove(candidato)
                break
        if entrada is None:
            registros.append(dict(n=item['n'], resultado='não está mais aplicado'))
            continue
        plano.setdefault('descartadas', []).append(entrada)
        _remover_camada(plano, entrada)
        decisoes.append(dict(n=item['n'], tipo=item.get('tipo'), decisao='descartar',
                             inicio=entrada.get('inicio'), fim=entrada.get('fim'),
                             em=storage.now()))
        _sincronizar_sugestao(
            jobs, video.get('job'), (item.get('dados') or {}).get('sugestao_id'),
            False, log=log,
        )
        alterou = True
        registros.append(dict(n=item['n'], resultado='recusada no plano'))
        log(f"#{item['n']} {item.get('tipo')}: recusada no plano de imagens")

    if alterou:
        _escrever_json(caminho, plano)
    return alterou, registros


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

    alterou_imagens, registros_imagens = aplicar_imagens(
        video_dados, aprovados, desfeitos, jobs=jobs_obj, log=log,
    )
    registros.extend(registros_imagens)

    for item in aprovados + desfeitos:
        if item.get('tipo') in CORTES or item.get('tipo') in CAMADAS:
            continue
        registros.append(dict(
            n=item['n'], tipo=item.get('tipo'),
            decisao='aplicar' if item in aprovados else 'desfazer',
            resultado='registrado (sem ação automática)',
            em=storage.now(),
        ))
    _registrar(previa_dir, video, registros)

    if alterou_cortes:
        etapas = ['exportar', 'acabar', 'imagens', 'auditar', 'previa']
    elif alterou_imagens:
        etapas = ['imagens', 'auditar', 'previa']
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
        alterou_imagens=alterou_imagens,
        registros=registros,
        etapas=etapas,
    )
