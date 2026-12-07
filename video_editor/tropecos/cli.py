"""`cli.py tropecos`: planeja (e, com --aplicar, aplica) a limpeza de tropeços.

O plano fica em `jobs/<id>/editorial/tropecos.json` com o início/fim de cada corte no
bruto, o tipo, o texto e o que a verificação por áudio ouviu antes e depois. A
transcrição literal é cacheada em `editorial/tropecos-literal.json`.
"""
from pathlib import Path

from video_editor import storage
from video_editor.timeline import build_timeline, source_to_output
from video_editor.tropecos import aplicacao, audio, deteccao, verificacao

PLANO = 'editorial/tropecos.json'
LITERAL = 'editorial/tropecos-literal.json'
# Prompt disfluente: puxa o Whisper para transcrever o que foi falado, sem limpar gagueiras.
PROMPT = ("Transcrição literal, palavra por palavra, incluindo hesitações e repetições: "
          "hã, hum, ahn, é, é..., eh, ah, tipo, tipo assim, né, eu eu, a a, ele ele.")


class TropecosErro(ValueError):
    pass


def _referencia(transcript):
    return [(deteccao.norm(w['text']), float(w['start']), float(w['end']))
            for segmento in transcript.get('segments', [])
            for w in segmento.get('words', []) if deteccao.norm(w['text'])]


def _conteudo(transcript):
    """Números e porcentagens da referência: conteúdo que nenhum tropeço pode cortar."""
    return [dict(start=float(w['start']), end=float(w['end']))
            for segmento in transcript.get('segments', [])
            for w in segmento.get('words', []) if deteccao.tem_conteudo_especial(w['text'])]


def _literal(jobs, job_id, caminho, transcritor, modelo, log):
    cache = jobs.path(job_id, LITERAL)
    estado = Path(caminho).stat()
    if cache.is_file():
        dado = jobs.read(job_id, LITERAL)
        if (dado.get('modelo') == modelo and dado.get('prompt') == PROMPT
                and dado.get('audio_size') == estado.st_size
                and dado.get('audio_mtime_ns') == estado.st_mtime_ns):
            return dado.get('palavras', [])
    log(f'Transcrevendo literalmente ({modelo})...')
    palavras = transcritor.transcrever(str(caminho), prompt=PROMPT, vad=True)
    jobs.write(job_id, LITERAL, dict(modelo=modelo, prompt=PROMPT, audio_size=estado.st_size,
                                     audio_mtime_ns=estado.st_mtime_ns, palavras=palavras))
    return palavras


def planejar(jobs, job_id, transcritor, modelo='large-v3-turbo', log=print):
    job = jobs.info(job_id)
    edit = jobs.read(job_id, 'edit.json')
    transcript = jobs.read(job_id, 'transcript.json')
    referencia = _referencia(transcript)
    if not referencia:
        raise TropecosErro('Transcrição sem palavras: não há referência para verificar os cortes.')
    timeline = build_timeline(job['media']['duration'], edit['cuts'], job['media'].get('fps'))
    caminho = audio.caminho_audio(jobs, job_id, job)
    amostras = audio.ler_audio(caminho)
    db = audio.energia(amostras)
    voz = audio.mascara_voz(db)
    literal = _literal(jobs, job_id, caminho, transcritor, modelo, log)
    conteudo = _conteudo(transcript)
    candidatos = deteccao.detectar(literal, referencia, timeline['keeps'], voz,
                                   edit.get('protected', []), conteudo)
    extras = deteccao.extras_literais(literal, referencia)
    propostos, aceitos_intervalos = [], []
    for candidato in candidatos:
        resultado = verificacao.verificar(
            candidato, referencia, amostras, timeline, db, extras, transcritor,
            edit.get('protected', []), conteudo)
        inicio, fim = float(resultado['inicio']), float(resultado['fim'])
        if resultado['aceito'] and any(inicio < b and a < fim for a, b in aceitos_intervalos):
            resultado = dict(resultado, aceito=False,
                             motivo='sobrepõe outro corte já aceito')
        if resultado['aceito']:
            aceitos_intervalos.append((inicio, fim))
        propostos.append(dict(
            inicio=round(inicio, 3), fim=round(fim, 3), tipo=candidato['tipo'],
            texto=candidato['texto'], contexto=candidato['contexto'],
            deteccao=[round(candidato['deteccao'][0], 3), round(candidato['deteccao'][1], 3)],
            final_t=round(source_to_output(timeline, inicio), 2),
            aceito=bool(resultado['aceito']), motivo=resultado['motivo'],
            perdeu=resultado['perdeu'], evidencia=resultado.get('evidencia', []),
            encurtou=bool(resultado.get('encurtou')),
            ouvido_antes=resultado['ouvido_antes'], ouvido_depois=resultado['ouvido_depois']))
    aceitos = [p for p in propostos if p['aceito']]
    plano = dict(schema=1, job_id=job_id, revisao=edit['revision'], modelo=modelo,
                 criado_em=storage.now(), propostos=propostos,
                 resumo=dict(propostos=len(propostos), aceitos=len(aceitos),
                             segundos=round(sum(p['fim'] - p['inicio'] for p in aceitos), 2),
                             protegidos=len(edit.get('protected', []))))
    jobs.write(job_id, PLANO, plano)
    return plano


def _mmss(segundos):
    total = round(max(0.0, float(segundos)) * 10) / 10
    minutos, resto = divmod(total, 60)
    return f'{int(minutos)}:{resto:04.1f}'


def texto_resumo(plano, caminho=None):
    resumo = plano['resumo']
    linhas = [f"Plano de tropeços: {resumo['propostos']} candidato(s), "
              f"{resumo['aceitos']} aceito(s) pela verificação "
              f"({resumo['segundos']:.1f} s a menos)."]
    for numero, item in enumerate(plano['propostos'], 1):
        marca = 'OK' if item['aceito'] else '--'
        detalhe = '' if item['aceito'] else f"  ({item['motivo']})"
        linhas.append(
            f"{marca} {numero:2d}. {_mmss(item['final_t'])}  corta "
            f"{item['fim'] - item['inicio']:.2f}s  [{item['tipo']}]  "
            f"\"{item['texto']}\"{detalhe}")
    if caminho is not None:
        linhas.append(f'Arquivo: {caminho}')
    return '\n'.join(linhas)


def _jobs(args_jobs_dir, jobs):
    if jobs is not None:
        return jobs
    from video_editor.server.app import app
    if args_jobs_dir:
        from video_editor.jobs import Jobs
        return Jobs(Path(args_jobs_dir).resolve(), app.state.jobs.source_dir)
    return app.state.jobs


def executar(job_id, aplicar=False, revisao=None, modelo='large-v3-turbo',
             dispositivo='cuda', jobs_dir=None, jobs=None, transcritor=None, log=print):
    jobs = _jobs(jobs_dir, jobs)
    edit = jobs.read(job_id, 'edit.json')
    if revisao is not None and edit['revision'] != revisao:
        raise TropecosErro(
            f"A edição está na revisão {edit['revision']}, não em {revisao}: "
            f"o plano ficaria desatualizado. Rode `tropecos {job_id}` de novo.")
    caminho_plano = jobs.path(job_id, PLANO)
    if aplicar and caminho_plano.is_file():
        plano = jobs.read(job_id, PLANO)
        if plano.get('revisao') != edit['revision']:
            raise TropecosErro(
                f"O plano é da revisão {plano.get('revisao')} e a edição está na "
                f"{edit['revision']}: rode `tropecos {job_id}` de novo antes de aplicar.")
        log(f'Usando o plano existente: {caminho_plano}')
    else:
        criado = transcritor is None
        if criado:
            transcritor = verificacao.TranscritorWhisper(modelo, dispositivo, log=log)
        try:
            plano = planejar(jobs, job_id, transcritor, modelo=modelo, log=log)
        finally:
            if criado:
                transcritor.fechar()
    log(texto_resumo(plano, caminho_plano))
    if aplicar:
        aceitos = [p for p in plano['propostos'] if p['aceito']]
        resultado = aplicacao.aplicar(jobs, job_id, aceitos, log=log)
        log(f"Aplicados {resultado['aplicados']} corte(s); "
            f"{resultado['respirados']} respiro(s) devolvido(s) nas emendas; "
            f"revisão {resultado['revisao_antes']} -> {resultado['revisao_depois']}.")
    return plano
