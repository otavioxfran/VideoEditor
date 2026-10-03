import re
import logging
import subprocess
from pathlib import Path
from typing import List, Dict

logger = logging.getLogger(__name__)

class SilenceDetector:
    """Detects silence intervals using FFmpeg's silencedetect filter."""

    def __init__(self, ffmpeg_bin: str = "ffmpeg"):
        self.ffmpeg_bin = ffmpeg_bin

    def detect_silences(
        self,
        audio_path: str | Path,
        noise_threshold_db: float = -32.0,
        min_silence_duration: float = 0.8
    ) -> List[Dict[str, float]]:
        """
        Parses FFmpeg silencedetect output to find non-speech quiet intervals.
        Returns list of dicts: [{'start': 1.25, 'end': 3.10, 'duration': 1.85}]
        """
        path = Path(audio_path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"Audio file not found: {path}")

        cmd = [
            self.ffmpeg_bin,
            "-i", str(path),
            "-af", f"silencedetect=noise={noise_threshold_db}dB:d={min_silence_duration}",
            "-f", "null",
            "-"
        ]

        logger.info("Running silence detection: %s", " ".join(cmd))
        process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        stderr_output = process.stderr

        silences = []
        silence_start = None

        start_regex = re.compile(r"silence_start:\s*([0-9.]+)")
        end_regex = re.compile(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)")

        for line in stderr_output.splitlines():
            start_match = start_regex.search(line)
            if start_match:
                silence_start = float(start_match.group(1))

            end_match = end_regex.search(line)
            if end_match:
                silence_end = float(end_match.group(1))
                duration = float(end_match.group(2))
                if silence_start is None:
                    silence_start = max(0.0, silence_end - duration)
                silences.append({
                    "start": round(silence_start, 3),
                    "end": round(silence_end, 3),
                    "duration": round(duration, 3)
                })
                silence_start = None

        return silences
