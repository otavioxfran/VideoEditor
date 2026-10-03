from enum import Enum
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
from video_editor.brain.schema import ProvenanceMeta

class SpeechAct(str, Enum):
    LITERAL_FACT = "LITERAL_FACT"
    OPINION = "OPINION"
    METAPHOR = "METAPHOR"
    SATIRE = "SATIRE"
    HYPERBOLE = "HYPERBOLE"
    RHETORICAL_QUESTION = "RHETORICAL_QUESTION"

class FactualSafetyStatus(str, Enum):
    SAFE = "SAFE"
    SAFE_WITH_CAUTION = "SAFE_WITH_CAUTION"
    REWRITE_REQUIRED = "REWRITE_REQUIRED"
    BLOCKED = "BLOCKED"

class KnowledgeBarrier(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

class PairwiseWinner(str, Enum):
    A_BETTER = "A_BETTER"
    B_BETTER = "B_BETTER"
    TIE = "TIE"

class PairwiseComparisonResult(BaseModel):
    """Result of a pairwise creative comparison between two candidate titles."""
    title_a: str
    title_b: str
    winner: PairwiseWinner
    reason: str
    score_a: float = 0.0
    score_b: float = 0.0
    dimension_scores_a: Dict[str, float] = Field(default_factory=dict)
    dimension_scores_b: Dict[str, float] = Field(default_factory=dict)
    net_advantage: float = 0.0

class FactualImplication(BaseModel):
    """
    Structured breakdown of factual claims, presuppositions,
    and speech acts embedded in a title candidate.
    Separates SPEECH_ACT (how it is said) from FACTUAL_IMPLICATION (what a reasonable reader infers).
    """
    literal_claims: List[str] = Field(default_factory=list)
    implied_claims: List[str] = Field(default_factory=list)
    presuppositions: List[str] = Field(default_factory=list)
    reasonable_reader_inference: str = ""
    named_entities: List[str] = Field(default_factory=list)
    named_entity_implications: Dict[str, str] = Field(default_factory=dict)
    legal_characterizations: List[str] = Field(default_factory=list)
    reputational_implication: Optional[str] = None
    factual_assertiveness: float = 0.0  # 0.0 (inquérito/metáfora pura) a 1.0 (acusação taxativa)
    speech_act: SpeechAct = SpeechAct.OPINION
    problematic_premise: Optional[str] = None
    related_claim_ids: List[str] = Field(default_factory=list)

    # Aliases for backward compatibility
    @property
    def factual_claims_explicit(self) -> List[str]:
        return self.literal_claims

    @property
    def factual_claims_implied(self) -> List[str]:
        return self.implied_claims

class TitleCandidate(BaseModel):
    """A proposed YouTube video title candidate."""
    title: str
    raw_title: Optional[str] = None
    concept: str = ""
    angle: str = "OBSERVAÇÃO"  # "CONTRADIÇÃO", "OBSERVAÇÃO_DEADPAN", "PERGUNTA_PROVOCADORA", "FATO_CRU", "CURIOSIDADE_LEGÍTIMA", "METÁFORA_ABSURDA"
    cliche_score: float = 0.0  # 0.0 (totalmente livre de clichês) a 1.0 (clichê puro)
    persona_fit_score: float = 1.0  # 0.0 a 1.0
    contradiction_score: float = 0.5  # 0.0 a 1.0
    curiosity_score: float = 0.5  # 0.0 a 1.0
    oral_naturalness_score: float = 0.8  # 0.0 a 1.0
    word_count: int = 0
    factual_assertiveness: float = 0.0  # 0.0 (pergunta/curiosidade) a 1.0 (afirmação factual taxativa)
    speech_act: SpeechAct = SpeechAct.OPINION

    # Safety Gate Fields
    safety_status: FactualSafetyStatus = FactualSafetyStatus.SAFE
    problematic_premise: Optional[str] = None
    safe_rewrite: Optional[str] = None
    implication: Optional[FactualImplication] = None

    # Creative Ranking & Penalty Fields
    genericness_score: float = 0.0  # 0.0 (único) a 1.0 (template universal substituível)
    knowledge_barrier: KnowledgeBarrier = KnowledgeBarrier.LOW
    specificity_score: float = 0.5  # 0.0 a 1.0 (dados reais, números, mecanismos concretos)
    originality_score: float = 0.5  # 0.0 a 1.0 (frescor conceitual vs clichê de youtube)
    memorability_score: float = 0.5  # 0.0 a 1.0 (aderência cognitiva / retenção)
    thesis_alignment_score: float = 0.5  # 0.0 a 1.0 (conexão com a tese central do vídeo)
    pairwise_wins: int = 0
    pairwise_losses: int = 0
    pairwise_ties: int = 0
    tournament_points: int = 0
    relative_rank_score: float = 0.0  # Estritamente normalizado entre 0.0 e 1.0
    rank_position: Optional[int] = None
    selection_rationale: Optional[str] = None

    # Backward compatibility fields
    grounding_status: str = "SAFE"  # "SAFE", "REJECTED_BY_FACTUAL_GATE", "UNVERIFIED_ASSERTION"
    grounding_reason: Optional[str] = None
    evidence_timestamp: Optional[float] = None

class TitleGenerationBatch(BaseModel):
    """Raw generation batch produced by the LLM."""
    display_title: str
    candidates: List[TitleCandidate] = Field(default_factory=list)

class TitleEngineResult(BaseModel):
    """Final output produced by TitleEngineV2."""
    provenance: ProvenanceMeta
    display_title: str
    selected_titles: List[TitleCandidate] = Field(default_factory=list)
    top_10_pre_ranked: List[TitleCandidate] = Field(default_factory=list)
    pairwise_comparisons: List[PairwiseComparisonResult] = Field(default_factory=list)
    all_generated_count: int = 0
    rewritten_count: int = 0
    blocked_count: int = 0
