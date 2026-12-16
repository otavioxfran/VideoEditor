"""Agrupa palavras literais em frases numeradas e sugere takes repetidos.

A pontuação final, uma pausa maior que `pausa` segundos ou o limite de palavras
quebram a frase. Os candidatos de take são só uma dica para a decisão editorial:
quem decide o que fica é a camada 2 (`roteiro.py`).
"""
import difflib
import re
import unicodedata

PONTUACAO_FINAL = '.?!…'


def normalizar(texto):
    """Minúsculas, sem acento e sem pontuação, com palavras separadas por espaço."""
    texto = unicodedata.normalize('NFKD', str(texto).lower())
    texto = ''.join(ch for ch in texto if not unicodedata.combining(ch))
    return ' '.join(re.findall(r'[a-z0-9]+', texto))


def palavras_normalizadas(texto):
    return normalizar(texto).split()


def _texto_limpo_para_comparar(texto):
    # Rótulos de evento, como "[UH]", não são fala para comparar takes.
    return re.sub(r'\[[^\]]*\]', ' ', str(texto))


def _palavra_cortada(palavra):
    return bool(palavra.get('corte')) or str(palavra.get('w', '')).rstrip().endswith('-')


def _termina_frase(palavra):
    texto = str(palavra.get('w', '')).rstrip().rstrip('"\'”’)]}')
    return bool(texto) and texto[-1] in PONTUACAO_FINAL


def frases(palavras, pausa=0.7, maximo=30):
    """Agrupa `palavras` em frases numeradas.

    Cada frase tem `id` (1, 2, 3...), `s`, `e`, `texto`, `palavras` (índices na
    lista original), `cortada` (alguma palavra com `corte`) e `eventos` (textos
    das palavras de ruído/risada).
    """
    grupos = []
    atual = []

    def fechar():
        if atual:
            grupos.append(atual[:])
            atual.clear()

    anterior = None
    for indice, palavra in enumerate(palavras):
        if anterior is not None:
            pausa_entre = float(palavra.get('s', 0.0)) - float(anterior.get('e', 0.0))
            if pausa_entre > pausa:
                fechar()
        atual.append(indice)
        if len(atual) >= maximo or _termina_frase(palavra):
            fechar()
        anterior = palavra
    fechar()

    resultado = []
    for numero, indices in enumerate(grupos, 1):
        itens = [palavras[i] for i in indices]
        resultado.append(dict(
            id=numero,
            s=float(itens[0].get('s', 0.0)),
            e=float(itens[-1].get('e', 0.0)),
            texto=' '.join(str(w.get('w', '')).strip() for w in itens if str(w.get('w', '')).strip()),
            palavras=list(indices),
            cortada=any(_palavra_cortada(w) for w in itens),
            eventos=[str(w.get('w', '')) for w in itens if w.get('evento')],
        ))
    return resultado


def _prefixo(a, b, minimo=3):
    if min(len(a), len(b)) < minimo:
        return False
    if len(a) <= len(b):
        return a == b[:len(a)]
    return b == a[:len(b)]


def _parecidas(a, b):
    if not a or not b:
        return False
    if _prefixo(a, b):
        return True
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.5


def candidatos_take(frases_lista, distancia=60.0):
    """Grupos de frases próximas (< `distancia` s) com texto muito parecido.

    A similaridade usa palavras normalizadas (≥ 0,5 por `difflib`, ou uma frase
    sendo prefixo da outra com pelo menos 3 palavras). Devolve `[[id, id, ...], ...]`.
    """
    itens = list(frases_lista)
    textos = [palavras_normalizadas(_texto_limpo_para_comparar(f.get('texto', '')))
              for f in itens]
    pai = list(range(len(itens)))

    def achar(x):
        while pai[x] != x:
            pai[x] = pai[pai[x]]
            x = pai[x]
        return x

    def unir(x, y):
        rx, ry = achar(x), achar(y)
        if rx != ry:
            pai[ry] = rx

    for i in range(len(itens)):
        for j in range(i + 1, len(itens)):
            if abs(float(itens[j].get('s', 0.0)) - float(itens[i].get('s', 0.0))) >= distancia:
                continue
            if _parecidas(textos[i], textos[j]):
                unir(i, j)

    grupos = {}
    for i, frase in enumerate(itens):
        grupos.setdefault(achar(i), []).append(frase['id'])
    resultado = [sorted(ids) for ids in grupos.values() if len(ids) > 1]
    resultado.sort(key=lambda ids: ids[0])
    return resultado


def tem_repeticao_interna(frase, palavras, maximo_ngrama=4):
    """Há repetição de 1–4 palavras dentro da frase ou palavra marcada como `corte`?"""
    indices = frase.get('palavras', [])
    itens = [palavras[i] for i in indices if 0 <= i < len(palavras)]
    if any(_palavra_cortada(w) for w in itens):
        return True
    tokens = [normalizar(w.get('w', '')) for w in itens if not w.get('evento')]
    tokens = [t for t in tokens if t]
    if len(tokens) < 2:
        return False
    for n in range(1, min(maximo_ngrama, len(tokens)) + 1):
        vistos = set()
        for i in range(0, len(tokens) - n + 1):
            ngrama = tuple(tokens[i:i + n])
            if ngrama in vistos:
                return True
            vistos.add(ngrama)
    return False
