# video_editor/trim/feedback_store.py
"""
Feedback Store for Editorial Trim V1.1.
Records human review decisions in editor_memory/editorial_trim_feedback.jsonl.
Supports Blind Review Mode and precise SHORTEN tracking:
- was_blind: true (saved prior to model rationale reveal)
- decision_mode: SHORTEN_AS_SUGGESTED | SHORTEN_ADJUST | DIRECT
- adjusted_spans / human_remove_ranges
- human_reason: PACING | REDUNDANCY | PERSONALITY | CLARITY | CALLBACK | HUMOR | OTHER
"""

import json
from pathlib import Path
from typing import Dict, Any, Optional, List
from datetime import datetime

from video_editor.core.security import assert_safe_write_path


class FeedbackStore:
    """Stores editorial trim human reviews in a durable JSONL file."""

    def __init__(self, memory_dir: Optional[Path] = None):
        if memory_dir is None:
            self.memory_dir = Path("editor_memory")
        else:
            self.memory_dir = Path(memory_dir)
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.feedback_file = self.memory_dir / "editorial_trim_feedback.jsonl"

    def record_decision(
        self,
        unit_id: str,
        video_id: str,
        editorial_trim_artifact_id: Optional[str] = None,
        features: Optional[Dict[str, Any]] = None,
        system_recommendation: Optional[str] = "",
        removability_score: Optional[float] = 0.0,
        human_decision: str = "KEEP",  # KEEP, REMOVE, SHORTEN, UNSURE
        decision_mode: str = "DIRECT",  # SHORTEN_AS_SUGGESTED, SHORTEN_ADJUST, DIRECT
        was_blind: bool = True,
        human_reason: Optional[str] = None,  # PACING, REDUNDANCY, PERSONALITY, CLARITY, CALLBACK, HUMOR, OTHER
        kept_spans: Optional[list] = None,
        removed_spans: Optional[list] = None,
        adjusted_spans: Optional[list] = None,
        human_keep_ranges: Optional[list] = None,
        human_remove_ranges: Optional[list] = None,
        notes: Optional[str] = None
    ) -> Dict[str, Any]:
        """Appends a single human decision record to the feedback log."""
        score_val = round(removability_score, 3) if removability_score is not None else 0.0
        now_iso = datetime.now().isoformat()
        record = {
            "timestamp": now_iso,
            "human_decision_timestamp": now_iso,
            "unit_id": unit_id,
            "video_id": video_id,
            "editorial_trim_artifact_id": editorial_trim_artifact_id or "editorial_trim",
            "human_decision": human_decision.upper(),
            "decision_mode": decision_mode,
            "was_blind": was_blind,
            "human_reason": human_reason.upper() if human_reason else None,
            "system_recommendation": system_recommendation or "",

            "system_score": score_val,
            "removability_score": score_val,
            "features": features or {},
            "kept_spans": kept_spans or [],
            "removed_spans": removed_spans or [],
            "adjusted_spans": adjusted_spans or [],
            "human_keep_ranges": human_keep_ranges or [],
            "human_remove_ranges": human_remove_ranges or [],
            "notes": notes or ""
        }

        assert_safe_write_path(self.feedback_file, "gravar feedback editorial")
        with open(self.feedback_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        return record

    def get_all_records(self) -> list:
        """Returns all logged decisions."""
        if not self.feedback_file.exists():
            return []
        records = []
        with open(self.feedback_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        records.append(json.loads(line))
                    except Exception:
                        pass
        return records

    def get_decisions_for_video(self, video_id: str) -> list:
        """Returns the latest human decision for each unit in the video."""
        records = self.get_all_records()
        unit_map: Dict[str, Dict[str, Any]] = {}
        for r in records:
            if r.get("video_id") == video_id:
                uid = r.get("unit_id")
                if uid:
                    unit_map[uid] = r
        return list(unit_map.values())

    def has_decision(self, video_id: str, unit_id: str) -> bool:
        """Returns True if a human review decision has already been logged for this video and unit."""
        decisions = self.get_decisions_for_video(video_id)
        return any(d.get("unit_id") == unit_id for d in decisions)
