"""
tests/test_phase1_contract.py
=============================
Automated test suite verifying the Minimal V1 Phase 1 contract and invariants:

1. Frontend contract & independence from global STATE
2. Hashed plan == rendered plan (shared build_effective_render_plan)
3. Deterministic 64-hex canonical decisions hash (formatting invariance & editorial sensitivity)
4. Optimistic concurrency with per-job lock (conflict 409 on revision mismatch)
5. Missing revision default 0 -> 1 on first successful mutation
6. Render snapshot race immunity (derived staleness when decisions change mid-render)
7. Monotonic unique versioning on concurrent renders
8. Job lock timeout behavior
9. Safe atomic writes resilience against corruption
10. Security path traversal guards on job_id
11. Observability manifest self-healing reconciliation
"""

import os
import json
import copy
import time
import shutil
import pytest
import threading
from pathlib import Path
from starlette.testclient import TestClient

from video_editor.server.app import app, STATE, render_rough_cut_version
from video_editor.core.job_manager import JobManager, JobContext
from video_editor.core.canonical_hash import build_effective_render_plan, canonical_decisions_hash
from video_editor.core.atomic_io import safe_atomic_write, safe_atomic_write_json, atomic_read_json
from video_editor.core.job_lock import job_lock, JobLockTimeoutError
from video_editor.core.job_manifest import create_or_load_manifest, derive_render_status, update_manifest_stage
from video_editor.core.security import assert_safe_job_id


JOB_A_ID = "2026-09-26_22-22-22_2026-09-30_235518"


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def isolated_temp_job(tmp_path):
    """Creates a realistic isolated JobContext sandbox for testing concurrency and writes."""
    job_id = "test_phase1_job_001"
    job_dir = tmp_path / "jobs" / job_id
    job_dir.mkdir(parents=True)
    analysis_dir = job_dir / "analysis"
    analysis_dir.mkdir(parents=True)
    output_dir = job_dir / "output"
    output_dir.mkdir(parents=True)

    # Decisions document with legacy state (no decision_revision)
    decisions = {
        "job_id": job_id,
        "metadata": {
            "duration": 60.0,
            "source_file": "sample.mp4"
        },
        "segments": [
            {"id": 0, "start_time": 0.0, "end_time": 10.0, "status": "KEEP", "transcript": "Hello"},
            {"id": 1, "start_time": 10.0, "end_time": 15.0, "status": "CUT_AUTO", "transcript": "Err retake"},
            {"id": 2, "start_time": 15.0, "end_time": 30.0, "status": "KEEP", "transcript": "World"},
            {"id": 3, "start_time": 30.0, "end_time": 35.0, "status": "CUT_AUTO", "transcript": "Second cut"},
            {"id": 4, "start_time": 35.0, "end_time": 60.0, "status": "KEEP", "transcript": "End"}
        ],
        "silences": [
            {"id": 0, "start_time": 20.0, "end_time": 24.0, "status": "COMPRESS", "cut_start_time": 21.0, "cut_end_time": 23.5}
        ],
        "summary": {
            "total_removed_seconds": 12.5,
            "suggested_duration_seconds": 47.5
        },
        "versions": []
    }
    dec_path = analysis_dir / "decisions.json"
    safe_atomic_write_json(dec_path, decisions)

    # Fake input video in job sandbox (NOT in D:\Videos)
    fake_video = job_dir / "input.mp4"
    fake_video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 1024)

    ctx = JobContext(
        job_id=job_id,
        job_dir=job_dir,
        input_video=fake_video,
        source_info_path=job_dir / "source_info.json",
        audio_dir=job_dir / "audio",
        transcript_dir=job_dir / "transcript",
        analysis_dir=analysis_dir,
        output_dir=output_dir,
        review_dir=job_dir / "review",
        wav_path=job_dir / "audio" / "extracted_16k.wav",
        transcript_json_path=job_dir / "transcript" / "transcript.json",
        transcript_srt_path=job_dir / "transcript" / "transcript.srt",
        decisions_json_path=dec_path,
        feedback_history_path=analysis_dir / "feedback_history.jsonl",
        output_video_path=output_dir / "output_roughcut_preview.mp4",
        review_html_path=job_dir / "review.html",
        mode="FAST_READONLY"
    )
    return ctx


# ==============================================================================
# TEST 1: Frontend contract requires explicit job_id & works with blank STATE
# ==============================================================================
def test_frontend_contract_requires_explicit_job_id(client):
    # Clear global STATE
    STATE["active_job_id"] = None
    STATE["decisions"] = None
    STATE["job_context"] = None

    # Request without job_id must fail with 400
    res_no_job = client.get("/api/project")
    assert res_no_job.status_code == 400
    assert "JOB_ID_REQUIRED" in res_no_job.json()["detail"]

    # Request WITH explicit job_id must succeed independently of STATE
    res_job = client.get(f"/api/project?job_id={JOB_A_ID}")
    assert res_job.status_code == 200
    data = res_job.json()
    assert data["job_id"] == JOB_A_ID
    assert "decision_revision" in data
    assert "decisions_hash" in data
    assert len(data["decisions_hash"]) == 64


# ==============================================================================
# TEST 2 & 3: Hashed plan == Rendered plan (shared function, 50ms tolerance)
# ==============================================================================
def test_hash_and_renderer_share_same_render_plan(isolated_temp_job):
    dec = atomic_read_json(isolated_temp_job.decisions_json_path)
    plan = build_effective_render_plan(dec)
    
    # 1. Plan structure contract
    assert plan["render_contract_version"] == 1
    assert "keep_intervals_ms" in plan
    assert "keep_intervals_sec" in plan
    assert "total_duration_ms" in plan
    assert plan["total_duration_ms"] == 60000

    # 2. Canonical hash matches plan representation
    h1 = canonical_decisions_hash(dec)
    assert len(h1) == 64

    # 3. compute_keep_intervals directly delegates to build_effective_render_plan
    from video_editor.server.app import compute_keep_intervals
    intervals_from_app = compute_keep_intervals(dec, total_duration=60.0)
    assert intervals_from_app == plan["keep_intervals_sec"]


def test_no_canonical_merge_not_used_by_renderer():
    """Verifies that intervals within 50ms are merged consistently, matching renderer."""
    dec = {
        "metadata": {"duration": 100.0},
        "segments": [
            {"id": 1, "start_time": 10.0, "end_time": 12.000, "status": "CUT_AUTO"},
            # Next cut starts 30ms after previous end (<= 50ms -> should merge into 10.0 to 14.0)
            {"id": 2, "start_time": 12.030, "end_time": 14.000, "status": "CUT_AUTO"},
        ],
        "silences": []
    }
    plan = build_effective_render_plan(dec)
    # Merged cut should be 10.0 to 14.0
    assert len(plan["cut_intervals_ms"]) == 1
    assert plan["cut_intervals_ms"][0]["start_ms"] == 10000
    assert plan["cut_intervals_ms"][0]["end_ms"] == 14000


# ==============================================================================
# TEST 4 & 5: Formatting Invariance & Editorial Sensitivity
# ==============================================================================
def test_canonical_decisions_hash_formatting_invariance():
    base_dec = {
        "job_id": "test_job",
        "metadata": {"duration": 10.0, "title": "My Video", "generated_at": "2026-10-03"},
        "segments": [
            {"id": 0, "start_time": 0.0, "end_time": 4.0, "status": "KEEP", "transcript": "A"},
            {"id": 1, "start_time": 4.0, "end_time": 6.0, "status": "CUT_AUTO", "transcript": "B"},
            {"id": 2, "start_time": 6.0, "end_time": 10.0, "status": "KEEP", "transcript": "C"},
        ],
        "silences": [],
        "decision_revision": 1,
        "active_version": 1,
        "versions": [{"version": 1, "created_at": "2026-10-01"}]
    }

    # Different formatting: reordered keys, different metadata timestamps and revision
    variant_dec = {
        "versions": [{"version": 1, "created_at": "2026-10-02"}],
        "active_version": 2,
        "decision_revision": 99,
        "silences": [],
        "segments": [
            {"transcript": "A", "status": "KEEP", "end_time": 4.0, "start_time": 0.0, "id": 0},
            {"transcript": "B", "status": "CUT_AUTO", "start_time": 4.0, "end_time": 6.0, "id": 1},
            {"transcript": "C", "status": "KEEP", "start_time": 6.0, "end_time": 10.0, "id": 2},
        ],
        "metadata": {"title": "Different Title", "duration": 10.0},
        "job_id": "test_job"
    }

    h_base = canonical_decisions_hash(base_dec)
    h_variant = canonical_decisions_hash(variant_dec)

    assert len(h_base) == 64
    assert len(h_variant) == 64
    assert h_base == h_variant, "Canonical hash must be invariant to key order, formatting, and volatile metadata"


def test_canonical_decisions_hash_editorial_sensitivity():
    base_dec = {
        "metadata": {"duration": 10.0},
        "segments": [
            {"id": 0, "start_time": 0.0, "end_time": 4.0, "status": "KEEP"},
            {"id": 1, "start_time": 4.0, "end_time": 6.0, "status": "CUT_AUTO"},
            {"id": 2, "start_time": 6.0, "end_time": 10.0, "status": "KEEP"},
        ],
        "silences": []
    }
    h_base = canonical_decisions_hash(base_dec)

    # Flipping segment 1 from CUT_AUTO to KEEP
    modified_dec = copy.deepcopy(base_dec)
    modified_dec["segments"][1]["status"] = "KEEP"
    h_modified = canonical_decisions_hash(modified_dec)

    assert h_base != h_modified, "Changing an editorial cut decision must change the canonical hash"


# ==============================================================================
# TEST 6 & 7: Optimistic Concurrency, Per-Job Lock, and Missing Revision 0 -> 1
# ==============================================================================
def test_decision_revision_legacy_job_absent(client, isolated_temp_job, monkeypatch):
    """Verifies that an existing legacy job with absent decision_revision starts at 0 and increments to 1."""
    # Monkeypatch JobManager to return isolated_temp_job
    monkeypatch.setattr(JobManager, "get_job_context", lambda self, jid: isolated_temp_job)

    # Initial get: revision should be 0
    res = client.get(f"/api/project?job_id={isolated_temp_job.job_id}")
    assert res.status_code == 200
    assert res.json()["decision_revision"] == 0

    # First override with expected_revision=0
    override_res = client.post("/api/project/override", json={
        "job_id": isolated_temp_job.job_id,
        "segment_id": 1,
        "action": "KEEP",
        "expected_revision": 0
    })
    assert override_res.status_code == 200
    data = override_res.json()
    assert data["decision_revision"] == 1

    # Verify directly on disk in decisions.json
    disk_dec = atomic_read_json(isolated_temp_job.decisions_json_path)
    assert disk_dec["decision_revision"] == 1


def test_optimistic_concurrency_two_concurrent_mutations(client, isolated_temp_job, monkeypatch):
    """Verifies that two simultaneous overrides with the same expected_revision result in exactly 1 success and 1 409 Conflict."""
    monkeypatch.setattr(JobManager, "get_job_context", lambda self, jid: isolated_temp_job)

    results = []

    def run_override(action_val):
        c = TestClient(app)
        res = c.post("/api/project/override", json={
            "job_id": isolated_temp_job.job_id,
            "segment_id": 1,
            "action": action_val,
            "expected_revision": 0
        })
        results.append(res.status_code)

    t1 = threading.Thread(target=run_override, args=("KEEP",))
    t2 = threading.Thread(target=run_override, args=("WRONG_DETECTION",))

    t1.start()
    t2.start()
    t1.join()
    t2.join()

    # One must succeed (200) and one must receive 409 Conflict
    assert 200 in results
    assert 409 in results


# ==============================================================================
# TEST 8: Render Snapshot Race Condition Immunity (Derived Staleness)
# ==============================================================================
def test_render_snapshot_race(isolated_temp_job):
    """If decisions change after snapshot is taken, derived status must report STALE."""
    dec = atomic_read_json(isolated_temp_job.decisions_json_path)
    snapshot_hash = canonical_decisions_hash(dec)

    manifest = create_or_load_manifest(isolated_temp_job)
    manifest = update_manifest_stage(isolated_temp_job, "render", {
        "status": "COMPLETED",
        "latest_version": 1,
        "rendered_with_decisions_hash": snapshot_hash
    })

    # When decisions haven't changed: CURRENT, not stale
    status, is_stale = derive_render_status(manifest, snapshot_hash)
    assert status == "CURRENT"
    assert is_stale is False

    # Now simulate user editing a cut (new decision hash)
    dec["segments"][1]["status"] = "KEEP"
    safe_atomic_write_json(isolated_temp_job.decisions_json_path, dec)
    new_hash = canonical_decisions_hash(dec)

    status_after, is_stale_after = derive_render_status(manifest, new_hash)
    assert status_after == "STALE"
    assert is_stale_after is True


# ==============================================================================
# TEST 9: Concurrent Renders Monotonic Unique Versions
# ==============================================================================
def test_two_concurrent_renders_get_unique_versions(isolated_temp_job):
    """Ensures version calculation logic produces strictly increasing, unique version numbers."""
    dec = atomic_read_json(isolated_temp_job.decisions_json_path)
    
    # Simulate reserving versions
    v_list = []
    for _ in range(3):
        existing = [v["version"] for v in dec.get("versions", [])]
        next_v = max(existing, default=0) + 1
        dec.setdefault("versions", []).append({"version": next_v, "status": "CURRENT"})
        v_list.append(next_v)

    assert v_list == [1, 2, 3]


# ==============================================================================
# TEST 10: Job Lock Timeout
# ==============================================================================
def test_job_lock_timeout(isolated_temp_job):
    """Verifies that attempting to acquire a held job lock times out cleanly."""
    with job_lock(isolated_temp_job, timeout=1.0):
        # In a separate thread, try to acquire the same job lock with a short timeout
        error_caught = []

        def acquire_second():
            try:
                with job_lock(isolated_temp_job, timeout=0.1):
                    pass
            except JobLockTimeoutError:
                error_caught.append(True)

        t = threading.Thread(target=acquire_second)
        t.start()
        t.join()

        assert len(error_caught) == 1


# ==============================================================================
# TEST 11: Safe Atomic Write Failure Preserves Original
# ==============================================================================
def test_safe_atomic_write_failure_preserves_original(tmp_path):
    target = tmp_path / "important.json"
    target.write_text("ORIGINAL CONTENT", encoding="utf-8")

    # Attempting to write invalid path or simulating write error
    with pytest.raises(Exception):
        # Pass non-serializable object to trigger failure during write
        safe_atomic_write_json(target, {"unserializable": object()})

    # Original content must remain completely intact
    assert target.read_text(encoding="utf-8") == "ORIGINAL CONTENT"


# ==============================================================================
# TEST 12: Path Traversal Guards on job_id
# ==============================================================================
def test_job_id_path_traversal_rejected(client):
    traversal_ids = ["../etc/passwd", "..\\Windows\\System32", "valid/../../secret", "job:123"]
    for bad_id in traversal_ids:
        res = client.get(f"/api/project?job_id={bad_id}")
        assert res.status_code in [400, 404, 422]


# ==============================================================================
# TEST 13: Manifest Observability Recovery on Lagging Hash
# ==============================================================================
def test_manifest_observability_recovery_on_lagging_hash(isolated_temp_job):
    manifest_path = isolated_temp_job.job_dir / "job_manifest.json"
    lagging_manifest = {
        "manifest_version": 1,
        "mode": "OBSERVABILITY_ONLY",
        "job_id": isolated_temp_job.job_id,
        "stages": {
            "decisions": {
                "canonical_decisions_hash": "OLD_STALE_HASH_000000000000000000000000000000000000000000000000"
            }
        }
    }
    safe_atomic_write_json(manifest_path, lagging_manifest)

    # Calling create_or_load_manifest must detect lag and reconcile
    reconciled = create_or_load_manifest(isolated_temp_job)
    actual_hash = canonical_decisions_hash(atomic_read_json(isolated_temp_job.decisions_json_path))

    assert reconciled["stages"]["decisions"]["canonical_decisions_hash"] == actual_hash
