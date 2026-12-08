"""Triagem dos alertas: confere cada um na gravação original e no plano do export.

A auditoria do final acusa muito falso positivo (repetição inventada pelo transcritor, lista
dita de propósito, zoom de enquadramento contado como pulo de rosto). Aqui cada item recebe
um `status` (`confirmado`, `descartado` ou `incerto`) e um `motivo` curto. Só o que sobra vai
para a revisão humana.

As regras são funções puras sobre dicionários; a única parte que abre mídia é
`medir_rostos`, usada por `run.auditar` para os pulos de rosto que o plano do export não
explica.
"""
import json
import re

from video_editor.auditoria import fala
from video_editor.timeline import output_to_source

CONFIRMADO, DESCARTADO, INCERTO = 'confirmado', 'descartado', 'incerto'
TOLERANCIA_EMENDA = 0.01   # s: um corte só conta se cai entre as duas ocorrências
TOLERANCIA_STATUS = 0.15   # s: perto o bastante do item para ser o mesmo trecho
ESCALA_PUNCH = 1.1         # tamanho relativo do rosto numa troca de enquadramento planejada
TOLERANCIA_PUNCH = 0.04

# Itens do relatório que recebem `status`/`motivo` (em `d`, chave -> rótulo do resumo).
CATEGORIAS = (
    ('alarmes_visuais', 'Alarmes visuais'),
    ('emendas', 'Emendas com problema'),
    ('tropecos', 'Tropeços (palavra)'),
    ('frases_repetidas', 'Frases repetidas'),
    ('fragmentos', 'Sobras de frase'),
    ('sons_sem_palavra', 'Som sem palavra perto de emenda'),
    ('sons_sem_palavra_inteiro', 'Voz sem palavra (vídeo inteiro)'),
    ('numeros', 'Números fala × tela'),
    ('espelhado', 'Texto espelhado'),
    ('fala_removida', 'Falas removidas ≥ 1 s'),
    ('gestos', 'Gestos (rosto e mão)'),
)


def _norm(texto):
    return fala.norm(str(texto))


def _fim_de_frase(palavra):
    return bool(re.search(r'[.!?…]$', str(palavra.get('w', '')).strip()))


def _emenda_entre(t1_fim, t2_inicio, emendas):
    """A emenda tem de cair no vão entre as duas ocorrências (não na emenda que as colou)."""
    return any(t1_fim + TOLERANCIA_EMENDA < e < t2_inicio - TOLERANCIA_EMENDA
               for e in emendas or ())


def _indice(palavras, texto, t, tolerancia=0.35):
    alvo = _norm(texto)
    for i, w in enumerate(palavras):
        if _norm(w['w']) == alvo and abs(float(w['s']) - float(t)) <= tolerancia:
            return i
    return None


def _ocorrencias(item, palavras_final):
    """(i, j, n): índices da 1ª e da 2ª ocorrência e quantas palavras cada uma tem."""
    if not palavras_final:
        return None
    if item.get('tipo') == 'frase repetida':
        partes = str(item.get('texto', '')).split()
        if not partes:
            return None
        i = _indice(palavras_final, partes[0], item['t'])
        j = _indice(palavras_final, partes[0], item['t2'])
        n = int(item.get('palavras') or 0)
        if i is None or j is None or n <= 0:
            return None
        return i, j, n
    partes = str(item.get('texto', '')).split()
    if len(partes) < 2 or len(partes) % 2:
        return None
    n = len(partes) // 2
    i = _indice(palavras_final, partes[0], item['t'])
    if i is None or i + 2 * n > len(palavras_final):
        return None
    return i, i + n, n


def _sequencia(palavras, n):
    return [_norm(w['w']) for w in palavras[:n]]


def _ocorrencias_na_gravacao(palavras, seq, inicio, fim, tolerancia=0.6):
    """Quantas ocorrências distintas a gravação tem entre os dois pontos do final.

    Duas ocorrências do mesmo trecho (índices diferentes) = a gravação realmente repete.
    A palavra que o transcritor do final duplicou na emenda mapeia para um único ponto da
    gravação, então conta uma vez só.
    """
    if not palavras or not seq:
        return 0
    norm = [_norm(w['w']) for w in palavras]
    n = len(seq)
    indices = set()
    for i in range(len(norm) - n + 1):
        if (norm[i:i + n] == seq
                and inicio - tolerancia <= float(palavras[i]['s']) <= fim + tolerancia):
            indices.add(i)
    return len(indices)


def _enumeracao(palavras_final, i, j, n):
    """Mesmo começo repetido com palavra final diferente: é lista, não tropeço."""
    seq = _sequencia(palavras_final[i:i + n], n)
    finais = []
    for k in range(len(palavras_final) - n + 1):
        if not (i - n <= k <= j + n) or _sequencia(palavras_final[k:k + n], n) != seq:
            continue
        finais.append(_norm(palavras_final[k + n]['w']) if k + n < len(palavras_final) else None)
    distintos = {f for f in finais if f}
    return len(finais) >= 2 and len(distintos) >= 2


def _anadiplose(palavras_final, i, j, n, emendas):
    """A 1ª ocorrência fecha a frase e a 2ª abre a seguinte: é ênfase, nunca tropeço."""
    fim = i + n - 1
    if fim >= len(palavras_final) or not _fim_de_frase(palavras_final[fim]):
        return False
    if j == fim + 1:
        abre = True
    elif j < len(palavras_final):
        anterior = palavras_final[j - 1]
        abre = _fim_de_frase(anterior) or float(palavras_final[j]['s']) - float(anterior['e']) >= 0.35
    else:
        abre = False
    if not abre:
        return False
    entre = palavras_final[fim + 1:j]
    if any(x.get('corte') or _norm(x['w']) in fala.MULETAS for x in entre):
        return False
    return not _emenda_entre(float(palavras_final[fim]['e']), float(palavras_final[j]['s']), emendas)


def triar_repeticao(item, ctx):
    """Casos 1–3: repetição inventada, lista dita de propósito e anadiplose."""
    palavras_final = ctx.get('palavras_final') or []
    local = _ocorrencias(item, palavras_final)
    if local is None:
        return INCERTO, 'não localizei as duas ocorrências na transcrição do final'
    i, j, n = local
    if j + n > len(palavras_final):
        return INCERTO, 'a 2ª ocorrência passa do fim da transcrição'
    t1_fim = float(palavras_final[i + n - 1]['e'])
    t2_inicio = float(palavras_final[j]['s'])
    if _anadiplose(palavras_final, i, j, n, ctx.get('emendas')):
        return DESCARTADO, 'ênfase: a frase termina e a seguinte começa com a mesma expressão'
    if item.get('tipo') == 'frase repetida' and _enumeracao(palavras_final, i, j, n):
        return DESCARTADO, 'lista: o mesmo começo se repete com a palavra final diferente'
    if _emenda_entre(t1_fim, t2_inicio, ctx.get('emendas')):
        return CONFIRMADO, 'há uma emenda entre as duas ocorrências (juntou duas tentativas)'
    gravacao = _fontes(ctx)
    if not gravacao:
        return INCERTO, 'sem transcrição da gravação para conferir a repetição'
    seq = _sequencia(palavras_final[i:i + n], n)
    inicio = output_to_source(ctx['timeline'], max(0.0, float(palavras_final[i]['s']) - ctx.get('offset', 0.0)))
    fim = output_to_source(ctx['timeline'], max(0.0, t2_inicio - ctx.get('offset', 0.0)))
    contas = [_ocorrencias_na_gravacao(fonte, seq, inicio, fim) for fonte in gravacao]
    if max(contas) >= 2:
        return CONFIRMADO, 'a gravação também repete: a repetição sobrou no final'
    motivo = 'a gravação tem uma vez só' if 1 in contas else 'a gravação não tem essa repetição'
    return DESCARTADO, motivo


def _razao_punch(antes, depois, escala):
    if not antes or not depois:
        return False
    razao = float(depois) / float(antes)
    return (abs(razao - escala) <= TOLERANCIA_PUNCH
            or abs(razao - 1.0 / escala) <= TOLERANCIA_PUNCH)


# A jump cut in the same framing always moves the face a little; below this share of the frame
# it is the normal look of a talking-head edit, not a defect.
SALTO_PEQUENO = 0.15
# A filler sound right at a splice is a leftover of the cut; away from splices it is just speech.
PERTO_DA_EMENDA = 0.35


def _salto(item):
    m = re.search(r'salto\s+([\d.]+)', str(item.get('detalhe') or ''))
    return float(m.group(1)) if m else None


def _perto_de_emenda(ctx, t):
    return any(abs(float(e) - float(t)) <= PERTO_DA_EMENDA for e in ctx.get('emendas') or ())


def triar_tropeco_solto(item, ctx):
    """Filler and cut-off words: what matters is whether a splice made them."""
    t = float(item.get('t') or 0.0)
    perto = _perto_de_emenda(ctx, t)
    tipo = item.get('tipo')
    if tipo == 'muleta':
        if perto:
            return CONFIRMADO, 'muleta colada numa emenda: sobra do corte'
        return DESCARTADO, 'muleta natural da fala, longe de emenda'
    if perto:
        return CONFIRMADO, 'a emenda cortou a palavra'
    return INCERTO, 'gaguejo na gravação, longe de emenda (dá para cortar)'


def triar_pulo_rosto(item, ctx):
    """Caso 4: a troca de enquadramento planejada não é pulo de rosto."""
    status, motivo = _triar_pulo_rosto(item, ctx)
    salto = _salto(item)
    if status != DESCARTADO and salto is not None and salto < SALTO_PEQUENO:
        return DESCARTADO, f'jump cut pequeno ({salto:.2f} do quadro) no mesmo enquadramento'
    return status, motivo


def _triar_pulo_rosto(item, ctx):
    escala = float(ctx.get('escala_punch_in') or ESCALA_PUNCH)
    t = round(float(item['t']), 2)
    plano = ctx.get('planos') or {}
    perto = [v for k, v in plano.items() if abs(float(k) - t) <= TOLERANCIA_STATUS]
    if perto:
        antes, depois = perto[0]
        if float(antes) != float(depois) and _razao_punch(antes, depois, escala):
            return DESCARTADO, 'troca de enquadramento planejada'
        return CONFIRMADO, 'a emenda não troca o enquadramento planejado'
    medicoes = ctx.get('rostos') or {}
    medidas = [v for k, v in medicoes.items() if abs(float(k) - t) <= TOLERANCIA_STATUS]
    if medidas:
        antes, depois = medidas[0]
        if _razao_punch(antes, depois, escala):
            return DESCARTADO, 'troca de enquadramento planejada'
        return CONFIRMADO, 'pulo de rosto sem troca de enquadramento planejada'
    return INCERTO, 'não consegui medir o rosto antes e depois da emenda'


def _tem_voz(voz, hop, inicio, duracao):
    if voz is None or not len(voz):
        return None
    a = max(0, int(float(inicio) / hop))
    b = min(len(voz), int((float(inicio) + float(duracao)) / hop) + 1)
    return bool(a < b and voz[a:b].any())


def _palavra_no_trecho(palavras, inicio, fim, tolerancia=0.15):
    return any(float(w['s']) <= fim + tolerancia and float(w['e']) >= inicio - tolerancia for w in palavras)


def triar_voz_sem_palavra(item, ctx):
    """Caso 5: se a gravação tem palavra no trecho, o transcritor do final só a engoliu."""
    gravacao = _fontes(ctx)
    if not gravacao:
        return INCERTO, 'sem transcrição da gravação para conferir o trecho'
    t, dur = float(item['t']), float(item.get('dur') or 0.0)
    off = ctx.get('offset', 0.0)
    inicio = output_to_source(ctx['timeline'], max(0.0, t - off))
    fim = output_to_source(ctx['timeline'], max(0.0, t + dur - off))
    if fim < inicio:
        inicio = fim
    if any(_palavra_no_trecho(fonte, inicio, fim) for fonte in gravacao):
        return DESCARTADO, 'a gravação tem palavra nesse ponto'
    tem_voz = _tem_voz(ctx.get('voz'), ctx.get('hop') or 0.01, t, dur)
    if tem_voz:
        return CONFIRMADO, 'há voz no final e nenhuma palavra na gravação'
    return INCERTO, 'sem voz confirmada no trecho do final'


def triar_numero(item, ctx):
    """Caso 6: o número da tela também foi falado na janela de comparação."""
    valor = item.get('valor_tela')
    if valor is None:
        return INCERTO, 'item sem valor de tela'
    t = float(item['t'])
    tf = float(item.get('t_fala') if item.get('t_fala') is not None else t)
    inicio, fim = min(t, tf) - 12.0, max(t, tf) + 12.0
    for v, tt, _ in ctx.get('falados') or ():
        if inicio <= float(tt) <= fim and fala.mesmo_numero(float(valor), float(v)):
            return DESCARTADO, 'o número da tela também foi falado na janela'
    return CONFIRMADO, 'número da tela sem o mesmo número falado na janela'


def triar_emenda(item, ctx):
    """Corte que o medidor de energia diz que pega palavra: confere na transcrição literal.

    A gravação mostra se o corte cai dentro de uma palavra; o final mostra se alguma palavra
    ficou cortada de verdade (o CrisperWhisper marca a palavra abandonada com `-`).
    """
    problemas = item.get('problemas') or []
    if not any(str(p).startswith('corta palavra') for p in problemas):
        return INCERTO, 'sem regra automática para este item'
    gravacao = _fontes(ctx)
    if not gravacao:
        return INCERTO, 'sem transcrição da gravação para conferir o corte'
    fonte = item.get('fonte') or []
    if len(fonte) < 2:
        return INCERTO, 'item sem os limites do corte na gravação'
    a, b = float(fonte[0]), float(fonte[1])
    cruzando = any(
        float(w['s']) < a < float(w['e']) or float(w['s']) < b < float(w['e'])
        for palavras in gravacao for w in palavras
    )
    if not cruzando:
        return DESCARTADO, 'o corte cai num silêncio da gravação, não numa palavra'
    t = float(item['t'])
    palavras_final = ctx.get('palavras_final') or []
    for w in palavras_final:
        if abs(float(w['s']) - t) > 0.5:
            continue
        # uma palavra que ATRAVESSA a emenda (não só encosta nela) saiu partida
        if w.get('corte') or (float(w['s']) < t - 0.08 and float(w['e']) > t + 0.08):
            return CONFIRMADO, 'a emenda corta a palavra no final'
    return DESCARTADO, 'as palavras saíram inteiras no final'


def _fontes(ctx):
    """Transcrições da gravação disponíveis (literal e referência), na ordem de preferência."""
    return [fonte for fonte in (ctx.get('gravacao'), ctx.get('referencia')) if fonte]


def _regra(item, categoria, ctx):
    if categoria == 'alarmes_visuais' and item.get('tipo') == 'pulo de rosto':
        return triar_pulo_rosto(item, ctx)
    if categoria == 'emendas':
        return triar_emenda(item, ctx)
    if categoria == 'tropecos' and item.get('tipo') == 'repetição':
        return triar_repeticao(item, ctx)
    if categoria == 'tropecos' and item.get('tipo') in ('muleta', 'palavra cortada', 'começo cortado'):
        return triar_tropeco_solto(item, ctx)
    if categoria == 'frases_repetidas':
        return triar_repeticao(item, ctx)
    if categoria in ('sons_sem_palavra', 'sons_sem_palavra_inteiro'):
        return triar_voz_sem_palavra(item, ctx)
    if categoria == 'numeros':
        return triar_numero(item, ctx)
    if categoria == 'gestos':
        # The vision step already triaged each signal (scene and minimum duration).
        return item.get('status') or INCERTO, item.get('motivo') or 'gesto com o criador em quadro'
    if categoria == 'fala_removida':
        # The list of long removals is the edit itself (approved cuts), kept for reference.
        return DESCARTADO, 'informativo: corte feito na edição'
    return INCERTO, 'sem regra automática para este item'


def marcar(d, ctx, log=None):
    """Preenche `status` e `motivo` em todos os itens; devolve o total por status."""
    sem_gravacao = not (ctx.get('gravacao') or ctx.get('referencia'))
    if sem_gravacao:
        if log:
            log('  triagem: sem verbatim/transcript da gravação; os alertas ficam todos para revisão')
    for chave, _ in CATEGORIAS:
        for item in d.get(chave) or []:
            if sem_gravacao:
                status, motivo = INCERTO, 'sem transcrição da gravação para conferir'
            else:
                try:
                    status, motivo = _regra(item, chave, ctx)
                except Exception as erro:  # uma regra quebrada nunca derruba a auditoria
                    status, motivo = INCERTO, f'não foi possível conferir ({erro})'
            item['status'] = status
            item['motivo'] = motivo
    return contagem(d)


def degradar(d, motivo='triagem não rodou'):
    """Marca tudo como incerto quando a triagem não pôde rodar."""
    for chave, _ in CATEGORIAS:
        for item in d.get(chave) or []:
            item['status'] = INCERTO
            item['motivo'] = motivo
    return contagem(d)


def contagem(d):
    total = {CONFIRMADO: 0, DESCARTADO: 0, INCERTO: 0}
    for chave, _ in CATEGORIAS:
        for item in d.get(chave) or []:
            total[item.get('status', INCERTO)] = total.get(item.get('status', INCERTO), 0) + 1
    return total


def _itens_da_categoria(d, chave):
    itens = d.get(chave) or []
    if chave == 'emendas':
        itens = [x for x in itens if x.get('problemas')]
    return itens


def resumo(d):
    """Uma linha por categoria: quantos a revisar (confirmado + incerto) e quantos descartados."""
    linhas = []
    for chave, rotulo in CATEGORIAS:
        if chave == 'sons_sem_palavra':  # não aparece no resumo do relatório
            continue
        itens = _itens_da_categoria(d, chave)
        descartados = sum(1 for x in itens if x.get('status') == DESCARTADO)
        linhas.append(dict(item=rotulo, a_revisar=len(itens) - descartados, descartados=descartados))
    return linhas


def itens_para_json(d, contexto=None):
    """O que a prévia futura lê: itens, status e motivo, sem as listas grandes de palavras."""
    dados = dict(contexto or {})
    dados['categorias'] = {
        chave: [{k: v for k, v in item.items()} for item in d.get(chave) or []]
        for chave, _ in CATEGORIAS
    }
    dados['resumo'] = resumo(d)
    dados['contagem'] = contagem(d)
    return dados


# ---- medição do rosto no próprio final -----------------------------------


def medir_rostos(video, tempos, fps):
    """Altura do rosto (fração do quadro) um quadro antes e um depois de cada emenda.

    Usa o mesmo YuNet de `frames.py`. Devolve {tempo arredondado: (antes, depois)} para
    os tempos em que o rosto foi encontrado nos dois lados.
    """
    from video_editor.auditoria import frames as fr

    try:
        import cv2
    except ImportError:
        return {}
    if not fr.MODELO_ROSTO.exists():
        return {}
    det = cv2.FaceDetectorYN_create(str(fr.MODELO_ROSTO), '', (480, 270), 0.6)

    def altura(img):
        _, achados = det.detect(img)
        if achados is None or not len(achados):
            return None
        return float(achados[0][3]) / 270.0

    medidas = {}
    for t in tempos or ():
        quadros = fr._quadros(video, float(t), fps, n=12)
        if len(quadros) < 12:
            continue
        antes, depois = altura(quadros[5]), altura(quadros[6])
        if antes and depois:
            medidas[round(float(t), 2)] = (antes, depois)
    return medidas


def plano_do_export(timeline, offset, escalas):
    """Escala antes/depois em cada emenda, a partir do plano de enquadramento do export."""
    plano = {}
    for i, keep in enumerate(timeline.get('keeps', [])[1:], 1):
        if i >= len(escalas):
            break
        plano[round(float(keep['output_start']) + float(offset), 2)] = (escalas[i - 1], escalas[i])
    return plano


def ler_verbatim(caminho):
    """Palavras da gravação em `editorial/verbatim.json`, ou [] quando não existe/ilegível."""
    try:
        with open(caminho, encoding='utf-8') as arquivo:
            dado = json.load(arquivo)
    except (OSError, ValueError):
        return []
    palavras = dado.get('palavras') if isinstance(dado, dict) else None
    return palavras if isinstance(palavras, list) else []
