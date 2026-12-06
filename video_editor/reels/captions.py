"""ASS captions: groups of up to three words with the spoken word in green."""
from pathlib import Path

VERDE = '#C6F24E'
BRANCO = '#FFFFFF'
POSICOES = {'A': 1560, 'B': 1380, 'C': 1640}
MAX_PALAVRAS = 3
MAX_CARACTERES = 16
PAUSA = 0.5
PONTUACAO = ('.', '?', '!', ',')

CABECALHO = (
    '[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n'
    '[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, '
    'OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, '
    'Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, '
    'Encoding\n'
    'Style: L,Segoe UI Black,86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,'
    '100,100,0,0,1,7,2,5,60,60,0,1\n\n'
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


def group_words(words):
    """Same pacing as the prototype: up to 3 words, short pause or punctuation closes."""
    grupos, grupo = [], []
    for palavra in words:
        texto = str(palavra.get('t') or '').strip()
        if not texto:
            continue
        if grupo and (
            len(grupo) >= MAX_PALAVRAS
            or float(palavra['s']) - float(grupo[-1]['e']) > PAUSA
            or len(' '.join(item['t'] for item in grupo)) > MAX_CARACTERES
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


def _text(grupo, destaque, verde, branco):
    partes = []
    for indice, palavra in enumerate(grupo):
        texto = _escape(palavra['t'].upper())
        if indice == destaque:
            texto = f'{{\\c{verde}}}{texto}{{\\c{branco}}}'
        partes.append(texto)
    return ' '.join(partes)


def build_ass(words, path, y=1560, verde=VERDE, branco=BRANCO):
    """Write the ASS file and return its path."""
    verde_ass, branco_ass = ass_color(verde), ass_color(branco)
    linhas = []
    for grupo in group_words(words):
        for inicio, fim, destaque in _segments(grupo):
            if fim - inicio < 0.01:
                continue
            texto = _text(grupo, destaque, verde_ass, branco_ass)
            linhas.append(
                f'Dialogue: 0,{ass_time(inicio)},{ass_time(fim)},L,,0,0,0,,'
                f'{{\\pos(540,{int(y)})}}{texto}'
            )
    destino = Path(path)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(CABECALHO + '\n'.join(linhas) + ('\n' if linhas else ''),
                       encoding='utf-8')
    return destino
