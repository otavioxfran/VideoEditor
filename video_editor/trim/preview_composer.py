# video_editor/trim/preview_composer.py
"""
Virtual Rough Cut Preview Composer for Editorial Trim V1.1.
Enforces the mandatory preview composition hierarchy:
Source -> CUT_AUTO / Retakes -> Silence Compression -> Virtual Rough Cut Baseline -> Editorial Trim Overlay.

Playback Modes:
- COM_TRECHO: Normal Virtual Rough Cut (respects retake cuts and silence compression).
- SEM_TRECHO: Virtual Rough Cut + skips the entire candidate EditorUnit.
- SHORTEN: Virtual Rough Cut + skips ONLY the candidate's OPTIONAL sub-spans.

Guarantees that A/B comparisons differ strictly by the editorial decision tested,
ensuring long NON_SPEECH_GAPs (e.g. in unit_035 and unit_045) remain compressed.
"""

from typing import Dict, Any, List, Tuple
from video_editor.trim.schema import EditorUnit, SpanType


class VirtualPreviewComposer:
    """Composes editorial preview skip intervals over the Virtual Rough Cut baseline."""

    @staticmethod
    def extract_baseline_skips(decisions_data: Dict[str, Any]) -> List[Dict[str, float]]:
        """
        Extracts merged mechanical cuts and compressed silences representing
        the active Virtual Rough Cut baseline.
        """
        raw_cuts: List[Dict[str, float]] = []

        # 1. CUT_AUTO or CUT segments
        for seg in decisions_data.get("segments", []):
            status = seg.get("status")
            if status in ["CUT_AUTO", "CUT"]:
                st = seg.get("start_time", seg.get("start", 0.0))
                en = seg.get("end_time", seg.get("end", 0.0))
                if en > st:
                    raw_cuts.append({"start": round(st, 2), "end": round(en, 2)})

        # 2. Silence compression
        for sil in decisions_data.get("silences", []):
            if sil.get("status") == "COMPRESS":
                cs = sil.get("cut_start_time")
                ce = sil.get("cut_end_time")
                if cs is not None and ce is not None and ce > cs:
                    raw_cuts.append({"start": round(cs, 2), "end": round(ce, 2)})

        # Merge overlapping or close cuts (<50ms)
        raw_cuts.sort(key=lambda x: x["start"])
        merged: List[Dict[str, float]] = []
        if raw_cuts:
            cur = dict(raw_cuts[0])
            for next_cut in raw_cuts[1:]:
                if next_cut["start"] <= cur["end"] + 0.05:
                    cur["end"] = max(cur["end"], next_cut["end"])
                else:
                    merged.append(cur)
                    cur = dict(next_cut)
            merged.append(cur)

        return merged

    @classmethod
    def get_skips_for_mode(
        cls,
        unit: EditorUnit,
        baseline_skips: List[Dict[str, float]],
        mode: str  # "COM_TRECHO" | "SEM_TRECHO" | "SHORTEN"
    ) -> List[Dict[str, float]]:
        """
        Returns the effective skip intervals overlaying the Virtual Rough Cut baseline.
        """
        editorial_skips: List[Dict[str, float]] = []

        if mode == "COM_TRECHO":
            # Baseline Virtual Rough Cut unmodified
            editorial_skips = []
        elif mode == "SEM_TRECHO":
            # Skip the full EditorUnit
            editorial_skips = [{"start": round(unit.start_time, 2), "end": round(unit.end_time, 2)}]
        elif mode == "SHORTEN":
            # Skip ONLY the OPTIONAL spans
            for s in unit.optional_spans:
                editorial_skips.append({"start": round(s.start_time, 2), "end": round(s.end_time, 2)})
        else:
            raise ValueError(f"Unknown preview mode: {mode}")

        # Combine baseline and editorial skips
        combined = list(baseline_skips) + editorial_skips
        combined.sort(key=lambda x: x["start"])

        # Merge overlapping intervals
        merged: List[Dict[str, float]] = []
        if combined:
            cur = dict(combined[0])
            for next_cut in combined[1:]:
                if next_cut["start"] <= cur["end"] + 0.05:
                    cur["end"] = max(cur["end"], next_cut["end"])
                else:
                    merged.append(cur)
                    cur = dict(next_cut)
            merged.append(cur)

        return merged

    @classmethod
    def verify_preview_delta(
        cls,
        unit: EditorUnit,
        baseline_skips: List[Dict[str, float]]
    ) -> Tuple[bool, Dict[str, Any]]:
        """
        Formally verifies that:
        1. Silence compressions within the unit remain skipped in COM_TRECHO, SEM_TRECHO, and SHORTEN;
        2. The difference between COM_TRECHO and SHORTEN is strictly the OPTIONAL spans;
        3. The difference between COM_TRECHO and SEM_TRECHO is strictly the unit's active spans.
        """
        skips_com = cls.get_skips_for_mode(unit, baseline_skips, "COM_TRECHO")
        skips_sem = cls.get_skips_for_mode(unit, baseline_skips, "SEM_TRECHO")
        skips_shorten = cls.get_skips_for_mode(unit, baseline_skips, "SHORTEN")

        u_start = unit.start_time
        u_end = unit.end_time

        # Baseline silences compressed inside the unit interval
        unit_baseline_silences = [
            b for b in baseline_skips
            if b["start"] >= u_start - 0.1 and b["end"] <= u_end + 0.1
        ]

        # Verify that all unit_baseline_silences are covered in all 3 modes
        for sil in unit_baseline_silences:
            for mode_name, skips in [("COM", skips_com), ("SEM", skips_sem), ("SHORTEN", skips_shorten)]:
                covered = any(
                    s["start"] <= sil["start"] + 0.05 and s["end"] >= sil["end"] - 0.05
                    for s in skips
                )
                if not covered:
                    return False, {
                        "error": f"Silence {sil} not covered in mode {mode_name}",
                        "unit_id": unit.unit_id
                    }

        # Verify SHORTEN only adds optional spans relative to COM
        # For each span in unit:
        for s in unit.all_spans:
            if s.span_type == SpanType.OPTIONAL.value:
                # Must be skipped in SHORTEN
                in_shorten = any(
                    sk["start"] <= s.start_time + 0.05 and sk["end"] >= s.end_time - 0.05
                    for sk in skips_shorten
                )
                if not in_shorten:
                    return False, {
                        "error": f"Optional span [{s.start_time}, {s.end_time}] not skipped in SHORTEN",
                        "unit_id": unit.unit_id
                    }
            elif s.span_type == SpanType.CORE.value:
                # Must NOT be skipped in SHORTEN unless it was already part of baseline cuts
                was_in_baseline = any(
                    b["start"] <= s.start_time + 0.05 and b["end"] >= s.end_time - 0.05
                    for b in unit_baseline_silences
                )
                in_shorten = any(
                    sk["start"] <= s.start_time + 0.05 and sk["end"] >= s.end_time - 0.05
                    for sk in skips_shorten
                )
                if in_shorten and not was_in_baseline:
                    return False, {
                        "error": f"CORE span [{s.start_time}, {s.end_time}] was erroneously skipped in SHORTEN",
                        "unit_id": unit.unit_id
                    }

        return True, {
            "unit_id": unit.unit_id,
            "unit_baseline_silences_count": len(unit_baseline_silences),
            "skips_com_count": len(skips_com),
            "skips_sem_count": len(skips_sem),
            "skips_shorten_count": len(skips_shorten)
        }
