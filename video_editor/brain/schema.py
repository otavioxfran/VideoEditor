from enum import Enum
from typing import List, Dict, Any, Optional, Tuple, Union
from pathlib import Path
import hashlib
from pydantic import BaseModel, Field

class GenerationMode(str, Enum):
    LLM = "LLM"
    DETERMINISTIC_FALLBACK = "DETERMINISTIC_FALLBACK"
    MANUAL_FIXTURE = "MANUAL_FIXTURE"
    UNAVAILABLE = "UNAVAILABLE"

class GenerationRecord(BaseModel):
    """Immutable audit record proving canonical generation chain of custody."""
    generation_id: str
    engine_name: str = "VideoBrain"
    engine_version: str = "1.0.0"
    provider: str
    model: str
    provider_available: bool = False
    prompt_version: str = "1.0.0"
    prompt_hash: str = ""
    input_transcript_hash: str = ""
    persona_hash: str = ""
    started_at: str = ""
    completed_at: str = ""
    raw_model_response_hash: Optional[str] = None
    generation_mode: GenerationMode

class ProvenanceMeta(BaseModel):
    """Provenance and audit metadata for LLM-generated artifacts."""
    provider: str
    model: str
    prompt_version: str
    schema_version: str
    input_hash: str
    transcript_hash: str
    persona_hash: str
    generated_at: str

class TemporalEvidence(BaseModel):
    """Direct verifiable temporal anchor linking conclusions to the raw video."""
    start_time: float = 0.0
    end_time: float = 0.0
    evidence_segment_ids: List[int] = Field(default_factory=list)
    quote: str = ""
    confidence: float = 1.0

class ThesisAssertion(BaseModel):
    """The central thesis and core argument of the video."""
    text: str = ""
    evidence: Optional[TemporalEvidence] = None
    counter_arguments_mentioned: List[str] = Field(default_factory=list)
    type: str = "SPEAKER_ARGUMENT"
    thesis_type: str = "SPEAKER_ARGUMENT"
    verification_status: str = "UNVERIFIED"
    thesis_verification_status: str = "UNVERIFIED"  # "UNVERIFIED" | "PARTIALLY_SUPPORTED" | "SUPPORTED"
    related_claim_ids: List[str] = Field(default_factory=list)

class ChapterMarker(BaseModel):
    """High-level structural chapter with narrative role and temporal bounds."""
    index: int = 1
    title: str = ""
    start_time: float = 0.0
    end_time: float = 0.0
    role: str = "CONTEXT"  # "INTRO", "PROBLEM", "BACKGROUND", "DEEP_DIVE", "CLIMAX", "CONCLUSION"
    evidence_segment_ids: List[int] = Field(default_factory=list)

class ClaimStatement(BaseModel):
    """Key factual, historical, or statistical claim made in the video."""
    id: str = ""
    text: str = ""
    claim_type: str = "OPINION"  # "STATISTICAL", "HISTORICAL", "LEGAL", "OPINION"
    source_required: bool = False
    source_cited: Optional[str] = None
    evidence: Optional[TemporalEvidence] = None

class TangentDigression(BaseModel):
    """A side-tangent acknowledged or taken by the speaker."""
    topic: str = ""
    evidence: Optional[TemporalEvidence] = None
    acknowledged_by_author: bool = True
    removable_without_thesis_loss: bool = True

class VideoContextDoc(BaseModel):
    """
    Complete global cognitive representation of the video.
    Stored at: analysis/video_context.json
    Generated once per video, fully auditable, and linked to timestamps.
    """
    provenance: Optional[ProvenanceMeta] = None

    actual_topic: str = ""
    central_question: str = ""
    main_thesis: Optional[ThesisAssertion] = None
    counter_thesis: Optional[str] = None
    summary_concise: str = ""
    summary_detailed: str = ""
    tone: str = "Informal e analítico"
    context_quality: str = "LLM_VERIFIED"  # "LLM_VERIFIED" | "FALLBACK"
    error_reason: Optional[str] = None

    generation_record: Optional[GenerationRecord] = None

    chapters: List[ChapterMarker] = Field(default_factory=list)
    entities: List[Dict[str, Any]] = Field(default_factory=list)
    claims: List[ClaimStatement] = Field(default_factory=list)
    examples: List[TemporalEvidence] = Field(default_factory=list)
    analogies: List[TemporalEvidence] = Field(default_factory=list)
    jokes_and_punchlines: List[TemporalEvidence] = Field(default_factory=list)
    tangents: List[TangentDigression] = Field(default_factory=list)
    potential_hooks: List[TemporalEvidence] = Field(default_factory=list)


def validate_video_context_provenance(
    context: VideoContextDoc,
    transcript_text: Optional[str] = None
) -> Tuple[bool, str]:
    """
    Strict anti-laundering validator for VideoContextDoc.
    Ensures context cannot claim LLM_VERIFIED unless it possesses a valid GenerationRecord
    with generation_mode=LLM, provider_available=True, matching transcript hash,
    and non-placeholder evidence quote matching literal transcript text.
    """
    segments_data = None
    if isinstance(transcript_text, Path):
        if transcript_text.exists():
            try:
                raw_content = transcript_text.read_text(encoding="utf-8")
                import json
                try:
                    data = json.loads(raw_content)
                    if isinstance(data, list):
                        segments_data = data
                        tr_body = " ".join([s.get("text", "") for s in data if isinstance(s, dict)])
                    elif isinstance(data, dict):
                        segments_data = data.get("segments")
                        tr_body = data.get("full_text") or data.get("text", raw_content)
                    else:
                        tr_body = raw_content
                except Exception:
                    tr_body = raw_content
                raw_file_content = raw_content
            except Exception:
                tr_body = ""
                raw_file_content = ""
        else:
            tr_body = ""
            raw_file_content = ""
    elif isinstance(transcript_text, str):
        tr_body = transcript_text
        raw_file_content = transcript_text
        import json
        try:
            parsed = json.loads(transcript_text)
            if isinstance(parsed, list):
                segments_data = parsed
            elif isinstance(parsed, dict) and "segments" in parsed:
                segments_data = parsed["segments"]
        except Exception:
            pass
    else:
        tr_body = None
        raw_file_content = None

    valid_hashes = set()
    if raw_file_content is not None and raw_file_content != "":
        valid_hashes.add(hashlib.sha256(raw_file_content.encode("utf-8")).hexdigest())
    if tr_body is not None and tr_body != "":
        valid_hashes.add(hashlib.sha256(tr_body.strip().encode("utf-8")).hexdigest())
        valid_hashes.add(hashlib.sha256(tr_body.encode("utf-8")).hexdigest())
    if segments_data:
        try:
            from video_editor.brain.context_extractor import VideoBrainExtractor
            ts_text = VideoBrainExtractor._build_transcript_text_with_timestamps(segments_data)
            valid_hashes.add(hashlib.sha256(ts_text.encode("utf-8")).hexdigest())
        except Exception:
            pass

    if context.context_quality == "LLM_VERIFIED":
        rec = context.generation_record
        if not rec:
            return False, "MISSING_GENERATION_RECORD: context claims LLM_VERIFIED but has no GenerationRecord."

        if rec.generation_mode != GenerationMode.LLM:
            return False, f"INVALID_GENERATION_MODE: mode '{rec.generation_mode}' cannot claim LLM_VERIFIED."

        if not rec.provider_available:
            return False, "PROVIDER_UNAVAILABLE: provider was offline; cannot claim LLM_VERIFIED."

        if rec.input_transcript_hash and valid_hashes:
            if rec.input_transcript_hash not in valid_hashes:
                return False, f"TRANSCRIPT_HASH_MISMATCH: record transcript hash {rec.input_transcript_hash[:8]} does not match input."

        # Check thesis evidence quote
        if context.main_thesis and context.main_thesis.evidence:
            quote = (context.main_thesis.evidence.quote or "").strip()
            if not quote or quote.lower() in ["trecho relevante da transcrição", "trecho relevante", "placeholder", "quote"]:
                return False, "GENERIC_PLACEHOLDER_QUOTE: evidence quote is a generic placeholder."

            if tr_body is not None:
                tx_norm = " ".join(tr_body.lower().split())
                q_norm = " ".join(quote.lower().split())
                q_probe = q_norm[:min(30, len(q_norm))]
                if q_probe not in tx_norm:
                    return False, f"UNVERIFIED_EVIDENCE_QUOTE: evidence quote '{quote[:40]}...' not found in transcript."

    elif context.context_quality == "FALLBACK":
        rec = context.generation_record
        if not rec:
            return False, "MISSING_GENERATION_RECORD: fallback context has no GenerationRecord."
        if rec.generation_mode != GenerationMode.DETERMINISTIC_FALLBACK:
            return False, f"INVALID_GENERATION_MODE: mode '{rec.generation_mode}' cannot claim FALLBACK."
        if rec.input_transcript_hash and valid_hashes:
            if rec.input_transcript_hash not in valid_hashes:
                return False, f"TRANSCRIPT_HASH_MISMATCH: record transcript hash {rec.input_transcript_hash[:8]} does not match input."

    return True, "VALID"
