"""Detecção pura de tropeços: entram palavras e quadros de voz, saem candidatos.

A transcrição literal (com prompt disfluente) mostra o que foi falado, mas erra o
tempo; a referência de conteúdo é o `transcript.json` normal. Aqui só se decide onde
há um possível tropeço, dentro das partes mantidas pela edição e fora dos protegidos.
A decisão de cortar é sempre da verificação por áudio (`verificacao.py`).
"""
import difflib
import re
import unicodedata

HOP = 0.01

# Palavras curtas: uma pausa longa dentro delas denuncia palavra "segurada".
CURTAS = {'de', 'que', 'a', 'o', 'e', 'se', 'do', 'da', 'em', 'no', 'na', 'um', 'pra', 'por',
          'com', 'os', 'as'}
# Hesitações sem conteúdo lexical.
MULETAS = {'hã', 'ãh', 'hum', 'hmm', 'ahn', 'éé', 'ééé', 'eh', 'ehh', 'ah', 'ahh', 'uh', 'ã'}
# Repetição intencional de ênfase/negação: não é tropeço.
REPETICOES_UTEIS = {'não', 'muito', 'bem', 'tá', 'né'}

SEGURADA_MIN = 0.7  # s: palavra curta acima disso está segurada
SEGURADA_INICIO = 0.18  # s mantidos no começo da palavra
SEGURADA_FIM = 0.10  # s mantidos no fim da palavra
SEGURADA_CORTE_MIN = 0.25  # s mínimos de corte dentro da palavra
ENTRE_PALAVRAS_MIN = 0.45  # s de folga entre duas palavras para investigar
ENTRE_PALAVRAS_VOZ = 0.15  # s mínimos de voz na folga
ENTRE_PALAVRAS_ANTES = 0.12  # s deixados antes da folga
ENTRE_PALAVRAS_DEPOIS_FRASE = 0.18  # s deixados depois de fim de frase
ENTRE_PALAVRAS_CORTE_MIN = 0.25  # s mínimos de um corte de folga
ENTRE_PALAVRAS_MAX = 3.5  # s máximos de um corte de folga
VOZ_SEM_PALAVRA_MIN = 0.15  # s
VOZ_SEM_PALAVRA_MAX = 1.5  # s
ESTICADA_MIN = 0.7  # s
ESTICADA_POR_LETRA = 0.11  # s por letra acima do mínimo
ESTICADA_BASE = 0.15  # s


def norm(word):
    word = unicodedata.normalize('NFC', str(word).lower()).strip()
    return re.sub(r'[^\wà-ú-]', '', word)


def tem_conteudo_especial(texto):
    """Dígitos e porcentagem são conteúdo: nunca entram num corte de tropeço."""
    return bool(re.search(r'[%\d]', str(texto)))


def _intervalo_sobrepoe(a, b, inicio, fim):
    return a < fim and b > inicio


def sobrepoe(intervalos, inicio, fim):
    return any(_intervalo_sobrepoe(inicio, fim, float(p['start']), float(p['end']))
               for p in intervalos)


def protegido(protected, inicio, fim):
    return sobrepoe(protected, inicio, fim)


def keep_de(keeps, inicio, fim, tolerancia=1e-3):
    """Um único trecho mantido que contém o intervalo inteiro."""
    return next((k for k in keeps if k['source_start'] - tolerancia <= inicio
                 and fim <= k['source_end'] + tolerancia), None)


def _contexto(literal, instante, antes=5, depois=8):
    i = next((k for k, w in enumerate(literal) if w['s'] >= instante), len(literal))
    return ' '.join(w['w'] for w in literal[max(0, i - antes):i + depois])


def _mapeamento(referencia, literal):
    """Índice da palavra literal -> índice da palavra de referência (só acertos exatos)."""
    matcher = difflib.SequenceMatcher(a=[r[0] for r in referencia],
                                      b=[norm(w['w']) for w in literal], autojunk=False)
    par = {}
    for bloco in matcher.get_matching_blocks():
        for k in range(bloco.size):
            par[bloco.b + k] = bloco.a + k
    return par


def extras_literais(literal, referencia):
    """Palavras que a transcrição literal ouviu e a referência não tem (tropeços)."""
    matcher = difflib.SequenceMatcher(a=[r[0] for r in referencia],
                                      b=[norm(w['w']) for w in literal], autojunk=False)
    return [dict(w=literal[j]['w'], norm=norm(literal[j]['w']),
                 s=float(literal[j]['s']), e=float(literal[j]['e']))
            for tag, _, _, b0, b1 in matcher.get_opcodes() if tag in ('insert', 'replace')
            for j in range(b0, b1) if norm(literal[j]['w'])]


def _rajadas(voz, inicio, fim):
    """Faixas contínuas de voz dentro de [inicio, fim] (s)."""
    i0, i1 = int(inicio / HOP), int(fim / HOP)
    rajadas, k = [], i0
    while k < min(i1, len(voz)):
        if voz[k]:
            j = k
            while j < len(voz) and j < i1 and voz[j]:
                j += 1
            if j - k >= 4:
                rajadas.append((k * HOP, j * HOP))
            k = j
        else:
            k += 1
    return rajadas


def detectar(literal, referencia, keeps, voz, protected=(), conteudo=(), hop=HOP):
    """Candidatos de corte (dicts) ordenados pelo início, já filtrados.

    `literal`: palavras [{w, s, e, ...}]; `referencia`: [(norm, s, e)];
    `keeps`: trechos mantidos da timeline; `voz`: máscara booleana por quadro de `hop`;
    `protected`: intervalos que nunca podem ser cortados;
    `conteudo`: intervalos de números/porcentagens da referência, também intocáveis.
    """
    literal = [dict(w=w['w'], s=float(w['s']), e=float(w['e']),
                    corte=bool(w.get('corte')) or str(w['w']).rstrip().endswith('-'),
                    evento=bool(w.get('evento')))
               for w in literal if norm(w.get('w', ''))]
    if not literal:
        return []
    from video_editor.tropecos import recomecos
    referencia = [(n, float(s), float(e)) for n, s, e in referencia if n]
    par = _mapeamento(referencia, literal)
    achados = []

    def adicionar(tipo, texto, deteccao, cortes, palavras):
        if any(tem_conteudo_especial(p) for p in palavras):
            return
        cortes = [(round(float(a), 3), round(float(b), 3)) for a, b in cortes if b - a > 0]
        if not cortes:
            return
        achados.append(dict(tipo=tipo, texto=texto,
                            deteccao=(round(float(deteccao[0]), 3), round(float(deteccao[1]), 3)),
                            cortes=cortes, palavras=list(palavras)))

    for i, w in enumerate(literal[:-1]):
        a = norm(w['w'])
        # 1) palavra repetida ("eu eu") ou par repetido ("a gente a gente"): corta a 1a.
        for n in (1, 2):
            if i + 2 * n > len(literal):
                continue
            x = [norm(v['w']) for v in literal[i:i + n]]
            y = [norm(v['w']) for v in literal[i + n:i + 2 * n]]
            folga = literal[i + n]['s'] - literal[i + n - 1]['e']
            if (x == y and folga < 0.8 and not (n == 1 and a in REPETICOES_UTEIS)
                    and not recomecos.enfase(literal, i, i + n, n)):
                segunda = literal[i + n]
                adicionar('repetição', ' '.join(v['w'] for v in literal[i:i + 2 * n]),
                          (w['s'], segunda['s']), [(w['s'], segunda['s'])],
                          [v['w'] for v in literal[i:i + 2 * n]])
        # 2) início cortado: palavra que é prefixo da seguinte ("tra trabalho").
        prox = literal[i + 1]
        alvo = norm(prox['w'])
        folga = prox['s'] - w['e']
        if (a not in CURTAS and 2 <= len(a) < len(alvo) and alvo.startswith(a)
                and folga < 0.6 and len(alvo) >= 4):
            adicionar('começo cortado', f'{w["w"]} {prox["w"]}', (w['s'], prox['s']),
                      [(w['s'], prox['s'])], [w['w'], prox['w']])
        # 3) muleta ("hã", "hum") ou "é" esticado.
        if a in MULETAS or (a == 'é' and w['e'] - w['s'] > 0.6):
            adicionar('muleta', w['w'], (w['s'], w['e']), [(w['s'], w['e'])], [w['w']])

    # 4) palavra segurada: palavra curta alongada, alinhada à referência.
    indices = sorted(par)
    for p, q in zip(indices, indices[1:]):
        w, nx = literal[p], literal[q]
        n, dur = len(norm(w['w'])), w['e'] - w['s']
        if n <= 3 and dur > SEGURADA_MIN and par[q] == par[p] + 1:
            a, b = w['s'] + SEGURADA_INICIO, w['e'] - SEGURADA_FIM
            if b - a >= SEGURADA_CORTE_MIN:
                adicionar('palavra segurada', f'{w["w"]} ({dur:.2f}s)', (w['s'], w['e']),
                          [(a, b)], [w['w']])
        # 5) voz entre duas palavras de referência consecutivas: sobra som sem conteúdo.
        if par[q] != par[p] + 1:
            continue
        folga_a, folga_b = w['e'], nx['s']
        if folga_b - folga_a < ENTRE_PALAVRAS_MIN:
            continue
        i0, i1 = int(folga_a / hop), int(folga_b / hop)
        if sum(bool(v) for v in voz[i0:i1]) * hop < ENTRE_PALAVRAS_VOZ:
            continue
        fim_frase = w['w'].rstrip()[-1:] in '.?!'
        a = folga_a + (ENTRE_PALAVRAS_DEPOIS_FRASE if fim_frase else ENTRE_PALAVRAS_ANTES)
        b = folga_b - ENTRE_PALAVRAS_ANTES
        if ENTRE_PALAVRAS_CORTE_MIN <= b - a <= ENTRE_PALAVRAS_MAX:
            meio = [literal[k]['w'] for k in range(p + 1, q)]
            adicionar('voz entre palavras', f'{w["w"]} [{" ".join(meio) or "som"}] {nx["w"]}',
                      (folga_a, folga_b), [(a, b)], meio)

    # 6) voz sem palavra: som que a transcrição literal engoliu (gagueira, falso começo).
    coberto = [False] * len(voz)
    for w in literal:
        i0, i1 = int(w['s'] / hop), int(w['e'] / hop) + 1
        for k in range(max(0, i0), min(len(coberto), i1)):
            coberto[k] = True
    solto = [bool(voz[k]) and not coberto[k] for k in range(len(voz))]
    k = 0
    while k < len(solto):
        if solto[k]:
            j = k
            while j < len(solto) and solto[j]:
                j += 1
            dur = (j - k) * hop
            if VOZ_SEM_PALAVRA_MIN <= dur <= VOZ_SEM_PALAVRA_MAX:
                adicionar('voz sem palavra', f'{dur:.2f}s', (k * hop, j * hop),
                          [(k * hop, j * hop)], [])
            k = j
        else:
            k += 1

    # 7) palavra esticada: absorveu um tropeço; corta uma das rajadas separadas.
    for w in literal:
        dur, n = w['e'] - w['s'], len(norm(w['w']))
        if dur > ESTICADA_MIN and dur > ESTICADA_BASE + ESTICADA_POR_LETRA * n:
            rajadas = _rajadas(voz, w['s'], w['e'])
            opcoes = []
            if len(rajadas) >= 2:
                opcoes = [(w['s'], rajadas[-1][0]), (rajadas[0][1], w['e'])]
            if opcoes:
                adicionar('palavra esticada', f'{w["w"]} ({dur:.2f}s)', (w['s'], w['e']),
                          opcoes, [w['w']])

    # 8) takes repetidos, recomeços e reformulações da transcrição literal.
    achados.extend(recomecos.detectar(literal))

    # Filtros finais: dentro de um único trecho mantido, fora dos protegidos, sem
    # candidatos repetidos no mesmo instante nem intervalos de corte sobrepostos.
    filtrados, vistos, ocupados = [], set(), []
    for x in sorted(achados, key=lambda c: c['cortes'][0][0]):
        cortes = [(a, b) for a, b in x['cortes']
                  if keep_de(keeps, a, b) is not None
                  and not protegido(protected, a, b)
                  and (x['tipo'] in recomecos.TIPOS or not sobrepoe(conteudo, a, b))
                  and not protegido(protected, *x['deteccao'])
                  and not any(_intervalo_sobrepoe(a, b, oa, ob) for oa, ob in ocupados)]
        if not cortes:
            continue
        chave = round(cortes[0][0], 1)
        if chave in vistos:
            continue
        vistos.add(chave)
        ocupados.append(cortes[0])
        x['cortes'] = cortes
        x['ini'], x['fim'] = cortes[0]
        x['contexto'] = _contexto(literal, x['ini'])
        filtrados.append(x)
    return filtrados
