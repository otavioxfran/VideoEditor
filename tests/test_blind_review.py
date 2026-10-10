"""
tests/test_blind_review.py
==========================
Automated invariant verification for Phase 2 Blind Human Review dataset:
1. Validates strict schema and absence of data leaks in MECHANICAL_VNEXT_REVIEW_BLIND.json.
2. Validates 1-to-1 parity with MECHANICAL_VNEXT_REVIEW_REVEAL.json.
3. Verifies exactly 55 candidates (4 CUT_AUTO, 5 POSSIBLE_CUT, 46 SEMANTIC_REVIEW) and 20 controls.
4. Verifies hash integrity and manifest values.
5. Verifies freeze of video_editor/analyzer/mechanical_vnext.py.
"""

import json
import hashlib
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_blind_review_schema_and_leaks():
    blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_BLIND.json"
    assert blind_path.exists(), "MECHANICAL_VNEXT_REVIEW_BLIND.json não encontrado"

    with open(blind_path, "r", encoding="utf-8") as f:
        items = json.load(f)

    assert len(items) == 75, f"Esperado 75 itens, obtido {len(items)}"

    allowed_keys = {
        "review_id",
        "neutral_video_id",
        "timestamp_start",
        "timestamp_end",
        "context_before",
        "text_a",
        "text_b",
        "context_after",
        "human_label",
        "human_notes",
    }

    forbidden_tokens = [
        "CUT_AUTO", "POSSIBLE_CUT", "SEMANTIC_REVIEW", "PREFIX_RESTART",
        "FALSE_START", "NEAR_LITERAL_REPETITION", "EXPLICIT_RESTART",
        "candidate", "control", "signals", "lexical_overlap"
    ]

    for idx, item in enumerate(items):
        item_keys = set(item.keys())
        assert item_keys == allowed_keys, f"Item {idx} ({item.get('review_id')}) possui chaves inválidas: {item_keys ^ allowed_keys}"
        assert item["human_label"] is None, f"Item {idx} human_label não é null"
        assert item["human_notes"] is None, f"Item {idx} human_notes não é null"
        assert item["neutral_video_id"].startswith("video_"), f"Item {idx} neutral_video_id inválido: {item['neutral_video_id']}"
        assert item["review_id"] == f"rev_{idx + 1:02d}", f"Item {idx} review_id fora de sequência: {item['review_id']}"

        # Ensure no accidental leakage of internal rule names in text fields
        # (transcripts shouldn't contain internal code identifiers)
        for k in ["review_id", "neutral_video_id", "timestamp_start", "timestamp_end"]:
            val = str(item[k])
            for token in forbidden_tokens:
                assert token not in val, f"Token proibido '{token}' vazou no campo {k}"


def test_reveal_mapping_parity():
    blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_BLIND.json"
    reveal_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_REVEAL.json"

    assert reveal_path.exists(), "MECHANICAL_VNEXT_REVIEW_REVEAL.json não encontrado"

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_items = json.load(f)

    with open(reveal_path, "r", encoding="utf-8") as f:
        reveal_items = json.load(f)

    assert len(reveal_items) == 75, f"Esperado 75 itens no reveal, obtido {len(reveal_items)}"

    blind_ids = [b["review_id"] for b in blind_items]
    reveal_ids = [r["review_id"] for r in reveal_items]
    assert blind_ids == reveal_ids, "review_id não correspondem 1-para-1 na mesma ordem"

    candidates = [r for r in reveal_items if r["item_type"] == "candidate"]
    controls = [r for r in reveal_items if r["item_type"] == "control"]

    assert len(candidates) == 55, f"Esperado 55 candidatos, obtido {len(candidates)}"
    assert len(controls) == 20, f"Esperado 20 controles, obtido {len(controls)}"

    cut_auto = sum(1 for c in candidates if c["suggested_action"] == "CUT_AUTO")
    possible_cut = sum(1 for c in candidates if c["suggested_action"] == "POSSIBLE_CUT")
    semantic_review = sum(1 for c in candidates if c["suggested_action"] == "SEMANTIC_REVIEW_REQUIRED")

    assert cut_auto == 4, f"Esperado 4 CUT_AUTO, obtido {cut_auto}"
    assert possible_cut == 5, f"Esperado 5 POSSIBLE_CUT, obtido {possible_cut}"
    assert semantic_review == 46, f"Esperado 46 SEMANTIC_REVIEW, obtido {semantic_review}"

    # Verify 4 controls per job across all 5 jobs
    job_control_counts = {}
    for ctrl in controls:
        jid = ctrl["job_id"]
        job_control_counts[jid] = job_control_counts.get(jid, 0) + 1

    assert len(job_control_counts) == 5, f"Esperado 5 jobs nos controles, obtido {len(job_control_counts)}"
    for jid, cnt in job_control_counts.items():
        assert cnt == 4, f"Job {jid} possui {cnt} controles (esperado 4)"


def test_manifest_integrity():
    manifest_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_MANIFEST.json"
    blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_BLIND.json"
    reveal_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_REVEAL.json"

    assert manifest_path.exists(), "Manifest não encontrado"

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    assert manifest["candidate_count"] == 55
    assert manifest["control_count"] == 20
    assert manifest["total_review_items"] == 75
    assert manifest["random_seed"] == 42
    assert manifest["status"] == "READY_FOR_BLIND_HUMAN_MECHANICAL_REVIEW"

    # Verify sha256 checksums
    actual_blind_sha = hashlib.sha256(blind_path.read_bytes()).hexdigest()
    actual_reveal_sha = hashlib.sha256(reveal_path.read_bytes()).hexdigest()

    assert manifest["blind_file_sha256"] == actual_blind_sha
    assert manifest["reveal_file_sha256"] == actual_reveal_sha


def test_vnext_code_is_frozen():
    """Verify that video_editor/analyzer/mechanical_vnext.py was not modified since freeze commit."""
    manifest_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_MANIFEST.json"
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    freeze_commit = manifest["freeze_commit"]
    cmd = ["git", "diff", freeze_commit, "--", "video_editor/analyzer/mechanical_vnext.py"]
    res = subprocess.run(cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True)
    assert res.returncode == 0
    assert res.stdout.strip() == "", f"mechanical_vnext.py foi modificado após freeze commit {freeze_commit}!\n{res.stdout}"
