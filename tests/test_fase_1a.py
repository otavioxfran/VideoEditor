import json
import pytest
import shutil
from pathlib import Path
from starlette.testclient import TestClient

from config.settings import SOURCE_VIDEOS_DIR
from video_editor.server.app import app, STATE
from video_editor.core.security import (
    assert_safe_job_id,
    assert_safe_write_path,
    assert_safe_ffmpeg_output,
    InvalidJobIdError,
    SourceDirectoryProtectionError
)
from video_editor.core.job_manager import JobManager, JobContext
from video_editor.artifacts.schema import (
    ArtifactEnvelope, ArtifactStatus, ProvenanceMode, InputArtifactRef, ArtifactType, ConfigHashes
)
from video_editor.artifacts.registry import ArtifactRegistry
from video_editor.artifacts.dag import (
    compute_file_sha256, compute_data_sha256, compute_transitive_staleness,
    compute_decisions_hash, canonical_decision_state, get_current_git_commit
)
from video_editor.cut_engine.ffmpeg_renderer import FFmpegRenderer


def _create_dummy_job(jobs_dir: Path, job_id: str, duration: float = 20.0) -> JobContext:
    j_dir = jobs_dir / job_id
    j_dir.mkdir(parents=True, exist_ok=True)
    (j_dir / "analysis").mkdir(parents=True, exist_ok=True)
    (j_dir / "output").mkdir(parents=True, exist_ok=True)
    (j_dir / "transcript").mkdir(parents=True, exist_ok=True)
    (j_dir / "review").mkdir(parents=True, exist_ok=True)

    input_vid = j_dir / "input_original.mp4"
    input_vid.write_bytes(b"dummy mp4 content")

    tx_path = j_dir / "transcript" / "transcript.json"
    raw_segments = [
        {"id": 1, "start": 0.0, "end": 4.0, "text": "Primeiro trecho com reset."},
        {"id": 2, "start": 4.0, "end": 20.0, "text": "Segundo trecho principal."}
    ]
    with open(tx_path, "w", encoding="utf-8") as f:
        json.dump(raw_segments, f)

    dec_path = j_dir / "analysis" / "decisions.json"
    doc_dict = {
        "version": "1.0.0",
        "job_id": job_id,
        "metadata": {
            "source_file": str(input_vid),
            "duration": duration,
            "width": 1920,
            "height": 1080,
            "fps": 30.0
        },
        "summary": {
            "original_duration_seconds": duration,
            "suggested_duration_seconds": duration - 4.0,
            "total_removed_seconds": 4.0,
            "total_segments": 2,
            "auto_cuts_count": 1,
            "possible_cuts_count": 0
        },
        "segments": [
            {
                "id": 1,
                "start_time": 0.0,
                "end_time": 4.0,
                "transcript": "Primeiro trecho com reset.",
                "category": "CUT_AUTO",
                "status": "CUT_AUTO",
                "cut_reason": "Verbal reset"
            },
            {
                "id": 2,
                "start_time": 4.0,
                "end_time": duration,
                "transcript": "Segundo trecho principal.",
                "category": "KEEP",
                "status": "KEEP"
            }
        ],
        "flags": [],
        "silences": [],
        "user_overrides": {},
        "versions": []
    }
    with open(dec_path, "w", encoding="utf-8") as f:
        json.dump(doc_dict, f, indent=2)

    jm = JobManager(jobs_dir=jobs_dir)
    return jm.get_job_context(job_id)


# ==============================================================================
# TEST 1: Cross-Job Isolation (P0 Fix)
# ==============================================================================
def test_cross_job_isolation_and_interleaved_overrides(tmp_path, monkeypatch):
    """
    User A opens job_A, User B opens job_B.
    User A sends override on job_A.
    Assert: job_A decisions changed, job_B decisions did NOT change.
    Interleaved requests operate cleanly with zero cross-job leakage.
    """
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True)
    monkeypatch.setattr("video_editor.server.app.JOBS_DIR", jobs_dir)
    monkeypatch.setattr("video_editor.core.job_manager.JOBS_DIR", jobs_dir)
    monkeypatch.setattr("video_editor.core.security.JOBS_DIR", jobs_dir)

    ctx_a = _create_dummy_job(jobs_dir, "job_alpha")
    ctx_b = _create_dummy_job(jobs_dir, "job_beta")

    client = TestClient(app)

    # 1. User A loads job_alpha, User B loads job_beta
    res_a = client.get("/api/project?job_id=job_alpha")
    assert res_a.status_code == 200
    assert res_a.json()["job_id"] == "job_alpha"

    res_b = client.get("/api/project?job_id=job_beta")
    assert res_b.status_code == 200
    assert res_b.json()["job_id"] == "job_beta"

    # Both jobs start with segment 1 having status CUT_AUTO
    with open(ctx_a.decisions_json_path, "r", encoding="utf-8") as f:
        dec_a_init = json.load(f)
    with open(ctx_b.decisions_json_path, "r", encoding="utf-8") as f:
        dec_b_init = json.load(f)

    assert dec_a_init["segments"][0]["status"] == "CUT_AUTO"
    assert dec_b_init["segments"][0]["status"] == "CUT_AUTO"

    # 2. User A overrides segment 1 on job_alpha to KEEP
    override_a_payload = {
        "job_id": "job_alpha",
        "segment_id": 1,
        "action": "KEEP"
    }
    resp_over_a = client.post("/api/project/override", json=override_a_payload)
    assert resp_over_a.status_code == 200
    assert resp_over_a.json()["status"] == "success"

    # 3. Assert: job_alpha changed, job_beta did NOT change
    with open(ctx_a.decisions_json_path, "r", encoding="utf-8") as f:
        dec_a_after = json.load(f)
    with open(ctx_b.decisions_json_path, "r", encoding="utf-8") as f:
        dec_b_after = json.load(f)

    assert dec_a_after["segments"][0]["status"] == "KEEP"
    assert dec_a_after["user_overrides"]["1"] == "KEEP"

    assert dec_b_after["segments"][0]["status"] == "CUT_AUTO"
    assert "1" not in dec_b_after.get("user_overrides", {})

    # 4. Interleaved: User B overrides segment 1 on job_beta to CREATIVE_PAUSE
    override_b_payload = {
        "job_id": "job_beta",
        "segment_id": 1,
        "action": "CREATIVE_PAUSE"
    }
    resp_over_b = client.post("/api/project/override", json=override_b_payload)
    assert resp_over_b.status_code == 200

    with open(ctx_a.decisions_json_path, "r", encoding="utf-8") as f:
        dec_a_final = json.load(f)
    with open(ctx_b.decisions_json_path, "r", encoding="utf-8") as f:
        dec_b_final = json.load(f)

    assert dec_a_final["segments"][0]["status"] == "KEEP"
    assert dec_b_final["segments"][0]["status"] == "KEEP"
    assert dec_b_final["segments"][0]["category"] == "CREATIVE_PAUSE"

    # 5. Check isolated feedback logs
    assert ctx_a.feedback_history_path.exists()
    assert ctx_b.feedback_history_path.exists()
    with open(ctx_a.feedback_history_path, "r", encoding="utf-8") as fa:
        entries_a = [json.loads(line) for line in fa if line.strip()]
        assert all(e["job_id"] == "job_alpha" for e in entries_a)
    with open(ctx_b.feedback_history_path, "r", encoding="utf-8") as fb:
        entries_b = [json.loads(line) for line in fb if line.strip()]
        assert all(e["job_id"] == "job_beta" for e in entries_b)


# ==============================================================================
# TEST 2: Negative Job ID Security Traversal
# ==============================================================================
def test_job_id_negative_traversal_security(tmp_path):
    """
    Strict validation against directory traversal and dangerous characters in job_id.
    """
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True)

    dangerous_job_ids = [
        "../../etc/passwd",
        "..\\Windows\\System32",
        "valid_job/../../../secret",
        "C:\\Windows",
        "C:/Windows",
        "/etc/passwd",
        "job\x00_test",
        "..",
        ".",
        "",
        "   ",
        "job id with spaces",
        "job*wildcard",
        "job?query"
    ]

    for bad_id in dangerous_job_ids:
        with pytest.raises(InvalidJobIdError):
            assert_safe_job_id(bad_id, jobs_dir=jobs_dir)


# ==============================================================================
# TEST 3: Safe Write Path & FFmpeg Output Protection
# ==============================================================================
def test_ffmpeg_safe_output_protection(tmp_path):
    """
    Verifies that FFmpeg output is never identical to input and never targets SOURCE_VIDEOS_DIR.
    """
    dummy_input = tmp_path / "workspace" / "input.mp4"
    dummy_input.parent.mkdir(parents=True, exist_ok=True)
    dummy_input.write_bytes(b"content")

    # Identical input and output
    with pytest.raises(ValueError, match="não pode ser idêntico"):
        assert_safe_ffmpeg_output(dummy_input, dummy_input)

    # Output directed to protected SOURCE_VIDEOS_DIR
    forbidden_out = SOURCE_VIDEOS_DIR / "inadvertent_output.mp4"
    with pytest.raises(SourceDirectoryProtectionError):
        assert_safe_ffmpeg_output(dummy_input, forbidden_out)

    # Safe destination in workspace succeeds
    safe_out = tmp_path / "workspace" / "output.mp4"
    res = assert_safe_ffmpeg_output(dummy_input, safe_out)
    assert res == safe_out.resolve()


# ==============================================================================
# TEST 4: Artifact Lifecycle & Hashing
# ==============================================================================
def test_artifact_envelope_lifecycle_and_hashing(tmp_path):
    """
    4.1 Lifecycle:
    - Create envelope with CURRENT
    - Alter disk file content
    - Assert status becomes STALE
    - Update envelope with new hash
    - Assert status returns to CURRENT
    """
    job_dir = tmp_path / "job_lifecycle"
    job_dir.mkdir(parents=True)
    dec_file = job_dir / "analysis" / "decisions.json"
    dec_file.parent.mkdir(parents=True)
    dec_file.write_text('{"initial": 1}', encoding="utf-8")

    initial_hash = compute_file_sha256(dec_file)
    registry = ArtifactRegistry(job_dir)

    env = ArtifactEnvelope(
        artifact_id="decisions",
        artifact_type=ArtifactType.DECISIONS,
        schema_version="1.0.0",
        engine_name="AnalysisPipeline",
        engine_version="1.0.0",
        generated_at="2026-10-03T00:00:00",
        git_commit=get_current_git_commit(),
        content_hash=initial_hash,
        relative_path="analysis/decisions.json",
        provenance_mode=ProvenanceMode.REAL
    )
    registry.register_artifact(env)

    # Initially CURRENT
    assert registry.evaluate_status("decisions") == ArtifactStatus.CURRENT

    # Alter disk file content
    dec_file.write_text('{"modified": 2}', encoding="utf-8")
    assert registry.evaluate_status("decisions") == ArtifactStatus.STALE

    # Update envelope
    new_hash = compute_file_sha256(dec_file)
    env.content_hash = new_hash
    registry.register_artifact(env)

    # Back to CURRENT
    assert registry.evaluate_status("decisions") == ArtifactStatus.CURRENT


# ==============================================================================
# TEST 5: Envelope Integrity & Legacy Detection
# ==============================================================================
def test_envelope_integrity_and_legacy_detection(tmp_path):
    """
    4.2 & 4.3:
    - Existing file without envelope detected as UNKNOWN_PROVENANCE or LEGACY, never CURRENT
    - Artifact generated by TitleGeneratorV1 detected as LEGACY, never CURRENT
    - Corrupted registry recovers safely
    """
    job_dir = tmp_path / "job_legacy"
    job_dir.mkdir(parents=True)

    # Create legacy job_metadata.json
    meta_path = job_dir / "job_metadata.json"
    meta_path.write_text('{"display_title": "Video V1"}', encoding="utf-8")

    # Initialize registry on existing workspace
    registry = ArtifactRegistry(job_dir)
    assert "titles" in registry.artifacts
    titles_env = registry.get_envelope("titles")
    assert titles_env.provenance_mode == ProvenanceMode.LEGACY
    assert registry.evaluate_status("titles") == ArtifactStatus.LEGACY

    # Corrupted registry json recovery
    reg_file = job_dir / "artifact_registry.json"
    reg_file.write_text("{CORRUPTED_JSON", encoding="utf-8")
    reg2 = ArtifactRegistry(job_dir)
    assert registry.evaluate_status("nonexistent") == ArtifactStatus.UNKNOWN_PROVENANCE


# ==============================================================================
# TEST 6: Transitive DAG Staleness
# ==============================================================================
def test_transitive_dag_staleness(tmp_path):
    """
    5. Transitive Staleness DAG:
    Chain: transcript -> decisions -> editorial_trim -> render
    When transcript changes:
    decisions becomes STALE
    editorial_trim becomes STALE
    render becomes STALE
    """
    job_dir = tmp_path / "job_dag"
    job_dir.mkdir(parents=True)
    tx_file = job_dir / "transcript" / "transcript.json"
    tx_file.parent.mkdir(parents=True)
    tx_file.write_text('{"transcript": "hello"}', encoding="utf-8")

    dec_file = job_dir / "analysis" / "decisions.json"
    dec_file.parent.mkdir(parents=True)
    dec_file.write_text('{"decisions": [1]}', encoding="utf-8")

    trim_file = job_dir / "analysis" / "editorial_trim.json"
    trim_file.write_text('{"units": []}', encoding="utf-8")

    render_file = job_dir / "output" / "output_roughcut_v1.mp4"
    render_file.parent.mkdir(parents=True)
    render_file.write_bytes(b"rendered mp4")

    reg = ArtifactRegistry(job_dir)

    # 1. Transcript
    tx_hash = compute_file_sha256(tx_file)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="transcript",
        artifact_type=ArtifactType.TRANSCRIPT,
        schema_version="1.0.0",
        engine_name="WhisperTranscriber",
        engine_version="1.0.0",
        generated_at="",
        content_hash=tx_hash,
        relative_path="transcript/transcript.json",
        provenance_mode=ProvenanceMode.REAL
    ))

    # 2. Decisions depends on transcript
    dec_hash = compute_file_sha256(dec_file)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="decisions",
        artifact_type=ArtifactType.DECISIONS,
        schema_version="1.0.0",
        engine_name="AnalysisPipeline",
        engine_version="1.0.0",
        generated_at="",
        content_hash=dec_hash,
        relative_path="analysis/decisions.json",
        inputs=[InputArtifactRef(artifact_id="transcript", artifact_type="TRANSCRIPT", content_hash=tx_hash)],
        provenance_mode=ProvenanceMode.REAL
    ))

    # 3. Editorial Trim depends on decisions
    trim_hash = compute_file_sha256(trim_file)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="editorial_trim",
        artifact_type=ArtifactType.EDITORIAL_TRIM,
        schema_version="1.0.0",
        engine_name="EditorialTrimEngine",
        engine_version="1.1.0",
        generated_at="",
        content_hash=trim_hash,
        relative_path="analysis/editorial_trim.json",
        inputs=[InputArtifactRef(artifact_id="decisions", artifact_type="DECISIONS", content_hash=dec_hash)],
        provenance_mode=ProvenanceMode.REAL
    ))

    # 4. Render depends on decisions
    render_hash = compute_file_sha256(render_file)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="render_v1",
        artifact_type=ArtifactType.RENDER,
        schema_version="1.0.0",
        engine_name="FFmpegRenderer",
        engine_version="1.0.0",
        generated_at="",
        content_hash=render_hash,
        relative_path="output/output_roughcut_v1.mp4",
        inputs=[InputArtifactRef(artifact_id="decisions", artifact_type="DECISIONS", content_hash=dec_hash)],
        provenance_mode=ProvenanceMode.REAL
    ))

    # All initially CURRENT
    assert reg.evaluate_status("transcript") == ArtifactStatus.CURRENT
    assert reg.evaluate_status("decisions") == ArtifactStatus.CURRENT
    assert reg.evaluate_status("editorial_trim") == ArtifactStatus.CURRENT
    assert reg.evaluate_status("render_v1") == ArtifactStatus.CURRENT

    # Test compute_transitive_staleness function
    stale_from_transcript = compute_transitive_staleness(ArtifactType.TRANSCRIPT)
    assert "DECISIONS" in stale_from_transcript
    assert "EDITORIAL_TRIM" in stale_from_transcript
    assert "RENDER" in stale_from_transcript

    # Now mutate transcript on disk
    tx_file.write_text('{"transcript": "mutated hello"}', encoding="utf-8")

    # Transcript is now STALE
    assert reg.evaluate_status("transcript") == ArtifactStatus.STALE
    # Downstream decisions is transitively STALE
    assert reg.evaluate_status("decisions") == ArtifactStatus.STALE
    # Downstream editorial_trim is transitively STALE
    assert reg.evaluate_status("editorial_trim") == ArtifactStatus.STALE
    # Downstream render_v1 is transitively STALE
    assert reg.evaluate_status("render_v1") == ArtifactStatus.STALE


# ==============================================================================
# TEST 7: Render Versioning and Staleness Detection
# ==============================================================================
def test_render_versioning_and_staleness_detection(tmp_path, monkeypatch):
    """
    Renders v1.
    Overrides decision -> decisions_hash changes.
    GET /api/project reports render_status == STALE and v1.status == STALE.
    Renders v2 -> v2 is CURRENT. v1 is preserved intact.
    """
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True)
    monkeypatch.setattr("video_editor.server.app.JOBS_DIR", jobs_dir)
    monkeypatch.setattr("video_editor.core.job_manager.JOBS_DIR", jobs_dir)
    monkeypatch.setattr("video_editor.core.security.JOBS_DIR", jobs_dir)

    ctx = _create_dummy_job(jobs_dir, "job_render")
    client = TestClient(app)

    # Mock FFmpegRenderer.render_rough_cut to simulate video render without external FFmpeg binary
    def mock_render(self, input_video, keep_intervals, output_video, total_duration, padding_seconds=0.0):
        output_video = Path(output_video)
        output_video.parent.mkdir(parents=True, exist_ok=True)
        output_video.write_bytes(b"mocked rough cut video bytes")
        return output_video

    monkeypatch.setattr(FFmpegRenderer, "render_rough_cut", mock_render)

    # 1. Render v1
    res1 = client.post("/api/render", json={"job_id": "job_render"})
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["version"] == 1
    assert data1["render_artifact_id"] == "render_v1"
    assert data1["render_status"] == "CURRENT"

    v1_file = ctx.output_dir / "output_roughcut_v1.mp4"
    assert v1_file.exists()
    v1_bytes = v1_file.read_bytes()

    # 2. Check project endpoint: status is CURRENT
    proj_res = client.get("/api/project?job_id=job_render")
    assert proj_res.status_code == 200
    pdata = proj_res.json()
    assert pdata["render_status"] == "CURRENT"
    assert pdata["versions"][0]["status"] == "CURRENT"
    assert pdata["versions"][0]["is_stale"] is False

    # 3. User overrides a decision
    over_res = client.post("/api/project/override", json={
        "job_id": "job_render",
        "segment_id": 1,
        "action": "KEEP"
    })
    assert over_res.status_code == 200
    assert over_res.json()["render_status"] == "STALE"

    # 4. Check project endpoint again: render_status is now STALE!
    proj_res2 = client.get("/api/project?job_id=job_render")
    pdata2 = proj_res2.json()
    assert pdata2["render_status"] == "STALE"
    assert pdata2["versions"][0]["status"] == "STALE"
    assert pdata2["versions"][0]["is_stale"] is True

    # 5. Render v2
    res2 = client.post("/api/render", json={"job_id": "job_render"})
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["version"] == 2
    assert data2["render_artifact_id"] == "render_v2"
    assert data2["render_status"] == "CURRENT"

    v2_file = ctx.output_dir / "output_roughcut_v2.mp4"
    assert v2_file.exists()
    # v1 file was NOT deleted or overwritten!
    assert v1_file.exists()
    assert v1_file.read_bytes() == v1_bytes


# ==============================================================================
# TEST 8: Blind Human Review Stale Artifact Guard
# ==============================================================================
def test_blind_review_stale_artifact_guard(tmp_path, monkeypatch):
    """
    7. BLIND HUMAN REVIEW GUARD:
    When submitting human feedback via POST /api/editorial_trim/feedback:
    If editorial_trim artifact is CURRENT -> Accepted (HTTP 200)
    If editorial_trim artifact is STALE -> Rejected with HTTP 409 Conflict (STALE_ARTIFACT_ERROR)
    """
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True)
    monkeypatch.setattr("video_editor.server.app.JOBS_DIR", jobs_dir)
    monkeypatch.setattr("video_editor.core.job_manager.JOBS_DIR", jobs_dir)
    monkeypatch.setattr("video_editor.core.security.JOBS_DIR", jobs_dir)

    ctx = _create_dummy_job(jobs_dir, "job_trim_guard")
    client = TestClient(app)

    trim_path = ctx.job_dir / "analysis" / "editorial_trim.json"
    trim_path.write_text('{"units": [{"unit_id": "unit_001"}]}', encoding="utf-8")

    reg = ArtifactRegistry(ctx.job_dir)
    trim_hash = compute_file_sha256(trim_path)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="editorial_trim",
        artifact_type=ArtifactType.EDITORIAL_TRIM,
        schema_version="1.0.0",
        engine_name="EditorialTrimEngine",
        engine_version="1.1.0",
        generated_at="",
        content_hash=trim_hash,
        relative_path="analysis/editorial_trim.json",
        provenance_mode=ProvenanceMode.REAL
    ))

    # Vote when artifact is CURRENT
    feedback_payload = {
        "job_id": "job_trim_guard",
        "unit_id": "unit_001",
        "decision": "KEEP",
        "was_blind": True,
        "human_reason": "PACING"
    }
    resp1 = client.post("/api/editorial_trim/feedback", json=feedback_payload)
    assert resp1.status_code == 200

    # Invalidate editorial_trim (modify disk content so hash differs from envelope)
    trim_path.write_text('{"units": [{"unit_id": "unit_001", "changed": true}]}', encoding="utf-8")
    assert reg.evaluate_status("editorial_trim") == ArtifactStatus.STALE

    # Vote when artifact is STALE -> must be rejected with HTTP 409 Conflict
    resp2 = client.post("/api/editorial_trim/feedback", json=feedback_payload)
    assert resp2.status_code == 409
    assert "STALE_ARTIFACT_ERROR" in resp2.json()["detail"]


# ==============================================================================
# TEST 9: Mandatory job_id on Mutation Routes
# ==============================================================================
def test_mandatory_job_id_rejection_on_mutations(tmp_path, monkeypatch):
    """
    1. JOB_ID OBRIGATÓRIO EM TODA MUTAÇÃO:
    Open Job A, Open Job B.
    Send mutable POST requests without job_id:
    - POST /api/project/override without job_id -> 400 Rejected
    - POST /api/render without job_id -> 400 Rejected
    - Neither job A nor job B modified on disk.
    """
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir(parents=True)
    monkeypatch.setattr("video_editor.server.app.JOBS_DIR", jobs_dir)
    monkeypatch.setattr("video_editor.core.job_manager.JOBS_DIR", jobs_dir)
    monkeypatch.setattr("video_editor.core.security.JOBS_DIR", jobs_dir)

    ctx_a = _create_dummy_job(jobs_dir, "job_mut_a")
    ctx_b = _create_dummy_job(jobs_dir, "job_mut_b")
    client = TestClient(app)

    # Initial state snapshot
    bytes_a_init = ctx_a.decisions_json_path.read_bytes()
    bytes_b_init = ctx_b.decisions_json_path.read_bytes()

    # 1. Override without job_id -> must be rejected with 400
    res_over = client.post("/api/project/override", json={"segment_id": 1, "action": "KEEP"})
    assert res_over.status_code in (400, 422)
    assert "JOB_ID_REQUIRED" in res_over.json().get("detail", "") or "job_id" in res_over.text

    # 2. Render without job_id -> must be rejected with 400
    res_render = client.post("/api/render", json={})
    assert res_render.status_code in (400, 422)
    assert "JOB_ID_REQUIRED" in res_render.json().get("detail", "") or "job_id" in res_render.text

    # Assert neither job was modified
    assert ctx_a.decisions_json_path.read_bytes() == bytes_a_init
    assert ctx_b.decisions_json_path.read_bytes() == bytes_b_init


# ==============================================================================
# TEST 10: Canonical Decisions Hash Immunity to Self-Invalidation
# ==============================================================================
def test_canonical_decisions_hash_immunity_to_self_invalidation():
    """
    4. CANONICAL DECISIONS HASH & SELF-INVALIDATION IMMUNITY:
    A. decisions hash = H1
    B. render v1 adds metadata/version entry to decisions.json
    C. decisions hash continues H1 (proving absence of self-invalidation)
    D. render v1 status CURRENT
    E. alter ONE editorial/mechanical decision affecting output
    F. decisions hash becomes H2 != H1
    G. render v1 becomes STALE
    """
    dec = {
        "metadata": {"duration": 20.0},
        "segments": [
            {"id": 1, "start_time": 0.0, "end_time": 4.0, "status": "CUT_AUTO", "category": "CUT_AUTO"},
            {"id": 2, "start_time": 4.0, "end_time": 20.0, "status": "KEEP", "category": "KEEP"}
        ],
        "silences": [
            {"id": 1, "status": "KEEP", "cut_start_time": None, "cut_end_time": None}
        ],
        "user_overrides": {},
        "versions": []
    }

    # Step A: H1 calculation
    h1 = compute_decisions_hash(dec)
    assert isinstance(h1, str) and len(h1) == 64

    # Step B: Render v1 executes and appends render metadata / version entry
    v1_entry = {
        "version": 1,
        "render_artifact_id": "render_v1",
        "filename": "output_roughcut_v1.mp4",
        "created_at": "2026-10-03T01:00:00",
        "decisions_hash": h1,
        "status": "CURRENT",
        "is_stale": False
    }
    dec["versions"].append(v1_entry)
    dec["active_version"] = 1
    dec["render_status"] = "CURRENT"

    # Step C: Decisions hash continues H1 (zero self-invalidation)
    h1_after = compute_decisions_hash(dec)
    assert h1_after == h1, "Self-invalidation detected: render metadata altered decisions hash!"

    # Step D: Render v1 status is CURRENT
    assert v1_entry["decisions_hash"] == h1_after

    # Step E: Alter ONE editorial/mechanical decision affecting output
    dec["segments"][0]["status"] = "KEEP"

    # Step F: Decisions hash becomes H2 != H1
    h2 = compute_decisions_hash(dec)
    assert h2 != h1

    # Step G: Render v1 becomes STALE
    is_v1_stale = (v1_entry["decisions_hash"] != h2)
    assert is_v1_stale is True


# ==============================================================================
# TEST 11: Config and Engine Staleness
# ==============================================================================
def test_config_and_engine_staleness(tmp_path):
    """
    5. CONFIG / ENGINE STALENESS:
    - Title prompt changed => title stale; transcript NOT stale
    - Persona changed => title/editorial artifacts persona-dependent stale; raw transcript NOT stale
    - Risk engine version changed => risk artifact stale; unrelated render NOT stale
    """
    job_dir = tmp_path / "job_config_staleness"
    job_dir.mkdir(parents=True)
    tx_file = job_dir / "transcript" / "transcript.json"
    tx_file.parent.mkdir(parents=True)
    tx_file.write_text('{"text": "dummy transcript"}', encoding="utf-8")

    titles_file = job_dir / "job_metadata.json"
    titles_file.write_text('{"titles": ["Title 1"]}', encoding="utf-8")

    risk_file = job_dir / "analysis" / "decisions.json"
    risk_file.parent.mkdir(parents=True)
    risk_file.write_text('{"flags": []}', encoding="utf-8")

    render_file = job_dir / "output" / "output_roughcut_v1.mp4"
    render_file.parent.mkdir(parents=True)
    render_file.write_bytes(b"render bytes")

    persona_file = tmp_path / "PERSONA.md"
    persona_file.write_text("Original Persona", encoding="utf-8")
    init_persona_hash = compute_file_sha256(persona_file)

    reg = ArtifactRegistry(job_dir)

    # 1. Transcript (no prompt, no persona dependency)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="transcript",
        artifact_type=ArtifactType.TRANSCRIPT,
        schema_version="1.0.0",
        engine_name="WhisperTranscriber",
        engine_version="1.0.0",
        generated_at="",
        content_hash=compute_file_sha256(tx_file),
        relative_path="transcript/transcript.json",
        provenance_mode=ProvenanceMode.REAL
    ))

    # 2. Titles (depends on prompt and persona)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="titles",
        artifact_type=ArtifactType.TITLES,
        schema_version="1.0.0",
        engine_name="TitleEngineV2",
        engine_version="2.0.0",
        generated_at="",
        content_hash=compute_file_sha256(titles_file),
        relative_path="job_metadata.json",
        config_hashes=ConfigHashes(
            persona_hash=init_persona_hash,
            prompt_hash="prompt_hash_v1"
        ),
        provenance_mode=ProvenanceMode.REAL
    ))

    # 3. Risk (engine_version RiskEngineV2 2.1.0)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="risk_assessment",
        artifact_type=ArtifactType.RISK_ASSESSMENT,
        schema_version="1.0.0",
        engine_name="RiskEngineV2",
        engine_version="2.1.0",
        generated_at="",
        content_hash=compute_file_sha256(risk_file),
        relative_path="analysis/decisions.json",
        provenance_mode=ProvenanceMode.REAL
    ))

    # 4. Render (engine_version FFmpegRenderer 1.0.0)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="render_v1",
        artifact_type=ArtifactType.RENDER,
        schema_version="1.0.0",
        engine_name="FFmpegRenderer",
        engine_version="1.0.0",
        generated_at="",
        content_hash=compute_file_sha256(render_file),
        relative_path="output/output_roughcut_v1.mp4",
        provenance_mode=ProvenanceMode.REAL
    ))

    persona_holder = [init_persona_hash]
    from video_editor.artifacts import registry as reg_module
    old_get_persona_hash = reg_module.get_persona_hash
    reg_module.get_persona_hash = lambda: persona_holder[0]

    try:
        # All initially CURRENT
        assert reg.evaluate_status("transcript") == ArtifactStatus.CURRENT
        assert reg.evaluate_status("titles") == ArtifactStatus.CURRENT
        assert reg.evaluate_status("risk_assessment") == ArtifactStatus.CURRENT
        assert reg.evaluate_status("render_v1") == ArtifactStatus.CURRENT

        # Case A: Title prompt changed
        reg.current_prompt_hashes["TITLES"] = "prompt_hash_v2_new"
        assert reg.evaluate_status("titles") == ArtifactStatus.STALE
        assert reg.evaluate_status("transcript") == ArtifactStatus.CURRENT
        reg.current_prompt_hashes.clear()

        # Case B: Persona changed
        persona_file.write_text("Modified Persona Guidelines", encoding="utf-8")
        new_persona_hash = compute_file_sha256(persona_file)
        persona_holder[0] = new_persona_hash
        assert reg.evaluate_status("titles") == ArtifactStatus.STALE
        assert reg.evaluate_status("transcript") == ArtifactStatus.CURRENT

        # Reset persona
        persona_holder[0] = init_persona_hash

        # Case C: Risk engine version changed (e.g. upgraded to 2.2.0)
        reg.engine_versions["RiskEngineV2"] = "2.2.0"
        assert reg.evaluate_status("risk_assessment") == ArtifactStatus.STALE
        assert reg.evaluate_status("render_v1") == ArtifactStatus.CURRENT
    finally:
        reg_module.get_persona_hash = old_get_persona_hash


# ==============================================================================
# TEST 12: Real Legacy Job Discovery
# ==============================================================================
def test_legacy_real_job_discovery():
    """
    6. LEGACY REAL JOB DISCOVERY:
    Scans the existing real job '2026-09-26_21-22-22_2026-10-01_000634' without regenerating anything.
    Asserts truthful classification:
    - titles V1 = LEGACY
    - un-enveloped artifacts = UNKNOWN_PROVENANCE
    - ZERO artifacts are falsely promoted to CURRENT.
    """
    from config.settings import JOBS_DIR
    real_job_dir = Path(JOBS_DIR) / "2026-09-26_21-22-22_2026-10-01_000634"
    if not real_job_dir.exists():
        pytest.skip("Real legacy job directory not present.")

    # Remove any temporary artifact_registry.json to test raw discovery
    reg_file = real_job_dir / "artifact_registry.json"
    backup_bytes = None
    if reg_file.exists():
        backup_bytes = reg_file.read_bytes()
        reg_file.unlink()

    try:
        reg = ArtifactRegistry(real_job_dir)
        statuses = reg.evaluate_all()

        # Titles produced by TitleGeneratorV1 must be LEGACY
        assert "titles" in statuses
        assert statuses["titles"] == ArtifactStatus.LEGACY.value

        # Legacy transcript and decisions must be UNKNOWN_PROVENANCE
        if "transcript" in statuses:
            assert statuses["transcript"] == ArtifactStatus.UNKNOWN_PROVENANCE.value
        if "decisions" in statuses:
            assert statuses["decisions"] == ArtifactStatus.UNKNOWN_PROVENANCE.value

        # PROVE: ZERO artifacts falsely promoted to CURRENT
        assert ArtifactStatus.CURRENT.value not in statuses.values(), (
            f"Security violation: legacy job artifacts promoted to CURRENT: {statuses}"
        )
    finally:
        if backup_bytes is not None:
            reg_file.write_bytes(backup_bytes)

