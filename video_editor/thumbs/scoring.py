"""Pontuação dos quadros e escolha dos melhores com distância mínima entre eles."""
import math
from pathlib import Path

import cv2
import numpy as np

from video_editor.settings import BASE_DIR

MODEL_PATH = BASE_DIR / 'config' / 'models' / 'face_detection_yunet_2023mar.onnx'
DISTANCIA_MINIMA = 15.0

CAMPOS = ('t', 'conf', 'nitidez', 'area', 'boca')


def _finito(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def row_from_face(frame, face, t=0.0):
    """Métricas de um rosto detectado (array do YuNet) num quadro BGR."""
    if frame is None or getattr(frame, 'size', 0) == 0:
        return None
    altura, largura = frame.shape[:2]
    x, y, w, h = (int(round(float(item))) for item in face[:4])
    x, y = max(0, x), max(0, y)
    x2, y2 = min(largura, x + w), min(altura, y + h)
    if x2 <= x or y2 <= y:
        return None
    rosto = frame[y:y2, x:x2]
    if rosto.size == 0:
        return None
    nitidez = float(cv2.Laplacian(cv2.cvtColor(rosto, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
    olho_d, olho_e = np.asarray(face[4:6], float), np.asarray(face[6:8], float)
    boca_d, boca_e = np.asarray(face[10:12], float), np.asarray(face[12:14], float)
    olhos = float(np.linalg.norm(olho_d - olho_e)) + 1e-6
    boca = float(np.linalg.norm(boca_d - boca_e)) / olhos
    return dict(
        t=float(t),
        conf=float(face[14]),
        nitidez=nitidez,
        area=float(w * h) / float(largura * altura),
        boca=boca,
        cx=(x + w / 2.0) / float(largura),
    )


def rank(rows):
    """Copia as amostras válidas acrescentando a nota (mesma receita do protótipo)."""
    validos = [
        dict(row) for row in rows
        if all(_finito(row.get(campo)) for campo in CAMPOS)
    ]
    if not validos:
        return []
    nitidez = np.array([float(row['nitidez']) for row in validos], float)
    boca = np.array([float(row['boca']) for row in validos], float)
    area = np.array([float(row['area']) for row in validos], float)
    conf = np.array([float(row['conf']) for row in validos], float)

    def z(valores):
        desvio = valores.std()
        return (valores - valores.mean()) / (desvio + 1e-6)

    nota = (
        0.9 * z(np.log1p(np.maximum(nitidez, 0.0)))
        + 1.1 * z(boca)
        + 0.6 * z(area)
        + 2.0 * conf
    )
    for row, valor in zip(validos, nota):
        row['nota'] = float(valor)
    return validos


def choose(rows, n=24, min_distance=DISTANCIA_MINIMA):
    """Escolhe até `n` melhores mantendo `min_distance` segundos entre eles."""
    if n <= 0:
        return []
    distancia = max(0.0, float(min_distance))
    ordenados = sorted(rank(rows), key=lambda row: (-row['nota'], row['t']))
    escolhidos = []
    for row in ordenados:
        if all(abs(row['t'] - outro['t']) >= distancia for outro in escolhidos):
            escolhidos.append(row)
        if len(escolhidos) == n:
            break
    return escolhidos


class FaceScorer:
    """Detector YuNet reaproveitado entre quadros; devolve as métricas ou None."""

    def __init__(self, model_path=None, score_threshold=0.7):
        self.model_path = Path(model_path or MODEL_PATH)
        if not self.model_path.is_file():
            raise FileNotFoundError(
                f'modelo de detecção de rosto não encontrado: {self.model_path}'
            )
        self.score_threshold = float(score_threshold)
        self._detectores = {}

    def _detector(self, largura, altura):
        chave = (int(largura), int(altura))
        detector = self._detectores.get(chave)
        if detector is None:
            detector = cv2.FaceDetectorYN.create(
                str(self.model_path), '', chave, self.score_threshold, 0.3, 5000
            )
            self._detectores[chave] = detector
        return detector

    def measure(self, frame, t=0.0):
        if frame is None or getattr(frame, 'size', 0) == 0:
            return None
        altura, largura = frame.shape[:2]
        detector = self._detector(largura, altura)
        _, rostos = detector.detect(frame)
        if rostos is None or not len(rostos):
            return None
        rosto = max(rostos, key=lambda item: float(item[2]) * float(item[3]))
        linha = row_from_face(frame, rosto, t)
        if linha is None:
            return None
        linha['f'] = f'frame-{int(round(float(t) * 1000)):08d}'
        return linha
