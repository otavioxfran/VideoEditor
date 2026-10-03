import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import logging
from video_editor.core.llm.resource_manager import get_llm_resource_manager
from video_editor.core.llm.factory import get_llm_provider
from video_editor.grounding.schema import ClaimType, VerificationStatus, GroundingVerdict
from video_editor.grounding.research_index import ResearchIndex
from video_editor.grounding.claim_ledger import ClaimLedgerManager
from video_editor.brain.context_extractor import VideoBrainExtractor
from video_editor.title.engine import TitleEngineV2

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("GroundingPipeline")

def main():
    job_id = "2026-09-26_21-22-22_2026-10-01_000634"
    job_dir = Path("jobs") / job_id
    if not job_dir.exists():
        raise FileNotFoundError(f"Job {job_dir} not found!")

    transcript_path = job_dir / "transcript" / "transcript.json"
    with open(transcript_path, "r", encoding="utf-8") as f:
        segments = json.load(f)

    logger.info(f"Loaded {len(segments)} segments from {transcript_path}")

    rm = get_llm_resource_manager()
    logger.info("Acquiring LLM ResourceManager session...")

    with rm.session(task_name=f"Grounding Pipeline Job {job_id}"):
        provider = get_llm_provider()
        logger.info(f"Using provider {provider.model_name} (available: {provider.is_available()})")

        # 1. Initialize Research Index
        research_dir = job_dir / "research"
        index = ResearchIndex(research_dir=research_dir)
        index.save_to_directory(research_dir)
        logger.info(f"Indexed {len(index.sources)} sources and {len(index.chunks)} chunks in ResearchIndex.")

        # 2. Extract and Ground Claims
        ledger_mgr = ClaimLedgerManager(provider=provider, research_index=index)
        logger.info("Extracting claims from transcript...")
        claims = ledger_mgr.extract_claims(segments)
        logger.info(f"Extracted {len(claims)} candidate claims.")

        logger.info("Grounding claims against ResearchIndex...")
        grounded_claims = ledger_mgr.ground_all_claims(claims, research_index=index)
        claims_file = ledger_mgr.save_ledger(grounded_claims, job_dir=job_dir, job_id=job_id)
        logger.info(f"Saved claims ledger to {claims_file}")

        # 3. Update VideoBrain Context
        logger.info("Extracting VideoBrain context with factual attribution...")
        brain_extractor = VideoBrainExtractor(provider=provider)
        context_doc = brain_extractor.extract_context(
            segments=segments,
            source_filename="2026-09-26 21-22-22.mp4",
            job_dir=job_dir,
            force_refresh=True
        )
        logger.info(f"VideoBrain context updated: topic='{context_doc.actual_topic}', thesis='{context_doc.main_thesis.text}'")

        # 4. Generate Titles with Factual Safety Gate
        logger.info("Executing TitleEngineV2 with Factual Safety Gate...")
        title_engine = TitleEngineV2(provider=provider)
        title_result = title_engine.process_and_save(
            video_context=context_doc,
            source_filename="2026-09-26 21-22-22.mp4",
            job_dir=job_dir,
            claims=grounded_claims
        )
        logger.info(f"Selected {len(title_result.selected_titles)} titles after Factual Safety Gate filtering.")

    # 5. Output Detailed Summary Report
    print("\n" + "=" * 70)
    print(f"RELATÓRIO DE FACTUAL GROUNDING - JOB {job_id}")
    print("=" * 70)

    print(f"\n1. FONTES INDEXADAS ({len(index.sources)} fontes, {len(index.chunks)} chunks):")
    for sid, s in index.sources.items():
        print(f"  - [{sid}] {s.title} ({s.publisher}) | Nível: {s.authority_level}/6 | Tipo: {s.source_type}")

    print(f"\n2. CLAIMS EXTRAÍDOS ({len(grounded_claims)} afirmações):")
    for c in grounded_claims:
        print(f"  • ID: {c.id} | Tipo: {c.claim_type} | Risco: {c.risk_level} | Status: {c.verification_status}")
        print(f"    Texto: \"{c.text}\" ({c.start_time:.1f}s - {c.end_time:.1f}s)")
        print(f"    Normalizado: \"{c.normalized_claim}\"")
        if c.grounding_notes:
            print(f"    Auditoria: {c.grounding_notes}")
        if c.supporting_source_ids:
            print(f"    Fontes de Suporte: {', '.join(c.supporting_source_ids)}")
        if c.contradicting_source_ids:
            print(f"    Fontes Contraditórias: {', '.join(c.contradicting_source_ids)}")
        print()

    # Classification breakdown
    supported = [c for c in grounded_claims if c.verification_status == VerificationStatus.SUPPORTED]
    partially_supported = [c for c in grounded_claims if c.verification_status == VerificationStatus.PARTIALLY_SUPPORTED]
    contradicted = [c for c in grounded_claims if c.verification_status == VerificationStatus.CONTRADICTED]
    unverified = [c for c in grounded_claims if c.verification_status in [VerificationStatus.UNVERIFIED, VerificationStatus.NOT_ENOUGH_EVIDENCE, VerificationStatus.SOURCE_FOUND]]

    print("3. RESUMO POR STATUS:")
    print(f"  - SUPPORTED: {len(supported)}")
    print(f"  - PARTIALLY_SUPPORTED: {len(partially_supported)}")
    print(f"  - CONTRADICTED: {len(contradicted)}")
    print(f"  - SEM EVIDÊNCIA / UNVERIFIED: {len(unverified)}")

    print(f"\n4. NOVA TESE DO VIDEOBRAIN:")
    print(f"  Tipo: {context_doc.main_thesis.type}")
    print(f"  Status de Verificação: {context_doc.main_thesis.verification_status}")
    print(f"  Texto: \"{context_doc.main_thesis.text}\"")
    print(f"  Claims Relacionados: {context_doc.main_thesis.related_claim_ids}")

    print(f"\n5. NOVOS TÍTULOS (APROVADOS PELO FACTUAL SAFETY GATE):")
    for idx, t in enumerate(title_result.selected_titles, 1):
        print(f"  {idx}. [{t.angle}] \"{t.title}\"")
        print(f"     Assertividade: {t.factual_assertiveness:.2f} | Status Gate: {t.grounding_status} | Fit Persona: {t.persona_fit_score:.2f}")

    print("=" * 70 + "\n")

if __name__ == "__main__":
    main()
