from enum import Enum
from pathlib import Path
import hashlib
from typing import List, Dict, Any, Optional, Tuple
from pydantic import BaseModel, Field, field_validator


class ClaimType(str, Enum):
    # Primary taxonomy for FASE 1B
    FACTUAL = "FACTUAL"
    STATISTICAL = "STATISTICAL"
    ATTRIBUTED = "ATTRIBUTED"
    ALLEGATION = "ALLEGATION"
    LEGAL_STATUS = "LEGAL_STATUS"
    HISTORICAL = "HISTORICAL"
    CAUSAL = "CAUSAL"
    COMPARATIVE = "COMPARATIVE"
    NOT_CHECKABLE = "NOT_CHECKABLE"
    OTHER = "OTHER"

    # Compatibility aliases
    SPEAKER_CLAIM = "FACTUAL"
    VERIFIED_FACT = "FACTUAL"
    FINANCIAL = "STATISTICAL"
    LEGAL = "LEGAL_STATUS"
    SCIENTIFIC = "FACTUAL"
    ATTRIBUTED_CLAIM = "ATTRIBUTED"
    CHARACTERIZATION = "OTHER"
    OPINION = "NOT_CHECKABLE"
    INTERPRETATION = "CAUSAL"
    HYPOTHETICAL = "NOT_CHECKABLE"
    JOKE = "NOT_CHECKABLE"


class VerificationStatus(str, Enum):
    UNVERIFIED = "UNVERIFIED"
    SOURCE_FOUND = "SOURCE_FOUND"
    SUPPORTED = "SUPPORTED"
    PARTIAL = "PARTIAL"
    PARTIALLY_SUPPORTED = "PARTIAL"
    CONTRADICTED = "CONTRADICTED"
    DISPUTED = "DISPUTED"
    NOT_ENOUGH_EVIDENCE = "NOT_ENOUGH_EVIDENCE"
    NOT_REQUIRED = "NOT_REQUIRED"
    NOT_CHECKABLE = "NOT_CHECKABLE"
    # Containment / provenance statuses
    UNVERIFIED_PROVENANCE = "UNVERIFIED_PROVENANCE"
    SOURCE_DECLARED_ONLY = "SOURCE_DECLARED_ONLY"
    INVALID_EXTRACTION = "INVALID_EXTRACTION"
    SEMANTIC_REVIEW_REQUIRED = "SEMANTIC_REVIEW_REQUIRED"
    # Compatibility aliases
    VERIFIED = "SUPPORTED"


class ClaimPolarity(str, Enum):
    AFFIRMATIVE = "AFFIRMATIVE"
    NEGATED = "NEGATED"


class ClaimSemanticProvenance(str, Enum):
    LLM_VALIDATED = "LLM_VALIDATED"
    DETERMINISTIC_EXTRACTIVE = "DETERMINISTIC_EXTRACTIVE"
    SEMANTIC_UNRESOLVED = "SEMANTIC_UNRESOLVED"


class EntailmentRelation(str, Enum):
    ENTAILS = "ENTAILS"
    PARTIALLY_ENTAILS = "PARTIALLY_ENTAILS"
    CONTRADICTS = "CONTRADICTS"
    IRRELEVANT = "IRRELEVANT"
    AMBIGUOUS = "AMBIGUOUS"


class EvidenceRelation(BaseModel):
    relation: EntailmentRelation = EntailmentRelation.AMBIGUOUS
    subject_match: bool = False
    predicate_match: bool = False
    polarity_match: bool = True
    quantity_match: Optional[bool] = None
    temporal_scope_match: Optional[bool] = None
    population_scope_match: Optional[bool] = None
    geographic_scope_match: Optional[bool] = None
    attribution_match: Optional[bool] = None
    confidence: float = 1.0
    claim_scope: str = ""
    evidence_scope: str = ""
    reasoning_summary: str = ""
    evidence_chunk_ids: List[str] = Field(default_factory=list)
    source_id: Optional[str] = None
    adjudication_mode: str = "DETERMINISTIC_HEURISTIC"  # "LLM", "DETERMINISTIC_HEURISTIC", "RULE_BASED"
    provider: Optional[str] = None
    model: Optional[str] = None
    prompt: Optional[str] = None


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class SupportSpan(BaseModel):
    segment_id: int
    exact_text: str
    start_time: float
    end_time: float


class ClaimItem(BaseModel):
    id: str
    claim_id: Optional[str] = None
    text: str = ""
    claim_text_original: str = ""
    normalized_claim: str
    claim_type: ClaimType = ClaimType.FACTUAL
    polarity: ClaimPolarity = ClaimPolarity.AFFIRMATIVE
    segment_ids: List[int] = Field(default_factory=list)
    editor_unit_ids: List[str] = Field(default_factory=list)
    start_time: float = 0.0
    end_time: float = 0.0
    support_spans: List[SupportSpan] = Field(default_factory=list)
    support_span_text: str = ""
    support_span_ids: List[int] = Field(default_factory=list)
    support_coverage_confidence: float = 1.0
    entities: List[str] = Field(default_factory=list)
    quantities: List[str] = Field(default_factory=list)
    dates: List[str] = Field(default_factory=list)
    attribution: Optional[str] = None
    source_required: bool = True
    importance: str = "MEDIUM"  # "HIGH", "MEDIUM", "LOW"
    merged_from_claim_ids: List[str] = Field(default_factory=list)
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIED
    supporting_source_ids: List[str] = Field(default_factory=list)
    contradicting_source_ids: List[str] = Field(default_factory=list)
    confidence: float = 1.0
    semantic_provenance: ClaimSemanticProvenance = ClaimSemanticProvenance.DETERMINISTIC_EXTRACTIVE
    semantic_confidence: float = 1.0
    speaker: str = "Narrador"
    risk_level: RiskLevel = RiskLevel.MEDIUM
    grounding_notes: Optional[str] = None

    @field_validator("claim_type", mode="before")
    @classmethod
    def _validate_claim_type(cls, v: Any) -> Any:
        if isinstance(v, str):
            mapping = {
                "FINANCIAL": ClaimType.STATISTICAL,
                "LEGAL": ClaimType.LEGAL_STATUS,
                "SPEAKER_CLAIM": ClaimType.FACTUAL,
                "VERIFIED_FACT": ClaimType.FACTUAL,
                "SCIENTIFIC": ClaimType.FACTUAL,
                "ATTRIBUTED_CLAIM": ClaimType.ATTRIBUTED,
                "CHARACTERIZATION": ClaimType.OTHER,
                "OPINION": ClaimType.NOT_CHECKABLE,
                "INTERPRETATION": ClaimType.CAUSAL,
                "HYPOTHETICAL": ClaimType.NOT_CHECKABLE,
                "JOKE": ClaimType.NOT_CHECKABLE,
            }
            if v in mapping:
                return mapping[v]
        return v

    @field_validator("verification_status", mode="before")
    @classmethod
    def _validate_verification_status(cls, v: Any) -> Any:
        if isinstance(v, str):
            mapping = {
                "VERIFIED": VerificationStatus.SUPPORTED,
                "PARTIALLY_SUPPORTED": VerificationStatus.PARTIAL,
            }
            if v in mapping:
                return mapping[v]
        return v

    def model_post_init(self, __context: Any) -> None:
        if not self.claim_id:
            self.claim_id = self.id
        if not self.claim_text_original and self.text:
            self.claim_text_original = self.text
        elif not self.text and self.claim_text_original:
            self.text = self.claim_text_original

        if not self.support_spans and self.text and self.segment_ids:
            # Build initial support span from primary segment
            self.support_spans = [
                SupportSpan(
                    segment_id=self.segment_ids[0],
                    exact_text=self.text,
                    start_time=self.start_time,
                    end_time=self.end_time
                )
            ]

        if not self.support_span_text and self.support_spans:
            self.support_span_text = " ".join(s.exact_text for s in self.support_spans)
        if not self.support_span_ids and self.support_spans:
            self.support_span_ids = [s.segment_id for s in self.support_spans]


class ClaimLedgerDoc(BaseModel):
    version: str = "2.0.0"
    job_id: str = ""
    claims: List[ClaimItem] = Field(default_factory=list)
    total_claims: int = 0
    candidate_coverage_proxy: Optional[Dict[str, Any]] = None
    generated_at: str = ""

    def model_post_init(self, __context: Any) -> None:
        if not self.total_claims:
            self.total_claims = len(self.claims)


class SourceState(str, Enum):
    SOURCE_DECLARED = "SOURCE_DECLARED"
    SOURCE_FETCHED = "SOURCE_FETCHED"
    SOURCE_SNAPSHOTTED = "SOURCE_SNAPSHOTTED"
    SOURCE_PARSE_FAILED = "SOURCE_PARSE_FAILED"


class SourceKind(str, Enum):
    OFFICIAL = "OFFICIAL"
    PRIMARY_DOCUMENT = "PRIMARY_DOCUMENT"
    REGULATOR = "REGULATOR"
    COURT = "COURT"
    COMPANY = "COMPANY"
    PRESS = "PRESS"
    ACADEMIC = "ACADEMIC"
    SECONDARY = "SECONDARY"
    OTHER = "OTHER"

    # Compatibility aliases
    OFFICIAL_DOCUMENT = "OFFICIAL"
    PRIMARY_DATA = "PRIMARY_DOCUMENT"
    OFFICIAL_REGULATORY = "REGULATOR"
    REPUTABLE_JOURNALISM = "PRESS"
    TRUSTED_JOURNALISM = "PRESS"
    SECONDARY_SOURCE = "SECONDARY"
    COMMENTARY = "OTHER"
    OPINION_COMMENTARY = "OTHER"


SourceType = SourceKind  # Backward compatibility alias


class EvidenceChunk(BaseModel):
    chunk_id: str
    source_id: str
    snapshot_sha256: str = ""
    text: str
    start_offset: int = 0
    end_offset: int = 0
    page_number: Optional[int] = None
    section_heading: Optional[str] = None
    parser_name: Optional[str] = None
    parser_version: Optional[str] = None
    parsed_text_sha256: Optional[str] = None


# Backward compatibility alias
SourceChunk = EvidenceChunk


class SearchResultItem(BaseModel):
    rank: int = 1
    title: str
    url: str
    snippet: str = ""


class SearchResultBatch(BaseModel):
    search_id: str
    query: str
    provider: str
    searched_at: str
    status: str = "SUCCESS"  # SUCCESS or SEARCH_UNAVAILABLE
    error_message: Optional[str] = None
    results: List[SearchResultItem] = Field(default_factory=list)


class ResearchSource(BaseModel):
    source_id: str
    title: str = ""
    publisher: str = ""
    date: Optional[str] = None
    url_or_path: str = ""
    requested_url: Optional[str] = None
    final_url: Optional[str] = None
    http_status: Optional[int] = None
    fetched_at: Optional[str] = None
    content_type: Optional[str] = None
    raw_size: int = 0
    sha256: str = ""
    raw_sha256: str = ""
    raw_snapshot_sha256: Optional[str] = None
    parsed_text_sha256: Optional[str] = None
    parser_name: Optional[str] = None
    parser_version: Optional[str] = None
    snapshot_path: Optional[str] = None
    retrieval_provider: str = "direct_http"
    state: SourceState = SourceState.SOURCE_DECLARED
    source_kind: SourceKind = SourceKind.PRESS
    source_type: Optional[SourceKind] = None
    authority_level: int = Field(default=4, ge=1, le=6)
    content_hash: str = ""
    ingested_at: str = ""
    search_id: Optional[str] = None
    search_query: Optional[str] = None
    selected_result_rank: Optional[int] = None
    chunks: List[EvidenceChunk] = Field(default_factory=list)
    provenance_mode: str = "UNKNOWN_PROVENANCE"
    is_fixture: bool = False

    def model_post_init(self, __context: Any) -> None:
        if self.source_type is None:
            self.source_type = self.source_kind
        elif self.source_kind == SourceKind.PRESS and self.source_type != SourceKind.PRESS:
            self.source_kind = self.source_type
        if not self.content_hash and self.sha256:
            self.content_hash = self.sha256
        elif not self.sha256 and self.content_hash:
            self.sha256 = self.content_hash

        if not self.raw_sha256 and self.sha256:
            self.raw_sha256 = self.sha256
        elif not self.sha256 and self.raw_sha256:
            self.sha256 = self.raw_sha256

        if not self.raw_snapshot_sha256 and self.raw_sha256:
            self.raw_snapshot_sha256 = self.raw_sha256

        if self.retrieval_provider in ("manual", "fixture") or self.is_fixture:
            self.provenance_mode = "MANUAL_FIXTURE"
            self.is_fixture = True
        elif self.retrieval_provider == "synthetic":
            self.provenance_mode = "SYNTHETIC"
        elif self.state == SourceState.SOURCE_DECLARED or not self.snapshot_path or not self.fetched_at:
            if self.provenance_mode not in ("MANUAL_FIXTURE", "SYNTHETIC"):
                self.provenance_mode = "SOURCE_DECLARED_ONLY"

    @property
    def url(self) -> str:
        return self.url_or_path or self.requested_url or self.final_url or ""

    @property
    def snapshot_sha256(self) -> str:
        return self.raw_sha256 or self.sha256 or self.content_hash or ""

    def is_real_external_source(self, base_dir: Optional[Path] = None) -> Tuple[bool, str]:
        """
        Validates whether this ResearchSource satisfies all structural constraints
        for REAL external document provenance.
        """
        if self.is_fixture:
            return False, "Explicitly marked as fixture or manual text"
        if self.retrieval_provider in ("manual", "fixture", "synthetic", "local_file"):
            return False, f"Non-external retrieval_provider '{self.retrieval_provider}'"
        if not self.fetched_at:
            return False, "Missing fetched_at timestamp"
        if self.http_status is None or not (200 <= self.http_status < 300):
            return False, f"Invalid or non-successful HTTP status: {self.http_status}"

        target_url = self.requested_url or self.final_url or self.url_or_path
        if not target_url or not target_url.lower().startswith(("http://", "https://")):
            return False, f"URL is not a valid external HTTP(S) URL: '{target_url}'"

        target_hash = self.raw_sha256 or self.sha256
        if not target_hash:
            return False, "Missing raw_sha256 hash"

        if not self.snapshot_path:
            return False, "Missing snapshot_path"

        p = Path(self.snapshot_path)
        if not p.is_absolute() and not p.exists() and base_dir:
            p = base_dir / p

        if not p.exists() or not p.is_file():
            return False, f"Snapshot file not found on disk: {p}"

        try:
            actual_bytes = p.read_bytes()
            actual_hash = hashlib.sha256(actual_bytes).hexdigest()
            if actual_hash != target_hash:
                return False, f"Snapshot hash mismatch on disk: computed {actual_hash} != declared {target_hash}"
        except Exception as e:
            return False, f"Failed to read snapshot file: {e}"

        return True, "REAL external source verified"

    def validate_provenance_mode(self, base_dir: Optional[Path] = None) -> str:
        """Determines and returns the canonical provenance mode string."""
        is_real, _ = self.is_real_external_source(base_dir=base_dir)
        if is_real:
            return "REAL"
        if self.is_fixture or self.retrieval_provider in ("manual", "fixture"):
            return "MANUAL_FIXTURE"
        if self.retrieval_provider == "synthetic":
            return "SYNTHETIC"
        if self.state == SourceState.SOURCE_DECLARED or not self.snapshot_path or not self.fetched_at:
            return "SOURCE_DECLARED_ONLY"
        return "UNKNOWN_PROVENANCE"


class ResearchSourcesDoc(BaseModel):
    version: str = "2.0.0"
    job_id: str = ""
    sources: List[ResearchSource] = Field(default_factory=list)
    generated_at: str = ""


class GroundingVerdict(str, Enum):
    SUPPORTED = "SUPPORTED"
    PARTIAL = "PARTIAL"
    PARTIALLY_SUPPORTED = "PARTIAL"
    CONTRADICTED = "CONTRADICTED"
    DISPUTED = "DISPUTED"
    NOT_ENOUGH_EVIDENCE = "NOT_ENOUGH_EVIDENCE"
    NOT_CHECKABLE = "NOT_CHECKABLE"
    UNVERIFIED_PROVENANCE = "UNVERIFIED_PROVENANCE"
    SOURCE_DECLARED_ONLY = "SOURCE_DECLARED_ONLY"
    SEMANTIC_REVIEW_REQUIRED = "SEMANTIC_REVIEW_REQUIRED"


class GroundingEvaluation(BaseModel):
    claim_id: str
    verdict: GroundingVerdict
    relationship: Optional[GroundingVerdict] = None
    confidence: float = 1.0
    semantic_confidence: float = 1.0
    retrieval_confidence: float = 1.0
    provenance_confidence: float = 1.0
    is_calibrated: bool = False
    adjudication: Optional[EvidenceRelation] = None
    reason: str = ""
    reasoning_summary: Optional[str] = None
    source_id: Optional[str] = None
    source_kind: Optional[SourceKind] = None
    evidence_chunk_ids: List[str] = Field(default_factory=list)
    excerpt_reference: Optional[str] = None
    source_excerpt_reference: Optional[str] = None
    provenance_valid: bool = False

    def model_post_init(self, __context: Any) -> None:
        if self.relationship is None:
            self.relationship = self.verdict
        if not self.reasoning_summary and self.reason:
            self.reasoning_summary = self.reason
        elif not self.reason and self.reasoning_summary:
            self.reason = self.reasoning_summary
        if self.excerpt_reference is None and self.source_excerpt_reference:
            self.excerpt_reference = self.source_excerpt_reference
        elif self.source_excerpt_reference is None and self.excerpt_reference:
            self.source_excerpt_reference = self.excerpt_reference


class GroundingResultsDoc(BaseModel):
    version: str = "2.0.0"
    job_id: str = ""
    results: List[GroundingEvaluation] = Field(default_factory=list)
    summary: Dict[str, int] = Field(default_factory=dict)
    generated_at: str = ""
