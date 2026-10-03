# video_editor/trim/evaluation_metrics.py
"""
Editorial Metrics Evaluator for Editorial Trim V1.1.
Strictly requires human decisions before calculating evaluation metrics:
- candidate_precision: proportion of system-suggested REMOVE/SHORTEN candidates accepted by human.
- keep_precision: proportion of control KEEP_STRONG units that human agreed to KEEP.
- personality_miss_rate: proportion of candidates kept by human specifically for authorial persona/humor
  that PersonalityGuardian failed to protect.
- shorten_quality: proportion of optional_spans accepted without needing boundary adjustment.
"""

from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

from video_editor.trim.schema import (
    HumanEditorialReviewQueueDoc,
    HumanReviewCategory,
    EditorialRecommendation
)


class EditorialMetricsResult(BaseModel):
    """Result of human editorial validation metrics."""
    job_id: str
    total_queue_items: int
    total_reviewed: int
    candidate_precision: Optional[float] = None
    keep_precision: Optional[float] = None
    personality_miss_rate: Optional[float] = None
    shorten_quality: Optional[float] = None
    candidate_details: Dict[str, Any] = Field(default_factory=dict)
    control_details: Dict[str, Any] = Field(default_factory=dict)
    summary_text: str = ""


class EditorialMetricsEvaluator:
    """Evaluates human review feedback against system recommendations."""

    def compute_metrics(
        self,
        queue_doc: HumanEditorialReviewQueueDoc,
        human_decisions: Dict[str, Dict[str, Any]]
    ) -> EditorialMetricsResult:
        """
        Calculates metrics.
        Raises ValueError if no human reviews have been provided.
        """
        if not human_decisions:
            raise ValueError(
                "HUMAN_REVIEW_REQUIRED: As métricas editoriais só podem ser calculadas após a validação humana dos itens."
            )

        items_map = {item.unit_id: item for item in queue_doc.items}

        # 1. Candidate Precision: dos REMOVE/SHORTEN sugeridos, quantos o humano aceitou?
        candidate_total = 0
        candidate_accepted = 0
        candidate_results = {}

        for item in queue_doc.items:
            if item.review_category == HumanReviewCategory.CANDIDATE:
                uid = item.unit_id
                dec_info = human_decisions.get(uid)
                if not dec_info:
                    continue

                decision = dec_info.get("decision", "").upper()
                if not decision or decision == "UNSURE":
                    continue

                candidate_total += 1
                rec = item.recommendation

                accepted = False
                if rec == EditorialRecommendation.COMPRESSION_CANDIDATE:
                    accepted = (decision in ["SHORTEN", "REMOVE"])
                else:
                    # REDUNDANCY_CANDIDATE, TANGENT_CANDIDATE, etc.
                    accepted = (decision in ["REMOVE", "SHORTEN"])

                if accepted:
                    candidate_accepted += 1

                candidate_results[uid] = {
                    "recommendation": rec.value,
                    "human_decision": decision,
                    "accepted": accepted,
                    "notes": dec_info.get("notes", "")
                }

        cand_prec = (candidate_accepted / candidate_total) if candidate_total > 0 else None

        # 2. Keep Precision: dos KEEP_STRONG de controle, quantos o humano realmente quis manter?
        control_total = 0
        control_kept = 0
        control_results = {}

        for item in queue_doc.items:
            if item.review_category in [
                HumanReviewCategory.CONTROL_TOP_KEEP,
                HumanReviewCategory.CONTROL_RANDOM_KEEP
            ]:
                uid = item.unit_id
                dec_info = human_decisions.get(uid)
                if not dec_info:
                    continue

                decision = dec_info.get("decision", "").upper()
                if not decision or decision == "UNSURE":
                    continue

                control_total += 1
                kept = (decision == "KEEP")
                if kept:
                    control_kept += 1

                control_results[uid] = {
                    "category": item.review_category.value,
                    "human_decision": decision,
                    "kept": kept
                }

        kp_prec = (control_kept / control_total) if control_total > 0 else None

        # 3. Personality Miss Rate: quantos candidatos o humano manteve por personalidade não protegida?
        # Avalia candidatos ou controles de persona onde o humano escolheu KEEP e mencionou persona/humor
        kept_for_personality = 0
        total_candidates_kept = 0

        for uid, c_res in candidate_results.items():
            if c_res["human_decision"] == "KEEP":
                total_candidates_kept += 1
                notes = (c_res.get("notes") or "").lower()
                # Also check persona controls where decision is KEEP
                item = items_map.get(uid)
                if any(w in notes for w in ["persona", "humor", "piada", "tom", "voz", "autoral"]) or (
                    item and item.dimensions.personality_value >= 0.40
                ):
                    kept_for_personality += 1

        pers_miss_rate = (kept_for_personality / total_candidates_kept) if total_candidates_kept > 0 else 0.0

        # 4. Shorten Quality: quantos optional_spans foram aceitos sem alterar seus limites?
        # A métrica shorten_quality deve contar como sucesso exato somente: SHORTEN_AS_SUGGESTED
        shorten_total = 0
        shorten_exact = 0

        for uid, c_res in candidate_results.items():
            if c_res["human_decision"] == "SHORTEN":
                shorten_total += 1
                dec_info = human_decisions.get(uid, {})
                mode = (dec_info.get("decision_mode") or "").upper()
                had_custom_cuts = bool(
                    dec_info.get("custom_skip_intervals") or
                    dec_info.get("adjusted_spans") or
                    dec_info.get("human_remove_ranges") or
                    dec_info.get("human_keep_ranges")
                )
                if mode == "SHORTEN_AS_SUGGESTED" or (mode != "SHORTEN_ADJUST" and not had_custom_cuts):
                    shorten_exact += 1

        sh_quality = (shorten_exact / shorten_total) if shorten_total > 0 else None

        summary_lines = [
            f"Resultados de Avaliação Humana - Job {queue_doc.job_id}:",
            f"- candidate_precision: {cand_prec:.1%}" if cand_prec is not None else "- candidate_precision: N/A",
            f"- keep_precision: {kp_prec:.1%}" if kp_prec is not None else "- keep_precision: N/A",
            f"- personality_miss_rate: {pers_miss_rate:.1%}" if pers_miss_rate is not None else "- personality_miss_rate: N/A",
            f"- shorten_quality: {sh_quality:.1%}" if sh_quality is not None else "- shorten_quality: N/A",
        ]

        return EditorialMetricsResult(
            job_id=queue_doc.job_id,
            total_queue_items=queue_doc.total_items,
            total_reviewed=candidate_total + control_total,
            candidate_precision=round(cand_prec, 3) if cand_prec is not None else None,
            keep_precision=round(kp_prec, 3) if kp_prec is not None else None,
            personality_miss_rate=round(pers_miss_rate, 3) if pers_miss_rate is not None else None,
            shorten_quality=round(sh_quality, 3) if sh_quality is not None else None,
            candidate_details=candidate_results,
            control_details=control_results,
            summary_text="\n".join(summary_lines)
        )
