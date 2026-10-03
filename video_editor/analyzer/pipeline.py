import logging
from typing import List, Dict, Any, Optional
from video_editor.analyzer.base import (
    Segment, Flag, DecisionsDoc, VideoMetadata, DecisionsSummary,
    SegmentCategory, RiskLevel, WordTiming
)
from video_editor.analyzer.mechanical import MechanicalAnalyzer
from video_editor.analyzer.risk_analyzer import RiskAnalyzer
from video_editor.analyzer.llm_enricher import LLMEnricher
from video_editor.analyzer.silence_compressor import SilenceCompressor
from video_editor.brain.schema import VideoContextDoc
from video_editor.grounding.schema import ClaimItem

logger = logging.getLogger(__name__)

class AnalysisPipeline:
    """
    Orchestrates mechanical analysis, risk detection, silence compression, and safety rules to produce
    the definitive decisions document.
    """

    def __init__(self):
        self.mechanical_analyzer = MechanicalAnalyzer()
        self.risk_analyzer = RiskAnalyzer()
        self.llm_enricher = LLMEnricher()
        self.silence_compressor = SilenceCompressor()


    def run(
        self,
        raw_segments: List[Dict[str, Any]],
        media_info: Dict[str, Any],
        whisper_model: str = "small",
        whisper_device: str = "cuda",
        video_context: Optional[VideoContextDoc] = None,
        claims: Optional[List[ClaimItem]] = None
    ) -> DecisionsDoc:
        logger.info(f"Running analysis pipeline on {len(raw_segments)} segments...")

        # Step 1: Mechanical analysis (identifies candidate resets, retakes, false starts)
        mech_segments = self.mechanical_analyzer.analyze_segments(raw_segments)

        # Step 2: Contextual Risk Analysis with context window [-2, +2]
        all_computed_flags = self.risk_analyzer.analyze_all_segments(
            mech_segments,
            video_context=video_context,
            claims=claims
        )
        flags_by_seg_id: Dict[int, List[Flag]] = {}
        for f in all_computed_flags:
            flags_by_seg_id.setdefault(f.segment_id, []).append(f)

        final_segments: List[Segment] = []
        all_flags: List[Flag] = []
        auto_cuts: List[Dict[str, Any]] = []

        total_original_duration = media_info.get("duration", 0.0)
        if total_original_duration == 0.0 and raw_segments:
            total_original_duration = raw_segments[-1]["end_time"]

        total_removed_duration = 0.0

        for s_data in mech_segments:
            seg_words = [
                WordTiming(
                    word=w["word"],
                    start=w["start"],
                    end=w["end"],
                    probability=w["probability"]
                ) for w in s_data.get("words", [])
            ]

            seg_id = s_data["id"]
            start_time = s_data["start_time"]
            end_time = s_data["end_time"]
            transcript = s_data["transcript"]
            category = SegmentCategory(s_data.get("category", SegmentCategory.KEEP.value))
            status = s_data.get("status", "KEEP")
            cut_reason = s_data.get("cut_reason")
            rule_matched = s_data.get("rule_matched")

            # Retrieve pre-computed contextual risk flags
            seg_flags = flags_by_seg_id.get(seg_id, [])
            all_flags.extend(seg_flags)

            # Step 3: Fundamental Principle Guard:
            # NEVER automatically cut content simply because it has risks or flags!
            # If a segment was flagged as CUT_AUTO by mechanics, but contains an editorial/legal/policy flag,
            # we immediately protect it and change status to FLAGGED/KEEP for human review.
            has_editorial_risk = any(
                f.category in [
                    SegmentCategory.LEGAL_REVIEW,
                    SegmentCategory.YT_POLICY_REVIEW,
                    SegmentCategory.MONETIZATION_REVIEW,
                    SegmentCategory.PRIVACY_REVIEW,
                    SegmentCategory.COPYRIGHT_REVIEW
                ] for f in seg_flags
            )

            if status == "CUT_AUTO" and has_editorial_risk:
                logger.info(f"Protecting segment {seg_id} from auto-cut due to editorial flags.")
                status = "FLAGGED"
                category = seg_flags[0].category
                cut_reason = f"Trecho com risco detectado ({seg_flags[0].category.value}) - corte automático cancelado para revisão humana."
                rule_matched = "PROTECTED_EDITORIAL_OVERRIDE"

            # Track auto cuts
            if status == "CUT_AUTO":
                duration = round(end_time - start_time, 3)
                total_removed_duration += duration
                auto_cuts.append({
                    "segment_id": seg_id,
                    "start_time": start_time,
                    "end_time": end_time,
                    "duration": duration,
                    "transcript": transcript,
                    "reason": cut_reason,
                    "rule": rule_matched
                })

            final_segments.append(Segment(
                id=seg_id,
                start_time=start_time,
                end_time=end_time,
                transcript=transcript,
                category=category,
                status=status,
                cut_reason=cut_reason,
                rule_matched=rule_matched,
                silence_before=s_data.get("silence_before", 0.0),
                words=seg_words,
                flags=seg_flags
            ))

        # Optional LLM enrichment on high-risk legal flags
        all_flags = self.llm_enricher.enrich_flags(all_flags)

        # Step 4: Silence compression analysis (conservative human pacing)
        raw_segs_for_silence = [s.model_dump() for s in final_segments]
        silence_gaps = self.silence_compressor.analyze_silences(
            segments=raw_segs_for_silence,
            total_duration=total_original_duration
        )

        # Count risk levels
        risk_breakdown = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
        for f in all_flags:
            risk_breakdown[f.risk_level.value] = risk_breakdown.get(f.risk_level.value, 0) + 1

        # Accumulate total removed duration including auto-compressed silences
        for sil in silence_gaps:
            if sil.get("status") == "COMPRESS":
                total_removed_duration += sil.get("time_saved_if_compressed", 0.0)

        suggested_duration = max(0.0, total_original_duration - total_removed_duration)


        metadata = VideoMetadata(
            source_file=media_info.get("source_file", ""),
            duration=round(total_original_duration, 2),
            width=media_info.get("width", 1920),
            height=media_info.get("height", 1080),
            fps=media_info.get("fps", 30.0),
            audio_channels=media_info.get("audio_channels", 2),
            sample_rate=media_info.get("sample_rate", 44100),
            whisper_model=whisper_model,
            whisper_device=whisper_device
        )

        possible_cuts_count = sum(1 for s in final_segments if s.category == SegmentCategory.POSSIBLE_CUT)
        silence_candidates_count = sum(1 for s in silence_gaps if s.get("category") == "SILENCE_COMPRESSION_CANDIDATE")
        minutes_saved = round((total_removed_duration * 1.5) / 60.0, 1)

        summary = DecisionsSummary(
            original_duration_seconds=round(total_original_duration, 2),
            suggested_duration_seconds=round(suggested_duration, 2),
            total_removed_seconds=round(total_removed_duration, 2),
            total_segments=len(final_segments),
            auto_cuts_count=len(auto_cuts),
            flags_count=len(all_flags),
            possible_cuts_count=possible_cuts_count,
            silence_gaps_count=len(silence_gaps),
            silence_candidates_count=silence_candidates_count,
            cut_auto_accepted=0,
            cut_auto_rejected=0,
            creative_pauses_marked=0,
            cut_auto_precision=1.0,
            minutes_saved=minutes_saved,
            risk_breakdown=risk_breakdown
        )

        return DecisionsDoc(
            version="1.0.0",
            metadata=metadata,
            summary=summary,
            segments=final_segments,
            flags=all_flags,
            auto_cuts=auto_cuts,
            silences=silence_gaps,
            user_overrides={}
        )

