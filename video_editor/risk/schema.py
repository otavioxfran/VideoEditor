from enum import Enum
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from video_editor.analyzer.base import SegmentCategory, RiskLevel, Flag

class DiscourseType(str, Enum):
    EXAMPLE = "EXAMPLE"
    HYPOTHETICAL = "HYPOTHETICAL"
    ANALOGY = "ANALOGY"
    JOKE_SATIRE = "JOKE_SATIRE"
    OPINION = "OPINION"
    FACTUAL_CLAIM = "FACTUAL_CLAIM"
    STATISTICAL_CLAIM = "STATISTICAL_CLAIM"
    ALLEGATION = "ALLEGATION"
    ATTRIBUTED_CLAIM = "ATTRIBUTED_CLAIM"
    QUOTE = "QUOTE"
    PERSONAL_ANECDOTE = "PERSONAL_ANECDOTE"
    RHETORICAL_QUESTION = "RHETORICAL_QUESTION"
    OTHER = "OTHER"

class TargetType(str, Enum):
    NONE = "NONE"
    GENERIC = "GENERIC"
    GROUP_GENERIC = "GROUP_GENERIC"
    PUBLIC_PERSON = "PUBLIC_PERSON"
    PRIVATE_PERSON = "PRIVATE_PERSON"
    COMPANY = "COMPANY"
    INSTITUTION = "INSTITUTION"
    OTHER = "OTHER"

class AssertionType(str, Enum):
    ASSERTED_AS_FACT = "ASSERTED_AS_FACT"
    ALLEGED = "ALLEGED"
    ATTRIBUTED = "ATTRIBUTED"
    OPINION = "OPINION"
    HYPOTHETICAL = "HYPOTHETICAL"
    JOKE = "JOKE"
    QUOTED = "QUOTED"

class AmbiguityStatus(str, Enum):
    CLEAR = "CLEAR"
    UNCERTAIN = "UNCERTAIN"
    NEEDS_CONTEXT = "NEEDS_CONTEXT"
    ENTITY_AMBIGUOUS = "ENTITY_AMBIGUOUS"
    CLAIM_MAPPING_AMBIGUOUS = "CLAIM_MAPPING_AMBIGUOUS"
    AMBIGUOUS_CLAIM_LINK = "AMBIGUOUS_CLAIM_LINK"

class TargetInfo(BaseModel):
    """Identifies the entity or person targeted by an utterance with coreference resolution."""
    target_type: TargetType = TargetType.NONE
    target_text: Optional[str] = None
    is_identifiable: bool = False
    is_real_world_entity: bool = False

    # Coreference / Entity Resolution fields
    current_entity: Optional[str] = None
    pronoun_antecedent: Optional[str] = None
    candidate_antecedents: List[str] = Field(default_factory=list)
    antecedent_confidence: float = 1.0

class ContextualRiskAssessment(BaseModel):
    """
    Structured outcome of contextual risk analysis for a segment.
    Disentangles discourse function, target identity, assertion stance, and grounding.
    """
    segment_id: int
    start_time: float
    end_time: float
    transcript: str
    discourse_type: DiscourseType = DiscourseType.OTHER
    target: TargetInfo = Field(default_factory=TargetInfo)
    assertion_type: AssertionType = AssertionType.OPINION
    claim_id: Optional[str] = None
    grounding_status: Optional[str] = None
    grounding_notes: Optional[str] = None

    # Ambiguity and Confidence Tracking
    ambiguity_status: Optional[AmbiguityStatus] = None
    classification_confidence: float = 1.0
    entity_confidence: float = 1.0
    claim_mapping_confidence: float = 1.0
    grounding_confidence: float = 1.0

    # Distinct review channels
    legal_review_required: bool = False
    legal_risk_level: RiskLevel = RiskLevel.LOW
    fact_check_required: bool = False
    fact_check_risk_level: RiskLevel = RiskLevel.LOW
    privacy_review_required: bool = False
    privacy_risk_level: RiskLevel = RiskLevel.LOW
    copyright_review_required: bool = False
    copyright_risk_level: RiskLevel = RiskLevel.LOW
    monetization_review_required: bool = False
    monetization_risk_level: RiskLevel = RiskLevel.LOW

    # Editorial rationale and action
    editorial_reason: str = ""
    suggested_action: str = ""
    optional_safer_wording: Optional[str] = None
    flags: List[Flag] = Field(default_factory=list)
