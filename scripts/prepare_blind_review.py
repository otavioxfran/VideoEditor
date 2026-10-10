"""
scripts/prepare_blind_review.py
===============================
Prepares the blind human review queue for Minimal V1 Phase 2:
1. Gathers all 55 candidates across the 5 evaluation jobs (100% CUT_AUTO, POSSIBLE_CUT, SEMANTIC_REVIEW).
2. Deterministically selects 20 non-candidate adjacent controls (4 per job, seed 42, no text inspection).
3. Randomly shuffles the 75 items with fixed seed 42 and assigns neutral review IDs.
4. Generates:
   - MECHANICAL_VNEXT_REVIEW_BLIND.json (strictly blind schema, NO leaks)
   - MECHANICAL_VNEXT_REVIEW_REVEAL.json (hidden mapping, kept closed during review)
   - MECHANICAL_VNEXT_REVIEW_MANIFEST.json (integrity manifest with commit, counts, sha256)
"""

import sys
import json
import random
import hashlib
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from video_editor.core.job_manager import JobManager
from video_editor.core.atomic_io import safe_atomic_write_json

FREEZE_COMMIT = "bc5434373968272004e1e377d8cd5909093dd0e0"
RANDOM_SEED = 42

EVALUATION_JOB_IDS = [
    "2026-09-26_22-22-22_2026-09-30_235518",
    "2026-09-26_22-44-37_2026-09-30_235230",
    "2026-09-26_21-53-36_2026-09-30_235949",
    "2026-09-26_23-13-07_2026-09-30_234813",
    "2026-09-26_21-22-22_2026-10-01_000634",
]

NEUTRAL_VIDEO_MAP = {
    "2026-09-26_22-22-22_2026-09-30_235518": "video_1",
    "2026-09-26_22-44-37_2026-09-30_235230": "video_2",
    "2026-09-26_21-53-36_2026-09-30_235949": "video_3",
    "2026-09-26_23-13-07_2026-09-30_234813": "video_4",
    "2026-09-26_21-22-22_2026-10-01_000634": "video_5",
}


def format_timestamp(seconds: float) -> str:
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m:02d}:{s:02d}"


def compute_file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    jm = JobManager()
    rng = random.Random(RANDOM_SEED)

    all_raw_items: List[Dict[str, Any]] = []

    candidate_count = 0
    control_count = 0

    cut_auto_count = 0
    possible_cut_count = 0
    semantic_review_count = 0

    for jid in EVALUATION_JOB_IDS:
        ctx = jm.get_job_context(jid)
        neutral_vid = NEUTRAL_VIDEO_MAP[jid]

        # 1. Load decisions.json to get segments and legacy status
        with open(ctx.decisions_json_path, "r", encoding="utf-8") as f:
            dec = json.load(f)
        segments = dec.get("segments", [])
        id_to_idx = {s.get("id", idx): idx for idx, s in enumerate(segments)}

        # 2. Load mechanical_vnext_shadow.json
        shadow_path = ctx.analysis_dir / "mechanical_vnext_shadow.json"
        with open(shadow_path, "r", encoding="utf-8") as f:
            shadow = json.load(f)
        job_candidates = shadow.get("candidates", [])

        # Track which adjacent pairs became candidates
        cand_pairs = set()
        for cand in job_candidates:
            prev_id = cand["previous_segment_id"]
            curr_id = cand["current_segment_id"]
            cand_pairs.add((prev_id, curr_id))

            idx_a = id_to_idx[prev_id]
            idx_b = id_to_idx[curr_id]
            seg_a = segments[idx_a]
            seg_b = segments[idx_b]

            context_before = segments[idx_a - 1].get("transcript", "").strip() if idx_a > 0 else ""
            text_a = seg_a.get("transcript", "").strip()
            text_b = seg_b.get("transcript", "").strip()
            context_after = segments[idx_b + 1].get("transcript", "").strip() if (idx_b + 1) < len(segments) else ""

            t_start = format_timestamp(seg_a.get("start_time", 0.0))
            t_end = format_timestamp(seg_b.get("end_time", 0.0))

            action = cand["suggested_action"]
            if action == "CUT_AUTO":
                cut_auto_count += 1
            elif action == "POSSIBLE_CUT":
                possible_cut_count += 1
            elif action == "SEMANTIC_REVIEW_REQUIRED":
                semantic_review_count += 1

            all_raw_items.append({
                "job_id": jid,
                "neutral_video_id": neutral_vid,
                "is_candidate": True,
                "timestamp_start": t_start,
                "timestamp_end": t_end,
                "context_before": context_before,
                "text_a": text_a,
                "text_b": text_b,
                "context_after": context_after,
                "original_candidate_id": cand["candidate_id"],
                "candidate_type": cand["candidate_type"],
                "suggested_action": cand["suggested_action"],
                "signals": cand.get("signals"),
                "legacy_decision": seg_a.get("status"),
                "legacy_details": {
                    "status": seg_a.get("status"),
                    "category": seg_a.get("category"),
                    "rule_matched": seg_a.get("rule_matched"),
                    "cut_reason": seg_a.get("cut_reason")
                },
                "segment_pair": {
                    "previous_segment_id": prev_id,
                    "current_segment_id": curr_id
                }
            })
            candidate_count += 1

        # 3. Identify non-candidate adjacent pairs
        non_candidate_indices = []
        for i in range(len(segments) - 1):
            pair = (segments[i].get("id", i), segments[i + 1].get("id", i + 1))
            if pair not in cand_pairs:
                non_candidate_indices.append(i)

        # Deterministically select 4 controls from this job
        selected_control_indices = sorted(rng.sample(sorted(non_candidate_indices), 4))
        for ctrl_idx in selected_control_indices:
            seg_a = segments[ctrl_idx]
            seg_b = segments[ctrl_idx + 1]

            context_before = segments[ctrl_idx - 1].get("transcript", "").strip() if ctrl_idx > 0 else ""
            text_a = seg_a.get("transcript", "").strip()
            text_b = seg_b.get("transcript", "").strip()
            context_after = segments[ctrl_idx + 2].get("transcript", "").strip() if (ctrl_idx + 2) < len(segments) else ""

            t_start = format_timestamp(seg_a.get("start_time", 0.0))
            t_end = format_timestamp(seg_b.get("end_time", 0.0))

            all_raw_items.append({
                "job_id": jid,
                "neutral_video_id": neutral_vid,
                "is_candidate": False,
                "timestamp_start": t_start,
                "timestamp_end": t_end,
                "context_before": context_before,
                "text_a": text_a,
                "text_b": text_b,
                "context_after": context_after,
                "original_candidate_id": None,
                "candidate_type": None,
                "suggested_action": None,
                "signals": None,
                "legacy_decision": seg_a.get("status"),
                "legacy_details": {
                    "status": seg_a.get("status"),
                    "category": seg_a.get("category"),
                    "rule_matched": seg_a.get("rule_matched"),
                    "cut_reason": seg_a.get("cut_reason")
                },
                "segment_pair": {
                    "previous_segment_id": seg_a.get("id", ctrl_idx),
                    "current_segment_id": seg_b.get("id", ctrl_idx + 1)
                }
            })
            control_count += 1

    assert candidate_count == 55, f"Esperado 55 candidatos, obtido {candidate_count}"
    assert control_count == 20, f"Esperado 20 controles, obtido {control_count}"
    assert len(all_raw_items) == 75, f"Esperado 75 itens totais, obtido {len(all_raw_items)}"
    assert cut_auto_count == 4, f"Esperado 4 CUT_AUTO, obtido {cut_auto_count}"
    assert possible_cut_count == 5, f"Esperado 5 POSSIBLE_CUT, obtido {possible_cut_count}"
    assert semantic_review_count == 46, f"Esperado 46 SEMANTIC_REVIEW, obtido {semantic_review_count}"

    # 4. Deterministic shuffle of all 75 items
    rng.shuffle(all_raw_items)

    # 5. Build Blind payload and Reveal payload
    blind_items: List[Dict[str, Any]] = []
    reveal_items: List[Dict[str, Any]] = []

    for idx, item in enumerate(all_raw_items):
        rev_id = f"rev_{idx + 1:02d}"

        # Strictly BLIND payload (10 keys only, absolutely NO internal signals)
        blind_entry = {
            "review_id": rev_id,
            "neutral_video_id": item["neutral_video_id"],
            "timestamp_start": item["timestamp_start"],
            "timestamp_end": item["timestamp_end"],
            "context_before": item["context_before"],
            "text_a": item["text_a"],
            "text_b": item["text_b"],
            "context_after": item["context_after"],
            "human_label": None,
            "human_notes": None,
        }
        blind_items.append(blind_entry)

        # REVEAL payload (kept closed until review is completed)
        reveal_entry = {
            "review_id": rev_id,
            "job_id": item["job_id"],
            "neutral_video_id": item["neutral_video_id"],
            "item_type": "candidate" if item["is_candidate"] else "control",
            "original_candidate_id": item["original_candidate_id"],
            "candidate_type": item["candidate_type"],
            "suggested_action": item["suggested_action"],
            "signals": item["signals"],
            "legacy_decision": item["legacy_decision"],
            "legacy_details": item["legacy_details"],
            "segment_pair": item["segment_pair"],
            "timestamp_start": item["timestamp_start"],
            "timestamp_end": item["timestamp_end"],
        }
        reveal_items.append(reveal_entry)

    # 6. Write BLIND and REVEAL files
    blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_BLIND.json"
    reveal_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_REVEAL.json"

    safe_atomic_write_json(blind_path, blind_items, description="fila de review cega vnext")
    safe_atomic_write_json(reveal_path, reveal_items, description="gabarito reveal vnext")

    blind_sha256 = compute_file_sha256(blind_path)
    reveal_sha256 = compute_file_sha256(reveal_path)

    # 7. Write MANIFEST
    manifest_doc = {
        "manifest_name": "MECHANICAL_VNEXT_REVIEW_MANIFEST",
        "version": "1.0.0",
        "generated_at": datetime.now().isoformat(),
        "freeze_commit": FREEZE_COMMIT,
        "candidate_count": candidate_count,
        "control_count": control_count,
        "total_review_items": len(all_raw_items),
        "random_seed": RANDOM_SEED,
        "candidate_composition": {
            "CUT_AUTO": cut_auto_count,
            "POSSIBLE_CUT": possible_cut_count,
            "SEMANTIC_REVIEW_REQUIRED": semantic_review_count,
        },
        "blind_file": "MECHANICAL_VNEXT_REVIEW_BLIND.json",
        "blind_file_sha256": blind_sha256,
        "reveal_file": "MECHANICAL_VNEXT_REVIEW_REVEAL.json",
        "reveal_file_sha256": reveal_sha256,
        "allowed_human_labels": [
            "TRUE_RETAKE",
            "KEEP_ELABORATION",
            "KEEP_SPECIFICATION",
            "KEEP_EXAMPLE",
            "KEEP_CONTINUATION",
            "KEEP_INTENTIONAL_REPETITION",
            "OTHER_KEEP",
            "UNCERTAIN",
        ],
        "question": "O primeiro trecho deve desaparecer porque o segundo o substitui?",
        "status": "READY_FOR_BLIND_HUMAN_MECHANICAL_REVIEW",
    }

    manifest_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_MANIFEST.json"
    safe_atomic_write_json(manifest_path, manifest_doc, description="manifest de revisão mecânica vnext")

    print("==================================================")
    print("BLIND HUMAN REVIEW DATASET GENERATED SUCCESSFULLY")
    print("==================================================")
    print(f"Freeze Commit:     {FREEZE_COMMIT}")
    print(f"Candidates:        {candidate_count} (100% of detected)")
    print(f"  - CUT_AUTO:      {cut_auto_count}")
    print(f"  - POSSIBLE_CUT:  {possible_cut_count}")
    print(f"  - SEMANTIC_REV:  {semantic_review_count}")
    print(f"Controls:          {control_count} (4 per job x 5 jobs)")
    print(f"Total Items:       {len(all_raw_items)}")
    print(f"Random Seed:       {RANDOM_SEED}")
    print(f"Blind File SHA:    {blind_sha256}")
    print(f"Reveal File SHA:   {reveal_sha256}")
    print(f"Status:            READY_FOR_BLIND_HUMAN_MECHANICAL_REVIEW")


if __name__ == "__main__":
    main()
