"""Sinais visuais de rosto e gesto, amostrados a 4 qps da gravação.

Dois backends atrás da mesma interface (`coletar` -> amostras; `trechos_de` ->
trechos com sinal):

- `yunet` (sempre disponível): usa o modelo do YuNet que o resto do sistema já usa.
  Sinais: rosto sumiu, confiança baixa, rosto encoberto (os cinco pontos de olho,
  nariz e boca somem enquanto a caixa do rosto continua), cabeça virada (yaw pelos
  cinco pontos), movimento brusco (salto da caixa) e saída do quadro.
- `mediapipe` (opcional): só entra quando o pacote está instalado **e** os modelos
  `face_landmarker.task` e `hand_landmarker.task` existem em `config/models/`.
  Sinais: mão encostada no rosto, piscada longa/olho fechado e bocejo. Sem isso, cai
  no `yunet` e registra o motivo no log.

Só mudanças contam: um sinal de estado (confiança, rosto encoberto, cabeça virada)
precisa de uma amostra normal antes e depois. Assim uma detecção globalmente fraca
(webcam pequena, criador sempre de perfil) não vira um único trecho do vídeo inteiro.

A análise é cacheada por fonte em `jobs/<id>/visual/gestos.json`, no mesmo padrão de
`analysis/framing.py`. As funções de sinal são puras sobre a lista de amostras e o
detector pode ser injetado: os testes não abrem mídia.
"""
import importlib.util
import math
import subprocess
from pathlib import Path
from statistics import median

import numpy as np

from video_editor import media, storage
from video_editor.settings import BASE_DIR
from video_editor.timeline import digest

VERSION = 1
SAMPLE_FPS = 4.0
WIDTH, HEIGHT = 960, 540
CACHE_PATH = 'visual/gestos.json'

MODEL_PATH = BASE_DIR / 'config' / 'models' / 'face_detection_yunet_2023mar.onnx'
MODELO_ROSTO_MP = BASE_DIR / 'config' / 'models' / 'face_landmarker.task'
MODELO_MAO_MP = BASE_DIR / 'config' / 'models' / 'hand_landmarker.task'

BACKENDS = ('yunet', 'mediapipe')

FACE_THRESHOLD = .6   # score mínimo do YuNet
CONF_MIN = .6         # abaixo disso a caixa não conta como criador em quadro
CONF_BAIXA = .8       # teto do "caiu de confiança" (o piso acompanha a mediana do vídeo)
QUEDA_CONF = .75      # confiança abaixo desta fração da mediana é queda
FACE_MIN = .02        # altura mínima da caixa (fração do quadro)
MIN_SINAL = .4        # s: duração mínima de um trecho de estado
MIN_MOVIMENTO = .2    # s: duração mínima de um trecho de movimento
MIN_GESTO = .6        # s: só a partir disso um gesto entra numa sugestão de corte
EDGE = .03            # margem do quadro: centro do rosto fora dela é "saiu do quadro"
MOVIMENTO = .12       # salto do centro da caixa entre duas amostras (fração do quadro)
YAW_LIMITE = .32      # yaw normalizado (nariz fora do meio dos olhos)
BLINK = .6            # blendshape eyeBlinkLeft/Right
BOCEJO = .5           # blendshape jawOpen
HAND_MARGEM = .25     # folga da caixa do rosto para "mão encostada"
PAD_CAMERA = .5       # s de contexto para decidir se o trecho é cena câmera


def _caixa(sample):
    box = sample.get('caixa')
    if not box or len(box) != 4:
        return None
    try:
        valores = tuple(float(v) for v in box)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in valores) or valores[2] <= 0 or valores[3] <= 0:
        return None
    return valores


def _quadro(sample):
    """Criador em quadro: caixa válida, confiança razoável e rosto grande o bastante."""
    box = _caixa(sample)
    return bool(sample.get('rosto') and box and box[3] >= FACE_MIN
                and float(sample.get('conf') or 0) >= CONF_MIN)


def _borda(sample):
    box = _caixa(sample)
    if not box:
        return False
    x, y, w, h = box
    centro_x, centro_y = x + w / 2, y + h / 2
    return not (EDGE <= centro_x <= 1 - EDGE and EDGE <= centro_y <= 1 - EDGE)


def _pontos_validos(sample):
    """Os cinco pontos do YuNet dentro da caixa e sem colapso (mão na frente)."""
    box = _caixa(sample)
    pontos = sample.get('pontos')
    if not box or not isinstance(pontos, (list, tuple)) or len(pontos) != 5:
        return False
    x, y, w, h = box
    vistos = set()
    for ponto in pontos:
        if not ponto or len(ponto) != 2:
            return False
        px, py = float(ponto[0]), float(ponto[1])
        if not (math.isfinite(px) and math.isfinite(py)) or not (0 <= px <= 1 and 0 <= py <= 1):
            return False
        if not (x - .4 * w <= px <= x + 1.4 * w and y - .4 * h <= py <= y + 1.4 * h):
            return False
        vistos.add((round(px, 4), round(py, 4)))
    if len(vistos) < 3:
        return False
    olho_d, olho_e = pontos[0], pontos[1]
    distancia = math.hypot(float(olho_d[0]) - float(olho_e[0]),
                           float(olho_d[1]) - float(olho_e[1]))
    return distancia >= .12 * w


def yaw(sample):
    """Yaw aproximado pelos cinco pontos (nariz fora do meio dos olhos), como em pose.py."""
    pontos = sample.get('pontos') or []
    if len(pontos) != 5 or not _pontos_validos(sample):
        return None
    olho_d, olho_e, nariz = pontos[0], pontos[1], pontos[2]
    distancia = math.hypot(float(olho_d[0]) - float(olho_e[0]),
                           float(olho_d[1]) - float(olho_e[1]))
    if distancia <= 1e-6:
        return None
    return (float(nariz[0]) - (float(olho_d[0]) + float(olho_e[0])) / 2) / distancia


def _centro(sample):
    box = _caixa(sample)
    if not box:
        return None
    x, y, w, h = box
    return x + w / 2, y + h / 2


def _runs(flags, minimo):
    """(i, j) de cada sequência de True com pelo menos `minimo` segundos (j exclusivo)."""
    achados, i, n = [], 0, len(flags)
    minimo = max(minimo, 0.0)
    while i < n:
        if not flags[i]:
            i += 1
            continue
        j = i
        while j < n and flags[j]:
            j += 1
        if (j - i) / SAMPLE_FPS >= minimo:
            achados.append((i, j))
        i = j
    return achados


def _intervalo(samples, i, j):
    passo = 1.0 / SAMPLE_FPS
    inicio = float(samples[i]['t'])
    fim = float(samples[j - 1]['t']) + passo
    return inicio, fim


def _contexto(flags, i, j, janela=None):
    """Há uma amostra normal antes e outra depois do trecho (mudança, não estado global)."""
    janela = janela or max(2, int(round(.75 * SAMPLE_FPS)))
    antes = any(flags[k] for k in range(max(0, i - janela), i))
    depois = any(flags[k] for k in range(j, min(len(flags), j + janela)))
    return antes, depois


def _camera(samples, inicio, fim):
    """O criador aparece em quadro perto do trecho: é cena câmera, não tela."""
    for sample in samples:
        t = float(sample['t'])
        if inicio - PAD_CAMERA <= t <= fim + PAD_CAMERA and _quadro(sample):
            return True
    return False


def _trecho(samples, inicio, fim, tipo, detalhe=''):
    return dict(inicio=round(inicio, 3), fim=round(fim, 3),
                duracao=round(fim - inicio, 3), tipo=tipo, detalhe=detalhe,
                camera=_camera(samples, inicio, fim))


def _limiar_confianca(samples):
    valores = [float(sample.get('conf') or 0) for sample in samples if _caixa(sample)]
    if not valores:
        return CONF_MIN
    return max(CONF_MIN, min(CONF_BAIXA, QUEDA_CONF * median(valores)))


def trechos_yunet(samples):
    """Trechos com sinal a partir das amostras do YuNet (função pura)."""
    if not samples:
        return []
    limiar = _limiar_confianca(samples)
    estados = []
    for sample in samples:
        if not _quadro(sample):
            estados.append('sem')
        elif float(sample.get('conf') or 0) < limiar:
            estados.append('baixa')
        elif _borda(sample):
            estados.append('borda')
        elif not _pontos_validos(sample):
            estados.append('encoberto')
        else:
            estados.append('bom')
    normais = [estado == 'bom' for estado in estados]
    virados = []
    for estado, sample in zip(estados, samples):
        valor = yaw(sample) if estado == 'bom' else None
        virados.append(valor is not None and abs(valor) >= YAW_LIMITE)
    achados = []

    for i, j in _runs([estado == 'baixa' for estado in estados], MIN_SINAL):
        antes, depois = _contexto(normais, i, j)
        if antes and depois:
            inicio, fim = _intervalo(samples, i, j)
            achados.append(_trecho(samples, inicio, fim, 'confiança baixa',
                                   f'{j - i} amostra(s) abaixo de {limiar:.2f}'))

    for i, j in _runs([estado == 'encoberto' for estado in estados], MIN_SINAL):
        antes, depois = _contexto(normais, i, j)
        if antes and depois:
            inicio, fim = _intervalo(samples, i, j)
            achados.append(_trecho(samples, inicio, fim, 'rosto encoberto',
                                   'caixa do rosto sem os pontos de olho, nariz e boca'))

    for i, j in _runs([estado == 'sem' for estado in estados], MIN_SINAL):
        antes, _ = _contexto(normais, i, j, janela=max(4, int(round(1.0 * SAMPLE_FPS))))
        if antes:
            inicio, fim = _intervalo(samples, i, j)
            achados.append(_trecho(samples, inicio, fim, 'rosto sumiu',
                                   'rosto detectado antes e nenhuma caixa no trecho'))

    for i, j in _runs([estado == 'borda' for estado in estados], MIN_SINAL):
        antes, _ = _contexto([estado != 'sem' for estado in estados], i, j)
        if antes:
            inicio, fim = _intervalo(samples, i, j)
            achados.append(_trecho(samples, inicio, fim, 'saiu do quadro',
                                   'centro do rosto na margem do quadro'))

    for i, j in _runs(virados, MIN_SINAL):
        antes, depois = _contexto([estado == 'bom' and not v
                                   for estado, v in zip(estados, virados)], i, j)
        if antes and depois:
            inicio, fim = _intervalo(samples, i, j)
            achados.append(_trecho(samples, inicio, fim, 'cabeça virada',
                                   f'nariz {YAW_LIMITE:.2f} fora do meio dos olhos'))

    saltos = [0.0] * len(samples)
    for i in range(1, len(samples)):
        antes, depois = _centro(samples[i - 1]), _centro(samples[i])
        if not (_quadro(samples[i - 1]) and _quadro(samples[i])) or not antes or not depois:
            continue
        distancia = math.hypot(depois[0] - antes[0], depois[1] - antes[1])
        if distancia >= MOVIMENTO:
            saltos[i] = distancia
    for i, j in _runs([salto > 0 for salto in saltos], MIN_MOVIMENTO):
        inicio = float(samples[max(0, i - 1)]['t'])
        fim = float(samples[j - 1]['t']) + 1.0 / SAMPLE_FPS
        achados.append(_trecho(samples, inicio, fim, 'movimento brusco',
                               f'salto de até {max(saltos[i:j]):.2f} do quadro'))

    return sorted(achados, key=lambda item: (item['inicio'], item['tipo']))


def trechos_mediapipe(samples):
    """Trechos com sinal a partir das amostras do MediaPipe (função pura)."""
    if not samples:
        return []
    achados = []
    for chave, tipo, detalhe, minimo in (
        ('mao_no_rosto', 'mão no rosto', 'ponto da mão dentro da caixa do rosto', MIN_SINAL),
        ('olho_fechado', 'piscada longa', 'olhos fechados (eyeBlink > 0,6)', MIN_SINAL),
        ('boca_aberta', 'bocejo', 'boca aberta (jawOpen > 0,5)', MIN_GESTO),
    ):
        flags = [bool(sample.get(chave)) for sample in samples]
        for i, j in _runs(flags, minimo):
            inicio, fim = _intervalo(samples, i, j)
            achados.append(_trecho(samples, inicio, fim, tipo, detalhe))
    return sorted(achados, key=lambda item: (item['inicio'], item['tipo']))


def trechos_de(samples, backend='yunet'):
    """Trechos com sinal do backend escolhido."""
    if backend == 'mediapipe':
        return trechos_mediapipe(samples)
    return trechos_yunet(samples)


def resumo(valor):
    """Contagem de trechos por tipo, para o resumo da CLI."""
    contagem = {}
    for trecho in valor.get('trechos') or ():
        contagem[trecho['tipo']] = contagem.get(trecho['tipo'], 0) + 1
    return dict(sorted(contagem.items()))


# ---- coleta (ffmpeg + detector) ------------------------------------------


def _quadros(source, fps=None, width=None, height=None):
    """Quadros da fonte a `fps`, já redimensionados, em BGR; tempos a partir de zero."""
    fps = SAMPLE_FPS if fps is None else fps
    width = WIDTH if width is None else width
    height = HEIGHT if height is None else height
    comando = [
        media.binary('ffmpeg'), '-nostdin', '-v', 'error', '-i', str(source),
        '-vf', f'fps={fps},scale={width}:{height}', '-pix_fmt', 'bgr24',
        '-f', 'rawvideo', '-',
    ]
    processo = subprocess.Popen(comando, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    tamanho = width * height * 3
    indice = 0
    try:
        while True:
            bruto = processo.stdout.read(tamanho)
            if len(bruto) < tamanho:
                break
            imagem = np.frombuffer(bruto, dtype=np.uint8).reshape((height, width, 3))
            yield indice / fps, imagem
            indice += 1
    finally:
        if processo.poll() is None:
            processo.kill()
        erro = processo.stderr.read() if processo.stderr else b''
        processo.wait(timeout=30)
        if processo.returncode:
            raise RuntimeError(
                (erro.decode('utf-8', 'replace') or 'ffmpeg da visão falhou.')[-1000:])


class _Yunet:
    """Detector do YuNet: uma caixa e cinco pontos por quadro, sem mídia nos testes."""

    nome = 'yunet'

    def __init__(self):
        import cv2
        if not MODEL_PATH.is_file():
            raise RuntimeError(f'Modelo do rosto ausente: {MODEL_PATH}')
        self.cv2 = cv2
        self.detector = cv2.FaceDetectorYN_create(
            str(MODEL_PATH), '', (WIDTH, HEIGHT),
            score_threshold=FACE_THRESHOLD, nms_threshold=.3, top_k=5000)

    def amostrar(self, imagem):
        _, achados = self.detector.detect(imagem)
        if achados is None or not len(achados):
            return dict(rosto=False, conf=0.0, caixa=None, pontos=None)
        melhor = max(achados, key=lambda linha: float(linha[-1]))
        x, y, largura, altura = (float(v) for v in melhor[0:4])
        pontos = [[round(float(melhor[4 + 2 * k]) / WIDTH, 4),
                   round(float(melhor[5 + 2 * k]) / HEIGHT, 4)] for k in range(5)]
        return dict(
            rosto=True, conf=round(float(melhor[-1]), 4),
            caixa=[round(x / WIDTH, 4), round(y / HEIGHT, 4),
                   round(largura / WIDTH, 4), round(altura / HEIGHT, 4)],
            pontos=pontos)


class _MediaPipe:
    """Face + mãos do MediaPipe Tasks; precisa do pacote e dos dois modelos locais."""

    nome = 'mediapipe'

    def __init__(self):
        import cv2
        import mediapipe as mp
        for caminho in (MODELO_ROSTO_MP, MODELO_MAO_MP):
            if not caminho.is_file():
                raise RuntimeError(f'Modelo do MediaPipe ausente: {caminho}')
        self.cv2, self.mp = cv2, mp
        opcoes_rosto = mp.tasks.vision.FaceLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(MODELO_ROSTO_MP)),
            running_mode=mp.tasks.vision.RunningMode.IMAGE,
            num_faces=1, output_face_blendshapes=True,
            min_face_detection_confidence=.5)
        opcoes_mao = mp.tasks.vision.HandLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(MODELO_MAO_MP)),
            running_mode=mp.tasks.vision.RunningMode.IMAGE,
            num_hands=2, min_hand_detection_confidence=.5)
        self.rosto = mp.tasks.vision.FaceLandmarker.create_from_options(opcoes_rosto)
        self.mao = mp.tasks.vision.HandLandmarker.create_from_options(opcoes_mao)

    def _imagem(self, imagem):
        rgb = self.cv2.cvtColor(imagem, self.cv2.COLOR_BGR2RGB)
        return self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)

    def amostrar(self, imagem):
        imagem_mp = self._imagem(imagem)
        achado = self.rosto.detect(imagem_mp)
        caixa, conf = None, 0.0
        blendshapes = {}
        if achado.face_landmarks:
            pontos = achado.face_landmarks[0]
            xs = [ponto.x for ponto in pontos]
            ys = [ponto.y for ponto in pontos]
            caixa = [round(min(xs), 4), round(min(ys), 4),
                     round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4)]
            conf = 1.0
            for categoria in (achado.face_blendshapes[0] if achado.face_blendshapes else []):
                blendshapes[categoria.category_name] = float(categoria.score)
        mao_no_rosto = False
        maos = self.mao.detect(imagem_mp)
        if caixa and maos.hand_landmarks:
            x, y, largura, altura = caixa
            for mao in maos.hand_landmarks:
                if any(x - HAND_MARGEM * largura <= ponto.x <= x + (1 + HAND_MARGEM) * largura
                       and y - HAND_MARGEM * altura <= ponto.y <= y + (1 + HAND_MARGEM) * altura
                       for ponto in mao):
                    mao_no_rosto = True
                    break
        return dict(
            rosto=caixa is not None, conf=conf, caixa=caixa,
            mao_no_rosto=mao_no_rosto,
            olho_fechado=bool(blendshapes.get('eyeBlinkLeft', 0) > BLINK
                              and blendshapes.get('eyeBlinkRight', 0) > BLINK),
            boca_aberta=bool(blendshapes.get('jawOpen', 0) > BOCEJO))


def coletar(source, backend='yunet', quadros=None, detector=None):
    """Amostras de uma fonte: `quadros` e `detector` podem ser injetados nos testes."""
    if backend == 'mediapipe':
        detector = detector or _MediaPipe()
    else:
        detector = detector or _Yunet()
    leituras = quadros or _quadros
    return [dict(t=round(float(t), 3), **detector.amostrar(imagem))
            for t, imagem in leituras(source)]


# ---- backend e cache ------------------------------------------------------


def _importa_mediapipe():
    try:
        return importlib.util.find_spec('mediapipe') is not None
    except (ImportError, ValueError):
        return False


def escolher_backend(pedido='yunet', importar=None, modelos=None, log=None):
    """Backend efetivo e o motivo da queda para o yunet (None quando nada caiu)."""
    pedido = str(pedido or 'yunet').lower()
    if pedido not in BACKENDS:
        raise ValueError(f'Backend de visão inválido: {pedido}. Use {", ".join(BACKENDS)}.')
    if pedido == 'yunet':
        return 'yunet', None
    importar = importar or _importa_mediapipe
    if not importar():
        motivo = 'mediapipe não está instalado'
    elif not (modelos or (MODELO_ROSTO_MP.is_file() and MODELO_MAO_MP.is_file())):
        motivo = f'modelos do MediaPipe ausentes em {MODELO_ROSTO_MP.parent}'
    else:
        return 'mediapipe', None
    if log:
        log(f'  visão: {motivo}; usando o backend yunet')
    return 'yunet', motivo


def _cache_key(identity, backend):
    return digest(dict(version=VERSION, identity=identity, backend=backend,
                       sample_fps=SAMPLE_FPS, width=WIDTH, height=HEIGHT))


def _cache(cache_path, value):
    if cache_path is None:
        return
    try:
        path = Path(cache_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        storage.write(path, value)
    except OSError:
        pass


def analisar(source, identity, cache_path=None, backend='yunet', refazer=False,
             log=None, coletor=None):
    """Amostra a fonte (ou reusa o cache) e devolve amostras + trechos com sinal."""
    escolhido, motivo = escolher_backend(backend, log=log)
    key = _cache_key(identity, escolhido)
    if not refazer and cache_path is not None:
        path = Path(cache_path)
        if path.is_file():
            try:
                valor = storage.read(path)
            except (ValueError, OSError):
                valor = {}
            if (valor.get('key') == key and valor.get('state') == 'ok'
                    and valor.get('backend') == escolhido
                    and isinstance(valor.get('samples'), list)
                    and isinstance(valor.get('trechos'), list)):
                return valor
    coletor = coletor or coletar
    try:
        samples = coletor(source, escolhido)
    except (OSError, RuntimeError, subprocess.SubprocessError) as erro:
        return dict(state='failed', reason=str(erro)[:300], backend=escolhido,
                    pedido=backend, fallback=motivo)
    if not samples:
        return dict(state='failed', reason='no_frames', backend=escolhido,
                    pedido=backend, fallback=motivo)
    valor = dict(state='ok', version=VERSION, key=key, backend=escolhido,
                 pedido=str(backend or 'yunet').lower(), fallback=motivo,
                 sample_fps=SAMPLE_FPS, samples=samples,
                 trechos=trechos_de(samples, escolhido))
    _cache(cache_path, valor)
    return valor
