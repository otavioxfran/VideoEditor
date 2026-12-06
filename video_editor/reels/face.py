"""Face following: YuNet samples, a moving median and a crop expression per time."""
import bisect
import math
from pathlib import Path
from statistics import median

import cv2

from video_editor.settings import BASE_DIR

MODEL_PATH = BASE_DIR / 'config' / 'models' / 'face_detection_yunet_2023mar.onnx'
MAX_EXPRESSION_POINTS = 240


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


def _limit_points(points, limit=MAX_EXPRESSION_POINTS):
    if len(points) <= limit:
        return points
    passo = len(points) / float(limit)
    amostrados = [points[min(len(points) - 1, int(indice * passo))] for indice in range(limit)]
    if amostrados[-1] != points[-1]:
        amostrados[-1] = points[-1]
    return amostrados


def crop_expression(points):
    """Nested `if(lt(t,...))` expression: linear between the smoothed centres."""
    pontos = _limit_points(list(points))
    if not pontos:
        return '0'
    if len(pontos) == 1:
        return f'{pontos[0][1]:.3f}'
    expressao = f'{pontos[-1][1]:.3f}'
    for indice in range(len(pontos) - 2, -1, -1):
        t0, x0 = pontos[indice]
        t1, x1 = pontos[indice + 1]
        duracao = (t1 - t0) or 1e-3
        inclinacao = (x1 - x0) / duracao
        intercepto = x0 - inclinacao * t0
        termo = f'{inclinacao:.5f}*t{intercepto:+.4f}'
        expressao = f'if(lt(t,{t1:.3f}),{termo},{expressao})'
    return expressao
