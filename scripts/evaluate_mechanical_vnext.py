"""
scripts/evaluate_mechanical_vnext.py
====================================
Runs MechanicalCutFinderVNext in SHADOW mode across evaluation jobs,
generates per-job shadow artifacts, and compiles:
1. MECHANICAL_VNEXT_SHADOW_SUMMARY.json
2. MECHANICAL_VNEXT_REVIEW.json (un-biased human review queue of 30-50 candidates)
"""

import sys
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from video_editor.core.job_manager import JobManager
from video_editor.analyzer.mechanical_vnext import MechanicalCutFinderVNext
from video_editor.core.atomic_io import safe_atomic_write_json

EVALUATION_JOB_IDS = [
    # 3 Historical jobs
    "2026-09-26_22-22-22_2026-09-30_235518",
    "2026-09-26_22-44-37_2026-09-30_235230",
    "2026-09-26_21-53-36_2026-09-30_235949",
    # 2 Additional videos/jobs
    "2026-09-26_23-13-07_2026-09-30_234813",
    "2026-09-26_21-22-22_2026-10-01_000634"
]


def format_timestamp(seconds: float) -> str:
    m = int(seconds // 60)
    s = int(seconds % 60)
    return f"{m:02d}:{s:02d}"


def main():
    jm = JobManager()
    finder = MechanicalCutFinderVNext()

    all_candidates: List[Dict[str, Any]] = []
    job_summaries: Dict[str, Any] = {}

    total_segments = 0
    total_candidates = 0
    total_cut_auto = 0
    total_possible_cut = 0
    total_semantic_review = 0
    type_counts: Dict[str, int] = {}

    for jid in EVALUATION_JOB_IDS:
        ctx = jm.get_job_context(jid)
        res = finder.analyze_job(ctx)
        summary = res["summary"]

        total_segments += summary["total_segments_analyzed"]
        total_candidates += summary["total_candidates"]
        total_cut_auto += summary["cut_auto_count"]
        total_possible_cut += summary["possible_cut_count"]
        total_semantic_review += summary["semantic_review_count"]

        for c_type, count in summary["by_type"].items():
            type_counts[c_type] = type_counts.get(c_type, 0) + count

        job_summaries[jid] = summary
        all_candidates.extend(res["candidates"])

    # Aggregate Shadow Summary
    aggregate_summary = {
        "engine": "MechanicalCutFinderVNext",
        "version": "1.0.0",
        "mode": "SHADOW_ONLY",
        "total_jobs_evaluated": len(EVALUATION_JOB_IDS),
        "total_segments_analyzed": total_segments,
        "total_candidates_found": total_candidates,
        "cut_auto_count": total_cut_auto,
        "possible_cut_count": total_possible_cut,
        "semantic_review_count": total_semantic_review,
        "by_type": type_counts,
        "by_job": job_summaries
    }

    project_root = Path(__file__).resolve().parent.parent
    summary_path = project_root / "MECHANICAL_VNEXT_SHADOW_SUMMARY.json"
    safe_atomic_write_json(summary_path, aggregate_summary, description="resumo shadow mechanical vnext")
    print(f"Shadow summary written to {summary_path}")

    # Build Human Review Sample (target: ~30-50 candidates)
    # Priority: ensure representation of all CUT_AUTO, all POSSIBLE_CUT, and diverse sample of SEMANTIC_REVIEW_REQUIRED / FALSE_START
    selected_for_review: List[Dict[str, Any]] = []

    # 1. All CUT_AUTO
    for c in all_candidates:
        if c["suggested_action"] == "CUT_AUTO":
            selected_for_review.append(c)

    # 2. All POSSIBLE_CUT
    for c in all_candidates:
        if c["suggested_action"] == "POSSIBLE_CUT" and c not in selected_for_review:
            selected_for_review.append(c)

    # 3. Diverse SEMANTIC_REVIEW_REQUIRED candidates across all jobs
    for c in all_candidates:
        if c["suggested_action"] == "SEMANTIC_REVIEW_REQUIRED" and c not in selected_for_review:
            selected_for_review.append(c)
            if len(selected_for_review) >= 45:
                break

    # Format strictly for blind human review (NO legacy decisions, NO expected scores, NO rule names)
    review_queue: List[Dict[str, Any]] = []
    for item in selected_for_review:
        review_queue.append({
            "candidate_id": item["candidate_id"],
            "job_id": item["job_id"],
            "timestamp": {
                "start": item["start"],
                "end": item["end"],
                "start_formatted": format_timestamp(item["start"]),
                "end_formatted": format_timestamp(item["end"])
            },
            "texto_anterior": item["texto_anterior"],
            "texto_atual": item["texto_atual"],
            "candidate_type": item["candidate_type"],
            "suggested_action": item["suggested_action"],
            "human_label": None  # Available labels: TRUE_RETAKE | KEEP_ELABORATION | KEEP_SPECIFICATION | KEEP_EXAMPLE | KEEP_CONTINUATION | KEEP_INTENTIONAL_REPETITION | OTHER_KEEP | UNCERTAIN
        })

    review_path = project_root / "MECHANICAL_VNEXT_REVIEW.json"
    safe_atomic_write_json(review_path, review_queue, description="fila de revisão cega mechanical vnext")
    print(f"Human review sample ({len(review_queue)} candidates) written to {review_path}")


if __name__ == "__main__":
    main()
