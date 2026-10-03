import os
import re
import hashlib
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any
from dataclasses import dataclass

logger = logging.getLogger(__name__)

PERSONA_DEFAULT_PATH = Path(__file__).resolve().parent.parent.parent / "PERSONA.md"

@dataclass
class PersonaContext:
    name: str
    content: str
    is_active: bool
    file_path: Optional[Path] = None
    file_hash: Optional[str] = None
    last_modified: Optional[str] = None

_CACHED_PERSONA: Optional[PersonaContext] = None
_CACHED_MTIME: Optional[float] = None

def load_persona(force_reload: bool = False, file_path: Optional[Path] = None) -> PersonaContext:
    """
    Loads and caches PERSONA.md in memory with UTF-8 encoding.
    Detects changes via mtime and allows explicit reload.
    Falls back gracefully to neutral behavior if the file is absent.
    """
    global _CACHED_PERSONA, _CACHED_MTIME

    target_path = Path(file_path or PERSONA_DEFAULT_PATH).resolve()

    if not target_path.exists():
        if not _CACHED_PERSONA or _CACHED_PERSONA.is_active:
            logger.info("PERSONA.md not found - neutral mode")
        _CACHED_PERSONA = PersonaContext(
            name="Neutro",
            content="",
            is_active=False,
            file_path=None,
            file_hash=None,
            last_modified=None
        )
        _CACHED_MTIME = None
        return _CACHED_PERSONA

    try:
        current_mtime = target_path.stat().st_mtime
    except Exception as e:
        logger.warning(f"Could not read stat for {target_path}: {e}")
        current_mtime = None

    if not force_reload and _CACHED_PERSONA is not None and _CACHED_MTIME == current_mtime:
        return _CACHED_PERSONA

    try:
        content = target_path.read_text(encoding="utf-8")
        file_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        dt_mod = datetime.fromtimestamp(current_mtime) if current_mtime else datetime.now()
        last_modified_str = dt_mod.strftime("%d/%m/%Y %H:%M:%S")

        # Extract name from first header, e.g. "# OTÁVIO — PERSONA DO CANAL" -> "OTÁVIO"
        name = "OTÁVIO"
        first_line = content.strip().splitlines()[0] if content.strip() else ""
        header_match = re.match(r"^#\s*([^—\-\n]+)", first_line)
        if header_match:
            candidate = header_match.group(1).strip()
            if candidate:
                name = candidate

        _CACHED_PERSONA = PersonaContext(
            name=name,
            content=content,
            is_active=True,
            file_path=target_path,
            file_hash=file_hash,
            last_modified=last_modified_str
        )
        _CACHED_MTIME = current_mtime
        logger.info(f"PERSONA.md loaded (Persona: {name}, Hash: {file_hash[:8]})")
        return _CACHED_PERSONA

    except Exception as e:
        logger.error(f"Error loading PERSONA.md from {target_path}: {e}")
        _CACHED_PERSONA = PersonaContext(
            name="Neutro",
            content="",
            is_active=False,
            file_path=target_path,
            file_hash=None,
            last_modified=None
        )
        return _CACHED_PERSONA

def get_persona_context(force_reload: bool = False) -> Dict[str, Any]:
    """
    Returns public serializable persona dictionary for UI and API consumption.
    """
    persona = load_persona(force_reload=force_reload)
    return {
        "name": persona.name,
        "status": "Ativa" if persona.is_active else "Neutro / Não encontrada",
        "is_active": persona.is_active,
        "file_path": str(persona.file_path) if persona.file_path else None,
        "file_hash": persona.file_hash,
        "last_modified": persona.last_modified,
        "content": persona.content
    }

def reload_persona() -> Dict[str, Any]:
    """Forces reloading PERSONA.md from disk."""
    return get_persona_context(force_reload=True)
