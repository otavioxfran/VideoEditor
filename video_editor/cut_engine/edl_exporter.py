from pathlib import Path
from typing import List, Dict, Any
from video_editor.core.security import assert_safe_write_path

class EDLExporter:
    """
    Exports decision markers to CMX 3600 EDL format for DaVinci Resolve or Adobe Premiere.
    Allows professional editors to inspect flagged risks as timeline markers.
    """

    @staticmethod
    def _seconds_to_timecode(seconds: float, fps: float = 30.0) -> str:
        total_frames = int(round(seconds * fps))
        frames = total_frames % int(fps)
        total_seconds = total_frames // int(fps)
        secs = total_seconds % 60
        mins = (total_seconds // 60) % 60
        hours = total_seconds // 3600
        return f"{hours:02d}:{mins:02d}:{secs:02d}:{frames:02d}"

    def export_edl(
        self,
        flags: List[Dict[str, Any]],
        output_file: str | Path,
        fps: float = 30.0,
        title: str = "REVIEW_MARKERS"
    ) -> Path:
        out_path = Path(output_file).resolve()
        assert_safe_write_path(out_path, "exportação de EDL")
        out_path.parent.mkdir(parents=True, exist_ok=True)

        lines = [
            f"TITLE: {title}",
            "FCM: NON-DROP FRAME",
            ""
        ]

        for i, flag in enumerate(flags, start=1):
            start_tc = self._seconds_to_timecode(float(flag["start_time"]), fps)
            end_tc = self._seconds_to_timecode(float(flag["end_time"]), fps)
            cat = flag.get("category", "REVIEW")
            risk = flag.get("risk_level", "MED")
            reason = flag.get("reason", "").replace("\n", " ")

            lines.append(f"{i:03d}  AX       V     C        {start_tc} {end_tc} {start_tc} {end_tc}")
            lines.append(f"* FROM CLIP: {cat}_{risk}")
            lines.append(f"* COMMENT: [{risk}] {reason}")
            lines.append("")

        with open(out_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

        return out_path
