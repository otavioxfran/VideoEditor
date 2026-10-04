import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional

from pydantic import BaseModel, Field

from video_editor.artifacts.registry import ArtifactRegistry
from video_editor.artifacts.dag import compute_file_sha256
from video_editor.brain.schema import VideoContextDoc
from video_editor.grounding.schema import (
    ClaimItem, ClaimLedgerDoc, GroundingResultsDoc, GroundingEvaluation,
    VerificationStatus, GroundingVerdict
)

logger = logging.getLogger(__name__)


class FactSafeClaimContext(BaseModel):
    """
    Decoupled, provenance-aware representation of a single factual claim
    consumed by TitleEngine V2. TitleEngine never reads raw source documents;
    it receives strictly the structured conclusions of the factual backbone.
    """
    claim_id: str
    normalized_claim: str
    claim_type: str = "FACTUAL"
    polarity: str = "AFFIRMATIVE"
    attribution: Optional[str] = None
    support_span: str = ""

    grounding_verdict: str = "NOT_ENOUGH_EVIDENCE"
    evidence_relation: Optional[str] = None
    adjudication_mode: Optional[str] = None

    claim_provenance: str = "REAL"
    research_provenance: str = "NO_EXTERNAL_RESEARCH"
    grounding_provenance: str = "REAL"

    source_required: bool = True
    evidence_chunk_ids: List[str] = Field(default_factory=list)


class FactSafeTitleContext(BaseModel):
    """
    Aggregated factual context handed to TitleEngine V2.
    Ensures zero leakage of raw external documents or unstructured scraping.
    """
    job_id: str
    video_topic: str = ""
    video_title_current: str = ""
    transcript_text: str = ""
    claims: List[FactSafeClaimContext] = Field(default_factory=list)
    grounding_results: List[Any] = Field(default_factory=list)
    provenance_hashes: Dict[str, str] = Field(default_factory=dict)
    generated_at: str = ""

    def get_claim(self, claim_id: str) -> Optional[FactSafeClaimContext]:
        for c in self.claims:
            if c.claim_id == claim_id:
                return c
        return None

    def get_supported_claims(self) -> List[FactSafeClaimContext]:
        return [c for c in self.claims if c.grounding_verdict == "SUPPORTED"]

    def get_contradicted_claims(self) -> List[FactSafeClaimContext]:
        return [c for c in self.claims if c.grounding_verdict == "CONTRADICTED"]

    def get_unverified_claims(self) -> List[FactSafeClaimContext]:
        return [c for c in self.claims if c.grounding_verdict in ("NOT_ENOUGH_EVIDENCE", "UNVERIFIED", "UNVERIFIED_PROVENANCE")]


class FactSafeContextBuilder:
    """
    Constructs a FactSafeTitleContext from job artifacts or memory models,
    guaranteeing that raw research files (HTML, PDF snapshots, sources.json)
    are excluded and never delivered to TitleEngine.
    """

    @classmethod
    def build_from_job(
        cls,
        job_dir: Path,
        registry: Optional[ArtifactRegistry] = None
    ) -> FactSafeTitleContext:
        job_path = Path(job_dir).resolve()
        job_id = job_path.name
        now_iso = datetime.now(timezone.utc).isoformat()

        # 1. Video Context
        video_topic = ""
        display_title = ""
        vc_path = job_path / "analysis" / "video_context.json"
        if vc_path.exists():
            try:
                with open(vc_path, "r", encoding="utf-8") as f:
                    vc_data = json.load(f)
                    video_topic = vc_data.get("actual_topic", "")
                    display_title = vc_data.get("display_title", "")
            except Exception as e:
                logger.warning(f"Error reading video_context.json in {job_id}: {e}")

        # Fallback topic from job_metadata if video_context not present
        if not video_topic:
            meta_path = job_path / "job_metadata.json"
            if meta_path.exists():
                try:
                    with open(meta_path, "r", encoding="utf-8") as f:
                        meta_data = json.load(f)
                        video_topic = meta_data.get("display_title", "")
                except Exception:
                    pass

        # 2. Claims
        claims_doc: Optional[ClaimLedgerDoc] = None
        claims_path = job_path / "analysis" / "claims.json"
        if claims_path.exists():
            try:
                with open(claims_path, "r", encoding="utf-8") as f:
                    claims_doc = ClaimLedgerDoc.model_validate(json.load(f))
            except Exception as e:
                logger.warning(f"Error reading claims.json in {job_id}: {e}")

        # 3. Grounding Results
        grounding_doc: Optional[GroundingResultsDoc] = None
        gr_path = job_path / "analysis" / "grounding_results.json"
        if gr_path.exists():
            try:
                with open(gr_path, "r", encoding="utf-8") as f:
                    grounding_doc = GroundingResultsDoc.model_validate(json.load(f))
            except Exception as e:
                logger.warning(f"Error reading grounding_results.json in {job_id}: {e}")

        # 4. Provenance tracking via registry or disk
        provenance_hashes: Dict[str, str] = {}
        if registry:
            for aid in ["video_context", "claims", "grounding_results"]:
                env = registry.get_envelope(aid)
                if env:
                    provenance_hashes[aid] = env.content_hash
        else:
            if vc_path.exists():
                provenance_hashes["video_context"] = compute_file_sha256(vc_path)
            if claims_path.exists():
                provenance_hashes["claims"] = compute_file_sha256(claims_path)
            if gr_path.exists():
                provenance_hashes["grounding_results"] = compute_file_sha256(gr_path)

        # 5. Determine research provenance mode
        research_sources_path = job_path / "research" / "sources.json"
        has_external_sources = False
        if research_sources_path.exists():
            try:
                with open(research_sources_path, "r", encoding="utf-8") as f:
                    src_data = json.load(f)
                    has_external_sources = len(src_data.get("sources", [])) > 0
            except Exception:
                pass

        grounding_by_claim: Dict[str, GroundingEvaluation] = {}
        if grounding_doc:
            for g in grounding_doc.results:
                grounding_by_claim[g.claim_id] = g

        claim_contexts: List[FactSafeClaimContext] = []
        if claims_doc:
            for c in claims_doc.claims:
                cid = c.claim_id or c.id
                g_eval = grounding_by_claim.get(cid)

                # Determine verdict
                if g_eval:
                    verdict = g_eval.verdict.value if hasattr(g_eval.verdict, "value") else str(g_eval.verdict)
                    ev_rel = g_eval.adjudication.relation.value if g_eval.adjudication and hasattr(g_eval.adjudication.relation, "value") else (str(g_eval.adjudication.relation) if g_eval.adjudication else None)
                    adj_mode = g_eval.adjudication.adjudication_mode if g_eval.adjudication else "DETERMINISTIC_HEURISTIC"
                    chunk_ids = list(g_eval.evidence_chunk_ids)
                    res_prov = "REAL" if g_eval.provenance_valid else ("NO_EXTERNAL_RESEARCH" if not has_external_sources else "MANUAL_FIXTURE")
                else:
                    verdict = c.verification_status.value if hasattr(c.verification_status, "value") else str(c.verification_status)
                    ev_rel = None
                    adj_mode = None
                    chunk_ids = []
                    res_prov = "NO_EXTERNAL_RESEARCH" if not has_external_sources else "UNKNOWN"

                # Support span text
                span_text = c.support_span_text or (" ".join(s.exact_text for s in c.support_spans) if c.support_spans else c.text)

                claim_type_str = c.claim_type.value if hasattr(c.claim_type, "value") else str(c.claim_type)
                polarity_str = c.polarity.value if hasattr(c.polarity, "value") else str(c.polarity)
                claim_prov_str = c.semantic_provenance.value if hasattr(c.semantic_provenance, "value") else str(c.semantic_provenance)

                claim_contexts.append(
                    FactSafeClaimContext(
                        claim_id=cid,
                        normalized_claim=c.normalized_claim or c.text,
                        claim_type=claim_type_str,
                        polarity=polarity_str,
                        attribution=c.attribution,
                        support_span=span_text,
                        grounding_verdict=verdict,
                        evidence_relation=ev_rel,
                        adjudication_mode=adj_mode,
                        claim_provenance=claim_prov_str,
                        research_provenance=res_prov,
                        grounding_provenance="REAL" if (g_eval and g_eval.provenance_valid) else "UNKNOWN_PROVENANCE",
                        source_required=c.source_required,
                        evidence_chunk_ids=chunk_ids
                    )
                )
        # Read transcript text if available
        transcript_text = ""
        tr_path = job_path / "transcript" / "transcript.json"
        if tr_path.exists():
            try:
                with open(tr_path, "r", encoding="utf-8") as f:
                    tr_data = json.load(f)
                    if isinstance(tr_data, list):
                        transcript_text = " ".join([seg.get("text", "") for seg in tr_data if isinstance(seg, dict)])
                    elif isinstance(tr_data, dict):
                        transcript_text = tr_data.get("text", "")
            except Exception as e:
                logger.warning(f"Error reading transcript.json in {job_id}: {e}")

        return FactSafeTitleContext(
            job_id=job_id,
            video_topic=video_topic,
            video_title_current=display_title,
            transcript_text=transcript_text,
            claims=claim_contexts,
            grounding_results=grounding_doc.results if grounding_doc else [],
            provenance_hashes=provenance_hashes,
            generated_at=now_iso
        )

    @classmethod
    def build(
        cls,
        job_id: str,
        video_context: Optional[VideoContextDoc] = None,
        claims: Optional[List[Any]] = None,
        grounding_results: Optional[List[Any]] = None,
        provenance_hashes: Optional[Dict[str, str]] = None
    ) -> FactSafeTitleContext:
        """In-memory builder for unit tests and direct programmatic invocation."""
        now_iso = datetime.now(timezone.utc).isoformat()
        topic = video_context.actual_topic if video_context else ""
        display_title = getattr(video_context, "display_title", "") if video_context else ""

        gr_map: Dict[str, Any] = {}
        if grounding_results:
            for g in grounding_results:
                cid = getattr(g, "claim_id", None)
                if cid:
                    gr_map[cid] = g

        claim_contexts: List[FactSafeClaimContext] = []
        if claims:
            for c in claims:
                cid = getattr(c, "claim_id", None) or getattr(c, "id", f"c_{len(claim_contexts)}")
                norm_text = getattr(c, "normalized_claim", None) or getattr(c, "text", "")
                ctype = getattr(c, "claim_type", "FACTUAL")
                ctype_str = ctype.value if hasattr(ctype, "value") else str(ctype)
                pol = getattr(c, "polarity", "AFFIRMATIVE")
                pol_str = pol.value if hasattr(pol, "value") else str(pol)
                attr = getattr(c, "attribution", None)
                spans = getattr(c, "support_spans", [])
                span_text = getattr(c, "support_span_text", "") or (" ".join(getattr(s, "exact_text", "") for s in spans) if spans else getattr(c, "text", ""))

                g_eval = gr_map.get(cid)
                if g_eval:
                    verdict = getattr(g_eval, "verdict", "NOT_ENOUGH_EVIDENCE")
                    verdict_str = verdict.value if hasattr(verdict, "value") else str(verdict)
                    adj = getattr(g_eval, "adjudication", None)
                    rel = getattr(adj, "relation", None) if adj else None
                    rel_str = rel.value if hasattr(rel, "value") else (str(rel) if rel else None)
                    adj_mode = getattr(adj, "adjudication_mode", "DETERMINISTIC_HEURISTIC") if adj else None
                    chunk_ids = list(getattr(g_eval, "evidence_chunk_ids", []))
                    prov_valid = getattr(g_eval, "provenance_valid", False)
                    res_prov = "REAL" if prov_valid else "NO_EXTERNAL_RESEARCH"
                    gr_prov = "REAL" if prov_valid else "UNKNOWN_PROVENANCE"
                else:
                    v_stat = getattr(c, "verification_status", VerificationStatus.UNVERIFIED)
                    verdict_str = v_stat.value if hasattr(v_stat, "value") else str(v_stat)
                    rel_str = None
                    adj_mode = None
                    chunk_ids = []
                    res_prov = "NO_EXTERNAL_RESEARCH"
                    gr_prov = "UNKNOWN_PROVENANCE"

                claim_contexts.append(
                    FactSafeClaimContext(
                        claim_id=cid,
                        normalized_claim=norm_text,
                        claim_type=ctype_str,
                        polarity=pol_str,
                        attribution=attr,
                        support_span=span_text,
                        grounding_verdict=verdict_str,
                        evidence_relation=rel_str,
                        adjudication_mode=adj_mode,
                        claim_provenance="REAL",
                        research_provenance=res_prov,
                        grounding_provenance=gr_prov,
                        source_required=getattr(c, "source_required", True),
                        evidence_chunk_ids=chunk_ids
                    )
                )

        return FactSafeTitleContext(
            job_id=job_id,
            video_topic=topic,
            video_title_current=display_title,
            claims=claim_contexts,
            provenance_hashes=provenance_hashes or {},
            generated_at=now_iso
        )
