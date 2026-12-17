"""Alertas automáticos sobre o verbatim para ajudar a decisão editorial.

Os alertas não decidem nada: só chamam atenção para trechos que costumam ser
tropeço, take repetido ou ruído de transcrição. A decisão continua sendo das
regras editoriais e, no fim, de quem escolhe o que fica.
"""
import difflib
import re
import unicodedata

from video_editor.montagem import conferencia
from video_editor.montagem import frases as frases_mod

TRANSCRIPT = 'transcript.json'
PRETENDIDO = 'editorial/verbatim-pretendido.json'
SEGUNDA_OPINIAO = 'editorial/segunda-opiniao.json'
ALERTAS = 'editorial/montagem-alertas.json'

PAUSA_ABANDONO = 1.5
MAX_PALAVRAS_ABANDONO = 5
MARGEM_TEMPO = 0.3
SIMILARIDADE_MINIMA = 0.75
CONFIANCA_MINIMA = 0.35
MAX_DIVERGENCIA = 3
MAX_FRASES_RETOMADA = 2
JANELA_RETOMADA = 30.0

# Muletas não geram alerta de divergência nem de versão pretendida. Ficam
# separadas as formas com acento para não confundir "é" com a conjunção "e".
MULETAS = {
    'é', 'eh', 'ehh', 'ehhh', 'hã', 'ãh', 'ah', 'ahh', 'hum', 'hmm', 'ahn',
    'né', 'ne', 'ã',
}

ROTULOS = (
    ('abandono', 'abandono'),
    ('retomada', 'retomada'),
    ('divergencia', 'divergência'),
    ('confianca', 'confiança'),
    ('pretendido', 'pretendido'),
)


def _numero(valor, padrao=0.0):
    try:
        if valor is None:
            return padrao
        return float(valor)
    except (TypeError, ValueError):
        return padrao


def _texto_palavra(palavra):
    bruto = palavra.get('w', palavra.get('word', palavra.get('text', '')))
    return str(bruto or '').strip()


def _eh_muleta(texto):
    normalizado = unicodedata.normalize('NFC', str(texto).lower())
    normalizado = re.sub(r'[^\w]+', '', normalizado)
    return normalizado in MULETAS


def _tokens(palavras):
    """Palavras normalizadas em tokens canônicos (números agrupados, sem muletas)."""
    filtradas = []
    for palavra in palavras or ():
        if not isinstance(palavra, dict) or palavra.get('evento'):
            continue
        texto = _texto_palavra(palavra)
        if not texto or _eh_muleta(texto):
            continue
        inicio = _numero(palavra.get('s', palavra.get('start')))
        fim_bruto = palavra.get('e', palavra.get('end'))
        fim = inicio if fim_bruto is None else _numero(fim_bruto, inicio)
        filtradas.append(dict(w=texto, s=inicio, e=fim))
    if not filtradas:
        return []
    return conferencia._canonizar(filtradas)


def _parecida(a, b):
    if not a or not b:
        return False
    if a == b:
        return True
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= SIMILARIDADE_MINIMA


def _no_intervalo(tokens, inicio, fim):
    minimo, maximo = inicio - MARGEM_TEMPO, fim + MARGEM_TEMPO
    return [
        token for token in tokens
        if _numero(token.get('e'), _numero(token.get('s'))) >= minimo
        and _numero(token.get('s')) <= maximo
    ]


def _indices_fala(frase, palavras):
    indices = []
    for indice in frase.get('palavras', []):
        if (not isinstance(indice, int) or isinstance(indice, bool)
                or indice < 0 or indice >= len(palavras)):
            continue
        palavra = palavras[indice]
        if isinstance(palavra, dict) and not palavra.get('evento'):
            indices.append(indice)
    return indices


def _termina_frase(palavra):
    texto = _texto_palavra(palavra).rstrip().rstrip('"\'”’)]}')
    return bool(texto) and texto[-1] in frases_mod.PONTUACAO_FINAL


def _proxima_palavra_fala(palavras, inicio):
    for indice in range(max(0, inicio), len(palavras)):
        palavra = palavras[indice]
        if not isinstance(palavra, dict) or palavra.get('evento'):
            continue
        if not _texto_palavra(palavra):
            continue
        return palavra
    return None


def _palavras_normalizadas_da_frase(palavras_da_frase):
    tokens = []
    for palavra in palavras_da_frase:
        texto = frases_mod._texto_limpo_para_comparar(_texto_palavra(palavra))
        tokens.extend(frases_mod.palavras_normalizadas(texto))
    return tokens


def _alerta(tipo, texto):
    return dict(tipo=tipo, texto=texto)


def _alertas_abandono(frase, palavras, indices_fala):
    if not indices_fala:
        return []
    ultima = palavras[indices_fala[-1]]
    curta_sem_fim = (
        len(indices_fala) <= MAX_PALAVRAS_ABANDONO
        and not _termina_frase(ultima)
    )
    tem_corte = any(
        bool(palavras[indice].get('corte'))
        or _texto_palavra(palavras[indice]).rstrip().endswith('-')
        for indice in indices_fala
    )
    pausa = None
    if curta_sem_fim:
        indices_brutos = [
            indice for indice in frase.get('palavras', [])
            if isinstance(indice, int) and not isinstance(indice, bool)
        ]
        if indices_brutos:
            proxima = _proxima_palavra_fala(palavras, max(indices_brutos) + 1)
            if proxima is not None:
                duracao = _numero(proxima.get('s')) - _numero(ultima.get('e'))
                if duracao >= PAUSA_ABANDONO:
                    pausa = duracao
    if pausa is not None:
        return [_alerta(
            'abandono',
            f'provável take abandonado (pausa de {pausa:.1f} s depois)',
        )]
    if tem_corte:
        return [_alerta('abandono', 'provável take abandonado (palavra cortada)')]
    return []


def _alertas_retomada(lista_frases, pos, normalizadas):
    if pos >= len(normalizadas):
        return []
    atual = normalizadas[pos]
    if len(atual) < 2:
        return []
    frase = lista_frases[pos]
    for passo in range(1, MAX_FRASES_RETOMADA + 1):
        seguinte_pos = pos + passo
        if seguinte_pos >= len(lista_frases):
            break
        seguinte = lista_frases[seguinte_pos]
        distancia = (_numero(seguinte.get('s')) - _numero(frase.get('e')))
        if distancia > JANELA_RETOMADA:
            break
        outra = normalizadas[seguinte_pos]
        if len(outra) < 2:
            continue
        comum = 0
        for a, b in zip(atual, outra):
            if a != b:
                break
            comum += 1
        if comum >= 2:
            return [_alerta(
                'retomada',
                f"a frase {seguinte['id']} recomeça igual: provável take repetido",
            )]
    return []


def _ouvido_da_janela(janela, inicio, fim):
    if not janela:
        return ''
    nucleo = []
    for token in janela:
        token_s = _numero(token.get('s'))
        token_e = _numero(token.get('e'), token_s)
        if fim > inicio:
            cruza = token_e > inicio and token_s < fim
        else:
            cruza = token_e >= inicio and token_s <= fim
        if cruza:
            nucleo.append(token)
    if not nucleo:
        meio = (inicio + fim) / 2.0

        def distancia(token):
            token_s = _numero(token.get('s'))
            token_e = _numero(token.get('e'), token_s)
            return abs(meio - (token_s + token_e) / 2.0)

        nucleo = [min(janela, key=distancia)]
    return ' '.join(
        str(token.get('original', '')).strip()
        for token in nucleo
        if str(token.get('original', '')).strip()
    )


def _alertas_divergencia(tokens_frase, alternativas):
    if not alternativas or not tokens_frase:
        return []
    gerados = []
    for token in tokens_frase:
        janelas = []
        for nome, tokens_alt in alternativas:
            janela = _no_intervalo(tokens_alt, _numero(token.get('s')), _numero(token.get('e')))
            janelas.append((nome, janela))
        if any(
            _parecida(token.get('norm'), candidato.get('norm'))
            for _nome, janela in janelas
            for candidato in janela
        ):
            continue
        for nome, janela in janelas:
            ouvido = _ouvido_da_janela(
                janela, _numero(token.get('s')), _numero(token.get('e')))
            if not ouvido:
                ouvido = '(nada)'
            gerados.append(_alerta(
                'divergencia',
                f'"{token.get("original")}" não aparece em {nome} '
                f'(ouviu: "{ouvido}")',
            ))
    if len(gerados) <= MAX_DIVERGENCIA:
        return gerados
    resto = len(gerados) - MAX_DIVERGENCIA
    return gerados[:MAX_DIVERGENCIA] + [_alerta('divergencia', f'+{resto}')]


def _alertas_confianca(frase, palavras, indices_fala):
    gerados = []
    for indice in indices_fala:
        palavra = palavras[indice]
        probabilidade = palavra.get('p')
        if probabilidade is None or isinstance(probabilidade, bool):
            continue
        valor = _numero(probabilidade, None)
        if valor is None or valor >= CONFIANCA_MINIMA:
            continue
        texto = _texto_palavra(palavra)
        if not texto:
            continue
        gerados.append(_alerta(
            'confianca',
            f'"{texto}" com confiança baixa ({valor:.2f})',
        ))
    return gerados


def _alertas_pretendido(tokens_frase, pretendidos):
    if not pretendidos or not tokens_frase:
        return []
    gerados = []
    for token in tokens_frase:
        inicio, fim = _numero(token.get('s')), _numero(token.get('e'))
        for tokens_pret in pretendidos:
            janela = _no_intervalo(tokens_pret, inicio, fim)
            if any(_parecida(token.get('norm'), candidato.get('norm'))
                   for candidato in janela):
                continue
            gerados.append(_alerta(
                'pretendido',
                f'"{token.get("original")}" some na versão pretendida: '
                'provável tropeço',
            ))
    return gerados


def calcular(palavras, frases, outras=None):
    """Devolve `{id_da_frase: [{"tipo": ..., "texto": ...}, ...]}`."""
    palavras = list(palavras or [])
    lista_frases = list(frases or ())
    alternativas = []
    pretendidos = []
    for indice, item in enumerate(outras or ()):
        if isinstance(item, dict):
            nome = str(item.get('nome') or f'alternativa {indice + 1}').strip()
            lista = item.get('palavras') or []
        else:
            continue
        tokens = _tokens(lista)
        if nome.lower() == 'pretendido':
            pretendidos.append(tokens)
        else:
            alternativas.append((nome, tokens))

    indices_por_frase = []
    tokens_por_frase = []
    normalizadas = []
    for frase in lista_frases:
        indices = _indices_fala(frase, palavras)
        palavras_frase = [palavras[i] for i in indices]
        indices_por_frase.append(indices)
        tokens_por_frase.append(_tokens(palavras_frase))
        normalizadas.append(_palavras_normalizadas_da_frase(palavras_frase))

    resultado = {}
    for pos, frase in enumerate(lista_frases):
        indices = indices_por_frase[pos]
        if not indices:
            continue
        alertas_frase = []
        alertas_frase.extend(_alertas_abandono(frase, palavras, indices))
        alertas_frase.extend(_alertas_retomada(lista_frases, pos, normalizadas))
        alertas_frase.extend(_alertas_divergencia(tokens_por_frase[pos], alternativas))
        alertas_frase.extend(_alertas_confianca(frase, palavras, indices))
        alertas_frase.extend(_alertas_pretendido(tokens_por_frase[pos], pretendidos))
        if alertas_frase:
            resultado[frase['id']] = alertas_frase
    return resultado


def resumo(alertas):
    """Linha curta com a contagem de alertas por tipo."""
    contagem = {}
    for lista in (alertas or {}).values():
        for alerta in lista or ():
            tipo = alerta.get('tipo')
            contagem[tipo] = contagem.get(tipo, 0) + 1
    partes = [
        f'{contagem[tipo]} {rotulo}'
        for tipo, rotulo in ROTULOS
        if contagem.get(tipo)
    ]
    if not partes:
        return 'Alertas: nenhum.'
    return 'Alertas: ' + ', '.join(partes) + '.'


def _json_opcional(jobs, job_id, relativo):
    caminho = jobs.path(job_id, relativo)
    if not caminho.is_file():
        return None
    try:
        return jobs.read(job_id, relativo)
    except (OSError, ValueError, TypeError):
        return None


def _palavras_de_arquivo(dado):
    if isinstance(dado, dict):
        lista = dado.get('palavras')
    elif isinstance(dado, list):
        lista = dado
    else:
        lista = None
    if not isinstance(lista, list):
        return []
    palavras = []
    for item in lista:
        if not isinstance(item, dict) or item.get('evento'):
            continue
        texto = _texto_palavra(item)
        if not texto:
            continue
        inicio = _numero(item.get('s', item.get('start')))
        fim_bruto = item.get('e', item.get('end'))
        fim = inicio if fim_bruto is None else _numero(fim_bruto, inicio)
        palavras.append(dict(w=texto, s=inicio, e=fim))
    return palavras


def _palavras_do_transcript(dado):
    if not isinstance(dado, dict):
        return []
    segmentos = dado.get('segments')
    if not isinstance(segmentos, list):
        return []
    palavras = []
    for segmento in segmentos:
        if not isinstance(segmento, dict):
            continue
        for item in segmento.get('words') or ():
            if not isinstance(item, dict):
                continue
            texto = _texto_palavra(item)
            if not texto:
                continue
            inicio = _numero(item.get('s', item.get('start')))
            fim_bruto = item.get('e', item.get('end'))
            fim = inicio if fim_bruto is None else _numero(fim_bruto, inicio)
            palavras.append(dict(w=texto, s=inicio, e=fim))
    return palavras


def carregar_fontes(jobs, job_id):
    """Lê as transcrições alternativas opcionais do job.

    Devolve `(outras, fontes)`, com `outras` no formato de `calcular` e
    `fontes` com os nomes efetivamente encontrados.
    """
    outras = []
    fontes = []

    dado = _json_opcional(jobs, job_id, TRANSCRIPT)
    if dado is not None:
        palavras = _palavras_do_transcript(dado)
        if palavras:
            outras.append(dict(nome='whisper', palavras=palavras))
            fontes.append('whisper')

    dado = _json_opcional(jobs, job_id, PRETENDIDO)
    if dado is not None:
        palavras = _palavras_de_arquivo(dado)
        if palavras:
            outras.append(dict(nome='pretendido', palavras=palavras))
            fontes.append('pretendido')

    dado = _json_opcional(jobs, job_id, SEGUNDA_OPINIAO)
    if dado is not None:
        palavras = _palavras_de_arquivo(dado)
        if palavras:
            modelo = dado.get('modelo') if isinstance(dado, dict) else None
            nome = str(modelo or '').strip() or 'segunda-opiniao'
            outras.append(dict(nome=nome, palavras=palavras))
            fontes.append(nome)

    return outras, fontes


def gravar(jobs, job_id, alertas, fontes):
    dado = dict(
        versao=1,
        fontes=list(fontes or []),
        alertas={
            str(frase_id): lista
            for frase_id, lista in (alertas or {}).items()
            if lista
        },
    )
    jobs.write(job_id, ALERTAS, dado)
    return dado


def calcular_do_job(jobs, job_id, palavras, lista_frases):
    """Calcula com as fontes opcionais do job e grava `montagem-alertas.json`."""
    outras, fontes = carregar_fontes(jobs, job_id)
    resultado = calcular(palavras, lista_frases, outras)
    gravar(jobs, job_id, resultado, fontes)
    return resultado, fontes
