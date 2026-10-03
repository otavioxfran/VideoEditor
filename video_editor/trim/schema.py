# video_editor/trim/schema.py
"""
Pydantic Schemas for Editorial Trim V1.
Defines EditorUnit, RemovabilityDimensions, EditorialRecommendation,
RemovalDamageCategory, DependencyRelation, DependencyEdge, and EditorialTrimAssessment.
"""

from enum import Enum
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field


class SemanticRole(str, Enum):
    """Semantic/discursive function of an EditorUnit in the video narrative."""
    THESIS = "THESIS"
    ARGUMENT = "ARGUMENT"
    EVIDENCE = "EVIDENCE"
    EXAMPLE = "EXAMPLE"
    ANECDOTE = "ANECDOTE"
    ANALOGY = "ANALOGY"
    JOKE = "JOKE"
    TANGENT = "TANGENT"
    TRANSITION = "TRANSITION"
    COUNTERARGUMENT = "COUNTERARGUMENT"
    CALLBACK = "CALLBACK"
    CONCLUSION = "CONCLUSION"
    PRODUCTION_ASIDE = "PRODUCTION_ASIDE"
    META_COMMENTARY = "META_COMMENTARY"
    BLOOPER = "BLOOPER"
    OTHER = "OTHER"


class EditorialRecommendation(str, Enum):
    """
    Editorial recommendation for a unit.
    All recommendations are advisory; editorial trim never performs CUT_AUTO.
    """
    KEEP_STRONG = "KEEP_STRONG"
    KEEP_PERSONALITY = "KEEP_PERSONALITY"
    TANGENT_CANDIDATE = "TANGENT_CANDIDATE"
    REDUNDANCY_CANDIDATE = "REDUNDANCY_CANDIDATE"
    COMPRESSION_CANDIDATE = "COMPRESSION_CANDIDATE"
    REMOVAL_RISK_HIGH = "REMOVAL_RISK_HIGH"


class RemovalDamageCategory(str, Enum):
    """
    Evaluation of what breaks if this unit is excised:
    'O que deixa de funcionar se este bloco desaparecer?'
    """
    NONE = "NONE"
    MINOR_CONTEXT_LOSS = "MINOR_CONTEXT_LOSS"
    ARGUMENT_GAP = "ARGUMENT_GAP"
    SETUP_WITHOUT_PAYOFF = "SETUP_WITHOUT_PAYOFF"
    PAYOFF_WITHOUT_SETUP = "PAYOFF_WITHOUT_SETUP"
    CALLBACK_BREAK = "CALLBACK_BREAK"
    TRANSITION_BREAK = "TRANSITION_BREAK"
    PERSONALITY_LOSS = "PERSONALITY_LOSS"
    MAJOR_COHERENCE_BREAK = "MAJOR_COHERENCE_BREAK"


class DependencyRelation(str, Enum):
    """Explicit rhetorical/narrative dependency between two EditorUnits."""
    SETUP_FOR = "SETUP_FOR"
    PAYOFF_OF = "PAYOFF_OF"
    CALLBACK_TO = "CALLBACK_TO"
    EXPLAINS = "EXPLAINS"
    ELABORATES = "ELABORATES"
    CONTRASTS_WITH = "CONTRASTS_WITH"
    REQUIRES_CONTEXT_FROM = "REQUIRES_CONTEXT_FROM"
    TRANSITION_TO = "TRANSITION_TO"


class DependencyEdge(BaseModel):
    """A directed edge in the EditorialDependencyGraph."""
    source_unit_id: str
    target_unit_id: str
    relation: DependencyRelation
    weight: float = 1.0
    description: str = ""


class RemovabilityDimensions(BaseModel):
    """
    Twelve explainable, independent dimensions evaluated for each EditorUnit.
    Scores range from 0.0 (minimal) to 1.0 (maximal).
    """
    thesis_relevance: float = Field(0.0, description="Direct relevance to central question/thesis")
    information_gain: float = Field(0.0, description="Novel information/facts/data introduced")
    redundancy: float = Field(0.0, description="Repetition of ideas already explained earlier")
    personality_value: float = Field(0.0, description="Alignment with OTÁVIO persona voice, tone, and irony")
    humor_payoff: float = Field(0.0, description="Strength of punchlines, comedic timing or deadpan wit")
    story_value: float = Field(0.0, description="Narrative engagement, personal anecdote, or investigation arc")
    setup_dependency: float = Field(0.0, description="How strongly subsequent units rely on this as a setup")
    callback_dependency: float = Field(0.0, description="How strongly this unit references an earlier setup")
    context_dependency: float = Field(0.0, description="Syntactic/deictic dependence on immediate context")
    transition_importance: float = Field(0.0, description="Structural bridge connecting distinct chapters/topics")
    pacing_cost: float = Field(0.0, description="Pacing drag caused by excessive length with low density")
    removal_coherence: float = Field(0.0, description="How smoothly the surrounding edit flows if removed")


class SpanType(str, Enum):
    """Explicit semantic/temporal type for any sub-span within an EditorUnit."""
    CORE = "CORE"
    OPTIONAL = "OPTIONAL"
    NEUTRAL_KEEP = "NEUTRAL_KEEP"
    NON_SPEECH_GAP = "NON_SPEECH_GAP"


class SpanInfo(BaseModel):
    """Sub-span inside a unit for compression/shorten candidate identification."""
    start_time: float
    end_time: float
    text: str = ""
    duration: float
    reason: Optional[str] = None
    removability_score: float = 0.0
    span_type: str = "OPTIONAL"  # CORE | OPTIONAL | NEUTRAL_KEEP | NON_SPEECH_GAP


class EditorUnit(BaseModel):
    """
    Coherent discursive block grouping one or more consecutive Whisper ASR segments.
    The primary unit of analysis for editorial decisions.
    """
    unit_id: str
    start_time: float
    end_time: float
    duration: float
    segment_ids: List[int] = Field(default_factory=list)
    text: str
    chapter_id: Optional[int] = None
    chapter_title: Optional[str] = None
    speaker: Optional[str] = "Narrador"
    semantic_role: SemanticRole = SemanticRole.OTHER
    semantic_annotations: List[str] = Field(default_factory=list)
    role_confidence: float = 1.0
    dependencies_outgoing: List[DependencyEdge] = Field(default_factory=list)
    dependencies_incoming: List[DependencyEdge] = Field(default_factory=list)
    core_span: Optional[SpanInfo] = None
    core_spans: List[SpanInfo] = Field(default_factory=list)
    optional_spans: List[SpanInfo] = Field(default_factory=list)
    all_spans: List[SpanInfo] = Field(default_factory=list)


class PreviewInfo(BaseModel):
    """Information for seamless virtual rough cut A/B playback without rendering."""
    pre_context_start: float
    pre_context_end: float
    post_context_start: float
    post_context_end: float
    skip_start: float
    skip_end: float
    unit_start: float
    unit_end: float
    shorten_skip_intervals: List[Dict[str, float]] = Field(default_factory=list)


class EditorialTrimAssessment(BaseModel):
    """
    Complete editorial assessment of an EditorUnit including multidimensional scores,
    recommendations, explicit editorial conflicts (WHY_REMOVE vs WHY_KEEP), and preview anchors.
    """
    unit_id: str
    start_time: float
    end_time: float
    duration: float
    text: str
    summary: str
    chapter_id: Optional[int] = None
    chapter_title: Optional[str] = None
    semantic_role: SemanticRole
    semantic_annotations: List[str] = Field(default_factory=list)
    dimensions: RemovabilityDimensions
    dependencies_outgoing: List[DependencyEdge] = Field(default_factory=list)
    dependencies_incoming: List[DependencyEdge] = Field(default_factory=list)
    removability_score: float = Field(0.0, ge=0.0, le=1.0)
    recommendation: EditorialRecommendation
    removal_damage: RemovalDamageCategory
    why_remove: str
    why_keep: str
    editorial_conflict: str
    core_span: Optional[SpanInfo] = None
    core_spans: List[SpanInfo] = Field(default_factory=list)
    optional_spans: List[SpanInfo] = Field(default_factory=list)
    all_spans: List[SpanInfo] = Field(default_factory=list)
    preview_info: PreviewInfo


class HumanReviewCategory(str, Enum):
    """Categorization of items in the human review queue."""
    CANDIDATE = "CANDIDATE"
    CONTROL_TOP_KEEP = "CONTROL_TOP_KEEP"
    CONTROL_RANDOM_KEEP = "CONTROL_RANDOM_KEEP"
    CONTROL_PERSONA_NON_PROTECTED = "CONTROL_PERSONA_NON_PROTECTED"


class HumanEditorialReviewItem(BaseModel):
    """Individual item presented in the human validation queue."""
    unit_id: str
    start_time: float
    end_time: float
    duration: float
    text: str
    chapter_title: Optional[str] = None
    semantic_role: SemanticRole
    recommendation: EditorialRecommendation
    review_category: HumanReviewCategory
    review_flags: List[str] = Field(default_factory=list)
    review_note: Optional[str] = None
    why_remove: str
    why_keep: str
    editorial_conflict: str
    removal_damage: RemovalDamageCategory
    dependencies_outgoing: List[DependencyEdge] = Field(default_factory=list)
    dependencies_incoming: List[DependencyEdge] = Field(default_factory=list)
    core_spans: List[SpanInfo] = Field(default_factory=list)
    optional_spans: List[SpanInfo] = Field(default_factory=list)
    all_spans: List[SpanInfo] = Field(default_factory=list)
    preview_info: PreviewInfo


class HumanEditorialReviewQueueDoc(BaseModel):
    """Complete Human Editorial Review Queue document."""
    version: str = "1.0.0"
    job_id: str
    generated_at: str
    total_items: int
    candidate_count: int
    control_count: int
    review_set_type: str = "BLIND_REVIEW_SET"  # "BLIND_REVIEW_SET" | "EXPOSED_REVIEW_SET"
    was_blind: bool = True
    exposure_reason: Optional[str] = None
    is_valid_ground_truth: bool = True
    items: List[HumanEditorialReviewItem] = Field(default_factory=list)


class EditorialUnitsDoc(BaseModel):
    """Document containing all segmented EditorUnits for a video job."""
    version: str = "1.0.0"
    job_id: str
    generated_at: str
    total_units: int
    units: List[EditorUnit] = Field(default_factory=list)


class EditorialTrimDoc(BaseModel):
    """
    Complete Editorial Trim V1 document.
    Stored at: analysis/editorial_trim.json
    """
    version: str = "1.0.0"
    job_id: str
    generated_at: str
    total_units: int
    summary_counts: Dict[str, int] = Field(default_factory=dict)
    assessments: List[EditorialTrimAssessment] = Field(default_factory=list)
    dependency_graph: List[DependencyEdge] = Field(default_factory=list)
