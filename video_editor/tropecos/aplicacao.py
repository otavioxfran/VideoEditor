"""Aplicação do plano de tropeços na edição, com reaudição das emendas novas."""
from video_editor import editing
from video_editor.timeline import build_timeline
from video_editor.tropecos import audio, deteccao

ROTULO = 'tropecos'
RESPIRO = 0.10  # s devolvidos numa emenda que ficou atropelada


def _rotulo(tipo):
    return f'{ROTULO}: {tipo}'[:120]


def _intervalos(timeline):
    return {(round(a, 3), round(b, 3)) for a, b in timeline['cuts']}


def _mascarar_voz(jobs, job_id, job):
    db = audio.energia(audio.obter_audio(jobs, job_id, job))
    return audio.mascara_voz(db)


def _protegido(edit, inicio, fim):
    return deteccao.protegido(edit.get('protected', []), inicio, fim)


def aplicar(jobs, job_id, aceitos, voz=None, log=print):
    """Aplica os cortes aceitos e devolve 0,1 s nas emendas novas que ficaram apertadas."""
    edit = jobs.read(job_id, 'edit.json')
    job = jobs.info(job_id)
    antes = _intervalos(build_timeline(job['media']['duration'], edit['cuts'],
                                       job['media'].get('fps')))
    cortes = []
    for item in sorted(aceitos, key=lambda x: x['inicio'], reverse=True):
        tipo = item['tipo']
        texto = item.get('texto', '')
        if tipo == 'palavra segurada' and deteccao.tem_conteudo_especial(texto.split(' (')[0]):
            continue
        if _protegido(edit, item['inicio'], item['fim']):
            continue
        cortes.append((float(item['inicio']), float(item['fim']), tipo))
    revisao_antes = edit['revision']
    for inicio, fim, tipo in cortes:
        revisao = jobs.read(job_id, 'edit.json')['revision']
        editing.mutate(jobs, job_id, dict(
            expected_revision=revisao, action='cut', start=inicio, end=fim,
            suggestion_id=None, segment_ids=None, source_time=None, marker_id=None,
            label=_rotulo(tipo)))
    if not cortes:
        return dict(aplicados=0, respirados=0, revisao_antes=revisao_antes,
                    revisao_depois=revisao_antes, emendas=[])
    job = jobs.info(job_id)
    edit = jobs.read(job_id, 'edit.json')
    timeline = build_timeline(job['media']['duration'], edit['cuts'], job['media'].get('fps'))
    novos = _intervalos(timeline) - antes
    if voz is None:
        voz = _mascarar_voz(jobs, job_id, job)
    respirados, emendas = 0, []
    for emenda in audio.emendas_apertadas(timeline, voz):
        a, b = emenda['fonte']
        if not emenda['apertada']:
            continue
        if (round(a, 3), round(b, 3)) not in novos:
            continue
        inicio = max(0.0, b - RESPIRO)
        if inicio >= b or _protegido(edit, inicio, b):
            continue
        revisao = jobs.read(job_id, 'edit.json')['revision']
        editing.mutate(jobs, job_id, dict(
            expected_revision=revisao, action='restore', start=inicio, end=b,
            suggestion_id=None, segment_ids=None, source_time=None, marker_id=None,
            label=f'{ROTULO}: respiro na emenda'))
        respirados += 1
        emendas.append(dict(fonte=[inicio, b], pausa_antes=emenda['pausa_antes'],
                            pausa_depois=emenda['pausa_depois']))
    return dict(aplicados=len(cortes), respirados=respirados, revisao_antes=revisao_antes,
                revisao_depois=jobs.read(job_id, 'edit.json')['revision'], emendas=emendas)
