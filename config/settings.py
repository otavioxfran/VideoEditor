import os
import json
from pathlib import Path
from typing import Dict, Any

BASE_DIR = Path(__file__).resolve().parent.parent
RULES_DIR = BASE_DIR / "config" / "rules"

# Source & Workspace directories
SOURCE_VIDEOS_DIR = Path(os.getenv("SOURCE_VIDEOS_DIR", "D:/Videos")).resolve()
JOBS_DIR = Path(os.getenv("JOBS_DIR", str(BASE_DIR / "jobs"))).resolve()
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}

# Whisper settings
DEFAULT_WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small") # small, medium, large-v3
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cuda") # cuda or cpu
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "float16") # float16 or int8_float16 or int8

# Video rendering settings
FFMPEG_VIDEO_CODEC = os.getenv("FFMPEG_VIDEO_CODEC", "h264_nvenc") # h264_nvenc, libx264
AUDIO_HANDLE_PADDING_MS = int(os.getenv("AUDIO_HANDLE_PADDING_MS", "60")) # padding in ms to avoid chopping words
AUDIO_CROSSFADE_MS = int(os.getenv("AUDIO_CROSSFADE_MS", "15")) # micro crossfade to avoid popping clicks

# Silence Compression settings (conservative human pacing)
SILENCE_MIN_KEEP_DURATION = float(os.getenv("SILENCE_MIN_KEEP_DURATION", "1.0")) # <1.0s is KEEP
SILENCE_POSSIBLE_CUT_THRESHOLD = float(os.getenv("SILENCE_POSSIBLE_CUT_THRESHOLD", "2.5")) # 1.0-2.5s is POSSIBLE_SILENCE_CUT
SILENCE_TARGET_COMPRESSED = float(os.getenv("SILENCE_TARGET_COMPRESSED", "0.65")) # Target compressed silence (~0.6-0.7s)
BEFORE_SPEECH_PADDING_SEC = float(os.getenv("BEFORE_SPEECH_PADDING_SEC", "0.16")) # 160ms (120-200ms)
AFTER_SPEECH_PADDING_SEC = float(os.getenv("AFTER_SPEECH_PADDING_SEC", "0.22")) # 220ms (180-300ms)


# Server settings
SERVER_HOST = os.getenv("SERVER_HOST", "127.0.0.1")
SERVER_PORT = int(os.getenv("SERVER_PORT", "8765"))

# Local LLM Lifecycle & Resource Management
LOCAL_LLM_IDLE_UNLOAD_SECONDS = int(os.getenv("LOCAL_LLM_IDLE_UNLOAD_SECONDS", "90"))
LOCAL_LLM_SAFETY_RESERVE_MB = int(os.getenv("LOCAL_LLM_SAFETY_RESERVE_MB", "2000"))
LOCAL_LLM_MIN_FREE_RAM_MB = LOCAL_LLM_SAFETY_RESERVE_MB
LOCAL_LLM_DEFAULT_MODEL = os.getenv("LOCAL_LLM_MODEL", "qwen3.5-4b-abliterated")

def load_rule_file(filename: str) -> Dict[str, Any]:
    file_path = RULES_DIR / filename
    if file_path.exists():
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}

VERBAL_RESETS = load_rule_file("verbal_resets.json")
PRIVACY_PATTERNS = load_rule_file("privacy_patterns.json")
LEGAL_KEYWORDS = load_rule_file("legal_keywords.json")
YT_POLICY = load_rule_file("yt_policy.json")
CREATIVE_PAUSES = load_rule_file("creative_pauses.json")
