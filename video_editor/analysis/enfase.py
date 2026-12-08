"""Zoom de ênfase: aperta o enquadramento na frase forte, não só no corte.

O `framing.plan` alterna 100% / 110% nos cortes de pausa para disfarçar o pulo da
cabeça. Um editor profissional também reage ao que é dito: aproxima na piada, no
número, na pergunta retórica e volta logo depois. Este módulo decide esses momentos
com regras gerais sobre as palavras da gravação (nada de frase decorada).

A saída é em tempo de SAÍDA (o mesmo relógio da timeline), com `inicio`, `fim`,
`nivel` e um `motivo` curto em português. O plano de enquadramento aplica os
momentos dentro de cada trecho mantido, só em cena de câmera.
"""
import json
import re
import unicodedata
from pathlib import Path

VERBATIM = 'editorial/verbatim.json'

NIVEL = 1.12
NIVEL_FORTE = 1.25
DURACAO_MINIMA = 1.2
DURACAO_MAXIMA = 4.0
MAX_POR_MINUTO = 2
DISTANCIA_MINIMA = 6.0

PAUSA_ANTES = .5       # silêncio (na gravação) antes da frase de impacto
PAUSA_FRASE = .6       # quebra de frase quando não há pontuação
FRASE_CURTA = 7
PERGUNTA_CURTA = 5
RISADA_JANELA = 1.5    # a frase logo depois do riso

# Lista pequena e configurável, em PT-BR. Não é conteúdo de vídeo: são palavras
# genéricas de força (palavrão) e de punchline (intensificador).
PALAVROES = ('porra', 'caralho', 'merda', 'bosta', 'puta', 'foda', 'cacete',
             'arrombado', 'imbecil', 'idiota')
INTENSIFICADORES = ('absurdo', 'inacreditavel', 'ridiculo', 'surreal', 'insano',
                    'brutal', 'gigantesco', 'escandalo')

TERMINAIS = '.!?…'
_RISADA = ('laugh', 'ris', 'gargalh')
_NUMERO_FORTE = re.compile(
    r'(\d+(?:[.,]\d+)?\s*%'                       # porcentagem
    r'|\d+(?:[.,]\d+)?\s*por\s*cento'             # porcentagem falada
    r'|r\$\s*\d|us\$\s*\d|\$\s*\d'                # dinheiro
    r'|\d+(?:[.,]\d+)?\s*(?:mil|milhao|milhoes|bilhao|bilhoes|reais|real|dolares)'
    r'|\b(?:mil|milhao|milhoes|bilhao|bilhoes)\b)', re.IGNORECASE)


def _sem_acento(texto):
    return (unicodedata.normalize('NFKD', str(texto))
            .encode('ascii', 'ignore').decode('ascii').lower())


def _limpar(texto):
    return _sem_acento(str(texto).strip().strip('.,;:!?…()[]"\'«»')).strip()


def _config(config=None):
    config = dict(config or {})
    return dict(
        nivel=float(config.get('nivel', NIVEL)),
        nivel_forte=float(config.get('nivel_forte', NIVEL_FORTE)),
        max_por_minuto=max(0, int(config.get('max_por_minuto', MAX_POR_MINUTO))),
        distancia_minima=float(config.get('distancia_minima', DISTANCIA_MINIMA)),
        duracao_minima=float(config.get('duracao_minima', DURACAO_MINIMA)),
        duracao_maxima=float(config.get('duracao_maxima', DURACAO_MAXIMA)),
        pausa_antes=float(config.get('pausa_antes', PAUSA_ANTES)),
        pausa_frase=float(config.get('pausa_frase', PAUSA_FRASE)),
        frase_curta=int(config.get('frase_curta', FRASE_CURTA)),
        pergunta_curta=int(config.get('pergunta_curta', PERGUNTA_CURTA)),
        risada_janela=float(config.get('risada_janela', RISADA_JANELA)),
        palavroes=frozenset(_limpar(p) for p in
                            config.get('palavroes', PALAVROES)),
        intensificadores=frozenset(_limpar(p) for p in
                                   config.get('intensificadores', INTENSIFICADORES)),
    )


def _texto(palavra):
    valor = palavra.get('w', palavra.get('text', ''))
    return str(valor or '').strip()


def _tempo(palavra, curto, longo):
    valor = palavra.get(curto, palavra.get(longo))
    return float(valor) if valor is not None else None


def _marcador(texto):
    texto = str(texto).strip().rstrip('.,;:!?…')
    return texto.startswith('[') and texto.endswith(']')


def _normalizar(palavra):
    texto = _texto(palavra)
    return dict(w=texto, s=_tempo(palavra, 's', 'start'),
                e=_tempo(palavra, 'e', 'end'),
                evento=bool(palavra.get('evento')) or _marcador(texto))


def _termina(texto, marcas):
    return bool(re.search(r'[' + re.escape(marcas) + r'][' + re.escape('"\'') + r')\]]*$',
                          str(texto).strip()))


def _eh_riso(palavra):
    if not palavra['evento']:
        return False
    texto = _limpar(palavra['w'])
    return any(parte in texto for parte in _RISADA)


def _frases(palavras, pausa):
    """Quebra a fala em frases pela pontuação final ou por uma pausa longa."""
    frases, atual = [], []
    for palavra in palavras:
        if atual:
            anterior = atual[-1]
            if (palavra['s'] - anterior['e'] >= pausa
                    or _termina(anterior['w'], TERMINAIS)):
                frases.append(atual)
                atual = []
        atual.append(palavra)
    if atual:
        frases.append(atual)
    return frases


def _keep_da_palavra(tempo, keeps):
    for index, keep in enumerate(keeps):
        if keep['source_start'] <= tempo < keep['source_end']:
            return index
    if keeps and tempo == keeps[-1]['source_end']:
        return len(keeps) - 1
    return None


def _numero_forte(texto):
    return bool(_NUMERO_FORTE.search(_sem_acento(texto)))


def _motivo(frase, pausa_antes, risada, cfg):
    """(nível, motivo) da frase, do sinal mais forte para o mais fraco."""
    limpos = [_limpar(palavra['w']) for palavra in frase]
    texto = ' '.join(limpos)
    curta = len(frase) <= cfg['frase_curta']
    if risada is not None and risada <= cfg['risada_janela']:
        return cfg['nivel_forte'], 'depois de riso'
    if any(palavra in cfg['palavroes'] for palavra in limpos):
        return cfg['nivel_forte'], 'palavrão'
    if any(palavra in cfg['intensificadores'] for palavra in limpos):
        return cfg['nivel'], 'intensificador de punchline'
    if curta and _numero_forte(texto):
        return cfg['nivel'], 'número forte'
    if len(frase) <= cfg['pergunta_curta'] and _termina(frase[-1]['w'], '?'):
        return cfg['nivel'], 'pergunta retórica'
    if (curta and pausa_antes >= cfg['pausa_antes']
            and _termina(frase[-1]['w'], '!?')):
        return cfg['nivel'], 'frase curta de impacto'
    return None, None


def _risada_antes(frase, risadas):
    inicio = frase[0]['s']
    depois = [evento['e'] for evento in risadas if evento['e'] <= inicio + .05]
    return inicio - max(depois) if depois else None


def _espacar(candidatos, cfg):
    """Respeita a distância mínima e o máximo de zooms por minuto."""
    aceitos = []
    for momento in sorted(candidatos, key=lambda item: item['inicio']):
        if aceitos:
            ultimo = aceitos[-1]
            if (momento['inicio'] - ultimo['fim'] < cfg['distancia_minima']
                    or momento['inicio'] - ultimo['inicio'] < cfg['distancia_minima']):
                continue
        recentes = [a for a in aceitos if momento['inicio'] - a['inicio'] < 60]
        if cfg['max_por_minuto'] and len(recentes) >= cfg['max_por_minuto']:
            continue
        aceitos.append(momento)
    return aceitos


def momentos(palavras, keeps, config=None):
    """Momentos de ênfase em tempo de saída: `{inicio, fim, nivel, motivo}`.

    `palavras` aceita o formato do `verbatim.json` (`w/s/e/evento`) e o do
    `transcript.json` (`text/start/end`). Frases cortadas por um corte que não se
    mantém inteiras no mesmo trecho são ignoradas.
    """
    cfg = _config(config)
    if not keeps or not palavras:
        return []
    normalizadas = [_normalizar(palavra) for palavra in palavras]
    normalizadas = [p for p in normalizadas
                    if p['w'] and p['s'] is not None and p['e'] is not None
                    and p['e'] > p['s']]
    faladas = [p for p in normalizadas if not p['evento']]
    risadas = [p for p in normalizadas if _eh_riso(p)]
    candidatos = []
    for frase in _frases(faladas, cfg['pausa_frase']):
        indices = [_keep_da_palavra((p['s'] + p['e']) / 2, keeps) for p in frase]
        if not indices or None in indices or len(set(indices)) != 1:
            continue
        keep = keeps[indices[0]]
        nivel, motivo = _motivo(frase, _pausa_da_frase(frase, faladas),
                                _risada_antes(frase, risadas), cfg)
        if motivo is None:
            continue
        inicio = keep['output_start'] + max(0.0, frase[0]['s'] - keep['source_start'])
        fim = (keep['output_start'] + min(frase[-1]['e'], keep['source_end'])
               - keep['source_start'])
        duracao = min(cfg['duracao_maxima'],
                      max(cfg['duracao_minima'], fim - inicio))
        fim = min(keep['output_end'], inicio + duracao)
        if fim - inicio < cfg['duracao_minima'] - 1e-6:
            continue
        candidatos.append(dict(inicio=round(inicio, 3), fim=round(fim, 3),
                               nivel=nivel, motivo=motivo))
    return _espacar(candidatos, cfg)


def _pausa_da_frase(frase, faladas):
    primeira = frase[0]
    anterior = None
    for palavra in faladas:
        if palavra is primeira:
            break
        anterior = palavra
    return primeira['s'] - anterior['e'] if anterior else primeira['s']


def palavras_do_transcript(transcript):
    """Palavras do `transcript.json` no formato do `verbatim.json`."""
    return [dict(w=palavra.get('text'), s=palavra.get('start'),
                 e=palavra.get('end'))
            for segmento in (transcript or {}).get('segments', [])
            for palavra in segmento.get('words', [])]


def carregar(pasta, transcript=None):
    """Palavras da gravação: `editorial/verbatim.json` quando existir, senão o transcript."""
    if pasta:
        caminho = Path(pasta) / VERBATIM
        try:
            dado = json.loads(caminho.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            dado = None
        palavras = dado.get('palavras') if isinstance(dado, dict) else dado
        if isinstance(palavras, list) and palavras:
            return palavras
    return palavras_do_transcript(transcript)
