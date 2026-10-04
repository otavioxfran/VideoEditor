import pytest
from starlette.testclient import TestClient
from video_editor.server.app import app, STATE
from video_editor.analyzer.base import DecisionsDoc, VideoMetadata, DecisionsSummary, Segment, SegmentCategory

@pytest.fixture
def client(tmp_path):
    decisions_file = tmp_path / "decisions.json"
    dummy_doc = {
        "version": "1.0.0",
        "metadata": {
            "source_file": str(tmp_path / "sample.mp4"),
            "duration": 20.0,
            "width": 1920,
            "height": 1080,
            "fps": 30.0,
            "audio_channels": 2,
            "sample_rate": 44100,
            "whisper_model": "small",
            "whisper_device": "cuda"
        },
        "summary": {
            "original_duration_seconds": 20.0,
            "suggested_duration_seconds": 16.0,
            "total_removed_seconds": 4.0,
            "total_segments": 2,
            "auto_cuts_count": 1,
            "flags_count": 1,
            "risk_breakdown": {"HIGH": 1}
        },
        "segments": [
            {
                "id": 1,
                "start_time": 0.0,
                "end_time": 4.0,
                "transcript": "Não, pera, vou começar de novo.",
                "category": "CUT_AUTO",
                "status": "CUT_AUTO",
                "cut_reason": "Verbal reset",
                "rule_matched": "VERBAL_RESET",
                "words": []
            },
            {
                "id": 2,
                "start_time": 4.0,
                "end_time": 20.0,
                "transcript": "O político Fulano roubou dinheiro da obra.",
                "category": "LEGAL_REVIEW",
                "status": "KEEP",
                "words": []
            }
        ],
        "flags": [
            {
                "flag_id": "FLAG_002_1",
                "segment_id": 2,
                "start_time": 4.0,
                "end_time": 20.0,
                "transcript": "O político Fulano roubou dinheiro da obra.",
                "category": "LEGAL_REVIEW",
                "risk_level": "HIGH",
                "reason": "Acusação categórica de crime sem fonte oficial.",
                "suggested_action": "Inserir fontes ou ressalvas.",
                "optional_safer_wording": "Segundo investigações, há alegações de irregularidades.",
                "user_override": "PENDING"
            }
        ],
        "auto_cuts": [
            {
                "segment_id": 1,
                "start_time": 0.0,
                "end_time": 4.0,
                "duration": 4.0,
                "transcript": "Não, pera, vou começar de novo.",
                "reason": "Verbal reset",
                "rule": "VERBAL_RESET"
            }
        ],
        "user_overrides": {}
    }

    import json
    with open(decisions_file, "w", encoding="utf-8") as f:
        json.dump(dummy_doc, f)

    jobs_dir = tmp_path / "jobs"
    job_dir = jobs_dir / "job_api_test"
    (job_dir / "analysis").mkdir(parents=True, exist_ok=True)
    (job_dir / "input_original.mp4").write_bytes(b"sample")
    with open(job_dir / "analysis" / "decisions.json", "w", encoding="utf-8") as f:
        json.dump(dummy_doc, f)

    import video_editor.server.app
    import video_editor.core.job_manager
    import video_editor.core.security
    mp = pytest.MonkeyPatch()
    mp.setattr(video_editor.server.app, "JOBS_DIR", jobs_dir)
    mp.setattr(video_editor.core.job_manager, "JOBS_DIR", jobs_dir)
    mp.setattr(video_editor.core.security, "JOBS_DIR", jobs_dir)

    STATE["project_dir"] = tmp_path
    STATE["video_path"] = tmp_path / "sample.mp4"
    STATE["decisions_path"] = decisions_file
    STATE["decisions"] = dummy_doc

    yield TestClient(app)
    mp.undo()

def test_api_get_project(client):
    res = client.get("/api/project")
    assert res.status_code == 200
    data = res.json()
    assert data["summary"]["auto_cuts_count"] == 1
    assert data["summary"]["flags_count"] == 1

def test_api_override_segment_restore_cut(client):
    # Restore segment 1 from CUT_AUTO to KEEP
    payload = {"job_id": "job_api_test", "segment_id": 1, "action": "KEEP"}
    res = client.post("/api/project/override", json=payload)
    assert res.status_code == 200
    summary = res.json()["summary"]
    assert summary["auto_cuts_count"] == 0
    assert summary["total_removed_seconds"] == 0.0
    assert summary["suggested_duration_seconds"] == 20.0

def test_api_override_flag_cut(client):
    # Cut segment 2 via flag decision
    payload = {"job_id": "job_api_test", "flag_id": "FLAG_002_1", "action": "CUT"}
    res = client.post("/api/project/override", json=payload)
    assert res.status_code == 200
    summary = res.json()["summary"]
    # Now segment 2 is cut
    assert summary["auto_cuts_count"] >= 1

def test_api_list_source_videos(client):
    res = client.get("/api/source/videos")
    assert res.status_code == 200
    assert isinstance(res.json(), list)

def test_api_create_job_validation(client):
    res = client.post("/api/jobs/create", json={"video_path": "non_existent_file.mp4", "mode": "FAST_READONLY"})
    assert res.status_code == 400

def test_api_video_stream(client, tmp_path):
    dummy_video = tmp_path / "stream_sample.mp4"
    dummy_video.write_bytes(b"VIDEO_HEADER_AND_STREAM_DATA_CHUNK")
    STATE["video_path"] = dummy_video

    res = client.get("/api/video/stream")
    assert res.status_code in (200, 206)
    assert res.content == b"VIDEO_HEADER_AND_STREAM_DATA_CHUNK"


    # Test Range request
    headers = {"Range": "bytes=0-11"}
    res_range = client.get("/api/video/stream", headers=headers)
    assert res_range.status_code == 206
    assert res_range.content == b"VIDEO_HEADER"

def test_api_markers_endpoints(client, tmp_path, monkeypatch):
    from video_editor.core.job_manager import JobContext
    # Create dummy job directory structure
    job_id = "test_marker_job_001"
    job_dir = tmp_path / job_id
    analysis_dir = job_dir / "analysis"
    analysis_dir.mkdir(parents=True)
    dummy_file = tmp_path / "dummy.mp4"
    dummy_file.write_bytes(b"dummy")

    ctx = JobContext(
        job_id=job_id,
        job_dir=job_dir,
        input_video=dummy_file,
        source_info_path=job_dir / "source_info.json",
        audio_dir=job_dir / "audio",
        transcript_dir=job_dir / "transcript",
        analysis_dir=analysis_dir,
        output_dir=job_dir / "output",
        review_dir=job_dir / "review",
        wav_path=job_dir / "audio" / "extracted_16k.wav",
        transcript_json_path=job_dir / "transcript" / "transcript.json",
        transcript_srt_path=job_dir / "transcript" / "transcript.srt",
        decisions_json_path=analysis_dir / "decisions.json",
        feedback_history_path=analysis_dir / "feedback_history.jsonl",
        output_video_path=job_dir / "output" / "output_roughcut_preview.mp4",
        review_html_path=job_dir / "review" / "review.html",
        mode="FAST_READONLY"
    )
    monkeypatch.setattr("video_editor.core.job_manager.JobManager.get_job_context", lambda self, jid: ctx)
    
    # 1. Initially empty
    res = client.get(f"/api/jobs/{job_id}/markers")
    assert res.status_code == 200
    assert res.json() == []

    # 2. Save markers
    markers_data = [
        {
            "id": 1,
            "roughTime": "02:15",
            "sourceTime": "03:40",
            "roughSeconds": 135.0,
            "sourceSeconds": 220.0,
            "note": "Revisar transição aqui",
            "snippet": "Olá pessoal...",
            "timestamp": "2026-10-01 02:00:00"
        }
    ]
    res_post = client.post(f"/api/jobs/{job_id}/markers", json={"markers": markers_data})
    assert res_post.status_code == 200
    assert res_post.json()["count"] == 1

    # 3. Retrieve saved markers
    res_get = client.get(f"/api/jobs/{job_id}/markers")
    assert res_get.status_code == 200
    saved = res_get.json()
    assert len(saved) == 1
    assert saved[0]["note"] == "Revisar transição aqui"


def test_editorial_review_blind_redaction_and_reveal(tmp_path, monkeypatch):
    """
    REGRESSION TEST:
    Server-side Blind Redaction:
    1. GET review item before vote => internal model fields redacted/absent;
    2. POST human decision;
    3. GET same item after vote => internal analysis revealed.
    """
    import json
    job_id = "test_blind_redaction_job"
    job_dir = tmp_path / "jobs" / job_id
    analysis_dir = job_dir / "analysis"
    analysis_dir.mkdir(parents=True)
    dummy_file = tmp_path / "dummy.mp4"
    dummy_file.write_bytes(b"dummy")

    queue_data = {
        "version": "1.0.0",
        "job_id": job_id,
        "generated_at": "2026-10-02T16:00:00",
        "total_items": 1,
        "candidate_count": 1,
        "control_count": 0,
        "review_set_type": "BLIND_REVIEW_SET",
        "was_blind": True,
        "items": [
            {
                "unit_id": "unit_001",
                "start_time": 10.0,
                "end_time": 25.0,
                "duration": 15.0,
                "text": "Exemplo de transcrição do bloco a ser avaliado.",
                "semantic_role": "ARGUMENT",
                "recommendation": "REDUNDANCY_CANDIDATE",
                "review_category": "CANDIDATE",
                "review_flags": ["HIGH_REDUNDANCY"],
                "why_remove": "Explicação já detalhada no bloco anterior.",
                "why_keep": "Mantém o ritmo enfático da fala.",
                "editorial_conflict": "Trade-off entre concisão e ênfase.",
                "removal_damage": "NONE",
                "removability_score": 0.65,
                "optional_spans": [
                    {
                        "start_time": 20.0,
                        "end_time": 25.0,
                        "duration": 5.0,
                        "text": "do bloco a ser avaliado.",
                        "reason": "Cauda redutível",
                        "removability_score": 0.60,
                        "span_type": "OPTIONAL"
                    }
                ],
                "core_spans": [],
                "all_spans": [],
                "preview_info": {
                    "pre_context_start": 5.0,
                    "pre_context_end": 10.0,
                    "post_context_start": 25.0,
                    "post_context_end": 30.0,
                    "skip_start": 10.0,
                    "skip_end": 25.0,
                    "unit_start": 10.0,
                    "unit_end": 25.0,
                    "shorten_skip_intervals": [{"start": 20.0, "end": 25.0}]
                }
            }
        ]
    }

    q_file = analysis_dir / "human_review_queue.json"
    with open(q_file, "w", encoding="utf-8") as f:
        json.dump(queue_data, f)

    from video_editor.core.job_manager import JobContext
    ctx = JobContext(
        job_id=job_id,
        job_dir=job_dir,
        input_video=dummy_file,
        source_info_path=job_dir / "source_info.json",
        audio_dir=job_dir / "audio",
        transcript_dir=job_dir / "transcript",
        analysis_dir=analysis_dir,
        output_dir=job_dir / "output",
        review_dir=job_dir / "review",
        wav_path=job_dir / "audio" / "extracted_16k.wav",
        transcript_json_path=job_dir / "transcript" / "transcript.json",
        transcript_srt_path=job_dir / "transcript" / "transcript.srt",
        decisions_json_path=analysis_dir / "decisions.json",
        feedback_history_path=analysis_dir / "feedback_history.jsonl",
        output_video_path=job_dir / "output" / "output_roughcut_preview.mp4",
        review_html_path=job_dir / "review" / "review.html",
        mode="FAST_READONLY"
    )
    monkeypatch.setattr("video_editor.core.job_manager.JobManager.get_job_context", lambda self, jid: ctx)

    # Use isolated FeedbackStore memory directory
    mem_dir = tmp_path / "editor_memory"
    monkeypatch.setattr(
        "video_editor.trim.feedback_store.FeedbackStore.__init__",
        lambda self, memory_dir=None: setattr(self, "memory_dir", mem_dir) or setattr(self, "feedback_file", mem_dir / "editorial_trim_feedback.jsonl") or mem_dir.mkdir(parents=True, exist_ok=True)
    )

    client = TestClient(app)

    # 1. GET review item before vote => internal fields must be REDACTED
    res_before = client.get(f"/api/jobs/{job_id}/editorial_review_item/unit_001")
    assert res_before.status_code == 200
    item_before = res_before.json()
    assert item_before["is_redacted"] is True
    assert item_before["recommendation"] == "REDACTED"
    assert item_before["removability_score"] is None
    assert item_before["review_category"] == "REDACTED"
    assert item_before["why_remove"] == "REDACTED"
    assert item_before["why_keep"] == "REDACTED"
    assert item_before["editorial_conflict"] == "REDACTED"
    assert item_before["review_flags"] == []
    assert item_before["optional_spans"] == []

    # Check that in GET editorial_review_queue, unit_001 is also redacted
    res_q_before = client.get(f"/api/jobs/{job_id}/editorial_review_queue")
    assert res_q_before.status_code == 200
    q_items_before = res_q_before.json()["items"]
    assert q_items_before[0]["is_redacted"] is True
    assert q_items_before[0]["recommendation"] == "REDACTED"

    # 2. POST human decision
    post_payload = {
        "job_id": job_id,
        "unit_id": "unit_001",
        "decision": "REMOVE",
        "decision_mode": "DIRECT",
        "was_blind": True,
        "human_reason": "REDUNDANCY"
    }
    res_post = client.post("/api/editorial_trim/feedback", json=post_payload)
    assert res_post.status_code == 200
    post_data = res_post.json()
    assert post_data["success"] is True
    assert post_data["revealed_item"] is not None
    assert post_data["revealed_item"]["recommendation"] == "REDUNDANCY_CANDIDATE"

    # 3. GET same item after vote => internal analysis revealed
    res_after = client.get(f"/api/jobs/{job_id}/editorial_review_item/unit_001")
    assert res_after.status_code == 200
    item_after = res_after.json()
    assert item_after["is_redacted"] is False
    assert item_after["recommendation"] == "REDUNDANCY_CANDIDATE"
    assert item_after["removability_score"] == 0.65
    assert item_after["review_category"] == "CANDIDATE"
    assert "Explicação já detalhada" in item_after["why_remove"]
    assert "Mantém o ritmo" in item_after["why_keep"]
    assert item_after["user_decision"]["human_decision"] == "REMOVE"

    # Check that in GET editorial_review_queue, unit_001 is also revealed
    res_q_after = client.get(f"/api/jobs/{job_id}/editorial_review_queue")
    assert res_q_after.status_code == 200
    q_items_after = res_q_after.json()["items"]
    assert q_items_after[0]["is_redacted"] is False
    assert q_items_after[0]["recommendation"] == "REDUNDANCY_CANDIDATE"

