"""
scripts/adjudicate_consensus.py
===============================
Consensus engine for Minimal V1 Phase 2.5:
1. Validates Judge A and Judge B outputs against strict schema and 75-item parity.
2. Computes HIGH_CONFIDENCE_CONSENSUS vs ESCALATE_TO_HUMAN per strict rules.
3. Consults REVEAL only to add mandatory audit samples:
   - All 4 VNext CUT_AUTO cases
   - Deterministic sample of candidate consensus cases
   - Deterministic sample of control consensus cases
4. Produces:
   - MECHANICAL_VNEXT_AUTO_CONSENSUS.json (detailed consensus records)
   - MECHANICAL_VNEXT_HUMAN_ESCALATION_BLIND.json (strictly blind human queue)
"""

import sys
import json
import random
from pathlib import Path
from typing import List, Dict, Any, Set

PROJECT_ROOT = Path(__file__).resolve().parent.parent

RANDOM_SEED = 42
ALLOWED_LABELS = {
    "TRUE_RETAKE",
    "KEEP_ELABORATION",
    "KEEP_SPECIFICATION",
    "KEEP_EXAMPLE",
    "KEEP_CONTINUATION",
    "KEEP_INTENTIONAL_REPETITION",
    "OTHER_KEEP",
    "UNCERTAIN"
}


def load_and_validate_judge(path: Path, judge_name: str) -> Dict[str, Dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"{judge_name} file not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        items = json.load(f)

    if len(items) != 75:
        raise ValueError(f"{judge_name} deve conter exatamente 75 itens, obtido {len(items)}")

    by_id = {}
    for idx, item in enumerate(items):
        rid = item.get("review_id")
        expected_rid = f"rev_{idx + 1:02d}"
        if rid != expected_rid:
            raise ValueError(f"{judge_name} item {idx} tem review_id '{rid}', esperado '{expected_rid}'")

        label = item.get("label")
        if label not in ALLOWED_LABELS:
            raise ValueError(f"{judge_name} item {rid} tem label inválido: {label}")

        for bool_field in ["replacement_relation", "information_loss_if_a_removed", "intentional_repetition_possible"]:
            if not isinstance(item.get(bool_field), bool):
                raise ValueError(f"{judge_name} item {rid} campo {bool_field} deve ser booleano")

        conf = item.get("confidence")
        if not isinstance(conf, (int, float)) or not (0.0 <= conf <= 1.0):
            raise ValueError(f"{judge_name} item {rid} confidence inválido: {conf}")

        by_id[rid] = item

    return by_id


def evaluate_consensus(a: Dict[str, Any], b: Dict[str, Any]) -> tuple[bool, str, List[str]]:
    """
    Returns (is_consensus, consensus_label, escalation_reasons)
    """
    reasons = []

    label_a = a["label"]
    label_b = b["label"]
    conf_a = float(a["confidence"])
    conf_b = float(b["confidence"])
    loss_a = bool(a["information_loss_if_a_removed"])
    loss_b = bool(b["information_loss_if_a_removed"])
    rep_rel_a = bool(a["replacement_relation"])
    rep_rel_b = bool(b["replacement_relation"])
    intent_rep_a = bool(a["intentional_repetition_possible"])
    intent_rep_b = bool(b["intentional_repetition_possible"])

    # Rule 1: Identical labels
    if label_a != label_b:
        reasons.append(f"Label divergence: Judge A='{label_a}', Judge B='{label_b}'")

    # Rule 2: Minimum confidence 0.85 in both
    if conf_a < 0.85:
        reasons.append(f"Judge A confidence below 0.85 ({conf_a:.2f})")
    if conf_b < 0.85:
        reasons.append(f"Judge B confidence below 0.85 ({conf_b:.2f})")

    # Rule 3: Neither marked UNCERTAIN
    if label_a == "UNCERTAIN" or label_b == "UNCERTAIN":
        reasons.append("Uncertain label by one or both judges")

    # Rule 4: Agreement on information loss
    if loss_a != loss_b:
        reasons.append(f"Information loss divergence: Judge A={loss_a}, Judge B={loss_b}")

    # Rule 5: Agreement on replacement relation
    if rep_rel_a != rep_rel_b:
        reasons.append(f"Replacement relation divergence: Judge A={rep_rel_a}, Judge B={rep_rel_b}")

    # Rule 6: Intentional repetition doubt
    if intent_rep_a or intent_rep_b:
        reasons.append("Possible intentional repetition flagged by one or both judges")

    # Rule 7: Special strict criteria for TRUE_RETAKE
    if label_a == "TRUE_RETAKE" and label_b == "TRUE_RETAKE":
        if not (rep_rel_a and rep_rel_b):
            reasons.append("TRUE_RETAKE without unanimous replacement_relation=True")
        if loss_a or loss_b:
            reasons.append("TRUE_RETAKE flagged with information loss if removed")
        if intent_rep_a or intent_rep_b:
            reasons.append("TRUE_RETAKE flagged with possible intentional repetition")

    if not reasons:
        return True, label_a, []
    else:
        return False, None, reasons


def run_consensus_engine():
    blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_BLIND.json"
    reveal_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_REVEAL.json"
    judge_a_path = PROJECT_ROOT / "MECHANICAL_VNEXT_JUDGE_A.json"
    judge_b_path = PROJECT_ROOT / "MECHANICAL_VNEXT_JUDGE_B.json"

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_items = json.load(f)
    blind_by_id = {item["review_id"]: item for item in blind_items}

    with open(reveal_path, "r", encoding="utf-8") as f:
        reveal_items = json.load(f)
    reveal_by_id = {item["review_id"]: item for item in reveal_items}

    judges_a = load_and_validate_judge(judge_a_path, "Judge A")
    judges_b = load_and_validate_judge(judge_b_path, "Judge B")

    consensus_records = []
    escalated_review_ids: Set[str] = set()

    consensus_count = 0
    escalated_count = 0

    for idx in range(1, 76):
        rid = f"rev_{idx:02d}"
        a = judges_a[rid]
        b = judges_b[rid]

        is_cons, cons_label, reasons = evaluate_consensus(a, b)

        if is_cons:
            consensus_count += 1
            status = "HIGH_CONFIDENCE_CONSENSUS"
        else:
            escalated_count += 1
            escalated_review_ids.add(rid)
            status = "ESCALATED_TO_HUMAN"

        consensus_records.append({
            "review_id": rid,
            "neutral_video_id": blind_by_id[rid]["neutral_video_id"],
            "adjudication_status": status,
            "consensus_label": cons_label,
            "escalation_reasons": reasons,
            "judge_a": {
                "label": a["label"],
                "confidence": a["confidence"],
                "replacement_relation": a["replacement_relation"],
                "information_loss_if_a_removed": a["information_loss_if_a_removed"],
                "intentional_repetition_possible": a["intentional_repetition_possible"],
                "reason": a["reason"]
            },
            "judge_b": {
                "label": b["label"],
                "confidence": b["confidence"],
                "replacement_relation": b["replacement_relation"],
                "information_loss_if_a_removed": b["information_loss_if_a_removed"],
                "intentional_repetition_possible": b["intentional_repetition_possible"],
                "reason": b["reason"]
            },
            "is_audit_sample": False
        })

    # Consult REVEAL only AFTER adjudication to add mandatory audit cases
    cut_auto_rids = [r["review_id"] for r in reveal_items if r.get("suggested_action") == "CUT_AUTO"]
    assert len(cut_auto_rids) == 4, f"Esperado 4 CUT_AUTO, obtido {len(cut_auto_rids)}"

    for rid in cut_auto_rids:
        escalated_review_ids.add(rid)
        for rec in consensus_records:
            if rec["review_id"] == rid:
                rec["is_audit_sample"] = True
                if rec["adjudication_status"] == "HIGH_CONFIDENCE_CONSENSUS":
                    rec["escalation_reasons"].append("MANDATORY_AUDIT: VNext CUT_AUTO case")

    # Sample candidates with consensus for audit
    rng = random.Random(RANDOM_SEED)
    candidate_consensus_rids = [
        r["review_id"] for r in consensus_records
        if r["adjudication_status"] == "HIGH_CONFIDENCE_CONSENSUS"
        and reveal_by_id[r["review_id"]]["item_type"] == "candidate"
        and r["review_id"] not in escalated_review_ids
    ]
    audit_candidate_sample = rng.sample(sorted(candidate_consensus_rids), min(3, len(candidate_consensus_rids)))
    for rid in audit_candidate_sample:
        escalated_review_ids.add(rid)
        for rec in consensus_records:
            if rec["review_id"] == rid:
                rec["is_audit_sample"] = True
                rec["escalation_reasons"].append("AUDIT_SAMPLE: Candidate with high confidence consensus")

    # Sample controls with consensus for audit
    control_consensus_rids = [
        r["review_id"] for r in consensus_records
        if r["adjudication_status"] == "HIGH_CONFIDENCE_CONSENSUS"
        and reveal_by_id[r["review_id"]]["item_type"] == "control"
        and r["review_id"] not in escalated_review_ids
    ]
    audit_control_sample = rng.sample(sorted(control_consensus_rids), min(2, len(control_consensus_rids)))
    for rid in audit_control_sample:
        escalated_review_ids.add(rid)
        for rec in consensus_records:
            if rec["review_id"] == rid:
                rec["is_audit_sample"] = True
                rec["escalation_reasons"].append("AUDIT_SAMPLE: Control with high confidence consensus")

    # Save MECHANICAL_VNEXT_AUTO_CONSENSUS.json
    consensus_out_path = PROJECT_ROOT / "MECHANICAL_VNEXT_AUTO_CONSENSUS.json"
    with open(consensus_out_path, "w", encoding="utf-8") as f:
        json.dump(consensus_records, f, indent=2, ensure_ascii=False)

    # Build MECHANICAL_VNEXT_HUMAN_ESCALATION_BLIND.json
    human_blind_items = []
    for rid in escalated_review_ids:
        b_item = blind_by_id[rid]
        # Strictly blind schema: 10 keys only
        human_blind_items.append({
            "review_id": b_item["review_id"],
            "neutral_video_id": b_item["neutral_video_id"],
            "timestamp_start": b_item["timestamp_start"],
            "timestamp_end": b_item["timestamp_end"],
            "context_before": b_item["context_before"],
            "text_a": b_item["text_a"],
            "text_b": b_item["text_b"],
            "context_after": b_item["context_after"],
            "human_label": None,
            "human_notes": None
        })

    # Deterministic shuffle so order gives zero clues about escalation reason
    rng_escalate = random.Random(RANDOM_SEED + 100)
    rng_escalate.shuffle(human_blind_items)

    escalation_out_path = PROJECT_ROOT / "MECHANICAL_VNEXT_HUMAN_ESCALATION_BLIND.json"
    with open(escalation_out_path, "w", encoding="utf-8") as f:
        json.dump(human_blind_items, f, indent=2, ensure_ascii=False)

    print("==================================================")
    print("CONSENSUS & ESCALATION PIPELINE EXECUTED")
    print("==================================================")
    print(f"Total Evaluated:              75")
    print(f"High-Confidence Consensus:    {consensus_count}")
    print(f"Naturally Escalated to Human: {escalated_count}")
    print(f"Mandatory CUT_AUTO Audit:     4")
    print(f"Candidate Consensus Audit:    {len(audit_candidate_sample)}")
    print(f"Control Consensus Audit:      {len(audit_control_sample)}")
    print(f"Total in Human Review Queue:  {len(human_blind_items)}")
    print(f"Consensus File:               {consensus_out_path}")
    print(f"Human Blind Queue:            {escalation_out_path}")


if __name__ == "__main__":
    run_consensus_engine()
