from enum import Enum
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field


class ArtifactType(str, Enum):
    SOURCE_VIDEO = "SOURCE_VIDEO"
    AUDIO_WAV = "AUDIO_WAV"
    TRANSCRIPT = "TRANSCRIPT"
    VIDEO_CONTEXT = "VIDEO_CONTEXT"
    CLAIMS = "CLAIMS"
    RESEARCH_SOURCES = "RESEARCH_SOURCES"
    GROUNDING_RESULTS = "GROUNDING_RESULTS"
    RISK_ASSESSMENT = "RISK_ASSESSMENT"
    RISK_SHADOW_ASSESSMENT = "RISK_SHADOW_ASSESSMENT"
    TITLES = "TITLES"
    TITLES_V2_SHADOW = "TITLES_V2_SHADOW"
    TITLE_SHADOW = "TITLES_V2_SHADOW"
    DECISIONS = "DECISIONS"
    EDITORIAL_TRIM = "EDITORIAL_TRIM"
    RENDER = "RENDER"
    MARKERS = "MARKERS"


class ProvenanceMode(str, Enum):
    REAL = "REAL"
    LLM = "LLM"
    DETERMINISTIC_FALLBACK = "DETERMINISTIC_FALLBACK"
    MANUAL_FIXTURE = "MANUAL_FIXTURE"
    SYNTHETIC = "SYNTHETIC"
    LEGACY = "LEGACY"
    UNKNOWN = "UNKNOWN"


class ArtifactStatus(str, Enum):
    CURRENT = "CURRENT"
    STALE = "STALE"
    INVALID = "INVALID"
    MISSING = "MISSING"
    LEGACY = "LEGACY"
    UNKNOWN_PROVENANCE = "UNKNOWN_PROVENANCE"
    SYNTHETIC = "SYNTHETIC"


class InputArtifactRef(BaseModel):
    artifact_id: str
    artifact_type: str
    content_hash: str


InputRef = InputArtifactRef


class ConfigHashes(BaseModel):
    persona_hash: Optional[str] = None
    prompt_hash: Optional[str] = None
    model_config_hash: Optional[str] = None
    settings_hash: Optional[str] = None


class ArtifactEnvelope(BaseModel):
    """
    Contract for pipeline artifacts tracking provenance, input dependencies,
    generator metadata, and cryptographic content hashes.
    """
    artifact_id: str
    artifact_type: str
    schema_version: str = "1.0.0"
    engine_name: str
    engine_version: str
    generated_at: str
    git_commit: str = ""
    content_hash: str
    relative_path: Optional[str] = None
    inputs: List[InputArtifactRef] = Field(default_factory=list)
    config_hashes: Optional[ConfigHashes] = None
    provenance_mode: ProvenanceMode = ProvenanceMode.REAL
    provider: Optional[str] = None
    model: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
