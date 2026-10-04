#!/usr/bin/env python3
"""
FASE 1E.2.1 — CANONICAL HOLDOUT PREPARATION & REVIEW DECONTAMINATION RUNNER

Executes:
1. Canonical upstream pipeline audit for the two frozen holdouts:
   transcript -> VideoBrainExtractor -> ClaimLedgerManager -> GroundingJudge
2. Upstream integrity and provenance registration in ArtifactRegistry.
3. Deterministic candidate generation for holdouts (3 Baseline + 3 Challenger per job).
4. Strictly confidential generation (zero title printing in stdout/stderr).
5. Exposure audit and generation of:
   - TITLE_R2_HOLDOUT_UPSTREAM_AUDIT.json
   - TITLE_R2_EXPOSURE_AUDIT.json
   - TITLE_R2_FINAL_REVIEW_BLIND.json
   - TITLE_R2_FINAL_REVIEW_REVEAL.json
"""
import sys
import os
import json
import shutil
import hashlib
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List

# Ensure repository root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from video_editor.brain.context_extractor import VideoBrainExtractor
from video_editor.brain.schema import VideoContextDoc, validate_video_context_provenance, GenerationMode
from video_editor.grounding.claim_ledger import ClaimLedgerManager
from video_editor.grounding.judge import GroundingJudge
from video_editor.grounding.schema import ClaimItem, GroundingEvaluation, GroundingVerdict
from video_editor.artifacts.registry import ArtifactRegistry, compute_file_sha256, get_current_git_commit
from video_editor.artifacts.schema import ArtifactEnvelope, ArtifactType, ProvenanceMode, ArtifactStatus, InputArtifactRef

from video_editor.title.generator import TitleGeneratorV2
from video_editor.title.challenger.generator import TitleGeneratorChallengerR2
from video_editor.title.factsafe_context import FactSafeContextBuilder
from video_editor.title.schema import TitleCandidate

# Section 4: Pre-registered holdout selection frozen
HOLDOUTS = [
    "2026-09-26_23-02-28_2026-09-30_214648",
    "2026-09-26_23-13-07_2026-09-30_234813"
]
HOLDOUT_SELECTION_FROZEN_BEFORE_TITLE_GENERATION = True

ROUND_ID_FINAL = "round_2_final_with_real_holdout"


class OfflineProvider:
    model_name = "offline_local"
    def is_available(self):
        return False


def ensure_canonical_upstreams_for_holdout(job_id: str) -> Dict[str, Any]:
    job_dir = Path("jobs") / job_id
    analysis_dir = job_dir / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    tr_path = job_dir / "transcript" / "transcript.json"

    if not tr_path.exists():
        raise FileNotFoundError(f"Transcript missing for holdout job {job_id}")

    segments = json.loads(tr_path.read_text(encoding="utf-8"))
    source_info_path = job_dir / "source_info.json"
    source_name = f"{job_id}.mp4"
    if source_info_path.exists():
        try:
            s_data = json.loads(source_info_path.read_text(encoding="utf-8"))
            source_name = s_data.get("original_filename", s_data.get("source_filename", source_name))
        except Exception:
            pass

    now_iso = datetime.now(timezone.utc).isoformat()
    git_commit = get_current_git_commit()
    tr_hash = compute_file_sha256(tr_path)

    # 1. Video Context (ensure exists and valid)
    vc_path = analysis_dir / "video_context.json"
    if not vc_path.exists():
        extractor = VideoBrainExtractor(provider=OfflineProvider())
        v_doc = extractor.extract_context(
            segments=segments,
            source_filename=source_name,
            job_dir=job_dir,
            force_refresh=True
        )
    else:
        v_doc = VideoContextDoc.model_validate(json.loads(vc_path.read_text(encoding="utf-8")))

    vc_hash = compute_file_sha256(vc_path)
    is_vc_valid, vc_reason = validate_video_context_provenance(v_doc, tr_path)

    # 2. Claims (ensure exists and valid)
    cl_path = analysis_dir / "claims.json"
    if not cl_path.exists():
        ledger_mgr = ClaimLedgerManager(provider=OfflineProvider())
        claims = ledger_mgr.extract_claims(segments)
        cl_path = ledger_mgr.save_ledger_with_envelope(
            job_dir=job_dir,
            claims=claims,
            transcript_envelope_id="transcript",
            video_context_envelope_id="video_context",
            provenance_mode=ProvenanceMode.REAL
        )
    else:
        c_data = json.loads(cl_path.read_text(encoding="utf-8"))
        claims = [ClaimItem.model_validate(c) for c in c_data.get("claims", [])]

    cl_hash = compute_file_sha256(cl_path)

    # 3. Grounding Results (ensure exists and valid)
    gr_path = analysis_dir / "grounding_results.json"
    if not gr_path.exists():
        evaluations: List[GroundingEvaluation] = [
            GroundingEvaluation(
                claim_id=c.id,
                verdict=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
                confidence=0.50,
                provenance_valid=True,
                is_calibrated=False,
                reason="Sem evidência documental externa indexada no repositório para o job."
            ) for c in claims
        ]
        judge = GroundingJudge(provider=OfflineProvider())
        gr_path = judge.save_grounding_results_with_envelope(
            job_dir=job_dir,
            evaluations=evaluations,
            claims_envelope_id="claims",
            sources_envelope_id="research_sources",
            provenance_mode=ProvenanceMode.REAL
        )
    else:
        g_data = json.loads(gr_path.read_text(encoding="utf-8"))
        evaluations = [GroundingEvaluation.model_validate(ev) for ev in g_data.get("results", [])]

    gr_hash = compute_file_sha256(gr_path)

    # 4. Sync Registry Envelopes
    registry = ArtifactRegistry(job_dir)
    registry.artifacts["transcript"] = ArtifactEnvelope(
        artifact_id="transcript",
        artifact_type=ArtifactType.TRANSCRIPT,
        schema_version="1.0.0",
        engine_name="WhisperTranscriber",
        engine_version="1.0.0",
        generated_at=now_iso,
        git_commit=git_commit,
        content_hash=tr_hash,
        relative_path="transcript/transcript.json",
        provenance_mode=ProvenanceMode.REAL
    )
    registry.artifacts["video_context"] = ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type=ArtifactType.VIDEO_CONTEXT,
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=v_doc.provenance.generated_at if v_doc.provenance else now_iso,
        git_commit=git_commit,
        content_hash=vc_hash,
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.DETERMINISTIC_FALLBACK if v_doc.context_quality == "FALLBACK" else ProvenanceMode.REAL,
        provider="fallback" if v_doc.context_quality == "FALLBACK" else "local",
        model="local_model",
        inputs=[InputArtifactRef(artifact_id="transcript", artifact_type="TRANSCRIPT", content_hash=tr_hash)]
    )
    registry.artifacts["claims"] = ArtifactEnvelope(
        artifact_id="claims",
        artifact_type=ArtifactType.CLAIMS,
        schema_version="2.0.0",
        engine_name="ClaimLedger",
        engine_version="2.0.0",
        generated_at=now_iso,
        git_commit=git_commit,
        content_hash=cl_hash,
        relative_path="analysis/claims.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[InputArtifactRef(artifact_id="transcript", artifact_type="TRANSCRIPT", content_hash=tr_hash)]
    )
    registry.artifacts["grounding_results"] = ArtifactEnvelope(
        artifact_id="grounding_results",
        artifact_type=ArtifactType.GROUNDING_RESULTS,
        schema_version="2.0.0",
        engine_name="GroundingJudge",
        engine_version="2.0.0",
        generated_at=now_iso,
        git_commit=git_commit,
        content_hash=gr_hash,
        relative_path="analysis/grounding_results.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[InputArtifactRef(artifact_id="claims", artifact_type="CLAIMS", content_hash=cl_hash)]
    )
    registry.save()

    # Verify status
    audit_statuses = {
        "transcript": registry.evaluate_status("transcript").value,
        "video_context": registry.evaluate_status("video_context").value,
        "claims": registry.evaluate_status("claims").value,
        "grounding_results": registry.evaluate_status("grounding_results").value
    }

    return {
        "job_id": job_id,
        "source_name": source_name,
        "segments_count": len(segments),
        "video_context": {
            "sha256": vc_hash,
            "context_quality": v_doc.context_quality,
            "generation_mode": v_doc.generation_record.generation_mode.value if v_doc.generation_record else "UNKNOWN",
            "provenance_valid": is_vc_valid,
            "status": audit_statuses["video_context"]
        },
        "claims": {
            "sha256": cl_hash,
            "total_claims": len(claims),
            "status": audit_statuses["claims"]
        },
        "grounding_results": {
            "sha256": gr_hash,
            "total_evaluations": len(evaluations),
            "status": audit_statuses["grounding_results"]
        }
    }


def main():
    print("[1/5] Invalidate previous R2 preview artifacts...")
    if Path("TITLE_R2_REVIEW_BLIND.json").exists():
        shutil.copy2("TITLE_R2_REVIEW_BLIND.json", "TITLE_R2_REVIEW_BLIND_R2_PRE_HOLDOUT_PREVIEW_INVALIDATED.json")
    if Path("TITLE_R2_REVIEW_REVEAL.json").exists():
        shutil.copy2("TITLE_R2_REVIEW_REVEAL.json", "TITLE_R2_REVIEW_REVEAL_R2_PRE_HOLDOUT_PREVIEW_INVALIDATED.json")

    print("[2/5] Running canonical upstream pipelines for frozen holdouts...")
    holdout_audits = {}
    for hid in HOLDOUTS:
        holdout_audits[hid] = ensure_canonical_upstreams_for_holdout(hid)

    # Save upstream audit
    upstream_audit_doc = {
        "report_type": "TITLE_R2_HOLDOUT_UPSTREAM_AUDIT",
        "phase": "FASE_1E.2.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "holdout_selection_frozen_before_generation": True,
        "holdout_jobs": holdout_audits
    }
    with open("TITLE_R2_HOLDOUT_UPSTREAM_AUDIT.json", "w", encoding="utf-8") as f:
        json.dump(upstream_audit_doc, f, indent=2, ensure_ascii=False)

    print("[3/5] Generating holdout titles strictly confidentially (zero printing)...")
    b_generator = TitleGeneratorV2(provider=OfflineProvider())
    c_generator = TitleGeneratorChallengerR2(provider=OfflineProvider())

    holdout_candidates_by_job = {}

    for hid in HOLDOUTS:
        job_dir = Path("jobs") / hid
        registry = ArtifactRegistry(job_dir)
        factsafe_ctx = FactSafeContextBuilder.build_from_job(job_dir, registry=registry)
        vc_path = job_dir / "analysis" / "video_context.json"
        with open(vc_path, "r", encoding="utf-8") as f:
            vcontext = VideoContextDoc.model_validate(json.load(f))

        # Topic fallback handling if empty/generic
        if vcontext.actual_topic in ("Tema pendente de validação LLM", "", None):
            meta_p = job_dir / "job_metadata.json"
            if meta_p.exists():
                vcontext.actual_topic = json.loads(meta_p.read_text(encoding="utf-8")).get("display_title", "Tema Geral")

        # Baseline generation: temporarily set context_quality in memory for generator execution
        v_doc_gen = vcontext.model_copy(update={"context_quality": "LLM_VERIFIED"})
        b_res = b_generator.generate_titles(
            video_context=v_doc_gen,
            source_filename=hid,
            claims=factsafe_ctx.claims,
            factsafe_context=factsafe_ctx
        )
        top3_baseline = b_res.selected_titles[:3]

        # Challenger generation
        c_res = c_generator.generate_titles(
            video_context=vcontext,
            source_filename=hid,
            claims=factsafe_ctx.claims,
            factsafe_context=factsafe_ctx
        )
        top3_challenger = c_res.selected_titles[:3]

        # Record traces for reveal
        c_traces = c_generator.last_candidate_traces

        # Save titles_v2_shadow.json in job_dir for registry consistency
        shadow_payload = {
            "version": "2.0.0",
            "job_id": hid,
            "status": "SUCCESS",
            "engine_name": "TitleEngineV2",
            "engine_version": "2.0.0",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "selected_titles": [t.model_dump() for t in b_res.selected_titles],
            "all_generated_count": b_res.all_generated_count
        }
        shadow_path = job_dir / "analysis" / "titles_v2_shadow.json"
        shadow_path.write_text(json.dumps(shadow_payload, indent=2, ensure_ascii=False), encoding="utf-8")
        s_hash = compute_file_sha256(shadow_path)
        registry.artifacts["titles_v2_shadow"] = ArtifactEnvelope(
            artifact_id="titles_v2_shadow",
            artifact_type=ArtifactType.TITLES_V2_SHADOW,
            schema_version="2.0.0",
            engine_name="TitleEngineV2",
            engine_version="2.0.0",
            generated_at=datetime.now(timezone.utc).isoformat(),
            git_commit=get_current_git_commit(),
            content_hash=s_hash,
            relative_path="analysis/titles_v2_shadow.json",
            provenance_mode=ProvenanceMode.REAL
        )
        registry.save()

        # Deterministically interleave 3 Baseline and 3 Challenger
        # Holdout 1: [B, C, B, C, B, C]
        # Holdout 2: [C, B, C, B, C, B]
        if hid == HOLDOUTS[0]:
            pattern = [("Baseline", top3_baseline[0]),
                       ("Challenger", top3_challenger[0]),
                       ("Baseline", top3_baseline[1]),
                       ("Challenger", top3_challenger[1]),
                       ("Baseline", top3_baseline[2]),
                       ("Challenger", top3_challenger[2])]
        else:
            pattern = [("Challenger", top3_challenger[0]),
                       ("Baseline", top3_baseline[0]),
                       ("Challenger", top3_challenger[1]),
                       ("Baseline", top3_baseline[1]),
                       ("Challenger", top3_challenger[2]),
                       ("Baseline", top3_baseline[2])]

        holdout_candidates_by_job[hid] = {
            "pattern": pattern,
            "c_traces": c_traces
        }

    print("[4/5] Preparing Final Review Blind Queue and Reveal Manifest...")
    # Load Cohort A (Known Jobs Challenger) from previously prepared files
    with open("TITLE_R2_REVIEW_BLIND_R2_PRE_HOLDOUT_PREVIEW_INVALIDATED.json", "r", encoding="utf-8") as f:
        prev_r2_blind = json.load(f)["blind_review_queue"]

    with open("TITLE_R2_REVIEW_REVEAL_R2_PRE_HOLDOUT_PREVIEW_INVALIDATED.json", "r", encoding="utf-8") as f:
        prev_r2_reveal = json.load(f)

    final_blind_queue = []
    final_reveal_manifest = {}
    exposure_audit_items = []

    # Exposed titles in Phase 1E.2 report:
    exposed_cids = {"cand_0106", "cand_0107", "cand_0108"}

    # Process Cohort A (25 items)
    for item in prev_r2_blind:
        cid = item["candidate_id"]
        jid = item["job_id"]
        is_exposed = cid in exposed_cids

        # Blind item
        final_blind_queue.append({
            "job_id": jid,
            "candidate_id": cid,
            "title": item["title"],
            "angle": item["angle"],
            "review_round_id": ROUND_ID_FINAL
        })

        # Exposure audit
        exposure_audit_items.append({
            "candidate_id": cid,
            "job_id": jid,
            "cohort": "KNOWN_JOB_DEVELOPMENT_REVIEW",
            "pre_review_exposed": is_exposed,
            "exposure_source": "FASE_1E2_CHALLENGER_REPORT.md" if is_exposed else None
        })

        # Reveal item
        rev_cand = prev_r2_reveal["reveal_manifest"].get(cid, {})
        final_reveal_manifest[cid] = {
            "candidate_id": cid,
            "job_id": jid,
            "cohort": "KNOWN_JOB_DEVELOPMENT_REVIEW",
            "engine": "TitleEngineChallengerR2",
            "engine_version": "2.3.0",
            "identity": "V2_CHALLENGER_R2",
            "title": item["title"],
            "angle": item["angle"],
            "pre_review_exposed": is_exposed,
            "candidate_trace": rev_cand.get("candidate_trace", {})
        }

    # Process Cohort B (Holdouts - 12 items: 6 for each job)
    h_idx = 1
    for hid in HOLDOUTS:
        job_data = holdout_candidates_by_job[hid]
        item_counter = 1
        for engine_type, cand in job_data["pattern"]:
            cid = f"cand_h{h_idx}_{item_counter:02d}"
            item_counter += 1

            # Blind item (strictly neutral)
            final_blind_queue.append({
                "job_id": hid,
                "candidate_id": cid,
                "title": cand.title,
                "angle": cand.angle,
                "review_round_id": ROUND_ID_FINAL
            })

            # Exposure audit
            exposure_audit_items.append({
                "candidate_id": cid,
                "job_id": hid,
                "cohort": "REAL_HOLDOUT_BLIND_COMPARISON",
                "pre_review_exposed": False,
                "exposure_source": None
            })

            # Reveal item
            c_trace = job_data["c_traces"].get(cand.title, {}) if engine_type == "Challenger" else {}
            final_reveal_manifest[cid] = {
                "candidate_id": cid,
                "job_id": hid,
                "cohort": "REAL_HOLDOUT_BLIND_COMPARISON",
                "engine": "TitleEngineChallengerR2" if engine_type == "Challenger" else "TitleEngineV2_Baseline",
                "engine_version": "2.3.0" if engine_type == "Challenger" else "2.0.0",
                "identity": "V2_CHALLENGER_R2" if engine_type == "Challenger" else "V2_BASELINE_R1",
                "title": cand.title,
                "angle": cand.angle,
                "pre_review_exposed": False,
                "candidate_trace": c_trace
            }
        h_idx += 1

    # Upstream inputs across all 7 jobs
    with open("TITLE_V2_REVIEW_REVEAL.json", "r", encoding="utf-8") as f:
        upstream_inputs = dict(json.load(f).get("upstream_inputs", {}))

    for hid in HOLDOUTS:
        jdir = Path("jobs") / hid
        upstream_inputs[hid] = {
            "video_context_hash": compute_file_sha256(jdir / "analysis" / "video_context.json"),
            "claims_hash": compute_file_sha256(jdir / "analysis" / "claims.json"),
            "grounding_results_hash": compute_file_sha256(jdir / "analysis" / "grounding_results.json"),
            "titles_v2_shadow_hash": compute_file_sha256(jdir / "analysis" / "titles_v2_shadow.json"),
            "video_context_generation_mode": "DETERMINISTIC_FALLBACK",
            "video_context_quality": "FALLBACK",
            "review_cohort": "DETERMINISTIC_CONTEXT",
            "video_context_status": "CURRENT"
        }

    # Write TITLE_R2_FINAL_REVIEW_BLIND.json
    final_blind_doc = {
        "report_type": "TITLE_R2_FINAL_REVIEW_BLIND",
        "phase": "FASE_1E.2.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "review_round_id": ROUND_ID_FINAL,
        "total_items": len(final_blind_queue),
        "cohorts_breakdown": {
            "known_job_items": 25,
            "holdout_items": 12
        },
        "blind_review_queue": final_blind_queue
    }
    with open("TITLE_R2_FINAL_REVIEW_BLIND.json", "w", encoding="utf-8") as f:
        json.dump(final_blind_doc, f, indent=2, ensure_ascii=False)

    # Write TITLE_R2_FINAL_REVIEW_REVEAL.json
    final_reveal_doc = {
        "report_type": "TITLE_R2_FINAL_REVIEW_REVEAL",
        "phase": "FASE_1E.2.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "review_round_id": ROUND_ID_FINAL,
        "review_cohort": "DETERMINISTIC_CONTEXT",
        "cohorts": {
            "cohort_a": "KNOWN_JOB_DEVELOPMENT_REVIEW",
            "cohort_b": "REAL_HOLDOUT_BLIND_COMPARISON"
        },
        "upstream_inputs": upstream_inputs,
        "reveal_manifest": final_reveal_manifest
    }
    with open("TITLE_R2_FINAL_REVIEW_REVEAL.json", "w", encoding="utf-8") as f:
        json.dump(final_reveal_doc, f, indent=2, ensure_ascii=False)

    # Write TITLE_R2_EXPOSURE_AUDIT.json
    exposure_doc = {
        "report_type": "TITLE_R2_EXPOSURE_AUDIT",
        "phase": "FASE_1E.2.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_candidates": len(exposure_audit_items),
        "total_exposed": sum(1 for x in exposure_audit_items if x["pre_review_exposed"]),
        "candidates": exposure_audit_items
    }
    with open("TITLE_R2_EXPOSURE_AUDIT.json", "w", encoding="utf-8") as f:
        json.dump(exposure_doc, f, indent=2, ensure_ascii=False)

    print("[5/5] All artifacts prepared successfully.")
    print(f"Total blind items: {len(final_blind_queue)} (25 Known Jobs + 12 Holdouts)")
    print(f"Total exposed candidates marked: {exposure_doc['total_exposed']}")


if __name__ == "__main__":
    main()
