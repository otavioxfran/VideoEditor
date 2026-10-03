# video_editor/trim/review_queue.py
"""
Human Editorial Review Queue Builder.
Assembles a rigorous human validation queue from an EditorialTrimDoc:
- All system candidates (REMOVE / SHORTEN);
- Top 5 KEEP_STRONG controls by removability_score;
- 3 Random KEEP_STRONG controls (reproducible seed);
- Non-protected persona/humor/analogy units;
- Flags unit_048 with POSSIBLE_LONG_RANGE_CALLBACK for human inspection.
"""

import json
import random
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime

from video_editor.trim.schema import (
    EditorialRecommendation,
    HumanReviewCategory,
    HumanEditorialReviewItem,
    HumanEditorialReviewQueueDoc,
    EditorialTrimDoc
)

logger = logging.getLogger(__name__)


class ReviewQueueBuilder:
    """Builds and serializes human review queues for video jobs."""

    def build_queue(
        self,
        trim_doc: EditorialTrimDoc,
        seed: int = 42,
        review_set_type: str = "BLIND_REVIEW_SET",
        was_blind: bool = True,
        exposure_reason: Optional[str] = None,
        is_valid_ground_truth: bool = True
    ) -> HumanEditorialReviewQueueDoc:
        """Constructs the review queue following strict sampling protocols."""
        assessments = trim_doc.assessments
        u_map = {a.unit_id: a for a in assessments}

        # 1. Mandatory Candidates (all units where recommendation != KEEP_STRONG and != KEEP_PERSONALITY)
        candidate_items: List[HumanEditorialReviewItem] = []
        candidate_ids = set()

        for a in assessments:
            if a.recommendation in [
                EditorialRecommendation.REDUNDANCY_CANDIDATE,
                EditorialRecommendation.COMPRESSION_CANDIDATE,
                EditorialRecommendation.TANGENT_CANDIDATE,
                EditorialRecommendation.REMOVAL_RISK_HIGH
            ]:
                candidate_ids.add(a.unit_id)
                flags = []
                note = None

                # Check for callback candidates from annotations or dependencies
                if "POSSIBLE_LONG_RANGE_CALLBACK" in a.semantic_annotations or any(e.relation.value == "CALLBACK_TO" for e in a.dependencies_outgoing):
                    flags.append("POSSIBLE_LONG_RANGE_CALLBACK")
                    note = "Possível relação de callback com seção anterior da narrativa. Avaliar na revisão humana se deve ser preservado."
                elif a.unit_id == "unit_048" and trim_doc.job_id == "2026-09-26_21-53-36_2026-09-30_235949":
                    flags.append("POSSIBLE_LONG_RANGE_CALLBACK")
                    note = "Possível relação de callback com seção anterior da narrativa. Avaliar na revisão humana se deve ser preservado."

                candidate_items.append(HumanEditorialReviewItem(
                    unit_id=a.unit_id,
                    start_time=a.start_time,
                    end_time=a.end_time,
                    duration=a.duration,
                    text=a.text,
                    chapter_title=a.chapter_title,
                    semantic_role=a.semantic_role,
                    recommendation=a.recommendation,
                    review_category=HumanReviewCategory.CANDIDATE,
                    review_flags=flags,
                    review_note=note,
                    why_remove=a.why_remove,
                    why_keep=a.why_keep,
                    editorial_conflict=a.editorial_conflict,
                    removal_damage=a.removal_damage,
                    dependencies_outgoing=a.dependencies_outgoing,
                    dependencies_incoming=a.dependencies_incoming,
                    core_spans=a.core_spans,
                    optional_spans=a.optional_spans,
                    all_spans=a.all_spans,
                    preview_info=a.preview_info
                ))

        # 2. Control: Top 5 KEEP_STRONG by removability_score
        keep_strongs = [
            a for a in assessments
            if a.recommendation == EditorialRecommendation.KEEP_STRONG
            and a.unit_id not in candidate_ids
        ]
        keep_strongs_sorted = sorted(keep_strongs, key=lambda x: x.removability_score, reverse=True)
        top5_keep = keep_strongs_sorted[:5]
        top5_ids = {a.unit_id for a in top5_keep}

        control_top_items = [
            HumanEditorialReviewItem(
                unit_id=a.unit_id,
                start_time=a.start_time,
                end_time=a.end_time,
                duration=a.duration,
                text=a.text,
                chapter_title=a.chapter_title,
                semantic_role=a.semantic_role,
                recommendation=a.recommendation,
                review_category=HumanReviewCategory.CONTROL_TOP_KEEP,
                review_flags=["CONTROL_TOP_KEEP_SCORE"],
                review_note=f"Controle de calibração: KEEP_STRONG com maior score de removabilidade ({a.removability_score:.3f}).",
                why_remove=a.why_remove,
                why_keep=a.why_keep,
                editorial_conflict=a.editorial_conflict,
                removal_damage=a.removal_damage,
                dependencies_outgoing=a.dependencies_outgoing,
                dependencies_incoming=a.dependencies_incoming,
                core_spans=a.core_spans,
                optional_spans=a.optional_spans,
                all_spans=a.all_spans,
                preview_info=a.preview_info
            )
            for a in top5_keep
        ]

        # 3. Control: 3 Random KEEP_STRONG
        remaining_keeps = [a for a in keep_strongs_sorted[5:]]
        rng = random.Random(seed)
        random3_keeps = rng.sample(remaining_keeps, min(3, len(remaining_keeps)))
        random3_ids = {a.unit_id for a in random3_keeps}

        control_random_items = [
            HumanEditorialReviewItem(
                unit_id=a.unit_id,
                start_time=a.start_time,
                end_time=a.end_time,
                duration=a.duration,
                text=a.text,
                chapter_title=a.chapter_title,
                semantic_role=a.semantic_role,
                recommendation=a.recommendation,
                review_category=HumanReviewCategory.CONTROL_RANDOM_KEEP,
                review_flags=["CONTROL_RANDOM_KEEP"],
                review_note="Controle de amostragem aleatória de blocos preservados.",
                why_remove=a.why_remove,
                why_keep=a.why_keep,
                editorial_conflict=a.editorial_conflict,
                removal_damage=a.removal_damage,
                dependencies_outgoing=a.dependencies_outgoing,
                dependencies_incoming=a.dependencies_incoming,
                core_spans=a.core_spans,
                optional_spans=a.optional_spans,
                all_spans=a.all_spans,
                preview_info=a.preview_info
            )
            for a in random3_keeps
        ]

        # 4. Control: Units with humor / metaphor / analogy / persona not marked as KEEP_PERSONALITY
        persona_control_items = []
        for a in assessments:
            if a.unit_id in candidate_ids or a.unit_id in top5_ids or a.unit_id in random3_ids:
                continue
            dims = a.dimensions
            role_val = a.semantic_role.value if hasattr(a.semantic_role, "value") else str(a.semantic_role)
            if (
                dims.personality_value >= 0.50 or
                dims.humor_payoff >= 0.30 or
                role_val in ["ANALOGY", "METAPHOR", "ANECDOTE"]
            ):
                persona_control_items.append(HumanEditorialReviewItem(
                    unit_id=a.unit_id,
                    start_time=a.start_time,
                    end_time=a.end_time,
                    duration=a.duration,
                    text=a.text,
                    chapter_title=a.chapter_title,
                    semantic_role=a.semantic_role,
                    recommendation=a.recommendation,
                    review_category=HumanReviewCategory.CONTROL_PERSONA_NON_PROTECTED,
                    review_flags=["CONTROL_PERSONA_NON_PROTECTED"],
                    review_note=(
                        f"Controle de voz/persona: unidade com humor ({dims.humor_payoff:.2f}) "
                        f"ou traço de persona ({dims.personality_value:.2f}) não marcada como KEEP_PERSONALITY."
                    ),
                    why_remove=a.why_remove,
                    why_keep=a.why_keep,
                    editorial_conflict=a.editorial_conflict,
                    removal_damage=a.removal_damage,
                    dependencies_outgoing=a.dependencies_outgoing,
                    dependencies_incoming=a.dependencies_incoming,
                    core_spans=a.core_spans,
                    optional_spans=a.optional_spans,
                    all_spans=a.all_spans,
                    preview_info=a.preview_info
                ))

        all_queue_items = (
            candidate_items +
            control_top_items +
            control_random_items +
            persona_control_items
        )

        # Sort queue by timeline (start_time) for a natural, chronological review experience
        all_queue_items.sort(key=lambda x: x.start_time)

        queue_doc = HumanEditorialReviewQueueDoc(
            job_id=trim_doc.job_id,
            generated_at=datetime.now().isoformat(),
            total_items=len(all_queue_items),
            candidate_count=len(candidate_items),
            control_count=len(control_top_items) + len(control_random_items) + len(persona_control_items),
            review_set_type=review_set_type,
            was_blind=was_blind,
            exposure_reason=exposure_reason,
            is_valid_ground_truth=is_valid_ground_truth,
            items=all_queue_items
        )

        return queue_doc

    def save_queue(self, queue_doc: HumanEditorialReviewQueueDoc, job_dir: Path) -> Path:
        """Persists the queue doc to analysis/human_review_queue.json."""
        out_path = job_dir / "analysis" / "human_review_queue.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(queue_doc.model_dump_json(indent=2))
        logger.info(f"Persisted review queue to {out_path} ({queue_doc.total_items} items)")
        return out_path
