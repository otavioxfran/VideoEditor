"""
Challenger Semantic Clusterer & Diversity Controller for Round 2.
Phase 1E.2 Calibration.

Enforces:
1. CALIB_03: Template Fatigue Diversity Control (Max 1 per lexical template family in shortlist)
2. Lexical and Semantic Jaccard distance
3. Angle framing diversity
"""
import logging
from typing import List, Set
from video_editor.title.schema import TitleCandidate
from video_editor.title.cluster import get_title_content_words, jaccard_similarity
from video_editor.title.challenger.features import (
    identify_template_family,
    compute_calibrated_challenger_score
)

logger = logging.getLogger(__name__)


def compute_challenger_priority_score(cand: TitleCandidate, topic: str = "") -> float:
    """
    Ranks factually safe titles prioritizing calibrated editorial features:
    Human tension, curiosity gap, contradiction clarity, and spoken cadence.
    Zero cluster-label bonus.
    """
    # Base heuristic priority
    base = (
        0.30 * cand.persona_fit_score +
        0.20 * cand.contradiction_score +
        0.20 * cand.curiosity_score +
        0.15 * cand.oral_naturalness_score +
        0.15 * cand.specificity_score -
        0.20 * cand.cliche_score -
        0.20 * cand.genericness_score
    )
    base = min(1.0, max(0.0, base))
    calibrated_score, _, _, _, _ = compute_calibrated_challenger_score(cand.title, base, topic=topic)
    return calibrated_score


class ChallengerClusterer:
    """
    Clusterer for Challenger R2.
    Implements template fatigue diversity control:
    No template family may appear more than ONCE in the final shortlist of 5.
    """

    def select_diverse_top_n(
        self,
        candidates: List[TitleCandidate],
        n: int = 5,
        max_similarity_threshold: float = 0.45,
        topic: str = ""
    ) -> List[TitleCandidate]:
        if not candidates:
            return []

        # Sort candidates descending by Challenger Calibrated Priority Score
        def sort_key(c: TitleCandidate):
            # Prefer tournament score if available, adjusted by calibration features
            base = c.relative_rank_score if c.relative_rank_score > 0.0 else c.persona_fit_score
            score, _, _, _, _ = compute_calibrated_challenger_score(c.title, base, topic=topic)
            return score

        sorted_candidates = sorted(candidates, key=sort_key, reverse=True)

        selected: List[TitleCandidate] = []
        selected_wordsets: List[Set[str]] = []
        selected_template_families: Set[str] = set()

        # Pass 1: Strict Jaccard similarity + Strict Template Family uniqueness
        for cand in sorted_candidates:
            cand_words = get_title_content_words(cand.title)
            t_family = identify_template_family(cand.title)

            # Template fatigue check (CALIB_03): Max 1 per family unless family is UNIQUE
            if t_family != "UNIQUE" and t_family in selected_template_families:
                logger.debug(f"Rejecting candidate '{cand.title}' due to template fatigue in family '{t_family}'")
                continue

            # Jaccard lexical overlap check
            is_lexical_duplicate = False
            for existing_words in selected_wordsets:
                sim = jaccard_similarity(cand_words, existing_words)
                if sim >= max_similarity_threshold:
                    is_lexical_duplicate = True
                    break

            if not is_lexical_duplicate:
                selected.append(cand)
                selected_wordsets.append(cand_words)
                if t_family != "UNIQUE":
                    selected_template_families.add(t_family)
                if len(selected) >= n:
                    break

        # Pass 2: Relax Jaccard threshold but still preserve template uniqueness if possible
        if len(selected) < n:
            for cand in sorted_candidates:
                if cand in selected:
                    continue
                t_family = identify_template_family(cand.title)
                if t_family != "UNIQUE" and t_family in selected_template_families:
                    continue
                selected.append(cand)
                if t_family != "UNIQUE":
                    selected_template_families.add(t_family)
                if len(selected) >= n:
                    break

        # Pass 3: Ultimate fallback to reach n if pool is exhausted
        if len(selected) < n:
            for cand in sorted_candidates:
                if cand not in selected:
                    selected.append(cand)
                    if len(selected) >= n:
                        break

        return selected
