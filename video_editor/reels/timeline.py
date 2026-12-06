"""Window/cut arithmetic and transcript words on the reel's own timeline."""
from .spec import ReelError

MIN_PIECE = 0.2


def split_windows(windows, cuts, min_duration=MIN_PIECE):
    """Pieces of each window that stay outside the edit's cuts, in window order."""
    pedacos = []
    for inicio, fim in windows:
        a, b = float(inicio), float(fim)
        partes = [(a, b)]
        for corte in cuts:
            try:
                c_inicio, c_fim = float(corte['start']), float(corte['end'])
            except (KeyError, TypeError, ValueError):
                continue
            if c_fim <= c_inicio:
                continue
            novas = []
            for parte_inicio, parte_fim in partes:
                if c_fim <= parte_inicio or c_inicio >= parte_fim:
                    novas.append((parte_inicio, parte_fim))
                    continue
                if c_inicio > parte_inicio:
                    novas.append((parte_inicio, c_inicio))
                if c_fim < parte_fim:
                    novas.append((c_fim, parte_fim))
            partes = novas
        pedacos.extend(
            (parte_inicio, parte_fim)
            for parte_inicio, parte_fim in partes
            if parte_fim - parte_inicio >= min_duration
        )
    if not pedacos:
        raise ReelError('as janelas ficaram vazias depois de aplicar os cortes do edit.json')
    return pedacos


def total_duration(pieces):
    return sum(fim - inicio for inicio, fim in pieces)


def collect_words(transcript, pieces, tolerance=0.05):
    """Transcript words inside the pieces, re-timed after the cuts.

    A word that starts or ends slightly outside the piece is clipped, exactly like the
    prototype; words living only in a cut are discarded.
    """
    palavras = []
    acumulado = 0.0
    for inicio, fim in pieces:
        for segmento in transcript.get('segments') or []:
            for palavra in segmento.get('words') or []:
                try:
                    p_inicio = float(palavra['start'])
                    p_fim = float(palavra['end'])
                    texto = str(palavra.get('text') or '').strip()
                except (KeyError, TypeError, ValueError):
                    continue
                if not texto or p_fim <= p_inicio:
                    continue
                if p_inicio >= inicio - tolerance and p_fim <= fim + tolerance:
                    palavras.append(dict(
                        t=texto,
                        s=acumulado + max(p_inicio, inicio) - inicio,
                        e=acumulado + min(p_fim, fim) - inicio,
                    ))
        acumulado += fim - inicio
    return palavras
