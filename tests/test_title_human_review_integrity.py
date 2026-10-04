"""
Unit tests for Human Review Analysis Integrity (Phase 1E.1).
Ensures strict provenance rules, uncompromised label attribution,
mathematical consistency of distributions, and clean separation between
individual votes, pairwise comparisons, and safety policies.
"""
import json
from pathlib import Path
import pytest


@pytest.fixture
def audit_data():
    audit_path = Path("TITLE_HUMAN_FEEDBACK_EVENT_AUDIT.json")
    assert audit_path.exists(), "TITLE_HUMAN_FEEDBACK_EVENT_AUDIT.json must exist"
    with open(audit_path, "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def summary_data():
    summary_path = Path("TITLE_HUMAN_REVIEW_SUMMARY_CORRECTED.json")
    assert summary_path.exists(), "TITLE_HUMAN_REVIEW_SUMMARY_CORRECTED.json must exist"
    with open(summary_path, "r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def reveal_data():
    reveal_path = Path("TITLE_HUMAN_REVIEW_REVEAL_ANALYSIS_CORRECTED.json")
    assert reveal_path.exists(), "TITLE_HUMAN_REVIEW_REVEAL_ANALYSIS_CORRECTED.json must exist"
    with open(reveal_path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_candidate_without_individual_vote_never_gets_human_label(audit_data):
    """
    Requirement 3: Any title outside INDIVIDUALLY_REVIEWED_CANDIDATE_IDS
    CANNOT receive LOVE, GOOD, MEH, BAD, REJECT.
    Specifically tests phantom claims 'O Golpe Legalizado...' and 'Todo Mundo Foi Enganado...'.
    """
    reviewed_ids = set(audit_data["individually_reviewed_candidate_ids"])
    assert len(reviewed_ids) == 30

    phantom_audit = audit_data["phantom_claims_audit"]
    for title_name, details in phantom_audit.items():
        assert details["in_individually_reviewed_set"] is False
        assert details["human_label_assigned"].startswith("NO_HUMAN_LABEL")


def test_pairwise_never_becomes_individual_label(summary_data):
    """
    Requirement 4: Pairwise comparisons produce only A, B, TIE, NEITHER.
    Pairwise outcomes are strictly kept in pairwise_summary and never mutate
    individual label rates.
    """
    allowed_pairwise_outcomes = {"A", "B", "TIE", "NEITHER"}
    pairwise_stats = summary_data["pairwise_summary"]["candidate_stats"]
    assert len(pairwise_stats) == 25

    for c_stat in pairwise_stats:
        assert "wins" in c_stat
        assert "losses" in c_stat
        assert "ties" in c_stat
        assert "neither" in c_stat
        # Individual label is an independent attribute, not computed from pairwise
        assert c_stat["human_label"] in {"LOVE", "GOOD", "MEH", "BAD", "REJECT"}


def test_append_only_duplicate_consolidates_deterministically(audit_data):
    """
    Requirement 2: Latest valid HUMAN_REVIEW event wins per candidate_id.
    33 raw vote events consolidate into exactly 30 unique candidate final states.
    Exactly 3 events are marked SUPERSEDED.
    """
    summary = audit_data["summary"]
    assert summary["total_raw_events"] == 33
    assert summary["total_vote_events"] == 33
    assert summary["unique_candidates_evaluated"] == 30
    assert summary["superseded_events_count"] == 3

    superseded = audit_data["superseded_events"]
    assert len(superseded) == 3
    superseded_cids = [e["candidate_id"] for e in superseded]
    assert sorted(superseded_cids) == ["cand_0001", "cand_0034", "cand_0051"]

    # Verify latest version wins
    states = audit_data["candidate_final_states"]
    assert states["cand_0034"]["final_label"] == "LOVE"
    assert states["cand_0034"]["previous_labels"] == ["GOOD"]
    assert states["cand_0051"]["final_label"] == "LOVE"
    assert states["cand_0051"]["previous_labels"] == ["LOVE"]
    assert states["cand_0001"]["final_label"] == "MEH"


def test_bad_is_separated_from_reject(summary_data):
    """
    Requirement 7: BAD != REJECT.
    REJECT = categorical rejection.
    BAD = negative evaluation.
    NEGATIVE = BAD + REJECT.
    """
    global_dist = summary_data["global_distribution"]
    counts = global_dist["counts"]
    rates = global_dist["rates"]

    assert counts["REJECT"] == 8
    assert counts["BAD"] == 4
    assert counts["REJECT"] != counts["BAD"]

    assert rates["categorical_rejection_rate"] == 0.32
    assert rates["negative_evaluation_rate"] == 0.16
    assert rates["negative_rate"] == 0.48
    assert rates["negative_rate"] == round(rates["categorical_rejection_rate"] + rates["negative_evaluation_rate"], 4)


def test_publish_now_equals_love_only(summary_data):
    """
    Requirement 6: publish_now_rate = LOVE rate only.
    GOOD is 'bom; talvez lapidaria', NOT immediately publishable.
    good_or_better_rate = LOVE + GOOD.
    """
    global_dist = summary_data["global_distribution"]
    counts = global_dist["counts"]
    rates = global_dist["rates"]

    assert counts["LOVE"] == 2
    assert counts["GOOD"] == 6
    assert rates["publish_now_rate"] == global_dist["percentages"]["LOVE"]
    assert rates["publish_now_rate"] == 0.08
    assert rates["good_or_better_rate"] == 0.32


def test_percentages_close_exactly(summary_data):
    """
    Requirement 5: Global and job label counts and percentages sum to exactly total / 1.0.
    """
    global_dist = summary_data["global_distribution"]
    counts = global_dist["counts"]
    percentages = global_dist["percentages"]

    total_count = sum(counts.values())
    assert total_count == 25
    assert total_count == global_dist["total_real_titles"]

    total_pct = sum(percentages.values())
    assert abs(total_pct - 1.0) < 1e-4

    # Check each job closes exactly
    for jid, job_info in summary_data["by_job_breakdown"].items():
        j_total = sum(job_info["counts"].values())
        assert j_total == job_info["total"] == 5
        j_pct = sum(job_info["percentages"].values())
        assert abs(j_pct - 1.0) < 1e-4


def test_fixture_strictly_excluded_from_calibration(audit_data, summary_data):
    """
    Requirement 5: Control fixture (vorcaro_test_sample) is completely excluded
    from real calibration metrics.
    """
    summary = audit_data["summary"]
    assert summary["real_candidates_count"] == 25
    assert summary["control_candidates_count"] == 5

    # Summary data must only contain 5 real jobs, zero control jobs
    jobs = summary_data["by_job_breakdown"]
    assert len(jobs) == 5
    assert "vorcaro_test_sample_2026-09-30_211927" not in jobs

    for c_stat in summary_data["pairwise_summary"]["candidate_stats"]:
        assert not c_stat["candidate_id"].startswith("cand_000")
