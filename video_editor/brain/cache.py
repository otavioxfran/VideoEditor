import json
import hashlib
import logging
from pathlib import Path
from typing import Optional

from video_editor.brain.schema import VideoContextDoc, ProvenanceMeta

logger = logging.getLogger(__name__)


def compute_sha256(content: str) -> str:
    """Computes hexadecimal SHA-256 hash of a string."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def is_context_cache_valid(
    cache_path: Path,
    current_transcript_hash: str,
    current_persona_hash: str,
    expected_prompt_version: str,
    expected_model: str
) -> bool:
    """
    Validates cache freshness based on transcript, persona, prompt version, and model.
    If any input changed, cache is considered stale.
    """
    if not cache_path.exists():
        return False

    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        prov = data.get("provenance", {})

        return (
            prov.get("transcript_hash") == current_transcript_hash and
            prov.get("persona_hash") == current_persona_hash and
            prov.get("prompt_version") == expected_prompt_version and
            prov.get("model") == expected_model
        )
    except Exception as e:
        logger.debug(f"Failed to read context cache at {cache_path}: {e}")
        return False


def load_cached_video_context(cache_path: Path) -> Optional[VideoContextDoc]:
    """Loads VideoContextDoc from cache file."""
    if not cache_path.exists():
        return None
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return VideoContextDoc.model_validate(data)
    except Exception as e:
        logger.warning(f"Error validating cached video context: {e}")
        return None


def save_video_context(context_doc: VideoContextDoc, cache_path: Path) -> None:
    """Saves VideoContextDoc to JSON cache file."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        f.write(context_doc.model_dump_json(indent=2))
    logger.info(f"Saved VideoContextDoc to {cache_path}.")
