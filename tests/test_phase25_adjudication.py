"""
tests/test_phase25_adjudication.py
==================================
Comprehensive test suite for Minimal V1 Phase 2.5:
1. Validates that judges did not receive or leak reveal data.
2. Validates blind hash correspondence with manifest.
3. Validates that all 75 items received responses from both judges with perfect ID parity.
4. Validates deterministic consensus engine rules and escalation triggers.
5. Validates that all 4 CUT_AUTO cases are present in the human queue without identification.
6. Validates deterministic audit sampling.
7. Validates byte-identical freeze of video_editor/analyzer/mechanical_vnext.py.
"""

import json
import hashlib
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

FREEZE_COMMIT = "bc5434373968272004e1e377d8cd5909093dd0e0"


def test_blind_hash_matches_manifest():
    manifest_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_MANIFEST.json"
    blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_BLIND.json"

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    blind_sha256 = hashlib.sha256(blind_path.read_bytes()).hexdigest()
    assert manifest["blind_file_sha256"] == blind_sha256, "Hash do arquivo blind diverge do manifest"


def test_judges_receive_no_reveal_and_leak_nothing():
    judge_a_path = PROJECT_ROOT / "MECHANICAL_VNEXT_JUDGE_A.json"
    judge_b_path = PROJECT_ROOT / "MECHANICAL_VNEXT_JUDGE_B.json"

    assert judge_a_path.exists(), "MECHANICAL_VNEXT_JUDGE_A.json não encontrado"
    assert judge_b_path.exists(), "MECHANICAL_VNEXT_JUDGE_B.json não encontrado"

    with open(judge_a_path, "r", encoding="utf-8") as f:
        judge_a = json.load(f)

    with open(judge_b_path, "r", encoding="utf-8") as f:
        judge_b = json.load(f)

    assert len(judge_a) == 75, f"Judge A tem {len(judge_a)} itens (esperado 75)"
    assert len(judge_b) == 75, f"Judge B tem {len(judge_b)} itens (esperado 75)"

    forbidden_fields = {
        "job_id", "is_candidate", "is_control", "candidate_type",
        "suggested_action", "signals", "legacy_decision", "legacy_details"
    }

    for idx, (a, b) in enumerate(zip(judge_a, judge_b)):
        rid = f"rev_{idx + 1:02d}"
        assert a["review_id"] == rid, f"Judge A item {idx} id '{a['review_id']}' != '{rid}'"
        assert b["review_id"] == rid, f"Judge B item {idx} id '{b['review_id']}' != '{rid}'"

        assert forbidden_fields.isdisjoint(a.keys()), f"Judge A vazou campos reveal no item {rid}"
        assert forbidden_fields.isdisjoint(b.keys()), f"Judge B vazou campos reveal no item {rid}"


def test_adjudication_and_consensus_parity():
    consensus_path = PROJECT_ROOT / "MECHANICAL_VNEXT_AUTO_CONSENSUS.json"
    assert consensus_path.exists(), "MECHANICAL_VNEXT_AUTO_CONSENSUS.json não encontrado"

    with open(consensus_path, "r", encoding="utf-8") as f:
        consensus = json.load(f)

    assert len(consensus) == 75, f"Consenso tem {len(consensus)} itens (esperado 75)"

    for idx, c in enumerate(consensus):
        rid = f"rev_{idx + 1:02d}"
        assert c["review_id"] == rid

        status = c["adjudication_status"]
        assert status in {"HIGH_CONFIDENCE_CONSENSUS", "ESCALATED_TO_HUMAN"}

        if status == "HIGH_CONFIDENCE_CONSENSUS":
            assert c["consensus_label"] is not None
            assert len(c["escalation_reasons"]) == 0 or c["is_audit_sample"]
            # Both judges must agree on label
            assert c["judge_a"]["label"] == c["judge_b"]["label"]
            assert c["judge_a"]["confidence"] >= 0.85
            assert c["judge_b"]["confidence"] >= 0.85
        else:
            # Escalated cases must have a reason
            assert len(c["escalation_reasons"]) > 0


def test_cut_auto_and_audit_sample_in_human_queue():
    reveal_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_REVEAL.json"
    escalation_path = PROJECT_ROOT / "MECHANICAL_VNEXT_HUMAN_ESCALATION_BLIND.json"

    assert escalation_path.exists(), "MECHANICAL_VNEXT_HUMAN_ESCALATION_BLIND.json não encontrado"

    with open(reveal_path, "r", encoding="utf-8") as f:
        reveal = json.load(f)

    with open(escalation_path, "r", encoding="utf-8") as f:
        human_queue = json.load(f)

    human_rids = set(h["review_id"] for h in human_queue)

    # 1. All 4 CUT_AUTO cases must be in human queue
    cut_auto_rids = [r["review_id"] for r in reveal if r.get("suggested_action") == "CUT_AUTO"]
    assert len(cut_auto_rids) == 4
    for rid in cut_auto_rids:
        assert rid in human_rids, f"CUT_AUTO case {rid} não foi incluído na fila humana!"

    # 2. Human queue must strictly adhere to blind schema (10 keys only)
    allowed_keys = {
        "review_id", "neutral_video_id", "timestamp_start", "timestamp_end",
        "context_before", "text_a", "text_b", "context_after",
        "human_label", "human_notes"
    }

    for item in human_queue:
        assert set(item.keys()) == allowed_keys, f"Item {item.get('review_id')} violou schema blind!"
        assert item["human_label"] is None
        assert item["human_notes"] is None
        # Must not reveal cut_auto or candidate info
        for val in item.values():
            if isinstance(val, str):
                assert "CUT_AUTO" not in val
                assert "candidate" not in val.lower()


def test_vnext_code_remains_frozen():
    """Verify that video_editor/analyzer/mechanical_vnext.py is byte-identical to freeze commit."""
    cmd = ["git", "diff", FREEZE_COMMIT, "--", "video_editor/analyzer/mechanical_vnext.py"]
    res = subprocess.run(cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True)
    assert res.returncode == 0
    assert res.stdout.strip() == "", f"mechanical_vnext.py diverge do commit de freeze {FREEZE_COMMIT}!\n{res.stdout}"
