"""Aplica o plano de cortes da montagem na edição, com backup do edit anterior."""
import copy

from video_editor import editing
from video_editor.timeline import build_timeline

BACKUP = 'editorial/montagem-edit-anterior.json'
VERBATIM = 'editorial/verbatim.json'


def _mmss(segundos):
    total = round(max(0.0, float(segundos)) * 10) / 10
    minutos, resto = divmod(total, 60)
    return f'{int(minutos)}:{resto:04.1f}'


def _subtrair_protegidos(cortes, protegidos):
    """Tira dos cortes qualquer sobreposição com os trechos `protected` do edit."""
    resultado = []
    for corte in cortes:
        inicio, fim = float(corte['start']), float(corte['end'])
        motivo = corte.get('motivo', 'montagem')
        pedacos = [(inicio, fim)]
        for zona in protegidos:
            p0, p1 = float(zona['start']), float(zona['end'])
            novos = []
            for a, b in pedacos:
                if b <= p0 or a >= p1:
                    novos.append((a, b))
                    continue
                if a < p0:
                    novos.append((a, min(b, p0)))
                if b > p1:
                    novos.append((max(a, p1), b))
            pedacos = novos
        for a, b in pedacos:
            if b > a + 1e-6:
                resultado.append(dict(start=a, end=b, motivo=motivo))
    return sorted(resultado, key=lambda c: (c['start'], c['end']))


def _texto_removido(jobs, job_id, inicio, fim, palavras=None):
    if palavras is None:
        try:
            if jobs.path(job_id, VERBATIM).is_file():
                dado = jobs.read(job_id, VERBATIM)
                palavras = dado.get('palavras', []) if isinstance(dado, dict) else []
        except (OSError, ValueError):
            palavras = []
    itens = []
    for palavra in palavras or ():
        if palavra.get('evento'):
            continue
        meio = (float(palavra.get('s', 0.0)) + float(palavra.get('e', 0.0))) / 2
        if inicio <= meio <= fim:
            itens.append(str(palavra.get('w', '')).strip())
    return ' '.join(item for item in itens if item)


def aplicar(jobs, job_id, cortes, log=print, seco=False):
    """Restaura a mídia inteira e aplica `cortes` como novos cortes da montagem."""
    job = jobs.info(job_id)
    edit = jobs.read(job_id, 'edit.json')
    duracao = float(job['media']['duration'])
    fps = job['media'].get('fps')
    revisao_anterior = edit['revision']
    protegidos = list(edit.get('protected', []))
    efetivos = _subtrair_protegidos(
        [c for c in cortes if float(c.get('end', 0)) > float(c.get('start', 0))],
        protegidos,
    )
    # O áudio pode acabar uns ms antes do vídeo: um resto de 1 quadro no fim quebra o export.
    for corte in efetivos:
        if 0 < duracao - float(corte['end']) < 0.08:
            corte['end'] = duracao

    if seco:
        log(f'Plano de montagem (--seco): {len(efetivos)} corte(s).')
        palavras = None
        for corte in efetivos:
            inicio, fim = float(corte['start']), float(corte['end'])
            texto = _texto_removido(jobs, job_id, inicio, fim, palavras)
            log(f"{_mmss(inicio)}–{_mmss(fim)} {corte['motivo']} · {texto}")
        removidos = sum(float(c['end']) - float(c['start']) for c in efetivos)
        estimada = max(0.0, duracao - removidos)
        log(f'Segundos removidos: {removidos:.2f}; duração final estimada: '
            f'{estimada:.1f} s; nenhuma alteração foi gravada.')
        return dict(cortes=len(efetivos), segundos_removidos=removidos,
                    duracao_final=estimada, revisao_anterior=revisao_anterior,
                    revisao_nova=revisao_anterior, seco=True)

    jobs.write(job_id, BACKUP, copy.deepcopy(edit))

    revisao = jobs.read(job_id, 'edit.json')['revision']
    editing.mutate(jobs, job_id, dict(
        expected_revision=revisao, action='restore', start=0.0, end=duracao,
        suggestion_id=None, segment_ids=None, source_time=None, marker_id=None,
        label='montagem: restaurar mídia',
    ))

    for corte in sorted(efetivos, key=lambda c: float(c['start']), reverse=True):
        revisao = jobs.read(job_id, 'edit.json')['revision']
        editing.mutate(jobs, job_id, dict(
            expected_revision=revisao, action='cut',
            start=float(corte['start']), end=float(corte['end']),
            suggestion_id=None, segment_ids=None, source_time=None, marker_id=None,
            label=f"montagem: {corte.get('motivo', '')}".strip(),
        ))

    final = jobs.read(job_id, 'edit.json')
    timeline = build_timeline(duracao, final['cuts'], fps)
    removidos = sum(float(c['end']) - float(c['start']) for c in efetivos)
    log(f'{len(efetivos)} corte(s) aplicado(s); {removidos:.2f} s removidos; '
        f'duração final estimada: {timeline["duration"]:.1f} s; '
        f'revisão {revisao_anterior} -> {final["revision"]}.')
    return dict(cortes=len(efetivos), segundos_removidos=removidos,
                duracao_final=timeline['duration'],
                revisao_anterior=revisao_anterior,
                revisao_nova=final['revision'], seco=False)
