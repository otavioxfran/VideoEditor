"""
Tests for TitleEngine V2 Review Readiness & Decoupled Provenance Gate.
Mandatory Phase 1D.2.1 test suite verifying:
- Test A: CURRENT + DETERMINISTIC_FALLBACK + known provenance -> ACCEPTS when cohort=DETERMINISTIC_CONTEXT.
- Test B: CURRENT + UNKNOWN provenance -> REJECTS.
- Test C: STALE + known provenance -> REJECTS.
- Test D: MANUAL_FIXTURE in real review -> REJECTS.
- Test E: Round hash mismatch (modified disk file vs round manifest) -> REJECTS.
- Test F: LLM_VERIFIED with valid provenance -> ACCEPTS.
- Test G: DETERMINISTIC_FALLBACK attempting to claim LLM_VERIFIED -> REJECTS.
"""
import json
import pytest
from pathlib import Path
from datetime import datetime, timezone

from video_editor.artifacts.registry import ArtifactRegistry, compute_file_sha256
from video_editor.artifacts.schema import ArtifactEnvelope, ArtifactStatus, ProvenanceMode
from video_editor.brain.schema import (
    VideoContextDoc, GenerationRecord, GenerationMode, TemporalEvidence,
    ThesisAssertion, validate_video_context_provenance
)
from video_editor.title.review_validator import validate_title_review_round


def _build_test_job(tmp_path: Path, job_id: str = "job_test_001"):
    jdir = tmp_path / job_id
    (jdir / "analysis").mkdir(parents=True, exist_ok=True)
    (jdir / "transcript").mkdir(parents=True, exist_ok=True)

    # Transcript
    tr_path = jdir / "transcript" / "transcript.json"
    tr_segments = [
        {"id": 1, "start": 0.0, "end": 5.0, "text": "A inflação medida pelo IPCA subiu 0,5% no mês."},
        {"id": 2, "start": 5.0, "end": 10.0, "text": "O comitê de política monetária decidiu manter a taxa de juros."}
    ]
    tr_path.write_text(json.dumps(tr_segments, ensure_ascii=False), encoding="utf-8")

    from video_editor.brain.context_extractor import VideoBrainExtractor
    ts_text = VideoBrainExtractor()._build_transcript_text_with_timestamps(tr_segments)
    from video_editor.brain.cache import compute_sha256
    tr_hash = compute_sha256(ts_text)

    # Claims
    cl_path = jdir / "analysis" / "claims.json"
    cl_payload = {
        "version": "2.0.0",
        "job_id": job_id,
        "claims": [{"claim_id": "c1", "text": "A inflação subiu 0,5%"}],
        "status": "SUCCESS"
    }
    cl_path.write_text(json.dumps(cl_payload), encoding="utf-8")

    # Grounding
    gr_path = jdir / "analysis" / "grounding_results.json"
    gr_payload = {
        "version": "2.0.0",
        "job_id": job_id,
        "results": [],
        "status": "SUCCESS"
    }
    gr_path.write_text(json.dumps(gr_payload), encoding="utf-8")

    # Titles V2 Shadow
    t2_path = jdir / "analysis" / "titles_v2_shadow.json"
    t2_payload = {
        "version": "2.0.0",
        "job_id": job_id,
        "status": "GENERATION_UNAVAILABLE",
        "error_reason": "DETERMINISTIC_CONTEXT",
        "selected_titles": [{"title": "O Impacto dos Juros na Inflação", "concept": "Análise macro"}]
    }
    t2_path.write_text(json.dumps(t2_payload), encoding="utf-8")

    return jdir, tr_path, tr_hash


def _setup_reveal_manifest(manifest_path: Path, job_id: str, hashes: dict, review_cohort: str = "DETERMINISTIC_CONTEXT"):
    reveal = {
        "report_type": "TITLE_V2_REVIEW_REVEAL",
        "phase": "FASE_1D.2.1",
        "review_round_id": "round_test_review_01",
        "review_cohort": review_cohort,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "upstream_inputs": {
            job_id: {
                "video_context_hash": hashes.get("video_context", "hash_vc"),
                "claims_hash": hashes.get("claims", "hash_cl"),
                "grounding_results_hash": hashes.get("grounding_results", "hash_gr"),
                "titles_v2_shadow_hash": hashes.get("titles_v2_shadow", "hash_t2"),
                "video_context_generation_mode": "DETERMINISTIC_FALLBACK",
                "video_context_quality": "FALLBACK",
                "review_cohort": review_cohort,
                "video_context_status": "CURRENT"
            }
        },
        "reveal_manifest": {
            "cand_0001": {
                "job_id": job_id,
                "engine": "TitleEngineV2",
                "engine_version": "2.0.0",
                "raw_title": "O Impacto dos Juros na Inflação"
            }
        }
    }
    manifest_path.write_text(json.dumps(reveal, indent=2), encoding="utf-8")
    return reveal


def test_a_current_deterministic_fallback_accepted_in_deterministic_cohort(tmp_path):
    """
    Test A: CURRENT + DETERMINISTIC_FALLBACK + known provenance -> ACCEPTS when cohort=DETERMINISTIC_CONTEXT.
    """
    job_dir, tr_path, tr_hash = _build_test_job(tmp_path, "job_test_a")
    vc_path = job_dir / "analysis" / "video_context.json"

    doc = VideoContextDoc(
        context_quality="FALLBACK",
        generation_record=GenerationRecord(
            generation_id="gen_a_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="local_model",
            provider_available=False,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.DETERMINISTIC_FALLBACK
        ),
        actual_topic="Economia Brasileira e Inflação",
        central_question="Como a taxa Selic afeta a inflação?"
    )
    vc_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    reg = ArtifactRegistry(job_dir)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type="VIDEO_CONTEXT",
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(vc_path),
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.DETERMINISTIC_FALLBACK
    ))
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="claims",
        artifact_type="CLAIMS",
        schema_version="2.0.0",
        engine_name="ClaimLedger",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(job_dir / "analysis" / "claims.json"),
        relative_path="analysis/claims.json",
        provenance_mode=ProvenanceMode.REAL
    ))
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="grounding_results",
        artifact_type="GROUNDING_RESULTS",
        schema_version="2.0.0",
        engine_name="GroundingJudge",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(job_dir / "analysis" / "grounding_results.json"),
        relative_path="analysis/grounding_results.json",
        provenance_mode=ProvenanceMode.REAL
    ))
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="titles_v2_shadow",
        artifact_type="TITLES_V2_SHADOW",
        schema_version="2.0.0",
        engine_name="TitleEngineV2",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(job_dir / "analysis" / "titles_v2_shadow.json"),
        relative_path="analysis/titles_v2_shadow.json",
        provenance_mode=ProvenanceMode.DETERMINISTIC_FALLBACK
    ))

    # Verify status evaluates to CURRENT
    assert reg.evaluate_status("video_context") == ArtifactStatus.CURRENT

    # Setup matching reveal manifest
    hashes = {
        "video_context": compute_file_sha256(vc_path),
        "claims": compute_file_sha256(job_dir / "analysis" / "claims.json"),
        "grounding_results": compute_file_sha256(job_dir / "analysis" / "grounding_results.json"),
        "titles_v2_shadow": compute_file_sha256(job_dir / "analysis" / "titles_v2_shadow.json")
    }
    reveal_file = tmp_path / "reveal_test_a.json"
    _setup_reveal_manifest(reveal_file, "job_test_a", hashes, review_cohort="DETERMINISTIC_CONTEXT")

    # Validate review round
    is_valid, reason, details = validate_title_review_round(
        job_dir=job_dir,
        review_round_id="round_test_review_01",
        candidate_id="cand_0001",
        reveal_path=reveal_file,
        registry=reg
    )
    assert is_valid, f"Expected ACCEPT but got: {reason}"
    assert reason == "ACCEPT"


def test_b_current_unknown_provenance_rejected(tmp_path):
    """
    Test B: CURRENT + UNKNOWN provenance -> REJECTS.
    """
    job_dir, tr_path, tr_hash = _build_test_job(tmp_path, "job_test_b")
    vc_path = job_dir / "analysis" / "video_context.json"

    doc = VideoContextDoc(
        context_quality="FALLBACK",
        generation_record=GenerationRecord(
            generation_id="gen_b_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="local_model",
            provider_available=False,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.DETERMINISTIC_FALLBACK
        ),
        actual_topic="Economia Brasileira",
        central_question="Pergunta de teste"
    )
    vc_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    reg = ArtifactRegistry(job_dir)
    # Envelope has UNKNOWN provenance mode
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type="VIDEO_CONTEXT",
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(vc_path),
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.UNKNOWN  # UNKNOWN PROVENANCE
    ))

    reveal_file = tmp_path / "reveal_test_b.json"
    hashes = {"video_context": compute_file_sha256(vc_path)}
    _setup_reveal_manifest(reveal_file, "job_test_b", hashes, review_cohort="DETERMINISTIC_CONTEXT")

    is_valid, reason, details = validate_title_review_round(
        job_dir=job_dir,
        review_round_id="round_test_review_01",
        candidate_id="cand_0001",
        reveal_path=reveal_file,
        registry=reg
    )
    assert not is_valid
    assert ("UNKNOWN_PROVENANCE" in reason or "STALE_UPSTREAM_ERROR" in reason)


def test_c_stale_known_provenance_rejected(tmp_path):
    """
    Test C: STALE + known provenance -> REJECTS.
    """
    job_dir, tr_path, tr_hash = _build_test_job(tmp_path, "job_test_c")
    vc_path = job_dir / "analysis" / "video_context.json"

    doc = VideoContextDoc(
        context_quality="FALLBACK",
        generation_record=GenerationRecord(
            generation_id="gen_c_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="local_model",
            provider_available=False,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.DETERMINISTIC_FALLBACK
        ),
        actual_topic="Economia Brasileira",
        central_question="Pergunta de teste"
    )
    vc_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    reg = ArtifactRegistry(job_dir)
    # Envelope hash differs from disk content -> artifact is STALE
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type="VIDEO_CONTEXT",
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash="mismatched_stale_content_hash_12345",
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.DETERMINISTIC_FALLBACK
    ))

    assert reg.evaluate_status("video_context") == ArtifactStatus.STALE

    reveal_file = tmp_path / "reveal_test_c.json"
    hashes = {"video_context": compute_file_sha256(vc_path)}
    _setup_reveal_manifest(reveal_file, "job_test_c", hashes, review_cohort="DETERMINISTIC_CONTEXT")

    is_valid, reason, details = validate_title_review_round(
        job_dir=job_dir,
        review_round_id="round_test_review_01",
        candidate_id="cand_0001",
        reveal_path=reveal_file,
        registry=reg
    )
    assert not is_valid
    assert "STALE_UPSTREAM_ERROR" in reason


def test_d_manual_fixture_in_real_review_rejected(tmp_path):
    """
    Test D: MANUAL_FIXTURE in real review -> REJECTS.
    """
    job_dir, tr_path, tr_hash = _build_test_job(tmp_path, "job_test_d")
    vc_path = job_dir / "analysis" / "video_context.json"

    doc = VideoContextDoc(
        context_quality="FALLBACK",
        generation_record=GenerationRecord(
            generation_id="gen_d_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="fixture",
            model="manual_script",
            provider_available=False,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.MANUAL_FIXTURE
        ),
        actual_topic="Economia Brasileira",
        central_question="Pergunta de teste"
    )
    vc_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    reg = ArtifactRegistry(job_dir)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type="VIDEO_CONTEXT",
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(vc_path),
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.MANUAL_FIXTURE
    ))

    reveal_file = tmp_path / "reveal_test_d.json"
    hashes = {"video_context": compute_file_sha256(vc_path)}
    _setup_reveal_manifest(reveal_file, "job_test_d", hashes, review_cohort="DETERMINISTIC_CONTEXT")

    is_valid, reason, details = validate_title_review_round(
        job_dir=job_dir,
        review_round_id="round_test_review_01",
        candidate_id="cand_0001",
        reveal_path=reveal_file,
        registry=reg
    )
    assert not is_valid
    assert "PROVENANCE_REJECTED" in reason


def test_e_round_hash_mismatch_rejected(tmp_path):
    """
    Test E: Round hash mismatch (modified disk file vs round manifest) -> REJECTS.
    """
    job_dir, tr_path, tr_hash = _build_test_job(tmp_path, "job_test_e")
    vc_path = job_dir / "analysis" / "video_context.json"

    doc = VideoContextDoc(
        context_quality="FALLBACK",
        generation_record=GenerationRecord(
            generation_id="gen_e_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="local_model",
            provider_available=False,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.DETERMINISTIC_FALLBACK
        ),
        actual_topic="Economia Brasileira",
        central_question="Pergunta de teste"
    )
    vc_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    actual_disk_hash = compute_file_sha256(vc_path)
    reg = ArtifactRegistry(job_dir)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type="VIDEO_CONTEXT",
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=actual_disk_hash,
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.DETERMINISTIC_FALLBACK
    ))

    # Manifest contains a DIFFERENT hash for video_context (file was modified after round manifest generation)
    reveal_file = tmp_path / "reveal_test_e.json"
    hashes = {"video_context": "different_manifest_hash_post_round_tamper"}
    _setup_reveal_manifest(reveal_file, "job_test_e", hashes, review_cohort="DETERMINISTIC_CONTEXT")

    is_valid, reason, details = validate_title_review_round(
        job_dir=job_dir,
        review_round_id="round_test_review_01",
        candidate_id="cand_0001",
        reveal_path=reveal_file,
        registry=reg
    )
    assert not is_valid
    assert "UPSTREAM_HASH_MISMATCH" in reason


def test_f_llm_verified_valid_accepted(tmp_path):
    """
    Test F: LLM_VERIFIED with valid provenance -> ACCEPTS.
    """
    job_dir, tr_path, tr_hash = _build_test_job(tmp_path, "job_test_f")
    vc_path = job_dir / "analysis" / "video_context.json"

    doc = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        generation_record=GenerationRecord(
            generation_id="gen_f_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="gemini",
            model="gemini-2.5-pro",
            provider_available=True,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.LLM
        ),
        actual_topic="Economia Brasileira e Inflação",
        central_question="Como a taxa Selic afeta a inflação?",
        main_thesis=ThesisAssertion(
            text="O vídeo argumenta que a inflação subiu 0,5% no mês.",
            evidence=TemporalEvidence(
                start_time=0.0,
                end_time=5.0,
                quote="A inflação medida pelo IPCA subiu 0,5% no mês."
            )
        )
    )
    vc_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    reg = ArtifactRegistry(job_dir)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type="VIDEO_CONTEXT",
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(vc_path),
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.LLM
    ))
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="claims",
        artifact_type="CLAIMS",
        schema_version="2.0.0",
        engine_name="ClaimLedger",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(job_dir / "analysis" / "claims.json"),
        relative_path="analysis/claims.json",
        provenance_mode=ProvenanceMode.REAL
    ))
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="grounding_results",
        artifact_type="GROUNDING_RESULTS",
        schema_version="2.0.0",
        engine_name="GroundingJudge",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(job_dir / "analysis" / "grounding_results.json"),
        relative_path="analysis/grounding_results.json",
        provenance_mode=ProvenanceMode.REAL
    ))
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="titles_v2_shadow",
        artifact_type="TITLES_V2_SHADOW",
        schema_version="2.0.0",
        engine_name="TitleEngineV2",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(job_dir / "analysis" / "titles_v2_shadow.json"),
        relative_path="analysis/titles_v2_shadow.json",
        provenance_mode=ProvenanceMode.REAL
    ))

    # Verify status evaluates to CURRENT
    assert reg.evaluate_status("video_context") == ArtifactStatus.CURRENT

    reveal_file = tmp_path / "reveal_test_f.json"
    hashes = {
        "video_context": compute_file_sha256(vc_path),
        "claims": compute_file_sha256(job_dir / "analysis" / "claims.json"),
        "grounding_results": compute_file_sha256(job_dir / "analysis" / "grounding_results.json"),
        "titles_v2_shadow": compute_file_sha256(job_dir / "analysis" / "titles_v2_shadow.json")
    }
    _setup_reveal_manifest(reveal_file, "job_test_f", hashes, review_cohort="LLM_CONTEXT")

    is_valid, reason, details = validate_title_review_round(
        job_dir=job_dir,
        review_round_id="round_test_review_01",
        candidate_id="cand_0001",
        reveal_path=reveal_file,
        registry=reg
    )
    assert is_valid, f"Expected ACCEPT but got: {reason}"
    assert reason == "ACCEPT"


def test_g_deterministic_fallback_cannot_masquerade_as_llm_verified(tmp_path):
    """
    Test G: DETERMINISTIC_FALLBACK attempting to claim LLM_VERIFIED -> REJECTS.
    """
    job_dir, tr_path, tr_hash = _build_test_job(tmp_path, "job_test_g")
    vc_path = job_dir / "analysis" / "video_context.json"

    # Lies about quality: claims LLM_VERIFIED but generation_mode is DETERMINISTIC_FALLBACK
    doc = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        generation_record=GenerationRecord(
            generation_id="gen_g_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="local_model",
            provider_available=False,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.DETERMINISTIC_FALLBACK  # Mode contradicts LLM_VERIFIED claim!
        ),
        actual_topic="Economia Brasileira",
        central_question="Pergunta de teste"
    )
    vc_path.write_text(doc.model_dump_json(indent=2), encoding="utf-8")

    # validate_video_context_provenance must catch this mode contradiction
    is_valid_doc, doc_reason = validate_video_context_provenance(doc, tr_path)
    assert not is_valid_doc
    assert "INVALID_GENERATION_MODE" in doc_reason

    reg = ArtifactRegistry(job_dir)
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type="VIDEO_CONTEXT",
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(vc_path),
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.REAL  # Attempting to register as REAL!
    ))

    # evaluate_status must reject it
    assert reg.evaluate_status("video_context") == ArtifactStatus.UNKNOWN_PROVENANCE

    reveal_file = tmp_path / "reveal_test_g.json"
    hashes = {"video_context": compute_file_sha256(vc_path)}
    _setup_reveal_manifest(reveal_file, "job_test_g", hashes, review_cohort="DETERMINISTIC_CONTEXT")

    is_valid, reason, details = validate_title_review_round(
        job_dir=job_dir,
        review_round_id="round_test_review_01",
        candidate_id="cand_0001",
        reveal_path=reveal_file,
        registry=reg
    )
    assert not is_valid
    assert ("UNKNOWN_PROVENANCE" in reason or "STALE_UPSTREAM_ERROR" in reason)
