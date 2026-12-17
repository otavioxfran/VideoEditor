"""Alertas automáticos sobre o verbatim para ajudar a decisão editorial.

Os alertas não decidem nada: só chamam atenção para trechos que costumam ser
tropeço, take repetido ou ruído de transcrição. A decisão continua sendo das
regras editoriais e, no fim, de quem escolhe o que fica.
"""
import difflib
import re
import unicodedata

from video_editor.montagem import frases as frases_mod
from video_editor.verbatim import normalizar_numeros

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
MAX_ALERTAS_TIPO = 3
MAX_FRASES_RETOMADA = 2
JANELA_RETOMADA = 30.0

# Muletas não geram alerta de divergência nem de versão pretendida. Ficam
# separadas as formas com acento para não confundir "é" com a conjunção "e",
# mas a comparação normaliza acento dos dois lados.
MULETAS = {
    'é', 'eh', 'ehh', 'ehhh', 'hã', 'ãh', 'ah', 'ahh', 'hum', 'hmm', 'ahn',
    'né', 'ne', 'ã',
}

# Palavras funcionais curtas (até 3 letras): artigos, preposições, pronomes
# curtos e partículas. Não geram alerta, salvo quando marcadas com `corte`.
PALAVRAS_FUNCIONAIS = {
    'a', 'o', 'as', 'os', 'um', 'uma',
    'de', 'do', 'da', 'dos', 'das', 'em', 'no', 'na', 'nos', 'nas',
    'ao', 'aos', 'por', 'pra', 'pro', 'pras', 'pros', 'com', 'sem',
    'e', 'ou', 'mas', 'se', 'que', 'nem',
    'eu', 'tu', 'ele', 'ela', 'te', 'me', 'ti', 'si', 'lhe',
    'meu', 'sua', 'seu', 'teu', 'num', 'não',
    'só', 'são', 'tá', 'tô', 'já', 'lá', 'cá', 'aí', 'ó', 'ali',
}

# Equivalências faladas: os dois lados viram a mesma forma canônica.
EQUIVALENCIAS = {
    'pro': 'para', 'pra': 'para', 'pros': 'para', 'pras': 'para',
    'ta': 'esta', 'to': 'estou', 'ce': 'voce', 'num': 'nao',
    'porque': 'porque',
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


def _sem_acento(texto):
    decomposto = unicodedata.normalize('NFKD', str(texto).lower())
    return ''.join(ch for ch in decomposto if not unicodedata.combining(ch))


def _normalizada_simples(texto):
    return ''.join(re.findall(r'[a-z]+', _sem_acento(texto)))


_IGNORADAS_NORM = {
    _normalizada_simples(palavra)
    for palavra in (MULETAS | PALAVRAS_FUNCIONAIS)
    if _normalizada_simples(palavra)
}


def _eh_ignorada(token):
    if token.get('corte'):
        return False
    bruto = _sem_acento(token.get('original', ''))
    if token.get('num'):
        return _normalizada_simples(bruto) in _IGNORADAS_NORM
    partes = re.findall(r'[a-z]+', bruto)
    if len(partes) > 1:
        return all(parte in _IGNORADAS_NORM for parte in partes)
    return bool(partes) and partes[0] in _IGNORADAS_NORM


def _valor_saida_numerica(texto):
    """Converte a saída de `normalizar_numeros` em dígitos; None se não for número.

    O normalizador do projeto às vezes quebra compostos depois de "mil" em
    duas partes numéricas seguidas; nesse caso o valor é a soma delas.
    """
    texto = str(texto).strip()
    if not texto:
        return None
    resto = re.sub(r'\d+(?:,\d+)?%?', ' ', texto)
    if resto.strip():
        return None
    partes = re.findall(r'\d+(?:,\d+)?%?', texto)
    if not partes:
        return None
    tem_porcento = any(parte.endswith('%') for parte in partes)
    total = 0
    for parte in partes:
        digitos = re.sub(r'[^\d]', '', parte)
        if not digitos:
            return None
        total += int(digitos)
    return f'{total}%' if tem_porcento else str(total)


def _tokens(palavras):
    """Tokens normalizados (números agrupados) com tempo, corte e ignorada.

    Separa pontuação grudada em vários tokens, normaliza números por extenso
    com `normalizar_numeros`, remove separadores de algarismos e aplica
    equivalências faladas.
    """
    brutos = []
    for palavra in palavras or ():
        if not isinstance(palavra, dict) or palavra.get('evento'):
            continue
        texto = _texto_palavra(palavra)
        if not texto:
            continue
        inicio = _numero(palavra.get('s', palavra.get('start')))
        fim_bruto = palavra.get('e', palavra.get('end'))
        fim = inicio if fim_bruto is None else _numero(fim_bruto, inicio)
        corte = bool(palavra.get('corte')) or texto.rstrip().endswith('-')
        brutos.append(dict(texto=texto, s=inicio, e=fim, corte=corte))
    if not brutos:
        return []

    # Junta separador numérico que ficou isolado numa palavra vizinha.
    agrupados = []
    for item in brutos:
        if agrupados:
            anterior = agrupados[-1]
            if (re.search(r'\d\s*$', anterior['texto'])
                    and re.match(r'^\s*[.,]\s*\d', item['texto'])):
                anterior['texto'] = (
                    anterior['texto'].rstrip() + item['texto'].lstrip())
                anterior['e'] = item['e']
                anterior['corte'] = anterior['corte'] or item['corte']
                continue
        agrupados.append(dict(item))

    pedacos = []
    for item in agrupados:
        texto = item['texto']
        texto = re.sub(r'(?<=\d)\s*[.,]\s*(?=\d)', '', texto)
        texto = re.sub(r'(?<=\d)\s+(?=\d)', '', texto)
        for achado in re.findall(r'\d+(?:[.,]\d+)*%?|[^\W\d_]+', texto):
            base = _sem_acento(achado)
            if re.match(r'\d', base):
                norm = re.sub(r'[.,%]', '', base)
                pedacos.append(dict(
                    w=achado, norm=norm, num=True, original=achado,
                    s=item['s'], e=item['e'], corte=item['corte'],
                ))
            else:
                pedacos.append(dict(
                    w=base, norm=base, num=False, original=achado,
                    s=item['s'], e=item['e'], corte=item['corte'],
                ))

    tokens = []
    i = 0
    while i < len(pedacos):
        pedaco = pedacos[i]
        if pedaco['num']:
            j = i + 1
            if (j + 1 < len(pedacos)
                    and not pedacos[j]['num'] and pedacos[j]['norm'] == 'por'
                    and not pedacos[j + 1]['num']
                    and pedacos[j + 1]['norm'] in ('cento', 'cem')):
                j += 2
            trecho = pedacos[i:j]
            tokens.append(dict(
                norm=pedaco['norm'], num=True,
                original=' '.join(item['original'] for item in trecho),
                s=trecho[0]['s'], e=trecho[-1]['e'],
                corte=any(item['corte'] for item in trecho),
            ))
            i = j
            continue
        achado = None
        limite = min(len(pedacos), i + 12)
        for j in range(limite, i, -1):
            trecho = pedacos[i:j]
            if any(item['num'] for item in trecho):
                continue
            convertido = _valor_saida_numerica(normalizar_numeros(
                ' '.join(item['norm'] for item in trecho)))
            if convertido is not None:
                achado = (j, convertido)
                break
        if achado is not None:
            j, convertido = achado
            trecho = pedacos[i:j]
            tokens.append(dict(
                norm=re.sub(r'[.,%]', '', convertido),
                num=True,
                original=' '.join(item['original'] for item in trecho),
                s=trecho[0]['s'], e=trecho[-1]['e'],
                corte=any(item['corte'] for item in trecho),
            ))
            i = j
        else:
            tokens.append(dict(
                norm=pedaco['norm'], num=False,
                original=pedaco['original'],
                s=pedaco['s'], e=pedaco['e'], corte=pedaco['corte'],
            ))
            i += 1

    for token in tokens:
        if not token['num']:
            token['norm'] = EQUIVALENCIAS.get(token['norm'], token['norm'])

    # "por que"/"por quê" = "porque": junta o par num token só.
    saida = []
    i = 0
    while i < len(tokens):
        atual = dict(tokens[i])
        if (not atual['num'] and atual['norm'] == 'por'
                and i + 1 < len(tokens)
                and not tokens[i + 1]['num']
                and tokens[i + 1]['norm'] == 'que'):
            seguinte = tokens[i + 1]
            atual = dict(
                norm='porque', num=False,
                original=f"{atual['original']} {seguinte['original']}",
                s=atual['s'], e=seguinte['e'],
                corte=atual['corte'] or seguinte['corte'],
            )
            i += 2
        else:
            i += 1
        atual['ign'] = _eh_ignorada(atual)
        saida.append(atual)
    return saida


def _parecida(a, b):
    if not a or not b:
        return False
    if a == b:
        return True
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= SIMILARIDADE_MINIMA


def _parecida_juncao(a, b):
    if not _parecida(a, b):
        return False
    return abs(len(a) - len(b)) <= 1


def _numeros_casam(a, b):
    a = re.sub(r'\D', '', str(a))
    b = re.sub(r'\D', '', str(b))
    if not a or not b:
        return False
    if a == b or a.startswith(b) or b.startswith(a):
        return True
    # Número redondo casa com o prefixo significativo do número mais preciso.
    sem_zeros_a = a.rstrip('0') or '0'
    sem_zeros_b = b.rstrip('0') or '0'
    return b.startswith(sem_zeros_a) or a.startswith(sem_zeros_b)


def _token_casa(a, b):
    if a.get('num') and b.get('num'):
        return _numeros_casam(a.get('norm'), b.get('norm'))
    if bool(a.get('num')) != bool(b.get('num')):
        return False
    if a.get('norm') == b.get('norm'):
        return True
    return _parecida(a.get('norm'), b.get('norm'))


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


def _eh_take_posterior(lista_frases, pos, normalizadas):
    """Frase atual é take posterior de uma retomada (frase anterior próxima)."""
    if pos >= len(normalizadas):
        return False
    atual = normalizadas[pos]
    if len(atual) < 2:
        return False
    frase = lista_frases[pos]
    for passo in range(1, MAX_FRASES_RETOMADA + 1):
        anterior_pos = pos - passo
        if anterior_pos < 0:
            break
        anterior = lista_frases[anterior_pos]
        distancia = _numero(frase.get('s')) - _numero(anterior.get('e'))
        if distancia > JANELA_RETOMADA:
            break
        outra = normalizadas[anterior_pos]
        if len(outra) < 2:
            continue
        comum = 0
        for a, b in zip(outra, atual):
            if a != b:
                break
            comum += 1
        if comum >= 2:
            return True
        if len(outra) <= len(atual) and atual[:len(outra)] == outra:
            return True
    return False


def _nucleo_da_janela(janela, inicio, fim):
    if not janela:
        return []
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
    return nucleo


def _ouvido_da_janela(janela, inicio, fim):
    nucleo = _nucleo_da_janela(janela, inicio, fim)
    return ' '.join(
        str(token.get('original', '')).strip()
        for token in nucleo
        if str(token.get('original', '')).strip()
    )


def _token_presente(token, indice, tokens_frase, janela):
    if any(_token_casa(token, candidato) for candidato in janela):
        return True
    if token.get('num'):
        return False
    for primeiro, segundo in zip(janela, janela[1:]):
        if primeiro.get('num') or segundo.get('num'):
            continue
        junto = primeiro.get('norm', '') + segundo.get('norm', '')
        if _parecida_juncao(token.get('norm'), junto):
            return True
    for passo in (-1, 1):
        pos = indice + passo
        if pos < 0 or pos >= len(tokens_frase):
            continue
        vizinho = tokens_frase[pos]
        if vizinho.get('num'):
            continue
        if passo < 0:
            junto = vizinho.get('norm', '') + token.get('norm', '')
        else:
            junto = token.get('norm', '') + vizinho.get('norm', '')
        for candidato in janela:
            if candidato.get('num'):
                continue
            if _parecida_juncao(junto, candidato.get('norm')):
                return True
    return False


def _assinatura_janela(janela):
    partes = []
    for token in janela:
        if token.get('corte'):
            partes.append(token.get('norm'))
            continue
        if token.get('num'):
            if token.get('ign'):
                continue
            partes.append(token.get('norm'))
            continue
        if token.get('norm') in _IGNORADAS_NORM:
            continue
        partes.append(token.get('norm'))
    return tuple(partes)


def _nomes_lista(nomes):
    if len(nomes) <= 1:
        return nomes[0] if nomes else ''
    if len(nomes) == 2:
        return f'{nomes[0]} e {nomes[1]}'
    return ', '.join(nomes[:-1]) + ' e ' + nomes[-1]


def _alertas_divergencia(tokens_frase, alternativas):
    if not alternativas or not tokens_frase:
        return []
    gerados = []
    for indice, token in enumerate(tokens_frase):
        if token.get('ign'):
            continue
        janelas = []
        for nome, tokens_alt in alternativas:
            janela = _no_intervalo(
                tokens_alt, _numero(token.get('s')), _numero(token.get('e')))
            presente = _token_presente(
                token, indice, tokens_frase, janela)
            janelas.append((nome, janela, presente))
        if any(presente for _nome, _janela, presente in janelas):
            continue
        if len(janelas) == 1:
            nome, janela, _presente = janelas[0]
            ouvido = _ouvido_da_janela(
                janela, _numero(token.get('s')), _numero(token.get('e')))
            if not ouvido:
                ouvido = '(nada)'
            gerados.append(_alerta(
                'divergencia',
                f'"{token.get("original")}" não aparece em {nome} '
                f'(ouviu: "{ouvido}")',
            ))
            continue
        assinaturas = [
            _assinatura_janela(_nucleo_da_janela(
                janela, _numero(token.get('s')), _numero(token.get('e'))))
            for _nome, janela, _presente in janelas
        ]
        if any(assinatura != assinaturas[0] for assinatura in assinaturas[1:]):
            continue
        nomes = [nome for nome, _janela, _presente in janelas]
        comum = assinaturas[0]
        ouvido = ' '.join(comum) if comum else '(nada)'
        gerados.append(_alerta(
            'divergencia',
            f'"{token.get("original")}" — {_nomes_lista(nomes)} '
            f'ouviram "{ouvido}"',
        ))
    return gerados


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


def _aparece_nas_fontes(token, fontes_tokens):
    for tokens_fonte in fontes_tokens:
        for candidato in tokens_fonte:
            if _token_casa(token, candidato):
                return True
        if token.get('num'):
            continue
        for primeiro, segundo in zip(tokens_fonte, tokens_fonte[1:]):
            if primeiro.get('num') or segundo.get('num'):
                continue
            junto = primeiro.get('norm', '') + segundo.get('norm', '')
            if _parecida_juncao(token.get('norm'), junto):
                return True
    return False


def _alertas_pretendido(tokens_frase, pretendidos, fontes_tokens,
                        suprimir=False):
    if suprimir or not pretendidos or not tokens_frase:
        return []
    gerados = []
    for tokens_pret in pretendidos:
        status = []
        for indice, token in enumerate(tokens_frase):
            if token.get('ign'):
                status.append(None)
                continue
            janela = _no_intervalo(
                tokens_pret, _numero(token.get('s')), _numero(token.get('e')))
            presente = _token_presente(
                token, indice, tokens_frase, janela)
            status.append(not presente)
        grupos = []
        inicio = fim = None
        for indice, valor in enumerate(status):
            if valor is None:
                continue
            if valor:
                if inicio is None:
                    inicio = indice
                fim = indice
            else:
                if inicio is not None:
                    grupos.append((inicio, fim))
                    inicio = fim = None
        if inicio is not None:
            grupos.append((inicio, fim))
        for ini, final in grupos:
            trecho = tokens_frase[ini:final + 1]
            nao_ignoradas = sum(
                1 for token in trecho if not token.get('ign'))
            sem_fonte = any(
                status[pos] is True
                and not _aparece_nas_fontes(tokens_frase[pos], fontes_tokens)
                for pos in range(ini, final + 1)
            )
            if nao_ignoradas < 2 and not sem_fonte:
                continue
            texto_trecho = ' '.join(
                str(token.get('original', '')).strip()
                for token in trecho
                if str(token.get('original', '')).strip()
            )
            texto = f'trecho "{texto_trecho}" some na versão pretendida'
            if gerados and any(a['texto'] == texto for a in gerados):
                continue
            gerados.append(_alerta('pretendido', texto))
    return gerados


def _limitar_por_tipo(alertas_frase):
    ordem = []
    por_tipo = {}
    for alerta in alertas_frase:
        tipo = alerta.get('tipo')
        if tipo not in por_tipo:
            por_tipo[tipo] = []
            ordem.append(tipo)
        por_tipo[tipo].append(alerta)
    resultado = []
    for tipo in ordem:
        lista = por_tipo[tipo]
        if len(lista) > MAX_ALERTAS_TIPO:
            resultado.extend(lista[:MAX_ALERTAS_TIPO])
            resultado.append(_alerta(
                tipo, f'+{len(lista) - MAX_ALERTAS_TIPO}'))
        else:
            resultado.extend(lista)
    return resultado


def calcular(palavras, frases, outras=None):
    """Devolve `{id_da_frase: [{"tipo": ..., "texto": ...}, ...]}`."""
    palavras = list(palavras or [])
    lista_frases = list(frases or ())
    alternativas = []
    pretendidos = []
    fontes_tokens = []
    for indice, item in enumerate(outras or ()):
        if isinstance(item, dict):
            nome = str(item.get('nome') or f'alternativa {indice + 1}').strip()
            lista = item.get('palavras') or []
        else:
            continue
        tokens = _tokens(lista)
        fontes_tokens.append(tokens)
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
        suprimir_pretendido = _eh_take_posterior(
            lista_frases, pos, normalizadas)
        alertas_frase.extend(_alertas_pretendido(
            tokens_por_frase[pos], pretendidos, fontes_tokens,
            suprimir=suprimir_pretendido))
        alertas_frase = _limitar_por_tipo(alertas_frase)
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
