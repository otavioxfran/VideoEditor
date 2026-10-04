"""
Title Review Feedback Store for Phase 1E (Human Title Calibration).
Maintains append-only durable log of human editorial judgments at:
editor_memory/title_review_feedback.jsonl

Provenance is strictly HUMAN_REVIEW.
Never AGENT_CURATED or SYSTEM_REVIEWED.
"""
from pathlib import Path
from typing import Dict, Any, List, Optional
import json
import logging
from datetime import datetime, timezone

from video_editor.core.security import assert_safe_write_path
from video_editor.artifacts.registry import compute_file_sha256

logger = logging.getLogger("title_feedback_store")

VALID_HUMAN_LABELS = {"LOVE", "GOOD", "MEH", "BAD", "REJECT", "APPROVED"}  # APPROVED for backward compat
VALID_WOULD_CLICK = {"YES", "MAYBE", "NO"}
VALID_TAGS = {
    "TOO_GENERIC",
    "TOO_SAFE",
    "TOO_AGGRESSIVE",
    "FACTUALLY_SUS",
    "NOT_MY_VOICE",
    "GOOD_CONTRADICTION",
    "GOOD_CURIOSITY",
    "GOOD_SPECIFICITY",
    "TOO_LONG",
    "CRINGE",
    "OTHER",
}
VALID_PAIRWISE_WINNERS = {"A", "B", "TIE", "NEITHER"}

CONTROL_FIXTURE_JOBS = {"vorcaro_test_sample_2026-09-30_211927"}


class TitleFeedbackStore:
    """Append-only store for human title calibration review records."""

    def __init__(self, memory_dir: Optional[Path] = None):
        if memory_dir is None:
            self.memory_dir = Path("editor_memory")
        else:
            self.memory_dir = Path(memory_dir)
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.feedback_file = self.memory_dir / "title_review_feedback.jsonl"

    def record_vote(
        self,
        review_round_id: str,
        job_id: str,
        candidate_id: str,
        human_label: str,
        would_click: Optional[str] = None,
        tags: Optional[List[str]] = None,
        comment: Optional[str] = None,
        upstream_hashes: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Appends a validated human vote on a blind title candidate."""
        label_norm = human_label.upper().strip()
        if label_norm not in VALID_HUMAN_LABELS:
            raise ValueError(f"Invalid human_label '{human_label}'. Allowed: {sorted(VALID_HUMAN_LABELS)}")

        wc_norm = would_click.upper().strip() if would_click else None
        if wc_norm and wc_norm not in VALID_WOULD_CLICK:
            raise ValueError(f"Invalid would_click '{would_click}'. Allowed: {sorted(VALID_WOULD_CLICK)}")

        clean_tags = []
        if tags:
            for t in tags:
                t_norm = t.upper().strip()
                if t_norm in VALID_TAGS:
                    clean_tags.append(t_norm)
                else:
                    logger.warning(f"Unrecognized tag '{t}', ignored.")

        is_control = job_id in CONTROL_FIXTURE_JOBS

        record: Dict[str, Any] = {
            "record_type": "TITLE_VOTE",
            "provenance": "HUMAN_REVIEW",
            "review_round_id": review_round_id,
            "job_id": job_id,
            "candidate_id": candidate_id,
            "human_label": label_norm,
            "would_click": wc_norm,
            "tags": clean_tags,
            "comment": comment or "",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "upstream_hashes": upstream_hashes or {},
            "is_control_fixture": is_control,
            "metric_flag": "EXCLUDED_FROM_HUMAN_CALIBRATION_METRICS" if is_control else "INCLUDED_IN_HUMAN_CALIBRATION_METRICS"
        }

        assert_safe_write_path(self.feedback_file)
        with open(self.feedback_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        logger.info(f"Recorded human vote for candidate {candidate_id} (job: {job_id}): {label_norm}")
        return record

    def record_pairwise(
        self,
        review_round_id: str,
        job_id: str,
        candidate_a_id: str,
        candidate_b_id: str,
        winner: str,
        question: str = "Qual título você publicaria?",
        comment: Optional[str] = None,
        upstream_hashes: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """Appends a pairwise comparison judgment within the same video."""
        winner_norm = winner.upper().strip()
        if winner_norm not in VALID_PAIRWISE_WINNERS:
            raise ValueError(f"Invalid pairwise winner '{winner}'. Allowed: {sorted(VALID_PAIRWISE_WINNERS)}")

        is_control = job_id in CONTROL_FIXTURE_JOBS

        record: Dict[str, Any] = {
            "record_type": "PAIRWISE_COMPARISON",
            "provenance": "HUMAN_REVIEW",
            "review_round_id": review_round_id,
            "job_id": job_id,
            "candidate_a_id": candidate_a_id,
            "candidate_b_id": candidate_b_id,
            "winner": winner_norm,
            "question": question,
            "comment": comment or "",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "upstream_hashes": upstream_hashes or {},
            "is_control_fixture": is_control,
            "metric_flag": "EXCLUDED_FROM_HUMAN_CALIBRATION_METRICS" if is_control else "INCLUDED_IN_HUMAN_CALIBRATION_METRICS"
        }

        assert_safe_write_path(self.feedback_file)
        with open(self.feedback_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

        logger.info(f"Recorded pairwise comparison {candidate_a_id} vs {candidate_b_id} (job: {job_id}): Winner={winner_norm}")
        return record

    def get_records(self, review_round_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Reads all records, optionally filtered by review_round_id."""
        if not self.feedback_file.exists():
            return []
        records = []
        with open(self.feedback_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    if review_round_id is None or rec.get("review_round_id") == review_round_id:
                        records.append(rec)
                except Exception as e:
                    logger.warning(f"Failed to parse feedback line: {e}")
        return records

    def compute_metrics(
        self,
        review_round_id: Optional[str] = "round_2_clean_shadow_fase_1d2",
        exclude_fixtures: bool = True
    ) -> Dict[str, Any]:
        """
        Computes summary metrics for human review round.
        Filters out control fixtures if exclude_fixtures=True.
        """
        all_records = self.get_records(review_round_id=review_round_id)
        votes = [r for r in all_records if r.get("record_type") == "TITLE_VOTE"]
        pairwise = [r for r in all_records if r.get("record_type") == "PAIRWISE_COMPARISON"]

        if exclude_fixtures:
            active_votes = [v for v in votes if not v.get("is_control_fixture")]
            active_pairwise = [p for p in pairwise if not p.get("is_control_fixture")]
        else:
            active_votes = votes
            active_pairwise = pairwise

        total_votes = len(active_votes)
        if total_votes == 0:
            return {
                "review_round_id": review_round_id,
                "total_votes": 0,
                "total_pairwise": len(active_pairwise),
                "message": "No votes recorded yet for this round."
            }

        # Label counts
        label_counts: Dict[str, int] = {}
        for v in active_votes:
            lbl = v.get("human_label", "UNKNOWN")
            label_counts[lbl] = label_counts.get(lbl, 0) + 1

        love_count = label_counts.get("LOVE", 0)
        good_count = label_counts.get("GOOD", 0)
        meh_count = label_counts.get("MEH", 0)
        bad_count = label_counts.get("BAD", 0)
        reject_count = label_counts.get("REJECT", 0)

        # Rates
        love_rate = round(love_count / total_votes, 4)
        good_or_better_rate = round((love_count + good_count) / total_votes, 4)
        reject_rate = round(reject_count / total_votes, 4)

        # Would click distribution
        wc_counts: Dict[str, int] = {}
        wc_total = 0
        for v in active_votes:
            wc = v.get("would_click")
            if wc:
                wc_counts[wc] = wc_counts.get(wc, 0) + 1
                wc_total += 1
        wc_yes_rate = round(wc_counts.get("YES", 0) / wc_total, 4) if wc_total > 0 else 0.0

        # Tags distribution
        tag_counts: Dict[str, int] = {}
        for v in active_votes:
            for t in v.get("tags", []):
                tag_counts[t] = tag_counts.get(t, 0) + 1
        sorted_tags = sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)

        # By Job Breakdown
        by_job: Dict[str, Any] = {}
        for v in active_votes:
            jid = v.get("job_id")
            if jid not in by_job:
                by_job[jid] = {"total": 0, "labels": {}, "would_click": {}, "tags": {}}
            by_job[jid]["total"] += 1
            lbl = v.get("human_label", "UNKNOWN")
            by_job[jid]["labels"][lbl] = by_job[jid]["labels"].get(lbl, 0) + 1
            wc = v.get("would_click")
            if wc:
                by_job[jid]["would_click"][wc] = by_job[jid]["would_click"].get(wc, 0) + 1
            for t in v.get("tags", []):
                by_job[jid]["tags"][t] = by_job[jid]["tags"].get(t, 0) + 1

        # Pairwise wins summary
        pairwise_summary: Dict[str, int] = {"A": 0, "B": 0, "TIE": 0, "NEITHER": 0}
        for p in active_pairwise:
            w = p.get("winner", "UNKNOWN")
            pairwise_summary[w] = pairwise_summary.get(w, 0) + 1

        return {
            "review_round_id": review_round_id,
            "real_jobs_count": len(by_job),
            "total_human_votes": total_votes,
            "total_pairwise_comparisons": len(active_pairwise),
            "label_distribution": {
                "LOVE": love_count,
                "GOOD": good_count,
                "MEH": meh_count,
                "BAD": bad_count,
                "REJECT": reject_count
            },
            "metrics": {
                "love_rate": love_rate,
                "good_or_better_rate": good_or_better_rate,
                "reject_rate": reject_rate,
                "would_click_yes_rate": wc_yes_rate
            },
            "would_click_distribution": wc_counts,
            "dominant_tags": sorted_tags,
            "pairwise_distribution": pairwise_summary,
            "by_job_breakdown": by_job,
            "fixtures_excluded_count": len(votes) - total_votes
        }
