import re
import json
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from pydantic import BaseModel, Field

from video_editor.grounding.schema import (
    ClaimItem, ClaimType, ClaimPolarity, GroundingVerdict, GroundingEvaluation,
    GroundingResultsDoc, EntailmentRelation
)
from video_editor.risk.schema import AmbiguityStatus, TargetInfo
from video_editor.artifacts.schema import ArtifactStatus

logger = logging.getLogger(__name__)


class RiskFactualContext(BaseModel):
    """
    Structured factual context presented to RiskEngineV2.
    Decouples raw external evidence interpretation from risk assessment.
    """
    claim_id: str
    claim_text: str
    normalized_claim: str
    claim_type: ClaimType = ClaimType.FACTUAL
    claim_polarity: ClaimPolarity = ClaimPolarity.AFFIRMATIVE
    semantic_provenance: str = "DETERMINISTIC_EXTRACTIVE"

    grounding_verdict: Optional[GroundingVerdict] = None
    evidence_relation: Optional[str] = None
    adjudication_mode: Optional[str] = None
    source_kinds: List[str] = Field(default_factory=list)
    provenance_valid: bool = True
    is_calibrated: bool = False

    support_segment_ids: List[int] = Field(default_factory=list)
    support_span: str = ""
    factual_context_mode: str = "DETERMINISTIC_CONSERVATIVE"  # LLM_SEMANTIC, DETERMINISTIC_CONSERVATIVE, UNAVAILABLE
    is_stale: bool = False

    grounding_artifact_id: str = "grounding_results"
    evidence_chunk_ids: List[str] = Field(default_factory=list)
    reasoning_summary: Optional[str] = None
    confidence: float = 1.0


class RiskFactualContextAdapter:
    """
    Adapter between Factual Backbone (ClaimLedger, ResearchIndex, GroundingJudge)
    and RiskEngineV2.

    Enforces:
    1. Structured factual context consumption (Risk consumes outcome, does NOT re-adjudicate).
    2. Exact claim linking hierarchy:
       exact support segment -> support span overlap -> EditorUnit/context -> semantic proposition match -> ambiguity.
       (Never link solely on entity, number, or keyword overlap).
    3. Multi-match resolution produces AMBIGUOUS_CLAIM_LINK.
    4. Negative safety gates:
       - NOT_ENOUGH_EVIDENCE never promoted to CONTRADICTED.
       - SEMANTIC_REVIEW_REQUIRED never promoted to factual certainty.
       - Attributed allegation never promoted to direct fact.
       - Conditional evidence never promoted to contradiction.
       - Stale grounding artifact flags is_stale=True.
       - Invalid/Unknown provenance flags provenance_valid=False.
    """

    def __init__(
        self,
        claims: Optional[List[ClaimItem]] = None,
        grounding_evaluations: Optional[List[GroundingEvaluation]] = None,
        job_dir: Optional[Path] = None,
        is_stale: bool = False,
        factual_context_mode: str = "DETERMINISTIC_CONSERVATIVE"
    ):
        self.job_dir = Path(job_dir).resolve() if job_dir else None
        self.claims: List[ClaimItem] = claims or []
        self.grounding_evaluations: Dict[str, GroundingEvaluation] = {
            ev.claim_id: ev for ev in (grounding_evaluations or [])
        }
        self.is_stale = is_stale
        self.factual_context_mode = factual_context_mode
        self.contexts_by_claim_id: Dict[str, RiskFactualContext] = {}

        self._build_contexts()

    def _build_contexts(self) -> None:
        """Constructs RiskFactualContext for each claim, applying negative safety gates."""
        for claim in self.claims:
            ev = self.grounding_evaluations.get(claim.id)

            if ev:
                verdict = ev.verdict
                evidence_rel = ev.adjudication.relation.value if ev.adjudication else None
                adj_mode = ev.adjudication.adjudication_mode if ev.adjudication else "DETERMINISTIC_HEURISTIC"
                src_kinds = [ev.source_kind.value] if ev.source_kind else []
                prov_valid = ev.provenance_valid
                is_cal = ev.is_calibrated
                ev_chunk_ids = ev.evidence_chunk_ids or []
                reasoning = ev.reasoning_summary or ev.reason
                conf = ev.confidence
            else:
                # Fallback if claim was not evaluated in grounding_results.json
                verdict = GroundingVerdict.NOT_ENOUGH_EVIDENCE
                evidence_rel = EntailmentRelation.IRRELEVANT.value
                adj_mode = "UNAVAILABLE"
                src_kinds = []
                prov_valid = False
                is_cal = False
                ev_chunk_ids = []
                reasoning = "Alegação sem resultado de verificação factual indexado."
                conf = 0.5

            # Negative Safety Gate A: NOT_ENOUGH_EVIDENCE must NEVER be treated as CONTRADICTED
            if verdict == GroundingVerdict.NOT_ENOUGH_EVIDENCE:
                pass  # remains NOT_ENOUGH_EVIDENCE

            # Negative Safety Gate B: SEMANTIC_REVIEW_REQUIRED must NEVER be treated as factual certainty
            if verdict == GroundingVerdict.SEMANTIC_REVIEW_REQUIRED:
                is_cal = False

            # Negative Safety Gate F: UNKNOWN_PROVENANCE / invalid provenance cannot yield factual certainty
            if not prov_valid and verdict == GroundingVerdict.SUPPORTED:
                verdict = GroundingVerdict.UNVERIFIED_PROVENANCE

            # Negative Safety Gate E: Stale grounding artifact flags is_stale
            effective_stale = self.is_stale

            # Determine mode
            if adj_mode == "LLM":
                mode = "LLM_SEMANTIC"
            elif adj_mode == "DETERMINISTIC_HEURISTIC":
                mode = "DETERMINISTIC_CONSERVATIVE"
            else:
                mode = self.factual_context_mode

            support_span_text = claim.support_span_text or (claim.support_spans[0].exact_text if claim.support_spans else claim.text)
            support_seg_ids = claim.support_span_ids or claim.segment_ids

            ctx = RiskFactualContext(
                claim_id=claim.id,
                claim_text=claim.text,
                normalized_claim=claim.normalized_claim,
                claim_type=claim.claim_type,
                claim_polarity=claim.polarity,
                semantic_provenance=claim.semantic_provenance.value if hasattr(claim.semantic_provenance, "value") else str(claim.semantic_provenance),
                grounding_verdict=verdict,
                evidence_relation=evidence_rel,
                adjudication_mode=adj_mode,
                source_kinds=src_kinds,
                provenance_valid=prov_valid,
                is_calibrated=is_cal,
                support_segment_ids=support_seg_ids,
                support_span=support_span_text,
                factual_context_mode=mode,
                is_stale=effective_stale,
                grounding_artifact_id="grounding_results",
                evidence_chunk_ids=ev_chunk_ids,
                reasoning_summary=reasoning,
                confidence=conf
            )
            self.contexts_by_claim_id[claim.id] = ctx

    @classmethod
    def from_job(cls, job_dir: Path) -> "RiskFactualContextAdapter":
        """
        Factory to load claims, grounding_results, and verify staleness via ArtifactRegistry.
        """
        job_dir = Path(job_dir).resolve()
        analysis_dir = job_dir / "analysis"

        # 1. Load Claims
        claims: List[ClaimItem] = []
        claims_file = analysis_dir / "claims.json"
        if claims_file.exists():
            try:
                with open(claims_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                raw_claims = data.get("claims", []) if isinstance(data, dict) else data
                claims = [ClaimItem.model_validate(c) for c in raw_claims]
            except Exception as e:
                logger.warning(f"Failed to load claims.json from {job_dir}: {e}")

        # 2. Load Grounding Results
        evaluations: List[GroundingEvaluation] = []
        grounding_file = analysis_dir / "grounding_results.json"
        if grounding_file.exists():
            try:
                with open(grounding_file, "r", encoding="utf-8") as f:
                    g_data = json.load(f)
                raw_evals = g_data.get("results", []) if isinstance(g_data, dict) else g_data
                evaluations = [GroundingEvaluation.model_validate(ev) for ev in raw_evals]
            except Exception as e:
                logger.warning(f"Failed to load grounding_results.json from {job_dir}: {e}")

        # 3. Check Staleness via ArtifactRegistry
        is_stale = False
        reg_file = job_dir / "artifact_registry.json"
        if reg_file.exists():
            try:
                from video_editor.artifacts.registry import ArtifactRegistry
                reg = ArtifactRegistry(job_dir)
                status = reg.evaluate_status("grounding_results")
                if status in (ArtifactStatus.STALE, ArtifactStatus.UNKNOWN_PROVENANCE):
                    is_stale = True
            except Exception as e:
                logger.warning(f"ArtifactRegistry check failed: {e}")

        return cls(
            claims=claims,
            grounding_evaluations=evaluations,
            job_dir=job_dir,
            is_stale=is_stale
        )

    def _normalize(self, text: str) -> str:
        return re.sub(r"\s+", " ", (text or "").lower()).strip()

    def _has_entity_conflict(self, target: Optional[TargetInfo], claim: ClaimItem) -> bool:
        """Checks if resolved target conflicts with claim entities."""
        if not target or not claim or not claim.entities:
            return False

        resolved_entity = target.pronoun_antecedent or target.target_text
        if not resolved_entity or not target.is_real_world_entity:
            return False

        res_lower = resolved_entity.lower()
        claim_entities_lower = [e.lower() for e in claim.entities]

        if any(res_lower in ce or ce in res_lower for ce in claim_entities_lower):
            return False

        known_distinct = [
            ({"rpps", "fundo previdenciário", "fundo previdenciario", "fundo de pensão", "previdência", "previdenciario"}, {"fgc", "fundo garantidor"}),
            ({"daniel vorcaro", "vorcaro", "vor caro"}, {"fgc", "governo", "banco central"}),
            ({"banco master"}, {"polícia federal", "fgc", "governo"})
        ]

        for set_a, set_b in known_distinct:
            a_matches_target = any(a in res_lower for a in set_a)
            b_matches_claim = any(any(b in ce for b in set_b) for ce in claim_entities_lower)
            if a_matches_target and b_matches_claim:
                return True

            b_matches_target = any(b in res_lower for b in set_b)
            a_matches_claim = any(any(a in ce for a in set_a) for ce in claim_entities_lower)
            if b_matches_target and a_matches_claim:
                return True

        return False

    def link_segment(
        self,
        segment: Dict[str, Any],
        context_window: Optional[Dict[str, Any]] = None,
        target: Optional[TargetInfo] = None
    ) -> Tuple[Optional[RiskFactualContext], float, AmbiguityStatus]:
        """
        Maps a transcript segment to its factual context using strict hierarchical claim linking:
        1. Exact support segment:
           seg_id in claim.support_span_ids or seg_id in claim.segment_ids
        2. Support span temporal overlap:
           overlap >= 0.3s with claim support span
        3. EditorUnit / context match:
           matching chapter / editor_unit_id
        4. Semantic proposition match:
           substantial exact proposition substring match (>= 25 characters)
        5. Ambiguity:
           If multiple claims match at any level, returns (None, 0.50, AmbiguityStatus.AMBIGUOUS_CLAIM_LINK).
           Does NOT link solely based on same entity, same number, or simple keyword overlap.
        """
        if not self.claims:
            return None, 1.0, AmbiguityStatus.CLEAR

        seg_id = segment.get("id")
        start_time = segment.get("start_time", 0.0)
        end_time = segment.get("end_time", 0.0)
        seg_text = self._normalize(segment.get("transcript", ""))

        # ----------------------------------------------------------------------
        # HIERARCHY 1: Exact support segment
        # ----------------------------------------------------------------------
        exact_matches = []
        for c in self.claims:
            support_ids = c.support_span_ids or c.segment_ids
            if seg_id is not None and seg_id in support_ids:
                # Require temporal plausibility if both segment and claim have non-zero timestamps
                if c.start_time and c.end_time and (end_time < c.start_time - 5.0 or start_time > c.end_time + 5.0):
                    continue
                if not self._has_entity_conflict(target, c):
                    exact_matches.append(c)

        if len(exact_matches) == 1:
            ctx = self.contexts_by_claim_id.get(exact_matches[0].id)
            return ctx, 0.98, AmbiguityStatus.CLEAR
        elif len(exact_matches) > 1:
            return None, 0.50, AmbiguityStatus.AMBIGUOUS_CLAIM_LINK

        # ----------------------------------------------------------------------
        # HIERARCHY 2: Support span temporal overlap (>= 0.3s)
        # ----------------------------------------------------------------------
        span_overlap_matches = []
        for c in self.claims:
            c_spans = c.support_spans or []
            has_span_overlap = False
            for span in c_spans:
                overlap = max(0.0, min(end_time, span.end_time) - max(start_time, span.start_time))
                if overlap >= 0.3:
                    has_span_overlap = True
                    break

            if not has_span_overlap and c.start_time is not None and c.end_time is not None:
                overlap = max(0.0, min(end_time, c.end_time) - max(start_time, c.start_time))
                if overlap >= 0.3:
                    has_span_overlap = True

            if has_span_overlap:
                if not self._has_entity_conflict(target, c):
                    span_overlap_matches.append(c)

        if len(span_overlap_matches) == 1:
            ctx = self.contexts_by_claim_id.get(span_overlap_matches[0].id)
            return ctx, 0.90, AmbiguityStatus.CLEAR
        elif len(span_overlap_matches) > 1:
            return None, 0.50, AmbiguityStatus.AMBIGUOUS_CLAIM_LINK

        # ----------------------------------------------------------------------
        # HIERARCHY 3: EditorUnit / Context match
        # ----------------------------------------------------------------------
        seg_unit_id = segment.get("editor_unit_id")
        if seg_unit_id:
            unit_matches = []
            for c in self.claims:
                if seg_unit_id in c.editor_unit_ids:
                    if not self._has_entity_conflict(target, c):
                        unit_matches.append(c)

            if len(unit_matches) == 1:
                ctx = self.contexts_by_claim_id.get(unit_matches[0].id)
                return ctx, 0.80, AmbiguityStatus.CLEAR
            elif len(unit_matches) > 1:
                return None, 0.50, AmbiguityStatus.AMBIGUOUS_CLAIM_LINK

        # ----------------------------------------------------------------------
        # HIERARCHY 4: Semantic proposition match (>= 25 chars)
        # ----------------------------------------------------------------------
        semantic_matches = []
        if len(seg_text) >= 25:
            for c in self.claims:
                c_norm = self._normalize(c.text)
                c_prop = self._normalize(c.normalized_claim or "")
                if (seg_text in c_norm or c_norm in seg_text or
                    (len(c_prop) >= 20 and (seg_text in c_prop or c_prop in seg_text))):
                    if not self._has_entity_conflict(target, c):
                        semantic_matches.append(c)

        if len(semantic_matches) == 1:
            ctx = self.contexts_by_claim_id.get(semantic_matches[0].id)
            return ctx, 0.75, AmbiguityStatus.CLEAR
        elif len(semantic_matches) > 1:
            return None, 0.50, AmbiguityStatus.AMBIGUOUS_CLAIM_LINK

        # No match found without ambiguous heuristic guess
        return None, 1.0, AmbiguityStatus.CLEAR
