"""Expand the local finishing library with license-filtered web images."""
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from video_editor import storage
from video_editor.analysis import glossary
from video_editor.finishing import assets, suggest

MAX_DOWNLOADS = 15
COMMON = {suggest._normalize(word) for word in glossary.COMMON_WORDS}
CONNECTORS = {'de', 'da', 'do', 'dos', 'das'}
PRONOUNS = {
    'eu', 'tu', 'ele', 'ela', 'eles', 'elas', 'nos', 'vos', 'voce', 'voces',
    'me', 'te', 'se', 'lhe', 'lhes', 'mim', 'ti', 'si',
    'comigo', 'contigo', 'consigo', 'conosco', 'convosco',
    'meu', 'minha', 'meus', 'minhas', 'teu', 'tua', 'teus', 'tuas',
    'seu', 'sua', 'seus', 'suas', 'nosso', 'nossa', 'nossos', 'nossas',
    'vosso', 'vossa', 'vossos', 'vossas',
    'dele', 'dela', 'deles', 'delas', 'nele', 'nela', 'neles', 'nelas',
    'este', 'esta', 'estes', 'estas', 'esse', 'essa', 'esses', 'essas',
    'aquele', 'aquela', 'aqueles', 'aquelas', 'isto', 'isso', 'aquilo',
    'disto', 'disso', 'daquilo', 'nisto', 'nisso', 'naquilo',
    'alguem', 'ninguem', 'algo', 'tudo', 'nada', 'cada', 'quem', 'qual',
    'quais', 'cujo', 'cuja', 'cujos', 'cujas',
    'i', 'you', 'he', 'she', 'it', 'we', 'they', 'him', 'her', 'us', 'them',
    'my', 'mine', 'your', 'yours', 'his', 'hers', 'its', 'our', 'ours',
    'their', 'theirs', 'myself', 'yourself', 'himself', 'herself', 'itself',
    'ourselves', 'themselves',
}
NON_PERSON = {
    'nvidia', 'china', 'megaspeed', 'pequim', 'cuda', 'deepseek', 'qwen',
    'openai', 'google', 'microsoft', 'apple', 'meta', 'amazon',
    'lei', 'decreto', 'banco', 'brasil', 'eua', 'estados', 'unidos', 'europa',
    'tribunal', 'supremo', 'federal', 'ministerio', 'governo', 'instituto',
    'fundacao', 'universidade', 'agencia', 'empresa', 'grupo', 'produto',
    'corp', 'inc', 'ltda', 'labs', 'tech', 'systems', 'cloud',
    'anthropic', 'tesla', 'spacex', 'intel', 'amd', 'tsmc', 'asml', 'oracle',
    'ibm', 'linux', 'python', 'chatgpt', 'claude', 'gemini', 'youtube',
    'instagram', 'whatsapp', 'tiktok',
}
_PUNCT_STRIP = '.,;:!?()[]"\'«»'
_SENTENCE_END_RE = re.compile(r'[.!?]["\'»)\]]*$')
_BREAK_AFTER_RE = re.compile(r'[.,;:!?)\]][\"\'»]*$')
_BREAK_BEFORE_RE = re.compile(r'^[\[\(]')


def _auto_dir(library_path):
    return Path(library_path).parent / 'finishing_library.local' / 'auto'


def _tokens(text):
    return tuple(suggest._normalize(text).split())


def _common(token):
    return token in COMMON or token in PRONOUNS


def _parse_word(word, index, prev_raw):
    raw = str(word.get('text') or word.get('word') or '').strip()
    clean = raw.strip(_PUNCT_STRIP)
    tokens = _tokens(clean)
    letters = sum(1 for ch in clean if ch.isalpha())
    return dict(
        raw=raw,
        clean=clean,
        tokens=tokens,
        letters=letters,
        is_cap=bool(clean) and clean[:1].isupper() and letters >= 1,
        is_pronoun=bool(tokens) and all(token in PRONOUNS for token in tokens),
        is_common=not tokens or all(_common(token) for token in tokens),
        is_connector=bool(clean) and clean.islower() and clean in CONNECTORS,
        breaks_before=bool(_BREAK_BEFORE_RE.search(raw)),
        breaks_after=bool(_BREAK_AFTER_RE.search(raw)),
        sentence_start=(index == 0) or bool(_SENTENCE_END_RE.search(prev_raw)),
    )


def _extract_transcript_candidates(transcript):
    ngram_counts, ngram_surface, ngram_pos = Counter(), {}, {}
    single_counts, single_surface, single_pos = Counter(), {}, {}
    position = 0

    def flush_span(span, span_pos):
        while span and (span[0]['is_connector'] or span[0]['is_common']):
            span.pop(0)
        while span and (span[-1]['is_connector'] or span[-1]['is_common']):
            span.pop()
        if len(span) < 2:
            return
        if len(span) > 4:
            span = span[:4]
            while span and (span[-1]['is_connector'] or span[-1]['is_common']):
                span.pop()
            if len(span) < 2:
                return
        non_common = sum(1 for item in span if item['is_cap'] and not item['is_common'])
        if non_common < 2:
            return
        phrase = ' '.join(item['clean'] for item in span)
        key = _tokens(phrase)
        if not key:
            return
        ngram_counts[key] += 1
        ngram_surface.setdefault(key, phrase)
        ngram_pos.setdefault(key, span_pos)

    for segment in transcript.get('segments') or []:
        words = segment.get('words') or []
        parsed = []
        prev_raw = ''
        for index, word in enumerate(words):
            info = _parse_word(word, index, prev_raw)
            parsed.append(info)
            prev_raw = info['raw']

        span = []
        span_start_pos = position
        for index, item in enumerate(parsed):
            cur_pos = position + index
            if index == 0:
                continue
            if item['breaks_before'] and span:
                flush_span(span, span_start_pos)
                span = []
            if item['is_cap'] and not item['is_pronoun']:
                if not span:
                    span_start_pos = cur_pos
                span.append(item)
            elif item['is_connector'] and span and not span[-1]['is_connector']:
                span.append(item)
            else:
                if span:
                    flush_span(span, span_start_pos)
                    span = []
            if item['breaks_after'] and span:
                flush_span(span, span_start_pos)
                span = []
        if span:
            flush_span(span, span_start_pos)

        for index, item in enumerate(parsed):
            cur_pos = position + index
            if (
                item['sentence_start']
                or not item['is_cap']
                or item['letters'] < 4
                or item['is_common']
                or item['is_pronoun']
            ):
                continue
            key = item['tokens']
            if not key:
                continue
            single_counts[key] += 1
            single_surface.setdefault(key, item['clean'])
            single_pos.setdefault(key, cur_pos)

        position += len(parsed)

    items = []
    for key, count in ngram_counts.items():
        items.append((ngram_surface[key], count, ngram_pos[key]))
    for key, count in single_counts.items():
        if count >= 2:
            items.append((single_surface[key], count, single_pos[key]))
    items.sort(key=lambda entry: (-entry[1], entry[2]))
    return [term for term, _, _ in items]


def _candidates(jobs, job_id, existing):
    existing_terms = [_tokens(term) for asset in existing for term in asset.get('terms') or []]
    existing_tokens = {token for term in existing_terms for token in term}
    transcript = jobs.read(job_id, 'transcript.json')
    transcript_terms = _extract_transcript_candidates(transcript)
    ocr = []
    screen = jobs.path(job_id, 'visual/screen_terms.json')
    if screen.is_file():
        ocr.extend(storage.read(screen).get('terms') or [])
    user = glossary.user_terms()
    raw = [(term, True) for term in ocr] + [(term, True) for term in user]
    raw += [(term, False) for term in transcript_terms]
    candidates, seen = [], set()
    for term, trusted in raw:
        tokens = _tokens(term)
        if not tokens or all(_common(token) for token in tokens):
            continue
        if any(set(term) <= set(tokens) for term in existing_terms):
            continue
        if any(
            len(token) >= 3 and any(existing.startswith(token) and existing != token for existing in existing_tokens)
            for token in tokens
        ):
            continue
        key = ' '.join(tokens)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(dict(
            term=str(term).strip(), tokens=tokens,
            needs_confirmation=len(tokens) >= 2 and not any(
                token in NON_PERSON for token in tokens
            ),
            trusted=trusted,
        ))
    raw_terms = [_tokens(term) for term, _ in raw if len(_tokens(term)) > 1]

    # A one-word name inside a longer name is not a separate candidate.
    result = []
    for candidate in candidates:
        tokens = set(candidate['tokens'])
        if len(tokens) == 1 and any(tokens < set(term) for term in raw_terms):
            continue
        if any(
            tokens < set(other['tokens'])
            for other in candidates if other is not candidate
        ):
            continue
        result.append(candidate)
    return result[:MAX_DOWNLOADS]


def _title_matches(title, query):
    query_tokens = _tokens(query)
    if not query_tokens:
        return False
    title_norm = suggest._normalize(title)
    title_tokens = set(title_norm.split())
    if len(query_tokens) == 1:
        return query_tokens[0] in title_tokens
    phrase = ' '.join(query_tokens)
    compact_q = ''.join(query_tokens)
    compact_t = ''.join(title_norm.split())
    return (
        bool(re.search(r'(?:^|\s)' + re.escape(phrase) + r'(?:\s|$)', title_norm))
        or (len(compact_q) >= 4 and compact_q in compact_t)
    )


def _credit(title, artist, license_name, url):
    return f'"{title}" por {artist or "autor desconhecido"}, {license_name}, {url}'


def expand(jobs, job_id, library_path=None, out_dir=None, dry_run=False, request=None):
    path = Path(library_path or suggest.LIBRARY_PATH)
    value = storage.read(path) if path.is_file() else dict(assets=[], webcam_rect=None)
    candidates = _candidates(jobs, job_id, value.get('assets') or [])
    pending = [item for item in candidates if item['needs_confirmation']]
    automatic = [item for item in candidates if not item['needs_confirmation']]
    if dry_run:
        return dict(candidates=candidates, automatic=automatic, pending=pending,
                    downloaded=[], dry_run=True)
    target = Path(out_dir) if out_dir else _auto_dir(path)
    target.mkdir(parents=True, exist_ok=True)
    from video_editor.finishing import relevancia

    verbatim = relevancia.carregar_verbatim(jobs, job_id)
    downloaded, missing, failed = [], [], []
    for candidate in automatic:
        try:
            hits = assets.find_free_images(candidate['term'], limit=5, request=request)
        except Exception:
            # A network problem must never break suggestions; try again next time.
            failed.append(candidate['term'])
            continue
        matching_hits = [
            item for item in hits
            if _title_matches(item.get('title', ''), candidate['term'])
            or _title_matches(item.get('description', ''), candidate['term'])
        ]
        if not matching_hits:
            # Remember the miss so the same name is not searched on every video.
            missing.append(candidate['term'])
            value.setdefault('assets', []).append(dict(
                id=f"missing-{suggest_asset_slug(candidate['term'])}",
                terms=[candidate['term']], image='', auto=True, not_found=True,
                added_at=datetime.now(timezone.utc).isoformat(),
            ))
            continue

        def _score_hit(item):
            res = relevancia.avaliar_relevancia(
                candidate['term'],
                titulo=item.get('title', ''),
                descricao=item.get('description', ''),
                verbatim=verbatim,
            )
            return res['nota'], res

        scored = [(item, *_score_hit(item)) for item in matching_hits]
        hit, hit_nota, hit_rel = max(scored, key=lambda row: row[1])
        suffix = Path(hit['url'].split('?', 1)[0]).suffix.lower()
        if suffix not in ('.jpg', '.jpeg', '.png', '.webp', '.gif'):
            suffix = '.jpg'
        image = target / f"{suggest_asset_slug(candidate['term'])}{suffix}"
        counter = 2
        while image.exists():
            image = target / f"{suggest_asset_slug(candidate['term'])}-{counter}{suffix}"
            counter += 1
        try:
            image.write_bytes(assets._get(hit['url'], request=request))
        except Exception:
            failed.append(candidate['term'])
            continue
        title = hit['title']
        item = dict(
            id=f"auto-{suggest_asset_slug(candidate['term'])}-{len(downloaded) + 1}",
            terms=[candidate['term']], image=str(image), mode='cover',
            kind='broll', license=hit['license'],
            credit=_credit(title, hit['artist'], hit['license'], hit['source_url']),
            title=title, description=hit.get('description') or '',
            relevance=hit_nota, categoria=hit_rel['categoria'],
            source=hit['source'], source_url=hit['source_url'],
            added_at=datetime.now(timezone.utc).isoformat(),
            auto=True, rejected=False,
        )
        if any(word in title.casefold() for word in ('logo', 'brand', 'icon')):
            item['mode'] = 'badge'
            item['kind'] = 'logo'
        elif any(word in title.casefold() for word in ('person', 'portrait', 'man', 'woman')) or hit_rel['eh_pessoa']:
            item['mode'] = 'cutout'
            item['kind'] = 'pessoa'
            item['needs_confirmation'] = True
        elif hit_rel['categoria'] in ('lugar', 'organizacao', 'produto', 'marca', 'empresa'):
            item['kind'] = hit_rel['categoria']
        value.setdefault('assets', []).append(item)
        downloaded.append(item)
    for candidate in pending:
        value.setdefault('assets', []).append(dict(
            id=f"person-{suggest_asset_slug(candidate['term'])}",
            terms=[candidate['term']], image='', mode='cutout', kind='pessoa',
            auto=True, rejected=False, needs_confirmation=True,
            added_at=datetime.now(timezone.utc).isoformat(),
        ))
    path.parent.mkdir(parents=True, exist_ok=True)
    storage.write(path, value)
    return dict(candidates=candidates, automatic=automatic, pending=pending,
                downloaded=downloaded, missing=missing, failed=failed, dry_run=False)


def suggest_asset_slug(text):
    return re.sub(r'[^a-z0-9]+', '-', str(text).casefold()).strip('-') or 'auto'


def reject(library_path, asset_id):
    path = Path(library_path)
    value = storage.read(path)
    for item in value.get('assets') or []:
        if item.get('id') == asset_id:
            item['rejected'] = True
            break
    storage.write(path, value)
    return value
