import re
from pathlib import Path
from typing import Optional

# Regex matching typical OBS/camera/recording timestamps and generic patterns:
# e.g., 2026-09-26 21-22-22, 2026_09_26_21_22_22, 2026-09-26, etc.
OBS_TIMESTAMP_PATTERN = re.compile(
    r"^\d{4}[-_ ]\d{2}[-_ ]\d{2}(?:[-_ ]\d{2}[-_ ]\d{2}[-_ ]\d{2})?$"
)

GENERIC_FILENAME_PATTERN = re.compile(
    r"^(video|rec|recording|gravacao|clip|input|output|roughcut|v\d+)[-_0-9]*$",
    re.IGNORECASE
)

PURE_DIGITS_OR_DATES = re.compile(
    r"^[\d\s\-_.:]+$"
)

def is_semantically_empty_filename(filename_or_path: str) -> bool:
    """
    Returns True if the filename is an automated timestamp (e.g. OBS recording)
    or generic placeholder with no inherent semantic topic value.
    """
    if not filename_or_path:
        return True
    stem = Path(filename_or_path).stem.strip()
    if not stem:
        return True
    if OBS_TIMESTAMP_PATTERN.match(stem):
        return True
    if GENERIC_FILENAME_PATTERN.match(stem):
        return True
    if PURE_DIGITS_OR_DATES.match(stem):
        return True
    return False

def sanitize_topic_or_title(
    text: str,
    source_filename: Optional[str] = None
) -> str:
    """
    Verifies that text does not contain raw filename stems or meaningless timestamps.
    If it violates the rule, raises a ValueError or replaces with safe placeholder.
    """
    if not text:
        return ""
    if source_filename:
        stem = Path(source_filename).stem.strip()
        if stem and stem.lower() in text.lower():
            return "Tema semântico pendente de validação"
    if OBS_TIMESTAMP_PATTERN.search(text) or PURE_DIGITS_OR_DATES.match(text.strip()):
        return "Tema semântico pendente de validação"
    return text.strip()
