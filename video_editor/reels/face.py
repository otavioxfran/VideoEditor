"""Face following: YuNet samples, a moving median and crop commands per time."""
import bisect
import math
from pathlib import Path
from statistics import median

import cv2

from video_editor.settings import BASE_DIR

MODEL_PATH = BASE_DIR / 'config' / 'models' / 'face_detection_yunet_2023mar.onnx'


def _detector(width, height, model_path, score_threshold):
    model_path = Path(model_path or MODEL_PATH)
    if not model_path.is_file():
        raise FileNotFoundError(
            f'modelo de detecção de rosto não encontrado: {model_path}'
        )
    return cv2.FaceDetectorYN.create(
        str(model_path), '', (int(width), int(height)), score_threshold, 0.3, 5000
    )


def detect_centers(video, samples, model_path=None, score_threshold=0.6):
    """Detect the largest face in the camera at each (output_time, camera_time) sample.

    The camera file is mirrored by the render graph, so each frame is flipped here and the
    returned centre already uses the mirrored (screen) coordinates.
    """
    captura = cv2.VideoCapture(str(video))
    if not captura.isOpened():
        raise RuntimeError(f'não foi possível abrir o vídeo da câmera: {video}')
    try:
        largura = int(captura.get(cv2.CAP_PROP_FRAME_WIDTH))
        altura = int(captura.get(cv2.CAP_PROP_FRAME_HEIGHT))
        detector = _detector(largura, altura, model_path, score_threshold)
        encontrados = []
        for tempo_saida, tempo_camera in samples:
            if tempo_camera < 0:
                continue
            captura.set(cv2.CAP_PROP_POS_MSEC, float(tempo_camera) * 1000.0)
            ok, quadro = captura.read()
            if not ok or quadro is None:
                continue
            quadro = cv2.flip(quadro, 1)
            _, rostos = detector.detect(quadro)
            if rostos is None or not len(rostos):
                continue
            rosto = max(rostos, key=lambda item: float(item[2]) * float(item[3]))
            centro = float(rosto[0]) + float(rosto[2]) / 2.0
            encontrados.append((float(tempo_saida), centro))
        return encontrados
    finally:
        captura.release()


def smooth_centers(samples, start, end, frame_center, interval=0.5,
                   median_window=5, max_speed=160.0):
    """Resample the detected centres with a moving median and a speed limit.

    `samples` are `(time, centre)` pairs in the reel's timeline. Gaps use the last known
    centre (or the frame centre before the first detection), so the crop never jumps.
    """
    start, end = float(start), float(end)
    frame_center = float(frame_center)
    validos = sorted(
        (float(tempo), float(centro))
        for tempo, centro in samples
        if math.isfinite(float(tempo)) and math.isfinite(float(centro))
    )
    if end <= start:
        return [(start, frame_center)]
    if not validos:
        return [(start, frame_center), (end, frame_center)]

    tempos = [item[0] for item in validos]
    centros = [item[1] for item in validos]
    metade = max(interval, median_window * interval / 2.0)

    grade = []
    passo = max(float(interval), 1e-3)
    tempo = start
    while tempo < end - 1e-6:
        grade.append(tempo)
        tempo += passo
    grade.append(end)

    suavizados = []
    anterior = None
    anterior_t = None
    for tempo in grade:
        esquerda = bisect.bisect_left(tempos, tempo - metade)
        direita = bisect.bisect_right(tempos, tempo + metade)
        if direita > esquerda:
            alvo = float(median(centros[esquerda:direita]))
        else:
            indice = bisect.bisect_right(tempos, tempo) - 1
            alvo = centros[indice] if indice >= 0 else frame_center
        if anterior is None:
            valor = alvo
        else:
            passo_real = max(tempo - anterior_t, 1e-6)
            limite = max_speed * passo_real
            valor = min(max(alvo, anterior - limite), anterior + limite)
        suavizados.append((tempo, valor))
        anterior, anterior_t = valor, tempo
    return suavizados


def crop_points(points, crop_width, frame_width):
    """Convert centres to crop-left positions, clamped inside the frame."""
    largura = float(crop_width)
    metade = largura / 2.0
    maximo = max(metade, float(frame_width) - metade)
    resultado = []
    for tempo, centro in points:
        centro = min(max(float(centro), metade), maximo)
        resultado.append((float(tempo), centro - metade))
    return resultado


def sendcmd_text(tracks):
    """`sendcmd` commands for named crop instances, one line per sample.

    `tracks` maps a crop instance name (``fundo``, ``rosto``...) to the ``(time, left)``
    pairs returned by `crop_points`. Times never go backwards; several instances can
    share a time, each one on its own line.
    """
    por_tempo = {}
    for alvo, pontos in tracks.items():
        nome = str(alvo).strip()
        if not nome:
            raise ValueError('alvo de crop vazio')
        for tempo, esquerda in pontos:
            tempo, esquerda = float(tempo), float(esquerda)
            if not math.isfinite(tempo) or not math.isfinite(esquerda):
                continue
            por_tempo.setdefault(round(max(0.0, tempo), 3), []).append(
                f'crop@{nome} x {esquerda:.3f}'
            )
    linhas = []
    for tempo in sorted(por_tempo):
        for comando in por_tempo[tempo]:
            linhas.append(f'{tempo:.3f} {comando};')
    return '\n'.join(linhas) + ('\n' if linhas else '')


def write_sendcmd(path, tracks):
    """Write the `sendcmd` command file and return its path."""
    destino = Path(path)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(sendcmd_text(tracks), encoding='utf-8')
    return destino
