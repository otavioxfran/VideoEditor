"""Molde M: every number the speaker says pops big on screen ("graphic yap").

Reads the transcript words, joins the pieces Whisper splits ("1" ",5" "trilhão",
"82" "%", "R" "$2") and appends one ASS event per number to the caption file.
"""
import re

from . import empilhado
from .captions import _escape, ass_time

Y = 1300
TAMANHO = 210
LARGURA_MAX = 980
COR = '&H00D4FF&'  # yellow, in ASS BGR
DURACAO = 2.2
MINIMO = 0.8

MULTIPLICADORES = {'mil', 'milhão', 'milhões', 'bilhão', 'bilhões', 'trilhão', 'trilhões'}
UNIDADES = {'horas', 'hora', 'anos', 'dias', 'vezes', 'votos', 'pessoas', 'países',
            'pedidos', 'funcionários', 'moradores', 'mensagens'}
PREFIXOS = {'reais': 'R$ ', 'real': 'R$ ', 'dólares': 'US$ ', 'dólar': 'US$ '}
PONTUACAO = '.,!?;:'


def _limpo(texto):
    return texto.strip().rstrip(PONTUACAO).strip()


def _e_ano(nucleo):
    return re.fullmatch(r'(19|20)\d\d', nucleo) is not None


def extract_numbers(words):
    """[(start, text)] for every number worth showing, in order."""
    achados, i = [], 0
    while i < len(words):
        texto = _limpo(words[i]['t'])
        inicio = words[i]['s']
        prefixo = ''
        if texto.upper().startswith('R$') and len(texto) > 2:
            prefixo, texto = 'R$ ', texto[2:]
        elif texto.upper() == 'R' and i + 1 < len(words) and _limpo(words[i + 1]['t']).startswith('$'):
            prefixo, i = 'R$ ', i + 1
            texto = _limpo(words[i]['t'])[1:]
        texto = texto.lstrip('$')
        if not re.match(r'^\d', texto):
            i += 1
            continue
        nucleo, j = texto, i + 1
        decimal = porcento = False
        while j < len(words):
            seguinte = words[j]['t'].strip()
            if re.fullmatch(r'[,.]\d+[.,!?]?', seguinte):
                nucleo += _limpo(seguinte)
                decimal = True
            elif _limpo(seguinte) == '%' or seguinte.startswith('%'):
                porcento = True
            else:
                break
            j += 1
        if nucleo.endswith('%'):
            nucleo, porcento = nucleo[:-1], True
        sufixo = '%' if porcento else ''
        extra = ''
        if j < len(words) and _limpo(words[j]['t']).lower() in MULTIPLICADORES:
            extra = ' ' + _limpo(words[j]['t']).upper()
            j += 1
            if j + 1 < len(words) and [_limpo(w['t']).lower() for w in words[j:j + 2]] == ['e', 'meio']:
                extra += ' E MEIO'
                j += 2
        unidade = _limpo(words[j]['t']).lower() if j < len(words) else ''
        if unidade in PREFIXOS and not porcento:
            prefixo = PREFIXOS[unidade]
            j += 1
        elif unidade in UNIDADES and not porcento:
            extra += ' ' + unidade.upper()
            j += 1
        digitos = re.sub(r'\D', '', nucleo)
        valor = int(digitos) if digitos.isdigit() else 0
        relevante = prefixo or sufixo or extra or decimal or valor >= 10
        if relevante and not (_e_ano(nucleo) and not (prefixo or sufixo or extra)):
            achados.append((inicio, f'{prefixo}{nucleo}{sufixo}{extra}'.strip()))
        i = j
    # the same number said twice in a row shows once
    unicos = []
    for inicio, texto in achados:
        if unicos and unicos[-1][1] == texto and inicio - unicos[-1][0] < 4.0:
            continue
        unicos.append((inicio, texto))
    return unicos


def _tamanho(texto):
    fs = TAMANHO
    largura = empilhado.largura(texto, fs)
    if largura > LARGURA_MAX:
        fs = max(60, int(fs * LARGURA_MAX / largura))
    return fs


def number_events(words, y=Y):
    numeros = extract_numbers(words)
    fim_total = max((p['e'] for p in words), default=0.0)
    eventos = []
    for indice, (inicio, texto) in enumerate(numeros):
        proximo = numeros[indice + 1][0] if indice + 1 < len(numeros) else fim_total + DURACAO
        fim = max(inicio + MINIMO, min(inicio + DURACAO, proximo - 0.05))
        efeito = (rf'{{\an5\q2\pos(540,{y})\fs{_tamanho(texto)}\c{COR}\3c&H000000&\bord10\shad4'
                  r'\fscx30\fscy30\t(0,110,\fscx115\fscy115)\t(110,190,\fscx100\fscy100)'
                  r'\fad(0,120)}')
        eventos.append(f'Dialogue: 2,{ass_time(inicio)},{ass_time(fim)},L,,0,0,0,,'
                       f'{efeito}{_escape(texto)}')
    return eventos


def append_numbers(words, ass_path, y=Y):
    """Add the number pops to an existing caption file (its Events section is last)."""
    eventos = number_events(words, y=y)
    if eventos:
        with open(ass_path, 'a', encoding='utf-8') as arquivo:
            arquivo.write('\n'.join(eventos) + '\n')
    return ass_path
