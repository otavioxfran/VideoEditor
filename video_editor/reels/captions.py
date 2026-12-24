"""ASS captions: small groups of words with the spoken word highlighted.

The template decides the size, colours, words per group and whether the words sit on a box.
"""
from pathlib import Path

VERDE = '#C6F24E'
BRANCO = '#FFFFFF'
MAX_PALAVRAS = 3
MAX_CARACTERES = 16
PAUSA = 0.5
PONTUACAO = ('.', '?', '!', ',')


def cabecalho(tamanho=86, caixa=False, texto=BRANCO, fonte='Segoe UI Black', escala=100,
              contorno=7, italico=False):
    # BorderStyle 3 = opaque box (BackColour); 1 = outline + shadow.
    borda = '3,14,0' if caixa else f'1,{int(contorno)},2'
    fundo = '&H40000000' if caixa else '&H64000000'
    primaria = '&H00' + ass_color(texto)[2:-1]
    return (
        '[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n'
        '[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, '
        'OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, '
        'Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, '
        'Encoding\n'
        f'Style: L,{fonte},{int(tamanho)},{primaria},{primaria},&H00000000,{fundo},'
        f'1,{1 if italico else 0},0,0,{int(escala)},100,0,0,{borda},5,60,60,0,1\n\n'
        '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, '
        'Text\n'
    )


def ass_time(seconds):
    seconds = max(0.0, float(seconds))
    horas, resto = divmod(seconds, 3600)
    minutos, segundos = divmod(resto, 60)
    return f'{int(horas)}:{int(minutos):02d}:{segundos:05.2f}'


def ass_color(hex_color):
    """#RRGGBB -> &HBBGGRR& (ASS stores colours in BGR order)."""
    value = hex_color.lstrip('#')
    if len(value) != 6:
        raise ValueError(f'cor inválida: {hex_color!r}')
    return f'&H{value[4:6]}{value[2:4]}{value[0:2]}&'


def _escape(text):
    return text.replace('\\', '\\\\').replace('{', '\\{').replace('}', '\\}')


def group_words(words, max_palavras=MAX_PALAVRAS):
    """Same pacing as the prototype: up to 3 words, short pause or punctuation closes."""
    max_caracteres = MAX_CARACTERES + 6 * max(0, max_palavras - MAX_PALAVRAS)
    grupos, grupo = [], []
    for palavra in words:
        texto = str(palavra.get('t') or '').strip()
        if not texto:
            continue
        if grupo and (
            len(grupo) >= max_palavras
            or float(palavra['s']) - float(grupo[-1]['e']) > PAUSA
            or len(' '.join(item['t'] for item in grupo)) > max_caracteres
        ):
            grupos.append(grupo)
            grupo = []
        grupo.append(dict(palavra, t=texto))
        if texto.endswith(PONTUACAO):
            grupos.append(grupo)
            grupo = []
    if grupo:
        grupos.append(grupo)
    return grupos


def _segments(grupo):
    """Intervals of the group: one per word plus the white pauses between them."""
    atual = float(grupo[0]['s'])
    for indice, palavra in enumerate(grupo):
        inicio = max(atual, float(palavra['s']))
        fim = max(inicio + 0.04, float(palavra['e']))
        if inicio > atual:
            yield atual, inicio, None
        yield inicio, fim, indice
        atual = fim


def dividir_intervalo(inicio, fim, trocas):
    """Split [inicio, fim) at every scene-change time inside it (sorted, no duplicates)."""
    pedacos, atual = [], float(inicio)
    fim = float(fim)
    for troca in sorted(set(float(item) for item in (trocas or ()))):
        if atual + 1e-6 < troca < fim - 1e-6:
            pedacos.append((atual, troca))
            atual = troca
    if fim > atual + 1e-6:
        pedacos.append((atual, fim))
    return pedacos


def _text(grupo, destaque, verde, branco, cores=None):
    partes = []
    for indice, palavra in enumerate(grupo):
        texto = _escape(palavra['t'].upper())
        if cores:
            texto = f'{{\\c{cores[indice]}}}{texto}'
        elif indice == destaque:
            texto = f'{{\\c{verde}}}{texto}{{\\c{branco}}}'
        partes.append(texto)
    return ' '.join(partes)


def build_ass(words, path, y=1560, verde=VERDE, branco=BRANCO, tamanho=86,
              max_palavras=MAX_PALAVRAS, caixa=False, fonte='Segoe UI Black', escala=100,
              contorno=7, italico=False, y_por_tempo=None, trocas=None, cores_ciclo=None,
              blur_entrada=False):
    """Write the ASS file and return its path.

    Optional scene-template extensions keep the old defaults untouched:
    `y_por_tempo(t)` places each event by the scene at that instant, `trocas` splits
    events crossing a scene change, `cores_ciclo` cycles colours per word and
    `blur_entrada` adds a 2-frame blur-in (\blur with \t).
    """
    verde_ass, branco_ass = ass_color(verde), ass_color(branco)
    paleta = [ass_color(cor) for cor in cores_ciclo] if cores_ciclo else None
    linhas = []
    indice_palavra = 0
    for grupo in group_words(words, max_palavras=max_palavras):
        cores_grupo = None
        if paleta:
            cores_grupo = [paleta[(indice_palavra + i) % len(paleta)]
                           for i in range(len(grupo))]
        indice_palavra += len(grupo)
        for inicio, fim, destaque in _segments(grupo):
            if fim - inicio < 0.01:
                continue
            texto = _text(grupo, destaque, verde_ass, branco_ass, cores_grupo)
            for parte_inicio, parte_fim in dividir_intervalo(inicio, fim, trocas):
                if parte_fim - parte_inicio < 0.01:
                    continue
                pos_y = int(y_por_tempo(parte_inicio)) if y_por_tempo else int(y)
                extra = '\\blur8\\t(0,67,\\blur0)' if blur_entrada else ''
                linhas.append(
                    f'Dialogue: 0,{ass_time(parte_inicio)},{ass_time(parte_fim)},L,,0,0,0,,'
                    f'{{\\pos(540,{pos_y}){extra}}}{texto}'
                )
    destino = Path(path)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(cabecalho(tamanho, caixa, branco, fonte, escala, contorno, italico)
                       + '\n'.join(linhas) + ('\n' if linhas else ''),
                       encoding='utf-8')
    return destino
