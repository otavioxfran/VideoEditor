"""On-screen text: Windows OCR at 1 frame per second, and mirrored text while the webcam is full screen."""
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from video_editor.auditoria.fala import norm, numeros

OCR_PS1 = Path(__file__).with_name('ocr.ps1')
FACE_CHEIA = 0.18  # face height / frame height for "webcam in full screen" (as in fase1.camera_cheia)


def ocr_disponivel():
    return shutil.which('powershell.exe') is not None and OCR_PS1.exists()


def rodar_ocr(pasta, saida):
    subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(OCR_PS1),
                    '-Dir', str(pasta), '-Out', str(saida)], check=True, capture_output=True)
    return ler_tsv(saida)


def ler_tsv(path):
    """{second: [lines]} from the TSV written by ocr.ps1 (file name = second)."""
    out = {}
    for linha in Path(path).read_text(encoding='utf-8-sig').splitlines():
        if not linha.strip() or linha.startswith('#'):
            continue
        nome, _, texto = linha.partition('\t')
        try:
            t = int(nome)
        except ValueError:
            continue
        out[t] = [x.strip() for x in texto.split(' | ') if x.strip()]
    return out


def gravar_tsv(path, ocr, cabecalho=''):
    linhas = ([f'# {cabecalho}'] if cabecalho else []) + [f'{t:05d}\t' + ' | '.join(ocr[t]) for t in sorted(ocr)]
    Path(path).write_text('\n'.join(linhas) + '\n', encoding='utf-8')


def extrair_quadros(video, pasta):
    """1 frame per second, full resolution: <pasta>/00000.jpg is second 0."""
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(video), '-vf', 'fps=1', '-q:v', '2',
                    '-start_number', '0', str(Path(pasta) / '%05d.jpg')], check=True)
    return sorted(Path(pasta).glob('*.jpg'))


def segundos_camera_cheia(quadros):
    """Seconds where the face fills the frame (webcam in full screen)."""
    import cv2
    from video_editor.auditoria.frames import MODELO_ROSTO
    if not MODELO_ROSTO.exists():
        return set()
    det = cv2.FaceDetectorYN_create(str(MODELO_ROSTO), '', (320, 180), 0.7)
    cheia = set()
    for q in quadros:
        img = cv2.imread(str(q))
        if img is None:
            continue
        _, faces = det.detect(cv2.resize(img, (320, 180), interpolation=cv2.INTER_AREA))
        if faces is not None and len(faces) and faces[0][3] / 180 >= FACE_CHEIA:
            cheia.add(int(q.stem))
    return cheia


def ler_tela(video, cache=None, cabecalho=''):
    """Normal OCR {s: lines}, mirrored OCR {s: lines} of the full-screen-webcam seconds, and those seconds."""
    if cache and Path(cache['normal']).exists() and Path(cache['espelho']).exists():
        prim = Path(cache['normal']).read_text(encoding='utf-8').splitlines()[:1]
        if prim and prim[0] == f'# {cabecalho}':
            esp = ler_tsv(cache['espelho'])
            cab = Path(cache['espelho']).read_text(encoding='utf-8').splitlines()[:1]
            cheia = {int(x) for x in cab[0].split('cheia=')[-1].split(',') if x.strip().isdigit()} if cab else set(esp)
            return ler_tsv(cache['normal']), esp, cheia
    import cv2
    with tempfile.TemporaryDirectory(prefix='auditoria-ocr-') as tmp:
        tmp = Path(tmp)
        normal, espelho = tmp / 'normal', tmp / 'espelho'
        normal.mkdir()
        espelho.mkdir()
        quadros = extrair_quadros(video, normal)
        cheia = segundos_camera_cheia(quadros)
        for q in quadros:
            if int(q.stem) in cheia:
                cv2.imwrite(str(espelho / q.name), cv2.flip(cv2.imread(str(q)), 1), [cv2.IMWRITE_JPEG_QUALITY, 92])
        ocr = rodar_ocr(normal, tmp / 'normal.tsv')
        esp = rodar_ocr(espelho, tmp / 'espelho.tsv') if cheia else {}
    if cache:
        gravar_tsv(cache['normal'], ocr, cabecalho)
        gravar_tsv(cache['espelho'], esp, f'{cabecalho} cheia=' + ','.join(str(s) for s in sorted(cheia)))
    return ocr, esp, cheia


def _palavras(linhas):
    return [norm(w) for linha in linhas for w in linha.split() if norm(w)]


def trigramas(palavras):
    """Letter trigrams of the video's own Portuguese (transcripts + on-screen text)."""
    c = Counter()
    for w in palavras:
        if w.isalpha():
            w = f'^{w}$'
            c.update(w[i:i + 3] for i in range(len(w) - 2))
    return c


def plausivel(w, modelo, conhecidas=()):
    """Looks like a Portuguese word: known, or made of trigrams the video's Portuguese uses.
    Mirrored text read straight comes out as "sgJot", "dBOB", "ornoO": rare trigrams."""
    if w in conhecidas:
        return True
    x = f'^{w}$'
    g = [x[i:i + 3] for i in range(len(x) - 2)]
    return sum(1 for t in g if modelo[t] >= 2) / len(g) >= 0.8


def texto_espelhado(ocr, espelho, palavras_pt, minimo=3):
    """Seconds whose FLIPPED frame reads as real words that the normal frame does not have.

    Normal text read flipped turns into garbage, so Portuguese words that only exist in the flipped
    frame are text that was mirrored on screen (book, paper, phone or shirt held to the camera).
    Counted per frame: OCR splits a book cover into short lines ("Como fazer / amigos e / ...").
    The words of the cover need not be spoken in the video: plausibility comes from letter trigrams."""
    modelo, conhecidas = trigramas(palavras_pt), set(palavras_pt)
    achados = []
    for t in sorted(espelho):
        normal = set(_palavras(ocr.get(t, [])))
        ws = [w for w in _palavras(espelho[t]) if len(w) >= 3]
        novas = [w for w in ws if w.isalpha() and w not in normal and plausivel(w, modelo, conhecidas)]
        if len(novas) >= minimo and len(novas) >= 0.5 * len(ws):
            achados.append(dict(t=t, texto=' / '.join(espelho[t])))
    return agrupar(achados)


def agrupar(achados, folga=4):
    """Consecutive seconds (gaps up to `folga` s, OCR misses frames) become one stretch with its unique lines."""
    grupos = []
    for a in achados:
        if not (grupos and a['t'] - grupos[-1]['fim'] <= folga):
            grupos.append(dict(t=a['t'], fim=a['t'], textos=[]))
        g = grupos[-1]
        g['fim'] = a['t']
        g['textos'] += [x for x in a['texto'].split(' / ') if x not in g['textos']]
    return grupos


def numeros_novos(ocr, memoria=5):
    """(value, second, text) of every number in the moment it APPEARS on screen (not seen in the last
    `memoria` s): a card coming in, not the same mind map staying still."""
    vistos, out = {}, []
    for t in sorted(ocr):
        for v, _, txt in numeros([(linha, t) for linha in ocr[t]]):
            chave = round(v, 4)
            if t - vistos.get(chave, -999) > memoria:
                linha = next((x for x in ocr[t] if txt.split()[0] in x), txt)
                out.append((v, t, linha))
            vistos[chave] = t
    return out

