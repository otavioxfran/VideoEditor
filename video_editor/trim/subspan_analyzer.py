# video_editor/trim/subspan_analyzer.py
"""
Sub-Span Analyzer for Editorial Trim V1.
Breaks down EditorUnits into core_spans, optional_spans, and complete contiguous all_spans.
Enforces strict temporal invariants:
1. Spans strictly within EditorUnit boundaries;
2. Spans cannot overlap;
3. Spans strictly ordered by start_time;
4. Complete coverage of unit interval: every slice belongs explicitly to
   CORE, OPTIONAL, NEUTRAL_KEEP, or NON_SPEECH_GAP with zero orphan time;
5. OPTIONAL preview removes SOMENTE optional_spans;
6. Qualquer intervalo não OPTIONAL é preservado por default.
"""

import re
from typing import List, Dict, Any, Tuple, Optional
from video_editor.trim.schema import EditorUnit, SpanInfo, SpanType, PreviewInfo
from video_editor.trim.semantic_core_guard import SemanticCoreGuard

PRODUCTION_ASIDE_PATTERNS = [
    re.compile(r"\b(câmera\s+(não|perdeu|tá)\s+(foca|foco)|essa câmera|não foca|ajuste de foco)\b", re.I),
    re.compile(r"\b(microfone|espera aí|vou beber água|tá gravando|perdi o foco)\b", re.I),
    re.compile(r"\b(cara,\s*essa câmera|que porra é essa, velho|meu deus do céu,\s*véi)\b", re.I)
]

ANECDOTAL_FILLER_PATTERNS = [
    re.compile(r"\b(e\s+aí\s+tinha\s+(um|uma)|tinha\s+um\s+(cara|sujeito|amigo)|aí\s+sei\s+lá|daí\s+sei\s+lá|e\s+tipo\s+foda\s*-?\s*se)\b", re.I),
]

NEUTRAL_CONNECTOR_PATTERN = re.compile(
    r"^(tipo assim|olha só|então assim|sabe|tá ligado|e aí|daí tipo|veja bem|ou seja|então)[\s,\.]*$",
    re.I
)


class SubspanAnalyzer:
    """
    Identifies core, optional, neutral, and gap sub-spans within an EditorUnit
    while enforcing temporal invariants and conservative semantic core protection.
    """

    def analyze_unit_spans(
        self,
        unit: EditorUnit,
        raw_segments_map: Dict[int, Dict[str, Any]],
        video_brain_data: Optional[Dict[str, Any]] = None,
        claims_data: Optional[List[Dict[str, Any]]] = None
    ) -> Tuple[List[SpanInfo], List[SpanInfo]]:
        """
        Extracts core_spans and optional_spans from an EditorUnit, and populates
        unit.all_spans with a contiguous, non-overlapping, strictly-ordered
        partition covering [unit.start_time, unit.end_time] with zero orphan time.

        Enforces the rule:
        "Na dúvida: CORE ou NEUTRAL_KEEP. OPTIONAL exige evidência positiva de dispensabilidade."
        """
        u_start = round(unit.start_time, 2)
        u_end = round(unit.end_time, 2)
        if u_end <= u_start:
            u_end = round(u_start + 1.0, 2)
            unit.end_time = u_end
            unit.duration = round(u_end - u_start, 2)

        segs = [raw_segments_map[sid] for sid in unit.segment_ids if sid in raw_segments_map]

        classified_spans: List[Dict[str, Any]] = []

        if segs:
            for s in segs:
                s_text = s.get("transcript", s.get("text", "")).strip()
                st = max(u_start, min(u_end, round(s.get("start_time", s.get("start", u_start)), 2)))
                en = max(st, min(u_end, round(s.get("end_time", s.get("end", st + 1.0)), 2)))
                if en <= st:
                    continue

                # 1. Neutral conversational connector check
                if bool(NEUTRAL_CONNECTOR_PATTERN.match(s_text)):
                    classified_spans.append({
                        "start_time": st,
                        "end_time": en,
                        "text": s_text,
                        "reason": "Conector discursivo coloquial mantido por padrão",
                        "score": 0.10,
                        "span_type": SpanType.NEUTRAL_KEEP.value
                    })
                    continue

                # 2. Check for positive dispensability evidence:
                # A) Production aside / blooper (camera, mic, etc.)
                is_aside = any(p.search(s_text) for p in PRODUCTION_ASIDE_PATTERNS)

                # B) Verbatim / near-verbatim repetition within unit
                is_repetition = False
                rep_target = ""
                for prev_s in classified_spans:
                    prev_text = prev_s.get("text", "")
                    if len(prev_text) > 15 and len(s_text) > 15:
                        words_prev = set(re.findall(r"\b\w{3,}\b", prev_text.lower()))
                        words_curr = set(re.findall(r"\b\w{3,}\b", s_text.lower()))
                        if words_prev and words_curr:
                            jaccard = len(words_prev & words_curr) / len(words_prev | words_curr)
                            if jaccard >= 0.70:
                                is_repetition = True
                                rep_target = prev_text[:30]
                                break

                # C) Anecdotal filler in rambling unit (> 35s)
                is_anecdotal = (unit.duration >= 35.0) and any(p.search(s_text) for p in ANECDOTAL_FILLER_PATTERNS)

                # 3. Consult SemanticCoreGuard (Mandatory Safety Gate)
                is_protected, prot_reason, suggested_type = SemanticCoreGuard.evaluate_protection(
                    text=s_text,
                    unit=unit,
                    video_brain_data=video_brain_data,
                    claims_data=claims_data
                )

                if is_protected:
                    # OPTIONAL is strictly forbidden!
                    classified_spans.append({
                        "start_time": st,
                        "end_time": en,
                        "text": s_text,
                        "reason": prot_reason,
                        "score": 0.15,
                        "span_type": suggested_type.value
                    })
                elif is_aside:
                    # Positive dispensability: Camera / audio outtake
                    classified_spans.append({
                        "start_time": st,
                        "end_time": en,
                        "text": s_text,
                        "reason": "PRODUCTION_ASIDE: Reclamação técnica / problema de foco da câmera",
                        "score": 0.85,
                        "span_type": SpanType.OPTIONAL.value
                    })
                elif is_repetition:
                    # Positive dispensability: Disposable repetition
                    classified_spans.append({
                        "start_time": st,
                        "end_time": en,
                        "text": s_text,
                        "reason": f"Repetição puramente descartável dentro da unidade ('{rep_target}...')",
                        "score": 0.70,
                        "span_type": SpanType.OPTIONAL.value
                    })
                elif is_anecdotal:
                    # Positive dispensability: Anecdotal elaboration without claims/thesis
                    classified_spans.append({
                        "start_time": st,
                        "end_time": en,
                        "text": s_text,
                        "reason": "Elaboração anedótica secundária redutível",
                        "score": 0.55,
                        "span_type": SpanType.OPTIONAL.value
                    })
                else:
                    # Conservative default: CORE (no positive dispensability evidence)
                    classified_spans.append({
                        "start_time": st,
                        "end_time": en,
                        "text": s_text,
                        "reason": "Conteúdo expositivo substantivo da unidade",
                        "score": 0.15,
                        "span_type": SpanType.CORE.value
                    })

        # Fallback if no valid segments
        if not classified_spans:
            classified_spans.append({
                "start_time": u_start,
                "end_time": u_end,
                "text": unit.text,
                "reason": "Unidade expositiva indivisível",
                "score": 0.10,
                "span_type": SpanType.CORE.value
            })

        # Build contiguous, non-overlapping partition covering [u_start, u_end]
        all_spans: List[SpanInfo] = []
        curr_time = u_start

        # Sort classified spans by start_time
        classified_spans.sort(key=lambda x: x["start_time"])

        for cs in classified_spans:
            s_st = cs["start_time"]
            s_en = cs["end_time"]

            # If gap between curr_time and next speech start
            if s_st > curr_time:
                gap_dur = round(s_st - curr_time, 2)
                if gap_dur >= 0.05:
                    all_spans.append(SpanInfo(
                        start_time=curr_time,
                        end_time=s_st,
                        duration=gap_dur,
                        text="",
                        reason="Pausa / intervalo sem fala entre segmentos",
                        removability_score=0.0,
                        span_type=SpanType.NON_SPEECH_GAP.value
                    ))
                curr_time = s_st

            # Ensure span start aligns with curr_time to prevent micro-gaps
            s_st = max(curr_time, s_st)
            s_en = max(s_st + 0.05, s_en)
            s_en = min(u_end, s_en)
            dur = round(s_en - s_st, 2)

            all_spans.append(SpanInfo(
                start_time=s_st,
                end_time=s_en,
                duration=dur,
                text=cs["text"],
                reason=cs["reason"],
                removability_score=cs["score"],
                span_type=cs["span_type"]
            ))
            curr_time = s_en

        # If gap at the end
        if curr_time < u_end:
            gap_dur = round(u_end - curr_time, 2)
            if gap_dur >= 0.05:
                all_spans.append(SpanInfo(
                    start_time=curr_time,
                    end_time=u_end,
                    duration=gap_dur,
                    text="",
                    reason="Pausa / intervalo sem fala no fim da unidade",
                    removability_score=0.0,
                    span_type=SpanType.NON_SPEECH_GAP.value
                ))
            elif all_spans:
                # Align last span end to unit end
                all_spans[-1].end_time = u_end
                all_spans[-1].duration = round(u_end - all_spans[-1].start_time, 2)

        # Merge contiguous spans of identical type and reason to keep spans concise
        merged_all: List[SpanInfo] = []
        for sp in all_spans:
            if not merged_all:
                merged_all.append(sp)
            else:
                prev = merged_all[-1]
                if prev.span_type == sp.span_type and prev.reason == sp.reason and abs(prev.end_time - sp.start_time) < 0.05:
                    prev.end_time = sp.end_time
                    prev.duration = round(prev.end_time - prev.start_time, 2)
                    if sp.text:
                        prev.text = (prev.text + " " + sp.text).strip() if prev.text else sp.text
                else:
                    merged_all.append(sp)

        # Assign all_spans to unit
        unit.all_spans = merged_all

        # Filter core_spans and optional_spans
        core_spans = [s for s in merged_all if s.span_type == SpanType.CORE.value]
        optional_spans = [s for s in merged_all if s.span_type == SpanType.OPTIONAL.value]

        unit.core_spans = core_spans
        unit.optional_spans = optional_spans
        unit.core_span = core_spans[0] if core_spans else None

        return core_spans, optional_spans

    @staticmethod
    def validate_span_invariants(
        unit: EditorUnit,
        preview_info: Optional[PreviewInfo] = None
    ) -> Tuple[bool, List[str]]:
        """
        Validates the 6 sub-span invariants for an EditorUnit:
        1. Spans within [unit.start_time, unit.end_time]
        2. Spans cannot overlap
        3. Spans strictly ordered by start_time
        4. Every interval explicitly typed as CORE, OPTIONAL, NEUTRAL_KEEP, or NON_SPEECH_GAP
           with zero orphan time (complete contiguous coverage)
        5. OPTIONAL preview removes ONLY optional_spans
        6. Any interval not OPTIONAL is preserved by default
        """
        errors = []
        spans = unit.all_spans
        if not spans:
            errors.append(f"Unit {unit.unit_id} has no all_spans")
            return False, errors

        u_start = unit.start_time
        u_end = unit.end_time
        tol = 0.05

        # 1. Bounds check
        if spans[0].start_time < u_start - tol or spans[-1].end_time > u_end + tol:
            errors.append(
                f"Spans exceed unit bounds [{u_start}, {u_end}]: start={spans[0].start_time}, end={spans[-1].end_time}"
            )

        # 2 & 3. Non-overlapping and ordered check & 4. Contiguous coverage
        valid_types = {
            SpanType.CORE.value,
            SpanType.OPTIONAL.value,
            SpanType.NEUTRAL_KEEP.value,
            SpanType.NON_SPEECH_GAP.value
        }

        for i, s in enumerate(spans):
            if s.span_type not in valid_types:
                errors.append(f"Span {i} has invalid span_type: '{s.span_type}'")
            if s.start_time >= s.end_time:
                errors.append(f"Span {i} has inverted/zero duration: [{s.start_time}, {s.end_time}]")

            if i > 0:
                prev = spans[i - 1]
                # Order check
                if s.start_time < prev.start_time:
                    errors.append(f"Span {i} start_time {s.start_time} < prev start_time {prev.start_time}")
                # Overlap check
                if s.start_time < prev.end_time - tol:
                    errors.append(f"Overlap between span {i-1} [{prev.start_time}, {prev.end_time}] and span {i} [{s.start_time}, {s.end_time}]")
                # Gap / orphan time check
                if s.start_time > prev.end_time + tol:
                    errors.append(f"Orphan gap of {s.start_time - prev.end_time:.2f}s between span {i-1} and span {i}")

        # Coverage at edges
        if spans[0].start_time > u_start + tol:
            errors.append(f"Orphan time at beginning: [{u_start}, {spans[0].start_time}]")
        if spans[-1].end_time < u_end - tol:
            errors.append(f"Orphan time at end: [{spans[-1].end_time}, {u_end}]")

        # 5 & 6. Preview invariants
        if preview_info:
            opt_intervals = [(s.start_time, s.end_time) for s in spans if s.span_type == SpanType.OPTIONAL.value]
            for skip in preview_info.shorten_skip_intervals:
                st = skip.get("start", 0.0)
                en = skip.get("end", 0.0)
                # Verify this skip matches an OPTIONAL span
                matched = any(abs(st - ost) < tol and abs(en - oen) < tol for ost, oen in opt_intervals)
                if not matched:
                    errors.append(f"Preview shorten skip [{st}, {en}] does not match any OPTIONAL span")

            # Verify non-optional spans are NOT in shorten_skips
            for s in spans:
                if s.span_type != SpanType.OPTIONAL.value:
                    in_skips = any(
                        skip.get("start", 0.0) <= s.start_time + tol and skip.get("end", 0.0) >= s.end_time - tol
                        for skip in preview_info.shorten_skip_intervals
                    )
                    if in_skips:
                        errors.append(f"Non-optional span [{s.start_time}, {s.end_time}] ({s.span_type}) was skipped in preview")

        return len(errors) == 0, errors
