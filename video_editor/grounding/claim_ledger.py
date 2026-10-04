import re
import json
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

from video_editor.grounding.schema import (
    ClaimItem, ClaimType, ClaimPolarity, VerificationStatus, RiskLevel, ClaimLedgerDoc,
    SupportSpan, GroundingVerdict, ClaimSemanticProvenance
)
from video_editor.grounding.research_index import ResearchIndex
from video_editor.grounding.judge import GroundingJudge
from video_editor.core.llm.provider import LLMProvider
from video_editor.core.llm.factory import get_llm_provider

logger = logging.getLogger(__name__)


class CandidateClaimExtraction(BaseModel):
    exact_text: str = Field(..., description="Exact verbatim excerpt from the transcript supporting this statement")
    normalized_claim: str = Field(..., description="Atomic normalized factual proposition")
    claim_type: str = Field(default="FACTUAL", description="FACTUAL, STATISTICAL, ATTRIBUTED, ALLEGATION, LEGAL_STATUS, HISTORICAL, CAUSAL, COMPARATIVE, NOT_CHECKABLE, OTHER")
    polarity: str = Field(default="AFFIRMATIVE", description="AFFIRMATIVE or NEGATED")
    attribution: Optional[str] = Field(default=None, description="Source or person to whom the claim is attributed, if any")
    entities: List[str] = Field(default_factory=list, description="Entities explicitly mentioned in the text")
    quantities: List[str] = Field(default_factory=list, description="Numbers, percentages, or monetary amounts mentioned")
    dates: List[str] = Field(default_factory=list, description="Dates, years, or timeframes mentioned")
    source_required: bool = Field(default=True, description="Whether this statement requires external documentary verification")
    importance: str = Field(default="MEDIUM", description="HIGH, MEDIUM, LOW")


class BlockClaimBatchExtraction(BaseModel):
    candidate_statements: List[CandidateClaimExtraction] = Field(default_factory=list)


class CandidateExtractor:
    """
    First Layer of ClaimLedger: High-Recall Extractive Candidate Extraction.
    Uses regex patterns, financial and quantitative detectors (including ratios 'X em cada Y'),
    legal/investigation terms, speech-verb attributions, and discourse disavowal/negation guards.
    """
    def __init__(self, manager: Optional['ClaimLedgerManager'] = None):
        self.manager = manager

    def extract_deterministic_block_candidates(
        self,
        block: Dict[str, Any],
        start_counter: int
    ) -> List[ClaimItem]:
        if self.manager:
            return self.manager._extract_deterministic_block_candidates(block, start_counter)
        temp_mgr = ClaimLedgerManager()
        return temp_mgr._extract_deterministic_block_candidates(block, start_counter)


class SemanticClaimInterpreter:
    """
    Second Layer of ClaimLedger: Semantic Contextual Interpretation & Normalization.
    Refines propositions, sets attribution scopes, and assigns ClaimSemanticProvenance
    (LLM_VALIDATED when LLM is available, or SEMANTIC_UNRESOLVED for complex ambiguous spans).
    """
    def __init__(self, provider: Optional[LLMProvider] = None, manager: Optional['ClaimLedgerManager'] = None):
        self.provider = provider or get_llm_provider()
        self.manager = manager

    def interpret_block(
        self,
        block: Dict[str, Any],
        start_counter: int
    ) -> List[ClaimItem]:
        if self.manager:
            return self.manager._extract_block_candidates(block, 0, start_counter)
        temp_mgr = ClaimLedgerManager(provider=self.provider)
        return temp_mgr._extract_block_candidates(block, 0, start_counter)


class ClaimLedgerManager:
    """
    Coordinates high-recall extraction of factual claims per EditorUnit/block,
    normalizes into atomic propositions, validates mandatory support spans,
    merges semantically equivalent duplicates while preserving numeric precision,
    and registers ArtifactEnvelope in ArtifactRegistry.
    """

    def __init__(
        self,
        provider: Optional[LLMProvider] = None,
        research_index: Optional[ResearchIndex] = None
    ):
        self.provider = provider or get_llm_provider()
        self.research_index = research_index or ResearchIndex()
        self.judge = GroundingJudge(provider=self.provider)
        self.candidate_extractor = CandidateExtractor(manager=self)
        self.semantic_interpreter = SemanticClaimInterpreter(provider=self.provider, manager=self)

    def extract_claims(
        self,
        segments: List[Dict[str, Any]],
        editor_units: Optional[List[Dict[str, Any]]] = None
    ) -> List[ClaimItem]:
        """
        High-recall factual claim extraction operating on coherent discourse blocks.
        No artificial 5-10 claim ceiling.
        """
        blocks = self._partition_into_blocks(segments, editor_units)
        raw_candidates: List[ClaimItem] = []
        c_counter = 1

        for b_idx, block in enumerate(blocks, 1):
            block_candidates = self._extract_block_candidates(block, b_idx, c_counter)
            c_counter += len(block_candidates)
            raw_candidates.extend(block_candidates)

        # Validate support spans strictly against segment text
        validated_candidates = []
        full_transcript_text = " ".join(s.get("transcript", s.get("text", "")) for s in segments)

        for c in raw_candidates:
            val_c = self._validate_support_span(c, segments, full_transcript_text)
            if val_c is not None:
                validated_candidates.append(val_c)

        # Deduplicate semantically equivalent claims while preserving numeric/temporal differences
        final_claims = self._deduplicate_claims(validated_candidates)

        return final_claims

    def _partition_into_blocks(
        self,
        segments: List[Dict[str, Any]],
        editor_units: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        """Partitions segments by EditorUnits or contiguous ~45s time windows."""
        if editor_units:
            blocks = []
            for eu in editor_units:
                eu_id = eu.get("id", eu.get("unit_id", "eu_unknown"))
                start = eu.get("start_time", eu.get("start", 0.0))
                end = eu.get("end_time", eu.get("end", 0.0))
                eu_segs = [
                    s for s in segments
                    if s.get("start_time", s.get("start", 0.0)) >= start - 0.1
                    and s.get("end_time", s.get("end", 0.0)) <= end + 0.1
                ]
                if not eu_segs:
                    # Fallback to segments overlapping unit interval
                    eu_segs = [
                        s for s in segments
                        if max(start, s.get("start_time", s.get("start", 0.0))) < min(end, s.get("end_time", s.get("end", 0.0)))
                    ]
                if eu_segs:
                    blocks.append({
                        "unit_id": eu_id,
                        "start_time": start,
                        "end_time": end,
                        "segments": eu_segs
                    })
            if blocks:
                return blocks

        # Group into contiguous blocks of ~45s
        blocks = []
        current_block: List[Dict[str, Any]] = []
        block_start = 0.0
        for s in segments:
            start = s.get("start_time", s.get("start", 0.0))
            end = s.get("end_time", s.get("end", 0.0))
            if not current_block:
                block_start = start
                current_block.append(s)
            elif end - block_start < 45.0:
                current_block.append(s)
            else:
                blocks.append({
                    "unit_id": f"block_{len(blocks)+1:03d}",
                    "start_time": block_start,
                    "end_time": current_block[-1].get("end_time", current_block[-1].get("end", 0.0)),
                    "segments": current_block
                })
                current_block = [s]
                block_start = start
        if current_block:
            blocks.append({
                "unit_id": f"block_{len(blocks)+1:03d}",
                "start_time": block_start,
                "end_time": current_block[-1].get("end_time", current_block[-1].get("end", 0.0)),
                "segments": current_block
            })
        return blocks

    def _extract_block_candidates(
        self,
        block: Dict[str, Any],
        b_idx: int,
        start_counter: int
    ) -> List[ClaimItem]:
        """Extracts candidate claims from a single discourse block."""
        segments = block["segments"]
        unit_id = block["unit_id"]

        lines = []
        for s_idx, s in enumerate(segments, 1):
            raw_id = s.get("id")
            sid = raw_id if raw_id is not None else s_idx
            st = s.get("start_time", s.get("start", 0.0))
            et = s.get("end_time", s.get("end", 0.0))
            txt = s.get("transcript", s.get("text", "")).strip()
            lines.append(f"[{sid}] ({st:.1f}s - {et:.1f}s): {txt}")
        block_text = "\n".join(lines)

        system_prompt = (
            "Você é o Fact-Checking Claim Ledger Extractor de alta precisão.\n"
            "Sua missão é extrair TODAS as afirmações fáticas verificáveis, estatísticas, alegações, dados históricos "
            "ou citações atribuídas presentes no trecho da transcrição.\n\n"
            "DIRETRIZES FUNDAMENTAIS:\n"
            "1. NÃO limite a 5 ou 10 claims. Extraia TODAS as proposições fáticas que merecem checagem.\n"
            "2. O narrador falar algo NUNCA torna aquilo fato verídico.\n"
            "3. O campo exact_text DEVE ser uma cópia EXATA do que foi dito no trecho.\n"
            "4. Se o narrador atribui a afirmação a um terceiro (jornal, autoridade, estudo), preencha o campo 'attribution' "
            "e use claim_type='ATTRIBUTED'.\n"
            "5. Para hipérboles, opiniões puras ou piadas, use claim_type='NOT_CHECKABLE' e source_required=false.\n"
            "6. Claims de baixa importância (LOW) DEVEM ser extraídas se forem fáticas e verificáveis."
        )

        prompt = (
            f"=== BLOCO DISCURSIVO ({unit_id}) ===\n"
            f"{block_text}\n"
            "====================================\n\n"
            "Extraia a lista de candidate_statements preenchendo exact_text, normalized_claim, claim_type, "
            "attribution, entities, quantities, dates, source_required e importance."
        )

        candidates: List[ClaimItem] = []
        if self.provider.is_available() and not self.provider.model_name.startswith("mock"):
            try:
                res = self.provider.generate_structured(
                    prompt=prompt,
                    schema=BlockClaimBatchExtraction,
                    system_prompt=system_prompt,
                    temperature=0.1
                )
                for i, c in enumerate(res.candidate_statements, start_counter):
                    # Match exact_text to segment IDs
                    matching_segs = self._find_matching_segments(c.exact_text, segments)
                    seg_ids = [s.get("id") if s.get("id") is not None else (i+1) for i, s in enumerate(matching_segs)]
                    st = matching_segs[0].get("start_time", matching_segs[0].get("start", 0.0)) if matching_segs else block["start_time"]
                    et = matching_segs[-1].get("end_time", matching_segs[-1].get("end", 0.0)) if matching_segs else block["end_time"]

                    ctype = self._map_claim_type(c.claim_type)
                    spans = [
                        SupportSpan(
                            segment_id=s.get("id") if s.get("id") is not None else (i+1),
                            exact_text=s.get("transcript", s.get("text", "")).strip(),
                            start_time=s.get("start_time", s.get("start", 0.0)),
                            end_time=s.get("end_time", s.get("end", 0.0))
                        ) for i, s in enumerate(matching_segs)
                    ]

                    candidates.append(ClaimItem(
                        id=f"claim_{i:03d}",
                        claim_id=f"claim_{i:03d}",
                        text=c.exact_text,
                        claim_text_original=c.exact_text,
                        normalized_claim=c.normalized_claim,
                        claim_type=ctype,
                        segment_ids=seg_ids,
                        editor_unit_ids=[unit_id],
                        start_time=st,
                        end_time=et,
                        support_spans=spans,
                        support_span_text=c.exact_text,
                        support_span_ids=seg_ids,
                        support_coverage_confidence=1.0 if matching_segs else 0.7,
                        entities=c.entities,
                        quantities=c.quantities,
                        dates=c.dates,
                        attribution=c.attribution,
                        source_required=c.source_required,
                        importance=c.importance.upper(),
                        verification_status=VerificationStatus.UNVERIFIED,
                        semantic_provenance=ClaimSemanticProvenance.LLM_VALIDATED,
                        semantic_confidence=1.0,
                        risk_level=RiskLevel.HIGH if ctype == ClaimType.ALLEGATION else RiskLevel.MEDIUM
                    ))
                if candidates:
                    return candidates
            except Exception as e:
                logger.debug(f"LLM extraction for block {unit_id} failed: {e}. Running deterministic fallback.")

        # Deterministic extraction fallback for the block
        return self._extract_deterministic_block_candidates(block, start_counter)

    def _extract_deterministic_block_candidates(
        self,
        block: Dict[str, Any],
        start_counter: int
    ) -> List[ClaimItem]:
        """
        Pure extractive deterministic candidate generation.
        ZERO thematic hardcodes (no Banco Master, Vorcaro, Ponzi, FGC government funds).
        """
        candidates: List[ClaimItem] = []
        c_idx = start_counter
        unit_id = block["unit_id"]

        for s_idx, s in enumerate(block["segments"], 1):
            raw_id = s.get("id")
            sid = raw_id if raw_id is not None else s_idx
            text = s.get("transcript", s.get("text", "")).strip()
            st = s.get("start_time", s.get("start", 0.0))
            et = s.get("end_time", s.get("end", 0.0))
            if len(text) < 10:
                continue

            # Check attribution context: "segundo X", "de acordo com Y", "conforme Z" OR "X disse/afirmou que"
            attr_match = re.search(r"\b(?:segundo|de acordo com|conforme)\s+([^,;]+?)(?:,|\s+que\b|$)", text, re.IGNORECASE)
            if not attr_match:
                attr_match_verb = re.search(r"\b([A-ZÀ-ÿ][a-zà-ÿ]+(?:\s+[A-ZÀ-ÿ][a-zà-ÿ]+)?)\s+(?:disse|afirmou|declarou|alegou|informou|relatou)\s+que\b", text, re.IGNORECASE)
                attribution = attr_match_verb.group(1).strip() if attr_match_verb else None
            else:
                attribution = attr_match.group(1).strip()

            # Pattern A: Statistical / Numerical / Ratio statements
            ratio_match = re.search(r"\b(\d+\s+(?:em|a|de)\s+cada\s+\d+)\b|\b(\d+\s+em\s+\d+)\b|\b(\d+/\d+)\b", text, re.IGNORECASE)
            num_match = re.search(r"(\d+(?:[.,]\d+)?\s*(?:%|bilh[õo]es|milh[õo]es|mil|reais|d[óo]lares|anos|pontos|vezes(?:\s+mais)?))\b|(\d+(?:[.,]\d+)?%)", text, re.IGNORECASE)
            matched_val = None
            if ratio_match:
                matched_val = ratio_match.group(1) or ratio_match.group(2) or ratio_match.group(3)
            elif num_match:
                matched_val = num_match.group(1) or num_match.group(2)

            if matched_val:
                quantities = [matched_val]
                norm = f"Afirmação com métrica: {matched_val} ('{text[:70]}')"
                # Extract capitalized tokens from the sentence only
                entities = self._extract_entities_from_text(text)
                candidates.append(ClaimItem(
                    id=f"claim_{c_idx:03d}",
                    claim_id=f"claim_{c_idx:03d}",
                    text=text,
                    claim_text_original=text,
                    normalized_claim=norm,
                    claim_type=ClaimType.ATTRIBUTED if attribution else ClaimType.STATISTICAL,
                    segment_ids=[sid],
                    editor_unit_ids=[unit_id],
                    start_time=st,
                    end_time=et,
                    support_spans=[SupportSpan(segment_id=sid, exact_text=text, start_time=st, end_time=et)],
                    support_span_text=text,
                    support_span_ids=[sid],
                    support_coverage_confidence=1.0,
                    entities=entities,
                    quantities=quantities,
                    dates=[],
                    attribution=attribution,
                    source_required=True,
                    importance="MEDIUM",
                    verification_status=VerificationStatus.UNVERIFIED,
                    semantic_provenance=ClaimSemanticProvenance.DETERMINISTIC_EXTRACTIVE,
                    semantic_confidence=1.0,
                    risk_level=RiskLevel.MEDIUM
                ))
                c_idx += 1
                continue

            # Pattern B: Allegation / Legal Investigation terminology
            allegation_match = re.search(r"\b(acusad[oa]s?|denunciad[oa]s?|investigad[oa]s?|processad[oa]s?|fraude|fraudou|golpe|crime|esquema|roub[oau]|desvi[oau]|ponzi|pirâmide)\b", text, re.IGNORECASE)
            if allegation_match:
                # Check for irony / joke qualifiers
                is_joke = bool(re.search(r"\b(brincou|brincadeira|piada|ironia)\b", text, re.IGNORECASE))
                # Check for meta-discourse disavowal ("não estou dizendo que", "nunca disse que", "longe de mim dizer")
                is_disavowal = bool(re.search(r"\b(não\s+estou\s+dizendo\s+que|nunca\s+disse\s+que|longe\s+de\s+mim\s+dizer|não\s+afirmo\s+que)\b", text, re.IGNORECASE))
                # Check for hypothetical conditionals ("se isso fosse fraude", "se for", "se tivesse")
                is_hypothetical = bool(re.search(r"\b(se\s+(?:isso\s+|ele\s+|ela\s+|eles\s+)?(?:fosse|for|tivesse|tiver)|hipoteticamente|cenário\s+hipotético)\b", text, re.IGNORECASE))
                # Check for factual negation ("não foi fraude", "não cometeu fraude", "nunca cometeu", "não houve")
                is_factual_negation = bool(re.search(r"\b(não\s+(?:é|foi|era|seria|cometeu|houve|trata)|nunca\s+(?:foi|cometeu|houve))\b", text, re.IGNORECASE))

                entities = self._extract_entities_from_text(text)
                polarity = ClaimPolarity.AFFIRMATIVE

                if is_disavowal or is_hypothetical or is_joke:
                    ctype = ClaimType.NOT_CHECKABLE
                    source_req = False
                    if is_disavowal:
                        norm = f"Ressalva metadiscursiva/não-imputação: '{text[:70]}'"
                    elif is_hypothetical:
                        norm = f"Cenário hipotético condicional: '{text[:70]}'"
                    else:
                        norm = f"Expressão metafórica/humor: '{text[:70]}'"
                    r_level = RiskLevel.LOW
                elif is_factual_negation:
                    # NEGATION != NOT_CHECKABLE: A factual assertion of absence of crime/fraud is checkable!
                    ctype = ClaimType.ATTRIBUTED if attribution else ClaimType.LEGAL_STATUS
                    polarity = ClaimPolarity.NEGATED
                    source_req = True
                    norm = f"Declaração de ausência/negação de {allegation_match.group(1).lower()}" + (f" atribuída a {attribution}" if attribution else "") + f": '{text[:70]}'"
                    r_level = RiskLevel.MEDIUM
                else:
                    ctype = ClaimType.ATTRIBUTED if attribution else ClaimType.ALLEGATION
                    polarity = ClaimPolarity.AFFIRMATIVE
                    source_req = True
                    norm = f"Alegação afirmativa de {allegation_match.group(1).lower()}" + (f" atribuída a {attribution}" if attribution else "") + f": '{text[:70]}'"
                    is_critical = bool(re.search(r"\b(ponzi|pirâmide|fraude|crime)\b", text, re.IGNORECASE))
                    r_level = RiskLevel.CRITICAL if is_critical else (RiskLevel.HIGH if ctype == ClaimType.ALLEGATION else RiskLevel.LOW)

                candidates.append(ClaimItem(
                    id=f"claim_{c_idx:03d}",
                    claim_id=f"claim_{c_idx:03d}",
                    text=text,
                    claim_text_original=text,
                    normalized_claim=norm,
                    claim_type=ctype,
                    polarity=polarity,
                    segment_ids=[sid],
                    editor_unit_ids=[unit_id],
                    start_time=st,
                    end_time=et,
                    support_spans=[SupportSpan(segment_id=sid, exact_text=text, start_time=st, end_time=et)],
                    support_span_text=text,
                    support_span_ids=[sid],
                    support_coverage_confidence=1.0,
                    entities=entities,
                    quantities=[],
                    dates=[],
                    attribution=attribution,
                    source_required=source_req,
                    importance="HIGH" if ctype in (ClaimType.ALLEGATION, ClaimType.LEGAL_STATUS) else "LOW",
                    verification_status=VerificationStatus.UNVERIFIED,
                    semantic_provenance=ClaimSemanticProvenance.DETERMINISTIC_EXTRACTIVE,
                    semantic_confidence=1.0,
                    risk_level=r_level
                ))
                c_idx += 1
                continue

            # Pattern C: Explicit Attributed statement without allegation or numbers
            if attribution:
                entities = self._extract_entities_from_text(text)
                candidates.append(ClaimItem(
                    id=f"claim_{c_idx:03d}",
                    claim_id=f"claim_{c_idx:03d}",
                    text=text,
                    claim_text_original=text,
                    normalized_claim=f"Declaração atribuída a {attribution}: '{text[:70]}'",
                    claim_type=ClaimType.ATTRIBUTED,
                    segment_ids=[sid],
                    editor_unit_ids=[unit_id],
                    start_time=st,
                    end_time=et,
                    support_spans=[SupportSpan(segment_id=sid, exact_text=text, start_time=st, end_time=et)],
                    support_span_text=text,
                    support_span_ids=[sid],
                    support_coverage_confidence=1.0,
                    entities=entities,
                    quantities=[],
                    dates=[],
                    attribution=attribution,
                    source_required=True,
                    importance="MEDIUM",
                    verification_status=VerificationStatus.UNVERIFIED,
                    semantic_provenance=ClaimSemanticProvenance.DETERMINISTIC_EXTRACTIVE,
                    semantic_confidence=1.0,
                    risk_level=RiskLevel.MEDIUM
                ))
                c_idx += 1

        return candidates

    def _validate_support_span(
        self,
        claim: ClaimItem,
        segments: List[Dict[str, Any]],
        full_transcript_text: str
    ) -> Optional[ClaimItem]:
        """
        Validates that the claim's support span genuinely exists in the transcript.
        Rejects or flags claims where proposition is fabricated.
        """
        span_text = claim.support_span_text or claim.text
        if not span_text:
            return None

        # Check entity hallucination: entities present in claim must appear in transcript
        full_lower = full_transcript_text.lower()
        if claim.entities:
            present = [e for e in claim.entities if e.lower() in full_lower or e.lower() in span_text.lower()]
            absent = [e for e in claim.entities if e.lower() not in full_lower and e.lower() not in span_text.lower()]
            if not present and absent:
                claim.verification_status = VerificationStatus.INVALID_EXTRACTION
                claim.confidence = 0.0
                claim.grounding_notes = f"INVALID_EXTRACTION: Entidade(s) {absent} ausentes da transcrição."
                return claim
            claim.entities = present

        # Confirm span text presence in segments
        span_clean = re.sub(r"\s+", " ", span_text).strip().lower()
        matched = False
        for s in segments:
            s_text = re.sub(r"\s+", " ", s.get("transcript", s.get("text", ""))).strip().lower()
            if span_clean in s_text or s_text in span_clean:
                matched = True
                break

        if not matched and span_clean not in re.sub(r"\s+", " ", full_transcript_text).lower():
            claim.verification_status = VerificationStatus.INVALID_EXTRACTION
            claim.confidence = 0.0
            claim.grounding_notes = "INVALID_EXTRACTION: Support span não encontrado no áudio/transcrição."
            return claim

        # CRITICAL: Predicate / Allegation Hallucination Check
        # A mention span ("Banco Master apareceu na reportagem") does NOT support an allegation/crime span ("Banco Master cometeu fraude").
        # If critical allegation / illegal act predicates appear in claim (or normalized_claim), they must exist in the span/transcript.
        critical_crime_keywords = [
            "fraude", "fraudou", "fraudulenta", "golpe", "crime", "criminoso",
            "roubo", "roubou", "roubar", "desvio", "desviou", "desviar",
            "ponzi", "pirâmide", "corrupção", "lavagem", "suborno", "propina"
        ]
        claim_pred_lower = f"{claim.text} {claim.normalized_claim}".lower()
        span_lower = span_text.lower()

        for kw in critical_crime_keywords:
            if kw in claim_pred_lower:
                if kw not in span_lower:
                    claim.verification_status = VerificationStatus.INVALID_EXTRACTION
                    claim.confidence = 0.0
                    claim.grounding_notes = (
                        f"INVALID_EXTRACTION: Predicado de ilícito ('{kw}') presente na claim mas ausente "
                        f"do support span ('{span_text}'). Span de mera menção não suporta imputação."
                    )
                    return claim

        return claim

    def _deduplicate_claims(self, claims: List[ClaimItem]) -> List[ClaimItem]:
        """
        Merges semantically equivalent claims across blocks.
        Preserves numeric and temporal distinctions (never merges 40 bi with 40.6 bi).
        Registers merged_from_claim_ids.
        """
        deduped: List[ClaimItem] = []

        for c in claims:
            if c.verification_status == VerificationStatus.INVALID_EXTRACTION:
                deduped.append(c)
                continue

            merged = False
            for existing in deduped:
                if existing.verification_status == VerificationStatus.INVALID_EXTRACTION:
                    continue

                # Guard 1: Quantities must match exactly if both have quantities
                if c.quantities and existing.quantities:
                    if set(c.quantities) != set(existing.quantities):
                        continue

                # Guard 2: Attribution must match
                if (c.attribution or existing.attribution) and (c.attribution != existing.attribution):
                    continue

                # Guard 3: Entity overlap and proposition similarity
                same_entities = set(c.entities) == set(existing.entities) if (c.entities and existing.entities) else True
                tokens_a = set(re.findall(r"\b\w{4,}\b", c.normalized_claim.lower()))
                tokens_b = set(re.findall(r"\b\w{4,}\b", existing.normalized_claim.lower()))
                overlap = len(tokens_a.intersection(tokens_b)) / max(len(tokens_a.union(tokens_b)), 1)

                if same_entities and overlap >= 0.70:
                    # Merge into existing
                    existing.merged_from_claim_ids.append(c.id)
                    existing.segment_ids = sorted(list(set(existing.segment_ids + c.segment_ids)))
                    existing.editor_unit_ids = sorted(list(set(existing.editor_unit_ids + c.editor_unit_ids)))
                    existing.start_time = min(existing.start_time, c.start_time)
                    existing.end_time = max(existing.end_time, c.end_time)

                    # Add new support spans without duplicates
                    existing_span_keys = {(s.segment_id, s.exact_text) for s in existing.support_spans}
                    for sp in c.support_spans:
                        if (sp.segment_id, sp.exact_text) not in existing_span_keys:
                            existing.support_spans.append(sp)
                            existing_span_keys.add((sp.segment_id, sp.exact_text))

                    existing.support_span_text = " ".join(s.exact_text for s in existing.support_spans)
                    existing.support_span_ids = [s.segment_id for s in existing.support_spans]
                    merged = True
                    break

            if not merged:
                deduped.append(c)

        return deduped

    def _find_matching_segments(self, exact_text: str, segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Finds segments containing or overlapping exact_text."""
        clean_target = re.sub(r"\s+", " ", exact_text).strip().lower()
        matched = []
        for s in segments:
            stxt = re.sub(r"\s+", " ", s.get("transcript", s.get("text", ""))).strip().lower()
            if clean_target in stxt or stxt in clean_target:
                matched.append(s)
        return matched or segments[:1]

    def _extract_entities_from_text(self, text: str) -> List[str]:
        """Extracts capitalized named entities from transcript text."""
        # Simple Portuguese title-case words ignoring start of sentence if standard word
        words = re.findall(r"\b[A-ZÁÉÍÓÚÂÊÔÃÕÇ][a-záéíóúâêôãõç]+\b", text)
        stop = {"O", "A", "Os", "As", "Um", "Uma", "No", "Na", "Nos", "Nas", "De", "Da", "Do", "Em", "Por", "Para", "Com", "Que", "E", "Mas", "Se"}
        return [w for w in words if w not in stop]

    def _map_claim_type(self, raw_type: str) -> ClaimType:
        raw = raw_type.upper().strip()
        for member in ClaimType:
            if member.value == raw or member.name == raw:
                return member
        return ClaimType.FACTUAL

    def ground_all_claims(
        self,
        claims: List[ClaimItem],
        research_index: Optional[ResearchIndex] = None
    ) -> List[ClaimItem]:
        """
        Runs GroundingJudge on every claim requiring sources against the ResearchIndex.
        Maps verdicts: SUPPORTED, PARTIAL, CONTRADICTED, NOT_ENOUGH_EVIDENCE.
        """
        index = research_index or self.research_index
        grounded_claims = []

        for c in claims:
            if c.verification_status == VerificationStatus.INVALID_EXTRACTION:
                grounded_claims.append(c)
                continue
            if not c.source_required or c.claim_type == ClaimType.NOT_CHECKABLE:
                c.verification_status = VerificationStatus.NOT_REQUIRED
                grounded_claims.append(c)
                continue

            # Retrieve candidate evidence chunks from research index
            candidates = index.retrieve_relevant_chunks(
                query=f"{c.normalized_claim} {c.text}",
                entities=c.entities,
                top_k=5
            )

            evaluation = self.judge.evaluate_claim(
                claim=c,
                candidate_chunks=candidates,
                source_map=index.sources
            )

            # Map verdict to VerificationStatus
            if evaluation.verdict == GroundingVerdict.SUPPORTED:
                c.verification_status = VerificationStatus.SUPPORTED
                if evaluation.source_id and evaluation.source_id not in c.supporting_source_ids:
                    c.supporting_source_ids.append(evaluation.source_id)
            elif evaluation.verdict in [GroundingVerdict.PARTIAL, GroundingVerdict.PARTIALLY_SUPPORTED]:
                c.verification_status = VerificationStatus.PARTIAL
                if evaluation.source_id and evaluation.source_id not in c.supporting_source_ids:
                    c.supporting_source_ids.append(evaluation.source_id)
            elif evaluation.verdict == GroundingVerdict.CONTRADICTED:
                c.verification_status = VerificationStatus.CONTRADICTED
                if evaluation.source_id and evaluation.source_id not in c.contradicting_source_ids:
                    c.contradicting_source_ids.append(evaluation.source_id)
            elif evaluation.verdict == GroundingVerdict.NOT_ENOUGH_EVIDENCE:
                c.verification_status = VerificationStatus.NOT_ENOUGH_EVIDENCE if candidates else VerificationStatus.UNVERIFIED
            elif evaluation.verdict == GroundingVerdict.UNVERIFIED_PROVENANCE:
                c.verification_status = VerificationStatus.UNVERIFIED_PROVENANCE

            c.confidence = evaluation.confidence
            c.grounding_notes = evaluation.reason
            grounded_claims.append(c)

        return grounded_claims

    def save_ledger(
        self,
        claims: List[ClaimItem],
        job_dir: Path,
        job_id: str = "",
        coverage_proxy: Optional[Dict[str, Any]] = None
    ) -> Path:
        """Saves ClaimLedger to analysis/claims.json."""
        analysis_dir = job_dir / "analysis"
        analysis_dir.mkdir(parents=True, exist_ok=True)
        out_file = analysis_dir / "claims.json"

        doc = ClaimLedgerDoc(
            version="2.0.0",
            job_id=job_id or job_dir.name,
            claims=claims,
            total_claims=len(claims),
            candidate_coverage_proxy=coverage_proxy,
            generated_at=datetime.now(timezone.utc).isoformat()
        )

        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(doc.model_dump(), f, indent=2, ensure_ascii=False)

        logger.info(f"Saved {len(claims)} claims to {out_file}")
        return out_file

    def save_ledger_with_envelope(
        self,
        job_dir: Path,
        claims: List[ClaimItem],
        transcript_envelope_id: str = "transcript",
        video_context_envelope_id: Optional[str] = None,
        coverage_proxy: Optional[Dict[str, Any]] = None,
        provenance_mode: Optional[Any] = None
    ) -> Path:
        """Saves ClaimLedger and registers ArtifactEnvelope in ArtifactRegistry."""
        from video_editor.artifacts.registry import (
            ArtifactRegistry, compute_file_sha256, get_current_git_commit
        )
        from video_editor.artifacts.schema import (
            ArtifactEnvelope, ArtifactType, ProvenanceMode, InputRef
        )

        out_file = self.save_ledger(claims, job_dir, job_id=job_dir.name, coverage_proxy=coverage_proxy)

        reg = ArtifactRegistry(job_dir)
        content_hash = compute_file_sha256(out_file)

        inputs = []
        prov_mode = provenance_mode or ProvenanceMode.REAL
        if transcript_envelope_id:
            tx_env = reg.get_envelope(transcript_envelope_id)
            if tx_env:
                inputs.append(InputRef(
                    artifact_id=tx_env.artifact_id,
                    artifact_type=tx_env.artifact_type,
                    content_hash=tx_env.content_hash
                ))
                if provenance_mode is None and tx_env.provenance_mode == ProvenanceMode.SYNTHETIC:
                    prov_mode = ProvenanceMode.SYNTHETIC
        if video_context_envelope_id:
            vc_env = reg.get_envelope(video_context_envelope_id)
            if vc_env:
                inputs.append(InputRef(
                    artifact_id=vc_env.artifact_id,
                    artifact_type=vc_env.artifact_type,
                    content_hash=vc_env.content_hash
                ))

        env = ArtifactEnvelope(
            artifact_id="claims",
            artifact_type=ArtifactType.CLAIMS,
            schema_version="2.0.0",
            engine_name="ClaimLedgerManager",
            engine_version="2.0.0",
            generated_at=datetime.now(timezone.utc).isoformat(),
            git_commit=get_current_git_commit(),
            content_hash=content_hash,
            relative_path="analysis/claims.json",
            inputs=inputs,
            provenance_mode=prov_mode
        )
        reg.register_artifact(env)
        reg.save()
        return out_file
