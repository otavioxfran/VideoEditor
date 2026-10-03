import re
import difflib
import logging
from typing import List, Dict, Any, Tuple
from config.settings import load_rule_file, CREATIVE_PAUSES
from video_editor.analyzer.base import SegmentCategory
from video_editor.analyzer.retake_detector import RetakeDetectorV2

logger = logging.getLogger(__name__)

class MechanicalAnalyzer:
    """
    Identifies purely mechanical flaws: verbal resets, abandoned false starts,
    immediate retakes, and repetitions.
    Follows a strictly conservative philosophy: never cut anything uncertain.
    """

    def __init__(self):
        verbal_cfg = load_rule_file("verbal_resets.json")
        creative_cfg = load_rule_file("creative_pauses.json")
        self.exact_markers = [m.lower() for m in verbal_cfg.get("exact_markers", [])]
        self.regex_patterns = [
            re.compile(p, re.IGNORECASE) for p in verbal_cfg.get("regex_patterns", [])
        ]
        self.creative_markers = [
            m.lower() for m in creative_cfg.get("creative_pause_markers", [])
        ]
        self.retake_detector = RetakeDetectorV2()

    def _normalize_text(self, text: str) -> str:
        cleaned = re.sub(r"[^\w\s]", "", text.lower()).strip()
        return re.sub(r"\s+", " ", cleaned)

    def _similarity_ratio(self, text_a: str, text_b: str) -> float:
        norm_a = self._normalize_text(text_a)
        norm_b = self._normalize_text(text_b)
        if not norm_a or not norm_b:
            return 0.0
        matcher = difflib.SequenceMatcher(None, norm_a.split(), norm_b.split())
        return matcher.ratio()

    def is_verbal_reset(self, text: str) -> Tuple[bool, str]:
        norm = self._normalize_text(text)
        for marker in self.exact_markers:
            if marker in norm:
                return True, f"Marcador de reinício verbal ('{marker}')"

        for pattern in self.regex_patterns:
            match = pattern.search(text)
            if match:
                return True, f"Padrão de reinício verbal ('{match.group(0)}')"

        return False, ""

    def is_creative_pause_context(self, text: str) -> bool:
        """
        Returns True if the text ends with cues indicating a deliberate pause.
        Uses PERSONA.md context to protect intentional punchlines, deadpan timing,
        and rhetorical questions from false-positive silence flags.
        """
        stripped = text.strip()
        if stripped.endswith("?") or stripped.endswith("...") or stripped.endswith("!"):
            return True
        norm = self._normalize_text(stripped)
        for marker in self.creative_markers:
            if norm.endswith(marker) or marker in norm.split()[-3:]:
                return True

        # Check PERSONA.md guidance
        try:
            from video_editor.core.persona import load_persona
            persona = load_persona()
            if persona.is_active and ("punchline" in persona.content.lower() or "deadpan" in persona.content.lower() or "pausas podem ser intencionais" in persona.content.lower()):
                # Humorous, sarcastic or deadpan punchline indicators
                ironic_cues = ["né", "pois é", "entendeu", "maravilha", "sabe", "óbvio", "perfeito", "genial", "exatamente", "parabéns"]
                words = norm.split()
                if any(words and words[-1] == cue for cue in ironic_cues):
                    return True
                # Short punchy statement preceding a gap is often a deadpan joke
                if len(words) >= 2 and len(words) <= 7 and any(w in norm for w in ["merda", "porra", "droga", "piada", "absurdo", "ridículo", "teatro"]):
                    return True
        except Exception:
            pass

        return False

    def analyze_segments(self, segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        n = len(segments)

        # 1. Verbal reset check on current segment
        for i in range(n):
            seg = segments[i]
            text = seg.get("transcript", "")
            is_reset, reset_reason = self.is_verbal_reset(text)
            if is_reset:
                seg["category"] = SegmentCategory.CUT_AUTO.value
                seg["status"] = "CUT_AUTO"
                seg["cut_reason"] = reset_reason
                seg["rule_matched"] = "VERBAL_RESET"

                # Check if previous segment was an abandoned false start preceding this reset
                if i > 0 and segments[i - 1]["status"] == "KEEP":
                    prev_seg = segments[i - 1]
                    prev_words = prev_seg.get("words", [])
                    # Short segment before reset is likely the failed start
                    if len(prev_words) <= 6 or (prev_seg["end_time"] - prev_seg["start_time"]) <= 2.5:
                        prev_seg["category"] = SegmentCategory.CUT_AUTO.value
                        prev_seg["status"] = "CUT_AUTO"
                        prev_seg["cut_reason"] = "Falso começo abandonado antes de reinício verbal"
                        prev_seg["rule_matched"] = "ABANDONED_FALSE_START"

        # 2. Retake / Repetition / Prefix Containment analysis via RetakeDetectorV2
        self.retake_detector.process_segments(segments)

        # 3. Check silence before segment
        for i in range(n):
            seg = segments[i]
            silence_before = seg.get("silence_before", 0.0)
            if silence_before >= 1.5:
                # Check if preceding segment had a creative pause cue
                prev_text = segments[i - 1].get("transcript", "") if i > 0 else ""
                if self.is_creative_pause_context(prev_text):
                    # Protected creative pause
                    seg["silence_classification"] = SegmentCategory.CREATIVE_PAUSE.value
                else:
                    seg["silence_classification"] = SegmentCategory.ACCIDENTAL_SILENCE.value
                    if silence_before >= 3.0 and seg["status"] == "KEEP":
                        seg["category"] = SegmentCategory.POSSIBLE_CUT.value
                        seg["cut_reason"] = f"Pausa acústica longa ({silence_before:.1f}s) sem evidência cômica evidente"
                        seg["rule_matched"] = "LONG_SILENCE_CANDIDATE"

        return segments
