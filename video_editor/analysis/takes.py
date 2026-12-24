"""Take selection: keep the last complete take, like an editor would.

Three levels, by how much proof the transcript gives:
- stumble (automatic): the same 3+ words said twice in a row; the first try goes.
- repeated_take (automatic): a later sentence restarts the same way, covers the earlier
  one's content and loses no number or negation; only silence or a restart cue sits
  between them. The earlier take goes.
- repeated_idea (suggestion only): the same idea said again with other content between,
  or with something lost. Never cut without a human decision.
- repeated_block (suggestion only): multi-sentence earlier attempts of the same opening.
  Each earlier block is reviewed against the last take, with the lost content listed.
- card reading (automatic or suggestion): the presenter reads the on-screen number and
  then says the same sentence in full; the read goes, the full sentence stays.
- distant_retake (suggestion, automatic only when near-verbatim): a long sentence said
  again up to a minute later, or a short restart right after an abandoned line.
"""
from difflib import SequenceMatcher

from video_editor.cuts import tokens

STOP = set(
    'a o as os um uma uns umas de do da dos das em no na nos nas por pra pro para com que e '
    'ou se ai mano cara tipo ne entao assim isso esse essa este esta aquele aquela ele ela eu '
    'voce gente ta ja mais muito ser foi era tem ter vai vou la aqui so tambem bem como quando '
    'seja quer dizer porque pois mas'.split())
NEGATIONS = {'nao', 'nunca', 'jamais', 'sem', 'nem'}
NUMBER_WORDS = set(
    'zero um uma dois duas tres quatro cinco seis sete oito nove dez onze doze treze quatorze '
    'quinze vinte trinta quarenta cinquenta sessenta setenta oitenta noventa cem cento mil '
    'milhao milhoes bilhao bilhoes metade dobro triplo'.split())
CUES = ('ou seja', 'quer dizer', 'na verdade', 'melhor', 'deixa eu', 'pera', 'nao pera', 'de novo',
        'vou repetir', 'deixa eu repetir', 'recomecando', 'corta', 'nao')
DANGLING = ('de', 'do', 'da', 'dos', 'das', 'com', 'para', 'pra', 'sobre', 'pelo', 'pela', 'que', 'o', 'a', 'e')

STUMBLE_MIN_WORDS = 3
STUMBLE_RUN_GAP = 4.0      # a speaker often pauses before redoing; longer is another thought
REFRAIN_MAX_WORDS = 4      # longer repeated windows are attempts, not a chant
REFRAIN_SPAN = 6           # windows scanned for a third occurrence of the same words
TAKE_WINDOW = 90           # seconds between takes
TAKE_COVERAGE = .8         # share of the earlier take's content the later take repeats
TAKE_MAX_LOST = 1          # content words of the earlier take the keeper may drop
IDEA_WINDOW = 60
IDEA_OVERLAP = .5
BLOCK_WINDOW = 120         # seconds between the first and the last attempt of a take block
BLOCK_GAP = 6.0            # a longer stop ends the take block before an aside
BLOCK_START_GAP = 2.5      # a continuation sentence starts without a take-sized pause
BLOCK_OPENING = 3          # minimum matching words at the start of two takes
BLOCK_MIN_CONTENT = 3      # the shared opening must carry real content, not "por exemplo"
BLOCK_MAX_SECONDS = 90     # a take block is a local attempt, not the rest of the video
BLOCK_LOST = 8             # lost content words shown in the review reason
CARD_WINDOW = 20           # a card read and the full sentence land close together
CARD_LEAD_WORDS = 3        # the number must open the read, not appear mid-sentence
CARD_COVERAGE = .8         # the full sentence must keep what the card read said
CARD_CONTINUATION_GAP = 1.2  # a sentence split by ASR continues right away
DISTANT_WINDOW = 60        # seconds between a sentence and its distant retake
DISTANT_MIN_CONTENT = 6    # long sentences only: short repeats are style
DISTANT_MIN_REPEAT = 4     # the retake must still carry content
DISTANT_OVERLAP = .8       # share of the vocabulary both sentences have
DISTANT_AUTO_OVERLAP = .95 # near-verbatim long retakes can go automatically
DISTANT_AUTO_PAUSE = 1.0   # the earlier take must start after a real pause
DISTANT_SHORT_CONTENT = 2  # a restart around an abandoned line stays review-only
DISTANT_SHORT_WINDOW = 10  # a short restart comes right after the abandoned line
DISTANT_GROUP_GAP = .5     # sentences of one attempt sit back to back
DISTANT_GROUP_START = .5   # a repeated attempt starts after a small pause
DISTANT_GROUP_DISTANCE = 6  # a repeated attempt is not the neighbouring sentence
MIN_CONTENT = 4
MIN_PROBABILITY = .5
BETWEEN_MAX_WORDS = 4
PAD = .04
BEFORE_KEPT = .1
NUMBER_FORMS = dict(
    zero='0', dois='2', duas='2', tres='3', quatro='4', cinco='5', seis='6', sete='7', oito='8',
    nove='9', dez='10', onze='11', doze='12', treze='13', quatorze='14', catorze='14', quinze='15',
    dezesseis='16', dezessete='17', dezoito='18', dezenove='19', vinte='20', trinta='30',
    quarenta='40', cinquenta='50', sessenta='60', setenta='70', oitenta='80', noventa='90',
    cem='100', cento='100', mil='mil', milhao='milhao', milhoes='milhao', bilhao='bilhao',
    bilhoes='bilhao', trilhao='trilhao', trilhoes='trilhao',
)


def content(values):
    return [t for t in values if t not in STOP and len(t) > 1]


def anchors(values):
    return {t for t in values if t in NEGATIONS or t in NUMBER_WORDS or any(c.isdigit() for c in t)}


def numbers(values):
    """Numbers as they are heard: digits, decimals and written-out cardinal numbers."""
    found = set()
    for token in values:
        if token in NUMBER_FORMS:
            found.add(NUMBER_FORMS[token])
        elif any(c.isdigit() for c in token):
            found.add(token)
    return found


def _terminal(segment):
    return segment['text'].rstrip().endswith(('.', '!', '?'))


def _prose(text):
    """A sentence, not a list of names: at least two function words around the content."""
    values = tokens(text)
    return len(values) - len(content(values)) >= 2


def _jaccard(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 0.0


def _reversed_phrases(a, b):
    """A chiasmus repeats the same words in the opposite order; that is style, not a stumble."""
    match = SequenceMatcher(None, a, list(reversed(b)), autojunk=False)
    forward = SequenceMatcher(None, a, b, autojunk=False)
    return match.ratio() >= .8 and match.ratio() > forward.ratio() + .1


def _strip_cue(values):
    text = ' '.join(values)
    for cue in sorted(CUES, key=len, reverse=True):
        if text.startswith(cue + ' '):
            return values[len(cue.split()):], cue
    return values, None


def abandoned(segment):
    text = segment['text'].rstrip()
    tail = tokens(text)
    trailing_off = text.endswith(('...', '…')) and bool(tail) and tail[-1] in DANGLING
    return text.endswith('-') or trailing_off


def _confident(words):
    return bool(words) and sum(w['probability'] for w in words) / len(words) >= MIN_PROBABILITY


def _is_cue(segment):
    values = tokens(segment['text'])
    return len(values) <= BETWEEN_MAX_WORDS and (not values or ' '.join(values) in CUES or
                                                  all(v in STOP or v in ('pera', 'calma', 'perai') for v in values))


def _span(removed, kept, previous_end):
    """Cut from just before the removed words to just before the kept take starts."""
    start = max(previous_end, removed[0]['start'] - PAD)
    end = max(removed[-1]['end'] + PAD, kept[0]['start'] - BEFORE_KEPT)
    return start, min(end, kept[0]['start'] - .02)


def _periodic(window):
    return any(len(window) % p == 0 and window == window[:p] * (len(window) // p) for p in range(1, len(window)))


def _runs(transcript, gap=STUMBLE_RUN_GAP):
    """Continuous speech across ASR segment boundaries: a refrain can span segments."""
    words = sorted((w for s in transcript['segments'] for w in s['words']), key=lambda w: (w['start'], w['end']))
    runs = []
    for word in words:
        if runs and word['start'] - runs[-1][-1]['end'] <= gap:
            runs[-1].append(word)
        else:
            runs.append([word])
    return runs


def stumbles(transcript):
    result = []
    owner = {w['id']: s for s in transcript['segments'] for w in s['words']}
    for words in _runs(transcript):
        norm = [' '.join(tokens(w['text'])) for w in words]
        i = 0
        while i < len(words):
            found = False
            for width in range(min(12, (len(words) - i) // 2), 1, -1):
                first, second = norm[i:i + width], norm[i + width:i + 2 * width]
                if first != second or not all(first):
                    continue
                repeats = 2
                while norm[i + repeats * width:i + (repeats + 1) * width] == first:
                    repeats += 1
                # A refrain broken by an aside ("da um like, ..., Joao, da um like") still counts.
                nearby = sum(norm[k:k + width] == first for k in range(max(0, i - REFRAIN_SPAN * width),
                                                                       min(len(norm), i + REFRAIN_SPAN * width)))
                removed, kept = words[i:i + width], words[i + width:i + 2 * width]
                values = [t for n in first for t in n.split()]
                # A short phrase said 3+ times, or a window that is itself a refrain, is emphasis or
                # a bit; a long sentence attempted three times is just more retakes.
                emphasis = (len(values) <= REFRAIN_MAX_WORDS and (repeats >= 3 or nearby >= 3)) or _periodic(first)
                # A whole sentence said again and then the speaker moves on is a skit, an echo or a
                # response, not a slip: the words after the copy differ from the earlier attempt.
                last_word = words[i + repeats * width - 1]
                owner_segment = owner.get(last_word['id'])
                echo = bool(owner_segment) and owner_segment['words'] and \
                    last_word['id'] == owner_segment['words'][-1]['id'] and _terminal(owner_segment)
                automatic = (not emphasis and not echo and len(values) >= STUMBLE_MIN_WORDS and
                             _confident(removed) and min(w['probability'] for w in removed) >= .25)
                previous_end = words[i - 1]['end'] if i else max(0, words[0]['start'] - PAD)
                start, end = _span(removed, kept, previous_end)
                if end - start > .05:
                    result.append(dict(
                        id=f"stumble-{removed[0]['id']}", kind='stumble', start=round(start, 3), end=round(end, 3),
                        auto=automatic, removed_word_ids=[w['id'] for w in removed],
                        replacement_word_ids=[w['id'] for w in kept], evidence=[w['id'] for w in removed + kept],
                        reason=('Tropeço: o mesmo trecho dito duas vezes seguidas; fica a segunda tentativa.'
                                if automatic else 'Repetição pode ser ênfase ou piada; ouça antes de cortar.')))
                i += width * (repeats - 1 if emphasis else 1)
                found = True
                break
            if not found:
                i += 1
    return result


def _take_pair(first, second, between):
    """'take' when the later sentence is a complete retake, 'idea' when only similar, else None."""
    a, b = tokens(first['text']), tokens(second['text'])
    if len(content(a)) < 2 or len(b) < 3:
        return None, {}
    a_body, _ = _strip_cue(a)
    b_body, cue = _strip_cue(b)
    match = SequenceMatcher(None, a_body, b_body, autojunk=False).find_longest_match(0, len(a_body), 0, len(b_body))
    restart = match.size >= 3 and match.a <= 2 and match.b <= 2
    ca, cb = content(a), set(content(b))
    coverage = sum(t in cb for t in ca) / len(ca)
    lost = [t for t in dict.fromkeys(ca) if t not in cb]
    chiasmus = _reversed_phrases(content(a_body), content(b_body))
    detail = dict(coverage=round(coverage, 2), lost=lost, cue=cue, restart=restart, chiasmus=chiasmus)
    # The keeper must say at least as much: a shorter retake would silently drop content.
    complete = len(set(cb)) >= len(set(ca)) and len(lost) <= TAKE_MAX_LOST
    if (not chiasmus and restart and complete and coverage >= TAKE_COVERAGE and anchors(a) <= set(b)
            and not abandoned(second) and all(_is_cue(s) for s in between)
            and second['start'] - first['end'] <= TAKE_WINDOW
            and _confident(first['words']) and _confident(second['words'])):
        return 'take', detail
    overlap = len(set(ca) & cb) / max(1, len(set(ca) | cb))
    if len(set(ca)) >= MIN_CONTENT and (overlap >= IDEA_OVERLAP or (restart and coverage >= .6)):
        return 'idea', dict(detail, overlap=round(overlap, 2))
    return None, detail


def repeated_takes(transcript):
    segments = [s for s in transcript['segments'] if s['words']]
    result, removed = [], set()
    for i, first in enumerate(segments):
        if first['id'] in removed:
            continue
        for j in range(i + 1, min(len(segments), i + 6)):
            second = segments[j]
            if second['start'] - first['end'] > max(TAKE_WINDOW, IDEA_WINDOW):
                break
            between = segments[i + 1:j]
            kind, detail = _take_pair(first, second, between)
            if kind is None:
                continue
            if kind == 'idea' and second['start'] - first['end'] > IDEA_WINDOW:
                continue
            lost = ', '.join(detail['lost'][:6])
            a, b = content(tokens(first['text'])), content(tokens(second['text']))
            if kind == 'idea' and len(b) < len(a) and set(b) <= set(a):
                # The later one is the partial repeat: suggest dropping it, keep the complete one.
                following = segments[j + 1]['start'] if j + 1 < len(segments) else second['end'] + 1
                start = max(segments[j - 1]['end'], second['words'][0]['start'] - PAD)
                end = min(following, second['words'][-1]['end'] + PAD)
                cut_words, kept_id = second['words'], first['id']
                reason = 'A frase é repetida pela metade logo depois; a versão completa vem antes. Ouça e decida.'
            else:
                cut_words = first['words'] + ([w for s in between for w in s['words']] if kind == 'take' else [])
                previous_end = segments[i - 1]['end'] if i else 0
                start, end = _span(cut_words, second['words'], previous_end)
                if kind != 'take':
                    end = min(end, first['words'][-1]['end'] + PAD)
                kept_id = second['id']
                reason = ('Retake: a frase foi refeita logo depois e a nova versão cobre a anterior; fica a última.'
                          if kind == 'take' else
                          'A mesma ideia aparece de novo logo depois'
                          + (f'; a versão final não diz: {lost}.' if lost else '.') + ' Ouça e decida qual fica.')
            result.append(dict(
                id=f"{'take' if kind == 'take' else 'idea'}-{first['id']}-{second['id']}",
                kind='repeated_take' if kind == 'take' else 'repeated_idea',
                start=round(start, 3), end=round(end, 3), auto=kind == 'take',
                removed_word_ids=[w['id'] for w in cut_words],
                replacement_segment_ids=[kept_id], evidence=[first['id'], second['id']],
                detail=detail, reason=reason))
            if kind == 'take':
                removed.update([first['id'], *(s['id'] for s in between)])
            break
    return result


def _opening(first, second):
    a, b = tokens(first['text']), tokens(second['text'])
    if len(a) < BLOCK_OPENING or len(b) < BLOCK_OPENING:
        return 0
    a_body, _ = _strip_cue(a)
    b_body, _ = _strip_cue(b)
    match = SequenceMatcher(None, a_body, b_body, autojunk=False).find_longest_match(
        0, len(a_body), 0, len(b_body)
    )
    if match.size < BLOCK_OPENING or match.a > 2 or match.b > 2:
        return 0
    shared = content(a_body[match.a:match.a + match.size])
    return match.size if len(shared) >= BLOCK_MIN_CONTENT else 0


def _block_end(segments, start, limit):
    end = start + 1
    while end < limit:
        if segments[end]['start'] - segments[end - 1]['end'] > BLOCK_GAP:
            break
        if segments[end]['end'] - segments[start]['start'] > BLOCK_MAX_SECONDS:
            break
        end += 1
    return end


def _block_span(segments, start, end, previous_end, next_start):
    first_word = segments[start]['words'][0]
    last_word = segments[end - 1]['words'][-1]
    cut_start = max(previous_end, first_word['start'] - PAD)
    if next_start is not None and next_start - last_word['end'] <= BLOCK_GAP:
        cut_end = min(next_start - .02, max(last_word['end'] + PAD, next_start - BEFORE_KEPT))
    else:
        cut_end = last_word['end'] + PAD
    return cut_start, cut_end


def repeated_blocks(transcript):
    """Earlier multi-sentence attempts of the same take: review the whole block, keep the last."""
    segments = [s for s in transcript['segments'] if s['words']]
    result, used = [], set()
    for i, first in enumerate(segments):
        if first['id'] in used:
            continue
        if i and first['start'] - segments[i - 1]['end'] < BLOCK_START_GAP:
            continue
        group = [i]
        for j in range(i + 1, len(segments)):
            if segments[j]['start'] - first['end'] > BLOCK_WINDOW:
                break
            if _opening(first, segments[j]):
                group.append(j)
        if len(group) < 2:
            continue
        last_start = group[-1]
        last_end = _block_end(segments, last_start, len(segments))
        replacement = segments[last_start:last_end]
        if not replacement or not replacement[0]['words']:
            continue
        replacement_text = ' '.join(s['text'] for s in replacement)
        replacement_content = content(tokens(replacement_text))
        replacement_set = set(replacement_content)
        previous_end = segments[i - 1]['end'] if i else 0
        for position, start_index in enumerate(group[:-1]):
            next_index = group[position + 1]
            end_index = _block_end(segments, start_index, next_index)
            block = segments[start_index:end_index]
            if not block or not block[0]['words']:
                continue
            start, end = _block_span(
                segments, start_index, end_index, previous_end, segments[next_index]['start']
            )
            if position > 0:
                first_word = block[0]['words'][0]
                between = any(
                    word['end'] > previous_end and word['start'] < first_word['start']
                    for segment in segments
                    for word in segment['words']
                )
                if not between:
                    start = previous_end
            if end - start < .05:
                continue
            block_text = ' '.join(s['text'] for s in block)
            block_content = content(tokens(block_text))
            coverage = (
                sum(token in replacement_set for token in block_content) / len(block_content)
                if block_content
                else 1.0
            )
            lost = [token for token in dict.fromkeys(block_content) if token not in replacement_set]
            lost_text = ', '.join(lost[:BLOCK_LOST])
            result.append(
                dict(
                    id=f"block-{block[0]['id']}-{replacement[0]['id']}",
                    kind='repeated_block',
                    start=round(start, 3),
                    end=round(end, 3),
                    auto=False,
                    removed_word_ids=[word['id'] for segment in block for word in segment['words']],
                    replacement_segment_ids=[segment['id'] for segment in replacement],
                    evidence=dict(
                        takes=len(group),
                        position=position + 1,
                        coverage=round(coverage, 2),
                        lost=lost[:BLOCK_LOST],
                        block=dict(start=block[0]['start'], end=block[-1]['end'], text=block_text),
                        replacement=dict(
                            start=replacement[0]['start'],
                            end=replacement[-1]['end'],
                            text=replacement_text,
                        ),
                    ),
                    detail=dict(
                        coverage=round(coverage, 2),
                        lost=lost[:BLOCK_LOST],
                        takes=len(group),
                    ),
                    reason=(
                        f"Tomada repetida ({position + 1} de {len(group)}): a última tentativa fica."
                        + (
                            f" A versão final não diz: {lost_text}."
                            if lost_text
                            else " A versão final cobre o conteúdo."
                        )
                        + " Ouça e decida."
                    ),
                )
            )
            previous_end = end
        used.update(segments[index]['id'] for index in group)
    return result


AUTO_KINDS = ('stumble', 'repeated_take', 'distant_retake')
KINDS = AUTO_KINDS + ('repeated_idea', 'repeated_block')


def _card_cut(segments, index, stop):
    """The card read plus the rest of its sentence when ASR split it in the middle."""
    last = index
    while not _terminal(segments[last]) and last + 1 < stop:
        following = segments[last + 1]
        if following['start'] - segments[last]['end'] > CARD_CONTINUATION_GAP:
            break
        last += 1
    words = [w for s in segments[index:last + 1] for w in s['words']]
    following = segments[last + 1]['start'] if last + 1 < len(segments) else words[-1]['end'] + 1
    start = max(segments[index - 1]['end'] if index else 0, words[0]['start'] - PAD)
    end = min(following - .02, words[-1]['end'] + PAD)
    return words, start, end


def card_readings(transcript):
    """The presenter reads the number card and then says the same sentence in full.

    The read opens with the number and is shorter than the full sentence; every number it
    says comes back in the full sentence. The read goes automatically when it is shorter or
    carries several numbers, and the full sentence keeps its content.
    """
    segments = [s for s in transcript['segments'] if s['words']]
    result = []
    for i, first in enumerate(segments):
        said = numbers(tokens(first['text']))
        if not said or not numbers(tokens(first['text'])[:CARD_LEAD_WORDS]):
            continue
        body = content(tokens(first['text']))
        if not body:
            continue
        for j in range(i + 1, min(len(segments), i + 8)):
            second = segments[j]
            if second['start'] - first['end'] > CARD_WINDOW:
                break
            if numbers(tokens(second['text'])) != said:
                continue
            kept = set(content(tokens(second['text'])))
            if kept == set(body):
                continue  # a verbatim repeat is a retake, not a card read
            coverage = sum(t in kept for t in body) / len(body)
            if coverage < CARD_COVERAGE:
                continue
            shorter = first['end'] - first['start'] < second['end'] - second['start']
            auto = _terminal(first) and (shorter or len(said) >= 2)
            words, start, end = _card_cut(segments, i, j)
            if end - start <= .05:
                continue
            result.append(dict(
                id=f"card-{first['id']}-{second['id']}", kind='repeated_idea',
                start=round(start, 3), end=round(end, 3), auto=auto,
                removed_word_ids=[w['id'] for w in words],
                replacement_segment_ids=[second['id']], evidence=[first['id'], second['id']],
                detail=dict(card_reading=True, coverage=round(coverage, 2), numbers=sorted(said)),
                reason=('Leu o cartão antes da frase; fica a frase completa.' if auto else
                        'Leu o cartão antes da frase, mas a frase seguinte não repete tudo; '
                        'ouça antes de decidir.')))
            break
    return result


def _gap_before(segments, index):
    return segments[index]['start'] - segments[index - 1]['end'] if index else segments[0]['start']


def _sentence_span(segments, index):
    first = segments[index]
    start = max(segments[index - 1]['end'] if index else 0, first['words'][0]['start'] - PAD)
    following = segments[index + 1]['start'] if index + 1 < len(segments) else first['words'][-1]['end'] + 1
    end = min(following - .02, first['words'][-1]['end'] + PAD)
    return start, end


def distant_retakes(transcript):
    """A long sentence said again up to a minute later; the earlier attempt is the cut.

    The default is a suggestion: the speaker may be building on the first sentence. A
    near-verbatim long sentence that starts after a real pause is the only automatic case.
    A short phrase restarted right after an abandoned line is also a suggestion, never a cut:
    chants and lists repeat short phrases on purpose.
    """
    segments = [s for s in transcript['segments'] if s['words']]
    result = []
    for i, first in enumerate(segments):
        body = content(tokens(first['text']))
        if len(set(body)) < DISTANT_SHORT_CONTENT:
            continue
        for j in range(i + 1, len(segments)):
            second = segments[j]
            if second['start'] - first['end'] > DISTANT_WINDOW:
                break
            kept = content(tokens(second['text']))
            if len(set(kept)) < DISTANT_SHORT_CONTENT:
                continue
            overlap = _jaccard(body, kept)
            between = segments[i + 1:j]
            if len(set(body)) >= DISTANT_MIN_CONTENT and len(set(kept)) >= DISTANT_MIN_REPEAT \
                    and overlap >= DISTANT_OVERLAP:
                lost = anchors(tokens(first['text'])) - set(tokens(second['text']))
                auto = (overlap >= DISTANT_AUTO_OVERLAP and not lost and _terminal(first) and _prose(first['text'])
                        and _gap_before(segments, i) >= DISTANT_AUTO_PAUSE and not abandoned(second))
                start, end = _sentence_span(segments, i)
                if end - start <= .05:
                    break
                result.append(dict(
                    id=f"distant-{first['id']}-{second['id']}", kind='distant_retake',
                    start=round(start, 3), end=round(end, 3), auto=auto,
                    removed_word_ids=[w['id'] for w in first['words']],
                    replacement_segment_ids=[second['id']], evidence=[first['id'], second['id']],
                    detail=dict(overlap=round(overlap, 2), lost=sorted(lost),
                                distance=round(second['start'] - first['end'], 1)),
                    reason=('Retake distante: a mesma frase foi dita de novo e a última versão fica.'
                            if auto else
                            'A mesma frase volta mais adiante; ouça antes de decidir qual tentativa fica.')))
                break
            if (between and any(abandoned(s) for s in between)
                    and second['start'] - first['end'] <= DISTANT_SHORT_WINDOW
                    and overlap >= DISTANT_OVERLAP):
                start, end = _sentence_span(segments, i)
                if end - start <= .05:
                    break
                result.append(dict(
                    id=f"restart-{first['id']}-{second['id']}", kind='distant_retake',
                    start=round(start, 3), end=round(end, 3), auto=False,
                    removed_word_ids=[w['id'] for w in first['words']],
                    replacement_segment_ids=[second['id']], evidence=[first['id'], second['id']],
                    detail=dict(overlap=round(overlap, 2), abandoned=True),
                    reason='A frase recomeça depois de uma tentativa abandonada; ouça antes de decidir.'))
                break
    return result


def _attempt(segments, start):
    group = [start]
    for index in range(start + 1, len(segments)):
        if segments[index]['start'] - segments[group[-1]]['end'] > DISTANT_GROUP_GAP:
            break
        group.append(index)
    return group


def _attempt_content(segments, group):
    return content([t for index in group for t in tokens(segments[index]['text'])])


def distant_attempts(transcript):
    """A whole multi-sentence attempt said again later; review only, keep the human choice."""
    segments = [s for s in transcript['segments'] if s['words']]
    result = []
    for i in range(len(segments)):
        if i and _gap_before(segments, i) < DISTANT_GROUP_START:
            continue
        group = _attempt(segments, i)
        if len(group) < 2:
            continue
        first_content = _attempt_content(segments, group)
        if len(set(first_content)) < DISTANT_MIN_CONTENT:
            continue
        for j in range(group[-1] + 1, len(segments)):
            if segments[j]['start'] - segments[group[-1]]['end'] > DISTANT_WINDOW:
                break
            following = _attempt(segments, j)
            if len(following) < 2:
                continue
            second_content = _attempt_content(segments, following)
            if len(set(second_content)) < DISTANT_MIN_CONTENT:
                continue
            overlap = _jaccard(first_content, second_content)
            if overlap < DISTANT_OVERLAP or _reversed_phrases(first_content, second_content):
                continue
            distance = segments[j]['start'] - segments[group[-1]]['end']
            if distance <= DISTANT_GROUP_DISTANCE:
                continue
            start = max(segments[i - 1]['end'] if i else 0, segments[i]['words'][0]['start'] - PAD)
            following_start = segments[group[-1] + 1]['start'] if group[-1] + 1 < len(segments) else \
                segments[group[-1]]['words'][-1]['end'] + 1
            end = min(following_start - .02, segments[group[-1]]['words'][-1]['end'] + PAD)
            if end - start <= .05:
                break
            result.append(dict(
                id=f"attempt-{segments[i]['id']}-{segments[j]['id']}", kind='distant_retake',
                start=round(start, 3), end=round(end, 3), auto=False,
                removed_word_ids=[w['id'] for index in group for w in segments[index]['words']],
                replacement_segment_ids=[segments[index]['id'] for index in following],
                evidence=[segments[index]['id'] for index in group],
                detail=dict(overlap=round(overlap, 2), distance=round(distance, 1),
                            block=len(group), replacement=len(following)),
                reason='Bloco de frases repetido mais adiante; ouça antes de decidir qual tentativa fica.'))
            break
    return result


def candidates(transcript):
    found = stumbles(transcript)
    claimed = {i for s in found for i in s['removed_word_ids']}
    cards = card_readings(transcript)
    card_evidence = {item for card in cards for item in card['evidence']}
    ideas = [
        take for take in repeated_takes(transcript)
        if not set(take['removed_word_ids']) <= claimed
        and not (set(take.get('evidence', [])) & card_evidence)
    ]
    blocks = repeated_blocks(transcript)
    if blocks:
        ideas = [
            idea for idea in ideas
            if not any(_overlap(idea, block) for block in blocks)
        ]
    busy = found + cards
    distant = [found_item for found_item in distant_retakes(transcript) + distant_attempts(transcript)
               if not any(_overlap(found_item, other) for other in busy)]
    return sorted(found + cards + ideas + distant + blocks, key=lambda suggestion: suggestion['start'])


def _overlap(a, b):
    return a['start'] < b['end'] and a['end'] > b['start']


def merge(found, proposals):
    """Older gated retake candidates that a take proposal already covers are redundant."""
    def covered(candidate):
        if candidate['kind'] not in ('retake', 'false_start'):
            return False
        return any(t['start'] <= candidate['start'] + .05 and candidate['end'] <= t['end'] + .05 or
                   set(candidate.get('removed_word_ids') or []) & set(t['removed_word_ids'])
                   for t in proposals)
    return [c for c in found if not covered(c)] + proposals


def guard(suggestions, transcript):
    """A take may go only while its replacement survives every other automatic cut."""
    words = {w['id']: w for s in transcript['segments'] for w in s['words']}
    segments = {s['id']: s for s in transcript['segments']}
    for take in suggestions:
        if not take.get('auto') or take['kind'] not in ('stumble', 'repeated_take', 'distant_retake'):
            continue
        kept = [words[i] for i in take.get('replacement_word_ids', []) if i in words]
        kept += [segments[i] for i in take.get('replacement_segment_ids', []) if i in segments]
        if any(other is not take and other.get('auto') and other['kind'] not in ('silence', 'adaptive_silence')
               and _overlap(other, item) for other in suggestions for item in kept):
            take.update(auto=False, reason='A tomada que ficaria também seria removida; ambas preservadas.')
    return suggestions
