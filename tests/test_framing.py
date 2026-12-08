import pytest

from video_editor.analysis import framing
from video_editor.timeline import build_timeline

ON = dict(enabled=True, scale=1.1)
AWARE = dict(enabled=True, scale=1.1, scene_aware=True)


def _transcript(*words):
    return dict(segments=[dict(id='s1', words=[dict(id=f'w{i}', start=a, end=b) for i, (a, b) in enumerate(words)])])


def _timeline():
    cuts = [dict(start=10, end=12), dict(start=20, end=22), dict(start=30, end=32),
            dict(start=40, end=42), dict(start=50, end=52)]
    return build_timeline(60, cuts, 30)


def _scenes(*kinds):
    return [dict(kind=kind, x=.5, y=.4) for kind in kinds]


def test_alternates_only_on_visible_cuts_and_holds_framing():
    words = _transcript((10.2, 10.5), (30.1, 30.4))
    cuts = [dict(start=5, end=5.4),      # short pause: barely visible, keep framing
            dict(start=10, end=10.6),    # removes speech, but the next shot is 0.9 s: no flicker
            dict(start=11.5, end=13),    # 1.5 s of dead air before a long shot: zoom in here
            dict(start=20, end=25),      # long dead air: zoom out
            dict(start=30, end=30.5)]    # removes speech: zoom in
    timeline = build_timeline(60, cuts, 30)
    assert framing.plan(timeline, words, ON)['scales'] == [1.0, 1.0, 1.0, 1.1, 1.0, 1.1]


def test_disabled_or_single_keep_never_zooms():
    timeline = build_timeline(60, [dict(start=10, end=20)], 30)
    assert framing.plan(timeline, _transcript(), dict(enabled=False, scale=1.1))['scales'] == [1.0, 1.0]
    assert framing.plan(build_timeline(60, [], 30), _transcript(), ON)['scales'] == [1.0]


def test_scene_aware_alternates_only_between_consecutive_camera_keeps():
    timeline = _timeline()
    scenes = _scenes('camera', 'camera', 'tela', 'camera', 'camera', 'camera')
    assert framing.plan(timeline, _transcript(), AWARE, scenes)['scales'] == [1.0, 1.1, 1.0, 1.0, 1.1, 1.0]


def test_screen_keep_stays_unzoomed_and_missing_scenes_disable_zoom():
    timeline = _timeline()
    assert framing.plan(timeline, _transcript(), AWARE, _scenes('tela' * 6))['scales'] == [1.0] * 6
    assert framing.plan(timeline, _transcript(), AWARE, None)['scales'] == [1.0] * 6


def test_classify_uses_median_face_height_and_face_anchor():
    samples = [
        dict(t=0, face_height=.30, face_x=.40, face_y=.30),
        dict(t=1, face_height=.32, face_x=.42, face_y=.31),
        dict(t=2, face_height=.28, face_x=.38, face_y=.29),
        dict(t=3, face_height=.10, face_x=.10, face_y=.10),
        dict(t=4, face_height=0.0, face_x=None, face_y=None),
    ]
    keeps = [dict(source_start=0, source_end=3), dict(source_start=3, source_end=5)]
    scenes = framing.classify(samples, keeps)
    assert [scene['kind'] for scene in scenes] == ['camera', 'tela']
    assert scenes[0]['x'] == pytest.approx(.40)
    assert scenes[0]['y'] == pytest.approx(.30)


def test_detection_failure_returns_no_scenes_and_no_zoom(monkeypatch):
    def failing_measure(source, cv2):
        raise RuntimeError('ffmpeg falhou')

    monkeypatch.setattr(framing, '_measure', failing_measure)
    identity = dict(path='missing.mp4', size=1, mtime_ns=2)
    value = framing.scenes('missing.mp4', identity, _timeline(), None)
    assert value['state'] == 'failed' and value['scenes'] is None
    assert framing.plan(_timeline(), _transcript(), AWARE, value['scenes'])['scales'] == [1.0] * 6


def test_detection_cache_is_per_source(tmp_path, monkeypatch):
    calls = []

    def fake_measure(source, cv2):
        calls.append(source)
        return [dict(t=0, face_height=.3, face_x=.5, face_y=.4)]

    monkeypatch.setattr(framing, '_measure', fake_measure)
    cache = tmp_path / 'visual' / 'scenes.json'
    identity = dict(path='raw.mp4', size=1, mtime_ns=2)
    assert framing.detect('raw.mp4', identity, cache)['state'] == 'ok'
    assert framing.detect('raw.mp4', identity, cache)['state'] == 'ok'
    assert len(calls) == 1
    framing.detect('raw.mp4', dict(identity, mtime_ns=3), cache)
    assert len(calls) == 2


def test_preview_uses_the_same_scene_plan(jobs, ready, monkeypatch):
    job = ready(duration=60)
    from video_editor.editing import mutate, view
    mutate(jobs, job['job_id'], dict(expected_revision=0, action='cut', start=10, end=20))
    monkeypatch.setattr(framing, 'scenes', lambda *args, **kwargs: dict(
        state='ok', scenes=[dict(kind='camera', x=.3, y=.2), dict(kind='camera', x=.4, y=.3)]))
    result = view(jobs, job['job_id'])
    assert [keep['scale'] for keep in result['timeline']['keeps']] == [1.0, 1.1]
    assert result['timeline']['keeps'][1]['scale_x'] == .4
    assert result['timeline']['keeps'][1]['scale_y'] == .3


def test_settings_scene_aware_default_and_explicit_false():
    assert framing.settings(dict(punch_in=False))['enabled'] is False
    assert framing.settings(dict())['enabled'] is True
    assert framing.settings(dict(punch_in_scene_aware=False))['enabled'] is False
    assert framing.settings(dict(punch_in=True, punch_in_scene_aware=False))['enabled'] is True
    assert framing.settings(dict(punch_in_scale=3))['scale'] == framing.MAX_SCALE
    assert framing.settings(dict(punch_in_scale=.5))['scale'] == 1.0
    assert framing.settings(dict())['zoom_enfase'] is False
    assert framing.settings(dict(zoom_enfase=True))['zoom_enfase'] is True


def test_anchors_and_filter_center_on_face_and_clamp_to_edges():
    scenes = [dict(kind='camera', x=.2, y=.3), dict(kind='tela', x=.5, y=.4)]
    assert framing.anchors(scenes, 3) == [(.2, .3), None, None]
    value = framing.video_filter(1.1, 1920, 1080, (.2, .3))
    assert '0.200000*iw-ow/2' in value and '0.300000*ih-oh/2' in value
    assert 'scale=1920:1080' in value
    edge = framing.video_filter(1.1, 1920, 1080, (2, -1))
    assert '1.000000*iw-ow/2' in edge and '0.000000*ih-oh/2' in edge
    assert framing.video_filter(1.0, 1920, 1080) == ''
    assert framing.video_filter(1.1, None, None) == ''
