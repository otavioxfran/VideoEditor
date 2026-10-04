from enum import Enum
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field

class SegmentCategory(str, Enum):
    KEEP = "KEEP"
    CUT_AUTO = "CUT_AUTO"
    POSSIBLE_CUT = "POSSIBLE_CUT"
    POSSIBLE_RETAKE = "POSSIBLE_RETAKE"
    REPETITION = "REPETITION"
    ACCIDENTAL_SILENCE = "ACCIDENTAL_SILENCE"
    CREATIVE_PAUSE = "CREATIVE_PAUSE"
    RETAKE_PREFIX = "RETAKE_PREFIX"
    RETAKE_SUFFIX_PREFIX = "RETAKE_SUFFIX_PREFIX"
    SEMANTIC_RETAKE = "SEMANTIC_RETAKE"
    SEMANTIC_RETAKE_CANDIDATE = "SEMANTIC_RETAKE_CANDIDATE"
    SPECIFICATION = "SPECIFICATION"
    ELABORATION = "ELABORATION"
    TOPIC_RETURN = "TOPIC_RETURN"
    EXAMPLE = "EXAMPLE"
    CONTINUATION = "CONTINUATION"
    INTENTIONAL_REPETITION = "INTENTIONAL_REPETITION"
    YT_POLICY_REVIEW = "YT_POLICY_REVIEW"
    MONETIZATION_REVIEW = "MONETIZATION_REVIEW"
    COPYRIGHT_REVIEW = "COPYRIGHT_REVIEW"
    LEGAL_REVIEW = "LEGAL_REVIEW"
    PRIVACY_REVIEW = "PRIVACY_REVIEW"
    FACT_CHECK = "FACT_CHECK"
    SHORT_CANDIDATE = "SHORT_CANDIDATE"

class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

class WordTiming(BaseModel):
    word: str
    start: float
    end: float
    probability: float

class Flag(BaseModel):
    flag_id: str
    segment_id: int
    start_time: float
    end_time: float
    transcript: str
    category: SegmentCategory
    risk_level: RiskLevel
    reason: str
    suggested_action: str
    optional_safer_wording: Optional[str] = None
    user_override: str = "PENDING"  # PENDING, APPROVED, REJECTED, CUT

    # Structured Semantic Metadata (RiskEngineV2)
    discourse_type: Optional[str] = None
    target_type: Optional[str] = None
    target_text: Optional[str] = None
    is_identifiable: bool = False
    is_real_world_entity: bool = False
    assertion_type: Optional[str] = None
    grounding_status: Optional[str] = None
    claim_id: Optional[str] = None
    ambiguity_status: Optional[str] = None
    classification_confidence: float = 1.0
    entity_confidence: float = 1.0
    claim_mapping_confidence: float = 1.0
    grounding_confidence: float = 1.0
    grounding_artifact_id: Optional[str] = None
    grounding_verdict: Optional[str] = None
    adjudication_mode: Optional[str] = None
    evidence_chunk_ids: List[str] = Field(default_factory=list)
    provenance_valid: bool = True
    factual_context_mode: Optional[str] = None

class Segment(BaseModel):
    id: int
    start_time: float
    end_time: float
    transcript: str
    category: SegmentCategory = SegmentCategory.KEEP
    status: str = "KEEP"  # KEEP or CUT_AUTO or FLAGGED
    cut_reason: Optional[str] = None
    rule_matched: Optional[str] = None
    confidence: float = 1.0
    silence_before: float = 0.0
    words: List[WordTiming] = Field(default_factory=list)
    flags: List[Flag] = Field(default_factory=list)

class VideoMetadata(BaseModel):
    source_file: str
    duration: float
    width: int = 1920
    height: int = 1080
    fps: float = 30.0
    audio_channels: int = 2
    sample_rate: int = 44100
    whisper_model: str = "small"
    whisper_device: str = "cuda"

class SilenceGap(BaseModel):
    id: int
    start_time: float
    end_time: float
    original_duration: float
    suggested_duration: float
    cut_start_time: Optional[float] = None
    cut_end_time: Optional[float] = None
    time_saved_if_compressed: float = 0.0
    category: str = "KEEP"  # KEEP, POSSIBLE_SILENCE_CUT, SILENCE_COMPRESSION_CANDIDATE, CREATIVE_PAUSE, RETAKE_SILENCE
    suggested_action: str = "KEEP"  # KEEP, COMPRESS, CREATIVE_PAUSE
    status: str = "KEEP"  # KEEP (default conservative) or COMPRESS
    reason: str = ""
    prev_segment_id: Optional[int] = None
    prev_transcript: Optional[str] = None
    next_segment_id: Optional[int] = None
    next_transcript: Optional[str] = None
    protected_by_creative: bool = False

class DecisionsSummary(BaseModel):
    original_duration_seconds: float
    suggested_duration_seconds: float
    total_removed_seconds: float
    total_segments: int
    auto_cuts_count: int
    flags_count: int
    possible_cuts_count: int = 0
    silence_gaps_count: int = 0
    silence_candidates_count: int = 0
    cut_auto_accepted: int = 0
    cut_auto_rejected: int = 0
    creative_pauses_marked: int = 0
    cut_auto_precision: float = 1.0
    minutes_saved: float = 0.0
    risk_breakdown: Dict[str, int] = Field(default_factory=dict)

class DecisionsDoc(BaseModel):
    version: str = "1.0.0"
    metadata: VideoMetadata
    summary: DecisionsSummary
    segments: List[Segment]
    flags: List[Flag]
    auto_cuts: List[Dict[str, Any]] = Field(default_factory=list)
    silences: List[Dict[str, Any]] = Field(default_factory=list)
    user_overrides: Dict[str, str] = Field(default_factory=dict)

