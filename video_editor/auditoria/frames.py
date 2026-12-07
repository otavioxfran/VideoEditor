"""Frame-by-frame alarms: flash, frozen picture, black, frozen webcam; and a look at every join.

One decode of EVERY frame (small, gray): the whole picture and the webcam square come out of the same pass.
"""
import subprocess
from pathlib import Path

import numpy as np

# Webcam square in the 1920x1080 layout (top-right corner; also covers the face in full screen).
WEBCAM = (1456, 48, 408, 232)
DW, DH = 480, 270  # decode size (1/4 of 1080p)
SALTO = 12.0  # mean gray diff that counts as a picture jump (160x90)
CONGELADO_DIFF, CONGELADO_MIN = 0.05, 0.5
WEBCAM_DIFF, WEBCAM_MIN = 0.15, 0.3
PRETO_LUMA = 8.0
MODELO_ROSTO = Path(__file__).resolve().parents[2] / 'config' / 'models' / 'face_detection_yunet_2023mar.onnx'


def _webcam_box():
    """The square in decode coordinates (the layout is defined on 1080p; the decode is always 480x270)."""
    x, y, w, h = WEBCAM
    sx, sy = DW / 1920, DH / 1080
    return int(x * sx), int(y * sy), max(int(w * sx), 4), max(int(h * sy), 4)


def series(video):
    """Per frame: mean luma (picture, webcam square), diff (picture, webcam square), flash candidates."""
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-i', str(video),
           '-vf', f'scale={DW}:{DH}:flags=area,format=gray', '-f', 'rawvideo', '-']
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    tam = DW * DH
    bx, by, bw, bh = _webcam_box()
    luma, lw, d1, dw, flashes = [], [], [], [], []
    ant = ant_w = None
    pendentes = []  # (frame of the jump, picture before it, jump size)
    idx = 0
    try:
        while True:
            buf = p.stdout.read(tam * 240)
            if not buf:
                break
            bloco = np.frombuffer(buf[: len(buf) // tam * tam], np.uint8).reshape(-1, DH, DW)
            for f in bloco:
                f = f.astype(np.float32)
                g = f.reshape(90, 3, 160, 3).mean(axis=(1, 3))
                w = f[by:by + bh, bx:bx + bw]
                luma.append(float(g.mean()))
                lw.append(float(w.mean()))
                d = float(np.abs(g - ant).mean()) if ant is not None else 0.0
                d1.append(d)
                dw.append(float(np.abs(w - ant_w).mean()) if ant_w is not None else 99.0)
                vivos = []
                for i0, ref, tam_salto in pendentes:
                    k = idx - i0
                    if float(np.abs(g - ref).mean()) < tam_salto * 0.3:
                        flashes.append((i0, k, tam_salto))
                    elif k < 3:
                        vivos.append((i0, ref, tam_salto))
                pendentes = vivos
                if d > SALTO and ant is not None:
                    pendentes.append((idx, ant, d))
                ant, ant_w = g, w
                idx += 1
    finally:
        p.stdout.close()
        p.wait()
    return np.array(luma), np.array(lw), np.array(d1), np.array(dw), flashes


def _runs(mascara, fps, minimo):
    """(first frame, length in s) of every run of True of at least `minimo` s."""
    out, i, n = [], 0, len(mascara)
    while i < n:
        if mascara[i]:
            j = i
            while j < n and mascara[j]:
                j += 1
            if (j - i) / fps >= minimo:
                out.append((i, (j - i) / fps))
            i = j
        else:
            i += 1
    return out


def alarmes(luma, lw, d1, dw, flashes, fps):
    """The webcam never stays still, so "frozen" needs the webcam square still too: a mind map that does
    not move while the small webcam talks is normal. Black needs the webcam square dark too (the mind map
    has a black background)."""
    t = lambda i: round(i / fps, 3)  # noqa: E731
    achados = [dict(tipo='flash', t=t(i0), detalhe=f'{k} quadro(s), salto {sz:.0f}') for i0, k, sz in flashes]
    cam_parada = dw < WEBCAM_DIFF
    congelados = []
    for i, dur in _runs((d1 < CONGELADO_DIFF) & cam_parada, fps, CONGELADO_MIN):
        if i == 0:
            continue
        congelados.append((i, i + dur * fps))
        achados.append(dict(tipo='imagem congelada', t=t(i), dur=round(dur, 2),
                            detalhe='quadro inteiro parado, webcam inclusive'))
    for i, dur in _runs(cam_parada, fps, WEBCAM_MIN):
        if i == 0 or any(a - 1 <= i and i + dur * fps <= b + 1 for a, b in congelados):
            continue
        achados.append(dict(tipo='webcam parada', t=t(i), dur=round(dur, 2), detalhe='a webcam parou e o resto não'))
    for i, dur in _runs((luma < PRETO_LUMA) & (lw < PRETO_LUMA), fps, 1 / fps):
        if i / fps > 1.0:
            achados.append(dict(tipo='preto', t=t(i), dur=round(dur, 2), detalhe=''))
    return sorted(achados, key=lambda a: a['t'])


def medir(video, info):
    luma, lw, d1, dw, flashes = series(video)
    return dict(frames=len(luma), alarmes=alarmes(luma, lw, d1, dw, flashes, info['fps']))


# ---- joins (±6 frames) ----

def _quadros(video, t, fps, n=12, w=480, h=270):
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-ss', f'{max(t - 6 / fps, 0):.4f}', '-i', str(video),
           '-frames:v', str(n), '-vf', f'scale={w}:{h}', '-pix_fmt', 'bgr24', '-f', 'rawvideo', '-']
    raw = subprocess.run(cmd, capture_output=True).stdout
    k = len(raw) // (w * h * 3)
    return np.frombuffer(raw[: k * w * h * 3], np.uint8).reshape(k, h, w, 3)


def emendas_visuais(video, timeline, offset, fps, pasta_tiras=None):
    """Face jump and short keeps at every join; optional strips of the 6 frames before/after."""
    import cv2
    keeps = timeline['keeps']
    det = cv2.FaceDetectorYN_create(str(MODELO_ROSTO), '', (480, 270), 0.6) if MODELO_ROSTO.exists() else None

    def rosto(img):
        if det is None:
            return None
        _, f = det.detect(img)
        if f is None or not len(f):
            return None
        x, y, w, h = f[0][:4]
        return (x + w / 2) / 480, (y + h / 2) / 270, h / 270

    if pasta_tiras:
        Path(pasta_tiras).mkdir(parents=True, exist_ok=True)
    achados = []
    for i, k in enumerate(keeps[1:], 1):
        t = k['output_start'] + offset
        dur_ant = keeps[i - 1]['output_end'] - keeps[i - 1]['output_start']
        if dur_ant < 0.25:
            achados.append(dict(tipo='trecho curtíssimo', t=round(keeps[i - 1]['output_start'] + offset, 2),
                                dur=round(dur_ant, 2), detalhe='keep < 0,25 s entre duas emendas (pisca)'))
        q = _quadros(video, t, fps)
        if len(q) < 12:
            continue
        antes, depois = q[5], q[6]
        ra, rd = rosto(antes), rosto(depois)
        dif = float(np.abs(cv2.cvtColor(antes, cv2.COLOR_BGR2GRAY).astype(int)
                           - cv2.cvtColor(depois, cv2.COLOR_BGR2GRAY).astype(int)).mean())
        if ra and rd:
            salto = float(np.hypot(ra[0] - rd[0], ra[1] - rd[1]) + abs(ra[2] - rd[2]))
            if salto > 0.06 and dif < 40:
                achados.append(dict(tipo='pulo de rosto', t=round(t, 2), detalhe=f'salto {salto:.2f}, diff {dif:.0f}'))
        if pasta_tiras:
            tira = np.vstack([np.hstack(list(q[:6])), np.hstack(list(q[6:12]))])
            cv2.putText(tira, f'{t:.2f}s', (8, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 255), 2)
            cv2.imwrite(str(Path(pasta_tiras) / f'emenda-{i:03d}-{t:07.2f}.jpg'), tira, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return achados
