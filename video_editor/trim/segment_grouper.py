# video_editor/trim/segment_grouper.py
"""
EditorUnit Segment Grouper.
Groups raw ASR segments into coherent discursive blocks (EditorUnits)
respecting chapter boundaries, acoustic pauses, discourse transitions,
and natural sentence closures.
"""

import re
from typing import List, Dict, Any, Optional
from datetime import datetime

from video_editor.trim.schema import (
    EditorUnit,
    EditorialUnitsDoc,
    SemanticRole,
    SpanInfo
)

TRANSITION_MARKERS = [
    "mas enfim", "mas voltando", "voltando ao assunto", "fechando parênteses",
    "fecha parênteses", "deixa pra lá", "nem vou entrar nisso", "agora vamos",
    "o ponto é", "o segundo ponto", "por outro lado", "em conclusão", "resumindo",
    "pra você ter uma ideia", "dando um passo atrás", "a pergunta que fica"
]


class SegmentGrouper:
    """
    Groups Whisper segments into coherent discursive units (EditorUnits).
    Target unit duration is 15-55 seconds, respecting narrative boundaries.
    """

    def __init__(
        self,
        min_unit_duration: float = 12.0,
        target_unit_duration: float = 30.0,
        max_unit_duration: float = 65.0,
        pause_threshold: float = 1.8
    ):
        self.min_unit_duration = min_unit_duration
        self.target_unit_duration = target_unit_duration
        self.max_unit_duration = max_unit_duration
        self.pause_threshold = pause_threshold

    def get_chapter_for_time(self, timestamp: float, chapters: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Finds matching chapter for given timestamp."""
        for ch in chapters:
            if ch.get("start_time", 0.0) <= timestamp <= ch.get("end_time", 1e9):
                return ch
        return None

    def group_segments(
        self,
        segments: List[Dict[str, Any]],
        video_brain_data: Optional[Dict[str, Any]] = None,
        job_id: str = "unknown_job"
    ) -> EditorialUnitsDoc:
        """
        Groups segments into EditorUnit objects.
        """
        chapters = []
        if video_brain_data:
            raw_ch = video_brain_data.get("chapters", [])
            for c in raw_ch:
                if isinstance(c, dict):
                    chapters.append(c)
                elif hasattr(c, "model_dump"):
                    chapters.append(c.model_dump())

        units: List[EditorUnit] = []
        curr_segs: List[Dict[str, Any]] = []
        curr_duration = 0.0

        for seg in segments:
            # Skip hard cuts if marked in decisions, but keep speech segments
            if seg.get("category") == "CUT":
                continue

            s_start = seg.get("start_time", seg.get("start", 0.0))
            s_end = seg.get("end_time", seg.get("end", s_start + 1.0))
            s_text = seg.get("transcript", seg.get("text", "")).strip()
            s_id = seg.get("id", len(curr_segs) + 1)

            if not s_text:
                continue

            # Check boundary conditions
            ch_current = self.get_chapter_for_time(s_start, chapters)
            ch_prev = self.get_chapter_for_time(curr_segs[-1].get("start_time", curr_segs[-1].get("start", 0.0)), chapters) if curr_segs else ch_current

            chapter_boundary = False
            if ch_prev and ch_current and ch_prev.get("index") != ch_current.get("index"):
                chapter_boundary = True

            prev_end = curr_segs[-1].get("end_time", curr_segs[-1].get("end", 0.0)) if curr_segs else s_start
            silence_gap = max(0.0, s_start - prev_end)
            is_pause = silence_gap >= self.pause_threshold

            is_transition = any(s_text.lower().startswith(m) for m in TRANSITION_MARKERS)
            ends_sentence = bool(re.search(r"[.?!][\"']?\s*$", s_text))

            should_break = False
            if curr_segs:
                if chapter_boundary:
                    should_break = True
                elif is_transition and curr_duration >= self.min_unit_duration:
                    should_break = True
                elif is_pause and curr_duration >= self.min_unit_duration:
                    should_break = True
                elif curr_duration >= self.target_unit_duration and ends_sentence:
                    should_break = True
                elif curr_duration >= self.max_unit_duration:
                    should_break = True

            if should_break:
                unit = self._build_unit(curr_segs, len(units) + 1, chapters)
                units.append(unit)
                curr_segs = [seg]
                curr_duration = s_end - s_start
            else:
                curr_segs.append(seg)
                first_start = curr_segs[0].get("start_time", curr_segs[0].get("start", 0.0))
                curr_duration = s_end - first_start

        if curr_segs:
            unit = self._build_unit(curr_segs, len(units) + 1, chapters)
            units.append(unit)

        return EditorialUnitsDoc(
            version="1.0.0",
            job_id=job_id,
            generated_at=datetime.now().isoformat(),
            total_units=len(units),
            units=units
        )

    def _build_unit(
        self,
        segs: List[Dict[str, Any]],
        unit_index: int,
        chapters: List[Dict[str, Any]]
    ) -> EditorUnit:
        """Constructs an EditorUnit from accumulated segments."""
        u_start = segs[0].get("start_time", segs[0].get("start", 0.0))
        u_end = segs[-1].get("end_time", segs[-1].get("end", u_start + 1.0))
        u_duration = round(u_end - u_start, 2)
        u_text = " ".join(s.get("transcript", s.get("text", "")).strip() for s in segs)
        u_seg_ids = [s.get("id", i + 1) for i, s in enumerate(segs)]

        ch = self.get_chapter_for_time(u_start, chapters)
        ch_id = ch.get("index") if ch else None
        ch_title = ch.get("title") if ch else None

        unit = EditorUnit(
            unit_id=f"unit_{unit_index:03d}",
            start_time=round(u_start, 2),
            end_time=round(u_end, 2),
            duration=u_duration,
            segment_ids=u_seg_ids,
            text=u_text,
            chapter_id=ch_id,
            chapter_title=ch_title,
            speaker="Narrador",
            semantic_role=SemanticRole.OTHER,
            role_confidence=1.0,
        )

        from video_editor.trim.subspan_analyzer import SubspanAnalyzer
        raw_map = {s.get("id", i + 1): s for i, s in enumerate(segs)}
        analyzer = SubspanAnalyzer()
        core_spans, opt_spans = analyzer.analyze_unit_spans(unit, raw_map)
        unit.core_spans = core_spans
        unit.optional_spans = opt_spans
        unit.core_span = core_spans[0] if core_spans else None

        return unit
