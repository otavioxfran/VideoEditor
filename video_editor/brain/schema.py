from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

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

    chapters: List[ChapterMarker] = Field(default_factory=list)
    entities: List[Dict[str, Any]] = Field(default_factory=list)
    claims: List[ClaimStatement] = Field(default_factory=list)
    examples: List[TemporalEvidence] = Field(default_factory=list)
    analogies: List[TemporalEvidence] = Field(default_factory=list)
    jokes_and_punchlines: List[TemporalEvidence] = Field(default_factory=list)
    tangents: List[TangentDigression] = Field(default_factory=list)
    potential_hooks: List[TemporalEvidence] = Field(default_factory=list)
