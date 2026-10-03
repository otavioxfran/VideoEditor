import re
import logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

class Segmenter:
    """
    Splits and refines raw Whisper transcription segments into clear sentence-level
    intervals with exact boundary timestamps and silence gaps.
    """

    def __init__(self, max_pause_within_segment: float = 1.2):
        self.max_pause_within_segment = max_pause_within_segment

    def segment_transcript(
        self,
        whisper_segments: List[Dict[str, Any]],
        silences: Optional[List[Dict[str, float]]] = None
    ) -> List[Dict[str, Any]]:
        """
        Processes Whisper segments, breaks at long pauses or sentence boundaries,
        and produces structured segments for analysis.
        """
        all_words = []
        for s in whisper_segments:
            all_words.extend(s.get("words", []))

        # If no word-level timestamps were generated, fall back to segment-level
        if not all_words:
            refined_segments = []
            for i, s in enumerate(whisper_segments):
                refined_segments.append({
                    "id": i + 1,
                    "start_time": s["start"],
                    "end_time": s["end"],
                    "transcript": s["text"],
                    "words": [],
                    "silence_before": 0.0,
                    "category": "KEEP",
                    "status": "KEEP"
                })
            return refined_segments

        # Group words into sentence-like segments based on punctuation and pauses
        sentence_end_regex = re.compile(r"[.?!…;]$")
        segments = []
        current_words = []
        seg_id = 1
        last_end_time = 0.0

        for i, word_info in enumerate(all_words):
            word_str = word_info["word"]
            start = word_info["start"]
            end = word_info["end"]

            # Check pause from last word
            if current_words:
                prev_end = current_words[-1]["end"]
                pause = start - prev_end
                is_sentence_end = bool(sentence_end_regex.search(current_words[-1]["word"]))
                
                # Split condition: significant pause or sentence punctuation
                if pause >= self.max_pause_within_segment or is_sentence_end:
                    text = " ".join(w["word"] for w in current_words).strip()
                    seg_start = current_words[0]["start"]
                    seg_end = current_words[-1]["end"]
                    silence_before = max(0.0, round(seg_start - last_end_time, 3))

                    segments.append({
                        "id": seg_id,
                        "start_time": seg_start,
                        "end_time": seg_end,
                        "transcript": text,
                        "words": list(current_words),
                        "silence_before": silence_before,
                        "category": "KEEP",
                        "status": "KEEP"
                    })
                    seg_id += 1
                    last_end_time = seg_end
                    current_words = []

            current_words.append(word_info)

        # Flush any remaining words
        if current_words:
            text = " ".join(w["word"] for w in current_words).strip()
            seg_start = current_words[0]["start"]
            seg_end = current_words[-1]["end"]
            silence_before = max(0.0, round(seg_start - last_end_time, 3))

            segments.append({
                "id": seg_id,
                "start_time": seg_start,
                "end_time": seg_end,
                "transcript": text,
                "words": list(current_words),
                "silence_before": silence_before,
                "category": "KEEP",
                "status": "KEEP"
            })

        return segments
