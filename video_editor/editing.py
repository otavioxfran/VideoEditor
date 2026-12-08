import copy
import logging
import math
from uuid import uuid4
from video_editor import storage
from video_editor.timeline import build_timeline, digest, interval, source_to_output


class RevisionConflict(ValueError):
    pass


def require_revision(document, expected):
    if document['revision'] != expected:
        raise RevisionConflict("A edição mudou em outra aba. Recarregue antes de aplicar.")


def load_edit(jobs, job_id):
    job = jobs.info(job_id)
    if job.get('legacy'):
        raise ValueError("Migração explícita necessária.")
    edit = jobs.read(job_id, 'edit.json')
    transcript = jobs.read(job_id, 'transcript.json')
    if edit['transcript_hash'] != digest(transcript):
        raise ValueError("Transcrição alterada; correspondência de decisões precisa ser revisada.")
    return job, edit, transcript


DECISION_ACTIONS = {'cut': 'applied', 'restore': 'kept', 'protect': 'protected'}

SEAL_MAX = 0.6  # silent keep left between two cuts: a flash, not a breath


def _seal_new_cut(edit, cut, transcript):
    """Extend a fresh cut over short silent gaps left against its neighbors."""
    words = [w for segment in transcript.get('segments', []) for w in segment.get('words', [])]
    protected = edit.get('protected', [])

    def blocked(start, end):
        return any(w['start'] < end and w['end'] > start for w in words) or any(
            p['start'] < end and p['end'] > start for p in protected)

    cuts = sorted(edit['cuts'], key=lambda item: (item['start'], item['end']))
    index = next(i for i, item in enumerate(cuts) if item is cut)
    if index:
        left = cuts[index - 1]
        gap = cut['start'] - left['end']
        if 0 < gap <= SEAL_MAX and not blocked(left['end'], cut['start']):
            cut['start'] = left['end']
    if index + 1 < len(cuts):
        right = cuts[index + 1]
        gap = right['start'] - cut['end']
        if 0 < gap <= SEAL_MAX and not blocked(cut['end'], right['start']):
            cut['end'] = right['start']


def decisions(edit):
    """Latest human decision per suggestion, replaying history the way undo unwinds it."""
    # Every committed non-undo action pushes one undo entry and undo pops one, so the
    # surviving history is a stack; restore leaves no trace in the cuts, only here.
    stack = []
    for entry in edit.get('history', []):
        if entry.get('action') == 'undo':
            if stack:
                stack.pop()
        else:
            stack.append(entry)
    result = {}
    for entry in stack:
        sid, action = entry.get('suggestion_id'), entry.get('action')
        if sid and action in DECISION_ACTIONS:
            result[sid] = DECISION_ACTIONS[action]
    # A suggestion cut by the automatic pass or a range edit is applied even without a request.
    for cut in edit.get('cuts', []):
        if cut.get('suggestion_id'):
            result.setdefault(cut['suggestion_id'], 'applied')
    return result


def view(jobs, job_id):
    job, edit, transcript = load_edit(jobs, job_id)
    timeline = build_timeline(job['media']['duration'], edit['cuts'], job['media'].get('fps'))
    # The preview applies the same punch-in/ênfase plan the export will render.
    from video_editor.analysis import enfase, framing
    config = framing.settings()
    detected = None
    if (config.get('zoom_enfase')
            or (config.get('enabled') and config.get('scene_aware'))):
        try:
            cache = jobs.path(job_id, framing.CACHE_PATH)
            detected = framing.scenes(job['source']['path'], job['source'], timeline, cache)
            detected = detected.get('scenes')
        except Exception:
            # Detection failures (missing OpenCV, ffmpeg error) just disable the zoom.
            detected = None
    anchors = framing.anchors(detected, len(timeline['keeps']))
    palavras = enfase.carregar(jobs.directory(job_id), transcript)
    plano = framing.plan(timeline, transcript, config, detected, palavras=palavras)
    for keep, scale, anchor, changes in zip(timeline['keeps'], plano['scales'], anchors,
                                            plano['changes']):
        keep['scale'] = scale
        if anchor:
            keep['scale_x'], keep['scale_y'] = anchor
        if changes:
            keep['enfase'] = changes
    return dict(job=job, edit=edit, transcript=transcript, timeline=timeline,
                suggestions=jobs.read(job_id, 'suggestions.json'), decisions=decisions(edit),
                markers=[dict(m, output_time=source_to_output(timeline, m['source_time'])) for m in edit['markers']])


def subtract(cuts, start, end):
    result = []
    for cut in cuts:
        if cut['end'] <= start or cut['start'] >= end:
            result.append(cut)
        else:
            if cut['start'] < start:
                result.append(dict(cut, end=start))
            if cut['end'] > end:
                result.append(dict(cut, start=end))
    return result


def mutate(jobs, job_id, request):
    with jobs.lock(job_id):
        jobs.validate(job_id)
        job, edit, transcript = load_edit(jobs, job_id)
        require_revision(edit, request['expected_revision'])
        duration = job['media']['duration']
        action = request['action']
        feedback = []
        before ={key: copy.deepcopy(edit[key]) for key in ('cuts', 'markers', 'protected')}
        if action == 'undo':
            if not edit['undo']:
                raise ValueError("Nenhuma ação para desfazer.")
            edit.update(edit['undo'].pop())
        elif action == 'marker':
            time = request.get('source_time')
            if time is None or not math.isfinite(time) or not 0 <= time <= duration:
                raise ValueError("Marcador precisa de tempo na origem.")
            edit['markers'].append(dict(id=uuid4().hex, source_time=time, label=request.get('label', '')))
        elif action == 'delete_marker':
            target = request.get('marker_id')
            if not any(m['id'] == target for m in edit['markers']):
                raise ValueError("Marcador inexistente.")
            edit['markers'] = [m for m in edit['markers'] if m['id'] != target]
        else:
            segment_ids = request.get('segment_ids')
            if segment_ids:
                known = {s['id']: s for s in transcript['segments']}
                if len(set(segment_ids)) != len(segment_ids) or any(s not in known for s in segment_ids):
                    raise ValueError('Referências de segmento inválidas.')
                targets = [(known[s]['start'], known[s]['end']) for s in segment_ids]
            else:
                targets = []
            start, end = request.get('start'), request.get('end')
            sid = request.get('suggestion_id')
            if sid:
                if start is not None or end is not None:
                    raise ValueError("Informe sugestão ou intervalo, não ambos.")
                suggestion = next((s for s in jobs.read(job_id, 'suggestions.json') if s['id'] == sid), None)
                if suggestion is None:
                    raise ValueError("Sugestão inexistente.")
                start, end = suggestion['start'], suggestion['end']
            if not targets and (start is None or end is None):
                raise ValueError("Intervalo obrigatório.")
            for start, end in targets or [(start, end)]:
                start, end = interval(start, end, duration)
                if action == 'cut':
                    cut = dict(start=start, end=end, origin='human', suggestion_id=sid)
                    edit['cuts'].append(cut)
                    _seal_new_cut(edit, cut, transcript)
                else:
                    edit['cuts'] = subtract(edit['cuts'], start, end)
                    if action == 'protect':
                        edit['protected'].append(dict(start=start, end=end))
                feedback.append(dict(start=start, end=end, suggestion_id=sid))
        if action != 'undo':
            edit['undo'] = (edit['undo'] + [before])[-100:]
        # Validate before the single atomic commit, including edits that remove all content.
        build_timeline(duration, edit['cuts'], job['media'].get('fps'))
        edit['revision'] += 1
        edit['history'].append(dict(at=storage.now(), **request))
        jobs.write(job_id, 'edit.json', edit)
    # Learn only from committed edits; a rejected request must not move the profile.
    for details in feedback:
        try:
            from video_editor.learning.channel_profile import record_feedback
            record_feedback(action, details)
        except Exception:
            # The edit is already committed; a broken profile must not fail it, but say so.
            logging.getLogger(__name__).warning('Perfil do canal não registrou o feedback', exc_info=True)
    return view(jobs, job_id)
