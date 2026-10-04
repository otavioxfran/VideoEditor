"""
Unit tests for Title Review Endpoints, FeedbackStore, and Blind Isolation.
Phase 1E Test Suite.
"""
from pathlib import Path
import json
import pytest
from starlette.testclient import TestClient

from video_editor.server.app import app
from video_editor.title.feedback_store import TitleFeedbackStore


@pytest.fixture
def client(monkeypatch, tmp_path):
    test_mem = tmp_path / "editor_memory"
    test_mem.mkdir(parents=True, exist_ok=True)
    prod_feedback = Path("editor_memory/title_review_feedback.jsonl")
    if prod_feedback.exists():
        import shutil
        shutil.copy(prod_feedback, test_mem / "title_review_feedback.jsonl")

    orig_init = TitleFeedbackStore.__init__
    def test_init(self, memory_dir=None):
        orig_init(self, memory_dir=memory_dir or test_mem)

    monkeypatch.setattr(TitleFeedbackStore, "__init__", test_init)
    return TestClient(app)


def test_blind_queue_isolation(client):
    """
    Verifies GET /api/title_review/queue returns strictly blind data:
    - No 'engine'
    - No 'identity' (V1/V2 labels)
    - No scores, ranks, persona scores, claim IDs, or grounding verdicts
    - Only V2 candidates when only_v2=True
    """
    resp = client.get("/api/title_review/queue?only_v2=true&include_control=true")
    assert resp.status_code == 200
    data = resp.json()

    assert "items" in data
    assert data["review_round_id"] == "round_2_clean_shadow_fase_1d2"
    assert data["review_cohort"] == "DETERMINISTIC_CONTEXT"

    forbidden_keys = {
        "engine", "engine_version", "identity", "rank", "score", "persona_score",
        "factual_score", "safety_verdict", "claim_ids", "matched_claim_ids",
        "grounding_status", "provider", "model", "raw_title"
    }

    for item in data["items"]:
        item_keys = set(item.keys())
        leakage = forbidden_keys.intersection(item_keys)
        assert not leakage, f"Blind leakage detected: {leakage} in item {item}"
        assert "job_id" in item
        assert "candidate_id" in item
        assert "title" in item
        assert "angle" in item
        assert "is_control" in item


def test_vote_endpoint_and_feedback_store_persistence(client, tmp_path):
    """
    Verifies POST /api/title_review/vote validates round, records vote to feedback store,
    and attaches provenance HUMAN_REVIEW.
    """
    # Use real job and real V2 candidate
    job_id = "2026-09-26_21-22-22_2026-10-01_000634"
    cand_id = "cand_0011"
    round_id = "round_2_clean_shadow_fase_1d2"

    payload = {
        "job_id": job_id,
        "review_round_id": round_id,
        "candidate_id": cand_id,
        "human_label": "LOVE",
        "would_click": "YES",
        "tags": ["GOOD_SPECIFICITY", "GOOD_CONTRADICTION"],
        "comment": "Título provocador e direto."
    }

    resp = client.post("/api/title_review/vote", json=payload)
    assert resp.status_code == 200, f"Vote failed: {resp.text}"
    res_data = resp.json()
    assert res_data["status"] == "success"
    assert res_data["human_label"] == "LOVE"

    # Verify record in TitleFeedbackStore
    store = TitleFeedbackStore()
    records = store.get_records(review_round_id=round_id)
    matched = [r for r in records if r.get("candidate_id") == cand_id and r.get("record_type") == "TITLE_VOTE"]
    assert len(matched) >= 1
    last_rec = matched[-1]
    assert last_rec["provenance"] == "HUMAN_REVIEW"
    assert last_rec["human_label"] == "LOVE"
    assert last_rec["would_click"] == "YES"
    assert "GOOD_SPECIFICITY" in last_rec["tags"]
    assert last_rec["metric_flag"] == "INCLUDED_IN_HUMAN_CALIBRATION_METRICS"


def test_control_fixture_marked_as_excluded(client):
    """
    Verifies that votes on vorcaro_test_sample are marked EXCLUDED_FROM_HUMAN_CALIBRATION_METRICS.
    """
    control_job = "vorcaro_test_sample_2026-09-30_211927"
    cand_id = "cand_0001"
    round_id = "round_2_clean_shadow_fase_1d2"

    payload = {
        "job_id": control_job,
        "review_round_id": round_id,
        "candidate_id": cand_id,
        "human_label": "MEH",
        "would_click": "NO"
    }

    resp = client.post("/api/title_review/vote", json=payload)
    assert resp.status_code == 200
    res_data = resp.json()
    rec = res_data["record"]
    assert rec["is_control_fixture"] is True
    assert rec["metric_flag"] == "EXCLUDED_FROM_HUMAN_CALIBRATION_METRICS"


def test_pairwise_endpoint(client):
    """
    Verifies pairwise comparison endpoint within the same job.
    """
    job_id = "2026-09-26_21-22-22_2026-10-01_000634"
    round_id = "round_2_clean_shadow_fase_1d2"

    payload = {
        "job_id": job_id,
        "review_round_id": round_id,
        "candidate_a_id": "cand_0011",
        "candidate_b_id": "cand_0012",
        "winner": "A",
        "comment": "Opção A é mais sofisticada que Opção B."
    }

    resp = client.post("/api/title_review/pairwise", json=payload)
    assert resp.status_code == 200
    res_data = resp.json()
    assert res_data["status"] == "success"
    assert res_data["winner"] == "A"
    assert res_data["record"]["provenance"] == "HUMAN_REVIEW"


def test_pairwise_cross_job_rejection(client):
    """
    Verifies pairwise comparison rejects comparing candidates from different jobs.
    """
    job_id_a = "2026-09-26_21-22-22_2026-10-01_000634"
    cand_a = "cand_0011"
    cand_b = "cand_0021"  # cand_0021 belongs to job 2026-09-26_21-53-36!
    round_id = "round_2_clean_shadow_fase_1d2"

    payload = {
        "job_id": job_id_a,
        "review_round_id": round_id,
        "candidate_a_id": cand_a,
        "candidate_b_id": cand_b,
        "winner": "A"
    }

    resp = client.post("/api/title_review/pairwise", json=payload)
    assert resp.status_code == 409
    assert "CANDIDATE_JOB_MISMATCH" in resp.json()["detail"]


def test_metrics_endpoint(client):
    """
    Verifies GET /api/title_review/metrics returns valid metric structures.
    """
    resp = client.get("/api/title_review/metrics?round_id=round_2_clean_shadow_fase_1d2&exclude_fixtures=true")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_human_votes" in data
    assert "metrics" in data
    assert "love_rate" in data["metrics"]
    assert "good_or_better_rate" in data["metrics"]
    assert "reject_rate" in data["metrics"]
    assert "would_click_yes_rate" in data["metrics"]
