"""Cards de dado (Dark Internet Essay) extraídos das frases faladas com número forte."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw

from video_editor.finishing import cards as finishing_cards
from video_editor.timeline import project_interval

W, H = 1920, 1080
MIN_DURACAO = 2.5
MAX_DURACAO = 4.0
MAX_PALAVRAS_ROTULO = 6

_PCT_RE = re.compile(r'(?<![.,\d])\b(\d+(?:[.,]\d+)?)\s*(%|por\s+cento\b)', re.IGNORECASE)
_MOEDA_PRE_RE = re.compile(
    r'(R\$|US\$|\$|€|£)\s*(\d+(?:[.,]\d+)*)(?:\s+(mil|milh(?:ão|ões)|bilh(?:ão|ões)|trilh(?:ão|ões)))?\b',
    re.IGNORECASE,
)
_MOEDA_POS_RE = re.compile(
    r'(?<![.,\d])\b((?:um\s+)?mil|\d+(?:[.,]\d+)*(?:\s+(?:mil|milh(?:ão|ões)|bilh(?:ão|ões)|trilh(?:ão|ões)))?)'
    r'(?:\s+de)?\s+(reais|real|d[óo]lares?|euros?|libras?)\b',
    re.IGNORECASE,
)
_ESCALA_RE = re.compile(
    r'(?<![.,\d])\b(\d+(?:[.,]\d+)*)\s+(mil|milh(?:ão|ões)|bilh(?:ão|ões)|trilh(?:ão|ões))\b'
    r'(?:\s*,\s*|\s+)'
    r'(?:(?:de|dos|das|do|da|por)\s+)?'
    r'([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ-]{2,})\b',
    re.IGNORECASE,
)

_FILLERS = {
    'e', 'é', 'eh', 'ah', 'hã', 'hum', 'né', 'mas', 'entao', 'então', 'ai', 'aí',
    'tipo', 'assim', 'bom', 'olha', 'enfim', 'inclusive', 'alias', 'aliás',
    'sabe', 'mano', 'tá', 'ta', 'beleza', 'certo', 'irmão', 'irmao', 'cara', 'velho', 'mermão',
}

# A money amount said on its own is often a joke or a hypothetical ("todo mundo vivendo com 600
# reais"); it only goes in alone when the sentence says where it comes from.
_FONTE_DINHEIRO_RE = re.compile(
    r'\b(prop[oô]s|proposta|lei|governo|governador|prefeitura|pesquisa|segundo|dados|relat[oó]rio|'
    r'estudo|or[cç]amento|imposto|sal[aá]rio|pib|custou|custa|pagou|paga|aprovou|anunciou|fundo)\b',
    re.IGNORECASE)
# Comparatives and intensifiers say nothing about WHAT the number counts.
_VAGAS = {'mais', 'menos', 'muito', 'muita', 'muitos', 'muitas', 'pouco', 'bem', 'tao', 'tão'}
_INICIO_FRACO = {'de', 'da', 'do', 'das', 'dos', 'e', 'ou', 'que', 'em', 'na', 'no', 'nas', 'nos'}
_FIM_FRACO = {
    'de', 'da', 'do', 'das', 'dos', 'em', 'na', 'no', 'nas', 'nos', 'com',
    'por', 'para', 'pra', 'a', 'o', 'as', 'os', 'e', 'ou', 'que', 'um', 'uma',
}
_NAO_UNIDADE = {
    'e', 'ou', 'mas', 'que', 'com', 'sem', 'para', 'pra', 'em', 'na', 'no',
    'não', 'nao', 'sim', 'já', 'ja', 'foi', 'são', 'sao', 'era', 'tem', 'têm',
    'vão', 'vao', 'vai', 'poucos', 'poucas', 'mais', 'menos', 'né', 'ne',
    'aqui', 'ali', 'lá', 'la', 'então', 'entao', 'quando', 'onde', 'como',
}


def _norm(text):
    value = unicodedata.normalize('NFKD', str(text or '').casefold())
    value = ''.join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r'\s+', ' ', value).strip()


def _limpar_palavra(token):
    return str(token or '').strip('.,;:!?()[]"\'«»')


def _palavras_uteis(trecho):
    palavras = []
    for raw in str(trecho or '').split():
        limpa = _limpar_palavra(raw)
        if limpa and any(ch.isalnum() for ch in limpa):
            palavras.append(limpa)
    return palavras


def _montar_rotulo(antes, depois):
    depois_limpo = list(depois)
    while depois_limpo and _norm(depois_limpo[0]) in _FILLERS:
        depois_limpo.pop(0)
    if len(depois_limpo) >= 3 and _norm(depois_limpo[0]) in _INICIO_FRACO:
        depois_limpo.pop(0)

    if len(depois_limpo) >= 2:
        escolhidas = depois_limpo[:MAX_PALAVRAS_ROTULO]
    else:
        antes_limpo = list(antes)
        while antes_limpo and _norm(antes_limpo[0]) in _FILLERS:
            antes_limpo.pop(0)
        # Se `antes` termina em preposição/modificador do número ("mais de [71 mil] moradores"),
        # não gruda essa preposição diretamente na palavra seguinte.
        if depois_limpo and antes_limpo and _norm(antes_limpo[-1]) in _FIM_FRACO:
            while antes_limpo and _norm(antes_limpo[-1]) in _FIM_FRACO:
                antes_limpo.pop()
            if antes_limpo and _norm(antes_limpo[-1]) in {'mais', 'menos', 'cerca', 'quase', 'ate', 'até', 'uns', 'umas'}:
                antes_limpo.pop()
        combinadas = antes_limpo + depois_limpo
        escolhidas = combinadas[-MAX_PALAVRAS_ROTULO:] if len(combinadas) > MAX_PALAVRAS_ROTULO else combinadas
        while len(escolhidas) >= 3 and _norm(escolhidas[0]) in _INICIO_FRACO:
            escolhidas.pop(0)

    while len(escolhidas) >= 2 and (_norm(escolhidas[-1]) in _FIM_FRACO or _norm(escolhidas[-1]) in _FILLERS):
        escolhidas.pop()

    if not escolhidas:
        return ''
    conteudo = [
        p for p in escolhidas
        if len(_norm(p)) >= 3 and _norm(p) not in _FILLERS and _norm(p) not in _FIM_FRACO
    ]
    if not conteudo:
        return ''
    return ' '.join(escolhidas[:MAX_PALAVRAS_ROTULO])


_NUM_TOKEN_RE = re.compile(r'\d')
_FIM_ORACAO_RE = re.compile(r'[.;!?]|,\s')


def _numeros_fortes(frase):
    texto = str(frase or '')
    achados = [m.span() for rx in (_PCT_RE, _MOEDA_PRE_RE, _MOEDA_POS_RE) for m in rx.finditer(texto)]
    achados += [m.span() for m in _ESCALA_RE.finditer(texto) if _norm(m.group(3)) not in _NAO_UNIDADE]
    distintos = []
    for ini, fim in sorted(achados):
        if not distintos or ini >= distintos[-1][1]:
            distintos.append((ini, fim))
    return distintos


# "82% já namoraram online, né?" states a fact; only a real question is not data.
_TAG_FINAL_RE = re.compile(r'[,\s]*\b(n[eé]|certo|sabe|tá|ta|viu|beleza)\s*\?\s*$', re.IGNORECASE)
# "mais de 8 mil jovens" sometimes leaves a dangling "mais" in the stitched label.
_SOBRA_COMPARACAO = {'mais', 'menos', 'cerca', 'quase'}


def _e_pergunta(frase):
    texto = _TAG_FINAL_RE.sub('.', str(frase or '').rstrip())
    return texto.endswith('?')


def rotulo_confiavel(achado, frase):
    """(True, '') when the card can go in on its own; (False, motivo) sends it to review.

    A data card states a fact on screen, so a doubtful label must never go in alone: another
    number in the label or in the sentence (which number is which?), a label cut in the middle
    of the clause, or too few content words to say what the number is.
    """
    rotulo = str(achado.get('rotulo') or '')
    if _e_pergunta(frase):
        return False, 'a frase é uma pergunta, não um dado'
    if any(_norm(p) in _SOBRA_COMPARACAO for p in rotulo.split()):
        return False, "o rótulo ficou com sobra de 'mais de'/'cerca de'"
    if achado.get('tipo') == 'dinheiro' and not _FONTE_DINHEIRO_RE.search(str(frase or '')):
        return False, 'valor em dinheiro sem dizer de onde vem (pode ser piada ou hipótese)'
    if _NUM_TOKEN_RE.search(rotulo):
        return False, 'o rótulo tem outro número'
    if len(_numeros_fortes(frase)) > 1:
        return False, 'a frase tem mais de um número'
    conteudo = [p for p in rotulo.split() if len(_norm(p)) >= 3 and _norm(p) not in _FILLERS
                and _norm(p) not in _FIM_FRACO and _norm(p) not in _VAGAS]
    if len(conteudo) < 2:
        return False, 'rótulo curto demais para explicar o número'
    texto = str(frase or '')
    ultima = rotulo.split()[-1]
    pos = texto.rfind(ultima)
    if pos >= 0:
        resto = texto[pos + len(ultima):]
        corte = _FIM_ORACAO_RE.search(resto)
        sobra = resto[:corte.start()] if corte else resto
        if len(_palavras_uteis(sobra)) > 1:
            return False, 'o rótulo corta a frase no meio'
    return True, ''


def extrair_numero_e_rotulo(frase):
    """Acha número forte na frase e extrai número + rótulo (<= 6 palavras só da frase)."""
    texto = str(frase or '').strip()
    if not texto:
        return None

    candidato = None
    m = _PCT_RE.search(texto)
    if m:
        numero = f'{m.group(1)}%'
        candidato = (m.start(), m.end(), numero, 'porcentagem')
    else:
        m = _MOEDA_PRE_RE.search(texto)
        if m:
            escala = f' {m.group(3)}' if m.group(3) else ''
            numero = f'{m.group(1)} {m.group(2)}{escala}'.strip()
            candidato = (m.start(), m.end(), numero, 'dinheiro')
        else:
            m = _MOEDA_POS_RE.search(texto)
            if m:
                numero = f'{m.group(1)} {m.group(2)}'.strip()
                candidato = (m.start(), m.end(), numero, 'dinheiro')
            else:
                for m_esc in _ESCALA_RE.finditer(texto):
                    unidade = m_esc.group(3)
                    if _norm(unidade) in _NAO_UNIDADE:
                        continue
                    # O rótulo mantém a unidade logo após o número ("14 mil pessoas").
                    fim_num = m_esc.end(2)
                    numero = f'{m_esc.group(1)} {m_esc.group(2)}'
                    candidato = (m_esc.start(), fim_num, numero, 'escala')
                    break

    if candidato is None:
        return None

    ini, fim, numero, tipo = candidato
    antes = _palavras_uteis(texto[:ini])
    depois = _palavras_uteis(texto[fim:])
    rotulo = _montar_rotulo(antes, depois)
    if not rotulo:
        return None
    return dict(numero=numero, rotulo=rotulo, tipo=tipo)


def _normalizar_numero(texto):
    raw = _norm(texto)
    if not raw:
        return None, ''
    if '%' in raw or 'por cento' in raw:
        unidade = '%'
    elif 'r$' in raw or 'reais' in raw or 'real' in raw:
        unidade = 'brl'
    elif 'us$' in raw or 'dolar' in raw or 'dolares' in raw:
        unidade = 'usd'
    elif 'euro' in raw:
        unidade = 'eur'
    elif 'trilha' in raw or 'trilho' in raw:
        unidade = 'trilhoes'
    elif 'bilha' in raw or 'bilho' in raw:
        unidade = 'bilhoes'
    elif 'milha' in raw or 'milho' in raw:
        unidade = 'milhoes'
    elif re.search(r'\bmil\b', raw):
        unidade = 'mil'
    else:
        unidade = ''

    num_match = re.search(r'\d+(?:[.,]\d+)*', raw)
    if num_match:
        val = num_match.group(0)
        if ',' in val:
            val = val.replace('.', '').replace(',', '.')
        elif re.fullmatch(r'\d{1,3}(?:\.\d{3})+', val):
            val = val.replace('.', '')
        if '.' in val:
            val = val.rstrip('0').rstrip('.')
    elif unidade == 'mil':
        val = '1'
    else:
        return None, unidade
    return val, unidade


def carregar_fontes(caminho):
    """Lê JSON de fontes do roteiro (`[{"numero", "texto", "fonte"}]`)."""
    if not caminho:
        return []
    path = Path(caminho)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get('fontes') or data.get('items') or []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict) and item.get('numero')]


def casar_fonte(numero, frase, fontes):
    """Casa o número do card com a lista `fontes_roteiro`; sem casamento devolve ''."""
    if not fontes:
        return ''
    alvo_val, alvo_uni = _normalizar_numero(numero)
    if alvo_val is None:
        return ''

    candidatos = []
    for item in fontes:
        val, uni = _normalizar_numero(item.get('numero'))
        if val != alvo_val:
            continue
        if alvo_uni and uni and alvo_uni != uni:
            continue
        candidatos.append(item)
    if not candidatos:
        return ''
    if len(candidatos) == 1:
        return str(candidatos[0].get('fonte') or '').strip()

    frase_tokens = set(_norm(frase).split())
    melhor = max(
        candidatos,
        key=lambda item: len(frase_tokens & set(_norm(item.get('texto', '')).split())),
    )
    return str(melhor.get('fonte') or '').strip()


def _quebrar_linhas(draw, texto, fonte, max_largura):
    palavras = str(texto or '').split()
    if not palavras:
        return []
    linhas, atual = [], palavras[0]
    for palavra in palavras[1:]:
        teste = f'{atual} {palavra}'
        if draw.textlength(teste, font=fonte) <= max_largura:
            atual = teste
        else:
            linhas.append(atual)
            atual = palavra
    linhas.append(atual)
    return linhas


def renderizar_cartao(numero, rotulo, fonte='', destino=None, tamanho=(W, H)):
    """Gera PNG 1920x1080 fundo preto estilo Dark Internet Essay."""
    largura, altura = tamanho
    imagem = Image.new('RGB', (largura, altura), (0, 0, 0))
    draw = ImageDraw.Draw(imagem)

    fonte_num = finishing_cards._fit(draw, str(numero), True, 220, int(largura * 0.82), minimum=60)
    fonte_rot = finishing_cards._fit(draw, str(rotulo), False, 58, int(largura * 0.78), minimum=36)
    linhas_rot = _quebrar_linhas(draw, rotulo, fonte_rot, int(largura * 0.78))[:2]

    texto_fonte = str(fonte or '').strip()
    if texto_fonte and not texto_fonte.casefold().startswith('fonte'):
        texto_fonte = f'Fonte: {texto_fonte}'
    fonte_rodape = (
        finishing_cards._fit(draw, texto_fonte, False, 34, int(largura * 0.78), minimum=22)
        if texto_fonte else None
    )

    h_num = fonte_num.size
    h_sep = 42
    h_rot = len(linhas_rot) * round(fonte_rot.size * 1.25)
    h_fonte = (44 + fonte_rodape.size) if fonte_rodape is not None else 0
    total_h = h_num + h_sep + h_rot + h_fonte
    y = (altura - total_h) // 2

    draw.text((largura / 2, y + h_num / 2), str(numero), font=fonte_num,
              fill=(248, 248, 250), anchor='mm')
    y += h_num + 20

    linha_w = min(140, int(largura * 0.12))
    draw.rectangle(
        ((largura - linha_w) / 2, y, (largura + linha_w) / 2, y + 3),
        fill=(95, 102, 118),
    )
    y += 22

    passo_rot = round(fonte_rot.size * 1.25)
    for linha in linhas_rot:
        draw.text((largura / 2, y + fonte_rot.size / 2), linha, font=fonte_rot,
                  fill=(216, 220, 228), anchor='mm')
        y += passo_rot

    if fonte_rodape is not None:
        y += 32
        draw.text((largura / 2, y + fonte_rodape.size / 2), texto_fonte, font=fonte_rodape,
                  fill=(136, 142, 154), anchor='mm')

    if destino is not None:
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        imagem.save(destino)
        return destino
    return imagem


def _palavras_segmento_na_timeline(segment, timeline):
    words = segment.get('words') or []
    if timeline is None:
        texto = str(segment.get('text') or '').strip()
        return texto, float(segment.get('start', 0.0)), float(segment.get('end', 0.0))

    if not words:
        pieces = list(project_interval(timeline, float(segment['start']), float(segment['end'])))
        if not pieces:
            return '', None, None
        return str(segment.get('text') or '').strip(), pieces[0][0], pieces[-1][1]

    mantidas = []
    for word in words:
        w_ini, w_fim = float(word['start']), float(word['end'])
        pieces = list(project_interval(timeline, w_ini, w_fim))
        if len(pieces) != 1:
            continue
        left, right = pieces[0]
        if abs((right - left) - (w_fim - w_ini)) > 0.03:
            continue
        txt = str(word.get('text') or word.get('word') or '').strip()
        if txt:
            mantidas.append((txt, left, right))

    if not mantidas:
        return '', None, None
    if len(mantidas) == len(words) and segment.get('text'):
        texto = str(segment['text']).strip()
    else:
        partes = []
        for txt, _, _ in mantidas:
            if not partes:
                partes.append(txt)
            elif re.match(r'^[.,;:!?%]', txt) or (
                txt.startswith('$') and partes[-1] in ('R', 'US')
            ):
                partes[-1] = partes[-1] + txt
            else:
                partes.append(txt)
        texto = ' '.join(partes)
    return texto, mantidas[0][1], mantidas[-1][2]


def extrair_cartoes(
    transcript,
    timeline=None,
    fontes=None,
    out_dir=None,
    webcam_rect=None,
    min_duracao=MIN_DURACAO,
    max_duracao=MAX_DURACAO,
    min_start=0.0,
):
    """Extrai cards de dado da transcrição (respeitando cortes da timeline) e gera PNGs se `out_dir` for dado."""
    duration = float(timeline['duration']) if timeline and timeline.get('duration') is not None else None
    itens = []
    vistos_recentes = {}

    for idx, segment in enumerate(transcript.get('segments') or []):
        texto, start, seg_end = _palavras_segmento_na_timeline(segment, timeline)
        if not texto or start is None or start < float(min_start):
            continue
        achado = extrair_numero_e_rotulo(texto)
        if achado is None:
            continue

        chave_num = _normalizar_numero(achado['numero'])
        ultimo_t = vistos_recentes.get(chave_num)
        if ultimo_t is not None and start - ultimo_t < 35.0:
            continue
        vistos_recentes[chave_num] = start

        dur = min(float(max_duracao), max(float(min_duracao), max(0.0, seg_end - start)))
        end = start + dur
        if duration is not None:
            if start >= duration - 0.5:
                continue
            end = min(end, duration)
        if end - start < 1.0:
            continue

        fonte = casar_fonte(achado['numero'], texto, fontes)
        confiavel, motivo_revisao = rotulo_confiavel(achado, texto)
        if fonte:
            confiavel, motivo_revisao = True, ''
        arquivo = ''
        if out_dir is not None:
            slug = re.sub(r'[^a-z0-9]+', '-', _norm(achado['numero'])).strip('-') or 'dado'
            caminho_png = Path(out_dir) / f'cartao-{len(itens) + 1:02d}-{slug}.png'
            renderizar_cartao(achado['numero'], achado['rotulo'], fonte=fonte, destino=caminho_png)
            arquivo = str(caminho_png)

        digest = hashlib.sha1(f"cartao_dado|{achado['numero']}|{round(start, 2):.2f}".encode()).hexdigest()[:20]
        credito = f'Fonte: {fonte}' if fonte else ''
        itens.append(dict(
            id=digest,
            kind='overlay',
            start=round(start, 3),
            end=round(end, 3),
            payload=dict(image=arquivo, mode='contain', webcam_rect=webcam_rect),
            reason=f"Card de dado: {achado['numero']} — {achado['rotulo']}",
            evidence=dict(
                numero=achado['numero'],
                rotulo=achado['rotulo'],
                fonte=fonte,
                frase=texto,
                tipo=achado['tipo'],
            ),
            priority=85,
            status='pending',
            needs_text=False,
            kind_asset='cartao_dado',
            categoria='cartao_dado',
            cartao_dado=True,
            term=achado['numero'],
            frase=texto,
            nota=1.0 if confiavel else 0.5,
            score=1.0 if confiavel else 0.5,
            needs_confirmation=not confiavel,
            motivo_revisao=motivo_revisao,
            license='',
            credit=credito,
            auto=False,
        ))
    return itens
