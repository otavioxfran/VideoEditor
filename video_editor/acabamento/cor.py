"""Correção leve e natural de cor e exposição para cenas de câmera, com prévia A/B."""
import json
import math
import subprocess
from pathlib import Path

import numpy as np

from video_editor import media, settings
from video_editor.analysis import framing, visual_presence
from video_editor.timeline import build_timeline

TEMP_MAX = 0.08       # temperatura: máximo ±8% por canal
GAMMA_MIN = 0.90      # gama mínimo
GAMMA_MAX = 1.10      # gama máximo
SAT_MIN = 0.95        # saturação mínima
SAT_MAX = 1.08        # saturação máxima

FACE_HEIGHT_MIN = framing.FACE_HEIGHT_MIN
MODEL_PATH = framing.MODEL_PATH

_TEMP_AMORTECIMENTO = 0.65
_TEMP_ZONA_MORTA = 0.028
_GAMMA_ZONA_MORTA = 0.015
_SAT_ZONA_MORTA = 0.015
_LUMA_NORMAL_MIN = 110.0
_LUMA_NORMAL_MAX = 150.0
_SAT_BAIXA_MIN = 8.0
_SAT_NORMAL_MIN = 22.0
_SAT_NORMAL_MAX = 105.0


def _clamp(valor, minimo, maximo):
    return min(float(maximo), max(float(minimo), float(valor)))


def detector_rosto(model_path=None):
    """Instancia o YuNet quando OpenCV e o modelo ONNX estão disponíveis."""
    caminho = Path(model_path or MODEL_PATH)
    if not caminho.is_file():
        return None
    try:
        import cv2
    except ImportError:
        return None
    return cv2.FaceDetectorYN.create(
        str(caminho), '', (320, 180), visual_presence.FACE_THRESHOLD, 0.3, 5000
    )


def _detectar_maior_rosto(detector, frame):
    if detector is None:
        return None
    altura, largura = frame.shape[:2]
    detector.setInputSize((int(largura), int(altura)))
    _, rostos = detector.detect(frame)
    if rostos is None or not len(rostos):
        return None
    rosto = max(rostos, key=lambda item: float(item[2]) * float(item[3]))
    if float(rosto[3]) / float(altura) < FACE_HEIGHT_MIN:
        return None
    x, y, w, h = (int(round(float(v))) for v in rosto[:4])
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(largura, x + w), min(altura, y + h)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def medir_quadro(frame, face_box=None, detector=None):
    """Mede fundo/parede, luminância geral, rosto (se visível) e saturação em um quadro BGR."""
    import cv2

    img = np.asarray(frame)
    if img.ndim != 3 or img.shape[2] != 3 or img.size == 0:
        raise ValueError('quadro inválido para medição de cor (esperado BGR HxWx3).')
    if img.dtype != np.uint8:
        img = np.clip(img, 0, 255).astype(np.uint8)

    altura, largura = img.shape[:2]
    luma_map = (
        0.114 * img[:, :, 0].astype(np.float32)
        + 0.587 * img[:, :, 1].astype(np.float32)
        + 0.299 * img[:, :, 2].astype(np.float32)
    )
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    luma_geral = float(np.median(luma_map))
    p95_luma = float(np.percentile(luma_map, 95))
    sat = float(np.mean(hsv[:, :, 1]))

    caixa = face_box if face_box is not None else _detectar_maior_rosto(detector, img)
    luma_rosto = None
    pele_rgb = None
    mascara_fundo = np.ones((altura, largura), dtype=bool)
    if caixa is not None:
        x, y, w, h = (int(round(float(v))) for v in caixa)
        fx0, fy0 = max(0, x), max(0, y)
        fx1, fy1 = min(largura, x + w), min(altura, y + h)
        if fx1 > fx0 and fy1 > fy0:
            luma_rosto = float(np.median(luma_map[fy0:fy1, fx0:fx1]))
            pele_bgr = np.median(img[fy0:fy1, fx0:fx1], axis=(0, 1))
            pele_rgb = (float(pele_bgr[2]), float(pele_bgr[1]), float(pele_bgr[0]))
            # Exclui rosto e tronco ao medir o cinza médio do fundo/parede.
            bx0, bx1 = max(0, x - w // 2), min(largura, x + w + w // 2)
            by0, by1 = max(0, y - h // 4), min(altura, y + 3 * h)
            mascara_fundo[by0:by1, bx0:bx1] = False

    validos = mascara_fundo & (luma_map >= 20.0) & (luma_map <= 240.0)
    if np.count_nonzero(validos) < max(64, int(0.05 * altura * largura)):
        if np.count_nonzero(mascara_fundo) >= 32:
            validos = mascara_fundo
        else:
            validos = np.ones((altura, largura), dtype=bool)

    bg_bgr = np.median(img[validos], axis=0)
    return dict(
        bg_rgb=(float(bg_bgr[2]), float(bg_bgr[1]), float(bg_bgr[0])),
        luma_geral=luma_geral,
        luma_rosto=luma_rosto,
        pele_rgb=pele_rgb,
        p95_luma=p95_luma,
        sat=sat,
        face_box=caixa,
    )


def _descrever_correcao(rr, gg, bb, gamma, saturation):
    partes = []
    dif_temp = bb - rr
    if dif_temp > 0.015:
        partes.append('um pouco mais fria' if dif_temp < 0.09 else 'mais fria')
    elif dif_temp < -0.015:
        partes.append('um pouco mais quente' if -dif_temp < 0.09 else 'mais quente')
    elif max(abs(rr - 1.0), abs(gg - 1.0), abs(bb - 1.0)) >= _TEMP_ZONA_MORTA:
        partes.append('balanço de branco leve')

    if gamma != 1.0:
        pct = round((0.5 ** (1.0 / gamma) - 0.5) / 0.5 * 100)
        if pct > 0:
            partes.append(f'+{pct}% de brilho')
        elif pct < 0:
            partes.append(f'{pct}% de brilho')

    if saturation != 1.0:
        sat_pct = round((saturation - 1.0) * 100)
        if sat_pct > 0:
            partes.append(f'+{sat_pct}% de saturação')
        elif sat_pct < 0:
            partes.append(f'{sat_pct}% de saturação')

    if not partes:
        return 'sem correção (imagem dentro do normal)'
    return ', '.join(partes)


def filtro_ffmpeg(correcao, intervalos=None, base=0.0, fps=None):
    """String de filtro do FFmpeg para a correção, opcionalmente limitada a `intervalos`."""
    if not correcao or not correcao.get('corrigir'):
        return ''
    rr = _clamp(correcao['rr'], 1.0 - TEMP_MAX, 1.0 + TEMP_MAX)
    gg = _clamp(correcao['gg'], 1.0 - TEMP_MAX, 1.0 + TEMP_MAX)
    bb = _clamp(correcao['bb'], 1.0 - TEMP_MAX, 1.0 + TEMP_MAX)
    gamma = _clamp(correcao['gamma'], GAMMA_MIN, GAMMA_MAX)
    saturation = _clamp(correcao['saturation'], SAT_MIN, SAT_MAX)

    enable_suffix = ''
    if intervalos is not None:
        folga = 0.25 / float(fps) if fps else 0.0
        termos = []
        for inicio, fim in intervalos:
            ini = float(inicio) - float(base)
            end = float(fim) - float(base)
            if end <= ini:
                continue
            ini = max(0.0, ini - folga)
            end = end + folga
            termos.append(f'between(t\\,{ini:.6f}\\,{end:.6f})')
        if not termos:
            return ''
        enable_suffix = f":enable='{'+'.join(termos)}'"

    partes = []
    if (rr, gg, bb) != (1.0, 1.0, 1.0):
        partes.append(
            f'colorchannelmixer=rr={rr:.3f}:gg={gg:.3f}:bb={bb:.3f}{enable_suffix}'
        )
    if gamma != 1.0 or saturation != 1.0:
        eq_args = []
        if gamma != 1.0:
            eq_args.append(f'gamma={gamma:.3f}')
        if saturation != 1.0:
            eq_args.append(f'saturation={saturation:.3f}')
        partes.append(f"eq={':'.join(eq_args)}{enable_suffix}")
    return ','.join(partes)


def calcular_correcao(medicoes):
    """Calcula ganhos RGB, gama e saturação leves a partir de medições de quadros."""
    if not medicoes:
        return dict(
            rr=1.0, gg=1.0, bb=1.0, gamma=1.0, saturation=1.0,
            corrigir=False, filtro='',
            resumo='sem correção (sem quadros de câmera)',
            metricas={},
        )

    r_bg = float(np.median([m['bg_rgb'][0] for m in medicoes]))
    g_bg = float(np.median([m['bg_rgb'][1] for m in medicoes]))
    b_bg = float(np.median([m['bg_rgb'][2] for m in medicoes]))
    cinza = 0.299 * r_bg + 0.587 * g_bg + 0.114 * b_bg

    if cinza < 1.0:
        rr = gg = bb = 1.0
    else:
        rr = 1.0 + _TEMP_AMORTECIMENTO * ((cinza / max(1.0, r_bg)) - 1.0)
        # Only the warm/cool axis (red x blue) moves. Pushing green to fix a pinkish wall
        # makes skin look sick on camera, so the magenta/green axis is left as recorded.
        gg = 1.0
        bb = 1.0 + _TEMP_AMORTECIMENTO * ((cinza / max(1.0, b_bg)) - 1.0)
        if max(abs(rr - 1.0), abs(gg - 1.0), abs(bb - 1.0)) < _TEMP_ZONA_MORTA:
            rr = gg = bb = 1.0
        else:
            rr = _clamp(rr, 1.0 - TEMP_MAX, 1.0 + TEMP_MAX)
            gg = _clamp(gg, 1.0 - TEMP_MAX, 1.0 + TEMP_MAX)
            bb = _clamp(bb, 1.0 - TEMP_MAX, 1.0 + TEMP_MAX)

    lumas_rosto = [m['luma_rosto'] for m in medicoes if m.get('luma_rosto') is not None]
    luma_geral = float(np.median([m['luma_geral'] for m in medicoes]))
    p95 = float(np.median([m['p95_luma'] for m in medicoes]))
    luma_ref = (
        0.6 * float(np.median(lumas_rosto)) + 0.4 * luma_geral
        if lumas_rosto
        else luma_geral
    )

    if luma_ref < _LUMA_NORMAL_MIN:
        gamma = 1.0 + 0.32 * (115.0 - luma_ref) / 115.0
        if p95 > 235.0:
            gamma = min(gamma, 1.04)
    elif luma_ref > _LUMA_NORMAL_MAX:
        gamma = 1.0 - 0.32 * (luma_ref - 145.0) / 145.0
    else:
        gamma = 1.0
    gamma = _clamp(gamma, GAMMA_MIN, GAMMA_MAX)
    if abs(gamma - 1.0) < _GAMMA_ZONA_MORTA:
        gamma = 1.0

    sat = float(np.median([m['sat'] for m in medicoes]))
    if _SAT_BAIXA_MIN <= sat < _SAT_NORMAL_MIN:
        saturation = 1.0 + 0.08 * (_SAT_NORMAL_MIN - sat) / (_SAT_NORMAL_MIN - _SAT_BAIXA_MIN)
    elif sat > _SAT_NORMAL_MAX:
        saturation = 1.0 - 0.05 * min(1.0, (sat - _SAT_NORMAL_MAX) / 60.0)
    else:
        saturation = 1.0
    saturation = _clamp(saturation, SAT_MIN, SAT_MAX)
    if abs(saturation - 1.0) < _SAT_ZONA_MORTA:
        saturation = 1.0

    rr = round(rr, 3)
    gg = round(gg, 3)
    bb = round(bb, 3)
    gamma = round(gamma, 3)
    saturation = round(saturation, 3)
    corrigir = (rr, gg, bb, gamma, saturation) != (1.0, 1.0, 1.0, 1.0, 1.0)

    dados = dict(
        rr=rr,
        gg=gg,
        bb=bb,
        gamma=gamma,
        saturation=saturation,
        corrigir=corrigir,
        resumo=_descrever_correcao(rr, gg, bb, gamma, saturation),
        metricas=dict(
            bg_rgb=(round(r_bg, 1), round(g_bg, 1), round(b_bg, 1)),
            luma_geral=round(luma_geral, 1),
            luma_rosto=round(float(np.median(lumas_rosto)), 1) if lumas_rosto else None,
            luma_ref=round(luma_ref, 1),
            sat=round(sat, 1),
        ),
    )
    dados['filtro'] = filtro_ffmpeg(dados)
    return dados


def analisar_quadros(quadros, face_boxes=None, usar_yunet=True):
    """Mede uma lista de quadros BGR e devolve a correção calculada."""
    detector = detector_rosto() if (usar_yunet and face_boxes is None) else None
    medicoes = []
    for indice, frame in enumerate(quadros):
        caixa = face_boxes[indice] if face_boxes is not None else None
        medicoes.append(medir_quadro(frame, face_box=caixa, detector=detector))
    return calcular_correcao(medicoes)


def _fundir_intervalos(intervalos, folga=0.5):
    ordenados = sorted((float(a), float(b)) for a, b in intervalos if float(b) > float(a))
    fundidos = []
    for inicio, fim in ordenados:
        if fundidos and inicio - fundidos[-1][1] <= folga:
            fundidos[-1] = (fundidos[-1][0], max(fundidos[-1][1], fim))
        else:
            fundidos.append((inicio, fim))
    return fundidos


def intervalos_camera_do_job(job_dir, timeline=None):
    """Lê `visual/scenes.json` (somente leitura) e devolve intervalos (inicio, fim) da cena câmera."""
    caminho = Path(job_dir) / framing.CACHE_PATH
    if not caminho.is_file():
        return None
    try:
        dados = json.loads(caminho.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if dados.get('state') != 'ok' or not isinstance(dados.get('samples'), list):
        return None
    amostras = sorted(dados['samples'], key=lambda item: float(item.get('t', 0.0)))
    if not amostras:
        return []

    passo = 1.0 / float(dados.get('sample_fps') or 1.0)
    if timeline is None:
        brutos = []
        for s in amostras:
            if float(s.get('face_height') or 0.0) >= FACE_HEIGHT_MIN:
                t = float(s.get('t', 0.0))
                brutos.append((t, t + passo))
        return _fundir_intervalos(brutos, folga=1.1 * passo)

    intervalos = []
    for keep in timeline.get('keeps', ()):
        src_ini = float(keep['source_start'])
        src_fim = float(keep['source_end'])
        out_ini = float(keep['output_start'])
        dentro = [s for s in amostras if src_ini - 0.5 * passo <= float(s.get('t', 0.0)) < src_fim]
        if not dentro:
            continue
        cam_flags = [float(s.get('face_height') or 0.0) >= FACE_HEIGHT_MIN for s in dentro]
        if all(cam_flags):
            intervalos.append((out_ini, float(keep['output_end'])))
            continue
        for idx, flag in enumerate(cam_flags):
            if not flag:
                continue
            t_s = float(dentro[idx].get('t', 0.0))
            seg_ini = src_ini if idx == 0 else max(src_ini, t_s)
            seg_fim = src_fim if idx == len(dentro) - 1 else min(src_fim, t_s + passo)
            if seg_fim > seg_ini:
                intervalos.append((
                    out_ini + (seg_ini - src_ini),
                    out_ini + (seg_fim - src_ini),
                ))
    return _fundir_intervalos(intervalos, folga=0.5)


def detectar_camera_video(video_path):
    """Fallback quando não há scenes.json: varre o vídeo a 1 fps com YuNet em memória."""
    detector = detector_rosto()
    if detector is None:
        return []
    try:
        import cv2
    except ImportError:
        return []
    detector.setInputSize((visual_presence.WIDTH, visual_presence.HEIGHT))
    intervalos = []
    passo = 1.0 / visual_presence.SAMPLE_FPS
    for t, _, _, _, _, caixa in visual_presence._frames(video_path, detector, cv2):
        if caixa and float(caixa[3]) / float(visual_presence.HEIGHT) >= FACE_HEIGHT_MIN:
            intervalos.append((float(t), float(t) + passo))
    return _fundir_intervalos(intervalos, folga=1.1 * passo)


def escolher_momentos(intervalos, duracao, quantidade=3, espacamento=3.0):
    """Escolhe até `quantidade` instantes representativos dentro de `intervalos`."""
    quantidade = max(1, int(quantidade))
    espacamento = max(0.1, float(espacamento))
    duracao = max(0.1, float(duracao))

    candidatos = []
    passo = max(0.5, min(espacamento, 2.0))
    for inicio, fim in intervalos or ():
        inicio, fim = max(0.0, float(inicio)), min(duracao, float(fim))
        largura = fim - inicio
        if largura <= 0.05:
            continue
        margem = min(0.5, largura * 0.2)
        t = inicio + margem
        limite = fim - margem
        if t >= limite:
            candidatos.append((inicio + fim) / 2.0)
            continue
        while t <= limite + 1e-6:
            candidatos.append(round(t, 3))
            t += passo

    if not candidatos:
        margem = min(1.0, duracao * 0.1)
        span = max(0.0, duracao - 2 * margem)
        if quantidade == 1 or span <= 0:
            return [round(duracao / 2.0, 3)]
        return [
            round(margem + span * (i / (quantidade - 1)), 3)
            for i in range(quantidade)
        ]

    candidatos = sorted(set(candidatos))
    if len(candidatos) <= quantidade:
        return candidatos

    fracs = [0.5] if quantidade == 1 else [
        0.15 + 0.70 * (i / (quantidade - 1)) for i in range(quantidade)
    ]
    span_total = candidatos[-1] - candidatos[0]
    min_dist = min(espacamento, span_total / max(1, quantidade))
    escolhidos = []
    for frac in fracs:
        alvo = candidatos[0] + frac * span_total
        livres = [c for c in candidatos if all(abs(c - e) >= min_dist - 1e-6 for e in escolhidos)]
        pool = livres or [c for c in candidatos if c not in escolhidos]
        if not pool:
            break
        escolhidos.append(min(pool, key=lambda c: abs(c - alvo)))
    return sorted(escolhidos)


def extrair_quadro(video_path, tempo, largura=640, altura=360, filtro=None):
    """Extrai um quadro BGR do vídeo via FFmpeg, aplicando `filtro` opcionalmente."""
    vf = f'scale={int(largura)}:{int(altura)}:force_original_aspect_ratio=decrease,pad={int(largura)}:{int(altura)}:(ow-iw)/2:(oh-ih)/2'
    if filtro:
        vf = f'{filtro},{vf}'
    comando = [
        media.binary('ffmpeg'), '-nostdin', '-v', 'error',
        '-ss', f'{max(0.0, float(tempo)):.3f}', '-i', str(video_path),
        '-frames:v', '1', '-vf', vf, '-pix_fmt', 'bgr24', '-f', 'rawvideo', '-',
    ]
    res = subprocess.run(comando, capture_output=True)
    if res.returncode:
        erro = res.stderr.decode('utf-8', errors='replace')[-1000:]
        raise RuntimeError(f'falha ao extrair quadro em {tempo:.2f} s: {erro}')
    esperado = int(largura) * int(altura) * 3
    if len(res.stdout) < esperado:
        raise RuntimeError(f'quadro incompleto em {tempo:.2f} s ({video_path})')
    return np.frombuffer(res.stdout[:esperado], dtype=np.uint8).reshape((int(altura), int(largura), 3)).copy()


def planejar_video(video_path, job_dir=None, job=None, timeline=None, amostras=9):
    """Identifica cenas de câmera, amostra quadros e calcula a correção do vídeo."""
    info = media.probe(video_path)
    duracao = float(info.get('video_duration') or info['duration'])

    cenas_camera = None
    if job_dir is not None:
        cenas_camera = intervalos_camera_do_job(job_dir, timeline=timeline)
    if cenas_camera is None:
        cenas_camera = detectar_camera_video(video_path)

    if not cenas_camera:
        return dict(
            rr=1.0, gg=1.0, bb=1.0, gamma=1.0, saturation=1.0,
            corrigir=False, filtro='',
            resumo='sem cena câmera para corrigir',
            metricas={},
            cenas_camera=[],
            tempos_amostra=[],
        )

    tempos = escolher_momentos(cenas_camera, duracao, quantidade=amostras, espacamento=2.0)
    quadros = [extrair_quadro(video_path, t) for t in tempos]
    correcao = analisar_quadros(quadros)
    correcao['cenas_camera'] = cenas_camera
    correcao['tempos_amostra'] = tempos
    return correcao


def _formatar_tempo(segundos):
    total = int(round(max(0.0, float(segundos))))
    horas, resto = divmod(total, 3600)
    minutos, segs = divmod(resto, 60)
    if horas:
        return f'{horas}:{minutos:02d}:{segs:02d}'
    return f'{minutos}:{segs:02d}'


def _fonte_pil(tamanho):
    from PIL import ImageFont
    for nome in ('segoeui.ttf', 'arial.ttf'):
        try:
            return ImageFont.truetype(nome, tamanho)
        except OSError:
            continue
    return ImageFont.load_default()


def gerar_previa(job_id, segundos=3.0, jobs_dir=None, out=None):
    """Gera um JPG lado a lado (Antes | Depois) de 3 momentos da cena câmera de um job."""
    from PIL import Image, ImageDraw

    if not math.isfinite(float(segundos)) or float(segundos) <= 0:
        raise ValueError('--segundos precisa ser um número positivo.')

    raiz = Path(jobs_dir).expanduser().resolve() if jobs_dir else settings.JOBS_DIR
    job_dir = raiz / job_id
    if not job_dir.is_dir():
        raise FileNotFoundError(f'job {job_id!r} não encontrado em {raiz}.')

    job = json.loads((job_dir / 'job.json').read_text(encoding='utf-8'))
    edit_path = job_dir / 'edit.json'
    edit = json.loads(edit_path.read_text(encoding='utf-8')) if edit_path.is_file() else {}

    from video_editor.acabamento.core import exports_completos
    completos = exports_completos(job_dir)
    if completos:
        fonte = Path(completos[-1]['video'])
        timeline = build_timeline(
            job['media']['duration'], edit.get('cuts', ()), job['media'].get('fps')
        )
    else:
        fonte = Path(job['source']['path'])
        timeline = None
    if not fonte.is_file():
        raise FileNotFoundError(f'vídeo do job não encontrado: {fonte}')

    info = media.probe(fonte)
    duracao = float(info.get('video_duration') or info['duration'])
    cenas_camera = intervalos_camera_do_job(job_dir, timeline=timeline)
    if cenas_camera is None:
        cenas_camera = detectar_camera_video(fonte)

    momentos = escolher_momentos(cenas_camera, duracao, quantidade=3, espacamento=float(segundos))
    tempos_medida = sorted(set(
        momentos + escolher_momentos(cenas_camera, duracao, quantidade=9, espacamento=2.0)
    ))
    quadros_medida = [extrair_quadro(fonte, t) for t in tempos_medida]
    correcao = analisar_quadros(quadros_medida)
    filtro = correcao['filtro'] if correcao['corrigir'] else None

    largura_metade, altura_metade = 960, 540
    cabecalho_h = 64
    divisor = 4
    total_w = largura_metade * 2 + divisor
    total_h = cabecalho_h + len(momentos) * altura_metade + max(0, len(momentos) - 1) * divisor

    tela = Image.new('RGB', (total_w, total_h), (24, 24, 27))
    draw = ImageDraw.Draw(tela)
    fonte_titulo = _fonte_pil(24)
    fonte_sub = _fonte_pil(18)

    titulo = f'Prévia A/B ({job_id}) — {correcao["resumo"]}'
    subtitulo = filtro or 'sem filtro aplicado'
    draw.text((20, 8), titulo, fill=(244, 244, 245), font=fonte_titulo)
    draw.text((20, 36), subtitulo, fill=(161, 161, 170), font=fonte_sub)

    for indice, t in enumerate(momentos):
        antes_bgr = extrair_quadro(fonte, t, largura=largura_metade, altura=altura_metade)
        depois_bgr = (
            extrair_quadro(fonte, t, largura=largura_metade, altura=altura_metade, filtro=filtro)
            if filtro
            else antes_bgr
        )
        antes_rgb = Image.fromarray(antes_bgr[:, :, ::-1])
        depois_rgb = Image.fromarray(depois_bgr[:, :, ::-1])

        y0 = cabecalho_h + indice * (altura_metade + divisor)
        tela.paste(antes_rgb, (0, y0))
        tela.paste(depois_rgb, (largura_metade + divisor, y0))

        rotulo = _formatar_tempo(t)
        for x_off, texto_rotulo, cor_texto in (
            (18, f'ANTES · {rotulo}', (250, 204, 21)),
            (largura_metade + divisor + 18, f'DEPOIS · {rotulo}', (74, 222, 128)),
        ):
            bx0, by0, bx1, by1 = draw.textbbox((x_off, y0 + 14), texto_rotulo, font=fonte_sub)
            draw.rectangle(
                [bx0 - 8, by0 - 4, bx1 + 8, by1 + 4],
                fill=(15, 15, 18),
            )
            draw.text((x_off, y0 + 14), texto_rotulo, fill=cor_texto, font=fonte_sub)

    destino = Path(out).expanduser() if out else (Path.cwd() / f'{job_id}-cor-previa.jpg')
    destino = destino.resolve()
    destino.parent.mkdir(parents=True, exist_ok=True)
    tela.save(destino, format='JPEG', quality=92)
    return dict(
        arquivo=str(destino),
        job_id=job_id,
        fonte=str(fonte),
        momentos=momentos,
        correcao=correcao,
    )
