"""Finds what a final video was made from: job, export snapshot (timeline) and hook offset.

The final is `<hook> + <export>` (the export tail goes in as a copy), so
`offset = final duration - export duration` maps every export time to final time.
Read-only: nothing under jobs/ is written.
"""
import ast
import json
import os
import subprocess
from pathlib import Path

from video_editor.timeline import build_timeline

REPO = Path(__file__).resolve().parents[2]
FINAIS = Path(os.environ.get('VIDEO_EDITOR_FINAIS', Path.home() / 'Videos' / 'Editados' / 'v2'))
MAX_GANCHO = 30.0  # s: longest hook (+card) accepted in front of the export


class AuditoriaErro(RuntimeError):
    pass


def duracao(video):
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0',
                          str(video)], capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def info_video(video):
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                          'stream=width,height,r_frame_rate', '-of', 'json', str(video)],
                         capture_output=True, text=True, check=True).stdout
    s = json.loads(out)['streams'][0]
    a, b = s['r_frame_rate'].split('/')
    return dict(width=int(s['width']), height=int(s['height']), fps=float(a) / float(b), duration=duracao(video))


def mapa_privado(repo=REPO):
    """name -> job_id from an optional local map (`private/`, never published), parsed, never imported."""
    mapa = {}
    for arquivo, var in (('fase1.py', 'VIDEOS'), ('gancho.py', 'GANCHOS')):
        path = repo / 'private' / 'fase1' / arquivo
        if not path.exists():
            continue
        try:
            arvore = ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError:
            continue
        for no in arvore.body:
            if isinstance(no, ast.Assign) and any(getattr(t, 'id', None) == var for t in no.targets):
                try:
                    valor = ast.literal_eval(no.value)
                except ValueError:
                    continue
                for nome, v in valor.items():
                    mapa.setdefault(nome, v[0] if isinstance(v, (tuple, list)) else v)
    return mapa


def exports_completos(job_dir):
    """(completed_at, export_id, snapshot) of every complete export, newest first."""
    lista = []
    for exp in (Path(job_dir) / 'exports').glob('*/export.json'):
        snap = exp.with_name('snapshot.json')
        try:
            meta = json.loads(exp.read_text(encoding='utf-8'))
            if meta.get('state') != 'complete' or not snap.exists():
                continue
            lista.append((meta.get('completed_at') or '', exp.parent.name, json.loads(snap.read_text(encoding='utf-8'))))
        except (OSError, ValueError):
            continue
    return sorted(lista, key=lambda x: x[0], reverse=True)


def casar_export(job_dir, dur_final):
    """Newest complete export whose length fits in the final with a hook of 0..MAX_GANCHO s."""
    for _, export_id, snap in exports_completos(job_dir):
        off = dur_final - float(snap['timeline']['duration'])
        if -0.25 <= off <= MAX_GANCHO:
            return export_id, snap, max(off, 0.0)
    return None


def _resolver_export_e_offset(job_dir, dur_final, meta, edit):
    avisos = []
    casado = casar_export(job_dir, dur_final)
    if casado:
        export_id, snap, off = casado
        timeline, revisao = snap['timeline'], snap.get('revision')
        if edit and edit.get('revision') != revisao:
            avisos.append(f'o final veio do export da revisão {revisao}; o edit.json já está na {edit.get("revision")}')
        return export_id, revisao, timeline, off, avisos
    export_id, revisao = None, edit.get('revision')
    timeline = build_timeline(meta['media']['duration'], edit.get('cuts', []), meta['media'].get('fps'))
    off = min(max(dur_final - timeline['duration'], 0.0), MAX_GANCHO)
    avisos.append('nenhum export completo casa com a duração do final: usei o edit.json atual (tempos podem estar deslocados)')
    return export_id, revisao, timeline, off, avisos


def calcular_offset(job_dir, final_video):
    """Calcula export_id, offset de gancho e duração para um vídeo final."""
    job_dir = Path(job_dir)
    if not (job_dir / 'job.json').exists():
        raise AuditoriaErro(f'Job não encontrado: {job_dir.name}')
    final_video = Path(final_video)
    if not final_video.exists():
        raise AuditoriaErro(f'Vídeo final não encontrado: {final_video}')
    dur = duracao(final_video)
    meta = json.loads((job_dir / 'job.json').read_text(encoding='utf-8'))
    edit = json.loads((job_dir / 'edit.json').read_text(encoding='utf-8')) if (job_dir / 'edit.json').exists() else {}
    export_id, revisao, timeline, off, avisos = _resolver_export_e_offset(job_dir, dur, meta, edit)
    return dict(export_id=export_id, revisao=revisao, timeline=timeline, offset=off, duracao=dur, avisos=avisos)


def resolver(alvo, jobs_dir=None, finais=None, video=None, job=None):
    jobs_dir = Path(jobs_dir or REPO / 'jobs')
    finais = Path(finais or FINAIS)
    avisos = []
    if not job and (jobs_dir / alvo / 'job.json').exists():
        job, nome = alvo, None
    else:
        nome = alvo
    if video:
        video = Path(video)
        nome = nome or video.stem.removesuffix('-final')
    elif nome:
        video = finais / f'{nome}-final.mp4'
    else:
        raise AuditoriaErro('Com um job_id, informe o vídeo final com --video.')
    if not video.exists():
        raise AuditoriaErro(f'Vídeo final não encontrado: {video}')
    dur = duracao(video)
    if not job:
        job = mapa_privado().get(nome)
    if not job:  # last resort: the only job with an export that fits this final
        achados = [d.name for d in jobs_dir.iterdir() if (d / 'job.json').exists() and casar_export(d, dur)]
        if len(achados) != 1:
            raise AuditoriaErro(f'Não sei qual job gerou "{nome}" ({len(achados)} candidatos). Use --job.')
        job = achados[0]
        avisos.append(f'job deduzido pela duração do export ({job})')
    job_dir = jobs_dir / job
    if not (job_dir / 'job.json').exists():
        raise AuditoriaErro(f'Job não encontrado: {job}')
    meta = json.loads((job_dir / 'job.json').read_text(encoding='utf-8'))
    edit = json.loads((job_dir / 'edit.json').read_text(encoding='utf-8')) if (job_dir / 'edit.json').exists() else {}
    export_id, revisao, timeline, off, extra_avisos = _resolver_export_e_offset(job_dir, dur, meta, edit)
    avisos.extend(extra_avisos)
    wav = job_dir / 'audio' / 'extracted_16k.wav'
    return dict(nome=nome, video=video, job_id=job, job_dir=job_dir, export_id=export_id, revisao=revisao,
                timeline=timeline, offset=off, duracao=dur, fonte=meta['source']['path'],
                audio_fonte=wav if wav.exists() else Path(meta['source']['path']),
                transcript=job_dir / 'transcript.json', avisos=avisos)
