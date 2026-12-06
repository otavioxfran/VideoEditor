"""YouTube chapter conversion, validation, and formatting from cut timelines."""
import json
import math
from pathlib import Path

from video_editor.editing import load_edit, require_revision
from video_editor.timeline import build_timeline, source_to_output

MIN_CHAPTERS = 3
MIN_CHAPTER_SECONDS = 10.0
_EPSILON = 1e-6


def _finite_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def formatar_tempo(segundos):
    """Formata segundos no padrão do YouTube (0:00, 1:23, 1:02:03)."""
    if not _finite_number(segundos) or segundos < 0:
        raise ValueError('Timestamp precisa ser um número finito não negativo.')
    total = max(0, int(round(float(segundos))))
    horas, resto = divmod(total, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f'{horas}:{minutos:02d}:{seg:02d}'
    return f'{minutos}:{seg:02d}'


def converter(marcas, timeline):
    """Converte marcas do tempo bruto para o tempo do vídeo exportado."""
    if not isinstance(marcas, (list, tuple)):
        raise ValueError('As marcas precisam estar em uma lista.')
    convertidos = []
    for indice, item in enumerate(marcas, 1):
        if not isinstance(item, dict) or 't' not in item or 'titulo' not in item:
            raise ValueError(
                f'Marca {indice} inválida: esperado objeto com "t" e "titulo".'
            )
        bruto = item['t']
        if not _finite_number(bruto) or bruto < 0:
            raise ValueError(
                f'Timestamp inválido na marca {indice}: {bruto!r}.'
            )
        titulo = item['titulo']
        if titulo is None:
            texto = ''
        elif isinstance(titulo, str):
            texto = titulo.strip()
        else:
            raise ValueError(
                f'Título da marca {indice} precisa ser texto.'
            )
        convertidos.append(
            {'t': float(source_to_output(timeline, bruto)), 'titulo': texto}
        )
    return convertidos


def validar(capitulos, duracao=None):
    """Valida regras do YouTube e retorna (capitulos_ajustados, avisos)."""
    if not isinstance(capitulos, (list, tuple)):
        raise ValueError('A lista de capítulos precisa ser uma sequência.')

    erros = []
    avisos = []
    ajustados = []

    for indice, item in enumerate(capitulos, 1):
        if not isinstance(item, dict) or 't' not in item or 'titulo' not in item:
            raise ValueError(
                f'Capítulo {indice} inválido: esperado objeto com "t" e "titulo".'
            )
        tempo = item['t']
        if not _finite_number(tempo) or tempo < 0:
            raise ValueError(
                f'Timestamp inválido no capítulo {indice}: {tempo!r}.'
            )
        titulo = '' if item['titulo'] is None else str(item['titulo']).strip()
        ajustados.append({'t': float(tempo), 'titulo': titulo})

    if len(ajustados) < MIN_CHAPTERS:
        erros.append(
            f'O YouTube exige pelo menos {MIN_CHAPTERS} capítulos '
            f'(encontrados: {len(ajustados)}).'
        )

    for indice, cap in enumerate(ajustados, 1):
        if not cap['titulo']:
            erros.append(f'Capítulo {indice} está com título vazio.')

    for indice in range(1, len(ajustados)):
        anterior = ajustados[indice - 1]
        atual = ajustados[indice]
        if atual['t'] <= anterior['t'] + _EPSILON:
            erros.append(
                f'Capítulos precisam estar em ordem crescente: '
                f'capítulo {indice + 1} ({formatar_tempo(atual["t"])}) '
                f'não vem depois do capítulo {indice} ({formatar_tempo(anterior["t"])}).'
            )

    if ajustados and ajustados[0]['t'] > _EPSILON:
        original = ajustados[0]['t']
        rotulo = (
            formatar_tempo(original)
            if round(original) > 0
            else f'{original:.2f}s'
        )
        avisos.append(
            f'Aviso: o primeiro capítulo começava em {rotulo} e foi ajustado para 0:00.'
        )
        ajustados[0] = {'t': 0.0, 'titulo': ajustados[0]['titulo']}
    elif ajustados:
        ajustados[0] = {'t': 0.0, 'titulo': ajustados[0]['titulo']}

    for indice in range(len(ajustados) - 1):
        atual = ajustados[indice]
        proximo = ajustados[indice + 1]
        if proximo['t'] <= atual['t'] + _EPSILON:
            continue
        intervalo = proximo['t'] - atual['t']
        if intervalo < MIN_CHAPTER_SECONDS - _EPSILON:
            erros.append(
                f'Capítulo {indice + 1} ("{atual["titulo"] or "sem título"}") '
                f'tem menos de {int(MIN_CHAPTER_SECONDS)} s ({intervalo:.1f} s).'
            )

    if duracao is not None and ajustados:
        if not _finite_number(duracao) or duracao < 0:
            raise ValueError('Duração do vídeo inválida.')
        ultimo = ajustados[-1]
        if ultimo['t'] > duracao + _EPSILON:
            erros.append(
                f'Último capítulo ("{ultimo["titulo"] or "sem título"}") '
                f'ultrapassa a duração do vídeo exportado.'
            )
        elif duracao - ultimo['t'] < MIN_CHAPTER_SECONDS - _EPSILON:
            restante = max(0.0, duracao - ultimo['t'])
            erros.append(
                f'Último capítulo ("{ultimo["titulo"] or "sem título"}") '
                f'tem menos de {int(MIN_CHAPTER_SECONDS)} s até o fim do vídeo '
                f'({restante:.1f} s).'
            )

    if erros:
        raise ValueError('\n'.join(erros))

    return ajustados, avisos


def formatar(capitulos):
    """Formata capítulos prontos para colar na descrição do YouTube."""
    return '\n'.join(
        f'{formatar_tempo(cap["t"])} {cap["titulo"]}' for cap in capitulos
    )


def carregar_marcas(caminho):
    """Lê e valida o arquivo JSON de marcas no tempo bruto."""
    path = Path(caminho)
    if not path.is_file():
        raise ValueError(f'Arquivo de marcas não encontrado: {path}')
    try:
        dados = json.loads(path.read_text(encoding='utf-8-sig'))
    except json.JSONDecodeError as erro:
        raise ValueError(f'JSON inválido em {path}: {erro.msg}') from erro
    if not isinstance(dados, list):
        raise ValueError(
            'O arquivo de marcas precisa ser uma lista JSON: '
            '[{"t": segundos, "titulo": "..."}].'
        )
    return dados


def gerar_capitulos(jobs, job_id, marcas, revision=None):
    """Gera capítulos do YouTube para a edição atual (ou revisão) de um job."""
    job, edit, _ = load_edit(jobs, job_id)
    if revision is not None:
        require_revision(edit, revision)
    media = job.get('media') or {}
    duracao = media.get('duration')
    if not _finite_number(duracao) or duracao <= 0:
        raise ValueError('Job ainda não possui duração de mídia preparada.')
    timeline = build_timeline(duracao, edit.get('cuts', ()), media.get('fps'))
    if not timeline['keeps']:
        raise ValueError('Não há conteúdo mantido no vídeo exportado.')
    convertidos = converter(marcas, timeline)
    validados, avisos = validar(convertidos, duracao=timeline['duration'])
    return formatar(validados), avisos
