"""Coleta as decisões de um vídeo da produção num formato só, para a prévia.

Cada fonte é opcional: um job sem `editorial/gestos.json`, uma produção sem plano de
imagens ou uma auditoria que não gerou JSON apenas não contribuem com itens. O que
importa é que a prévia continue de pé e que cada item diga de onde veio, qual trecho
ele muda e qual é a ação padrão (`aplicar` quando já está no vídeo, `nao_aplicar`
quando ainda é uma sugestão).
"""
import json
from pathlib import Path

from video_editor.timeline import build_timeline, source_to_output

# Ordem só para desempate; a prévia é cronológica.
TIPOS = (
    'tropeco', 'sugestao', 'gesto', 'imagem', 'card', 'texto', 'zoom',
    'auditoria', 'cor',
)
_ORDEM_TIPO = {tipo: indice for indice, tipo in enumerate(TIPOS)}

# Um item é considerado já cortado quando nenhum keep encosta no trecho.
SOBREPOSICAO_MINIMA = 0.01


def _ler_json(caminho):
    try:
        with open(caminho, encoding='utf-8') as arquivo:
            return json.load(arquivo)
    except (OSError, ValueError, TypeError):
        return None


def _numero(valor):
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if numero == numero and abs(numero) != float('inf') else None


def _intervalo(inicio, fim):
    inicio, fim = _numero(inicio), _numero(fim)
    if inicio is None or fim is None or fim <= inicio:
        return None
    return inicio, fim


def _sobrepoe(keeps, inicio, fim):
    return any(inicio < float(fim_keep) - SOBREPOSICAO_MINIMA
               and fim > float(inicio_keep) + SOBREPOSICAO_MINIMA
               for inicio_keep, fim_keep in keeps)


def _fora_dos_keeps(keeps, inicio, fim):
    return not _sobrepoe(keeps, inicio, fim)


def _lista(valor, chaves):
    """Aceita lista solta, objeto único ou um objeto com a lista dentro."""
    if isinstance(valor, list):
        return [item for item in valor if isinstance(item, dict)]
    if not isinstance(valor, dict):
        return []
    for chave in chaves:
        if isinstance(valor.get(chave), list):
            return [item for item in valor[chave] if isinstance(item, dict)]
    if _intervalo(valor.get('inicio', valor.get('start')), valor.get('fim', valor.get('end'))):
        return [valor]
    return []


def _carregar_job(video, jobs_dir, estado):
    """Job, edição, transcrição e timeline — tudo tolerante a arquivos ausentes."""
    job_id = getattr(video, 'job', None) or (estado or {}).get('job')
    dados = dict(job_id=job_id, job_dir=None, revisao=None, duracao=None,
                 keeps=[], timeline=None, origem=None, job=None, edit=None,
                 transcript=None, fonte=video.video)
    if not job_id:
        return dados
    pasta = Path(jobs_dir) / str(job_id)
    dados['job_dir'] = pasta
    job = _ler_json(pasta / 'job.json')
    dados['job'] = job if isinstance(job, dict) else None
    if isinstance(job, dict):
        dados['origem'] = (job.get('source') or {}).get('path') or video.video
        media = job.get('media') or {}
        dados['duracao'] = _numero(media.get('duration'))
        dados['fps'] = _numero(media.get('fps'))
    edit = _ler_json(pasta / 'edit.json')
    dados['edit'] = edit if isinstance(edit, dict) else None
    dados['transcript'] = _ler_json(pasta / 'transcript.json')
    if isinstance(edit, dict):
        dados['revisao'] = edit.get('revision')
        if dados['duracao'] is None:
            duracao = (dados['transcript'] or {}).get('duration')
            dados['duracao'] = _numero(duracao)
        if dados['duracao']:
            try:
                timeline = build_timeline(
                    dados['duracao'], edit.get('cuts') or [], dados.get('fps')
                )
            except (TypeError, ValueError):
                timeline = None
            if timeline is not None:
                dados['timeline'] = timeline
                dados['keeps'] = [
                    (float(keep['source_start']), float(keep['source_end']))
                    for keep in timeline['keeps']
                ]
    return dados


def _estado_producao(out, nome):
    valor = _ler_json(Path(out) / f'{nome}-producao.json')
    return valor if isinstance(valor, dict) else {}


def _final_do_estado(estado, out, nome):
    artefatos = (((estado.get('etapas') or {}).get('acabar') or {}).get('artefatos') or {})
    candidatos = [artefatos.get('final'), Path(out) / f'{nome}-final.mp4']
    for candidato in candidatos:
        if candidato and Path(candidato).is_file():
            return Path(candidato)
    return None


def _render_atual(job_dir, estado):
    render_id = (((estado.get('etapas') or {}).get('exportar') or {}).get('artefatos') or {}).get('render_id')
    if render_id:
        return Path(job_dir) / 'exports' / str(render_id) / 'export.json'
    return None


def _export_com_zoom(job_dir, estado, revisao):
    """`export.json` do render atual; se ele não existe, o mais recente compatível."""
    if not job_dir:
        return None
    candidatos = []
    diretorio = Path(job_dir) / 'exports'
    if diretorio.is_dir():
        for caminho in diretorio.glob('*/export.json'):
            dados = _ler_json(caminho)
            if isinstance(dados, dict) and dados.get('state') == 'complete':
                candidatos.append((dados.get('created_at') or '', dados))
    atual = _render_atual(job_dir, estado)
    if atual is not None:
        dados = _ler_json(atual)
        if isinstance(dados, dict) and dados.get('state') == 'complete':
            return dados
    if revisao is not None:
        compativeis = [d for _, d in candidatos if d.get('revision') == revisao]
        if compativeis:
            return max(compativeis, key=lambda d: d.get('created_at') or '')
    if candidatos:
        return max(candidatos, key=lambda par: par[0])[1]
    return None


def _adicionar(itens, *, tipo, origem, texto, motivo, acao_padrao,
               inicio_fonte=None, fim_fonte=None, final_t=None, dados=None):
    if tipo not in _ORDEM_TIPO:
        raise ValueError(f'tipo de item desconhecido: {tipo}')
    itens.append(dict(
        n=0,
        tipo=tipo,
        origem=origem,
        inicio_fonte=inicio_fonte,
        fim_fonte=fim_fonte,
        final_t=final_t,
        texto=str(texto or '').strip(),
        motivo=str(motivo or '').strip(),
        acao_padrao='aplicar' if acao_padrao == 'aplicar' else 'nao_aplicar',
        dados=dict(dados or {}),
    ))


def _tempo_final(timeline, tempo):
    if timeline is None:
        return None
    try:
        return round(float(source_to_output(timeline, tempo)), 3)
    except (TypeError, ValueError):
        return None


def _tropecos(itens, pasta, keeps, timeline, fontes, revisao):
    plano = _ler_json(Path(pasta) / 'editorial' / 'tropecos.json')
    if not isinstance(plano, dict):
        fontes['tropecos'] = 'ausente'
        return
    propostos = plano.get('propostos')
    if not isinstance(propostos, list):
        fontes['tropecos'] = 'ausente'
        return
    fontes['tropecos'] = 'ok'
    for item in propostos:
        if not isinstance(item, dict) or not item.get('aceito'):
            # Só o que a verificação por áudio aceitou já está no vídeo. O resto
            # continua sendo decisão automática e não precisa de olho humano.
            continue
        intervalo = _intervalo(item.get('inicio'), item.get('fim'))
        if intervalo is None:
            continue
        inicio, fim = intervalo
        aplicado = _fora_dos_keeps(keeps, inicio, fim)
        _adicionar(
            itens, tipo='tropeco', origem='editorial/tropecos.json',
            inicio_fonte=round(inicio, 3), fim_fonte=round(fim, 3),
            final_t=_tempo_final(timeline, inicio),
            texto=item.get('texto') or item.get('tipo') or 'tropeço',
            motivo=item.get('motivo') or 'corte aceito na verificação por áudio',
            acao_padrao='aplicar' if aplicado else 'nao_aplicar',
            dados=dict(
                item, aplicado=aplicado, revisao_plano=plano.get('revisao'),
                plano_desatualizado=(
                    plano.get('revisao') is not None and revisao is not None
                    and plano.get('revisao') != revisao
                ),
            ),
        )


def _gestos(itens, pasta, keeps, timeline, fontes):
    dados = _ler_json(Path(pasta) / 'editorial' / 'gestos.json')
    if dados is None:
        fontes['gestos'] = 'ausente'
        return
    lista = _lista(dados, ('sugestoes', 'gestos', 'itens', 'deteccoes'))
    fontes['gestos'] = 'ok' if lista else 'vazio'
    for item in lista:
        intervalo = _intervalo(item.get('inicio'), item.get('fim'))
        if intervalo is None:
            continue
        inicio, fim = intervalo
        if _fora_dos_keeps(keeps, inicio, fim):
            # O criador já cortou esse trecho à mão: não vale sugerir de novo.
            continue
        _adicionar(
            itens, tipo='gesto', origem='editorial/gestos.json',
            inicio_fonte=round(inicio, 3), fim_fonte=round(fim, 3),
            final_t=_tempo_final(timeline, inicio),
            texto=item.get('frase') or item.get('texto') or 'gesto',
            motivo=item.get('motivo') or 'frase sem fim seguida de gesto',
            acao_padrao='nao_aplicar', dados=item,
        )


def _sugestoes(itens, pasta, keeps, timeline, fontes):
    dados = _ler_json(Path(pasta) / 'editorial' / 'sugestoes.json')
    if dados is None:
        fontes['sugestoes'] = 'ausente'
        return
    lista = _lista(dados, ('sugestoes', 'itens'))
    fontes['sugestoes'] = 'ok' if lista else 'vazio'
    for item in lista:
        intervalo = _intervalo(item.get('inicio'), item.get('fim'))
        if intervalo is None:
            continue
        inicio, fim = intervalo
        if _fora_dos_keeps(keeps, inicio, fim):
            continue
        _adicionar(
            itens, tipo='sugestao', origem='editorial/sugestoes.json',
            inicio_fonte=round(inicio, 3), fim_fonte=round(fim, 3),
            final_t=_tempo_final(timeline, inicio),
            texto=item.get('texto') or item.get('tipo') or 'sugestão',
            motivo=item.get('motivo') or 'sugestão editorial',
            acao_padrao='nao_aplicar', dados=item,
        )


def _sugestoes_finishing(pasta):
    dados = _ler_json(Path(pasta) / 'finishing' / 'suggestions.json')
    lista = (dados or {}).get('items') if isinstance(dados, dict) else None
    return lista if isinstance(lista, list) else []


def _achado_na_sugestao(item, sugestoes):
    arquivo = Path(str(item.get('arquivo') or '')).name.lower()
    termo = str(item.get('termo') or '').strip().lower()
    for sugestao in sugestoes:
        if not isinstance(sugestao, dict):
            continue
        if sugestao.get('kind') not in ('overlay', 'cover', 'banner', 'card'):
            continue
        if str(sugestao.get('kind')) != str(item.get('kind')):
            continue
        payload = sugestao.get('payload') or {}
        imagem = Path(str(payload.get('image') or '')).name.lower()
        if arquivo and imagem == arquivo:
            return sugestao.get('id')
        if termo and termo == str(sugestao.get('term') or sugestao.get('termo') or '').strip().lower():
            return sugestao.get('id')
    return None


def _imagens(itens, out, nome, pasta, fontes):
    caminho = Path(out) / f'{nome}-imagens.json'
    plano = _ler_json(caminho)
    if not isinstance(plano, dict):
        fontes['imagens'] = 'ausente'
        return None
    fontes['imagens'] = 'ok'
    sugestoes = _sugestoes_finishing(pasta) if pasta else []
    tem_listas = any(chave in plano for chave in ('aplicadas', 'para_revisar', 'descartadas'))

    def entrada(item, lista_nome, acao):
        intervalo = _intervalo(item.get('inicio'), item.get('fim'))
        if intervalo is None:
            return
        inicio, fim = intervalo
        kind = str(item.get('kind') or '')
        tipo = 'card' if kind in ('cartao_dado', 'card', 'banner') else 'imagem'
        _adicionar(
            itens, tipo=tipo, origem=caminho.name, inicio_fonte=None, fim_fonte=None,
            final_t=round(inicio, 3),
            texto=item.get('termo') or item.get('frase') or Path(
                str(item.get('arquivo') or '')).stem or 'imagem',
            motivo=item.get('motivo') or '',
            acao_padrao=acao,
            dados=dict(
                item, lista=lista_nome, fim=round(fim, 3),
                sugestao_id=_achado_na_sugestao(item, sugestoes),
            ),
        )

    if tem_listas:
        for lista_nome, acao in (
            ('aplicadas', 'aplicar'),
            ('para_revisar', 'nao_aplicar'),
            ('descartadas', 'nao_aplicar'),
        ):
            lista = plano.get(lista_nome)
            if not isinstance(lista, list):
                continue
            for item in lista:
                if isinstance(item, dict):
                    entrada(item, lista_nome, acao)
    else:
        # Planos antigos só têm as camadas prontas; são o que já está no vídeo.
        for chave in ('overlays', 'banners'):
            for item in plano.get(chave) or []:
                if not isinstance(item, dict):
                    continue
                entrada(dict(
                    kind='banner' if chave == 'banners' else item.get('mode') or 'overlay',
                    inicio=item.get('start'), fim=item.get('end'),
                    termo=item.get('first') or '',
                    arquivo=item.get('image') or '',
                    motivo='camada já aplicada no vídeo',
                ), 'aplicadas', 'aplicar')

    for item in plano.get('textos') or []:
        if not isinstance(item, dict):
            continue
        intervalo = _intervalo(item.get('inicio'), item.get('fim'))
        if intervalo is None:
            continue
        inicio, fim = intervalo
        _adicionar(
            itens, tipo='texto', origem=caminho.name, inicio_fonte=None,
            fim_fonte=None, final_t=round(inicio, 3),
            texto=item.get('texto') or 'texto animado',
            motivo=item.get('motivo') or 'texto animado já aplicado',
            acao_padrao='aplicar',
            dados=dict(item, lista='textos', fim=round(fim, 3)),
        )
    return str(caminho)


def _zoom(itens, pasta, estado, revisao, timeline, fontes):
    if not pasta:
        fontes['zoom'] = 'sem job'
        return
    meta = _export_com_zoom(pasta, estado, revisao)
    if not isinstance(meta, dict):
        fontes['zoom'] = 'ausente'
        return
    zoom = meta.get('zoom_enfase') or {}
    if not zoom.get('habilitado'):
        fontes['zoom'] = 'desligado'
        return
    momentos = zoom.get('momentos') or []
    fontes['zoom'] = 'ok' if momentos else 'vazio'
    for item in momentos:
        if not isinstance(item, dict):
            continue
        inicio = _numero(item.get('inicio'))
        fim = _numero(item.get('fim'))
        if inicio is None:
            continue
        fim = fim if fim is not None and fim > inicio else inicio + 1.0
        _adicionar(
            itens, tipo='zoom', origem='export.json', inicio_fonte=None,
            fim_fonte=None, final_t=round(inicio, 3),
            texto=f"zoom de ênfase nível {item.get('nivel') or '?'}",
            motivo=item.get('motivo') or 'momento de ênfase já aplicado no export',
            acao_padrao='aplicar',
            dados=dict(item, fim=round(fim, 3)),
        )


def _texto_auditoria(item, categoria):
    for chave in ('texto', 'detalhe', 'frase', 'contexto'):
        valor = item.get(chave)
        if valor:
            return str(valor)
    problemas = item.get('problemas')
    if isinstance(problemas, list) and problemas:
        return '; '.join(str(problema) for problema in problemas)
    return str(item.get('tipo') or categoria)


def _tempo_auditoria(item):
    for chave in ('t', 'inicio', 'tempo'):
        valor = _numero(item.get(chave))
        if valor is not None:
            return valor
    fonte = item.get('fonte')
    if isinstance(fonte, (list, tuple)) and fonte:
        return _numero(fonte[0])
    return None


def _auditoria(itens, out, nome, fontes):
    caminho = Path(out) / 'auditoria' / f'{nome}-auditoria.json'
    dados = _ler_json(caminho)
    if not isinstance(dados, dict):
        fontes['auditoria'] = 'ausente'
        return
    categorias = dados.get('categorias')
    if not isinstance(categorias, dict):
        fontes['auditoria'] = 'vazio'
        return
    total = 0
    for categoria, lista in categorias.items():
        if not isinstance(lista, list):
            continue
        for item in lista:
            if not isinstance(item, dict):
                continue
            if item.get('status') not in ('confirmado', 'incerto'):
                continue
            if categoria == 'emendas' and not item.get('problemas'):
                continue  # a clean splice is listed in the audit, but there is nothing to review
            total += 1
            _adicionar(
                itens, tipo='auditoria', origem=f'auditoria/{caminho.name}',
                inicio_fonte=None, fim_fonte=None,
                final_t=_tempo_auditoria(item),
                texto=_texto_auditoria(item, categoria),
                motivo=item.get('motivo') or f'alertar da auditoria: {categoria}',
                acao_padrao='nao_aplicar',
                dados=dict(item, categoria=categoria, fim=None),
            )
    fontes['auditoria'] = 'ok' if total else 'vazio'


def _cor(itens, video, fontes, job_id):
    if getattr(video, 'cor', 'nao') != 'auto':
        fontes['cor'] = 'nao pedida'
        return
    fontes['cor'] = 'ok'
    comando = (
        f'python cli.py cor-previa {job_id}' if job_id
        else 'python cli.py cor-previa <job>'
    )
    _adicionar(
        itens, tipo='cor', origem='cor-previa', inicio_fonte=None, fim_fonte=None,
        final_t=None,
        texto='Cor automática: escolher entre antes e depois',
        motivo='o SPEC pede correção leve de cor e o criador decide o visual',
        acao_padrao='nao_aplicar',
        dados=dict(comando=comando),
    )


def _probe_duracao(caminho):
    if not caminho or not Path(caminho).is_file():
        return None
    try:
        from video_editor import media
        return round(float(media.probe(caminho)['duration']), 3)
    except Exception:  # mídia ausente/quebrada nunca impede a prévia
        return None


def coletar(spec, video, *, out=None, jobs_dir=None, estado=None):
    """Lê todas as fontes de um vídeo e devolve itens normalizados.

    `out` é a pasta da produção (onde ficam final, `-imagens.json` e `auditoria/`).
    `jobs_dir` é a pasta de jobs; quando omitida usa a do SPEC.
    """
    from video_editor import settings

    out = Path(out) if out is not None else spec.caminho_out()
    jobs_dir = Path(jobs_dir) if jobs_dir is not None else spec.jobs_dir()
    estado = dict(estado or {}) if isinstance(estado, dict) else {}
    if not estado:
        estado = _estado_producao(out, video.nome)

    contexto = _carregar_job(video, jobs_dir, estado)
    pasta = contexto['job_dir']
    final = _final_do_estado(estado, out, video.nome)
    if final is None:
        export_id = (((estado.get('etapas') or {}).get('exportar') or {}).get('artefatos') or {}).get('render_id')
        if export_id and pasta:
            candidato = Path(pasta) / 'exports' / str(export_id) / 'video.mp4'
            if candidato.is_file():
                final = candidato
    if final is None and pasta and (Path(pasta) / 'exports').is_dir():
        candidatos = sorted(
            (Path(pasta) / 'exports').glob('*/video.mp4'),
            key=lambda caminho: caminho.stat().st_mtime_ns,
            reverse=True,
        )
        if candidatos:
            final = candidatos[0]

    fontes = {}
    itens = []
    if pasta is not None:
        _tropecos(itens, pasta, contexto['keeps'], contexto['timeline'], fontes,
                  contexto['revisao'])
        _gestos(itens, pasta, contexto['keeps'], contexto['timeline'], fontes)
        _sugestoes(itens, pasta, contexto['keeps'], contexto['timeline'], fontes)
    else:
        fontes.update(tropecos='sem job', gestos='sem job', sugestoes='sem job')
    plano_imagens = _imagens(itens, out, video.nome, pasta, fontes)
    _zoom(itens, pasta, estado, contexto['revisao'], contexto['timeline'], fontes)
    _auditoria(itens, out, video.nome, fontes)
    _cor(itens, video, fontes, contexto['job_id'])

    itens.sort(key=lambda item: (
        item['final_t'] if item['final_t'] is not None else
        (item['inicio_fonte'] if item['inicio_fonte'] is not None else 0.0),
        _ORDEM_TIPO[item['tipo']], item['texto'], item['origem'],
    ))
    for numero, item in enumerate(itens, 1):
        item['n'] = numero

    duracao = contexto['duracao']
    final_path = str(final) if final is not None else None
    return dict(
        nome=video.nome,
        job=contexto['job_id'],
        revisao=contexto['revisao'],
        duracao=duracao,
        duracao_final=_probe_duracao(final_path),
        origem=contexto['origem'],
        final=final_path,
        imagens_plano=plano_imagens,
        keeps=[[round(inicio, 6), round(fim, 6)]
               for inicio, fim in contexto['keeps']],
        fontes=fontes,
        itens=itens,
    )
