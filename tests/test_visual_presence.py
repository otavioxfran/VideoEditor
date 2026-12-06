import numpy as np
import pytest

from video_editor.analysis import visual_presence


BOX = (220.0, 10.0, 70.0, 70.0)


def _frame(person):
    image = np.full(
        (visual_presence.HEIGHT, visual_presence.WIDTH), 100, dtype=np.uint8
    )
    image[:, 205:] = person
    return image


def _samples(entries):
    return [
        dict(
            t=t,
            faces=faces,
            motion=0.0,
            score=0.99 if faces else 0.0,
            gray=_frame(value),
            box=BOX if faces else None,
        )
        for t, faces, value in entries
    ]


def test_runs_ignore_short_gaps_and_measure_long_absence():
    samples = [
        dict(t=0, empty=False, mad=40),
        dict(t=1, empty=True, mad=12),
        dict(t=2, empty=True, mad=13),
        dict(t=3, empty=False, mad=40),
        dict(t=4, empty=True, mad=12),
        dict(t=5, empty=True, mad=12),
        dict(t=6, empty=True, mad=12),
        dict(t=7, empty=False, mad=40),
        dict(t=8, empty=True, mad=12),
        dict(t=9, empty=False, mad=40),
    ]
    result = visual_presence.runs(samples)
    assert [(run["start"], run["end"]) for run in result] == [(4.0, 7.0)]
    assert result[0]["mad"] == 12.0


def test_runs_ignore_two_second_empty_gap():
    samples = [
        dict(t=t, empty=2 <= t <= 3, mad=10, roi_motion=1.0) for t in range(6)
    ]
    assert visual_presence.runs(samples) == []


def test_face_roi_expands_around_face_and_clips_to_frame():
    assert visual_presence._face_roi([BOX]) == pytest.approx(
        [167.5, 0.0, 320.0, 180.0]
    )
    assert visual_presence._face_roi([]) == [0.0, 0.0, 320.0, 180.0]


def test_roi_detects_absence_when_only_the_person_region_changes():
    samples = _samples(
        [
            (0, 1, 220),
            (1, 1, 220),
            (2, 0, 120),
            (3, 0, 120),
            (4, 0, 120),
            (5, 0, 120),
            (6, 1, 220),
            (7, 1, 220),
        ]
    )
    value = visual_presence._evaluate(
        samples, [dict(start=1.5, end=5.5)], 8, "identity", "hash"
    )
    assert value["state"] == "ok"
    assert value["roi"] == [167.5, 0.0, 320.0, 180.0]
    assert value["reference_t"] == 3
    assert [(run["start"], run["end"]) for run in value["absence_runs"]] == [
        (2.0, 6.0)
    ]


def test_static_empty_chair_is_absence():
    samples = _samples(
        [
            (0, 1, 220),
            (1, 1, 220),
            (2, 0, 120),
            (3, 0, 120),
            (4, 0, 120),
            (5, 0, 120),
            (6, 1, 220),
            (7, 1, 220),
        ]
    )
    value = visual_presence._evaluate(
        samples, [dict(start=1.5, end=5.5)], 8, "identity", "hash"
    )
    assert value["state"] == "ok"
    assert value["absence_runs"][0]["seconds"] == 4.0


def test_moving_head_down_without_face_is_not_absence():
    samples = _samples(
        [
            (0, 1, 220),
            (1, 1, 220),
            (2, 0, 120),
            (3, 0, 120),
            (4, 0, 120),
            (5, 0, 120),
            (6, 0, 122),
            (7, 0, 132),
            (8, 0, 122),
            (9, 0, 132),
            (10, 0, 122),
            (11, 0, 132),
            (12, 1, 220),
            (13, 1, 220),
        ]
    )
    value = visual_presence._evaluate(
        samples, [dict(start=1.5, end=5.5)], 14, "identity", "hash"
    )
    assert value["state"] == "ok"
    assert value["reference_t"] == 3
    assert value["absence_runs"] == []


def test_insufficient_separation_reports_face_share_and_no_face_runs():
    samples = _samples(
        [
            (0, 1, 150),
            (1, 1, 150),
            (2, 0, 120),
            (3, 0, 120),
            (4, 0, 120),
            (5, 0, 120),
            (6, 1, 150),
            (7, 1, 150),
            (8, 0, 120),
            (9, 0, 120),
            (10, 0, 120),
        ]
    )
    value = visual_presence._evaluate(
        samples, [dict(start=1.5, end=5.5)], 11, "identity", "hash"
    )
    assert value["state"] == "insufficient_separation"
    assert value["face_share"] == 0.364
    assert [(run["start"], run["end"], run["seconds"]) for run in value["no_face_runs"]] == [
        (2.0, 6.0, 4.0),
        (8.0, 11.0, 3.0),
    ]


def _job_with_words(ready, words, probability=1.0):
    segments = [
        dict(
            start=start,
            end=end,
            text=text,
            words=[
                dict(word=text, start=start, end=end, probability=probability)
            ],
        )
        for text, start, end in words
    ]
    return ready(duration=20, segments=segments)


def test_visual_absence_snaps_to_words_and_stays_review_only(jobs, ready, monkeypatch):
    # The words are unconfident on purpose: this test covers the snapping, not the
    # speech gate. A confident word would now discard the suggestion by design.
    job = _job_with_words(ready, [("fala", 5, 6), ("depois", 8, 9)], probability=.4)
    job_id = job["job_id"]
    info = jobs.info(job_id)
    edit = jobs.read(job_id, "edit.json")
    transcript = jobs.read(job_id, "transcript.json")
    monkeypatch.setattr(
        visual_presence,
        "analyze",
        lambda *args, **kwargs: dict(
            state="ok",
            absence_runs=[
                dict(start=4.5, end=7.0, seconds=2.5, reference_t=4.0, mad=12.0)
            ],
        ),
    )
    result = visual_presence.candidates(jobs, job_id, info, edit, transcript)
    assert len(result) == 1
    suggestion = result[0]
    assert suggestion["kind"] == "visual_absence"
    assert suggestion["auto"] is False
    assert suggestion["start"] == pytest.approx(4.94)
    assert suggestion["end"] == pytest.approx(6.06)
    assert suggestion["removed_word_ids"] == ["s1-w1"]
    assert "Sem rosto" in suggestion["reason"]
    assert suggestion["evidence"]["speech"] == ["fala"]


def test_visual_absence_extends_over_silence_up_to_the_keep_boundary(
    jobs, ready, monkeypatch
):
    job = _job_with_words(ready, [("fala", 5, 6)], probability=.4)
    job_id = job["job_id"]
    info = jobs.info(job_id)
    edit = dict(jobs.read(job_id, "edit.json"), cuts=[dict(start=0, end=4)])
    transcript = jobs.read(job_id, "transcript.json")
    monkeypatch.setattr(
        visual_presence,
        "analyze",
        lambda *args, **kwargs: dict(
            state="ok",
            absence_runs=[
                dict(start=5.2, end=6.4, seconds=2.0, reference_t=5.0, mad=12.0)
            ],
        ),
    )
    result = visual_presence.candidates(jobs, job_id, info, edit, transcript)
    assert result[0]["start"] == pytest.approx(4.0)
    assert result[0]["end"] == pytest.approx(6.06)


def test_visual_absence_skips_a_span_already_cut(jobs, ready, monkeypatch):
    job = _job_with_words(ready, [("fala", 5, 6)])
    job_id = job["job_id"]
    info = jobs.info(job_id)
    edit = dict(jobs.read(job_id, "edit.json"), cuts=[dict(start=0, end=20)])
    transcript = jobs.read(job_id, "transcript.json")
    monkeypatch.setattr(
        visual_presence,
        "analyze",
        lambda *args, **kwargs: dict(
            state="ok",
            absence_runs=[
                dict(start=4.5, end=7.0, seconds=2.5, reference_t=4.0, mad=12.0)
            ],
        ),
    )
    assert visual_presence.candidates(jobs, job_id, info, edit, transcript) == []


def test_visual_absence_requires_a_confident_empty_reference(
    jobs, ready, monkeypatch
):
    job = _job_with_words(ready, [("fala", 5, 6)])
    job_id = job["job_id"]
    info = jobs.info(job_id)
    edit = jobs.read(job_id, "edit.json")
    transcript = jobs.read(job_id, "transcript.json")
    monkeypatch.setattr(
        visual_presence,
        "analyze",
        lambda *args, **kwargs: dict(state="insufficient_separation"),
    )
    assert visual_presence.candidates(jobs, job_id, info, edit, transcript) == []


def _mock_absence(monkeypatch, start, end):
    monkeypatch.setattr(
        visual_presence,
        "analyze",
        lambda *args, **kwargs: dict(
            state="ok",
            absence_runs=[dict(start=start, end=end, seconds=end - start, mad=12.0)],
        ),
    )


def _absence(jobs, job_id, edit=None):
    info = jobs.info(job_id)
    edit = edit or jobs.read(job_id, "edit.json")
    transcript = jobs.read(job_id, "transcript.json")
    return visual_presence.candidates(jobs, job_id, info, edit, transcript)


def test_visual_absence_is_discarded_when_the_span_has_confident_speech(
    jobs, ready, monkeypatch
):
    # Two seconds of speech inside a three-second no-face span: the scene is a
    # full-screen card or a corner webcam, never an empty chair.
    job = _job_with_words(
        ready, [("fala", 4.5, 5.5), ("continua", 5.5, 6.5)], probability=.99
    )
    _mock_absence(monkeypatch, 4.0, 7.0)
    assert _absence(jobs, job["job_id"]) == []


def test_visual_absence_is_discarded_with_many_confident_words_even_if_short(
    jobs, ready, monkeypatch
):
    words = [("palavra", 4.2 + index * .2, 4.3 + index * .2) for index in range(4)]
    job = _job_with_words(ready, words, probability=.8)
    _mock_absence(monkeypatch, 4.0, 7.0)
    assert _absence(jobs, job["job_id"]) == []


def test_visual_absence_is_kept_when_nobody_speaks_over_the_empty_background(
    jobs, ready, monkeypatch
):
    job = _job_with_words(ready, [])
    _mock_absence(monkeypatch, 4.5, 7.0)
    result = _absence(jobs, job["job_id"])
    assert len(result) == 1
    assert result[0]["start"] == pytest.approx(4.1)
    assert result[0]["end"] == pytest.approx(7.4)


def test_camera_source_feeds_the_visual_analysis(jobs, ready, monkeypatch):
    job = _job_with_words(ready, [])
    job_id = job["job_id"]
    camera = dict(path=str(jobs.source_dir / "camera.mp4"), offset=.16)
    info = dict(jobs.info(job_id), camera_source=camera)
    calls = []

    def fake_analyze(source, identity, duration, silences=(), cache_path=None,
                     **kwargs):
        calls.append((source, kwargs.get("camera")))
        return dict(state="ok", absence_runs=[])

    monkeypatch.setattr(visual_presence, "analyze", fake_analyze)
    edit = jobs.read(job_id, "edit.json")
    transcript = jobs.read(job_id, "transcript.json")
    visual_presence.candidates(jobs, job_id, info, edit, transcript)
    assert calls == [(info["source"]["path"], camera)]


def test_analyze_samples_the_camera_file_at_its_offset(monkeypatch):
    seen = {}

    def fake_frames(source, detector, cv2, offset=0.0):
        seen.update(source=str(source), offset=offset)
        return iter([])

    monkeypatch.setattr(visual_presence, "_frames", fake_frames)
    value = visual_presence.analyze(
        "main.mp4", "identity", 10, camera=dict(path="camera.mp4", offset=.17)
    )
    assert seen == dict(source="camera.mp4", offset=.17)
    assert value["state"] == "failed"


def test_cache_distinguishes_main_video_and_camera_source(monkeypatch, tmp_path):
    identities = []

    def fake_frames(source, detector, cv2, offset=0.0):
        return iter(
            [
                (
                    offset,
                    0,
                    0.0,
                    0.0,
                    np.zeros(
                        (visual_presence.HEIGHT, visual_presence.WIDTH), dtype=np.uint8
                    ),
                    None,
                )
            ]
        )

    def fake_evaluate(samples, long_silences, duration, identity, silences_hash):
        identities.append(identity)
        return dict(state="ok")

    monkeypatch.setattr(visual_presence, "_frames", fake_frames)
    monkeypatch.setattr(visual_presence, "_evaluate", fake_evaluate)
    cache = tmp_path / "visual" / "presence.json"
    visual_presence.analyze("main.mp4", "identity", 10, cache_path=cache)
    visual_presence.analyze(
        "main.mp4", "identity", 10, cache_path=cache,
        camera=dict(path="camera.mp4", offset=.16),
    )
    assert len(identities) == 2
    assert identities[0] != identities[1]
