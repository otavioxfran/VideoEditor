"""`cli.py auditar`: runs every check on a final video and writes `<name>-auditoria.md`.

Writes only into the report folder (default `<video folder>/auditoria/`): the report and the caches it
reuses on the next run (final transcription and OCR, keyed by the video's size and date).
"""
import json
import time
from datetime import datetime
from pathlib import Path

from video_editor.auditoria import emendas as em
from video_editor.auditoria import efeitos, fala, frames, relatorio, tela, triagem
from video_editor.auditoria.resolver import info_video, resolver
from video_editor import verbatim
from video_editor.observabilidade import etapa
from video_editor.timeline import digest


def assinatura(video):
    st = Path(video).stat()
    return f'{Path(video).name} {st.st_size} {st.st_mtime_ns}'


def _fala_cache(path, sig, au=None, motor=None, video=None):
    motor = motor or fala.MODELO
    if path.exists():
        dado = json.loads(path.read_text(encoding='utf-8'))
        if dado.get('assinatura') == sig and dado.get('modelo') == motor:
            return dado
    if motor.startswith('crisper-'):
        dado = fala.transcrever_crisper(video, modelo=motor.split('-', 1)[1])
    else:
        dado = fala.transcrever(au, modelo=motor)
    dado['assinatura'] = sig
    path.write_text(json.dumps(dado, ensure_ascii=False), encoding='utf-8')
    return dado


def _plano_enquadramento(r):
    """Escala antes/depois de cada emenda, lida do export; nunca recalcula a detecção de rosto."""
    export_id = r.get('export_id')
    if not export_id:
        return {}, triagem.ESCALA_PUNCH
    snap_path = r['job_dir'] / 'exports' / str(export_id) / 'snapshot.json'
    try:
        snap = json.loads(snap_path.read_text(encoding='utf-8'))
        punch = ((snap.get('config') or {}).get('punch_in') or {})
        escala = float(punch.get('scale') or triagem.ESCALA_PUNCH)
        if not punch.get('enabled') or escala <= 1:
            return {}, escala
        from video_editor.analysis import framing
        cenas = None
        if punch.get('scene_aware'):
            cache = r['job_dir'] / framing.CACHE_PATH
            dado = json.loads(cache.read_text(encoding='utf-8'))
            if (dado.get('state') != 'ok' or dado.get('key') != framing._cache_key(snap['source'])
                    or not isinstance(dado.get('samples'), list)):
                return {}, escala
            cenas = framing.classify(dado['samples'], snap['timeline']['keeps'])
        escalas = framing.plan(snap['timeline'], snap.get('transcript') or dict(segments=[]), punch, cenas)
        return triagem.plano_do_export(snap['timeline'], r['offset'], escalas), escala
    except (OSError, ValueError, KeyError, TypeError):
        return {}, triagem.ESCALA_PUNCH


def _referencia(r):
    if not r['transcript'].exists():
        return []
    try:
        return [dict(w=texto, s=inicio, e=fim) for texto, inicio, fim in em.palavras_transcript(r['transcript'])]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _gestos_na_gravacao(r, log):
    """Sinais de rosto e gesto na gravação do job (cache em `visual/gestos.json`)."""
    from video_editor.visao import sinais
    job = json.loads((Path(r['job_dir']) / 'job.json').read_text(encoding='utf-8'))
    return sinais.analisar(r['fonte'], digest(job['source']),
                           cache_path=Path(r['job_dir']) / sinais.CACHE_PATH, log=log)


# Short head turns and quick moves are how anyone talks; only a long one, or one that lands on
# an unfinished sentence (the vision step's cut suggestion), is worth the creator's time.
GESTO_LONGO = 1.5
GESTOS_DE_FALA = ('movimento brusco', 'cabeça virada')


def _sugestoes_de_gesto(job_dir):
    try:
        dados = json.loads((Path(job_dir) / 'editorial' / 'gestos.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [(float(s['inicio']), float(s['fim'])) for s in dados.get('sugestoes') or []
            if s.get('inicio') is not None and s.get('fim') is not None]


def gestos_no_final(trechos, timeline, offset, sugestoes=()):
    """Trechos com sinal trazidos para o tempo do FINAL e já triados.

    Um gesto cujo meio cai num trecho cortado pela edição não aparece no final. O
    trecho é aparado nos limites do keep; o que sobra é descartado quando o criador
    não estava em cena câmera ou quando dura menos que o gesto mínimo.
    """
    from video_editor.visao import sinais
    itens = []
    for trecho in trechos or ():
        meio = (float(trecho['inicio']) + float(trecho['fim'])) / 2
        keep = next((k for k in timeline.get('keeps', [])
                     if float(k['source_start']) <= meio < float(k['source_end'])), None)
        if keep is None:
            continue
        inicio = max(float(trecho['inicio']), float(keep['source_start']))
        fim = min(float(trecho['fim']), float(keep['source_end']))
        if fim - inicio < .05:
            continue
        item = dict(
            t=round(float(keep['output_start']) + inicio - float(keep['source_start'])
                    + float(offset), 2),
            tipo=trecho['tipo'], dur=round(fim - inicio, 2),
            detalhe=trecho.get('detalhe', ''), camera=bool(trecho.get('camera')))
        if not item['camera']:
            item['status'], item['motivo'] = triagem.DESCARTADO, 'fora de cena câmera'
        elif item['dur'] < sinais.MIN_GESTO:
            item['status'] = triagem.DESCARTADO
            item['motivo'] = f"gesto mais curto que o mínimo ({sinais.MIN_GESTO:.1f} s)".replace('.', ',')
        elif any(a < fim and inicio < b for a, b in sugestoes):
            item['status'], item['motivo'] = triagem.CONFIRMADO, 'coincide com frase sem fim (sugestão de corte)'
        elif item['dur'] >= GESTO_LONGO or item['tipo'] not in GESTOS_DE_FALA:
            item['status'], item['motivo'] = triagem.CONFIRMADO, 'gesto longo do criador em cena câmera'
        else:
            item['status'] = triagem.DESCARTADO
            item['motivo'] = f'gesto curto (< {GESTO_LONGO:.1f} s) no meio da fala'.replace('.', ',')
        itens.append(item)
    return sorted(itens, key=lambda item: item['t'])


def _contexto_triagem(r, info, d, ws, voz, falados, t_emendas):
    planos, escala = _plano_enquadramento(r)
    tempos = [a['t'] for a in d.get('alarmes_visuais') or [] if a.get('tipo') == 'pulo de rosto']
    # só mede o rosto nas emendas que o plano do export não explica
    tempos = [t for t in tempos
              if not any(abs(float(k) - round(float(t), 2)) <= triagem.TOLERANCIA_STATUS for k in planos)]
    rostos = {}
    if tempos and 'frames' not in d.get('pulado', {}):
        try:
            rostos = triagem.medir_rostos(r['video'], tempos, info['fps'])
        except Exception:  # medição do rosto é só uma ajuda: nunca derruba a auditoria
            rostos = {}
    return dict(timeline=r['timeline'], offset=r['offset'], emendas=t_emendas,
                gravacao=triagem.ler_verbatim(r['job_dir'] / 'editorial' / 'verbatim.json'),
                referencia=_referencia(r), palavras_final=ws, voz=voz, hop=em.HOP,
                falados=falados, planos=planos, rostos=rostos, escala_punch_in=escala)


def auditar(alvo, out=None, video=None, job=None, pular=(), tiras=False, log=print, jobs_dir=None, finais=None):
    inicio = time.time()
    r = resolver(alvo, jobs_dir=jobs_dir, finais=finais, video=video, job=job)
    out = Path(out) if out else r['video'].parent / 'auditoria'
    out.mkdir(parents=True, exist_ok=True)
    metricas = dict(job_id=r['job_id'], _diretorio=out)
    info = info_video(r['video'])
    sig = assinatura(r['video'])
    d = dict(resolvido=r, pulado={})
    log(f"auditando {r['nome']}: job {r['job_id']}, revisão {r['revisao']}, gancho {r['offset']:.2f} s")
    for aviso in r['avisos']:
        log(f'  aviso: {aviso}')
    tl, off = r['timeline'], r['offset']
    t_emendas = [k['output_start'] + off for k in tl['keeps'][1:]]
    tr, ws, voz, falados = None, [], None, []

    visuais = []
    if 'frames' in pular and 'visual' in pular:
        d['pulado']['frames'] = 'pulado (--pular frames visual)'
    if 'frames' not in pular:
        log('  frames: decodificando todos os quadros...')
        with etapa('frames', **metricas):
            visuais += frames.medir(r['video'], info)['alarmes']
    if 'visual' not in pular:
        log(f'  emendas visuais: {len(t_emendas)} emendas...')
        with etapa('emendas visuais', **metricas):
            visuais += frames.emendas_visuais(r['video'], tl, off, info['fps'],
                                              out / f"{r['nome']}-emendas" if tiras else None)
    d['alarmes_visuais'] = sorted(visuais, key=lambda a: a['t'])

    if 'gestos' in pular:
        d['pulado']['gestos'] = 'pulado (--pular gestos)'
    else:
        log('  gestos: sinais de rosto e gesto na gravação (4 qps)...')
        try:
            with etapa('gestos', **metricas):
                valor_gestos = _gestos_na_gravacao(r, log)
            d['gestos'] = gestos_no_final(valor_gestos.get('trechos'), tl, off,
                                          sugestoes=_sugestoes_de_gesto(r['job_dir']))
            if valor_gestos.get('state') != 'ok':
                d['pulado']['gestos'] = (f"não rodou ({valor_gestos.get('reason') or 'sem quadros'})")
            log(f"  gestos: {len(d['gestos'])} trecho(s) com sinal")
        except Exception as erro:  # a visão é uma ajuda: nunca derruba a auditoria
            d['pulado']['gestos'] = f'não foi possível medir os gestos ({erro})'

    if 'emendas' in pular:
        d['pulado']['emendas'] = 'pulado (--pular emendas)'
    else:
        log('  emendas: energia do áudio original...')
        with etapa('emendas', **metricas):
            voz_fonte = em.mascara_voz(em.energia(em.audio_mono(r['audio_fonte'])))
            d['emendas'] = em.analisar_emendas(voz_fonte, tl, off)

    falados = []
    if 'fala' in pular:
        d['pulado']['fala'] = 'pulado (--pular fala)'
    else:
        with etapa('fala', **metricas):
            au = em.audio_mono(r['video'])
            if verbatim.disponivel():
                motor = 'crisper-turbo'
                log('  fala: transcrevendo o final (CrisperWhisper literal)...')
                try:
                    tr = _fala_cache(out / f"{r['nome']}-fala.json", sig, au, motor=motor,
                                     video=r['video'])
                except verbatim.VerbatimIndisponivel as erro:
                    log(f'  fala: CrisperWhisper indisponível ({erro}); usando o Whisper')
                else:
                    d['transcritor'] = (f'CrisperWhisper (modelo {motor.split("-", 1)[1]}, '
                                        'transcrição literal)')
            if 'transcritor' not in d:
                log(f'  fala: transcrevendo o final (Whisper {fala.MODELO})...')
                tr = _fala_cache(out / f"{r['nome']}-fala.json", sig, au, motor=fala.MODELO)
                d['transcritor'] = f'Whisper {fala.MODELO}'
        ws = tr['palavras']
        d['tropecos'] = fala.tropecos(ws)
        d['frases_repetidas'] = fala.frases_repetidas(ws)
        d['fragmentos'] = fala.fragmentos(tr['segmentos'], t_emendas)
        voz = em.mascara_voz(em.energia(au))
        sons = fala.voz_sem_palavra(voz, ws)
        d['sons_sem_palavra'] = [dict(s, emenda=e) for s in sons
                                 for e in [min(t_emendas, key=lambda x: abs(x - s['t']), default=None)]
                                 if e is not None and s['t'] - 1.0 <= e <= s['t'] + s['dur'] + 1.0]
        d['sons_sem_palavra_inteiro'] = fala.voz_sem_palavra_inteiro(voz, ws)
        falados = fala.numeros([(w['w'], w['s']) for w in ws])

    if 'ocr' in pular or not tela.ocr_disponivel():
        motivo = 'pulado (--pular ocr)' if 'ocr' in pular else 'OCR do Windows indisponível (precisa do powershell.exe)'
        d['pulado']['numeros'] = d['pulado']['espelho'] = motivo
    else:
        log('  tela: OCR do Windows, 1 quadro por segundo...')
        with etapa('ocr', **metricas):
            ocr, esp, cheia = tela.ler_tela(r['video'], cache=dict(normal=out / f"{r['nome']}-ocr.tsv",
                                                                   espelho=out / f"{r['nome']}-ocr-espelho.tsv"),
                                            cabecalho=sig)
        # the video's own Portuguese: what is said (final and reference) and what is on screen
        pt = [fala.norm(w) for linhas in ocr.values() for linha in linhas for w in linha.split()]
        if r['transcript'].exists():
            pt += [fala.norm(w) for w, _, _ in em.palavras_transcript(r['transcript'])]
        if 'fala' in pular:
            d['pulado']['numeros'] = 'precisa da transcrição do final (--pular fala)'
        else:
            d['numeros'] = fala.comparar_numeros(tela.numeros_novos(ocr), falados)
            pt += [fala.norm(w['w']) for w in tr['palavras']]
        d['espelhado'] = tela.texto_espelhado(ocr, esp, pt)
        log(f'  tela: {len(ocr)} quadros lidos, {len(cheia)} com webcam em tela cheia')

    if 'removida' in pular:
        d['pulado']['removida'] = 'pulado (--pular removida)'
    elif r['transcript'].exists():
        with etapa('fala removida', **metricas):
            d['fala_removida'] = em.fala_removida(em.palavras_transcript(r['transcript']), tl, off)
    else:
        d['pulado']['removida'] = 'job sem transcript.json'

    if 'efeitos' in pular:
        d['pulado']['efeitos'] = 'pulado (--pular efeitos)'
    else:
        with etapa('efeitos', **metricas):
            d['efeitos'] = efeitos.auditar(r['video'], nome=r['nome'])

    d['gerado_em'] = datetime.now().strftime('%Y-%m-%d %H:%M')
    d['segundos'] = time.time() - inicio
    log('  triagem: conferindo os alertas na gravação e no plano do export...')
    try:
        ctx = _contexto_triagem(r, info, d, ws, voz, falados, t_emendas)
        d['triagem'] = triagem.marcar(d, ctx, log=log)
    except Exception as erro:  # a triagem é uma ajuda: nunca derruba a auditoria
        log(f'  triagem: não foi possível conferir os alertas ({erro}); todos ficam para revisão')
        d['triagem'] = triagem.degradar(d, motivo=f'triagem não rodou ({erro})')
    destino = out / f"{r['nome']}-auditoria.md"
    destino.write_text(relatorio.montar(d), encoding='utf-8')
    itens = out / f"{r['nome']}-auditoria.json"
    itens.write_text(json.dumps(triagem.itens_para_json(d, dict(
        versao=1, nome=r['nome'], job_id=r['job_id'], export_id=r.get('export_id'),
        revisao=r.get('revisao'), video=str(r['video']), duracao=r['duracao'],
        offset=r['offset'], transcritor=d.get('transcritor'), gerado_em=d['gerado_em'],
    )), ensure_ascii=False, indent=2), encoding='utf-8')
    log(f'relatório: {destino}')
    return destino
