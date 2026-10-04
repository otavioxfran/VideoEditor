import json
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from video_editor.title.schema import TitleCandidate, TitleGenerationBatch, TitleEngineResult
from video_editor.title.creative_generator import CreativeGenerator
from video_editor.title.evaluator import TitleEvaluator
from video_editor.title.pairwise_ranker import PairwiseCreativeRanker
from video_editor.title.cluster import SemanticClusterer
from video_editor.brain.schema import VideoContextDoc, ProvenanceMeta
from video_editor.brain.cache import compute_sha256
from video_editor.brain.filename_guard import is_semantically_empty_filename
from video_editor.core.llm.provider import LLMProvider
from video_editor.core.llm.factory import get_llm_provider
from video_editor.grounding.schema import ClaimItem

logger = logging.getLogger(__name__)

PROMPT_VERSION = "title_v2.2.0"
SCHEMA_VERSION = "2.2.0"

class TitleGeneratorV2:
    """
    Coordinates the multi-stage Title Engine:
    1. CreativeGenerator: produces 25-30 raw, audacious titles in Otávio's voice.
    2. Hard Gates (TitleEvaluator): flags unverified/contradicted premises, leaks, cliches.
    3. CreativeSafetyRewriter: rescues REWRITE_REQUIRED into punchy safe alternatives.
    4. PairwiseCreativeRanker: cheap heuristic pre-ranking -> Top 10 -> Pairwise Tournament -> strictly normalized relative_rank_score.
    5. SemanticClusterer: selects top 5 diverse options with conceptual and lexical diversity.
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider or get_llm_provider()
        self.creative_generator = CreativeGenerator(provider=self.provider)
        self.evaluator = TitleEvaluator(provider=self.provider)
        self.ranker = PairwiseCreativeRanker(provider=self.provider)
        self.clusterer = SemanticClusterer()

    def generate_titles(
        self,
        video_context: VideoContextDoc,
        source_filename: str,
        claims: Optional[List[Any]] = None,
        factsafe_context: Optional[Any] = None
    ) -> TitleEngineResult:
        now_iso = datetime.now(timezone.utc).isoformat()
        provenance = ProvenanceMeta(
            provider=getattr(self.provider, "provider", "llm"),
            model=self.provider.model_name,
            prompt_version=PROMPT_VERSION,
            schema_version=SCHEMA_VERSION,
            input_hash="",
            transcript_hash=video_context.provenance.transcript_hash if video_context.provenance else "",
            persona_hash=video_context.provenance.persona_hash if video_context.provenance else "",
            generated_at=now_iso
        )

        # Quality Gate: Only generate titles when context is LLM_VERIFIED and valid
        if video_context.context_quality != "LLM_VERIFIED" or is_semantically_empty_filename(video_context.actual_topic):
            logger.warning(
                f"VideoContext quality is '{video_context.context_quality}' (topic: '{video_context.actual_topic}'). "
                "Refusing to generate speculative titles in fallback mode. Returning empty title list."
            )
            return TitleEngineResult(
                provenance=provenance,
                display_title="",
                selected_titles=[],
                all_generated_count=0
            )

        # 1. Generate 25-30 Raw Creative Titles in Persona
        logger.info("Generating 25-30 raw creative titles in Otávio persona...")
        display_title, raw_candidates = self.creative_generator.generate_raw_titles(
            video_context=video_context,
            target_count=30
        )

        effective_claims = factsafe_context.claims if (factsafe_context and hasattr(factsafe_context, "claims")) else claims
        job_id = getattr(factsafe_context, "job_id", "") if factsafe_context else ""
        job_inputs = {
            "claims": effective_claims or [],
            "video_context": video_context,
            "grounding_results": getattr(factsafe_context, "grounding_results", []) if factsafe_context else [],
            "transcript": getattr(factsafe_context, "transcript_text", "") or ""
        }

        # 2. Hard Gates: Evaluate, Analyze Implications, Gate and Rewrite
        accepted = self.evaluator.filter_batch(
            raw_candidates,
            source_filename=source_filename,
            claims=effective_claims,
            job_inputs=job_inputs,
            job_id=job_id
        )
        rewrite_metrics = self.evaluator.last_rewrite_metrics

        # 3. Relative Ranking: Pre-Ranking -> Top 10 -> Pairwise Tournament
        ranked_pool, all_pre_ranked, comparisons = self.ranker.rank_candidates(
            accepted,
            video_context=video_context,
            top_pool_size=10
        )

        # 4. Deduplicate and select top 5 diverse titles
        pool_for_clustering = ranked_pool if ranked_pool else accepted
        selected = self.clusterer.select_diverse_top_n(pool_for_clustering, n=5)

        logger.info(f"TitleEngineV2 selected {len(selected)} final titles out of {len(raw_candidates)} generated.")
        return TitleEngineResult(
            provenance=provenance,
            display_title=display_title,
            selected_titles=selected,
            top_10_pre_ranked=all_pre_ranked[:10],
            pairwise_comparisons=comparisons,
            all_generated_count=len(raw_candidates),
            rewrite_metrics=rewrite_metrics
        )
