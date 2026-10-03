import logging
import subprocess
from pathlib import Path
from typing import List, Dict, Tuple
from config.settings import FFMPEG_VIDEO_CODEC, AUDIO_HANDLE_PADDING_MS
from video_editor.core.security import assert_safe_ffmpeg_output, assert_safe_write_path

logger = logging.getLogger(__name__)

class FFmpegRenderer:
    """
    Renders the approved rough cut from a list of KEEP time intervals using FFmpeg.
    Applies audio micro-fades to prevent audible clicks at cut points, and
    utilizes GPU NVENC acceleration where available.
    """

    def __init__(self, ffmpeg_bin: str = "ffmpeg", video_codec: str = FFMPEG_VIDEO_CODEC):
        self.ffmpeg_bin = ffmpeg_bin
        self.video_codec = video_codec

    def optimize_intervals(
        self,
        intervals: List[Dict[str, float]],
        total_duration: float,
        padding_seconds: float = AUDIO_HANDLE_PADDING_MS / 1000.0
    ) -> List[Tuple[float, float]]:
        """
        Applies padding handles and merges adjacent or overlapping intervals.
        """
        if not intervals:
            return []

        # Sort by start time
        sorted_intervals = sorted(intervals, key=lambda x: x["start"])

        # Add handles
        padded = []
        for item in sorted_intervals:
            s = max(0.0, item["start"] - padding_seconds)
            e = min(total_duration, item["end"] + padding_seconds)
            padded.append((s, e))

        # Merge overlapping
        merged = []
        curr_start, curr_end = padded[0]

        for s, e in padded[1:]:
            if s <= curr_end + 0.05:  # small tolerance
                curr_end = max(curr_end, e)
            else:
                merged.append((round(curr_start, 3), round(curr_end, 3)))
                curr_start, curr_end = s, e

        merged.append((round(curr_start, 3), round(curr_end, 3)))
        return merged

    def render_rough_cut(
        self,
        input_video: str | Path,
        keep_intervals: List[Dict[str, float]],
        output_video: str | Path,
        total_duration: float,
        padding_seconds: float = 0.0
    ) -> Path:
        in_path = Path(input_video).resolve()
        out_path = Path(output_video).resolve()

        # Security check: never write to D:\Videos, never overwrite source
        assert_safe_ffmpeg_output(in_path, out_path)
        assert_safe_write_path(out_path, "renderização do rough cut")

        out_path.parent.mkdir(parents=True, exist_ok=True)

        if not in_path.exists():
            raise FileNotFoundError(f"Input video not found: {in_path}")

        merged_intervals = self.optimize_intervals(keep_intervals, total_duration, padding_seconds=padding_seconds)
        if not merged_intervals:
            raise ValueError("No KEEP intervals provided for rendering rough cut.")


        logger.info(f"Rendering rough cut with {len(merged_intervals)} merged segments...")

        # Build FFmpeg filter_complex
        filter_parts = []
        concat_inputs = []

        fade_dur = 0.015  # 15ms audio crossfade handle

        for i, (start, end) in enumerate(merged_intervals):
            dur = max(0.05, end - start)
            # Video trim
            filter_parts.append(
                f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[v{i}]"
            )
            # Audio trim with micro fade in / out
            fade_out_start = max(0.0, dur - fade_dur)
            filter_parts.append(
                f"[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS,"
                f"afade=t=in:st=0:d={fade_dur:.3f},"
                f"afade=t=out:st={fade_out_start:.3f}:d={fade_dur:.3f}[a{i}]"
            )
            concat_inputs.append(f"[v{i}][a{i}]")

        n_segs = len(merged_intervals)
        filter_parts.append(f"{''.join(concat_inputs)}concat=n={n_segs}:v=1:a=1[outv][outa]")
        filter_str = "; ".join(filter_parts)

        # Assemble FFmpeg command
        def build_cmd(codec: str) -> List[str]:
            return [
                self.ffmpeg_bin,
                "-y",
                "-i", str(in_path),
                "-filter_complex", filter_str,
                "-map", "[outv]",
                "-map", "[outa]",
                "-c:v", codec,
                "-preset", "p4" if "nvenc" in codec else "fast",
                "-c:a", "aac",
                "-b:a", "192k",
                str(out_path)
            ]

        # Try NVENC first, fall back to libx264 if hardware encoder is unavailable
        cmd = build_cmd(self.video_codec)
        logger.info("Executing render command: %s", " ".join(cmd[:8]) + " ...")
        process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        if process.returncode != 0:
            logger.warning(f"Render with {self.video_codec} failed ({process.stderr[:200]}). Falling back to libx264...")
            cmd = build_cmd("libx264")
            process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if process.returncode != 0:
                raise RuntimeError(f"FFmpeg rendering failed: {process.stderr}")

        logger.info(f"Rough cut successfully rendered: {out_path}")
        return out_path
