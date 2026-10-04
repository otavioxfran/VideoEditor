"""
Script to execute TitleEngine V2 Challenger R2 on the 5 Round 1 jobs,
compare observable properties against Baseline R1, and prepare Round 2 blind review files.
Phase 1E.2 Minimal Human Calibration.
"""
import sys
import json
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List

sys.path.insert(0, str(Path(".").resolve()))

from video_editor.title.challenger.generator import TitleGeneratorChallengerR2
from video_editor.title.factsafe_context import FactSafeContextBuilder
from video_editor.brain.schema import VideoContextDoc
from video_editor.artifacts.registry import ArtifactRegistry, compute_file_sha256

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("run_challenger_r2")

ROUND_2_ID = "round_3_challenger_fase_1e2"
JOBS_ROUND_1 = [
    "2026-09-26_21-22-22_2026-10-01_000634",
    "2026-09-26_21-53-36_2026-09-30_235949",
    "2026-09-26_22-22-22_2026-09-30_235518",
    "2026-09-26_22-44-37_2026-09-30_235230",
    "2026-09-26_23-02-28_2026-09-30_222427"
]

def run_challenger_pipeline():
    now_iso = datetime.now(timezone.utc).isoformat()

    # Load Baseline R1 data
    with open("TITLE_V2_SHADOW_SUMMARY_CLEAN.json", "r", encoding="utf-8") as f:
        baseline_summary = json.load(f)
    baseline_jobs = {j["job_id"]: j for j in baseline_summary.get("jobs", [])}

    with open("TITLE_V2_REVIEW_BLIND.json", "r", encoding="utf-8") as f:
        r1_blind_items = json.load(f).get("blind_review_queue", [])
    r1_titles_seen = {item["title"].strip().lower() for item in r1_blind_items}

    generator = TitleGeneratorChallengerR2()

    challenger_job_results = {}
    r2_blind_queue = []
    r2_reveal_manifest = {}
    candidate_counter = 101 # Start candidate counter at cand_0101 for Round 2

    comparison_data = {
        "report_type": "TITLE_R2_GENERATION_COMPARISON",
        "phase": "FASE_1E.2",
        "generated_at": now_iso,
        "review_round_id": ROUND_2_ID,
        "preregistered_baseline_metrics": {
            "round_1_publish_now_rate": 0.08,
            "round_1_good_or_better_rate": 0.32,
            "round_1_negative_rate": 0.48,
            "productivity_job_r1": "5/5 REJECT, 10/10 pairwise NEITHER"
        },
        "jobs": {}
    }

    for jid in JOBS_ROUND_1:
        job_dir = Path("jobs") / jid
        vc_path = job_dir / "analysis" / "video_context.json"
        with open(vc_path, "r", encoding="utf-8") as f:
            vcontext = VideoContextDoc.model_validate(json.load(f))

        registry = ArtifactRegistry(job_dir)
        factsafe_ctx = FactSafeContextBuilder.build_from_job(job_dir, registry=registry)

        b_job = baseline_jobs.get(jid, {})
        if vcontext.actual_topic in ("Tema pendente de validação LLM", "", None):
            vcontext.actual_topic = b_job.get("topic", "Tema Geral")

        logger.info(f"Running Challenger R2 on job {jid} ({vcontext.actual_topic})...")
        res = generator.generate_titles(
            video_context=vcontext,
            source_filename=jid,
            claims=factsafe_ctx.claims,
            factsafe_context=factsafe_ctx
        )

        b_job = baseline_jobs.get(jid, {})
        b_shortlist = b_job.get("selected_shadow_shortlist", [])
        c_shortlist = [t.title for t in res.selected_titles]

        # Observable properties comparison
        overlap = [t for t in c_shortlist if t.strip().lower() in r1_titles_seen]
        b_templates = set()
        for t in b_shortlist:
            from video_editor.title.challenger.features import identify_template_family
            tf = identify_template_family(t)
            if tf != "UNIQUE":
                b_templates.add(tf)
        
        c_templates = set()
        for t in c_shortlist:
            from video_editor.title.challenger.features import identify_template_family
            tf = identify_template_family(t)
            if tf != "UNIQUE":
                c_templates.add(tf)

        b_angles = set()
        # Look up baseline angles from R1 blind
        for b_item in r1_blind_items:
            if b_item["job_id"] == jid and b_item["title"] in b_shortlist:
                b_angles.add(b_item["angle"])

        c_angles = {t.angle for t in res.selected_titles}

        job_comp = {
            "job_id": jid,
            "topic": vcontext.actual_topic,
            "baseline_shortlist": b_shortlist,
            "challenger_shortlist": c_shortlist,
            "observable_properties": {
                "seen_in_round_1_overlap_count": len(overlap),
                "overlap_titles": overlap,
                "baseline_angles_count": len(b_angles),
                "challenger_angles_count": len(c_angles),
                "challenger_angles": sorted(list(c_angles)),
                "baseline_template_families_count": len(b_templates),
                "challenger_template_families_count": len(c_templates),
                "challenger_template_families": sorted(list(c_templates)),
                "raw_generated_count": res.all_generated_count,
                "accepted_count": len(generator.last_candidate_traces),
                "safety_rewrite_count": res.rewrite_metrics.rewrites_safe if res.rewrite_metrics else 0
            }
        }
        comparison_data["jobs"][jid] = job_comp

        # Populate Round 2 Blind Queue and Reveal Manifest
        for cand in res.selected_titles:
            cid = f"cand_{candidate_counter:04d}"
            candidate_counter += 1

            r2_blind_queue.append({
                "job_id": jid,
                "candidate_id": cid,
                "title": cand.title,
                "angle": cand.angle,
                "review_round_id": ROUND_2_ID
            })

            trace_data = generator.last_candidate_traces.get(cand.title, {})
            r2_reveal_manifest[cid] = {
                "candidate_id": cid,
                "job_id": jid,
                "engine": "TitleEngineChallengerR2",
                "engine_version": "2.3.0",
                "identity": "V2_CHALLENGER_R2",
                "title": cand.title,
                "angle": cand.angle,
                "concept": cand.concept,
                "safety_status": cand.safety_status,
                "grounding_status": getattr(cand, "grounding_status", "SAFE"),
                "candidate_trace": trace_data
            }

    # Save TITLE_R2_GENERATION_COMPARISON.json
    with open("TITLE_R2_GENERATION_COMPARISON.json", "w", encoding="utf-8") as f:
        json.dump(comparison_data, f, indent=2, ensure_ascii=False)
    logger.info("Saved TITLE_R2_GENERATION_COMPARISON.json")

    # Save TITLE_R2_REVIEW_BLIND.json
    blind_report = {
        "report_type": "TITLE_R2_REVIEW_BLIND",
        "phase": "FASE_1E.2",
        "review_round_id": ROUND_2_ID,
        "review_cohort": "DETERMINISTIC_CONTEXT",
        "generated_at": now_iso,
        "instructions": "Fila cega Challenger para Round 2. Não expõe engine, scores, ranks, features nem manifestos.",
        "total_candidates": len(r2_blind_queue),
        "blind_review_queue": r2_blind_queue
    }
    with open("TITLE_R2_REVIEW_BLIND.json", "w", encoding="utf-8") as f:
        json.dump(blind_report, f, indent=2, ensure_ascii=False)
    logger.info("Saved TITLE_R2_REVIEW_BLIND.json")

    # Save TITLE_R2_REVIEW_REVEAL.json
    reveal_report = {
        "report_type": "TITLE_R2_REVIEW_REVEAL",
        "phase": "FASE_1E.2",
        "review_round_id": ROUND_2_ID,
        "review_cohort": "DETERMINISTIC_CONTEXT",
        "generated_at": now_iso,
        "instructions": "Manifesto de revelação Challenger pós-votação Round 2. Mantém isolamento cego total.",
        "total_reveal_items": len(r2_reveal_manifest),
        "reveal_manifest": r2_reveal_manifest
    }
    with open("TITLE_R2_REVIEW_REVEAL.json", "w", encoding="utf-8") as f:
        json.dump(reveal_report, f, indent=2, ensure_ascii=False)
    logger.info("Saved TITLE_R2_REVIEW_REVEAL.json")

    print("\n[OK] Challenger Round 2 generation complete:")
    print("  - TITLE_R2_GENERATION_COMPARISON.json")
    print("  - TITLE_R2_REVIEW_BLIND.json")
    print("  - TITLE_R2_REVIEW_REVEAL.json")

if __name__ == "__main__":
    run_challenger_pipeline()
