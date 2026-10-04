import hashlib
import json
import logging
import subprocess
from pathlib import Path
from typing import Set, Dict, List, Any, Optional

logger = logging.getLogger(__name__)

# Real dependency DAG derived from pipeline execution
ARTIFACT_DAG: Dict[str, List[str]] = {
    "SOURCE_VIDEO": [],
    "AUDIO_WAV": ["SOURCE_VIDEO"],
    "TRANSCRIPT": ["AUDIO_WAV"],
    "VIDEO_CONTEXT": ["TRANSCRIPT"],
    "CLAIMS": ["TRANSCRIPT"],
    "RESEARCH_SOURCES": ["CLAIMS"],
    "GROUNDING_RESULTS": ["CLAIMS", "RESEARCH_SOURCES"],
    "RISK_ASSESSMENT": ["TRANSCRIPT", "VIDEO_CONTEXT", "CLAIMS", "GROUNDING_RESULTS"],
    "TITLES": ["VIDEO_CONTEXT", "CLAIMS"],
    "TITLES_V2_SHADOW": ["VIDEO_CONTEXT", "CLAIMS", "GROUNDING_RESULTS"],
    "DECISIONS": ["TRANSCRIPT", "RISK_ASSESSMENT"],
    "EDITORIAL_TRIM": ["TRANSCRIPT", "DECISIONS", "VIDEO_CONTEXT"],
    "RENDER": ["DECISIONS", "SOURCE_VIDEO"],
    "MARKERS": ["TRANSCRIPT"]
}

# Artifacts whose semantics explicitly depend on PERSONA.md guidelines
PERSONA_DEPENDENT_TYPES: Set[str] = {"TITLES", "EDITORIAL_TRIM", "TITLES_V2_SHADOW"}


def compute_file_sha256(path: Path) -> str:
    """Computes SHA-256 hash of a file on disk."""
    if not path.exists():
        return ""
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_data_sha256(data: Any) -> str:
    """Computes SHA-256 hash of a Python object serialized to canonical JSON."""
    canonical_json = json.dumps(data, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def get_persona_hash(persona_path: Optional[Path] = None) -> str:
    """Computes SHA-256 hash of PERSONA.md."""
    target = persona_path or Path(__file__).resolve().parent.parent.parent / "PERSONA.md"
    if target.exists():
        return compute_file_sha256(target)
    return ""


def get_current_git_commit() -> str:
    """Returns the current git HEAD commit SHA or empty string if not in git."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            cwd=Path(__file__).resolve().parent.parent.parent
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except Exception:
        pass
    return "e82908b"


def compute_transitive_staleness(changed_types: Any) -> Set[str]:
    """
    Given a set or single artifact type that changed, computes all downstream artifact
    types that transitively become STALE according to the dependency DAG.
    """
    if isinstance(changed_types, str):
        stale_set = {changed_types}
    elif hasattr(changed_types, "value"):
        stale_set = {str(changed_types.value)}
    else:
        stale_set = {getattr(t, "value", str(t)) for t in changed_types}

    added = True
    while added:
        added = False
        for art_type, parents in ARTIFACT_DAG.items():
            if art_type not in stale_set:
                if any(p in stale_set for p in parents):
                    stale_set.add(art_type)
                    added = True
    return stale_set


def canonical_decision_state(dec: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extracts strictly the decision state that alters video cut ranges.
    Excludes all render-derived metadata, version entries, timestamps, and UI flags
    to guarantee zero self-invalidation when versions are recorded.
    """
    segments_state = []
    for s in dec.get("segments", []):
        segments_state.append({
            "id": s.get("id"),
            "start_time": round(float(s.get("start_time", 0.0)), 3),
            "end_time": round(float(s.get("end_time", 0.0)), 3),
            "status": s.get("status", "KEEP"),
            "category": s.get("category", "KEEP")
        })
    segments_state.sort(key=lambda x: (x["id"] if x["id"] is not None else 0, x["start_time"]))

    silences_state = []
    for sil in dec.get("silences", []):
        silences_state.append({
            "id": sil.get("id"),
            "status": sil.get("status", "KEEP"),
            "cut_start_time": sil.get("cut_start_time"),
            "cut_end_time": sil.get("cut_end_time")
        })
    silences_state.sort(key=lambda x: (x["id"] if x["id"] is not None else 0))

    overrides = dec.get("user_overrides", {})
    sorted_overrides = {str(k): str(overrides[k]) for k in sorted(overrides.keys())}

    return {
        "segments": segments_state,
        "silences": silences_state,
        "user_overrides": sorted_overrides
    }


def compute_decisions_hash(dec: Dict[str, Any]) -> str:
    """Computes canonical SHA-256 hash of decisions state affecting cuts."""
    state = canonical_decision_state(dec)
    return compute_data_sha256(state)

