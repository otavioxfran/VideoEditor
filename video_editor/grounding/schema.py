from enum import Enum
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field


class ClaimType(str, Enum):
    STATISTICAL = "STATISTICAL"
    FINANCIAL = "FINANCIAL"
    HISTORICAL = "HISTORICAL"
    LEGAL = "LEGAL"
    SCIENTIFIC = "SCIENTIFIC"
    ATTRIBUTED_CLAIM = "ATTRIBUTED_CLAIM"
    ALLEGATION = "ALLEGATION"
    CHARACTERIZATION = "CHARACTERIZATION"
    OPINION = "OPINION"
    INTERPRETATION = "INTERPRETATION"
    HYPOTHETICAL = "HYPOTHETICAL"
    JOKE = "JOKE"
    # Compatibility aliases
    SPEAKER_CLAIM = "SPEAKER_CLAIM"
    VERIFIED_FACT = "VERIFIED_FACT"


class VerificationStatus(str, Enum):
    UNVERIFIED = "UNVERIFIED"
    SOURCE_FOUND = "SOURCE_FOUND"
    SUPPORTED = "SUPPORTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    DISPUTED = "DISPUTED"
    NOT_ENOUGH_EVIDENCE = "NOT_ENOUGH_EVIDENCE"
    NOT_REQUIRED = "NOT_REQUIRED"
    # Compatibility aliases
    VERIFIED = "SUPPORTED"
    NOT_CHECKABLE = "NOT_ENOUGH_EVIDENCE"


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ClaimItem(BaseModel):
    id: str
    text: str
    normalized_claim: str
    start_time: float
    end_time: float
    segment_ids: List[int] = Field(default_factory=list)
    entities: List[str] = Field(default_factory=list)
    claim_type: ClaimType = ClaimType.SPEAKER_CLAIM
    source_required: bool = True
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    supporting_source_ids: List[str] = Field(default_factory=list)
    contradicting_source_ids: List[str] = Field(default_factory=list)
    confidence: float = 1.0
    speaker: str = "Narrador"
    risk_level: RiskLevel = RiskLevel.MEDIUM
    grounding_notes: Optional[str] = None


class ClaimLedgerDoc(BaseModel):
    version: str = "1.0.0"
    job_id: str = ""
    claims: List[ClaimItem] = Field(default_factory=list)
    generated_at: str = ""


class SourceType(str, Enum):
    OFFICIAL_DOCUMENT = "OFFICIAL_DOCUMENT"
    PRIMARY_DATA = "PRIMARY_DATA"
    ACADEMIC = "ACADEMIC"
    REPUTABLE_JOURNALISM = "REPUTABLE_JOURNALISM"
    SECONDARY_SOURCE = "SECONDARY_SOURCE"
    COMMENTARY = "COMMENTARY"
    # Compatibility aliases
    OFFICIAL_REGULATORY = "OFFICIAL_REGULATORY"
    TRUSTED_JOURNALISM = "TRUSTED_JOURNALISM"
    OPINION_COMMENTARY = "OPINION_COMMENTARY"


class SourceChunk(BaseModel):
    chunk_id: str
    source_id: str
    text: str
    section: Optional[str] = None


class ResearchSource(BaseModel):
    source_id: str
    title: str
    publisher: str
    date: Optional[str] = None
    url_or_path: str
    source_type: SourceType = SourceType.REPUTABLE_JOURNALISM
    authority_level: int = Field(default=3, ge=1, le=6)
    content_hash: str = ""
    ingested_at: str = ""
    chunks: List[SourceChunk] = Field(default_factory=list)


class GroundingVerdict(str, Enum):
    SUPPORTED = "SUPPORTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    NOT_ENOUGH_EVIDENCE = "NOT_ENOUGH_EVIDENCE"


class GroundingEvaluation(BaseModel):
    claim_id: str
    verdict: GroundingVerdict
    relationship: Optional[GroundingVerdict] = None
    confidence: float = 1.0
    reason: str
    source_id: Optional[str] = None
    excerpt_reference: Optional[str] = None
    source_excerpt_reference: Optional[str] = None

    def model_post_init(self, __context: Any) -> None:
        if self.relationship is None:
            self.relationship = self.verdict
        if self.excerpt_reference is None and self.source_excerpt_reference:
            self.excerpt_reference = self.source_excerpt_reference
        elif self.source_excerpt_reference is None and self.excerpt_reference:
            self.source_excerpt_reference = self.excerpt_reference
