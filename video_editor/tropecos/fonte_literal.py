"""De onde vem a transcrição literal: CrisperWhisper (VE-T17) ou Whisper.

O CrisperWhisper escreve `editorial/verbatim.json` com as palavras no relógio da
mídia de origem, incluindo `corte` (palavra interrompida, termina em `-`) e `evento`
(risada, ruído). Quando o pacote `video_editor.verbatim` não existe ou responde
`VerbatimIndisponivel`, o plano cai para o Whisper no áudio extraído, com cache em
`editorial/tropecos-literal.json`.
"""
from pathlib import Path

VERBATIM = 'editorial/verbatim.json'
LITERAL = 'editorial/tropecos-literal.json'
# Prompt disfluente: puxa o Whisper para transcrever o que foi falado, sem limpar gagueiras.
PROMPT = ("Transcrição literal, palavra por palavra, incluindo hesitações e repetições: "
          "hã, hum, ahn, é, é..., eh, ah, tipo, tipo assim, né, eu eu, a a, ele ele.")


def _modulo_verbatim():
    try:
        from video_editor.verbatim import garantir, VerbatimIndisponivel
    except ImportError:
        return None
    return garantir, VerbatimIndisponivel


def literal_whisper(jobs, job_id, caminho, transcritor, modelo, log=print):
    """Transcrição literal pelo Whisper, cacheada pelo modelo e pela marca do áudio."""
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


def _palavras_verbatim(dado):
    """Formato do `verbatim.json` -> palavras do detector (eventos ficam de fora)."""
    palavras = []
    for w in dado.get('palavras', []):
        if w.get('evento') or not w.get('w'):
            continue
        palavras.append(dict(
            w=w['w'], s=float(w['s']), e=float(w['e']),
            corte=bool(w.get('corte')) or str(w['w']).rstrip().endswith('-'),
            evento=False))
    return palavras


def obter_literal(jobs, job_id, caminho_audio, transcritor, modelo, log=print):
    """Devolve `{"fonte": "crisperwhisper" | "whisper", "palavras": [...]}`.

    O CrisperWhisper é tentado primeiro; qualquer indisponibilidade cai no Whisper, e
    o `log` em português diz qual fonte foi usada (e por quê, quando houve queda).
    """
    modulo = _modulo_verbatim()
    if modulo is None:
        log('Transcrição literal: Whisper (módulo verbatim ausente).')
    else:
        garantir, indisponivel = modulo
        try:
            garantir(jobs, job_id)
            palavras = _palavras_verbatim(jobs.read(job_id, VERBATIM))
            if not palavras:
                raise ValueError('verbatim.json sem palavras de fala')
        except indisponivel as erro:
            log(f'Transcrição literal: Whisper (CrisperWhisper indisponível: {erro}).')
        except (OSError, KeyError, TypeError, ValueError) as erro:
            log(f'Transcrição literal: Whisper (verbatim.json inutilizável: {erro}).')
        else:
            log('Transcrição literal: CrisperWhisper (editorial/verbatim.json).')
            return dict(fonte='crisperwhisper', palavras=palavras)
    return dict(fonte='whisper', palavras=literal_whisper(
        jobs, job_id, caminho_audio, transcritor, modelo, log))
