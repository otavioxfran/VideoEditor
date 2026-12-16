"""Conferência do texto decidido contra a transcrição literal do vídeo final.

Compara sequências de palavras normalizadas com `difflib.SequenceMatcher`,
ignorando diferenças triviais (números por extenso × algarismo, pra/para,
tá/está e muletas isoladas). Devolve faltando, sobrando, trocadas, taxa de
acerto e um markdown curto.
"""
import difflib
import re
import unicodedata

MULETAS_ISOLADAS = {'hã', 'ãh', 'hum', 'hmm', 'ahn', 'eh', 'ehh', 'é', 'éé', 'ééé', 'ã'}

UNIDADES = {
    'zero': 0, 'um': 1, 'uma': 1, 'dois': 2, 'duas': 2, 'três': 3, 'tres': 3,
    'quatro': 4, 'cinco': 5, 'seis': 6, 'sete': 7, 'oito': 8, 'nove': 9,
    'dez': 10, 'onze': 11, 'doze': 12, 'treze': 13, 'quatorze': 14,
    'catorze': 14, 'quinze': 15, 'dezesseis': 16, 'dezessete': 17,
    'dezoito': 18, 'dezenove': 19, 'vinte': 20, 'trinta': 30, 'quarenta': 40,
    'cinquenta': 50, 'sessenta': 60, 'setenta': 70, 'oitenta': 80,
    'noventa': 90, 'cem': 100, 'cento': 100, 'duzentos': 200, 'duzentas': 200,
    'trezentos': 300, 'trezentas': 300, 'quatrocentos': 400, 'quinhentos': 500,
    'seiscentos': 600, 'setecentos': 700, 'oitocentos': 800, 'novecentos': 900,
}
MULTIPLICADORES = {
    'mil': 1e3, 'milhão': 1e6, 'milhões': 1e6, 'milhao': 1e6, 'milhoes': 1e6,
    'bilhão': 1e9, 'bilhões': 1e9, 'bilhao': 1e9, 'bilhoes': 1e9,
    'trilhão': 1e12, 'trilhões': 1e12,
}
_TOKEN_RE = re.compile(r'R?\$?\d[\d.,]*%?|[^\W\d_]+')
_DIGITO_RE = re.compile(r'^\d{1,3}(?:\.\d{3})+(?:,\d+)?$|^\d+(?:,\d+)?$|^\d+(?:\.\d+)?$')


def _sem_acento(texto):
    texto = unicodedata.normalize('NFKD', str(texto).lower())
    return ''.join(ch for ch in texto if not unicodedata.combining(ch))


def _nf(texto):
    return re.sub(r'[^a-z0-9]+', '', _sem_acento(texto))


def _valor_digitos(bruto):
    tok = bruto.strip().lower().lstrip('r$').rstrip('.,')
    tok = tok.strip('%')
    if not tok or not _DIGITO_RE.match(tok):
        return None
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})+(?:,\d+)?', tok):
        tok = tok.replace('.', '').replace(',', '.')
    elif ',' in tok:
        tok = tok.replace(',', '.')
    elif re.fullmatch(r'\d+\.\d+', tok) and len(tok.split('.')[1]) == 3:
        tok = tok.replace('.', '')
    try:
        return float(tok)
    except ValueError:
        return None


def _formatar_numero(valor):
    if abs(valor - round(valor)) < 1e-9:
        return str(int(round(valor)))
    return ('%f' % valor).rstrip('0').rstrip('.')


def _extrair_palavras(palavras):
    if isinstance(palavras, dict):
        palavras = palavras.get('palavras', [])
    itens = []
    for indice, palavra in enumerate(palavras or ()):
        if isinstance(palavra, dict):
            if palavra.get('evento'):
                continue
            bruto = palavra.get('w', palavra.get('word', palavra.get('text', '')))
            s = float(palavra.get('s', palavra.get('start', 0.0)) or 0.0)
            e = float(palavra.get('e', palavra.get('end', s)) or s)
        else:
            bruto, s, e = str(palavra), 0.0, 0.0
        texto = str(bruto).strip()
        if not texto:
            continue
        for achado in _TOKEN_RE.finditer(texto):
            raw = achado.group(0)
            itens.append(dict(
                raw=raw,
                raw_lower=raw.lower(),
                nf=_nf(raw),
                s=s,
                e=e,
                palavra=texto,
                indice=indice,
            ))
    return itens


def _canonizar(palavras):
    """Lista de tokens canônicos com tempo e texto original."""
    tokens = _extrair_palavras(palavras)
    saida = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        nf = token['nf']
        if token['raw_lower'] in MULETAS_ISOLADAS:
            i += 1
            continue
        valor = None
        j = i + 1
        primeiro_caractere = token['raw'][:1]
        numero_digito = primeiro_caractere.isdigit() or token['raw_lower'].startswith('r$')
        if numero_digito:
            valor = _valor_digitos(token['raw'])
            if valor is not None:
                while j < len(tokens) and tokens[j]['nf'] in MULTIPLICADORES:
                    valor *= MULTIPLICADORES[tokens[j]['nf']]
                    j += 1
                if (j + 1 < len(tokens) and tokens[j]['nf'] == 'por'
                        and tokens[j + 1]['nf'] == 'cento'):
                    j += 2
        elif nf in UNIDADES:
            total, atual = 0.0, float(UNIDADES[nf])
            j = i + 1
            while j < len(tokens):
                proximo = tokens[j]['nf']
                if (proximo == 'e' and j + 1 < len(tokens)
                        and tokens[j + 1]['nf'] in UNIDADES):
                    atual += float(UNIDADES[tokens[j + 1]['nf']])
                    j += 2
                elif (proximo in UNIDADES and UNIDADES[proximo] < atual
                      and proximo not in ('um', 'uma')):
                    atual += float(UNIDADES[proximo])
                    j += 1
                elif proximo in MULTIPLICADORES:
                    total += max(atual, 1.0) * MULTIPLICADORES[proximo]
                    atual = 0.0
                    j += 1
                    if (j + 1 < len(tokens) and tokens[j]['nf'] == 'e'
                            and tokens[j + 1]['nf'] in UNIDADES):
                        atual = float(UNIDADES[tokens[j + 1]['nf']])
                        j += 2
                else:
                    break
            valor = total + atual
            if (j + 1 < len(tokens) and tokens[j]['nf'] == 'por'
                    and tokens[j + 1]['nf'] == 'cento'):
                j += 2
        elif nf in MULTIPLICADORES:
            valor = float(MULTIPLICADORES[nf])
            j = i + 1
            if (j + 1 < len(tokens) and tokens[j]['nf'] == 'e'
                    and tokens[j + 1]['nf'] in UNIDADES):
                valor += float(UNIDADES[tokens[j + 1]['nf']])
                j += 2
        if valor is not None:
            trecho = tokens[i:j]
            originais, vistos = [], set()
            for item in trecho:
                if item['indice'] not in vistos:
                    vistos.add(item['indice'])
                    originais.append(item['palavra'])
            original = ' '.join(originais) if len(trecho) > 1 else trecho[0]['palavra']
            saida.append(dict(
                norm=_formatar_numero(valor),
                original=original.strip(),
                s=trecho[0]['s'],
                e=trecho[-1]['e'],
            ))
            i = j
            continue
        if nf:
            if nf == 'pra':
                nf = 'para'
            elif nf == 'ta':
                nf = 'esta'
            saida.append(dict(
                norm=nf,
                original=token['palavra'],
                s=token['s'],
                e=token['e'],
            ))
        i += 1
    return saida


def _tempo_vizinho(final, j):
    if j > 0:
        return final[j - 1]['e']
    if j < len(final):
        return final[j]['s']
    return final[-1]['e'] if final else 0.0


def texto_markdown(resultado):
    def fmt_tempo(t):
        total = round(max(0.0, float(t or 0.0)) * 10) / 10
        minutos, resto = divmod(total, 60)
        return f'{int(minutos)}:{resto:04.1f}'

    linhas = [
        '# Conferência da montagem',
        '',
        f"- Taxa de acerto: {resultado['taxa_acerto'] * 100:.1f}% "
        f"({resultado.get('acertos', 0)}/{resultado.get('total', 0)} palavras)",
        f"- Faltando: {len(resultado['faltando'])}",
        f"- Sobrando: {len(resultado['sobrando'])}",
        f"- Trocadas: {len(resultado['trocadas'])}",
        '',
        '## Faltando',
    ]
    if resultado['faltando']:
        for item in resultado['faltando']:
            linhas.append(
                f"- `{item['palavra']}` (tempo final ~{fmt_tempo(item.get('tempo', 0))})"
            )
    else:
        linhas.append('Nenhuma.')
    linhas.extend(['', '## Sobrando'])
    if resultado['sobrando']:
        for item in resultado['sobrando']:
            linhas.append(
                f"- `{item['palavra']}` ({fmt_tempo(item.get('s', 0))}–"
                f"{fmt_tempo(item.get('e', 0))})"
            )
    else:
        linhas.append('Nenhuma.')
    linhas.extend(['', '## Trocadas'])
    if resultado['trocadas']:
        for item in resultado['trocadas']:
            linhas.append(
                f"- esperado `{item['esperado']}` × final `{item['final']}` "
                f"({fmt_tempo(item.get('tempo', 0))})"
            )
    else:
        linhas.append('Nenhuma.')
    linhas.append('')
    return '\n'.join(linhas)


def conferir(palavras_decididas, palavras_final):
    """Compara o texto decidido com a transcrição literal do vídeo final."""
    esperadas = _canonizar(palavras_decididas)
    finais = _canonizar(palavras_final)
    matcher = difflib.SequenceMatcher(
        a=[x['norm'] for x in esperadas],
        b=[x['norm'] for x in finais],
        autojunk=False,
    )
    faltando, sobrando, trocadas = [], [], []
    acertos = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            acertos += i2 - i1
        elif tag == 'delete':
            tempo = _tempo_vizinho(finais, j1)
            for item in esperadas[i1:i2]:
                faltando.append(dict(
                    palavra=item['original'], normalizada=item['norm'],
                    tempo=round(float(tempo), 3),
                ))
        elif tag == 'insert':
            for item in finais[j1:j2]:
                sobrando.append(dict(
                    palavra=item['original'], normalizada=item['norm'],
                    s=round(float(item['s']), 3), e=round(float(item['e']), 3),
                    tempo=round(float(item['s']), 3),
                ))
        else:  # replace
            bloco_a, bloco_b = esperadas[i1:i2], finais[j1:j2]
            pares = min(len(bloco_a), len(bloco_b))
            for k in range(pares):
                trocadas.append(dict(
                    esperado=bloco_a[k]['original'],
                    normalizada_esperada=bloco_a[k]['norm'],
                    final=bloco_b[k]['original'],
                    normalizada_final=bloco_b[k]['norm'],
                    tempo=round(float(bloco_b[k]['s']), 3),
                ))
            tempo = _tempo_vizinho(finais, j2)
            for item in bloco_a[pares:]:
                faltando.append(dict(
                    palavra=item['original'], normalizada=item['norm'],
                    tempo=round(float(tempo), 3),
                ))
            for item in bloco_b[pares:]:
                sobrando.append(dict(
                    palavra=item['original'], normalizada=item['norm'],
                    s=round(float(item['s']), 3), e=round(float(item['e']), 3),
                    tempo=round(float(item['s']), 3),
                ))
    total = max(len(esperadas), len(finais))
    if total == 0:
        taxa = 1.0
    else:
        taxa = acertos / total
    resultado = dict(
        faltando=faltando,
        sobrando=sobrando,
        trocadas=trocadas,
        taxa_acerto=round(taxa, 4),
        acertos=acertos,
        total=total,
        total_esperado=len(esperadas),
        total_final=len(finais),
    )
    resultado['markdown'] = texto_markdown(resultado)
    return resultado


def palavras_decididas(palavras, lista_frases, decisao):
    """Palavras do verbatim que deveriam ficar segundo a decisão (sem eventos)."""
    from video_editor.montagem import bordas
    motivos = bordas._motivos_por_palavra(palavras, lista_frases, decisao)
    bordas._aplicar_eventos(motivos, palavras)
    return [
        dict(palavra, w=palavra.get('w', ''), s=float(palavra.get('s', 0.0)),
             e=float(palavra.get('e', 0.0)))
        for i, palavra in enumerate(palavras)
        if motivos[i] is None and not palavra.get('evento')
    ]
