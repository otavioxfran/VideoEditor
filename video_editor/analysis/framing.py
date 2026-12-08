"""Punch-in framing: alternate a slight zoom at jump cuts, like an editor hiding them.

A static webcam shot makes every cut a visible head jump. Editors alternate the framing
(100% / ~110%) on the cuts that matter, so the cut reads as a choice. One plan, derived
from the timeline and transcript, drives both the browser preview and the export.

The channel records two layouts: a full-screen mind map with a small corner webcam and
full-camera takes. Zooming the whole frame on a map scene would cut the text and the
corner webcam, so each keep is classified first (`camera` or `tela`) from faces sampled
at ~1 fps. Only consecutive `camera` keeps alternate; a `tela` keep stays at 1.0 and
resets the alternation. Classification is cached per source inside the job folder and
any detection failure simply disables the zoom.
"""
from pathlib import Path
from statistics import median

from video_editor import storage
from video_editor.analysis import enfase, visual_presence
from video_editor.learning.channel_profile import load_profile
from video_editor.timeline import digest

MIN_REMOVED = 1.5     # pause cuts shorter than this barely move the head: keep framing
MIN_HOLD = 2.0        # never change framing twice within this much output time
ANCHOR_Y = .4         # eye height as a share of the frame, used when no face is known
DEFAULT_SCALE = 1.1
MAX_SCALE = 1.25

# Scene classification: a keep is `camera` when the median face height is at least
# this share of the frame height. A corner webcam on a mind map stays well below it.
FACE_HEIGHT_MIN = .18
CAMERA = 'camera'
SCREEN = 'tela'
CACHE_VERSION = 1
CACHE_PATH = 'visual/scenes.json'
EYE_RATIO = .4       # eyes sit around 40% down a YuNet face box

SAMPLE_FPS = visual_presence.SAMPLE_FPS
WIDTH = visual_presence.WIDTH
HEIGHT = visual_presence.HEIGHT
FACE_THRESHOLD = visual_presence.FACE_THRESHOLD
MODEL_PATH = visual_presence.MODEL_PATH


def settings(profile=None):
    profile = load_profile() if profile is None else profile
    scale = float(profile.get('punch_in_scale', DEFAULT_SCALE))
    punch_in = profile.get('punch_in')
    scene_aware = bool(profile.get('punch_in_scene_aware', True))
    # Explicit `punch_in: false` always wins. Scene-aware mode enables the zoom by
    # itself, but only where the classification says `camera`.
    enabled = punch_in is not False and (bool(punch_in) or scene_aware)
    return dict(enabled=enabled, scale=min(MAX_SCALE, max(1.0, scale)),
                scene_aware=scene_aware,
                # Desligado por padrão: o criador liga por vídeo (`zoom_enfase` no SPEC)
                # ou na configuração do export para comparar com e sem.
                zoom_enfase=bool(profile.get('zoom_enfase', False)))


def _cache_key(identity):
    return digest(dict(version=CACHE_VERSION, identity=identity,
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


def _measure(source, cv2):
    """Face measurements at ~1 fps; one entry per sampled second of the source."""
    detector = cv2.FaceDetectorYN_create(
        str(MODEL_PATH),
        '',
        (WIDTH, HEIGHT),
        score_threshold=FACE_THRESHOLD,
        nms_threshold=.3,
        top_k=5000,
    )
    samples = []
    for time, _, _, _, _, box in visual_presence._frames(source, detector, cv2):
        if box:
            x, y, width, height = (float(value) for value in box)
            samples.append(dict(
                t=round(float(time), 3),
                face_height=round(height / HEIGHT, 4),
                face_x=round((x + width / 2) / WIDTH, 4),
                face_y=round((y + height * EYE_RATIO) / HEIGHT, 4),
            ))
        else:
            samples.append(dict(t=round(float(time), 3), face_height=0.0,
                                face_x=None, face_y=None))
    return samples


def detect(source, identity, cache_path=None):
    """Per-second face samples for one source, cached inside the job folder."""
    key = _cache_key(identity)
    if cache_path is not None:
        path = Path(cache_path)
        if path.is_file():
            try:
                value = storage.read(path)
            except (ValueError, OSError):
                value = {}
            if (value.get('key') == key and value.get('state') == 'ok'
                    and isinstance(value.get('samples'), list)):
                return value
    try:
        import cv2
    except ImportError:
        return dict(state='unavailable', reason='opencv_missing')
    if not MODEL_PATH.is_file():
        return dict(state='unavailable', reason='model_missing')
    try:
        samples = _measure(source, cv2)
    except Exception as error:  # ffmpeg/OpenCV failure must never break an export
        return dict(state='failed', reason=str(error)[:300])
    if not samples:
        return dict(state='failed', reason='no_frames')
    value = dict(state='ok', version=CACHE_VERSION, key=key,
                 sample_fps=SAMPLE_FPS, samples=samples)
    _cache(cache_path, value)
    return value


def classify(samples, keeps):
    """Classify each keep from the median face height of its samples.

    Face-less samples count as height zero, so a keep with only a small or absent
    face is `tela`. The face anchor (horizontal centre and eye height) is the median
    of the samples that actually found a face.
    """
    result = []
    for keep in keeps:
        left = float(keep['source_start'])
        right = float(keep['source_end'])
        inside = [sample for sample in samples
                  if left <= float(sample.get('t', 0)) < right]
        heights = [float(sample.get('face_height') or 0.0) for sample in inside]
        height = median(heights) if heights else 0.0
        faces = [sample for sample in inside
                 if float(sample.get('face_height') or 0.0) > 0
                 and sample.get('face_x') is not None
                 and sample.get('face_y') is not None]
        if faces:
            x = median(float(sample['face_x']) for sample in faces)
            y = median(float(sample['face_y']) for sample in faces)
        else:
            x, y = .5, ANCHOR_Y
        result.append(dict(
            kind=CAMERA if height >= FACE_HEIGHT_MIN else SCREEN,
            face_height=round(height, 4),
            x=round(min(1.0, max(0.0, x)), 4),
            y=round(min(1.0, max(0.0, y)), 4),
        ))
    return result


def scenes(source, identity, timeline, cache_path=None):
    """Classify every keep, or return `scenes=None` when detection is unavailable."""
    value = detect(source, identity, cache_path)
    if value.get('state') != 'ok':
        return dict(state=value.get('state', 'failed'), scenes=None,
                    reason=value.get('reason'))
    return dict(state='ok', scenes=classify(value.get('samples', []), timeline['keeps']))


def anchors(scenes, count):
    """Normalized (x, y) zoom centres for each keep; `None` when the keep is not zoomed."""
    result = []
    for index in range(count):
        scene = scenes[index] if scenes and index < len(scenes) else None
        if scene and scene.get('kind') == CAMERA:
            result.append((float(scene.get('x', .5)), float(scene.get('y', ANCHOR_Y))))
        else:
            result.append(None)
    return result


def _is_camera(scenes, index):
    return bool(scenes and index < len(scenes)
                and scenes[index].get('kind') == CAMERA)


def plan(timeline, transcript, config, scenes=None, palavras=None):
    """Plano de enquadramento: escala por keep e trocas internas de ênfase.

    Devolve `dict(scales=[...], changes=[[...], ...])`. `scales` é a escala de
    emenda, igual à de antes. `changes[i]` lista as trocas dentro do keep `i`
    (`{inicio, fim, nivel, motivo}`, em tempo de saída), já somadas à escala de
    emenda e limitadas por `MAX_SCALE`.

    Com scene-aware config, só um corte entre dois keeps `camera` alterna a escala;
    um keep `tela` fica em 1.0 e reinicia a alternância. O zoom de ênfase só entra
    em cena `camera` e não começa nem termina a menos de `MIN_HOLD` de outra troca
    de enquadramento (o corte já cobre a ênfase colada nele).
    """
    keeps = timeline['keeps']
    scales = _base_scales(timeline, transcript, config, scenes)
    changes = [[] for _ in keeps]
    if not config or not config.get('zoom_enfase') or not scenes:
        return dict(scales=scales, changes=changes)
    words = palavras if palavras is not None else enfase.palavras_do_transcript(transcript)
    moments = enfase.momentos(words, keeps, config.get('enfase') or {})
    if not moments:
        return dict(scales=scales, changes=changes)
    last_change = None
    for index, keep in enumerate(keeps):
        if index and scales[index] != scales[index - 1]:
            last_change = float(keep['output_start'])
        if not _is_camera(scenes, index):
            continue
        base = scales[index]
        for moment in moments:
            if not keep['output_start'] <= moment['inicio'] < keep['output_end']:
                continue
            inicio = float(moment['inicio'])
            # A entrada do zoom é uma troca de enquadramento: precisa de MIN_HOLD
            # desde a troca anterior (corte ou fim de outro zoom).
            if last_change is not None and inicio - last_change < MIN_HOLD:
                continue
            duracao = float(moment['fim']) - float(moment['inicio'])
            fim = min(float(keep['output_end']), inicio + duracao)
            if fim - inicio < .2:
                continue
            # A volta ao nível anterior também não pode encostar na próxima troca do corte.
            if (index + 1 < len(keeps) and scales[index + 1] != base
                    and keep['output_end'] - fim < MIN_HOLD):
                continue
            nivel = min(MAX_SCALE, base + float(moment['nivel']) - 1.0)
            if nivel <= base:
                continue
            changes[index].append(dict(inicio=round(inicio, 3), fim=round(fim, 3),
                                       nivel=round(nivel, 3), motivo=moment['motivo']))
            last_change = fim
    return dict(scales=scales, changes=changes)


def _base_scales(timeline, transcript, config, scenes):
    """Escala de emenda por keep (1.0 = enquadramento original)."""
    keeps = timeline['keeps']
    if not config or not config.get('enabled') or config.get('scale', 1) <= 1 or len(keeps) < 2:
        return [1.0] * len(keeps)
    scene_aware = bool(config.get('scene_aware'))
    if scene_aware and not scenes:
        # No trustworthy classification: no zoom at all.
        return [1.0] * len(keeps)
    words = [w for s in transcript['segments'] for w in s['words']]
    scales, current, last_change = [1.0], 1.0, 0.0
    for index, (left, right) in enumerate(zip(keeps, keeps[1:]), start=1):
        if scene_aware and not (_is_camera(scenes, index - 1) and _is_camera(scenes, index)):
            if current != 1.0:
                last_change = right['output_start']
            current = 1.0
            scales.append(1.0)
            continue
        start, end = left['source_end'], right['source_start']
        removed_speech = any(min(end, w['end']) - max(start, w['start']) > .05 for w in words)
        visible = removed_speech or end - start >= MIN_REMOVED
        settled = (right['output_start'] - last_change >= MIN_HOLD and
                   right['source_end'] - right['source_start'] >= MIN_HOLD)
        if visible and settled:
            current = config['scale'] if current == 1.0 else 1.0
            last_change = right['output_start']
        scales.append(current)
    return scales


def video_filter(scale, width, height, anchor=None):
    """Crop around the face anchor and scale back; '' when unzoomed.

    The anchor is normalized (x, y) with y at eye height; the crop stays inside the
    frame even when the anchor sits near an edge.
    """
    if scale <= 1.0 or not width or not height:
        return ''
    anchor_x, anchor_y = anchor or (.5, ANCHOR_Y)
    anchor_x = min(1.0, max(0.0, float(anchor_x)))
    anchor_y = min(1.0, max(0.0, float(anchor_y)))
    return (f'crop=w=trunc(iw/{scale:.6f}/2)*2:h=trunc(ih/{scale:.6f}/2)*2:'
            f'x=max(0\\,min(iw-ow\\,{anchor_x:.6f}*iw-ow/2)):'
            f'y=max(0\\,min(ih-oh\\,{anchor_y:.6f}*ih-oh/2)),'
            f'scale={width}:{height}:flags=bicubic,setsar=1')
