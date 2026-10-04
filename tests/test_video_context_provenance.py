import json
import pytest
from pathlib import Path
from datetime import datetime, timezone

from video_editor.brain.schema import (
    VideoContextDoc, GenerationRecord, GenerationMode, TemporalEvidence,
    ThesisAssertion, ChapterMarker, validate_video_context_provenance
)
from video_editor.brain.cache import compute_sha256
from video_editor.artifacts.registry import ArtifactRegistry
from video_editor.artifacts.schema import ArtifactEnvelope, ProvenanceMode, ArtifactStatus


@pytest.fixture
def sample_transcript_file(tmp_path):
    tr_path = tmp_path / "transcript.json"
    segments = [
        {"id": 1, "start": 0.0, "end": 5.0, "text": "Este é um teste de gravação sobre a economia brasileira."},
        {"id": 2, "start": 5.0, "end": 10.0, "text": "O dado concreto mostra que a inflação está caindo no país."}
    ]
    tr_path.write_text(json.dumps(segments, ensure_ascii=False), encoding="utf-8")
    return tr_path


def test_rejects_missing_generation_record_for_llm_verified(sample_transcript_file):
    tr_text = sample_transcript_file.read_text(encoding="utf-8")
    tr_hash = compute_sha256(tr_text)

    doc = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        generation_record=None,  # Missing generation record!
        actual_topic="Economia Brasileira",
        central_question="Como está a inflação?",
        main_thesis=ThesisAssertion(
            text="O vídeo argumenta que a inflação está caindo.",
            evidence=TemporalEvidence(
                start_time=5.0,
                end_time=10.0,
                evidence_segment_ids=[2],
                quote="inflação está caindo",
                confidence=1.0
            )
        )
    )

    is_valid, reason = validate_video_context_provenance(doc, sample_transcript_file)
    assert not is_valid
    assert "MISSING_GENERATION_RECORD" in reason


def test_rejects_transcript_hash_mismatch(sample_transcript_file):
    doc = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        generation_record=GenerationRecord(
            generation_id="gen_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="test_model",
            provider_available=True,
            input_transcript_hash="deadbeef12345678",  # Wrong transcript hash!
            generation_mode=GenerationMode.LLM
        ),
        actual_topic="Economia Brasileira",
        central_question="Como está a inflação?",
        main_thesis=ThesisAssertion(
            text="O vídeo argumenta que a inflação está caindo.",
            evidence=TemporalEvidence(
                start_time=5.0,
                end_time=10.0,
                evidence_segment_ids=[2],
                quote="inflação está caindo",
                confidence=1.0
            )
        )
    )

    is_valid, reason = validate_video_context_provenance(doc, sample_transcript_file)
    assert not is_valid
    assert "TRANSCRIPT_HASH_MISMATCH" in reason


def test_rejects_hallucinated_quote(sample_transcript_file):
    tr_text = sample_transcript_file.read_text(encoding="utf-8")
    tr_hash = compute_sha256(tr_text)

    doc = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        generation_record=GenerationRecord(
            generation_id="gen_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="test_model",
            provider_available=True,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.LLM
        ),
        actual_topic="Economia Brasileira",
        central_question="Como está a inflação?",
        main_thesis=ThesisAssertion(
            text="O vídeo argumenta que o PIB cresceu 10%.",
            evidence=TemporalEvidence(
                start_time=5.0,
                end_time=10.0,
                evidence_segment_ids=[2],
                quote="frase inventada que não existe na transcrição em lugar nenhum",
                confidence=1.0
            )
        )
    )

    is_valid, reason = validate_video_context_provenance(doc, sample_transcript_file)
    assert not is_valid
    assert "UNVERIFIED_EVIDENCE_QUOTE" in reason


def test_accepts_valid_llm_generation(sample_transcript_file):
    tr_text = sample_transcript_file.read_text(encoding="utf-8")
    tr_hash = compute_sha256(tr_text)

    doc = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        generation_record=GenerationRecord(
            generation_id="gen_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="test_model",
            provider_available=True,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.LLM
        ),
        actual_topic="Economia Brasileira",
        central_question="Como está a inflação?",
        main_thesis=ThesisAssertion(
            text="O vídeo argumenta que a inflação está caindo no país.",
            evidence=TemporalEvidence(
                start_time=5.0,
                end_time=10.0,
                evidence_segment_ids=[2],
                quote="inflação está caindo no país",
                confidence=1.0
            )
        )
    )

    is_valid, reason = validate_video_context_provenance(doc, sample_transcript_file)
    assert is_valid
    assert reason == "VALID"


def test_accepts_deterministic_fallback(sample_transcript_file):
    tr_text = sample_transcript_file.read_text(encoding="utf-8")
    tr_hash = compute_sha256(tr_text)

    doc = VideoContextDoc(
        context_quality="FALLBACK",
        error_reason="LLM_OFFLINE",
        generation_record=GenerationRecord(
            generation_id="gen_fallback_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="local_model",
            provider_available=False,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.DETERMINISTIC_FALLBACK
        ),
        actual_topic="Tema pendente de validação LLM",
        central_question="Pergunta investigativa pendente de validação LLM"
    )

    is_valid, reason = validate_video_context_provenance(doc, sample_transcript_file)
    assert is_valid
    assert reason == "VALID"


def test_artifact_registry_anti_laundering(tmp_path, sample_transcript_file):
    reg = ArtifactRegistry(tmp_path)
    analysis_dir = tmp_path / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    vc_file = analysis_dir / "video_context.json"

    # Save an invalid / unprovenanced video context
    invalid_data = {
        "context_quality": "LLM_VERIFIED",
        "actual_topic": "Manual Text",
        "central_question": "Fake question"
    }
    vc_file.write_text(json.dumps(invalid_data), encoding="utf-8")

    envelope = ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type="VIDEO_CONTEXT",
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash="some_hash",
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.REAL  # Attempting to launder as REAL!
    )
    reg.register_artifact(envelope, relative_path="analysis/video_context.json")

    status = reg.evaluate_status("video_context")
    assert status == ArtifactStatus.UNKNOWN_PROVENANCE


def test_manual_quarantine_field_graft_causes_invalid_or_stale_provenance(tmp_path, sample_transcript_file):
    """
    FASE 1D.2 REGRESSION TEST:
    Verifies that grafting manual or quarantined fields into a canonical VIDEO_CONTEXT
    is detected as invalid/stale by validate_video_context_provenance and ArtifactRegistry.
    """
    analysis_dir = tmp_path / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    vc_file = analysis_dir / "video_context.json"

    tr_text = sample_transcript_file.read_text(encoding="utf-8")
    tr_hash = compute_sha256(tr_text)

    # 1. Start with canonical deterministic fallback
    doc = VideoContextDoc(
        context_quality="FALLBACK",
        generation_record=GenerationRecord(
            generation_id="gen_001",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider="llm",
            model="local_model",
            provider_available=False,
            input_transcript_hash=tr_hash,
            generation_mode=GenerationMode.DETERMINISTIC_FALLBACK
        ),
        actual_topic="Tema pendente de validação LLM",
        central_question="Pergunta investigativa pendente de validação LLM"
    )

    # Canonical document passes validation
    is_valid, _ = validate_video_context_provenance(doc, sample_transcript_file)
    assert is_valid

    # 2. Graft unprovenanced manual fields & claim LLM_VERIFIED
    doc.context_quality = "LLM_VERIFIED"
    doc.actual_topic = "Manual Grafted Topic"
    doc.main_thesis = ThesisAssertion(
        text="Grafted argument not from real LLM execution",
        evidence=TemporalEvidence(
            start_time=0.0,
            end_time=5.0,
            quote="citação inventada que não existe",
            confidence=1.0
        )
    )

    # validate_video_context_provenance must strictly reject the graft
    is_valid_graft, reason = validate_video_context_provenance(doc, sample_transcript_file)
    assert not is_valid_graft
    assert ("INVALID_GENERATION_MODE" in reason or "UNVERIFIED_EVIDENCE_QUOTE" in reason or "PROVIDER_UNAVAILABLE" in reason)

    # 3. ArtifactRegistry must flag the grafted artifact as UNKNOWN_PROVENANCE
    vc_file.write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    file_hash = compute_sha256(vc_file.read_text(encoding="utf-8"))

    reg = ArtifactRegistry(tmp_path)
    envelope = ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type="VIDEO_CONTEXT",
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=file_hash,
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.REAL
    )
    reg.register_artifact(envelope, relative_path="analysis/video_context.json")

    assert reg.evaluate_status("video_context") == ArtifactStatus.UNKNOWN_PROVENANCE

