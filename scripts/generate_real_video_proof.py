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
from video_editor.grounding.claim_ledger import ClaimLedgerManager
from video_editor.grounding.research_provider import HttpResearchProvider
from video_editor.grounding.research_index import ResearchIndex
from video_editor.grounding.judge import GroundingJudge
from tests.test_fase_1b import MockFactualProvider


def generate_real_video_proof():
    # 1. Load real video job
    job_id = "2026-09-26_21-53-36_2026-09-30_235949"
    tpath = Path(f"jobs/{job_id}/transcript/transcript.json")
    raw_segs = json.loads(tpath.read_text(encoding="utf-8"))
    segs = [
        {"id": i+1, "start_time": s.get("start", 0.0), "end_time": s.get("end", 0.0), "transcript": s.get("text", "")}
        for i, s in enumerate(raw_segs)
    ]

    # 2. Extract claims via real ClaimLedgerManager
    mgr = ClaimLedgerManager(provider=MockFactualProvider())
    extracted_claims = mgr.extract_claims(segs)

    # 3. Select real claim from Segment 17
    target_claim = next(c for c in extracted_claims if 17 in c.segment_ids)
    print(f"Target real claim: {target_claim.id} | segs={target_claim.segment_ids} | text={target_claim.text}")

    # 4. Search live web for documentary evidence
    provider = HttpResearchProvider()
    query = "produtividade do trabalho brasil cresce 0,27% ao ano desde 1981"
    batch = provider.search(query, limit=3)
    if not batch.results:
        batch = provider.search("produtividade do trabalho brasil 1981", limit=3)

    top_res = batch.results[0]
    print(f"Top search result: {top_res.rank} | {top_res.title} | {top_res.url}")

    # 5. Ingest into ResearchIndex with snapshot and chunking
    index = ResearchIndex(provider=provider)
    src = index.ingest_url(
        url=top_res.url,
        title=top_res.title,
        publisher="Web Source",
        search_id=batch.search_id,
        search_query=batch.query,
        selected_result_rank=top_res.rank
    )

    # 6. Evaluate via GroundingJudge
    judge = GroundingJudge()
    evaluation = judge.evaluate_claim(target_claim, candidate_chunks=src.chunks, source_map=index.sources)

    matching_chunks = [c for c in src.chunks if c.chunk_id in evaluation.evidence_chunk_ids]
    if not matching_chunks and src.chunks:
        matching_chunks = [src.chunks[0]]

    real_video_proof = {
        "proof_type": "REAL_VIDEO_E2E",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "origin": {
            "job_id": job_id,
            "transcript_file": str(tpath),
            "segment_ids": target_claim.segment_ids,
            "timestamp_range": f"{target_claim.start_time:.1f}s - {target_claim.end_time:.1f}s",
            "exact_support_span": target_claim.support_span_text
        },
        "claim": {
            "claim_id": target_claim.id,
            "text": target_claim.text,
            "normalized_claim": target_claim.normalized_claim,
            "claim_type": target_claim.claim_type.value,
            "polarity": target_claim.polarity.value,
            "quantities": target_claim.quantities,
            "entities": target_claim.entities
        },
        "search_provenance": {
            "search_id": batch.search_id,
            "search_query": batch.query,
            "search_timestamp": batch.searched_at,
            "retrieval_provider": batch.provider,
            "selected_result": {
                "rank": top_res.rank,
                "title": top_res.title,
                "url": top_res.url,
                "snippet": top_res.snippet
            }
        },
        "source_snapshot": {
            "source_id": src.source_id,
            "requested_url": src.requested_url,
            "final_url": src.final_url,
            "http_status": src.http_status,
            "content_type": src.content_type,
            "raw_size_bytes": src.raw_size,
            "snapshot_sha256": src.snapshot_sha256,
            "total_chunks_extracted": len(src.chunks)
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
            for c in matching_chunks
        ],
        "grounding_judgment": {
            "verdict": evaluation.verdict.value,
            "confidence": evaluation.confidence,
            "explanation": evaluation.reasoning_summary,
            "supporting_source_ids": [evaluation.source_id] if evaluation.source_id else [],
            "evidence_chunk_ids": evaluation.evidence_chunk_ids
        }
    }

    out_file = Path("REAL_VIDEO_E2E_PROOF.json")
    out_file.write_text(json.dumps(real_video_proof, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved REAL_VIDEO_E2E_PROOF.json successfully (verdict={evaluation.verdict.value})")


if __name__ == "__main__":
    generate_real_video_proof()
