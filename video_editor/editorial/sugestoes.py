"""Sugestões editoriais comparando roteiro planejado e fala. Nunca aplicam corte.

O modelo aponta frases por id de segmento; os tempos sempre vêm das palavras
cronometradas do ``transcript.json``. Cada sugestão começa e termina numa fronteira
de frase, como em ``anti_prolixity``: o corte proposto nunca atravessa uma palavra.
Humor, punchline e callback são conteúdo — o prompt manda preservar e a validação
descarta qualquer item que o modelo marque como humor.

O resultado final fica em ``editorial/sugestoes.json``. O cache é independente e
chaveado pelo hash da transcrição + roteiro + modelo, então repetir o comando não
gasta assinatura.
"""
import json
from pathlib import Path

from video_editor import storage
from video_editor.editorial import anti_prolixity, llm_client
from video_editor.timeline import digest

PROMPT_VERSION = 1
TIPOS = {
    'ideia_repetida': 'Ideia repetida',
    'digressao': 'Digressão',
    'fora_do_roteiro': 'Fora do roteiro',
}
MAX_SEGMENTS = anti_prolixity.MAX_SEGMENTS
MAX_SECONDS = anti_prolixity.MAX_SECONDS
MAX_SHARE = anti_prolixity.MAX_SHARE
MAX_ISSUES = anti_prolixity.MAX_ISSUES
CHUNK_CHARS = anti_prolixity.CHUNK_CHARS
PAD = anti_prolixity.PAD
BEFORE_KEPT = anti_prolixity.BEFORE_KEPT


def _itens(roteiro):
    if roteiro is None:
        return []
    if isinstance(roteiro, dict):
        itens = roteiro.get('itens') or roteiro.get('topics') or []
    else:
        itens = roteiro
    if not isinstance(itens, list):
        return []
    resultado = []
    for item in itens:
        if item is None:
            continue
        texto = item.strip() if isinstance(item, str) else _texto_item(item)
        if texto:
            resultado.append(texto)
    return resultado


def _normalizar_roteiro(roteiro):
    if roteiro is None:
        return None
    if isinstance(roteiro, (str, Path)):
        return ler_roteiro(roteiro)
    if isinstance(roteiro, dict):
        itens = _itens(roteiro)
        return dict(caminho=roteiro.get('caminho'), formato=roteiro.get('formato', 'json'),
                    itens=itens)
    if isinstance(roteiro, (list, tuple)):
        return dict(caminho=None, formato='texto', itens=_itens(list(roteiro)))
    raise ValueError('Roteiro inválido: use texto, lista de tópicos ou JSON.')


def _texto_item(valor):
    if isinstance(valor, str):
        return valor.strip()
    if not isinstance(valor, dict):
        return ''
    titulo = next((valor[k] for k in ('titulo', 'title', 'nome') if valor.get(k)), '')
    texto = next(
        (valor[k] for k in ('texto', 'text', 'conteudo', 'conteúdo', 'descricao',
                            'descrição', 'body') if valor.get(k)), '')
    titulo, texto = str(titulo).strip(), str(texto).strip()
    if titulo and texto:
        return f'{titulo}: {texto}'
    return titulo or texto


def _itens_json(valor):
    if isinstance(valor, str):
        return [valor.strip()] if valor.strip() else []
    if isinstance(valor, list):
        itens = []
        for item in valor:
            texto = _texto_item(item)
            if texto:
                itens.append(texto)
        return itens
    if not isinstance(valor, dict):
        return []
    direto = _texto_item(valor)
    if direto and any(k in valor for k in ('titulo', 'title', 'texto', 'text')):
        return [direto]
    for chave in ('blocos', 'blocks', 'topicos', 'tópicos', 'topics', 'roteiro',
                  'script', 'itens', 'items', 'secoes', 'seções', 'sections',
                  'conteudo', 'conteúdo', 'content'):
        if chave in valor:
            itens = _itens_json(valor[chave])
            if itens:
                return itens
    # Creator OS exports vary: accept the first list/dict that carries topics.
    for item in valor.values():
        if isinstance(item, (list, dict)):
            itens = _itens_json(item)
            if itens:
                return itens
    return []


def ler_roteiro(caminho):
    """Lê um roteiro em texto puro ou no JSON do Creator OS, tolerantemente.

    Texto: uma linha não vazia por tópico. JSON: lista de strings, lista de objetos
    com ``titulo``/``texto`` ou um objeto com ``blocos``/``topicos`` (e variações).
    """
    path = Path(caminho).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f'Roteiro não encontrado: {path}')
    texto = path.read_text(encoding='utf-8-sig')
    conteudo = texto.strip()
    dados = None
    if conteudo.startswith(('{', '[')) or path.suffix.lower() == '.json':
        try:
            dados = json.loads(conteudo)
        except ValueError:
            if path.suffix.lower() == '.json':
                raise ValueError(f'Roteiro JSON inválido: {path}') from None
    if dados is not None:
        itens = _itens_json(dados)
        if not itens:
            raise ValueError(
                f'Roteiro JSON sem tópicos reconhecíveis: {path}. '
                'Use lista de strings, lista com titulo/texto ou blocos/topicos.'
            )
        return dict(caminho=str(path), formato='json', itens=itens)
    itens = [linha.strip() for linha in texto.splitlines() if linha.strip()]
    if not itens:
        raise ValueError(f'Roteiro vazio: {path}')
    return dict(caminho=str(path), formato='texto', itens=itens)


carregar_roteiro = ler_roteiro


def _bloco_roteiro(roteiro):
    itens = _itens(roteiro)
    if not itens:
        return ''
    linhas = '\n'.join(f'{indice}. {item}' for indice, item in enumerate(itens, 1))
    return (
        'ROTEIRO PLANEJADO:\n'
        f'{linhas}\n\n'
        'Compare a transcrição com o roteiro planejado e aponte também:\n'
        '- o que foi falado fora do planejado e não é humor (tipo fora_do_roteiro);\n'
        '- tópico planejado falado duas vezes (tipo ideia_repetida), indicando a '
        'versão que deve ficar.\n\n'
    )


def prompt(segments, persona, roteiro=None):
    outline = '\n'.join(
        f"[{s['id']}] {s['start']:.1f}–{s['end']:.1f}: {s['text']}"
        for s in segments
    )
    com_roteiro = bool(_itens(roteiro))
    tipos = (
        '- ideia_repetida: a mesma afirmação reformulada em frases próximas sem '
        'acrescentar nada; aponte a versão mais fraca.\n'
        '- digressao: desvio que não sustenta o argumento nem é piada que funciona.\n'
    )
    if com_roteiro:
        tipos += (
            '- fora_do_roteiro: fala fora do roteiro planejado que não é humor; '
            'não aponte assunto novo que sustenta o argumento.\n'
        )
    tipos_json = 'ideia_repetida|digressao|fora_do_roteiro' if com_roteiro else 'ideia_repetida|digressao'
    return (
        'Você é o editor do canal descrito abaixo. Leia a transcrição de uma '
        'gravação bruta e aponte trechos que podem ser cortados. Você só SUGERE; '
        'o criador decide cada corte.\n\n'
        f'PERSONA DO CANAL:\n{persona}\n\n'
        'Tipos:\n'
        f'{tipos}\n'
        'Regras:\n'
        '- Humor, punchline, callback, exemplo concreto e dado que sustenta o '
        'argumento são CONTEÚDO. NUNCA sugira cortar uma piada ou o que prepara '
        'uma piada.\n'
        '- Se o trecho for humor ou fizer parte de uma piada, não o inclua. Se '
        'incluir por engano, marque "humor": true; a validação descarta.\n'
        '- Prefira poucas sugestões certeiras. No máximo 12 neste trecho.\n'
        '- Use somente IDs que existem. first_id e last_id podem ser iguais.\n'
        '- Os tempos do corte serão calculados pelas palavras; não invente tempos.\n\n'
        f'{_bloco_roteiro(roteiro)}'
        'Responda SOMENTE com JSON:\n'
        '{"sugestoes":[{"first_id":"s1","last_id":"s2",'
        f'"tipo":"{tipos_json}",'
        '"texto":"trecho falado","motivo":"por que pesa no vídeo",'
        '"confianca":0.0,"humor":false}]}\n\n'
        f'TRANSCRIÇÃO:\n{outline}'
    )


def _chunks(segments):
    chunk, size = [], 0
    for segment in segments:
        linha = len(segment['text']) + 24
        if chunk and size + linha > CHUNK_CHARS:
            yield chunk
            chunk, size = [], 0
        chunk.append(segment)
        size += linha
    if chunk:
        yield chunk


def _bounds(segments, first, last, duration):
    """Do começo da primeira palavra removida até a próxima frase mantida."""
    removed = [w for s in segments[first:last + 1] for w in s['words']]
    if not removed:
        return None
    previous_end = segments[first - 1]['end'] if first else 0
    start = max(previous_end, removed[0]['start'] - PAD)
    following = next((s for s in segments[last + 1:] if s['words']), None)
    if following:
        inicio_seguinte = following['words'][0]['start']
        end = min(
            inicio_seguinte - .02,
            max(removed[-1]['end'] + PAD, inicio_seguinte - BEFORE_KEPT),
        )
    else:
        end = min(duration, removed[-1]['end'] + PAD)
    return (round(start, 3), round(end, 3)) if end > start else None


def _tipo(valor):
    chave = str(valor or '').strip().lower().replace('-', '_').replace(' ', '_')
    chave = {'fora_roteiro': 'fora_do_roteiro', 'fora_de_roteiro': 'fora_do_roteiro'}.get(
        chave, chave)
    return chave if chave in TIPOS else None


def validate(result, segments, duration, roteiro=None):
    """Mantém só sugestões bem formadas, ancoradas em ids e em fronteiras de frase.

    Item marcado como humor é recusado. ``fora_do_roteiro`` só existe quando há
    roteiro. Sobreposições ficam com a mais confiável e o total nunca passa de
    ``MAX_SHARE`` do vídeo.
    """
    if not isinstance(result, dict):
        raise ValueError('Resposta editorial inválida.')
    valores = result.get('sugestoes')
    if valores is None:
        valores = result.get('itens')
    if valores is None:
        valores = result.get('issues')
    if not isinstance(valores, list):
        raise ValueError('Resposta editorial inválida.')
    tem_roteiro = bool(_itens(roteiro))
    index = {s['id']: i for i, s in enumerate(segments)}
    issues = []
    for valor in valores[:MAX_ISSUES * 2]:
        if not isinstance(valor, dict) or valor.get('humor') is True:
            continue
        tipo = _tipo(valor.get('tipo') or valor.get('type'))
        if tipo is None or (tipo == 'fora_do_roteiro' and not tem_roteiro):
            continue
        first = index.get(valor.get('first_id'))
        last = index.get(valor.get('last_id'))
        if first is None or last is None or last < first:
            continue
        if last - first + 1 > MAX_SEGMENTS:
            continue
        bounds = _bounds(segments, first, last, duration)
        if bounds is None or bounds[1] - bounds[0] > MAX_SECONDS:
            continue
        try:
            confianca = min(1.0, max(0.0, float(valor.get('confianca', .5))))
        except (TypeError, ValueError):
            confianca = .5
        motivo = str(
            valor.get('motivo') or valor.get('why') or valor.get('reason')
            or TIPOS[tipo]
        )[:600]
        issues.append(dict(
            inicio=bounds[0],
            fim=bounds[1],
            tipo=tipo,
            texto=' '.join(s['text'] for s in segments[first:last + 1])[:600],
            motivo=motivo,
            confianca=round(confianca, 2),
        ))
    kept, total = [], 0.0
    for issue in sorted(issues, key=lambda item: -item['confianca']):
        if any(
            issue['inicio'] < k['fim'] and issue['fim'] > k['inicio']
            for k in kept
        ):
            continue
        duracao = issue['fim'] - issue['inicio']
        if total + duracao > duration * MAX_SHARE or len(kept) >= MAX_ISSUES:
            continue
        kept.append(issue)
        total += duracao
    return sorted(kept, key=lambda item: item['inicio'])


def caminho_saida(jobs, job_id):
    return jobs.path(job_id, 'editorial/sugestoes.json')


def cached(jobs, job_id):
    path = caminho_saida(jobs, job_id)
    return storage.read(path) if path.exists() else None


def _cache_path(jobs, job_id, transcript, roteiro, config_path, modelo=None):
    assinatura = llm_client.cache_signature(config_path)
    modelo = modelo or assinatura.get('model') or llm_client.OPENCODE_MODEL
    chave = digest(dict(
        transcript=digest(transcript),
        roteiro=digest(_itens(roteiro)),
        modelo=modelo,
        provider=assinatura,
        version=PROMPT_VERSION,
    ))
    return jobs.path(job_id, f'editorial/sugestoes/cache/{chave}.json')


def no_video(transcript, keeps):
    """Only what is still in the edit: words inside the kept ranges, segments left with words.

    Suggesting a cut of something already cut wastes the creator's review, so the model reads
    the edited talk, not the whole recording. ``keeps`` are (source_start, source_end) pairs.
    """
    if keeps is None:
        return transcript
    faixas = [(float(a), float(b)) for a, b in keeps]

    def dentro(word):
        meio = (float(word['start']) + float(word['end'])) / 2
        return any(a <= meio <= b for a, b in faixas)

    segments = []
    for seg in transcript.get('segments', []):
        words = [w for w in seg.get('words') or [] if dentro(w)]
        if not words:
            continue
        segments.append(dict(seg, words=words, start=words[0]['start'], end=words[-1]['end'],
                             text=' '.join(str(w.get('text', w.get('word', ''))).strip() for w in words)))
    return dict(transcript, segments=segments)


def analisar(jobs, job_id, transcript, duration, config_path, roteiro=None,
             refazer=False, gerador=None, modelo=None, keeps=None):
    """Gera (ou lê do cache) as sugestões e grava ``editorial/sugestoes.json``.

    ``gerador`` é injetável para testes; por padrão usa ``llm_client.generate``.
    Nada aqui altera ``edit.json``: a saída é apenas sugestão.
    """
    roteiro = _normalizar_roteiro(roteiro)
    transcript = no_video(transcript, keeps)
    cache = _cache_path(jobs, job_id, transcript, roteiro, config_path, modelo)
    if cache.exists() and not refazer:
        value = storage.read(cache)
    else:
        segments = [s for s in transcript.get('segments', []) if s.get('words')]
        sugestoes = []
        enviar = gerador or (lambda texto: llm_client.generate(config_path, texto))
        if segments:
            persona = anti_prolixity.load_persona()
            for chunk in _chunks(segments):
                resultado = enviar(prompt(chunk, persona, roteiro))
                if isinstance(resultado, str):
                    try:
                        resultado = json.loads(resultado)
                    except ValueError:
                        raise ValueError('Resposta editorial inválida.') from None
                sugestoes.extend(validate(resultado, segments, duration, roteiro))
        assinatura = llm_client.cache_signature(config_path)
        value = dict(
            schema=1,
            version=PROMPT_VERSION,
            state='complete',
            transcript_hash=digest(transcript),
            roteiro_hash=digest(_itens(roteiro)) if _itens(roteiro) else None,
            modelo=modelo or assinatura.get('model') or llm_client.OPENCODE_MODEL,
            sugestoes=sorted(sugestoes, key=lambda item: item['inicio']),
        )
        storage.write(cache, value)
    jobs.write(job_id, 'editorial/sugestoes.json', value)
    return value
