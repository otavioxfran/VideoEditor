"""
scripts/prepare_final_human_audit.py
====================================
Generates the minimal 16-case human audit dataset for Phase 2.5:
1. Gathers:
   - 4 CUT_AUTO cases (100% of VNext CUT_AUTO)
   - 4 random AUTO_ADJUDICATED_CONSENSUS candidate cases (non-CUT_AUTO)
   - 4 random non-candidate CONTROLS
   - 4 random candidate NATURAL ESCALATIONS (ambiguous cases)
2. Assigns fresh human aliases (human_01 to human_16) with deterministic shuffle (seed 20261004).
3. Produces:
   - MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_BLIND.json (10 keys only, NO original review_id or leak)
   - MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_REVEAL.json (private mapping kept closed)
"""

import sys
import json
import random
import hashlib
from pathlib import Path
from typing import List, Dict, Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RANDOM_SEED = 20261004


def compute_file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_BLIND.json"
    reveal_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_REVEAL.json"
    consensus_path = PROJECT_ROOT / "MECHANICAL_VNEXT_AUTO_CONSENSUS.json"
    judge_a_path = PROJECT_ROOT / "MECHANICAL_VNEXT_JUDGE_A.json"
    judge_b_path = PROJECT_ROOT / "MECHANICAL_VNEXT_JUDGE_B.json"

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_items = {b["review_id"]: b for b in json.load(f)}

    with open(reveal_path, "r", encoding="utf-8") as f:
        reveal_items = {r["review_id"]: r for r in json.load(f)}

    with open(consensus_path, "r", encoding="utf-8") as f:
        consensus_items = {c["review_id"]: c for c in json.load(f)}

    with open(judge_a_path, "r", encoding="utf-8") as f:
        judge_a_items = {j["review_id"]: j for j in json.load(f)}

    with open(judge_b_path, "r", encoding="utf-8") as f:
        judge_b_items = {j["review_id"]: j for j in json.load(f)}

    rng = random.Random(RANDOM_SEED)

    # 1. Pool A: All 4 CUT_AUTO
    pool_a = sorted([
        rid for rid, r in reveal_items.items()
        if r.get("suggested_action") == "CUT_AUTO"
    ])
    assert len(pool_a) == 4, f"Esperado 4 CUT_AUTO, obtido {len(pool_a)}"
    sample_a = pool_a

    # 2. Pool B: 4 random Consensus candidates (non-CUT_AUTO)
    pool_b = sorted([
        rid for rid, c in consensus_items.items()
        if c["adjudication_status"] == "HIGH_CONFIDENCE_CONSENSUS"
        and reveal_items[rid]["item_type"] == "candidate"
        and reveal_items[rid].get("suggested_action") != "CUT_AUTO"
    ])
    sample_b = rng.sample(pool_b, 4)

    # 3. Pool C: 4 random non-candidate controls
    pool_c = sorted([
        rid for rid, r in reveal_items.items()
        if r["item_type"] == "control"
    ])
    sample_c = rng.sample(pool_c, 4)

    # 4. Pool D: 4 random natural escalations (ambiguous candidate cases)
    pool_d = sorted([
        rid for rid, c in consensus_items.items()
        if c["adjudication_status"] == "ESCALATED_TO_HUMAN"
        and reveal_items[rid]["item_type"] == "candidate"
    ])
    sample_d = rng.sample(pool_d, 4)

    # Combine all 16 cases with audit category tag
    audit_cases = []
    for rid in sample_a:
        audit_cases.append((rid, "CUT_AUTO_AUDIT"))
    for rid in sample_b:
        audit_cases.append((rid, "CONSENSUS_AUDIT"))
    for rid in sample_c:
        audit_cases.append((rid, "CONTROL_AUDIT"))
    for rid in sample_d:
        audit_cases.append((rid, "AMBIGUOUS_AUDIT"))

    assert len(audit_cases) == 16, f"Esperado 16 casos, obtido {len(audit_cases)}"
    assert len(set(rid for rid, _ in audit_cases)) == 16, "Casos duplicados detectados!"

    # Deterministic shuffle with seed
    rng.shuffle(audit_cases)

    final_blind_items: List[Dict[str, Any]] = []
    final_reveal_items: List[Dict[str, Any]] = []

    for idx, (orig_rid, audit_cat) in enumerate(audit_cases):
        human_id = f"human_{idx + 1:02d}"
        b = blind_items[orig_rid]
        r = reveal_items[orig_rid]
        c = consensus_items[orig_rid]
        ja = judge_a_items[orig_rid]
        jb = judge_b_items[orig_rid]

        # Strictly blind schema: 10 keys only, NO original review_id, NO engine metadata
        final_blind_items.append({
            "human_review_id": human_id,
            "neutral_video_id": b["neutral_video_id"],
            "timestamp_start": b["timestamp_start"],
            "timestamp_end": b["timestamp_end"],
            "context_before": b["context_before"],
            "text_a": b["text_a"],
            "text_b": b["text_b"],
            "context_after": b["context_after"],
            "human_label": None,
            "human_notes": None
        })

        # Private Reveal mapping
        final_reveal_items.append({
            "human_review_id": human_id,
            "original_review_id": orig_rid,
            "audit_category": audit_cat,
            "candidate_or_control": r["item_type"],
            "job_id": r["job_id"],
            "neutral_video_id": b["neutral_video_id"],
            "vnext_metadata": {
                "candidate_type": r.get("candidate_type"),
                "suggested_action": r.get("suggested_action"),
                "signals": r.get("signals")
            },
            "legacy_decision": r.get("legacy_decision"),
            "judge_metadata": {
                "judge_a_label": ja["label"],
                "judge_a_confidence": ja["confidence"],
                "judge_b_label": jb["label"],
                "judge_b_confidence": jb["confidence"],
                "auto_consensus_status": c["adjudication_status"],
                "auto_consensus_label": c["consensus_label"]
            }
        })

    # Save blind file
    out_blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_BLIND.json"
    with open(out_blind_path, "w", encoding="utf-8") as f:
        json.dump(final_blind_items, f, indent=2, ensure_ascii=False)

    # Save reveal file
    out_reveal_path = PROJECT_ROOT / "MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_REVEAL.json"
    with open(out_reveal_path, "w", encoding="utf-8") as f:
        json.dump(final_reveal_items, f, indent=2, ensure_ascii=False)

    blind_sha = compute_file_sha256(out_blind_path)
    reveal_sha = compute_file_sha256(out_reveal_path)

    print("==================================================")
    print("FINAL 16-CASE HUMAN AUDIT SET GENERATED")
    print("==================================================")
    print(f"Total Cases:            16")
    print(f"CUT_AUTO Audit:         {len(sample_a)} (100% of CUT_AUTO)")
    print(f"Consensus Audit:        {len(sample_b)}")
    print(f"Control Audit:          {len(sample_c)}")
    print(f"Ambiguous Audit:        {len(sample_d)}")
    print(f"Blind File:             {out_blind_path}")
    print(f"Blind File SHA-256:     {blind_sha}")
    print(f"Reveal File:            {out_reveal_path}")
    print(f"Reveal File SHA-256:    {reveal_sha}")


if __name__ == "__main__":
    main()
