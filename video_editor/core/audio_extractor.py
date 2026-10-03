import json
import logging
import subprocess
from pathlib import Path
from typing import Dict, Any

from video_editor.core.security import assert_safe_write_path, assert_safe_ffmpeg_output

logger = logging.getLogger(__name__)

class AudioExtractor:
    """Handles audio extraction and media metadata extraction via FFmpeg/FFprobe."""

    def __init__(self, ffmpeg_bin: str = "ffmpeg", ffprobe_bin: str = "ffprobe"):
        self.ffmpeg_bin = ffmpeg_bin
        self.ffprobe_bin = ffprobe_bin

    def get_media_info(self, video_path: str | Path) -> Dict[str, Any]:
        """Extracts media metadata (duration, resolution, fps, codecs) using ffprobe."""
        path = Path(video_path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"Video file not found: {path}")

        cmd = [
            self.ffprobe_bin,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(path)
        ]

        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
        data = json.loads(result.stdout)

        duration = 0.0
        width, height, fps = 1920, 1080, 30.0
        audio_channels, sample_rate = 2, 44100

        if "format" in data and "duration" in data["format"]:
            duration = float(data["format"]["duration"])

        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video":
                width = int(stream.get("width", width))
                height = int(stream.get("height", height))
                # Compute fps from r_frame_rate (e.g. "30000/1001" or "30/1")
                r_rate = stream.get("r_frame_rate", "30/1")
                if "/" in r_rate:
                    num, den = r_rate.split("/")
                    if float(den) > 0:
                        fps = round(float(num) / float(den), 2)
                elif r_rate:
                    fps = float(r_rate)
            elif stream.get("codec_type") == "audio":
                audio_channels = int(stream.get("channels", audio_channels))
                sample_rate = int(stream.get("sample_rate", sample_rate))

        return {
            "source_file": str(path),
            "duration": duration,
            "width": width,
            "height": height,
            "fps": fps,
            "audio_channels": audio_channels,
            "sample_rate": sample_rate
        }

    def extract_audio_wav(self, video_path: str | Path, output_wav_path: str | Path, overwrite: bool = True) -> Path:
        """Extracts audio as 16kHz mono PCM 16-bit WAV for optimal Whisper transcription."""
        v_path = Path(video_path).resolve()
        out_path = Path(output_wav_path).resolve()

        if not v_path.exists():
            raise FileNotFoundError(f"Input video file not found: {v_path}")

        # Security check: never write to D:\Videos, never overwrite source
        assert_safe_ffmpeg_output(v_path, out_path)
        assert_safe_write_path(out_path, "extração de áudio")

        out_path.parent.mkdir(parents=True, exist_ok=True)

        if out_path.exists() and not overwrite:
            logger.info("Output audio file already exists: %s", out_path)
            return out_path

        cmd = [
            self.ffmpeg_bin,
            "-y" if overwrite else "-n",
            "-i", str(v_path),
            "-vn",                      # No video
            "-acodec", "pcm_s16le",     # 16-bit PCM
            "-ar", "16000",             # 16kHz sample rate
            "-ac", "1",                 # Mono
            str(out_path)
        ]

        logger.info("Extracting audio with FFmpeg: %s", " ".join(cmd))
        process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if process.returncode != 0:
            raise RuntimeError(f"FFmpeg audio extraction failed: {process.stderr}")

        return out_path
