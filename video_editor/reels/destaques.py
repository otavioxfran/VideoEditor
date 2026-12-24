"""Suggest destaques, figurinhas and cut points for R/S/T reels (RT8).

Reuses the exact word-by-word transcription the renderer already uses: the job's cached
``transcript.json`` (never transcribes again when that cache exists), clipped by the
reel's `janelas`/`edit.json` cuts with `collect_words` and corrected by `corrigir`.
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

from .render import corrigir_palavras
from .spec import ReelError, SpecError, load_spec
from .timeline import collect_words, split_windows

# --------------------------------------------------------------------------- números

_UNIDADES_0_19 = {
    'zero': 0, 'um': 1, 'uma': 1, 'dois': 2, 'duas': 2, 'três': 3, 'tres': 3, 'quatro': 4,
    'cinco': 5, 'seis': 6, 'sete': 7, 'oito': 8, 'nove': 9, 'dez': 10, 'onze': 11, 'doze': 12,
    'treze': 13, 'quatorze': 14, 'catorze': 14, 'quinze': 15, 'dezesseis': 16,
    'dezessete': 17, 'dezoito': 18, 'dezenove': 19,
}
_DEZENAS = {
    'vinte': 20, 'trinta': 30, 'quarenta': 40, 'cinquenta': 50, 'sessenta': 60,
    'setenta': 70, 'oitenta': 80, 'noventa': 90,
}
_CENTENAS = {
    'cem': 100, 'cento': 100, 'duzentos': 200, 'duzentas': 200, 'trezentos': 300,
    'trezentas': 300, 'quatrocentos': 400, 'quatrocentas': 400, 'quinhentos': 500,
    'quinhentas': 500, 'seiscentos': 600, 'seiscentas': 600, 'setecentos': 700,
    'setecentas': 700, 'oitocentos': 800, 'oitocentas': 800, 'novecentos': 900,
    'novecentas': 900,
}
_MULT_NORM = {
    'mil': 'MIL', 'milhão': 'MILHÃO', 'milhao': 'MILHÃO', 'milhões': 'MILHÕES',
    'milhoes': 'MILHÕES', 'bilhão': 'BILHÃO', 'bilhao': 'BILHÃO',
    'bilhões': 'BILHÕES', 'bilhoes': 'BILHÕES', 'trilhão': 'TRILHÃO',
    'trilhao': 'TRILHÃO', 'trilhões': 'TRILHÕES', 'trilhoes': 'TRILHÕES',
}

_TOKEN_RE = re.compile(
    r"R\$\s*\d[\d.,]*%?|US\$\s*\d[\d.,]*%?|R\$|US\$|[$]|%|\d+(?:[.,]\d+)*%?|[^\W\d_]+",
    re.UNICODE,
)
_NUMERO_RE = re.compile(r'^\d+(?:[.,]\d+)*$')
_MILHAR_RE = re.compile(r'^\d{1,3}(?:\.\d{3})+(?:,\d+)?$')


def _sem_acento(texto):
    decomposto = unicodedata.normalize('NFKD', str(texto).lower())
    return ''.join(c for c in decomposto if not unicodedata.combining(c))


def _norm(texto):
    return _sem_acento(texto).strip()


def _formatar_digitos(bruto):
    """Normaliza um número em algarismos para o formato brasileiro."""
    bruto = str(bruto).strip()
    if _MILHAR_RE.fullmatch(bruto):
        return bruto  # 3.000 / 1.000,50 já estão no formato brasileiro
    if re.fullmatch(r'\d+,\d+', bruto):
        return bruto
    if re.fullmatch(r'\d+\.\d+', bruto):
        return bruto.replace('.', ',')  # 27.91 -> 27,91
    return bruto


def _parse_extenso_numero(tokens, i):
    """Parse a spoken cardinal (zero..999) starting at token i; return (j, valor)."""
    n = len(tokens)
    if i >= n:
        return i, None
    j = i
    total = 0
    consumiu = False
    k = _norm(tokens[j])
    if k in _CENTENAS:
        total = _CENTENAS[k]
        consumiu = True
        j += 1
        if k == 'cem':
            return j, total
        if (j < n and _norm(tokens[j]) == 'e' and j + 1 < n
                and (_norm(tokens[j + 1]) in _DEZENAS
                     or _norm(tokens[j + 1]) in _UNIDADES_0_19)):
            j += 1
    if j < n and _norm(tokens[j]) in _DEZENAS:
        total += _DEZENAS[_norm(tokens[j])]
        consumiu = True
        j += 1
        if (j < n and _norm(tokens[j]) == 'e' and j + 1 < n
                and _norm(tokens[j + 1]) in _UNIDADES_0_19):
            j += 1
    if j < n and _norm(tokens[j]) in _UNIDADES_0_19:
        total += _UNIDADES_0_19[_norm(tokens[j])]
        consumiu = True
        j += 1
    if not consumiu:
        return i, None
    return j, total


def _tentar_numero_digitos(tokens, i):
    """Try a digits/currency/percent/multiplier expression at token i."""
    n = len(tokens)
    j = i
    prefixo = ''
    tok = tokens[j]
    up = tok.upper()
    if up == 'R$':
        prefixo = 'R$ '
        j += 1
        if j >= n:
            return None
        tok = tokens[j]
    elif up == 'US$':
        prefixo = 'US$ '
        j += 1
        if j >= n:
            return None
        tok = tokens[j]
    elif up.startswith('R$'):
        prefixo = 'R$ '
        tok = tok[2:]
    elif up.startswith('US$'):
        prefixo = 'US$ '
        tok = tok[3:]
    tok = tok.strip()
    percento = False
    if tok.endswith('%'):
        percento = True
        tok = tok[:-1]
    if not _NUMERO_RE.fullmatch(tok):
        return None
    j += 1
    if not percento and j < n and tokens[j] == '%':
        percento = True
        j += 1
    if (not percento and j + 1 < n and _norm(tokens[j]) == 'por'
            and _norm(tokens[j + 1]) in ('cento', 'cem')):
        percento = True
        j += 2
    multiplicador = ''
    if j < n and _norm(tokens[j]) in _MULT_NORM:
        multiplicador = _MULT_NORM[_norm(tokens[j])]
        j += 1
        if (j + 1 < n and _norm(tokens[j]) == 'e'
                and _norm(tokens[j + 1]) in ('meio', 'meia')):
            multiplicador += ' E MEIO'
            j += 2
    if not percento and j < n and _norm(tokens[j]) in ('reais', 'real'):
        if not prefixo:
            prefixo = 'R$ '
        j += 1
    if not (percento or prefixo or multiplicador):
        return None
    numero = _formatar_digitos(tok)
    if percento:
        texto = f'{numero}%'
    else:
        texto = f'{prefixo}{numero}'
        if multiplicador:
            texto += f' {multiplicador}'
    return j, texto


def _tentar_extenso(tokens, i):
    """Try a spelled-out number followed by percentage/multiplier/currency."""
    n = len(tokens)
    if i >= n:
        return None
    j, valor = _parse_extenso_numero(tokens, i)
    if valor is None:
        return None
    percento = False
    multiplicador = ''
    prefixo = ''
    if (j + 1 < n and _norm(tokens[j]) == 'por'
            and _norm(tokens[j + 1]) in ('cento', 'cem')):
        percento = True
        j += 2
    elif j < n and _norm(tokens[j]) in _MULT_NORM:
        multiplicador = _MULT_NORM[_norm(tokens[j])]
        j += 1
        if (j + 1 < n and _norm(tokens[j]) == 'e'
                and _norm(tokens[j + 1]) in ('meio', 'meia')):
            multiplicador += ' E MEIO'
            j += 2
    if not percento and j < n and _norm(tokens[j]) in ('reais', 'real'):
        prefixo = 'R$ '
        j += 1
    if not (percento or prefixo or multiplicador):
        return None
    numero = str(int(round(valor)))
    if percento:
        texto = f'{numero}%'
    else:
        texto = f'{prefixo}{numero}'
        if multiplicador:
            texto += f' {multiplicador}'
    return j, texto


def _analisar_tokens(tokens):
    """Return [(i, j, texto_normalizado)] for recognized spoken number expressions."""
    achados = []
    i = 0
    n = len(tokens)
    while i < n:
        achado = _tentar_numero_digitos(tokens, i)
        if achado is None:
            achado = _tentar_extenso(tokens, i)
        if achado is not None:
            j, texto = achado
            if j > i:
                achados.append((i, j, texto))
                i = j
                continue
        i += 1
    return achados


def normalizar_numero(texto):
    """Normalize a spoken/written number phrase (e.g. '5 por cento' -> '5%').

    Returns None when the text is not a recognized number expression.
    """
    tokens = [m.group() for m in _TOKEN_RE.finditer(str(texto or ''))]
    achados = _analisar_tokens(tokens)
    if len(achados) != 1:
        return None
    i, j, normalizado = achados[0]
    # ignore only punctuation/spaces outside the recognized expression
    if i != 0 or j != len(tokens):
        return None
    return normalizado


# --------------------------------------------------------------------------- sugestões


def _ler_json(path, rotulo, reel_id):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise ReelError(f'reel {reel_id}: {rotulo} não encontrado em {path}') from None
    except (OSError, ValueError) as exc:
        raise ReelError(f'reel {reel_id}: não foi possível ler {path}: {exc}') from None


def carregar_palavras(spec, reel):
    """Word-by-word words on the reel timeline, exactly as the renderer builds them."""
    gravacao = spec.gravacoes[reel.gravacao]
    job_dir = spec.job_dir(gravacao)
    if not job_dir.is_dir():
        raise ReelError(
            f'reel {reel.id}: job {gravacao.job!r} não encontrado em {spec.jobs_dir()}'
        )
    edit = _ler_json(job_dir / 'edit.json', 'edit.json', reel.id)
    transcript = _ler_json(job_dir / 'transcript.json', 'transcript.json', reel.id)
    try:
        pieces = split_windows(reel.janelas, edit.get('cuts') or [])
    except ReelError as exc:
        raise ReelError(f'reel {reel.id}: {exc}') from None
    if reel.abertura:
        pieces = [tuple(reel.abertura)] + pieces
    return corrigir_palavras(collect_words(transcript, pieces), reel.corrigir)


def _tokens_com_tempo(palavras):
    tokens, tempos = [], []
    for palavra in palavras or []:
        try:
            s = float(palavra.get('s', 0.0))
        except (TypeError, ValueError):
            continue
        texto = str(palavra.get('t') or '')
        for achado in _TOKEN_RE.finditer(texto):
            tokens.append(achado.group())
            tempos.append(s)
    return tokens, tempos


def extrair_numeros(palavras):
    """[(inicio_s, texto_normalizado)] for every spoken number in `palavras`."""
    tokens, tempos = _tokens_com_tempo(palavras)
    return [(tempos[i], texto) for i, _j, texto in _analisar_tokens(tokens)]


def sugerir_destaques(palavras):
    """Number highlights: de = word start, ate = min(de+1.6, next de-0.1)."""
    itens = [{'de': float(de), 'texto': texto}
             for de, texto in extrair_numeros(palavras)]
    itens.sort(key=lambda item: (item['de'], item['texto']))
    for indice, item in enumerate(itens):
        ate = item['de'] + 1.6
        if indice + 1 < len(itens):
            ate = min(ate, itens[indice + 1]['de'] - 0.1)
        if ate <= item['de'] + 1e-9:
            ate = item['de'] + 0.05
        item['ate'] = float(ate)
    return [{'de': item['de'], 'ate': item['ate'], 'texto': item['texto']}
            for item in itens]


def _variantes_plural(token):
    token = str(token or '').strip().lower()
    if not token:
        return set()
    variantes = {token}
    if token.endswith('s'):
        variantes.add(token[:-1])
        if token.endswith('es'):
            variantes.add(token[:-2])
    if token.endswith('ns'):
        variantes.add(token[:-2] + 'm')
    if token.endswith('is'):
        variantes.add(token[:-2] + 'l')
    if token.endswith('oes'):
        variantes.add(token[:-3] + 'ao')
    variantes.add(token + 's')
    variantes.add(token + 'es')
    if token.endswith('l'):
        variantes.add(token[:-1] + 'is')
    if token.endswith('m'):
        variantes.add(token[:-1] + 'ns')
    if token.endswith('ao'):
        variantes.add(token[:-2] + 'oes')
    return variantes


def _compativeis(a, b):
    return bool(_variantes_plural(a) & _variantes_plural(b))


def _tokens_alfabeticos(texto):
    return [re.sub(r'[^a-z0-9]+', '', _sem_acento(parte))
            for parte in re.findall(r'[^\W_]+', str(texto or ''), re.UNICODE)]


def normalizar_chave(texto):
    """Sem acento, sem caixa, só letras/números (para comparar chave e palavra)."""
    return ''.join(_tokens_alfabeticos(texto))


def sugerir_figurinhas(palavras, chaves):
    """For each key in `chaves` (insertion order), the first matching word in the reel."""
    if not chaves:
        return []
    plano = []
    for palavra in palavras or []:
        try:
            s = float(palavra.get('s', 0.0))
        except (TypeError, ValueError):
            continue
        for token in _tokens_alfabeticos(palavra.get('t')):
            if token:
                plano.append((token, s))
    saida = []
    for chave, midia in chaves.items():
        desejados = _tokens_alfabeticos(chave)
        if not desejados:
            continue
        encontrado = None
        if len(desejados) == 1:
            alvo = desejados[0]
            for token, s in plano:
                if _compativeis(alvo, token):
                    encontrado = s
                    break
        else:
            total = len(desejados)
            for inicio in range(0, max(0, len(plano) - total + 1)):
                if all(_compativeis(desejados[k], plano[inicio + k][0])
                       for k in range(total)):
                    encontrado = plano[inicio][1]
                    break
        if encontrado is None:
            continue
        de = max(0.0, float(encontrado) - 0.05)
        saida.append({'de': de, 'ate': de + 1.4, 'midia': str(midia)})
    return saida


def sugerir(spec, reel, chaves=None):
    """Full suggestion dictionary for one reel."""
    palavras = carregar_palavras(spec, reel)
    saida_palavras = [
        {'t': str(palavra.get('t', '')), 's': float(palavra.get('s', 0.0)),
         'e': float(palavra.get('e', 0.0))}
        for palavra in palavras
    ]
    cortes = sorted({float(palavra['s']) for palavra in saida_palavras})
    return {
        'palavras': saida_palavras,
        'destaques': sugerir_destaques(palavras),
        'figurinhas': sugerir_figurinhas(palavras, chaves or {}),
        'cortes': cortes,
    }


def _carregar_chaves(caminho):
    path = Path(caminho)
    try:
        dados = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise SpecError(f'chaves não encontrado: {path}') from None
    except (OSError, ValueError) as exc:
        raise SpecError(f'não foi possível ler chaves {path}: {exc}') from None
    if not isinstance(dados, dict):
        raise SpecError('chaves inválido: o arquivo precisa ser um objeto JSON {chave: mídia}')
    return dados


def run(spec_path, only=None, chaves_path=None):
    """CLI entry point: prints the suggestions JSON, returns an exit code."""
    try:
        spec = load_spec(spec_path)
        pedidos = [only] if isinstance(only, str) else only
        reels = spec.select(pedidos)
        if len(reels) != 1:
            raise SpecError('reels-sugerir: informe exatamente um reel com --only ID')
        chaves = _carregar_chaves(chaves_path) if chaves_path else {}
        resultado = sugerir(spec, reels[0], chaves)
    except SpecError as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 2
    except (ReelError, OSError, ValueError) as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0
