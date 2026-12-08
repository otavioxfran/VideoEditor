"""Avaliação de relevância para menções e imagens da biblioteca automática."""
import importlib.util
import os
import re
import unicodedata
from pathlib import Path

from PIL import Image

from video_editor.finishing import library, suggest

LIMIAR_AUTO = 0.7
LIMIAR_REVISAR = 0.4
CAPIVARA_MODEL = 'hf-hub:hiaac-nlp/CAPIVARA'

CATEGORIAS_FORTES = {'marca', 'empresa', 'logo', 'lugar', 'produto', 'organizacao'}
_MARCA_TOKENS = {
    'logo', 'brand', 'icon', 'logotipo', 'marca', 'trademark', 'wordmark', 'emblem',
    'company', 'empresa', 'corp', 'inc', 'ltda', 'labs', 'tech', 'systems', 'cloud',
}
_ORG_TOKENS = {
    'tribunal', 'supremo', 'federal', 'ministerio', 'governo', 'instituto', 'fundacao',
    'universidade', 'agencia', 'banco', 'bolsa', 'senado', 'congresso', 'parlamento',
    'organization', 'organisation', 'agency', 'ministry', 'university', 'institute',
    'foundation', 'bank', 'association', 'associacao', 'secretaria', 'conselho',
}
_LUGAR_TOKENS = {
    'city', 'country', 'state', 'capital', 'island', 'street', 'avenue', 'building',
    'landmark', 'map', 'flag', 'skyline', 'cidade', 'pais', 'estado', 'rua', 'avenida',
    'mapa', 'bandeira', 'praca', 'predio', 'regiao', 'territorio', 'municipio',
}
_PRODUTO_TOKENS = {
    'product', 'device', 'app', 'software', 'chip', 'gpu', 'cpu', 'platform',
    'produto', 'aplicativo', 'plataforma', 'ferramenta', 'sistema', 'modelo',
}
_PESSOA_TOKENS = {
    'person', 'portrait', 'headshot', 'man', 'woman', 'actor', 'actress', 'politician',
    'president', 'ceo', 'founder', 'author', 'biography', 'born', 'retrato', 'pessoa',
    'presidente', 'empresario', 'empresaria', 'autor', 'autora', 'politico', 'politica',
    'senador', 'senadora', 'deputado', 'deputada', 'ministro', 'ministra', 'diretor',
}
_VERBO_ADJETIVO_SUFIXOS = (
    'ando', 'endo', 'indo', 'mente', 'avel', 'ivel', 'oso', 'osa', 'osos', 'osas',
    'ario', 'aria', 'acao', 'acoes', 'imento', 'imentos',
)

_CLIP_CACHE = {'checked': False, 'bundle': None}


def _norm(text):
    return suggest._normalize(text)


def _norm_tokens(text):
    return tuple(_norm(text).split())


def _norm_compact(text):
    return ''.join(_norm_tokens(text))


def _strip_punct(word):
    return str(word or '').strip('.,;:!?()[]"\'«»')


def _has_upper_initial(word):
    clean = _strip_punct(word)
    return bool(clean) and clean[:1].isupper() and any(ch.isalpha() for ch in clean)


def _is_all_caps(word):
    clean = _strip_punct(word)
    letters = [ch for ch in clean if ch.isalpha()]
    return len(letters) >= 2 and all(ch.isupper() for ch in letters)


def carregar_verbatim(jobs, job_id):
    """Lê `editorial/verbatim.json` do job sem falhar caso não exista."""
    try:
        path = jobs.path(job_id, 'editorial/verbatim.json')
    except Exception:
        return None
    if not path.is_file():
        return None
    try:
        return jobs.read(job_id, 'editorial/verbatim.json')
    except (OSError, ValueError):
        return None


def _verbatim_words(verbatim):
    if not verbatim:
        return []
    if isinstance(verbatim, list):
        return [item for item in verbatim if isinstance(item, dict) and item.get('w')]
    if isinstance(verbatim, dict):
        if isinstance(verbatim.get('palavras'), list):
            return [
                item for item in verbatim['palavras']
                if isinstance(item, dict) and item.get('w') and not item.get('evento')
            ]
        texto = verbatim.get('texto')
        if isinstance(texto, str) and texto.strip():
            return [dict(w=tok) for tok in texto.split()]
    return []


def _verbatim_capitalizacao(tokens, verbatim, inicio=None, fim=None):
    """Procura os tokens no verbatim; devolve (achou, capitalizado, inicio_frase)."""
    palavras = _verbatim_words(verbatim)
    if not palavras or not tokens:
        return False, False, False

    norm_palavras = [(_norm(p.get('w', '')), p) for p in palavras]
    n = len(tokens)
    candidatos = []
    for idx in range(len(norm_palavras) - n + 1):
        janela = norm_palavras[idx:idx + n]
        if tuple(item[0] for item in janela) != tokens:
            if n == 1 and idx + 1 < len(norm_palavras):
                continue
            if ''.join(item[0] for item in janela) != ''.join(tokens):
                continue
        s = janela[0][1].get('s')
        if inicio is not None and fim is not None and s is not None:
            if not (float(inicio) - 2.0 <= float(s) <= float(fim) + 2.0):
                continue
        prev_w = str(palavras[idx - 1].get('w', '')) if idx > 0 else ''
        at_sentence_start = (idx == 0) or bool(re.search(r'[.!?]["\'»)\]]*$', prev_w))
        non_conn = [
            item[1].get('w', '')
            for item in janela
            if item[0] not in library.CONNECTORS
        ]
        if not non_conn:
            continue
        all_cap = all(_has_upper_initial(w) or _is_all_caps(w) for w in non_conn)
        any_cap = any(_has_upper_initial(w) or _is_all_caps(w) for w in non_conn)
        candidatos.append((all_cap and any_cap, at_sentence_start))

    if not candidatos and inicio is not None:
        return _verbatim_capitalizacao(tokens, verbatim, inicio=None, fim=None)
    if not candidatos:
        return False, False, False

    mid_caps = [cap for cap, start in candidatos if cap and not start]
    if mid_caps:
        return True, True, False
    any_caps = [cap for cap, _ in candidatos if cap]
    if any_caps:
        return True, True, True
    return True, False, False


def _frase_capitalizacao(mencao, frase):
    raw_words = [_strip_punct(w) for w in str(mencao or '').split() if _strip_punct(w)]
    non_conn = [w for w in raw_words if _norm(w) not in library.CONNECTORS]
    mencao_cap = bool(non_conn) and all(_has_upper_initial(w) or _is_all_caps(w) for w in non_conn)
    multi_cap = len([w for w in non_conn if _has_upper_initial(w)]) >= 2

    if not frase:
        return mencao_cap, multi_cap

    tokens = _norm_tokens(mencao)
    f_words = [_strip_punct(w) for w in str(frase).split() if _strip_punct(w)]
    n = len(tokens)
    for idx in range(len(f_words) - n + 1):
        seg = f_words[idx:idx + n]
        if tuple(_norm(w) for w in seg) == tokens:
            seg_non_conn = [w for w in seg if _norm(w) not in library.CONNECTORS]
            seg_cap = bool(seg_non_conn) and all(
                _has_upper_initial(w) or _is_all_caps(w) for w in seg_non_conn
            )
            seg_multi = len([w for w in seg_non_conn if _has_upper_initial(w)]) >= 2
            if idx > 0 or seg_multi or any(_is_all_caps(w) for w in seg_non_conn):
                if seg_cap:
                    return True, seg_multi
            if idx == 0 and mencao_cap:
                return True, seg_multi
            return False, False
    return mencao_cap, multi_cap


def eh_generico(mencao, frase='', verbatim=None, inicio=None, fim=None):
    """Verdadeiro para palavra comum do dicionário, pronome, verbo ou adjetivo genérico."""
    tokens = _norm_tokens(mencao)
    if not tokens:
        return True
    sig = [tok for tok in tokens if tok not in library.CONNECTORS]
    if not sig:
        return True
    if all(tok in library.COMMON or tok in library.PRONOUNS for tok in sig):
        return True
    if len(sig) == 1:
        tok = sig[0]
        if len(tok) < 2 or tok.isdigit():
            return True
        achou, cap, _ = _verbatim_capitalizacao(tokens, verbatim, inicio, fim)
        if achou and not cap and tok not in library.NON_PERSON:
            return True
        if not achou and tok.endswith(_VERBO_ADJETIVO_SUFIXOS) and tok not in library.NON_PERSON:
            m_cap, _ = _frase_capitalizacao(mencao, frase)
            if not m_cap:
                return True
    return False


def eh_nome_proprio(mencao, frase='', verbatim=None, inicio=None, fim=None):
    """Devolve `(eh_proprio, sinal_0_a_0_30, detalhe)`."""
    if eh_generico(mencao, frase=frase, verbatim=verbatim, inicio=inicio, fim=fim):
        return False, 0.0, 'termo genérico'

    tokens = _norm_tokens(mencao)
    sig = [tok for tok in tokens if tok not in library.CONNECTORS]
    achou_v, cap_v, inicio_v = _verbatim_capitalizacao(tokens, verbatim, inicio, fim)
    cap_f, multi_f = _frase_capitalizacao(mencao, frase)

    if len(sig) >= 2 and (cap_v or cap_f or multi_f):
        return True, 0.30, 'nome próprio composto capitalizado'
    if achou_v and cap_v:
        return True, (0.28 if not inicio_v else 0.24), 'maiúscula confirmada no verbatim'
    if cap_f:
        return True, 0.25, 'maiúscula na frase'
    if any(tok in library.NON_PERSON for tok in sig):
        return True, 0.22, 'nome conhecido fora do vocabulário comum'
    return False, 0.0, 'sem capitalização de nome próprio'


def classificar_categoria(
    mencao,
    titulo='',
    descricao='',
    kind=None,
    mode=None,
    needs_confirmation=False,
    frase='',
    verbatim=None,
):
    """Classifica o item em marca/empresa/logo, lugar, produto, organizacao, pessoa, meme ou generico."""
    if eh_generico(mencao, frase=frase, verbatim=verbatim):
        return 'generico'
    kind_norm = _norm(kind)
    mode_norm = str(mode or '').strip().lower()
    if needs_confirmation or kind_norm == 'pessoa' or mode_norm == 'cutout':
        return 'pessoa'
    if kind_norm == 'meme':
        return 'meme'

    m_tokens = set(_norm_tokens(mencao))
    t_tokens = set(_norm_tokens(titulo)) | set(_norm_tokens(descricao))
    all_tokens = m_tokens | t_tokens

    if t_tokens & _PESSOA_TOKENS:
        return 'pessoa'
    if kind_norm in ('marca', 'empresa', 'lugar', 'produto', 'organizacao'):
        return kind_norm
    if mode_norm in ('badge', 'badge_big') or (all_tokens & _MARCA_TOKENS):
        return 'marca' if kind_norm != 'logo' else 'logo'
    if all_tokens & _ORG_TOKENS:
        return 'organizacao'
    if all_tokens & _LUGAR_TOKENS:
        return 'lugar'
    if all_tokens & _PRODUTO_TOKENS:
        return 'produto'
    if kind_norm == 'logo' and mode_norm != 'cover':
        return 'logo'

    sig = [tok for tok in _norm_tokens(mencao) if tok not in library.CONNECTORS]
    if len(sig) >= 2 and not any(tok in library.NON_PERSON for tok in sig):
        return 'pessoa'
    if any(tok in library.NON_PERSON for tok in sig):
        return 'marca'
    return 'outro'


def casamento_titulo_descricao(mencao, titulo='', descricao=''):
    """Devolve `(sinal_0_a_0_35, motivo)` comparando a menção inteira com título/descrição do Commons."""
    m_tokens = _norm_tokens(mencao)
    if not m_tokens:
        return 0.0, 'menção vazia'
    norm_m = ' '.join(m_tokens)
    compact_m = ''.join(m_tokens)

    norm_t = _norm(titulo)
    norm_d = _norm(descricao)
    compact_t = _norm_compact(titulo)
    compact_d = _norm_compact(descricao)

    def _contem_frase(alvo_norm, alvo_compact):
        if not alvo_norm:
            return False
        if re.search(r'(?:^|\s)' + re.escape(norm_m) + r'(?:\s|$)', alvo_norm):
            return True
        if len(compact_m) >= 4 and compact_m in alvo_compact:
            return True
        return False

    if _contem_frase(norm_t, compact_t):
        return 0.35, 'título do arquivo contém o nome inteiro'
    if _contem_frase(norm_d, compact_d):
        return 0.28, 'descrição do arquivo contém o nome inteiro'

    t_set = set(norm_t.split())
    d_set = set(norm_d.split())
    m_sig = [tok for tok in m_tokens if tok not in library.CONNECTORS]
    if m_sig and all(tok in t_set for tok in m_sig):
        return 0.16, 'título contém as palavras fora de ordem'
    if m_sig and all(tok in (t_set | d_set) for tok in m_sig):
        return 0.12, 'título/descrição contêm as palavras dispersas'
    if len(m_sig) >= 2 and any(tok in (t_set | d_set) for tok in m_sig):
        return 0.0, 'título/descrição trazem só um pedaço do nome'
    return 0.0, 'título e descrição não mencionam o termo'


def _modelo_clip_no_cache():
    repo_dir = 'models--hiaac-nlp--CAPIVARA'
    candidatos = []
    for var in ('HF_HUB_CACHE', 'HUGGINGFACE_HUB_CACHE'):
        val = os.environ.get(var)
        if val:
            candidatos.append(Path(val))
    hf_home = os.environ.get('HF_HOME')
    if hf_home:
        candidatos.append(Path(hf_home) / 'hub')
    candidatos.append(Path.home() / '.cache' / 'huggingface' / 'hub')
    return any((base / repo_dir).is_dir() for base in candidatos)


def _carregar_clip_local():
    if _CLIP_CACHE['checked']:
        return _CLIP_CACHE['bundle']
    _CLIP_CACHE['checked'] = True
    if importlib.util.find_spec('open_clip') is None:
        return None
    if not _modelo_clip_no_cache():
        return None
    try:
        import open_clip

        os.environ.setdefault('HF_HUB_OFFLINE', '1')
        model, _, preprocess = open_clip.create_model_and_transforms(CAPIVARA_MODEL)
        tokenizer = open_clip.get_tokenizer(CAPIVARA_MODEL)
        model.eval()
        _CLIP_CACHE['bundle'] = (model, preprocess, tokenizer)
    except Exception:
        _CLIP_CACHE['bundle'] = None
    return _CLIP_CACHE['bundle']


def similaridade_clip(frase, imagem, modelo_clip=None):
    """Similaridade opcional texto × imagem via CAPIVARA (ou modelo falso injetado)."""
    if not frase or not imagem:
        return None
    if modelo_clip is None:
        modelo_clip = _carregar_clip_local()
    if modelo_clip is None:
        return None

    try:
        if callable(modelo_clip):
            valor = float(modelo_clip(frase, imagem))
        elif hasattr(modelo_clip, 'similaridade'):
            valor = float(modelo_clip.similaridade(frase, imagem))
        elif hasattr(modelo_clip, 'score'):
            valor = float(modelo_clip.score(frase, imagem))
        elif isinstance(modelo_clip, tuple) and len(modelo_clip) == 3:
            import torch

            model, preprocess, tokenizer = modelo_clip
            img_path = Path(str(imagem))
            if not img_path.is_file():
                return None
            img_tensor = preprocess(Image.open(img_path).convert('RGB')).unsqueeze(0)
            txt_tokens = tokenizer([str(frase)])
            with torch.no_grad():
                img_feat = model.encode_image(img_tensor)
                txt_feat = model.encode_text(txt_tokens)
                img_feat = img_feat / img_feat.norm(dim=-1, keepdim=True)
                txt_feat = txt_feat / txt_feat.norm(dim=-1, keepdim=True)
                cos = float((img_feat @ txt_feat.T).squeeze().item())
            # Cosseno de CLIP costuma variar em ~0.15..0.35; normaliza para [0, 1].
            valor = max(0.0, min(1.0, (cos - 0.10) / 0.25))
        else:
            return None
    except Exception:
        return None
    return max(0.0, min(1.0, valor))


def _titulo_de_credito(credito, imagem):
    match = re.search(r'"([^"]+)"', str(credito or ''))
    if match:
        return match.group(1)
    if imagem:
        return Path(str(imagem)).stem.replace('_', ' ').replace('-', ' ')
    return ''


def avaliar_relevancia(
    mencao,
    frase='',
    titulo='',
    descricao='',
    imagem=None,
    categoria=None,
    ocorrencias=1,
    verbatim=None,
    inicio=None,
    fim=None,
    kind=None,
    mode=None,
    needs_confirmation=False,
    credito='',
    modelo_clip=None,
    limiar_auto=LIMIAR_AUTO,
    limiar_revisar=LIMIAR_REVISAR,
):
    """Calcula nota de 0 a 1 e decisão (`auto`, `revisar`, `descartada`) com motivo."""
    titulo_efetivo = titulo or _titulo_de_credito(credito, imagem)
    cat = categoria or classificar_categoria(
        mencao,
        titulo=titulo_efetivo,
        descricao=descricao,
        kind=kind,
        mode=mode,
        needs_confirmation=needs_confirmation,
        frase=frase,
        verbatim=verbatim,
    )
    if cat == 'generico':
        return dict(
            nota=0.0,
            decisao='descartada',
            motivo='termo genérico (não é nome próprio)',
            categoria='generico',
            eh_pessoa=False,
            clip_usado=False,
            clip_nota=None,
        )

    eh_proprio, s_proprio, m_proprio = eh_nome_proprio(
        mencao, frase=frase, verbatim=verbatim, inicio=inicio, fim=fim,
    )
    if not eh_proprio:
        return dict(
            nota=0.0,
            decisao='descartada',
            motivo=f'termo genérico ({m_proprio})',
            categoria='generico',
            eh_pessoa=False,
            clip_usado=False,
            clip_nota=None,
        )

    s_titulo, m_titulo = casamento_titulo_descricao(mencao, titulo_efetivo, descricao)

    if cat in ('marca', 'empresa', 'logo'):
        s_cat = 0.25
    elif cat in ('produto', 'organizacao'):
        s_cat = 0.22
    elif cat == 'lugar':
        s_cat = 0.20
    elif cat == 'pessoa':
        s_cat = 0.15
    else:
        s_cat = 0.05

    ocorrencias = int(ocorrencias or 1)
    if ocorrencias >= 3:
        s_rep = 0.15
    elif ocorrencias == 2:
        s_rep = 0.10
    else:
        s_rep = 0.0

    nota_base = min(1.0, max(0.0, s_proprio + s_titulo + s_cat + s_rep))
    clip_nota = similaridade_clip(frase, imagem, modelo_clip=modelo_clip)
    if clip_nota is not None:
        nota = min(1.0, max(0.0, nota_base + 0.15 * clip_nota))
    else:
        nota = nota_base

    eh_pessoa = (cat == 'pessoa')
    if nota < limiar_revisar:
        decisao = 'descartada'
        motivo = f'relevância insuficiente ({nota:.2f}): {m_titulo}'
    elif eh_pessoa:
        decisao = 'revisar'
        motivo = f'pessoa sempre vai para revisão humana ({nota:.2f})'
    elif nota >= limiar_auto:
        decisao = 'auto'
        partes = [m_proprio, m_titulo]
        if ocorrencias >= 2:
            partes.append(f'falado {ocorrencias}x')
        if clip_nota is not None:
            partes.append(f'CLIP {clip_nota:.2f}')
        motivo = '; '.join(partes)
    else:
        decisao = 'revisar'
        motivo = f'relevância intermediária ({nota:.2f}): {m_titulo}'

    return dict(
        nota=round(nota, 4),
        decisao=decisao,
        motivo=motivo,
        categoria=cat,
        eh_pessoa=eh_pessoa,
        clip_usado=clip_nota is not None,
        clip_nota=round(clip_nota, 4) if clip_nota is not None else None,
    )
