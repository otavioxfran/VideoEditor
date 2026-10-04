"""
Review Round Validator for TitleEngine V2.
Validates review round integrity, upstream artifact freshness, provenance authenticity,
and cohort alignment before accepting human review votes.
"""
from pathlib import Path
from typing import Dict, Any, Tuple, Optional, Union
import hashlib
import json
import logging

from video_editor.artifacts.registry import ArtifactRegistry, compute_file_sha256
from video_editor.artifacts.schema import ArtifactStatus, ProvenanceMode
from video_editor.brain.schema import VideoContextDoc, GenerationMode

logger = logging.getLogger("title_review_validator")


def validate_title_review_round(
    job_dir: Union[str, Path],
    review_round_id: str,
    candidate_id: Optional[str] = None,
    reveal_path: Optional[Union[str, Path]] = None,
    blind_path: Optional[Union[str, Path]] = None,
    freeze_manifest_path: Optional[Union[str, Path]] = None,
    allow_fallback_context: bool = False,
    registry: Optional[ArtifactRegistry] = None,
) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Validates a title candidate review vote against:
    1. Active review round ID and reveal manifest consistency.
    2. Round 2 freeze manifest and candidate set hash integrity.
    3. Upstream artifact status (rejects STALE, INVALID, MISSING, UNKNOWN_PROVENANCE).
    4. Provenance mode (rejects MANUAL_FIXTURE or SYNTHETIC in real reviews).
    5. Input content hashes against registered envelopes and reveal manifest.
    6. Generation mode compatibility (DETERMINISTIC_FALLBACK context requires DETERMINISTIC_CONTEXT cohort).

    Returns:
        (is_valid: bool, reason: str, details: dict)
    """
    job_dir = Path(job_dir).resolve()
    job_id = job_dir.name
    details: Dict[str, Any] = {
        "job_id": job_id,
        "review_round_id": review_round_id,
        "candidate_id": candidate_id
    }

    # 1. Reveal Manifest & Round ID Check
    if reveal_path:
        rev_path = Path(reveal_path)
    elif review_round_id == "round_2_final_with_real_holdout" and Path("TITLE_R2_FINAL_REVIEW_REVEAL.json").exists():
        rev_path = Path("TITLE_R2_FINAL_REVIEW_REVEAL.json")
    else:
        rev_path = Path("TITLE_V2_REVIEW_REVEAL.json")
    rev_data: Dict[str, Any] = {}
    if rev_path.exists():
        try:
            with open(rev_path, "r", encoding="utf-8") as f:
                rev_data = json.load(f)
        except Exception as e:
            return False, f"REVEAL_MANIFEST_CORRUPT: Could not load reveal manifest: {e}", details

        expected_round_id = rev_data.get("review_round_id")
        if expected_round_id and expected_round_id != review_round_id:
            return False, f"ROUND_MISMATCH_ERROR: Vote submitted for round '{review_round_id}' but current round is '{expected_round_id}'.", details

    # Freeze & Blindness Lock for Round 2
    if review_round_id == "round_2_final_with_real_holdout":
        freeze_p = Path(freeze_manifest_path) if freeze_manifest_path else Path("ROUND_2_FINAL_FREEZE_MANIFEST.json")
        if not freeze_p.exists():
            return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details
        try:
            with open(freeze_p, "r", encoding="utf-8") as f:
                freeze_data = json.load(f)
        except Exception:
            return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details

        if freeze_data.get("status") != "ROUND_2_FROZEN_FOR_VOTING":
            return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details

        # Verify blind file SHA256
        b_p = Path(blind_path) if blind_path else Path("TITLE_R2_FINAL_REVIEW_BLIND.json")
        if not b_p.exists():
            return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details
        b_sha = compute_file_sha256(b_p)
        expected_b_sha = freeze_data.get("files", {}).get("TITLE_R2_FINAL_REVIEW_BLIND.json", {}).get("sha256")
        if expected_b_sha and b_sha != expected_b_sha:
            return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details

        # Verify reveal file SHA256
        if not rev_path.exists():
            return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details
        r_sha = compute_file_sha256(rev_path)
        expected_r_sha = freeze_data.get("files", {}).get("TITLE_R2_FINAL_REVIEW_REVEAL.json", {}).get("sha256")
        if expected_r_sha and r_sha != expected_r_sha:
            return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details

        # Verify candidate set hash
        try:
            with open(b_p, "r", encoding="utf-8") as f:
                blind_json = json.load(f)
            blind_q = blind_json.get("blind_review_queue", [])
            cand_tuples = sorted([(item.get("job_id"), item.get("candidate_id"), item.get("title")) for item in blind_q])
            cand_bytes = json.dumps(cand_tuples, ensure_ascii=False).encode("utf-8")
            computed_cand_hash = hashlib.sha256(cand_bytes).hexdigest()
            expected_cand_hash = freeze_data.get("candidate_set_hash")
            if expected_cand_hash and computed_cand_hash != expected_cand_hash:
                return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details
        except Exception:
            return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details

        # Verify other files recorded in freeze manifest
        for fname, finfo in freeze_data.get("files", {}).items():
            if fname in ("TITLE_R2_FINAL_REVIEW_BLIND.json", "TITLE_R2_FINAL_REVIEW_REVEAL.json"):
                continue
            fp = Path(fname)
            if fp.exists():
                if compute_file_sha256(fp) != finfo.get("sha256"):
                    return False, "REVIEW_ROUND_STALE: Blind payload, reveal manifest, or candidate set altered after freeze.", details

    # Cohort configuration
    round_cohort = rev_data.get("review_cohort")
    upstream_inputs = rev_data.get("upstream_inputs", {})
    job_upstream = upstream_inputs.get(job_id, {})
    is_deterministic_cohort = (
        allow_fallback_context
        or round_cohort == "DETERMINISTIC_CONTEXT"
        or job_upstream.get("review_cohort") == "DETERMINISTIC_CONTEXT"
    )

    reg = registry or ArtifactRegistry(job_dir)

    # 2. Check upstream artifacts
    upstream_aids = ["video_context", "claims", "grounding_results", "titles_v2_shadow"]
    for aid in upstream_aids:
        env = reg.get_envelope(aid)
        if not env:
            # Check if artifact is declared in reveal manifest or exists on disk
            if aid in job_upstream or (job_dir / "analysis" / f"{aid}.json").exists():
                return False, f"MISSING_ARTIFACT_ERROR: Upstream artifact '{aid}' is missing from registry for job '{job_id}'.", details
            continue

        status = reg.evaluate_status(aid)
        details[f"{aid}_status"] = status.value
        details[f"{aid}_provenance_mode"] = env.provenance_mode.value

        # Rejection by provenance mode
        if env.provenance_mode == ProvenanceMode.MANUAL_FIXTURE:
            return False, f"PROVENANCE_REJECTED: Upstream artifact '{aid}' is MANUAL_FIXTURE, which is forbidden in real review for job '{job_id}'.", details
        if env.provenance_mode == ProvenanceMode.SYNTHETIC:
            return False, f"PROVENANCE_REJECTED: Upstream artifact '{aid}' is SYNTHETIC, which is forbidden in real review for job '{job_id}'.", details
        if env.provenance_mode == ProvenanceMode.UNKNOWN:
            return False, f"STALE_UPSTREAM_ERROR: Upstream artifact '{aid}' is UNKNOWN_PROVENANCE for job '{job_id}'.", details

        # Rejection by artifact status
        if status == ArtifactStatus.STALE:
            return False, f"STALE_UPSTREAM_ERROR: Upstream artifact '{aid}' is STALE for job '{job_id}'.", details
        if status == ArtifactStatus.INVALID:
            return False, f"STALE_UPSTREAM_ERROR: Upstream artifact '{aid}' is INVALID for job '{job_id}'.", details
        if status == ArtifactStatus.MISSING:
            return False, f"STALE_UPSTREAM_ERROR: Upstream artifact '{aid}' is MISSING on disk for job '{job_id}'.", details
        if status == ArtifactStatus.UNKNOWN_PROVENANCE:
            return False, f"STALE_UPSTREAM_ERROR: Upstream artifact '{aid}' is UNKNOWN_PROVENANCE for job '{job_id}'.", details

        # Check disk hash against envelope
        if env.relative_path:
            disk_p = job_dir / env.relative_path
            if not disk_p.exists():
                return False, f"MISSING_UPSTREAM_ERROR: File for '{aid}' does not exist at {disk_p}.", details
            disk_h = compute_file_sha256(disk_p)
            if disk_h != env.content_hash:
                return False, f"UPSTREAM_HASH_MISMATCH: Disk hash of '{aid}' ({disk_h[:12]}...) does not match registry envelope ({env.content_hash[:12]}...) for job '{job_id}'.", details

            # Check disk hash against reveal manifest
            manifest_h = None
            if aid == "video_context":
                manifest_h = job_upstream.get("video_context_hash")
            elif aid == "claims":
                manifest_h = job_upstream.get("claims_hash")
            elif aid == "grounding_results":
                manifest_h = job_upstream.get("grounding_results_hash")
            elif aid == "titles_v2_shadow":
                manifest_h = job_upstream.get("titles_v2_shadow_hash")

            if manifest_h and disk_h != manifest_h:
                return False, f"UPSTREAM_HASH_MISMATCH: Hash of '{aid}' ({disk_h[:12]}...) does not match reveal manifest ({manifest_h[:12]}...) for job '{job_id}'.", details

    # 3. Context Quality & Generation Mode Verification for video_context
    vc_p = job_dir / "analysis" / "video_context.json"
    if vc_p.exists():
        try:
            with open(vc_p, "r", encoding="utf-8") as f:
                vc_doc = VideoContextDoc.model_validate(json.load(f))
            rec = vc_doc.generation_record
            if not rec:
                return False, f"MISSING_GENERATION_RECORD: video_context has no generation_record for job '{job_id}'.", details

            if rec.generation_mode == GenerationMode.DETERMINISTIC_FALLBACK:
                if not is_deterministic_cohort:
                    return False, f"FALLBACK_NOT_PERMITTED: video_context was generated via DETERMINISTIC_FALLBACK, but round '{review_round_id}' does not allow fallback context (review_cohort is not DETERMINISTIC_CONTEXT).", details
            elif rec.generation_mode == GenerationMode.LLM:
                if vc_doc.context_quality != "LLM_VERIFIED" or not rec.provider_available:
                    return False, f"INVALID_LLM_CONTEXT: context claims LLM mode but quality is not LLM_VERIFIED or provider was offline for job '{job_id}'.", details
            elif rec.generation_mode == GenerationMode.MANUAL_FIXTURE:
                return False, f"PROVENANCE_REJECTED: video_context generation_mode is MANUAL_FIXTURE for job '{job_id}'.", details
            else:
                return False, f"UNKNOWN_PROVENANCE_ERROR: Unknown generation_mode '{rec.generation_mode}' for job '{job_id}'.", details
        except Exception as e:
            return False, f"VIDEO_CONTEXT_VALIDATION_ERROR: {e}", details

    # 4. Candidate verification
    if candidate_id and rev_data:
        manifest = rev_data.get("reveal_manifest", {})
        if candidate_id in manifest:
            cand_meta = manifest[candidate_id]
            if cand_meta.get("job_id") != job_id:
                return False, f"CANDIDATE_JOB_MISMATCH: Candidate '{candidate_id}' belongs to job '{cand_meta.get('job_id')}', not '{job_id}'.", details

    details["validation_result"] = "ACCEPT"
    return True, "ACCEPT", details
