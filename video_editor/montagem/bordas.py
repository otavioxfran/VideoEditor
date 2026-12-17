"""Da decisão editorial para intervalos de corte no áudio real.

O tempo do Whisper erra a borda da palavra; aqui a voz real é medida com o VAD
Silero e com a energia RMS em quadros de 10 ms. Os cortes caem no vale de
energia, respeitam a voz de quem fica e deixam uma pausa variável conforme a
pontuação (ou a marcação editorial de pausa).
"""
import math

import numpy as np

from video_editor.tropecos.audio import HOP, energia

# Voz real: VAD ou energia acima do limiar de fala.
LIMIAR_DB = 35.0          # dB abaixo do percentil 90 da fala para considerar voz
AVANCO_VOZ_MAX = 0.35     # s máximos que a voz real pode avançar/recuar além do tempo transcrito
VAD_SILENCIO_MS = 100     # silêncio mínimo para o VAD separar dois trechos de fala
VAD_JANELA_PAD_MS = 0     # sem pad do VAD: a borda fina vem da energia

# Pausas alvo entre palavras mantidas (segundos).
PAUSA_SEM_PONTUACAO = 0.18   # vírgula, ponto e vírgula ou sem pontuação
PAUSA_PONTO = 0.32           # ponto, reticências
PAUSA_EXCLAMACAO = 0.38      # interrogação ou exclamação
PAUSA_RESPIRO = 0.45         # pausa editorial "respiro"
PAUSA_PIADA = 0.70           # pausa editorial "piada" (antes da frase seguinte)
PAUSA_BORDA = 0.18           # respiro mantido antes da primeira e depois da última palavra

FRACAO_DEPOIS_A = 0.40       # ~40% da pausa fica depois do fim real de A
FRACAO_ANTES_B = 0.60        # ~60% da pausa fica antes do começo real de B
JANELA_VALE = 0.03           # ±30 ms para escolher o quadro de menor energia
TOCAR = 0.02                 # cortes com distância menor que 20 ms se juntam
SOBRA_MIN = 0.08             # resto de fala mantida < 80 ms entre dois cortes vira corte
SOBREPOSICAO_MAX = 0.5       # palavra removida que divide mais que isso do seu tempo com uma mantida fica
EPS = 1e-6

_PAUSAS_EDITORIAIS = {'respiro': PAUSA_RESPIRO, 'piada': PAUSA_PIADA}


def _mascara_voz(palavras, audio, sr):
    """Máscara por quadro de 10 ms: VAD Silero OU energia acima do limiar."""
    db = energia(audio, sr)
    n = len(db)
    voz = np.zeros(n, dtype=bool)
    if not n:
        return voz, db
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        trechos = get_speech_timestamps(
            np.asarray(audio, dtype=np.float32),
            VadOptions(min_silence_duration_ms=VAD_SILENCIO_MS,
                       speech_pad_ms=VAD_JANELA_PAD_MS),
            sampling_rate=sr,
        )
    except Exception:
        trechos = []
    for trecho in trechos or ():
        a = int(math.floor(float(trecho.get('start', 0)) / sr / HOP))
        b = int(math.ceil(float(trecho.get('end', 0)) / sr / HOP))
        voz[max(0, a):min(n, b)] = True

    fala = np.zeros(n, dtype=bool)
    for palavra in palavras:
        if palavra.get('evento'):
            continue
        s, e = float(palavra.get('s', 0.0)), float(palavra.get('e', 0.0))
        a = max(0, int(math.floor(s / HOP)))
        b = min(n, int(math.ceil(e / HOP)))
        if b > a:
            fala[a:b] = True
    base = db[fala] if fala.any() else db
    if len(base) and float(np.percentile(db, 90) - np.percentile(db, 10)) >= 1.0:
        limiar = float(np.percentile(base, 90)) - LIMIAR_DB
        voz |= db > limiar
    return voz, db


def _fim_real_voz(palavra, indice, palavras, voz, total):
    """Fim real da voz de uma palavra: avança de `e` enquanto houver voz."""
    t = float(palavra.get('e', 0.0))
    limite = min(total, t + AVANCO_VOZ_MAX)
    if indice + 1 < len(palavras):
        limite = min(limite, max(t, float(palavras[indice + 1].get('s', t))))
    n = len(voz)
    fim = t
    i = max(0, int(math.floor(t / HOP + 1e-9)))
    while i < n and i * HOP < limite - 1e-9:
        if not voz[i]:
            break
        fim = min((i + 1) * HOP, limite)
        i += 1
    return min(fim, limite)


def _inicio_real_voz(palavra, indice, palavras, voz):
    """Começo real da voz de uma palavra: recua de `s` enquanto houver voz."""
    t = float(palavra.get('s', 0.0))
    limite = max(0.0, t - AVANCO_VOZ_MAX)
    if indice - 1 >= 0:
        antes = float(palavras[indice - 1].get('e', t))
        limite = max(limite, min(t, antes))
    inicio = t
    i = int(math.floor((t - 1e-9) / HOP))
    while i >= 0 and (i + 1) * HOP > limite + 1e-9:
        if not voz[i]:
            break
        inicio = max(i * HOP, limite)
        i -= 1
    return max(inicio, limite)


def _vale(db, alvo, minimo, maximo):
    """Tempo do quadro de menor energia perto de `alvo`, dentro de [mínimo, máximo]."""
    if not len(db):
        return min(max(alvo, minimo), maximo)
    minimo = max(0.0, float(minimo))
    maximo = float(maximo)
    if maximo < minimo:
        maximo = minimo
    inicio = max(0, int(math.ceil(minimo / HOP - 1e-9)))
    fim = min(len(db) - 1, int(math.floor(maximo / HOP + 1e-9)))
    p0 = max(inicio, int(math.ceil((alvo - JANELA_VALE) / HOP - 1e-9)))
    p1 = min(fim, int(math.floor((alvo + JANELA_VALE) / HOP + 1e-9)))
    if p0 > p1:
        # Sem quadro exato na janela: usa o mais próximo dentro do intervalo permitido.
        p0 = max(inicio, min(fim, int(round(alvo / HOP))))
        p1 = p0
    melhor = min(
        range(p0, p1 + 1),
        key=lambda i: (float(db[i]), abs(i * HOP - alvo)),
    )
    return min(max(melhor * HOP, minimo), maximo)


def _pausa_alvo(palavra_a, indice_a, lista_frases, pausas_editoriais,
                mantidas_por_frase):
    for frase in lista_frases:
        indices = frase.get('palavras', [])
        if indice_a not in indices:
            continue
        fid = frase['id']
        if fid in pausas_editoriais and mantidas_por_frase.get(fid) == indice_a:
            return _PAUSAS_EDITORIAIS[pausas_editoriais[fid]], pausas_editoriais[fid]
        break
    texto = str(palavra_a.get('w', '')).rstrip().rstrip('"\'”’)]}')
    ultimo = texto[-1] if texto else ''
    if ultimo in '?!':
        return PAUSA_EXCLAMACAO, 'exclamação/interrogação'
    if ultimo in '.…':
        return PAUSA_PONTO, 'ponto'
    if ultimo in ',;:':
        return PAUSA_SEM_PONTUACAO, 'vírgula'
    return PAUSA_SEM_PONTUACAO, 'sem pontuação'


def _juntar_motivos(motivos):
    unicos = []
    for motivo in motivos:
        texto = str(motivo or '').strip()
        if texto and texto not in unicos:
            unicos.append(texto)
    return ' + '.join(unicos) if unicos else 'montagem'


def _motivos_por_palavra(palavras, lista_frases, decisao):
    por_id = {f['id']: f for f in lista_frases}
    motivos = [None] * len(palavras)
    for item in decisao.get('cortar', []):
        frase = por_id.get(item.get('frase'))
        if not frase:
            continue
        indices = list(frase.get('palavras', []))
        if item.get('de') is not None and item.get('ate') is not None:
            indices = indices[int(item['de']) - 1:int(item['ate'])]
        motivo = str(item.get('motivo') or f"frase {frase['id']}").strip()
        for indice in indices:
            if 0 <= indice < len(palavras):
                motivos[indice] = motivo
    return motivos


def _aplicar_eventos(motivos, palavras):
    """Palavra evento entre duas palavras removidas sai junto com elas."""
    total = len(palavras)
    for i, palavra in enumerate(palavras):
        if not palavra.get('evento') or motivos[i] is not None:
            continue
        antes = i - 1
        while antes >= 0 and palavras[antes].get('evento'):
            antes -= 1
        depois = i + 1
        while depois < total and palavras[depois].get('evento'):
            depois += 1
        if (antes >= 0 and depois < total and motivos[antes] is not None
                and motivos[depois] is not None):
            motivos[i] = motivos[antes]


def _proteger_sobrepostas(motivos, palavras):
    """Palavra removida que ocupa o mesmo tempo de uma mantida não é cortada.

    O CrisperWhisper às vezes dá o mesmo intervalo a duas palavras (o tropeço e a
    palavra certa, ex.: "Po," e "palavra."): cortar o tropeço levaria a palavra junto.
    """
    mantidas = [(float(w.get('s', 0.0)), float(w.get('e', 0.0)))
                for i, w in enumerate(palavras) if motivos[i] is None and not w.get('evento')]
    for i, palavra in enumerate(palavras):
        if motivos[i] is None:
            continue
        s, e = float(palavra.get('s', 0.0)), float(palavra.get('e', 0.0))
        duracao = max(e - s, EPS)
        for ms, me in mantidas:
            if min(e, me) - max(s, ms) > SOBREPOSICAO_MAX * duracao:
                motivos[i] = None
                break


def _arredondar(cortes):
    saida = []
    for corte in cortes:
        start = math.ceil(round(float(corte['start']), 6) * 1000 - 1e-6) / 1000
        end = math.floor(round(float(corte['end']), 6) * 1000 + 1e-6) / 1000
        if end > start + EPS:
            saida.append(dict(start=start, end=end, motivo=corte['motivo']))
    return saida


def _unir_tocando(cortes):
    if not cortes:
        return []
    ordenados = sorted(cortes, key=lambda c: (c['start'], c['end']))
    saida = [dict(ordenados[0])]
    for corte in ordenados[1:]:
        anterior = saida[-1]
        if corte['start'] - anterior['end'] < TOCAR:
            anterior['end'] = max(anterior['end'], corte['end'])
            anterior['motivo'] = _juntar_motivos([anterior['motivo'], corte['motivo']])
        else:
            saida.append(dict(corte))
    return saida


def _fechar_sobras(cortes):
    """Restos de mídia mantida < 80 ms entre dois cortes viram parte do corte."""
    cortes = _unir_tocando(cortes)
    mudou = True
    while mudou and len(cortes) > 1:
        mudou = False
        for i in range(len(cortes) - 1):
            sobra = cortes[i + 1]['start'] - cortes[i]['end']
            if 0 <= sobra < SOBRA_MIN:
                cortes[i]['end'] = cortes[i + 1]['end']
                cortes[i]['motivo'] = _juntar_motivos(
                    [cortes[i]['motivo'], cortes[i + 1]['motivo']]
                )
                del cortes[i + 1]
                cortes = _unir_tocando(cortes)
                mudou = True
                break
    return cortes


def planejar_cortes(palavras, frases, decisao, audio, sr):
    """Planeja os cortes `{start, end, motivo}` em segundos da mídia original."""
    total = len(audio) / float(sr) if sr else 0.0
    voz, db = _mascara_voz(palavras, audio, sr)
    motivos = _motivos_por_palavra(palavras, frases, decisao)
    _aplicar_eventos(motivos, palavras)
    _proteger_sobrepostas(motivos, palavras)

    mantidas = [i for i in range(len(palavras)) if motivos[i] is None]
    if not mantidas:
        if total <= 0:
            return []
        return [dict(start=0.0, end=round(total, 3),
                     motivo='tudo removido pela decisão')]

    pausas_editoriais = {
        int(p['depois_da_frase']): p['tipo']
        for p in decisao.get('pausas', [])
    }
    mantidas_por_frase = {}
    for frase in frases:
        mantidos = [i for i in frase.get('palavras', []) if motivos[i] is None]
        if mantidos:
            mantidas_por_frase[frase['id']] = max(mantidos)

    cortes = []

    def alvo_entre(indice_a):
        return _pausa_alvo(
            palavras[indice_a], indice_a, frases, pausas_editoriais,
            mantidas_por_frase,
        )

    # Borda inicial: corta do zero até perto da voz real da primeira mantida.
    primeiro = mantidas[0]
    removidas_antes = [i for i in range(primeiro) if motivos[i] is not None]
    inicio_primeira = _inicio_real_voz(
        palavras[primeiro], primeiro, palavras, voz
    )
    if removidas_antes:
        fim_removidas_antes = max(float(palavras[i].get('e', 0.0)) for i in removidas_antes)
        b = max(fim_removidas_antes, inicio_primeira - PAUSA_BORDA)
        minimo_b = fim_removidas_antes
        motivo_borda = _juntar_motivos([motivos[i] for i in removidas_antes])
    else:
        b = inicio_primeira - PAUSA_BORDA
        minimo_b = 0.0
        motivo_borda = 'borda inicial'
    b = min(max(b, 0.0), total)
    if b > EPS:
        b = _vale(db, b, minimo_b, min(inicio_primeira, total))
        if b > EPS:
            cortes.append(dict(start=0.0, end=b, motivo=motivo_borda))

    # Trechos entre palavras mantidas consecutivas: remoção de palavras e/ou
    # encolhimento de silêncio interno.
    for posicao in range(len(mantidas) - 1):
        ia, ib = mantidas[posicao], mantidas[posicao + 1]
        a_palavra, b_palavra = palavras[ia], palavras[ib]
        fim_a = _fim_real_voz(a_palavra, ia, palavras, voz, total)
        inicio_b = _inicio_real_voz(b_palavra, ib, palavras, voz)
        alvo, _tipo = alvo_entre(ia)

        if ib > ia + 1:
            removidas = list(range(ia + 1, ib))
            r_s = min(float(palavras[i].get('s', 0.0)) for i in removidas)
            r_e = max(float(palavras[i].get('e', 0.0)) for i in removidas)
            sil_esq = max(0.0, r_s - fim_a)
            sil_dir = max(0.0, inicio_b - r_e)
            total_sil = sil_esq + sil_dir
            p = min(alvo, total_sil)
            if p > EPS:
                esquerda = min(sil_esq, FRACAO_DEPOIS_A * p)
                direita = min(sil_dir, FRACAO_ANTES_B * p)
                falta = p - (esquerda + direita)
                if falta > EPS and esquerda < sil_esq:
                    acrescimo = min(falta, sil_esq - esquerda)
                    esquerda += acrescimo
                    falta -= acrescimo
                if falta > EPS and direita < sil_dir:
                    direita += min(falta, sil_dir - direita)
            else:
                esquerda = direita = 0.0
            a = fim_a + esquerda
            b = inicio_b - direita
            # Ajuste no vale de energia sem comer A, B nem as palavras removidas.
            a = _vale(db, a, fim_a, min(r_s, a + JANELA_VALE))
            b = _vale(db, b, max(r_e, b - JANELA_VALE), inicio_b)
            if a >= b - EPS:
                a, b = fim_a, inicio_b
            motivo = _juntar_motivos([motivos[i] for i in removidas])
            sobra_silencio = max(0.0, a - fim_a) + max(0.0, inicio_b - b)
            if sobra_silencio < TOCAR:
                motivo = f'{motivo}; grudado'
            if b > a + EPS:
                cortes.append(dict(start=a, end=b, motivo=motivo))
        else:
            # Silêncio interno entre duas palavras mantidas: só encolhe se passar do alvo.
            if inicio_b - fim_a > alvo + EPS:
                p = alvo
                a = fim_a + FRACAO_DEPOIS_A * p
                b = inicio_b - FRACAO_ANTES_B * p
                a = _vale(db, a, fim_a, min(inicio_b, a + JANELA_VALE))
                b = _vale(db, b, max(fim_a, b - JANELA_VALE), inicio_b)
                if b > a + EPS:
                    cortes.append(dict(
                        start=a, end=b,
                        motivo=f'pausa interna ({_tipo}, alvo {alvo:.2f} s)',
                    ))

    # Borda final: corta do fim da voz até o fim da mídia, deixando o respiro.
    ultimo = mantidas[-1]
    removidas_depois = [i for i in range(ultimo + 1, len(palavras)) if motivos[i] is not None]
    fim_ultima = _fim_real_voz(palavras[ultimo], ultimo, palavras, voz, total)
    if removidas_depois:
        inicio_removidas_depois = min(
            float(palavras[i].get('s', total)) for i in removidas_depois
        )
        a = min(inicio_removidas_depois, fim_ultima + PAUSA_BORDA)
        maximo_a = inicio_removidas_depois
        motivo_borda = _juntar_motivos([motivos[i] for i in removidas_depois])
    else:
        a = fim_ultima + PAUSA_BORDA
        maximo_a = total
        motivo_borda = 'borda final'
    a = max(fim_ultima, min(a, total))
    if a < total - EPS:
        a = _vale(db, a, fim_ultima, min(maximo_a, total))
        if total > a + EPS:
            cortes.append(dict(start=a, end=total, motivo=motivo_borda))

    return _arredondar(_fechar_sobras(cortes))
