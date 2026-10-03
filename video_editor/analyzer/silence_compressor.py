import re
import logging
from typing import List, Dict, Any, Optional
from config.settings import (
    SILENCE_MIN_KEEP_DURATION,
    SILENCE_POSSIBLE_CUT_THRESHOLD,
    SILENCE_TARGET_COMPRESSED,
    BEFORE_SPEECH_PADDING_SEC,
    AFTER_SPEECH_PADDING_SEC,
    load_rule_file
)

logger = logging.getLogger(__name__)

class SilenceCompressor:
    """
    Conservative silence compressor that preserves human conversational cadence,
    distinguishes creative/dramatic pauses from dead recording holes, and compresses
    excessive pauses without robotic jump cuts.
    """

    def __init__(
        self,
        min_silence_keep: float = SILENCE_MIN_KEEP_DURATION,
        possible_cut_threshold: float = SILENCE_POSSIBLE_CUT_THRESHOLD,
        target_compressed_silence: float = SILENCE_TARGET_COMPRESSED,
        before_speech_padding: float = BEFORE_SPEECH_PADDING_SEC,
        after_speech_padding: float = AFTER_SPEECH_PADDING_SEC,
        auto_compress_candidates: bool = True
    ):
        self.min_silence_keep = min_silence_keep
        self.possible_cut_threshold = possible_cut_threshold
        self.target_compressed_silence = target_compressed_silence
        self.before_speech_padding = before_speech_padding
        self.after_speech_padding = after_speech_padding
        self.auto_compress_candidates = auto_compress_candidates


        # Load reset and creative pause rules
        verbal_cfg = load_rule_file("verbal_resets.json")
        creative_cfg = load_rule_file("creative_pauses.json")
        self.exact_markers = [m.lower() for m in verbal_cfg.get("exact_markers", [])]
        self.regex_patterns = [
            re.compile(p, re.IGNORECASE) for p in verbal_cfg.get("regex_patterns", [])
        ]
        self.creative_markers = [
            m.lower() for m in creative_cfg.get("creative_pause_markers", [])
        ]

    def _is_retake_context(self, s1: Dict[str, Any], s2: Dict[str, Any]) -> bool:
        """
        Detects if silence is between an abandoned attempt and a retake.
        When speech -> silence -> 'não, pera' -> retake, the silence can be cut
        along with the discarded attempt.
        """
        if s1.get("status") == "CUT_AUTO" or s1.get("rule_matched") in ["VERBAL_RESET", "ABANDONED_FALSE_START", "VERBATIM_REPETITION"]:
            return True
        if s2.get("status") == "CUT_AUTO" or s2.get("rule_matched") in ["VERBAL_RESET", "ABANDONED_FALSE_START"]:
            return True

        text2 = s2.get("transcript", "").strip().lower()
        # Direct restart words
        restart_regex = re.compile(r"^(não|pera|espera|vou de novo|errei|opa|calma)\b", re.IGNORECASE)
        if restart_regex.search(text2):
            return True

        for m in self.exact_markers:
            if m in text2:
                return True

        for p in self.regex_patterns:
            if p.search(text2):
                return True

        return False

    def _is_creative_or_rhythmic_pause(self, s1: Dict[str, Any], gap_duration: float) -> bool:
        """
        Evaluates rhythm protection rules:
        - rhetorical questions (? / né? / sabe?)
        - dramatic pause (... / !)
        - punchline or ironic deadpan from persona
        - short punchy phrase followed by silence (emphasis)
        - conclusion or strong transition markers
        - already classified as CREATIVE_PAUSE
        """
        if s1.get("category") == "CREATIVE_PAUSE" or s1.get("silence_classification") == "CREATIVE_PAUSE":
            return True

        text1 = s1.get("transcript", "").strip()
        if not text1:
            return False

        lower1 = text1.lower()

        # Rhetorical questions
        if text1.endswith("?") or any(cue in lower1 for cue in ["né?", "sabe?", "entendeu?", "certo?", "por que?", "como assim?"]):
            return True

        # Dramatic pause / exclamation
        if text1.endswith("...") or text1.endswith("!"):
            return True

        # Conclusion / transition
        conclusion_cues = ["ou seja", "em fim", "resumo", "conclusão", "é isso", "no fim das contas"]
        if any(lower1.startswith(c) or lower1.endswith(c) for c in conclusion_cues):
            return True

        # Strong numbers or metrics followed by pause (e.g. "90 milhões", "80 reais", "50")
        if re.search(r"\b(\d+|milhões|bilhões|mil|reais|dólares|por cento)\b", lower1) and len(lower1.split()) <= 6:
            return True

        # Short punchy phrase (<= 3 words) followed by deliberate pause with dramatic/ironic words
        words = lower1.split()
        dramatic_cues = ["exato", "óbvio", "genial", "perfeito", "parabéns", "nunca", "jamais", "nada", "caralho", "droga", "merda"]
        if len(words) <= 3 and any(w in words for w in dramatic_cues):
            return True

        # Check PERSONA.md editorial cues
        try:
            from video_editor.core.persona import load_persona
            persona = load_persona()
            if persona.is_active:

                ironic_cues = ["né", "pois é", "óbvio", "perfeito", "genial", "exatamente", "parabéns"]
                if any(words and words[-1].lower() == cue for cue in ironic_cues):
                    return True
                if any(w in lower1 for w in ["piada", "absurdo", "ridículo", "teatro", "loucura"]):
                    return True
        except Exception:
            pass

        return False

    def analyze_silences(
        self,
        segments: List[Dict[str, Any]],
        total_duration: float,
        vad_silences: Optional[List[Dict[str, float]]] = None
    ) -> List[Dict[str, Any]]:
        """
        Scans all silence intervals across the video:
        - Initial silence before speech
        - Gaps between segments
        - Final silence after speech
        Returns structured silence entries for review and compression.
        """
        if not segments:
            return []

        silence_gaps: List[Dict[str, Any]] = []
        silence_id = 1

        # 1. Initial silence
        first_seg = segments[0]
        init_gap = first_seg.get("start_time", 0.0)
        if init_gap >= self.min_silence_keep:
            s_cat = "SILENCE_COMPRESSION_CANDIDATE" if init_gap > self.possible_cut_threshold else "POSSIBLE_SILENCE_CUT"
            sugg_action = "COMPRESS" if init_gap > self.possible_cut_threshold else "KEEP"
            # Leave ~0.65s breath before first word
            cut_start = 0.0
            cut_end = max(0.0, round(init_gap - self.before_speech_padding - 0.45, 2))
            time_saved = round(cut_end - cut_start, 2) if cut_end > cut_start else 0.0

            init_status = "COMPRESS" if (self.auto_compress_candidates and s_cat == "SILENCE_COMPRESSION_CANDIDATE" and time_saved > 0) else "KEEP"

            silence_gaps.append({
                "id": silence_id,
                "start_time": 0.0,
                "end_time": round(init_gap, 2),
                "original_duration": round(init_gap, 2),
                "suggested_duration": round(init_gap - time_saved, 2) if sugg_action == "COMPRESS" else round(init_gap, 2),
                "cut_start_time": cut_start if sugg_action == "COMPRESS" and time_saved > 0 else None,
                "cut_end_time": cut_end if sugg_action == "COMPRESS" and time_saved > 0 else None,
                "time_saved_if_compressed": time_saved,
                "category": s_cat,
                "suggested_action": sugg_action,
                "status": init_status,
                "reason": f"Silêncio inicial antes da primeira fala ({init_gap:.1f}s)",
                "prev_segment_id": None,
                "prev_transcript": None,
                "next_segment_id": first_seg.get("id", 1),
                "next_transcript": first_seg.get("transcript"),
                "protected_by_creative": False
            })

            silence_id += 1

        # 2. Gaps between consecutive segments
        n = len(segments)
        for i in range(n - 1):
            s1 = segments[i]
            s2 = segments[i + 1]

            gap_start = s1.get("end_time", 0.0)
            gap_end = s2.get("start_time", 0.0)
            gap_dur = round(gap_end - gap_start, 2)

            if gap_dur < self.min_silence_keep:
                # Silences < 1.0s are natural pauses, kept automatically without review noise
                continue

            text1 = s1.get("transcript", "").strip()
            text2 = s2.get("transcript", "").strip()

            is_retake = self._is_retake_context(s1, s2)
            is_creative = self._is_creative_or_rhythmic_pause(s1, gap_dur)

            # Rule precedence: CREATIVE_PAUSE always beats SILENCE_COMPRESSION
            if is_creative:
                category = "CREATIVE_PAUSE"
                suggested_action = "KEEP"
                protected = True
                suggested_dur = gap_dur
                cut_start = None
                cut_end = None
                time_saved = 0.0
                reason = "Pausa com valor retórico, punchline ou cadência reflexiva (protegida)"

            elif is_retake:
                category = "RETAKE_SILENCE"
                suggested_action = "COMPRESS"
                protected = False
                suggested_dur = 0.20
                cut_start = round(gap_start + self.after_speech_padding, 2)
                cut_end = round(gap_end - self.before_speech_padding, 2)
                time_saved = round(max(0.0, cut_end - cut_start), 2)
                reason = "Silêncio adjacente a reinício verbal / retake descartado"

            elif gap_dur <= self.possible_cut_threshold:
                # 1.0s to 2.5s: POSSIBLE_SILENCE_CUT, KEEP by default
                category = "POSSIBLE_SILENCE_CUT"
                suggested_action = "KEEP"
                protected = False
                suggested_dur = gap_dur
                cut_start = round(gap_start + self.after_speech_padding, 2)
                cut_end = round(gap_end - self.before_speech_padding, 2)
                time_saved = round(max(0.0, cut_end - cut_start), 2)
                reason = f"Pausa natural ({gap_dur:.1f}s) - mantida por padrão para preservar ritmo humano"

            else:
                # > 2.5s: SILENCE_COMPRESSION_CANDIDATE
                category = "SILENCE_COMPRESSION_CANDIDATE"
                suggested_action = "COMPRESS"
                protected = False
                suggested_dur = round(self.target_compressed_silence, 2)
                # Keep ~0.35s after speech and ~0.30s before speech
                cut_start = round(gap_start + self.after_speech_padding + 0.13, 2)
                cut_end = round(gap_end - self.before_speech_padding - 0.14, 2)
                if cut_end <= cut_start:
                    cut_start = None
                    cut_end = None
                    time_saved = 0.0
                else:
                    time_saved = round(cut_end - cut_start, 2)
                reason = f"Silêncio prolongado ({gap_dur:.1f}s) - sugestão de comprimir para {suggested_dur}s"

            # Status in AUTO_ROUGH_CUT:
            # - SILENCE_COMPRESSION_CANDIDATE & RETAKE_SILENCE -> COMPRESS
            # - POSSIBLE_SILENCE_CUT, CREATIVE_PAUSE, KEEP -> KEEP
            gap_status = "COMPRESS" if (self.auto_compress_candidates and category in ["SILENCE_COMPRESSION_CANDIDATE", "RETAKE_SILENCE"] and time_saved > 0) else "KEEP"

            silence_gaps.append({
                "id": silence_id,
                "start_time": round(gap_start, 2),
                "end_time": round(gap_end, 2),
                "original_duration": gap_dur,
                "suggested_duration": suggested_dur,
                "cut_start_time": cut_start,
                "cut_end_time": cut_end,
                "time_saved_if_compressed": time_saved,
                "category": category,
                "suggested_action": suggested_action,
                "status": gap_status,
                "reason": reason,
                "prev_segment_id": s1.get("id"),
                "prev_transcript": text1,
                "next_segment_id": s2.get("id"),
                "next_transcript": text2,
                "protected_by_creative": protected
            })
            silence_id += 1

        # 3. Final silence after last segment
        last_seg = segments[-1]
        last_end = last_seg.get("end_time", 0.0)
        final_gap = round(total_duration - last_end, 2)
        if final_gap >= self.min_silence_keep:
            f_cat = "SILENCE_COMPRESSION_CANDIDATE" if final_gap > self.possible_cut_threshold else "POSSIBLE_SILENCE_CUT"
            sugg_action = "COMPRESS" if final_gap > self.possible_cut_threshold else "KEEP"
            cut_start = round(last_end + self.after_speech_padding + 0.50, 2)
            cut_end = round(total_duration, 2)
            time_saved = round(max(0.0, cut_end - cut_start), 2)
            final_status = "COMPRESS" if (self.auto_compress_candidates and f_cat == "SILENCE_COMPRESSION_CANDIDATE" and time_saved > 0) else "KEEP"

            silence_gaps.append({
                "id": silence_id,
                "start_time": round(last_end, 2),
                "end_time": round(total_duration, 2),
                "original_duration": final_gap,
                "suggested_duration": round(final_gap - time_saved, 2) if sugg_action == "COMPRESS" else final_gap,
                "cut_start_time": cut_start if sugg_action == "COMPRESS" and time_saved > 0 else None,
                "cut_end_time": cut_end if sugg_action == "COMPRESS" and time_saved > 0 else None,
                "time_saved_if_compressed": time_saved,
                "category": f_cat,
                "suggested_action": sugg_action,
                "status": final_status,
                "reason": f"Silêncio final após o término da fala ({final_gap:.1f}s)",
                "prev_segment_id": last_seg.get("id"),
                "prev_transcript": last_seg.get("transcript"),
                "next_segment_id": None,
                "next_transcript": None,
                "protected_by_creative": False
            })


        return silence_gaps
