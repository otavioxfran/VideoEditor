import pytest
from pathlib import Path
from video_editor.evaluation.schema import DatasetSplit, HumanDecisionType, GoldItem
from video_editor.evaluation.gold_dataset import get_video_split, load_gold_dataset, build_gold_dataset_from_feedback_history
from video_editor.evaluation.metrics import compute_metrics

def test_video_split_isolation():
    # Strict video-level isolation: videos must map deterministically without leakage
    split_cal = get_video_split("2026-09-26 23-02-28.mp4")
    assert split_cal == DatasetSplit.CALIBRATION

    split_val = get_video_split("2026-09-26 22-22-22.mp4")
    assert split_val == DatasetSplit.VALIDATION

    split_holdout = get_video_split("2026-09-26 21-22-22.mp4")
    assert split_holdout == DatasetSplit.HOLDOUT

def test_gold_dataset_loading(tmp_path):
    # Test compilation and loading of GoldItem records
    sample_item = GoldItem(
        item_id="GOLD_TEST_001",
        video_id="2026-09-26 23-02-28.mp4",
        split=DatasetSplit.CALIBRATION,
        start_time=10.0,
        end_time=15.0,
        duration=5.0,
        transcript="[SILÊNCIO 5.0s]",
        target_type="SILENCE",
        suggested_action="COMPRESS",
        suggested_category="SILENCE_COMPRESSION_CANDIDATE",
        human_action=HumanDecisionType.COMPRESS,
        editor_notes="Compressão aprovada",
        created_at="2026-10-01T10:00:00Z"
    )

    out_file = tmp_path / "test_gold.jsonl"
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(sample_item.model_dump_json() + "\n")

    loaded = load_gold_dataset(out_file)
    assert len(loaded) == 1
    assert loaded[0].item_id == "GOLD_TEST_001"
    assert loaded[0].split == DatasetSplit.CALIBRATION
    assert loaded[0].human_action == HumanDecisionType.COMPRESS

def test_metrics_calculation():
    items = [
        # True auto cut
        GoldItem(
            item_id="G1", video_id="v1", split=DatasetSplit.CALIBRATION,
            start_time=0.0, end_time=2.0, duration=2.0, transcript="erro",
            target_type="RETAKE", suggested_action="CUT", suggested_category="RETAKE_PREFIX",
            human_action=HumanDecisionType.CUT, created_at="now"
        ),
        # False auto cut (human said KEEP)
        GoldItem(
            item_id="G2", video_id="v1", split=DatasetSplit.CALIBRATION,
            start_time=5.0, end_time=7.0, duration=2.0, transcript="pausa reflexiva",
            target_type="SILENCE", suggested_action="COMPRESS", suggested_category="SILENCE_COMPRESSION_CANDIDATE",
            human_action=HumanDecisionType.CREATIVE_PAUSE, created_at="now"
        ),
        # Risk flag dismissed by editor
        GoldItem(
            item_id="G3", video_id="v1", split=DatasetSplit.CALIBRATION,
            start_time=10.0, end_time=12.0, duration=2.0, transcript="isso foi golpe de mestre",
            target_type="RISK_FLAG", suggested_action="KEEP", suggested_category="LEGAL_REVIEW",
            human_action=HumanDecisionType.FLAG_DISMISSED, created_at="now"
        )
    ]

    report = compute_metrics(items, split=DatasetSplit.CALIBRATION)
    assert report.total_items == 3
    # Suggested cuts: G1, G2 (2 items). Accepted: G1 (1 item). Precision = 1/2 = 0.50
    assert report.auto_cut_precision == 0.50
    # Creative pauses: G2 (1 item). Cut suggested: G2 (1 item). False cut rate = 1/1 = 1.0
    assert report.creative_pause_false_cut_rate == 1.0
    # Risk flags: G3 (1 item). Dismissed: G3 (1 item). FPR = 1.0
    assert report.risk_false_positive_rate == 1.0
