"""Takes repetidos, recomeços e reformulações na transcrição literal.

Funções puras: entram as palavras da transcrição literal (tempos da mídia de origem e
a marca `corte` das palavras interrompidas, quando existe) e saem candidatos no mesmo
formato usado por `deteccao.detectar`. A decisão de cortar continua sendo da
verificação por áudio (`verificacao.py`), que só aceita um corte sem perder palavra da
referência.

A ênfase (anadiplose: uma frase fecha com uma expressão curta e a seguinte abre com
ela) nunca vira candidato: é fala intencional, não tropeço.
"""
from video_editor.tropecos.deteccao import MULETAS, norm, tem_conteudo_especial

TAKE_MIN = 4  # palavras iguais para um take repetido
TAKE_MIN_MARCA = 3  # ... desde que haja palavra cortada ou muleta no tropeço
TAKE_JANELA = 12.5  # s entre o início das duas ocorrências
RECOMECO_MIN = 3  # palavras iniciais iguais
RECOMECO_MAX = 12  # palavras da primeira tentativa
REFORMULACAO_DISTANCIA = 3  # palavras entre as duas âncoras
PREFIXO_MIN = 4  # letras em comum na reformulação
PAUSA_FRASE = 0.35  # s de pausa que separa frases mesmo sem pontuação
PAUSA_ENFASE = 0.25  # s de pausa que fecha a frase na anadiplose
TIPOS = ('take repetido', 'recomeço', 'reformulação')

# Números por extenso: são conteúdo, mas podem ser cortados quando a segunda
# ocorrência repete o mesmo número (um take repetido, por exemplo).
NUMEROS = {
    'zero', 'um', 'uma', 'dois', 'duas', 'três', 'quatro', 'cinco', 'seis', 'sete',
    'oito', 'nove', 'dez', 'onze', 'doze', 'treze', 'quatorze', 'catorze', 'quinze',
    'dezesseis', 'dezessete', 'dezoito', 'dezenove', 'vinte', 'trinta', 'quarenta',
    'cinquenta', 'sessenta', 'setenta', 'oitenta', 'noventa', 'cem', 'cento',
    'duzentos', 'duzentas', 'trezentos', 'trezentas', 'quatrocentos', 'quatrocentas',
    'quinhentos', 'quinhentas', 'seiscentos', 'seiscentas', 'setecentos', 'setecentas',
    'oitocentos', 'oitocentas', 'novecentos', 'novecentas', 'mil', 'milhão', 'milhões',
    'bilhão', 'bilhões',
}


def _p(w):
    return norm(w.get('w', ''))


def _cortada(w):
    return bool(w.get('corte')) or str(w.get('w', '')).rstrip().endswith('-')


def _muleta(w):
    return _p(w) in MULETAS


def _fim(w):
    return str(w.get('w', '')).rstrip()[-1:] in '.?!'


def inicio_frase(literal, i):
    """O índice `i` abre uma frase (começo, pontuação antes ou pausa longa)."""
    if i <= 0:
        return True
    if _fim(literal[i - 1]):
        return True
    return literal[i]['s'] - literal[i - 1]['e'] >= PAUSA_FRASE


def fim_frase(literal, i):
    if _fim(literal[i]):
        return True
    return (i + 1 < len(literal)
            and literal[i + 1]['s'] - literal[i]['e'] >= PAUSA_FRASE)


def enfase(literal, i, j, n):
    """Anadiplose: repetição curta que fecha uma frase e abre a seguinte.

    `literal[i:i+n]` é a primeira ocorrência e `literal[j:j+n]` a segunda. Não pode
    haver palavra cortada nem muleta no meio, e a primeira ocorrência precisa fechar
    a frase (pontuação ou pausa de pelo menos 0,25 s).
    """
    if not 1 <= n <= 3 or j != i + n:
        return False
    if any(_cortada(w) for w in literal[i:j]):
        return False
    if any(_cortada(w) for w in literal[j:j + n]):
        return False
    if any(_muleta(w) for w in literal[i + n:j]):
        return False
    if not inicio_frase(literal, j):
        return False
    ultima = literal[j - 1]
    pausa = literal[j]['s'] - ultima['e'] if j < len(literal) else 0.0
    return _fim(ultima) or pausa >= PAUSA_ENFASE


def conteudo_seguro(literal, inicio, fim, mantidas=()):
    """Números e porcentagens não entram no corte.

    Dígitos e `%` bloqueiam sempre. Números por extenso só bloqueiam quando a versão
    mantida (as palavras `mantidas`, a segunda ocorrência) não os repete.
    """
    corte = literal[inicio:fim]
    if any(tem_conteudo_especial(w.get('w', '')) for w in corte):
        return False
    repetidas = {_p(literal[k]) for k in mantidas if 0 <= k < len(literal)}
    for w in corte:
        p = _p(w)
        if p in NUMEROS and p not in repetidas:
            return False
    return True


def _reformula(a, b):
    """Uma palavra abrevia ou corrige a outra: prefixo exato, ou prefixo comum longo
    em que só a última letra da menor difere (plural/abreviação: "fotos" e "fotografias")."""
    menor = min(len(a), len(b))
    comum = 0
    while comum < menor and a[comum] == b[comum]:
        comum += 1
    if comum < PREFIXO_MIN:
        return False
    return comum >= menor - 1


def _prefixo(literal, i, j):
    k = 0
    while i + k < j and j + k < len(literal):
        a, b = _p(literal[i + k]), _p(literal[j + k])
        if not a or a != b:
            break
        k += 1
    return k


def _fim_da_frase(literal, i, limite=RECOMECO_MAX):
    ultimo = min(len(literal) - 1, i + limite - 1)
    for k in range(i, ultimo + 1):
        if fim_frase(literal, k):
            return k
    return ultimo


def _candidato(tipo, literal, i, j, fim_deteccao):
    return dict(
        tipo=tipo,
        texto=' '.join(w['w'] for w in literal[i:j]),
        deteccao=(round(float(literal[i]['s']), 3), round(float(fim_deteccao), 3)),
        cortes=[(round(float(literal[i]['s']), 3), round(float(literal[j]['s']), 3))],
        palavras=[w['w'] for w in literal[i:j]],
        inicio=round(float(literal[i]['s']), 3),
        fim=round(float(literal[j]['s']), 3),
        contexto=' '.join(w['w'] for w in literal[max(0, i - 5):j + 8]),
    )


def takes_repetidos(literal):
    """Frases longas ditas de novo depois de um tropeço."""
    achados = []
    for i in range(len(literal) - 2):
        for j in range(i + 1, len(literal)):
            if literal[j]['s'] - literal[i]['s'] > TAKE_JANELA:
                break
            k = _prefixo(literal, i, j)
            if k < TAKE_MIN_MARCA:
                continue
            if i > 0 and j > 0 and _p(literal[i - 1]) == _p(literal[j - 1]):
                continue  # a repetição começa antes: será achada no índice anterior
            if k < TAKE_MIN and not any(
                    _cortada(literal[t]) or _muleta(literal[t])
                    for t in range(i + k, j)):
                continue
            # Recomeço: a segunda ocorrência abre uma frase e a primeira ainda seguia
            # com conteúdo próprio depois do trecho repetido (não só tropeço). Aí o
            # tipo próprio é 'recomeço'.
            # (Uma palavra cortada entre as duas ocorrências denuncia o take refeito,
            # mesmo com conteúdo próprio antes dela: "... o empresário Fulano Silv- ...".)
            entre = literal[i + k:j]
            if inicio_frase(literal, j) and entre and not any(
                    _cortada(w) or _muleta(w) for w in entre):
                continue
            if not conteudo_seguro(literal, i, j, range(j, j + k)):
                continue
            achados.append(_candidato('take repetido', literal, i, j,
                                      literal[j + k - 1]['e']))
            break
    return achados


def recomecos_de_frase(literal):
    """Duas frases seguidas que começam igual e divergem depois."""
    inicios = [i for i in range(len(literal)) if inicio_frase(literal, i)]
    achados = []
    for pos, i in enumerate(inicios):
        for j in inicios[pos + 1:]:
            if j - i > RECOMECO_MAX:
                break
            if j - i < RECOMECO_MIN:
                continue
            k = _prefixo(literal, i, j)
            if k < RECOMECO_MIN:
                continue
            if j + k >= len(literal):
                continue
            if any(inicio_frase(literal, t) for t in range(i + 1, j)):
                continue  # não são duas frases seguidas
            if enfase(literal, i, j, j - i):
                continue
            if not conteudo_seguro(literal, i, j, range(j, j + RECOMECO_MAX)):
                continue
            fim = _fim_da_frase(literal, j)
            achados.append(_candidato('recomeço', literal, i, j, literal[fim]['e']))
            break
    return achados


def reformulacoes(literal):
    """Âncora repetida perto com a palavra seguinte corrigida/abreviada."""
    achados = []
    for p in range(len(literal) - 2):
        ancora = _p(literal[p])
        if not ancora or _cortada(literal[p]) or _muleta(literal[p]):
            continue
        limite = min(len(literal) - 1, p + REFORMULACAO_DISTANCIA + 2)
        for q in range(p + 2, limite):
            if _p(literal[q]) != ancora:
                continue
            a, b = _p(literal[p + 1]), _p(literal[q + 1])
            if a == b or not _reformula(a, b):
                continue
            if not conteudo_seguro(literal, p, q, range(q, min(len(literal), q + 6))):
                continue
            achados.append(_candidato('reformulação', literal, p, q,
                                      literal[q + 1]['e']))
            break
    return achados


def detectar(literal):
    """Todos os candidatos novos, na ordem em que devem ser mesclados."""
    if len(literal) < 3:
        return []
    return (takes_repetidos(literal) + recomecos_de_frase(literal)
            + reformulacoes(literal))
