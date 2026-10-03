"""
Applies human labels from analysis/human_review_sheet.json to create
the official HUMAN_REVIEW dataset and compute official metrics.
"""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import json
import glob
from video_editor.evaluation.schema import RiskGoldItem, DatasetSplit, LabelSource
from video_editor.evaluation.metrics import compute_risk_metrics
from video_editor.analyzer.base import Flag

def apply_and_evaluate():
    sheet_path = os.path.join("analysis", "human_review_sheet.json")
    if not os.path.exists(sheet_path):
        print(f"[!] Erro: {sheet_path} não encontrado.")
        return

    with open(sheet_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    human_items = []
    pending_count = 0
    unsure_count = 0
    valid_labels = ["CORRECT_FLAG", "WRONG_FLAG", "MISSED_FLAG", "CORRECT_NO_FLAG"]

    for item in data.get("items", []):
        raw_label = (item.get("human_label") or "").strip().upper()

        # 1. UNSURE is explicitly excluded from precision/recall calculations
        if raw_label == "UNSURE":
            unsure_count += 1
            continue

        # 2. Empty or PENDING_REVIEW fields NEVER become HUMAN_REVIEW
        if not raw_label or raw_label in ["PENDING_REVIEW", "NONE"]:
            pending_count += 1
            continue

        if raw_label not in valid_labels:
            continue

        # If human specified categories, use them; otherwise use agent curated
        expected_cats = item.get("human_expected_categories", item.get("agent_curated_categories", []))
        if raw_label in ["WRONG_FLAG", "CORRECT_NO_FLAG"]:
            expected_cats = []

        human_items.append(RiskGoldItem(
            segment_id=item["segment_id"],
            video_id=item["video_id"],
            split=DatasetSplit.HOLDOUT,
            label_source=LabelSource.HUMAN_REVIEW,
            transcript=item["transcript"],
            expected_risk_categories=expected_cats,
            human_notes=item.get("human_notes", "") or f"Revisão humana: {raw_label}"
        ))

    if not human_items:
        print("[i] Governança de Dataset:")
        print(f"    - Nenhum item elegível foi rotulado pelo usuário humano.")
        print(f"    - Itens Pendentes / Vazios: {pending_count} (não convertidos)")
        print(f"    - Itens Marcados como UNSURE: {unsure_count} (excluídos de Precision/Recall)")
        print("    - A execução de apply_human_labels.py NÃO alterou o ground truth.")
        return

    # Load shadow predictions
    predictions = {}
    for path in glob.glob("jobs/*/analysis/risk_v2_shadow.json"):
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        vid = doc["job_id"]
        for f in doc["flags"]:
            sid = f["segment_id"]
            key = (vid, sid)
            if key not in predictions:
                predictions[key] = []
            predictions[key].append(Flag(
                flag_id="SHADOW",
                segment_id=sid,
                start_time=0.0,
                end_time=0.0,
                transcript="",
                category=f["category"],
                risk_level=f["risk_level"],
                reason=f["reason"],
                suggested_action=f["suggested_action"],
                ambiguity_status=f.get("ambiguity_status")
            ))

    report = compute_risk_metrics(human_items, predictions, require_human_review=True)
    print("\n" + "=" * 80)
    print("MÉTRICAS OFICIAIS DE HUMAN GROUND TRUTH (HOLDOUT OUT-OF-SAMPLE):")
    print(f"Total de itens revisados por humano: {len(human_items)}")
    print(f"LEGAL Precision:              {report.format_metric(report.legal_precision, 'precision')}")
    print(f"LEGAL Recall:                 {report.format_metric(report.legal_recall, 'recall')}")
    print(f"FACT_CHECK Precision:         {report.format_metric(report.fact_check_precision, 'precision')}")
    print(f"FACT_CHECK Recall:            {report.format_metric(report.fact_check_recall, 'recall')}")
    print(f"MONETIZATION Precision:       {report.format_metric(report.monetization_precision, 'precision')}")
    print(f"MONETIZATION Recall:          {report.format_metric(report.monetization_recall, 'recall')}")
    print(f"Contagens Ground Truth:       {report.positive_ground_truth_count}")
    print(f"Contagens Predições Modelo:   {report.positive_prediction_count}")
    print("=" * 80)

if __name__ == "__main__":
    apply_and_evaluate()
