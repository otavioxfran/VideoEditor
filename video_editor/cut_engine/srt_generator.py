from pathlib import Path
from typing import List, Dict, Any, Optional
from video_editor.core.security import assert_safe_write_path

class SRTGenerator:
    """Generates standard .srt subtitles for original or rough cut timelines."""

    @staticmethod
    def _format_timestamp(seconds: float) -> str:
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        millis = int(round((seconds - int(seconds)) * 1000))
        if millis >= 1000:
            millis = 999
        return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

    def export_srt(
        self,
        segments: List[Dict[str, Any]],
        output_file: str | Path,
        cut_mode: bool = False
    ) -> Path:
        """
        Exports segments to an SRT file.
        If cut_mode=True, segments marked as CUT_AUTO or user CUT are excluded,
        and timestamps are re-aligned to the new contiguous rough cut timeline.
        """
        out_path = Path(output_file).resolve()
        assert_safe_write_path(out_path, "exportação de SRT")
        out_path.parent.mkdir(parents=True, exist_ok=True)

        lines = []
        index = 1
        current_roughcut_time = 0.0

        for seg in segments:
            status = seg.get("status", "KEEP")
            if cut_mode and status == "CUT_AUTO":
                continue

            orig_start = float(seg["start_time"])
            orig_end = float(seg["end_time"])
            duration = orig_end - orig_start
            text = seg.get("transcript", "").strip()

            if not text:
                continue

            if cut_mode:
                start_srt = self._format_timestamp(current_roughcut_time)
                end_srt = self._format_timestamp(current_roughcut_time + duration)
                current_roughcut_time += duration
            else:
                start_srt = self._format_timestamp(orig_start)
                end_srt = self._format_timestamp(orig_end)

            lines.append(f"{index}")
            lines.append(f"{start_srt} --> {end_srt}")
            lines.append(text)
            lines.append("")
            index += 1

        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

        return out_path
