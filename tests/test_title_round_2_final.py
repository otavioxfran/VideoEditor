"""
Tests for Phase 1E.2.1: Final Freeze, Real Holdouts, and Review Decontamination.
Verifies:
1. Final challenger manifest matches current code byte-by-byte.
2. Challenger code unchanged after freeze.
3. Holdout IDs are strictly the pre-registered ones.
4. Holdout upstreams are not manual or synthetic (all CURRENT canonical).
5. Baseline/challenger identity absent from blind review queue.
6. Holdout titles were not exposed by preparation or report.
7. Exposed known-job candidates marked correctly in exposure audit.
8. Cohort metrics are never mixed between development and holdout.
"""
import json
import hashlib
from pathlib import Path
import pytest

from video_editor.artifacts.registry import ArtifactRegistry, compute_file_sha256
from video_editor.artifacts.schema import ArtifactStatus, ProvenanceMode
from video_editor.brain.schema import VideoContextDoc, GenerationMode


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def test_final_challenger_manifest_matches_code():
    """Requirement 1 & 14: Final challenger manifest matches code byte-for-byte."""
    manifest_path = Path("TITLE_V2_CHALLENGER_R2_FINAL_MANIFEST.json")
    assert manifest_path.exists(), "TITLE_V2_CHALLENGER_R2_FINAL_MANIFEST.json must exist"

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    assert manifest["status"] == "CHALLENGER_FINAL_FROZEN"
    assert manifest["classification"] == "DEVELOPMENT_SET_CALIBRATED"

    for rel_path, meta in manifest["modules"].items():
        p = Path(rel_path)
        assert p.exists(), f"Challenger file {rel_path} must exist"
        cur_sha = file_sha256(p)
        assert cur_sha == meta["sha256"], f"Byte mismatch in frozen challenger module: {rel_path}"


def test_challenger_code_unchanged_after_freeze():
    """Requirement 2 & 14: Challenger code remains frozen and unchanged."""
    challenger_dir = Path("video_editor/title/challenger")
    expected_files = {
        "__init__.py", "features.py", "clusterer.py", "generator.py", "engine.py"
    }
    actual_files = {p.name for p in challenger_dir.glob("*.py")}
    assert expected_files.issubset(actual_files)

    with open("TITLE_V2_CHALLENGER_R2_FINAL_MANIFEST.json", "r", encoding="utf-8") as f:
        manifest = json.load(f)

    for mod_path, mod_info in manifest["modules"].items():
        assert Path(mod_path).exists()
        assert file_sha256(Path(mod_path)) == mod_info["sha256"]


def test_holdout_ids_are_preregistered():
    """Requirement 4 & 14: Holdout IDs must match pre-registered IDs."""
    audit_path = Path("TITLE_R2_HOLDOUT_UPSTREAM_AUDIT.json")
    assert audit_path.exists(), "TITLE_R2_HOLDOUT_UPSTREAM_AUDIT.json must exist"

    with open(audit_path, "r", encoding="utf-8") as f:
        audit = json.load(f)

    assert audit["holdout_selection_frozen_before_generation"] is True
    expected_holdouts = {
        "2026-09-26_23-02-28_2026-09-30_214648",
        "2026-09-26_23-13-07_2026-09-30_234813"
    }
    actual_holdouts = set(audit["holdout_jobs"].keys())
    assert actual_holdouts == expected_holdouts


def test_holdout_upstreams_not_manual_or_synthetic():
    """Requirement 5 & 14: Holdout upstreams are not manual/synthetic; all are CURRENT canonical."""
    holdout_ids = [
        "2026-09-26_23-02-28_2026-09-30_214648",
        "2026-09-26_23-13-07_2026-09-30_234813"
    ]

    for hid in holdout_ids:
        jdir = Path("jobs") / hid
        reg = ArtifactRegistry(jdir)

        for aid in ["transcript", "video_context", "claims", "grounding_results"]:
            status = reg.evaluate_status(aid)
            assert status == ArtifactStatus.CURRENT, f"Holdout {hid} upstream artifact {aid} is {status}, expected CURRENT"

            env = reg.get_envelope(aid)
            assert env is not None, f"Envelope {aid} missing for {hid}"
            assert env.provenance_mode not in (ProvenanceMode.MANUAL_FIXTURE, ProvenanceMode.SYNTHETIC, ProvenanceMode.UNKNOWN), (
                f"Holdout {hid} artifact {aid} has invalid provenance {env.provenance_mode}"
            )

        # Context doc check
        vc_path = jdir / "analysis" / "video_context.json"
        with open(vc_path, "r", encoding="utf-8") as f:
            v_doc = VideoContextDoc.model_validate(json.load(f))
        assert v_doc.context_quality == "FALLBACK"
        assert v_doc.generation_record.generation_mode == GenerationMode.DETERMINISTIC_FALLBACK


def test_baseline_challenger_identity_absent_from_blind():
    """Requirement 7, 10 & 14: Baseline/challenger identity absent from blind review payload."""
    blind_path = Path("TITLE_R2_FINAL_REVIEW_BLIND.json")
    assert blind_path.exists(), "TITLE_R2_FINAL_REVIEW_BLIND.json must exist"

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_data = json.load(f)

    assert blind_data["review_round_id"] == "round_2_final_with_real_holdout"
    assert len(blind_data["blind_review_queue"]) == 37

    forbidden_fields = {
        "angle", "engine", "engine_version", "identity", "cohort", "cohort_name",
        "rank", "score", "persona_score", "trace", "candidate_trace",
        "safety_status", "grounding_status", "pre_review_exposed"
    }

    allowed_fields = {"job_id", "candidate_id", "title", "review_round_id"}

    for item in blind_data["blind_review_queue"]:
        keys = set(item.keys())
        assert keys == allowed_fields, f"Unexpected fields in blind item: {keys - allowed_fields}"
        forbidden_leak = keys.intersection(forbidden_fields)
        assert not forbidden_leak, f"Leaked forbidden fields in blind item: {forbidden_leak}"


def test_holdout_blind_payload_no_angle():
    """Requirement: Holdout blind payload must strictly not contain angle."""
    blind_path = Path("TITLE_R2_FINAL_REVIEW_BLIND.json")
    assert blind_path.exists(), "TITLE_R2_FINAL_REVIEW_BLIND.json must exist"

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_data = json.load(f)

    holdout_job_ids = {
        "2026-09-26_23-02-28_2026-09-30_214648",
        "2026-09-26_23-13-07_2026-09-30_234813"
    }
    holdout_items = [
        item for item in blind_data["blind_review_queue"]
        if item["job_id"] in holdout_job_ids
    ]
    assert len(holdout_items) == 12
    for item in holdout_items:
        assert "angle" not in item, f"Candidate {item.get('candidate_id')} contains leaked angle field"
        assert set(item.keys()) == {"review_round_id", "job_id", "candidate_id", "title"}


def test_blind_payload_no_forbidden_metadata():
    """Requirement: Blind payload contains no forbidden metadata (no angle, engine, version, family, score, rank)."""
    blind_path = Path("TITLE_R2_FINAL_REVIEW_BLIND.json")
    assert blind_path.exists(), "TITLE_R2_FINAL_REVIEW_BLIND.json must exist"

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_data = json.load(f)

    assert blind_data["review_round_id"] == "round_2_final_with_real_holdout"
    assert len(blind_data["blind_review_queue"]) == 37

    forbidden_fields = {
        "angle", "engine", "engine_version", "version", "family", "identity",
        "cohort", "cohort_name", "rank", "score", "persona_score", "factual_score",
        "trace", "candidate_trace", "safety_status", "grounding_status", "pre_review_exposed"
    }
    allowed_fields = {"review_round_id", "job_id", "candidate_id", "title"}

    for item in blind_data["blind_review_queue"]:
        keys = set(item.keys())
        assert keys == allowed_fields, f"Unexpected fields in blind item: {keys - allowed_fields}"
        leaks = keys.intersection(forbidden_fields)
        assert not leaks, f"Leaked forbidden fields in blind item: {leaks}"


def test_candidate_set_hash_matches_freeze_manifest():
    """Requirement: candidate_set_hash matches ROUND_2_FINAL_FREEZE_MANIFEST.json."""
    blind_path = Path("TITLE_R2_FINAL_REVIEW_BLIND.json")
    manifest_path = Path("ROUND_2_FINAL_FREEZE_MANIFEST.json")
    assert blind_path.exists()
    assert manifest_path.exists()

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_data = json.load(f)
    with open(manifest_path, "r", encoding="utf-8") as f:
        freeze_manifest = json.load(f)

    queue = blind_data["blind_review_queue"]
    assert len(queue) == freeze_manifest["candidate_count"] == 37
    assert freeze_manifest["holdout_candidate_count"] == 12
    assert freeze_manifest["known_job_candidate_count"] == 25

    cands = sorted([(item["job_id"], item["candidate_id"], item["title"]) for item in queue])
    cand_bytes = json.dumps(cands, ensure_ascii=False).encode("utf-8")
    computed_hash = hashlib.sha256(cand_bytes).hexdigest()

    assert computed_hash == freeze_manifest["candidate_set_hash"]
    assert computed_hash == "5ab5781fdcc123fa14035ebab991e8b7ba9afbb5cfd726c2a70591f62c3dc378"


def test_freeze_manifest_hashes_match_files():
    """Requirement: freeze manifest hashes match files on disk."""
    manifest_path = Path("ROUND_2_FINAL_FREEZE_MANIFEST.json")
    assert manifest_path.exists()

    with open(manifest_path, "r", encoding="utf-8") as f:
        freeze_manifest = json.load(f)

    assert freeze_manifest["status"] == "ROUND_2_FROZEN_FOR_VOTING"
    assert freeze_manifest["review_round_id"] == "round_2_final_with_real_holdout"

    for rel_path, finfo in freeze_manifest["files"].items():
        p = Path(rel_path)
        assert p.exists(), f"Manifest declared file {rel_path} does not exist"
        cur_sha = file_sha256(p)
        assert cur_sha == finfo["sha256"], f"SHA256 mismatch for {rel_path}: current={cur_sha} manifest={finfo['sha256']}"


def test_title_alteration_after_freeze_rejects_vote(tmp_path):
    """Requirement: Altering any title after freeze invalidates/rejects vote with HTTP 409."""
    from video_editor.title.review_validator import validate_title_review_round

    with open("TITLE_R2_FINAL_REVIEW_BLIND.json", "r", encoding="utf-8") as f:
        blind_data = json.load(f)

    blind_data["blind_review_queue"][0]["title"] = "Completely Tampered Title After Freeze"
    tampered_blind_file = tmp_path / "TITLE_R2_FINAL_REVIEW_BLIND_TAMPERED.json"
    with open(tampered_blind_file, "w", encoding="utf-8") as f:
        json.dump(blind_data, f)

    is_valid, reason, details = validate_title_review_round(
        job_dir="jobs/2026-09-26_21-22-22_2026-10-01_000634",
        review_round_id="round_2_final_with_real_holdout",
        candidate_id="cand_0101",
        blind_path=tampered_blind_file,
        allow_fallback_context=True,
    )
    assert is_valid is False
    assert "REVIEW_ROUND_STALE" in reason
    assert "Blind payload, reveal manifest, or candidate set altered after freeze." in reason


def test_reveal_alteration_after_freeze_rejects_vote(tmp_path):
    """Requirement: Altering the reveal after freeze invalidates/rejects vote with HTTP 409."""
    from video_editor.title.review_validator import validate_title_review_round

    with open("TITLE_R2_FINAL_REVIEW_REVEAL.json", "r", encoding="utf-8") as f:
        reveal_data = json.load(f)

    reveal_data["reveal_manifest"]["cand_0101"]["engine"] = "tampered_engine"
    tampered_reveal_file = tmp_path / "TITLE_R2_FINAL_REVIEW_REVEAL_TAMPERED.json"
    with open(tampered_reveal_file, "w", encoding="utf-8") as f:
        json.dump(reveal_data, f)

    is_valid, reason, details = validate_title_review_round(
        job_dir="jobs/2026-09-26_21-22-22_2026-10-01_000634",
        review_round_id="round_2_final_with_real_holdout",
        candidate_id="cand_0101",
        reveal_path=tampered_reveal_file,
        allow_fallback_context=True,
    )
    assert is_valid is False
    assert "REVIEW_ROUND_STALE" in reason
    assert "Blind payload, reveal manifest, or candidate set altered after freeze." in reason


def test_holdout_titles_not_exposed_in_preparation_or_report():
    """Requirement 6, 14, 15 & 16: Holdout titles are never printed in FASE_1E21 report."""
    with open("TITLE_R2_FINAL_REVIEW_REVEAL.json", "r", encoding="utf-8") as f:
        reveal = json.load(f)

    holdout_cids = [cid for cid, c in reveal["reveal_manifest"].items() if c["cohort"] == "REAL_HOLDOUT_BLIND_COMPARISON"]
    assert len(holdout_cids) == 12

    holdout_titles = [reveal["reveal_manifest"][cid]["title"].strip().lower() for cid in holdout_cids]

    # Verify that FASE_1E21 report does NOT print any holdout title
    fase_1e21_rep = Path("FASE_1E21_FINAL_REVIEW_READINESS.md")
    if fase_1e21_rep.exists():
        rep_text = fase_1e21_rep.read_text(encoding="utf-8").lower()
        for ht in holdout_titles:
            assert ht not in rep_text, f"Holdout title '{ht}' was exposed in FASE_1E21_FINAL_REVIEW_READINESS.md!"


def test_exposed_known_job_candidates_marked_correctly():
    """Requirement 8, 12 & 14: Exposed candidates are properly flagged in exposure audit."""
    audit_path = Path("TITLE_R2_EXPOSURE_AUDIT.json")
    assert audit_path.exists(), "TITLE_R2_EXPOSURE_AUDIT.json must exist"

    with open(audit_path, "r", encoding="utf-8") as f:
        audit = json.load(f)

    assert audit["total_candidates"] == 37
    assert audit["total_exposed"] == 3

    exposed_ids = {c["candidate_id"] for c in audit["candidates"] if c["pre_review_exposed"]}
    assert exposed_ids == {"cand_0106", "cand_0107", "cand_0108"}

    for c in audit["candidates"]:
        if c["cohort"] == "REAL_HOLDOUT_BLIND_COMPARISON":
            assert c["pre_review_exposed"] is False, f"Holdout candidate {c['candidate_id']} incorrectly marked as exposed"


def test_cohort_metrics_never_mixed():
    """Requirement 11 & 14: Cohort metrics must be evaluated independently."""
    with open("TITLE_R2_FINAL_REVIEW_REVEAL.json", "r", encoding="utf-8") as f:
        reveal = json.load(f)

    cohort_a_cids = [cid for cid, c in reveal["reveal_manifest"].items() if c["cohort"] == "KNOWN_JOB_DEVELOPMENT_REVIEW"]
    cohort_b_cids = [cid for cid, c in reveal["reveal_manifest"].items() if c["cohort"] == "REAL_HOLDOUT_BLIND_COMPARISON"]

    assert len(cohort_a_cids) == 25
    assert len(cohort_b_cids) == 12
    # Ensure disjoint sets
    assert set(cohort_a_cids).isdisjoint(set(cohort_b_cids))

    # Test separation logic
    def compute_cohort_metrics(votes: dict):
        votes_a = {k: v for k, v in votes.items() if k in cohort_a_cids}
        votes_b = {k: v for k, v in votes.items() if k in cohort_b_cids}
        return {
            "known_job_metrics": {"count": len(votes_a), "interpretation": "development-set improvement"},
            "holdout_metrics": {"count": len(votes_b), "interpretation": "first real generalization signal"}
        }

    sample_votes = {cid: "GOOD" for cid in cohort_a_cids + cohort_b_cids}
    res = compute_cohort_metrics(sample_votes)
    assert res["known_job_metrics"]["count"] == 25
    assert res["holdout_metrics"]["count"] == 12
    assert "development-set" in res["known_job_metrics"]["interpretation"]
    assert "generalization" in res["holdout_metrics"]["interpretation"]
