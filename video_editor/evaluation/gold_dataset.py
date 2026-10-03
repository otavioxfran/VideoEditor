import os
import json
import glob
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional

from video_editor.evaluation.schema import GoldItem, DatasetSplit, HumanDecisionType

logger = logging.getLogger(__name__)

# Video-level partition mapping (Strictly prevents cross-split data leakage)
VIDEO_SPLIT_MAP: Dict[str, DatasetSplit] = {
    "2026-09-26 23-02-28.mp4": DatasetSplit.CALIBRATION,
    "vorcaro_test_sample.mp4": DatasetSplit.CALIBRATION,
    "2026-09-26 22-22-22.mp4": DatasetSplit.VALIDATION,
    "2026-09-26 22-44-37.mp4": DatasetSplit.VALIDATION,
    "2026-09-26 21-22-22.mp4": DatasetSplit.HOLDOUT,
    "2026-09-26 21-53-36.mp4": DatasetSplit.HOLDOUT,
    "2026-09-26 23-13-07.mp4": DatasetSplit.HOLDOUT,
}

GOLD_DATASET_FILE = Path(__file__).resolve().parent / "gold_dataset.jsonl"


def get_video_split(video_id: str) -> DatasetSplit:
    """Returns the strict dataset split for a given video, defaulting to CALIBRATION."""
    # Normalize filename
    base_name = Path(video_id).name
    return VIDEO_SPLIT_MAP.get(base_name, DatasetSplit.CALIBRATION)


def build_gold_dataset_from_feedback_history(
    jobs_dir: Path,
    output_path: Optional[Path] = None
) -> List[GoldItem]:
    """
    Extracts explicit human review decisions recorded in feedback_history.jsonl files
    across all job directories and structures them into GoldItem records.
    Never uses purely algorithmic decisions as ground truth.
    """
    gold_items: List[GoldItem] = []
    pattern = str(jobs_dir / "*/analysis/feedback_history.jsonl")
    history_files = sorted(glob.glob(pattern))

    item_idx = 1
    for h_file in history_files:
        try:
            with open(h_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    entry = json.loads(line)
                    video_id = entry.get("video_id", "")
                    split = get_video_split(video_id)

                    start_time = float(entry.get("start_time", 0.0))
                    end_time = float(entry.get("end_time", 0.0))
                    duration = max(0.0, round(end_time - start_time, 3))
                    transcript = entry.get("transcript", "").strip()

                    suggested_category = entry.get("suggested_category", "KEEP")
                    suggested_action = entry.get("suggested_action", "KEEP")
                    human_action_raw = entry.get("human_action", "KEEP")

                    # Map target type
                    if "[SILÊNCIO" in transcript or "SILENCE" in suggested_category:
                        target_type = "SILENCE"
                    elif "REVIEW" in suggested_category or "FACT_CHECK" in suggested_category:
                        target_type = "RISK_FLAG"
                    elif "RETAKE" in suggested_category:
                        target_type = "RETAKE"
                    else:
                        target_type = "SEGMENT"

                    # Normalize human action
                    try:
                        human_action = HumanDecisionType(human_action_raw)
                    except ValueError:
                        human_action = HumanDecisionType.KEEP

                    gold_items.append(GoldItem(
                        item_id=f"GOLD_{item_idx:04d}",
                        video_id=video_id,
                        split=split,
                        start_time=start_time,
                        end_time=end_time,
                        duration=duration,
                        transcript=transcript,
                        target_type=target_type,
                        suggested_action=suggested_action,
                        suggested_category=suggested_category,
                        human_action=human_action,
                        editor_notes=entry.get("reason"),
                        created_at=entry.get("created_at", "")
                    ))
                    item_idx += 1
        except Exception as e:
            logger.warning(f"Error parsing feedback history file {h_file}: {e}")

    # Save to jsonl if path specified
    target_out = output_path or GOLD_DATASET_FILE
    target_out.parent.mkdir(parents=True, exist_ok=True)
    with open(target_out, "w", encoding="utf-8") as f:
        for item in gold_items:
            f.write(item.model_dump_json() + "\n")

    logger.info(f"Built gold dataset with {len(gold_items)} items saved to {target_out}.")
    return gold_items


def load_gold_dataset(dataset_file: Optional[Path] = None) -> List[GoldItem]:
    """Loads gold dataset from compiled jsonl file."""
    fpath = dataset_file or GOLD_DATASET_FILE
    if not fpath.exists():
        return []
    items: List[GoldItem] = []
    with open(fpath, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                items.append(GoldItem.model_validate_json(line))
    return items
