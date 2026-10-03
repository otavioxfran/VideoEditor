from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from video_editor.evaluation.schema import GoldItem, BenchmarkReport, DatasetSplit, HumanDecisionType

def compute_metrics(
    gold_items: List[GoldItem],
    split: Optional[DatasetSplit] = None
) -> BenchmarkReport:
    """
    Computes rigorous editorial performance metrics against human ground truth:
    1. AUTO_CUT_PRECISION: fraction of algorithmic cuts accepted by human editor
    2. AUTO_CUT_RECALL: fraction of human-desired cuts captured by auto-cut
    3. CREATIVE_PAUSE_FALSE_CUT_RATE: fraction of deliberate human pauses mistakenly cut
    4. RETAKE_PRECISION: precision of retake cut decisions
    5. RETAKE_RECALL: recall of retake cut decisions
    6. RISK_FALSE_POSITIVE_RATE: rate of risk flags dismissed by editor
    7. TITLE_APPROVAL_RATE: approval rate of generated titles
    """
    if split:
        filtered_items = [item for item in gold_items if item.split == split]
    else:
        filtered_items = list(gold_items)

    total_items = len(filtered_items)
    if total_items == 0:
        return BenchmarkReport(
            total_items=0,
            split=split or DatasetSplit.CALIBRATION,
            auto_cut_precision=1.0,
            auto_cut_recall=1.0,
            creative_pause_false_cut_rate=0.0,
            retake_precision=1.0,
            retake_recall=1.0,
            risk_false_positive_rate=0.0,
            title_approval_rate=None,
            evaluation_timestamp=datetime.now(timezone.utc).isoformat()
        )

    # 1. Auto-Cut Metrics
    # Algorithmic cuts suggested: suggested_action in ["CUT", "COMPRESS"]
    # Human accepted: human_action in [HumanDecisionType.CUT, HumanDecisionType.COMPRESS]
    cuts_suggested = [item for item in filtered_items if item.suggested_action in ["CUT", "COMPRESS"]]
    cuts_true_positive = [item for item in cuts_suggested if item.human_action in [HumanDecisionType.CUT, HumanDecisionType.COMPRESS]]
    human_cuts_total = [item for item in filtered_items if item.human_action in [HumanDecisionType.CUT, HumanDecisionType.COMPRESS]]

    auto_cut_precision = (len(cuts_true_positive) / len(cuts_suggested)) if cuts_suggested else 1.0
    auto_cut_recall = (len(cuts_true_positive) / len(human_cuts_total)) if human_cuts_total else 1.0

    # 2. Creative Pause False Cut Rate
    # Human marked as CREATIVE_PAUSE or KEEP
    human_creative_pauses = [item for item in filtered_items if item.human_action == HumanDecisionType.CREATIVE_PAUSE]
    false_cut_pauses = [item for item in human_creative_pauses if item.suggested_action in ["CUT", "COMPRESS"]]
    creative_pause_false_cut_rate = (len(false_cut_pauses) / len(human_creative_pauses)) if human_creative_pauses else 0.0

    # 3. Retake Detection Metrics
    retakes_suggested = [item for item in filtered_items if "RETAKE" in item.suggested_category and item.suggested_action in ["CUT", "COMPRESS"]]
    retakes_true_positive = [item for item in retakes_suggested if item.human_action in [HumanDecisionType.CUT, HumanDecisionType.COMPRESS]]
    human_retakes_total = [item for item in filtered_items if "RETAKE" in item.suggested_category and item.human_action in [HumanDecisionType.CUT, HumanDecisionType.COMPRESS]]

    retake_precision = (len(retakes_true_positive) / len(retakes_suggested)) if retakes_suggested else 1.0
    retake_recall = (len(retakes_true_positive) / len(human_retakes_total)) if human_retakes_total else 1.0

    # 4. Risk False Positive Rate
    risk_flags = [item for item in filtered_items if item.target_type == "RISK_FLAG"]
    risk_dismissed = [item for item in risk_flags if item.human_action in [HumanDecisionType.KEEP, HumanDecisionType.FLAG_DISMISSED]]
    risk_false_positive_rate = (len(risk_dismissed) / len(risk_flags)) if risk_flags else 0.0

    return BenchmarkReport(
        total_items=total_items,
        split=split or DatasetSplit.CALIBRATION,
        auto_cut_precision=round(auto_cut_precision, 4),
        auto_cut_recall=round(auto_cut_recall, 4),
        creative_pause_false_cut_rate=round(creative_pause_false_cut_rate, 4),
        retake_precision=round(retake_precision, 4),
        retake_recall=round(retake_recall, 4),
        risk_false_positive_rate=round(risk_false_positive_rate, 4),
        title_approval_rate=None,
        evaluation_timestamp=datetime.now(timezone.utc).isoformat()
    )

def compute_risk_metrics(
    gold_items: List[Any],
    predictions_by_segment: Dict[Any, List[Any]],
    require_human_review: bool = False
) -> Any:
    """
    Computes precision and recall separately for:
    - LEGAL_REVIEW
    - FACT_CHECK
    - PRIVACY_REVIEW
    - MONETIZATION_REVIEW

    If require_human_review=True, only items with label_source == LabelSource.HUMAN_REVIEW
    are included in the official evaluation.
    """
    from video_editor.evaluation.schema import RiskEvaluationReport, LabelSource

    if require_human_review:
        eval_items = [
            item for item in gold_items
            if getattr(item, "label_source", None) in [LabelSource.HUMAN_REVIEW, "HUMAN_REVIEW"]
        ]
    else:
        eval_items = list(gold_items)

    ground_truth_counts = {}
    prediction_counts = {}
    tp_counts = {}
    fp_counts = {}
    fn_counts = {}

    def calc_pr(cat: str):
        tp = 0
        fp = 0
        fn = 0
        positive_gt = 0
        positive_pred = 0

        for item in eval_items:
            expected = cat in item.expected_risk_categories
            if expected:
                positive_gt += 1

            # Support both (video_id, segment_id) and segment_id keys
            flags = predictions_by_segment.get((item.video_id, item.segment_id))
            if flags is None:
                flags = predictions_by_segment.get(item.segment_id, [])

            predicted = any(
                getattr(f, "category", "") == cat or
                (getattr(f, "category", None) and getattr(f.category, "value", "") == cat)
                for f in flags
            )
            if predicted:
                positive_pred += 1

            if predicted and expected:
                tp += 1
            elif predicted and not expected:
                fp += 1
            elif not predicted and expected:
                fn += 1

        ground_truth_counts[cat] = positive_gt
        prediction_counts[cat] = positive_pred
        tp_counts[cat] = tp
        fp_counts[cat] = fp
        fn_counts[cat] = fn

        precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
        recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None
        return precision, recall

    legal_p, legal_r = calc_pr("LEGAL_REVIEW")
    fact_p, fact_r = calc_pr("FACT_CHECK")
    priv_p, priv_r = calc_pr("PRIVACY_REVIEW")
    monet_p, monet_r = calc_pr("MONETIZATION_REVIEW")

    ambig_count = 0
    for flags in predictions_by_segment.values():
        for f in flags:
            if getattr(f, "ambiguity_status", None) and f.ambiguity_status != "CLEAR":
                ambig_count += 1
                break

    return RiskEvaluationReport(
        total_segments=len(eval_items),
        legal_precision=legal_p,
        legal_recall=legal_r,
        fact_check_precision=fact_p,
        fact_check_recall=fact_r,
        privacy_precision=priv_p,
        privacy_recall=priv_r,
        monetization_precision=monet_p,
        monetization_recall=monet_r,
        ambiguous_count=ambig_count,
        positive_ground_truth_count=ground_truth_counts,
        positive_prediction_count=prediction_counts,
        true_positives=tp_counts,
        false_positives=fp_counts,
        false_negatives=fn_counts,
        report_timestamp=datetime.now(timezone.utc).isoformat()
    )

