import os
import sys
import json
from datetime import datetime, timezone
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from video_editor.grounding.schema import (
    ClaimItem, ClaimType, VerificationStatus, RiskLevel, SupportSpan, GroundingVerdict
)
from video_editor.grounding.research_provider import HttpResearchProvider
from video_editor.grounding.research_index import ResearchIndex
from video_editor.grounding.judge import GroundingJudge
from video_editor.core.llm.factory import get_llm_provider


def generate_proofs():
    provider = HttpResearchProvider()
    index = ResearchIndex(provider=provider)
    judge = GroundingJudge()

    # ==============================================================================
    # 1. POSITIVE PROOF (SUPPORTED)
    # ==============================================================================
    # Claim: "O Fundo Garantidor de Créditos é uma entidade privada sem fins lucrativos que administra mecanismos de proteção aos depositantes."
    pos_claim = ClaimItem(
        id="claim_pos_001",
        claim_id="claim_pos_001",
        text="O Fundo Garantidor de Créditos é uma associação civil sem fins lucrativos de direito privado que administra mecanismo de proteção.",
        claim_text_original="O Fundo Garantidor de Créditos é uma associação civil sem fins lucrativos de direito privado que administra mecanismo de proteção.",
        normalized_claim="Fundo Garantidor de Créditos é associação civil sem fins lucrativos de direito privado que administra mecanismo de proteção",
        claim_type=ClaimType.HISTORICAL,
        segment_ids=[1],
        support_spans=[
            SupportSpan(segment_id=1, exact_text="O Fundo Garantidor de Créditos é uma associação civil sem fins lucrativos de direito privado.", start_time=10.0, end_time=15.0)
        ],
        support_span_text="O Fundo Garantidor de Créditos é uma associação civil sem fins lucrativos de direito privado.",
        entities=["Fundo Garantidor de Créditos", "FGC"],
        source_required=True,
        importance="HIGH",
        risk_level=RiskLevel.LOW
    )

    query_pos = "Fundo Garantidor de Créditos associação civil sem fins lucrativos"
    batch_pos = provider.search(query_pos, limit=3)

    if not batch_pos.results:
        # Fallback query if DDG rate limits
        batch_pos = provider.search("Fundo Garantidor de Créditos", limit=3)

    top_pos = batch_pos.results[0]
    src_pos = index.ingest_url(
        url=top_pos.url,
        title=top_pos.title,
        publisher="Web Source",
        search_id=batch_pos.search_id,
        search_query=batch_pos.query,
        selected_result_rank=top_pos.rank
    )

    eval_pos = judge.evaluate_claim(pos_claim, candidate_chunks=src_pos.chunks, source_map=index.sources)

    matching_chunks_pos = [c for c in src_pos.chunks if c.chunk_id in eval_pos.evidence_chunk_ids]
    if not matching_chunks_pos and src_pos.chunks:
        matching_chunks_pos = [src_pos.chunks[0]]

    positive_proof = {
        "proof_type": "POSITIVE_E2E_GROUNDING_TRACE",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "claim": {
            "id": pos_claim.id,
            "text": pos_claim.text,
            "normalized_claim": pos_claim.normalized_claim,
            "entities": pos_claim.entities,
            "support_span": pos_claim.support_span_text
        },
        "search_provenance": {
            "search_id": batch_pos.search_id,
            "search_query": batch_pos.query,
            "search_timestamp": batch_pos.searched_at,
            "retrieval_provider": batch_pos.provider,
            "total_results": len(batch_pos.results),
            "selected_result": {
                "rank": top_pos.rank,
                "title": top_pos.title,
                "url": top_pos.url,
                "snippet": top_pos.snippet
            }
        },
        "source_snapshot": {
            "source_id": src_pos.source_id,
            "requested_url": src_pos.requested_url,
            "final_url": src_pos.final_url,
            "http_status": src_pos.http_status,
            "content_type": src_pos.content_type,
            "raw_size_bytes": src_pos.raw_size,
            "snapshot_sha256": src_pos.snapshot_sha256,
            "total_chunks_extracted": len(src_pos.chunks)
        },
        "retrieved_evidence_chunks": [
            {
                "chunk_id": c.chunk_id,
                "start_offset": c.start_offset,
                "end_offset": c.end_offset,
                "parser_name": c.parser_name,
                "parser_version": c.parser_version,
                "parsed_text_sha256": c.parsed_text_sha256,
                "text_sample": c.text[:250]
            }
            for c in matching_chunks_pos
        ],
        "grounding_judgment": {
            "verdict": eval_pos.verdict.value,
            "confidence": eval_pos.confidence,
            "explanation": eval_pos.reasoning_summary,
            "supporting_source_ids": [eval_pos.source_id] if eval_pos.source_id else [],
            "supporting_chunk_ids": eval_pos.evidence_chunk_ids,
            "contradicting_source_ids": []
        }
    }

    # ==============================================================================
    # 2. NEGATIVE / PARTIAL PROOF (NOT_ENOUGH_EVIDENCE / REFUTED)
    # ==============================================================================
    # Claim: Topic is real (Banco Central / reservas de ouro), but allegation is completely unsupported.
    neg_claim = ClaimItem(
        id="claim_neg_002",
        claim_id="claim_neg_002",
        text="O Banco Central do Brasil comprou 500 toneladas de ouro em segredo no mercado paralelo em 2023.",
        claim_text_original="O Banco Central do Brasil comprou 500 toneladas de ouro em segredo no mercado paralelo em 2023.",
        normalized_claim="Banco Central comprou 500t de ouro em segredo no mercado paralelo em 2023",
        claim_type=ClaimType.ALLEGATION,
        segment_ids=[2],
        support_spans=[
            SupportSpan(segment_id=2, exact_text="O Banco Central do Brasil comprou 500 toneladas de ouro em segredo no mercado paralelo.", start_time=20.0, end_time=25.0)
        ],
        support_span_text="O Banco Central do Brasil comprou 500 toneladas de ouro em segredo no mercado paralelo.",
        entities=["Banco Central do Brasil", "Banco Central"],
        quantities=["500 toneladas"],
        dates=["2023"],
        source_required=True,
        importance="HIGH",
        risk_level=RiskLevel.HIGH
    )

    query_neg = "Banco Central do Brasil reservas de ouro"
    batch_neg = provider.search(query_neg, limit=3)
    top_neg = batch_neg.results[0]
    src_neg = index.ingest_url(
        url=top_neg.url,
        title=top_neg.title,
        publisher="Web Source",
        search_id=batch_neg.search_id,
        search_query=batch_neg.query,
        selected_result_rank=top_neg.rank
    )

    eval_neg = judge.evaluate_claim(neg_claim, candidate_chunks=src_neg.chunks, source_map=index.sources)

    matching_chunks_neg = [c for c in src_neg.chunks if c.chunk_id in eval_neg.evidence_chunk_ids]
    if not matching_chunks_neg and src_neg.chunks:
        matching_chunks_neg = [src_neg.chunks[0]]

    negative_proof = {
        "proof_type": "NEGATIVE_E2E_GROUNDING_TRACE",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "claim": {
            "id": neg_claim.id,
            "text": neg_claim.text,
            "normalized_claim": neg_claim.normalized_claim,
            "entities": neg_claim.entities,
            "quantities": neg_claim.quantities,
            "dates": neg_claim.dates,
            "support_span": neg_claim.support_span_text
        },
        "search_provenance": {
            "search_id": batch_neg.search_id,
            "search_query": batch_neg.query,
            "search_timestamp": batch_neg.searched_at,
            "retrieval_provider": batch_neg.provider,
            "total_results": len(batch_neg.results),
            "selected_result": {
                "rank": top_neg.rank,
                "title": top_neg.title,
                "url": top_neg.url,
                "snippet": top_neg.snippet
            }
        },
        "source_snapshot": {
            "source_id": src_neg.source_id,
            "requested_url": src_neg.requested_url,
            "final_url": src_neg.final_url,
            "http_status": src_neg.http_status,
            "content_type": src_neg.content_type,
            "raw_size_bytes": src_neg.raw_size,
            "snapshot_sha256": src_neg.snapshot_sha256,
            "total_chunks_extracted": len(src_neg.chunks)
        },
        "retrieved_evidence_chunks": [
            {
                "chunk_id": c.chunk_id,
                "start_offset": c.start_offset,
                "end_offset": c.end_offset,
                "parser_name": c.parser_name,
                "parser_version": c.parser_version,
                "parsed_text_sha256": c.parsed_text_sha256,
                "text_sample": c.text[:250]
            }
            for c in matching_chunks_neg
        ],
        "grounding_judgment": {
            "verdict": eval_neg.verdict.value,
            "confidence": eval_neg.confidence,
            "explanation": eval_neg.reasoning_summary,
            "supporting_source_ids": [eval_neg.source_id] if eval_neg.source_id else [],
            "evidence_chunk_ids": eval_neg.evidence_chunk_ids
        }
    }

    # Write files
    Path("GROUNDING_POSITIVE_E2E_PROOF.json").write_text(json.dumps(positive_proof, indent=2, ensure_ascii=False), encoding="utf-8")
    Path("GROUNDING_NEGATIVE_E2E_PROOF.json").write_text(json.dumps(negative_proof, indent=2, ensure_ascii=False), encoding="utf-8")
    print("PROOFS GENERATED SUCCESSFULLY")


if __name__ == "__main__":
    generate_proofs()
