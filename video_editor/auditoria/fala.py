"""The FINAL audio, transcribed again (not the reference transcript): repetitions, leftovers, numbers.

Whisper is pushed towards verbatim with a disfluent prompt, so stutters and retakes that survived the
edit show up as words instead of being cleaned away.
"""
import re
import unicodedata

import numpy as np

MODELO = 'large-v3-turbo'
PROMPT = ('Então, é... eu eu acho que, tipo, tipo assim, a a gente... né? Hã, é, é que o o cara, '
          'ele ele falou, hum, sei lá, tipo... aí, aí eu, eu fui e, é, e fiz.')
CURTAS = {'de', 'que', 'a', 'o', 'e', 'se', 'do', 'da', 'em', 'no', 'na', 'um', 'pra', 'por', 'com', 'os', 'as'}
MULETAS = {'hã', 'ãh', 'hum', 'hmm', 'ahn', 'éé', 'ééé', 'eh', 'ehh', 'ah', 'ahh', 'uh', 'ã'}
REPETE_OK = {'não', 'muito', 'bem', 'tá', 'né', 'é', 'sim', 'nada', 'nunca', 'mais', 'vai', 'pô', 'cara'}
VAZIAS = CURTAS | {'eu', 'é', 'tá', 'né', 'isso', 'aí', 'mas', 'tipo', 'você', 'ele', 'ela', 'uma', 'mais', 'não',
                   'tem', 'foi', 'ser', 'vai', 'como', 'pra', 'pro', 'dos', 'das', 'nos', 'nas', 'ao', 'meu', 'sua'}
FRASE_N, FRASE_JANELA = 4, 90.0  # n-gram that counts as a repeated phrase, and how far apart (s)


def norm(w):
    w = unicodedata.normalize('NFC', w.lower()).strip()
    return re.sub(r'[^\w%-]', '', w).strip('-')


def transcrever(au, sr=16000, modelo=MODELO):
    """Words (w, s, e, p) and segments (text, s, e) of the whole final audio."""
    from faster_whisper import WhisperModel
    try:
        m = WhisperModel(modelo, device='cuda', compute_type='float16', local_files_only=True)
    except Exception:  # no GPU: same model on CPU (slow, still offline)
        m = WhisperModel(modelo, device='cpu', compute_type='int8', local_files_only=True)
    segs, _ = m.transcribe(au.astype(np.float32), language='pt', word_timestamps=True, initial_prompt=PROMPT,
                           condition_on_previous_text=False, beam_size=5, vad_filter=True,
                           vad_parameters={'min_silence_duration_ms': 250})
    palavras, segmentos = [], []
    for s in segs:
        segmentos.append(dict(texto=s.text.strip(), s=round(s.start, 2), e=round(s.end, 2)))
        palavras += [dict(w=w.word.strip(), s=round(w.start, 3), e=round(w.end, 3), p=round(w.probability, 2))
                     for w in (s.words or [])]
    del m
    return dict(modelo=modelo, palavras=palavras, segmentos=segmentos)


def _segmentos_de_palavras(ws, pausa=1.2, maximo=18):
    """Sentences for `fragmentos`, assembled from word timestamps (CrisperWhisper has no segments)."""
    segmentos, atuais = [], []
    for i, w in enumerate(ws):
        texto = str(w.get('w', '')).strip()
        if not texto:
            continue
        atuais.append(w)
        proximo = ws[i + 1] if i + 1 < len(ws) else None
        termina = bool(re.search(r'[.!?…]$', texto))
        silencio = proximo is None or (proximo['s'] - w['e'] > pausa)
        if termina or silencio or len(atuais) >= maximo:
            segmentos.append(dict(texto=' '.join(x['w'] for x in atuais).strip(),
                                  s=round(atuais[0]['s'], 2), e=round(atuais[-1]['e'], 2),
                                  corte=bool(atuais[-1].get('corte'))))
            atuais = []
    if atuais:
        segmentos.append(dict(texto=' '.join(x['w'] for x in atuais).strip(),
                              s=round(atuais[0]['s'], 2), e=round(atuais[-1]['e'], 2),
                              corte=bool(atuais[-1].get('corte'))))
    return segmentos


def transcrever_crisper(video, modelo='turbo'):
    """Literal transcription of the final video with CrisperWhisper (separate venv)."""
    from video_editor import verbatim
    palavras = verbatim.transcrever_arquivo(str(video), modelo=modelo)
    return dict(modelo=f'crisper-{modelo}', palavras=palavras,
                segmentos=_segmentos_de_palavras(palavras))


def _contexto(ws, i, antes=5, depois=8):
    return ' '.join(w['w'] for w in ws[max(0, i - antes):i + depois])


def tropecos(ws):
    """Word-level: repeated word/pair, cut-off start, filler, stretched word (from tropecos.py)."""
    ws = [w for w in ws if norm(w['w'])]
    n_ = [norm(w['w']) for w in ws]
    out = []
    for i in range(len(ws) - 1):
        a = n_[i]
        for n in (1, 2):
            if i + 2 * n > len(ws):
                continue
            if n_[i:i + n] == n_[i + n:i + 2 * n] and ws[i + n]['s'] - ws[i + n - 1]['e'] < 0.8:
                if n == 1 and a in REPETE_OK:
                    continue
                out.append(dict(tipo='repetição', t=ws[i]['s'], texto=' '.join(w['w'] for w in ws[i:i + 2 * n]),
                                contexto=_contexto(ws, i)))
        prox = n_[i + 1]
        if (a not in CURTAS and 2 <= len(a) < len(prox) and prox.startswith(a) and len(prox) >= 4
                and ws[i + 1]['s'] - ws[i]['e'] < 0.6):
            out.append(dict(tipo='começo cortado', t=ws[i]['s'], texto=f"{ws[i]['w']} {ws[i + 1]['w']}",
                            contexto=_contexto(ws, i)))
        if a in MULETAS or (a == 'é' and ws[i]['e'] - ws[i]['s'] > 0.6):
            out.append(dict(tipo='muleta', t=ws[i]['s'], texto=ws[i]['w'], contexto=_contexto(ws, i)))
    for i, w in enumerate(ws):
        d, n = w['e'] - w['s'], len(n_[i])
        if w.get('corte'):
            # CrisperWhisper ends a cut-off word with '-': the take was abandoned mid-word.
            out.append(dict(tipo='palavra cortada', t=w['s'], texto=w['w'], contexto=_contexto(ws, i)))
        # Whisper stretches numbers and the first word after a pause on its own: only alphabetic words,
        # held well past their size, inside running speech
        corrida = i > 0 and w['s'] - ws[i - 1]['e'] < 0.15
        if n_[i].isalpha() and corrida and d > 1.0 and d > 0.3 + 0.12 * n:
            out.append(dict(tipo='palavra esticada', t=w['s'], texto=f"{w['w']} ({d:.2f}s)", contexto=_contexto(ws, i)))
    return _dedup(out)


def _dedup(itens, passo=0.3):
    vistos, lista = [], []
    for x in sorted(itens, key=lambda x: (x['t'], x['tipo'])):
        if any(x['tipo'] == v[0] and abs(x['t'] - v[1]) < passo for v in vistos):
            continue
        vistos.append((x['tipo'], x['t']))
        lista.append(x)
    return lista


def frases_repetidas(ws, n=FRASE_N, janela=FRASE_JANELA):
    """The same run of >= n words said twice within `janela` s (retake left in, sentence said 2x)."""
    ws = [w for w in ws if norm(w['w'])]
    t = [norm(w['w']) for w in ws]
    pos = {}
    for i in range(len(t) - n + 1):
        g = tuple(t[i:i + n])
        if sum(1 for x in g if x not in VAZIAS and len(x) >= 3) < 2:
            continue
        pos.setdefault(g, []).append(i)
    pares = set()
    for lista in pos.values():
        for a_i, p in enumerate(lista):
            for q in lista[a_i + 1:]:
                if q >= p + n and ws[q]['s'] - ws[p]['s'] <= janela:
                    pares.add((p, q))
    out = []
    for p, q in sorted(pares):
        if (p - 1, q - 1) in pares:  # not the start of the match
            continue
        L = n
        while q + L < len(t) and p + L < q and t[p + L] == t[q + L]:
            L += 1
        out.append(dict(tipo='frase repetida', t=ws[p]['s'], t2=ws[q]['s'],
                        texto=' '.join(w['w'] for w in ws[p:p + L]), palavras=L,
                        contexto=' '.join(w['w'] for w in ws[q:q + L + 6])))
    return out


def fragmentos(segmentos, emendas=()):
    """Short sentence that trails off ("Acho que o país mais...") or restarts in the next sentence."""
    out = []
    for i, s in enumerate(segmentos):
        palavras = [norm(x) for x in s['texto'].split() if norm(x)]
        if not palavras or len(palavras) > 10:
            continue
        prox = segmentos[i + 1] if i + 1 < len(segmentos) else None
        motivo = None
        if s['texto'].rstrip().endswith(('...', '…')):
            motivo = 'frase termina no ar (reticências)'
        elif s.get('corte'):
            motivo = 'palavra cortada no fim (recomeço de frase)'
        elif prox and prox['s'] - s['e'] < 4 and 2 <= len(palavras) <= 6:
            # the whole short sentence is said again at the start of the next one (anaphora like
            # "Por que homens... / Por que esse..." shares only the first words and is style, not a retake)
            pn = [norm(x) for x in prox['texto'].split() if norm(x)]
            iguais = next((k for k, (a, b) in enumerate(zip(palavras, pn)) if a != b), min(len(palavras), len(pn)))
            if iguais >= max(2, len(palavras) - 1):
                motivo = 'frase recomeça logo depois (retomada)'
        if not motivo:
            continue
        perto = [e for e in emendas if s['s'] - 0.5 <= e <= s['e'] + 1.0]
        out.append(dict(tipo='sobra de frase', t=s['s'], texto=s['texto'], motivo=motivo,
                        emenda=round(perto[0], 2) if perto else None,
                        contexto=prox['texto'] if prox else ''))
    return out


def _trechos_sem_palavra(voz, ws, hop, minimo, maximo):
    coberto = np.zeros(len(voz), bool)
    for w in ws:
        a = max(0, int(w['s'] / hop))
        b = min(len(voz), int(w['e'] / hop) + 1)
        if b > a:
            coberto[a:b] = True
    solto = voz & ~coberto
    out, i = [], 0
    while i < len(solto):
        if solto[i]:
            j = i
            while j < len(solto) and solto[j]:
                j += 1
            dur = (j - i) * hop
            if dur >= minimo - 1e-9 and (maximo is None or dur <= maximo + 1e-9):
                out.append(dict(tipo='som sem palavra', t=round(i * hop, 2), dur=round(dur, 2)))
            i = j
        else:
            i += 1
    return out


def voz_sem_palavra(voz, ws, hop=0.01, minimo=0.3, maximo=1.5):
    """Voice energy with no transcribed word: what Whisper swallowed (stutter, half word left at a join)."""
    return _trechos_sem_palavra(voz, ws, hop, minimo, maximo)


def voz_sem_palavra_inteiro(voz, ws, hop=0.01, minimo=0.6, limite=30):
    """Every >= `minimo` s of voice energy without any word, anywhere in the final (longest first)."""
    trechos = _trechos_sem_palavra(voz, ws, hop, minimo, None)
    return sorted(trechos, key=lambda x: (-x['dur'], x['t']))[:limite]


# ---- numbers ----

UNIDADES = {'zero': 0, 'um': 1, 'uma': 1, 'dois': 2, 'duas': 2, 'três': 3, 'tres': 3, 'quatro': 4, 'cinco': 5,
            'seis': 6, 'sete': 7, 'oito': 8, 'nove': 9, 'dez': 10, 'onze': 11, 'doze': 12, 'treze': 13,
            'quatorze': 14, 'catorze': 14, 'quinze': 15, 'dezesseis': 16, 'dezessete': 17, 'dezoito': 18,
            'dezenove': 19, 'vinte': 20, 'trinta': 30, 'quarenta': 40, 'cinquenta': 50, 'sessenta': 60,
            'setenta': 70, 'oitenta': 80, 'noventa': 90, 'cem': 100, 'cento': 100, 'duzentos': 200,
            'duzentas': 200, 'trezentos': 300, 'trezentas': 300, 'quatrocentos': 400, 'quinhentos': 500,
            'seiscentos': 600, 'setecentos': 700, 'oitocentos': 800, 'novecentos': 900}
MULT = {'mil': 1e3, 'milhão': 1e6, 'milhões': 1e6, 'milhao': 1e6, 'milhoes': 1e6, 'mi': 1e6,
        'bilhão': 1e9, 'bilhões': 1e9, 'bilhao': 1e9, 'bilhoes': 1e9, 'bi': 1e9, 'trilhão': 1e12, 'trilhões': 1e12}
_DIGITO = re.compile(r'^\d{1,3}(?:\.\d{3})+(?:,\d+)?$|^\d+(?:,\d+)?$|^\d+(?:\.\d+)?$')


def _valor_digitos(tok):
    tok = tok.strip('%').rstrip('.,')
    if not tok or not _DIGITO.match(tok):
        return None
    if re.fullmatch(r'\d{1,3}(?:\.\d{3})+(?:,\d+)?', tok):
        tok = tok.replace('.', '').replace(',', '.')
    elif ',' in tok:
        tok = tok.replace(',', '.')
    elif re.fullmatch(r'\d+\.\d+', tok) and len(tok.split('.')[1]) == 3:
        tok = tok.replace('.', '')  # "14.000"
    try:
        return float(tok)
    except ValueError:
        return None


def numeros(tokens):
    """Numbers in a token list [(text, time)]: digits ("82%", "1.200", "14 mil") and spoken words
    ("oitenta e dois", "três milhões"). Returns [(value, time, text)]."""
    toks = []
    for texto, t in tokens:
        for parte in re.findall(r'R?\$?\d[\d.,]*%?|[^\W\d_]+', str(texto)):
            toks.append((parte, t))
    out, i = [], 0
    while i < len(toks):
        bruto, t = toks[i]
        tok = norm(bruto)
        v = _valor_digitos(bruto.lower().lstrip('r$')) if bruto[:1].isdigit() or bruto[:1] in 'Rr$' else None
        j = i + 1
        if v is None and tok in UNIDADES and not (tok in ('um', 'uma') and (j >= len(toks) or norm(toks[j][0]) not in MULT)):
            total, atual = 0.0, float(UNIDADES[tok])
            while j < len(toks):
                nx = norm(toks[j][0])
                if nx == 'e' and j + 1 < len(toks) and norm(toks[j + 1][0]) in UNIDADES:
                    atual += UNIDADES[norm(toks[j + 1][0])]
                    j += 2
                elif nx in UNIDADES and UNIDADES[nx] < atual and nx not in ('um', 'uma'):
                    atual += UNIDADES[nx]
                    j += 1
                elif nx in MULT:
                    total += max(atual, 1) * MULT[nx]
                    atual = 0.0
                    j += 1
                    if j < len(toks) and norm(toks[j][0]) == 'e' and j + 1 < len(toks) and norm(toks[j + 1][0]) in UNIDADES:
                        atual = float(UNIDADES[norm(toks[j + 1][0])])
                        j += 2
                else:
                    break
            v = total + atual
        elif v is not None:
            while j < len(toks) and norm(toks[j][0]) in MULT:
                v *= MULT[norm(toks[j][0])]
                j += 1
        if v is not None:
            if j + 1 < len(toks) and norm(toks[j][0]) == 'por' and norm(toks[j + 1][0]) == 'cento':
                j += 2  # "por cento" belongs to this number, it is not a "cem"
            bruto = ' '.join(x for x, _ in toks[i:j])
            from video_editor.verbatim import normalizar_numeros
            out.append((v, t, normalizar_numeros(bruto)))
            i = j
        else:
            i += 1
    return out


def mesmo_numero(a, b):
    if a == b:
        return True
    if min(a, b) <= 0:
        return False
    r = max(a, b) / min(a, b)
    return abs(r - 1) < 0.005 or any(abs(r - m) < 1e-6 * m for m in (1e3, 1e6, 1e9))  # "14 mil" read as 14


def parecido(a, b):
    """Close enough to be the same figure said wrong (82 x 72, 14 mil x 15 mil); not a different fact."""
    if min(a, b) <= 0 or mesmo_numero(a, b):
        return False
    if max(a, b) < 10:  # small counts ("2 coisas", "3 apps") differ all the time
        return False
    return max(a, b) / min(a, b) <= 1.6


def comparar_numeros(tela, falados, antes=6.0, depois=12.0):
    """tela: [(value, t, ocr text)] in the second each number APPEARED; falados: [(value, t, text)].
    Flags pairs card x speech that are close but not equal, when neither matches anything else nearby."""
    out, vistos = [], set()
    for vt, tt, txt in tela:
        perto = [(vf, tf, f) for vf, tf, f in falados if tt - antes <= tf <= tt + depois]
        if not perto or any(mesmo_numero(vt, vf) for vf, _, _ in perto):
            continue
        for vf, tf, f in perto:
            if not parecido(vt, vf):
                continue
            cards = [v for v, t, _ in tela if tf - depois <= t <= tf + antes]
            if any(mesmo_numero(v, vf) for v in cards):
                continue
            chave = (round(vt, 3), round(vf, 3))
            if chave in vistos:
                continue
            vistos.add(chave)
            out.append(dict(t=round(tt, 1), tela=txt, valor_tela=vt, t_fala=round(tf, 1), fala=f, valor_fala=vf))
    return out
