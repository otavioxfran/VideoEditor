import json
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List

from video_editor.artifacts.schema import (
    ArtifactEnvelope, ArtifactStatus, ProvenanceMode, InputArtifactRef, ConfigHashes
)
from video_editor.artifacts.dag import (
    compute_file_sha256, get_persona_hash, PERSONA_DEPENDENT_TYPES,
    ARTIFACT_DAG, get_current_git_commit
)
from video_editor.core.security import assert_safe_write_path

logger = logging.getLogger(__name__)


DEFAULT_ENGINE_VERSIONS: Dict[str, str] = {
    "WhisperTranscriber": "1.0.0",
    "AnalysisPipeline": "1.0.0",
    "RiskEngineV2": "2.1.0",
    "TitleGeneratorV1": "1.0.0",
    "TitleEngineV2": "2.0.0",
    "EditorialTrimEngine": "1.1.0",
    "FFmpegRenderer": "1.0.0",
    "GroundingJudge": "2.0.0",
    "VideoBrain": "1.0.0",
    "ClaimLedger": "2.0.0",
    "ClaimLedgerManager": "2.0.0",
    "ResearchIndex": "2.0.0",
    "AudioExtractor": "1.0.0"
}


class ArtifactRegistry:
    """
    Manages artifact registration, dependency verification, and lifecycle statuses
    (CURRENT, STALE, LEGACY, UNKNOWN_PROVENANCE, SYNTHETIC) per Job workspace.
    Persists to: jobs/<job_id>/artifact_registry.json
    """

    def __init__(
        self,
        job_dir: Path,
        engine_versions: Optional[Dict[str, str]] = None,
        prompt_hashes: Optional[Dict[str, str]] = None,
        model_config_hashes: Optional[Dict[str, str]] = None
    ):
        self.job_dir = Path(job_dir).resolve()
        self.registry_file = self.job_dir / "artifact_registry.json"
        self.engine_versions = dict(DEFAULT_ENGINE_VERSIONS)
        if engine_versions:
            self.engine_versions.update(engine_versions)
        self.current_prompt_hashes: Dict[str, str] = dict(prompt_hashes or {})
        self.current_model_config_hashes: Dict[str, str] = dict(model_config_hashes or {})
        self.artifacts: Dict[str, ArtifactEnvelope] = {}
        if self.registry_file.exists():
            self.load()
        else:
            self.detect_existing_artifacts()

    def register_artifact(
        self,
        envelope: ArtifactEnvelope,
        relative_path: Optional[str] = None
    ) -> ArtifactEnvelope:
        """Registers a new or updated artifact envelope and persists registry."""
        if relative_path:
            envelope.relative_path = relative_path
        self.artifacts[envelope.artifact_id] = envelope
        self.save()
        return envelope

    def get_envelope(self, artifact_id_or_type: str) -> Optional[ArtifactEnvelope]:
        """Retrieves envelope by artifact_id or by artifact_type."""
        if artifact_id_or_type in self.artifacts:
            return self.artifacts[artifact_id_or_type]
        for env in self.artifacts.values():
            if env.artifact_type == artifact_id_or_type:
                return env
        return None

    def evaluate_status(self, artifact_id: str) -> ArtifactStatus:
        """
        Calculates the real-time status of an artifact:
        - CURRENT: content_hash matches disk, all input hashes match, config hashes match, engine versions match
        - STALE: an input artifact changed or is STALE, or persona/engine/prompt/model changed
        - LEGACY: produced by obsolete engine (e.g. TitleGeneratorV1)
        - UNKNOWN_PROVENANCE: missing envelope or provenance metadata
        - SYNTHETIC: marked as synthetic
        """
        env = self.artifacts.get(artifact_id)
        if not env:
            return ArtifactStatus.UNKNOWN_PROVENANCE

        if env.provenance_mode == ProvenanceMode.LEGACY:
            return ArtifactStatus.LEGACY
        if env.provenance_mode == ProvenanceMode.SYNTHETIC:
            return ArtifactStatus.SYNTHETIC
        if env.provenance_mode == ProvenanceMode.UNKNOWN:
            return ArtifactStatus.UNKNOWN_PROVENANCE

        # Anti-laundering check for VIDEO_CONTEXT
        if env.artifact_type == "VIDEO_CONTEXT":
            vc_p = self.job_dir / "analysis" / "video_context.json"
            if vc_p.exists():
                try:
                    from video_editor.brain.schema import VideoContextDoc, validate_video_context_provenance, GenerationMode
                    with open(vc_p, "r", encoding="utf-8") as vf:
                        v_doc = VideoContextDoc.model_validate(json.load(vf))
                    tx_p = self.job_dir / "transcript" / "transcript.json"
                    tx_text = ""
                    if tx_p.exists():
                        with open(tx_p, "r", encoding="utf-8") as tf:
                            td = json.load(tf)
                            if isinstance(td, dict):
                                tx_text = td.get("full_text", "")
                                if not tx_text and "segments" in td:
                                    tx_text = " ".join(s.get("transcript", s.get("text", "")) for s in td["segments"])
                            elif isinstance(td, list):
                                tx_text = " ".join(s.get("transcript", s.get("text", "")) for s in td)
                    is_val, _ = validate_video_context_provenance(v_doc, tx_p if tx_p.exists() else (tx_text if tx_text else None))
                    if not is_val or not v_doc.generation_record:
                        return ArtifactStatus.UNKNOWN_PROVENANCE

                    # Verify that document claims match its declared provenance mode
                    if env.provenance_mode in (ProvenanceMode.LLM, ProvenanceMode.REAL):
                        if v_doc.generation_record.generation_mode != GenerationMode.LLM:
                            return ArtifactStatus.UNKNOWN_PROVENANCE
                        if v_doc.context_quality != "LLM_VERIFIED" or not v_doc.generation_record.provider_available:
                            return ArtifactStatus.UNKNOWN_PROVENANCE
                    elif env.provenance_mode == ProvenanceMode.DETERMINISTIC_FALLBACK:
                        if v_doc.generation_record.generation_mode != GenerationMode.DETERMINISTIC_FALLBACK:
                            return ArtifactStatus.UNKNOWN_PROVENANCE
                        if v_doc.context_quality != "FALLBACK":
                            return ArtifactStatus.UNKNOWN_PROVENANCE
                    elif env.provenance_mode == ProvenanceMode.MANUAL_FIXTURE:
                        if v_doc.generation_record.generation_mode != GenerationMode.MANUAL_FIXTURE:
                            return ArtifactStatus.UNKNOWN_PROVENANCE
                    else:
                        return ArtifactStatus.UNKNOWN_PROVENANCE
                except Exception:
                    return ArtifactStatus.UNKNOWN_PROVENANCE
            else:
                return ArtifactStatus.MISSING

        # 1. Check if artifact file exists on disk and content hash matches
        if env.relative_path:
            disk_path = self.job_dir / env.relative_path
            if not disk_path.exists():
                return ArtifactStatus.MISSING
            current_hash = compute_file_sha256(disk_path)
            if current_hash != env.content_hash:
                return ArtifactStatus.STALE

        # 2. Check engine version
        if env.engine_name in self.engine_versions:
            cur_ver = self.engine_versions[env.engine_name]
            if cur_ver != env.engine_version:
                return ArtifactStatus.STALE

        # 3. Check persona hash if persona-dependent
        if env.artifact_type in PERSONA_DEPENDENT_TYPES:
            current_persona_hash = get_persona_hash()
            reg_persona_hash = env.config_hashes.persona_hash if env.config_hashes else None
            if reg_persona_hash and current_persona_hash != reg_persona_hash:
                return ArtifactStatus.STALE

        # 4. Check prompt hash if tracked
        if env.config_hashes and env.config_hashes.prompt_hash:
            cur_prompt = self.current_prompt_hashes.get(env.artifact_id) or self.current_prompt_hashes.get(env.artifact_type)
            if cur_prompt and cur_prompt != env.config_hashes.prompt_hash:
                return ArtifactStatus.STALE

        # 5. Check model config hash if tracked
        if env.config_hashes and env.config_hashes.model_config_hash:
            cur_model = self.current_model_config_hashes.get(env.artifact_id) or self.current_model_config_hashes.get(env.artifact_type)
            if cur_model and cur_model != env.config_hashes.model_config_hash:
                return ArtifactStatus.STALE

        # 6. Check all input dependencies
        for inp in env.inputs:
            parent_env = self.get_envelope(inp.artifact_id)
            if not parent_env:
                parent_env = self.get_envelope(inp.artifact_type)

            if parent_env:
                parent_status = self.evaluate_status(parent_env.artifact_id)
                if parent_status in (ArtifactStatus.STALE, ArtifactStatus.UNKNOWN_PROVENANCE):
                    return ArtifactStatus.STALE
                if parent_env.content_hash != inp.content_hash:
                    return ArtifactStatus.STALE
            else:
                return ArtifactStatus.STALE

        return ArtifactStatus.CURRENT

    def evaluate_all(self) -> Dict[str, str]:
        """Evaluates all registered artifacts and returns a dict of {artifact_id: status}."""
        results = {}
        for aid in self.artifacts:
            results[aid] = self.evaluate_status(aid).value
        return results

    def detect_existing_artifacts(self) -> None:
        """
        Scans existing workspace files to register legacy/un-enveloped artifacts
        with truthful classification (LEGACY, UNKNOWN_PROVENANCE), never lying as CURRENT.
        """
        git_commit = get_current_git_commit()

        # 1. Audio WAV
        wav_path = self.job_dir / "audio" / "extracted_16k.wav"
        if wav_path.exists() and "audio_wav" not in self.artifacts:
            h = compute_file_sha256(wav_path)
            self.artifacts["audio_wav"] = ArtifactEnvelope(
                artifact_id="audio_wav",
                artifact_type="AUDIO_WAV",
                schema_version="1.0.0",
                engine_name="AudioExtractor",
                engine_version="1.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="audio/extracted_16k.wav",
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 2. Transcript
        tx_path = self.job_dir / "transcript" / "transcript.json"
        if tx_path.exists() and "transcript" not in self.artifacts:
            h = compute_file_sha256(tx_path)
            self.artifacts["transcript"] = ArtifactEnvelope(
                artifact_id="transcript",
                artifact_type="TRANSCRIPT",
                schema_version="1.0.0",
                engine_name="WhisperTranscriber",
                engine_version="1.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="transcript/transcript.json",
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 3. Video Context
        vc_path = self.job_dir / "analysis" / "video_context.json"
        if vc_path.exists() and "video_context" not in self.artifacts:
            h = compute_file_sha256(vc_path)
            self.artifacts["video_context"] = ArtifactEnvelope(
                artifact_id="video_context",
                artifact_type="VIDEO_CONTEXT",
                schema_version="1.0.0",
                engine_name="VideoBrain",
                engine_version="1.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="analysis/video_context.json",
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 4. Claims
        claims_path = self.job_dir / "analysis" / "claims.json"
        if claims_path.exists() and "claims" not in self.artifacts:
            h = compute_file_sha256(claims_path)
            self.artifacts["claims"] = ArtifactEnvelope(
                artifact_id="claims",
                artifact_type="CLAIMS",
                schema_version="1.0.0",
                engine_name="ClaimLedger",
                engine_version="2.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="analysis/claims.json",
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 5. Research Sources
        src_path = self.job_dir / "research" / "sources.json"
        if src_path.exists() and "research_sources" not in self.artifacts:
            h = compute_file_sha256(src_path)
            self.artifacts["research_sources"] = ArtifactEnvelope(
                artifact_id="research_sources",
                artifact_type="RESEARCH_SOURCES",
                schema_version="1.0.0",
                engine_name="ResearchIndex",
                engine_version="2.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="research/sources.json",
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 5b. Grounding Results
        gr_path = self.job_dir / "analysis" / "grounding_results.json"
        if gr_path.exists() and "grounding_results" not in self.artifacts:
            h = compute_file_sha256(gr_path)
            inputs = []
            if "claims" in self.artifacts:
                inputs.append(InputArtifactRef(
                    artifact_id="claims",
                    artifact_type="CLAIMS",
                    content_hash=self.artifacts["claims"].content_hash
                ))
            if "research_sources" in self.artifacts:
                inputs.append(InputArtifactRef(
                    artifact_id="research_sources",
                    artifact_type="RESEARCH_SOURCES",
                    content_hash=self.artifacts["research_sources"].content_hash
                ))
            self.artifacts["grounding_results"] = ArtifactEnvelope(
                artifact_id="grounding_results",
                artifact_type="GROUNDING_RESULTS",
                schema_version="2.0.0",
                engine_name="GroundingJudge",
                engine_version="2.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="analysis/grounding_results.json",
                inputs=inputs,
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 5c. Risk Shadow Assessment
        risk_shadow_path = self.job_dir / "analysis" / "risk_1c_shadow.json"
        if not risk_shadow_path.exists():
            risk_shadow_path = self.job_dir / "analysis" / "risk_1c_real_shadow.json"
        if risk_shadow_path.exists() and "risk_shadow_assessment" not in self.artifacts:
            h = compute_file_sha256(risk_shadow_path)
            inputs = []
            for dep_id in ["transcript", "video_context", "claims", "grounding_results"]:
                if dep_id in self.artifacts:
                    inputs.append(InputArtifactRef(
                        artifact_id=dep_id,
                        artifact_type=self.artifacts[dep_id].artifact_type,
                        content_hash=self.artifacts[dep_id].content_hash
                    ))
            self.artifacts["risk_shadow_assessment"] = ArtifactEnvelope(
                artifact_id="risk_shadow_assessment",
                artifact_type="RISK_SHADOW_ASSESSMENT",
                schema_version="2.1.0",
                engine_name="RiskEngineV2",
                engine_version="2.1.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path=str(risk_shadow_path.relative_to(self.job_dir)).replace("\\", "/"),
                inputs=inputs,
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 6. Decisions
        dec_path = self.job_dir / "analysis" / "decisions.json"
        if dec_path.exists() and "decisions" not in self.artifacts:
            h = compute_file_sha256(dec_path)
            inputs = []
            if "transcript" in self.artifacts:
                inputs.append(InputArtifactRef(
                    artifact_id="transcript",
                    artifact_type="TRANSCRIPT",
                    content_hash=self.artifacts["transcript"].content_hash
                ))
            self.artifacts["decisions"] = ArtifactEnvelope(
                artifact_id="decisions",
                artifact_type="DECISIONS",
                schema_version="1.0.0",
                engine_name="AnalysisPipeline",
                engine_version="1.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="analysis/decisions.json",
                inputs=inputs,
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 7. Editorial Trim
        trim_path = self.job_dir / "analysis" / "editorial_trim.json"
        if trim_path.exists() and "editorial_trim" not in self.artifacts:
            h = compute_file_sha256(trim_path)
            inputs = []
            if "decisions" in self.artifacts:
                inputs.append(InputArtifactRef(
                    artifact_id="decisions",
                    artifact_type="DECISIONS",
                    content_hash=self.artifacts["decisions"].content_hash
                ))
            self.artifacts["editorial_trim"] = ArtifactEnvelope(
                artifact_id="editorial_trim",
                artifact_type="EDITORIAL_TRIM",
                schema_version="1.1.0",
                engine_name="EditorialTrimEngine",
                engine_version="1.1.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="analysis/editorial_trim.json",
                inputs=inputs,
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 8. Job Metadata (Titles)
        meta_path = self.job_dir / "job_metadata.json"
        if meta_path.exists() and "titles" not in self.artifacts:
            h = compute_file_sha256(meta_path)
            # Check if metadata was produced by TitleEngineV2 or V1
            is_v2 = False
            try:
                with open(meta_path, "r", encoding="utf-8") as mf:
                    m_data = json.load(mf)
                    if m_data.get("engine_version") == "TitleEngineV2":
                        is_v2 = True
            except Exception:
                pass

            self.artifacts["titles"] = ArtifactEnvelope(
                artifact_id="titles",
                artifact_type="TITLES",
                schema_version="1.0.0",
                engine_name="TitleEngineV2" if is_v2 else "TitleGeneratorV1",
                engine_version="2.0.0" if is_v2 else "1.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="job_metadata.json",
                provenance_mode=ProvenanceMode.REAL if is_v2 else ProvenanceMode.LEGACY
            )

        # 8b. Titles V2 Shadow
        t2_shadow_path = self.job_dir / "analysis" / "titles_v2_shadow.json"
        if t2_shadow_path.exists() and "titles_v2_shadow" not in self.artifacts:
            h = compute_file_sha256(t2_shadow_path)
            inputs = []
            for dep_id in ["video_context", "claims", "grounding_results"]:
                if dep_id in self.artifacts:
                    inputs.append(InputArtifactRef(
                        artifact_id=dep_id,
                        artifact_type=self.artifacts[dep_id].artifact_type,
                        content_hash=self.artifacts[dep_id].content_hash
                    ))
            cfg = None
            try:
                with open(t2_shadow_path, "r", encoding="utf-8") as sf:
                    s_data = json.load(sf)
                    env_meta = s_data.get("envelope", {})
                    if "config_hashes" in env_meta and env_meta["config_hashes"]:
                        cfg = ConfigHashes(**env_meta["config_hashes"])
            except Exception:
                pass
            self.artifacts["titles_v2_shadow"] = ArtifactEnvelope(
                artifact_id="titles_v2_shadow",
                artifact_type="TITLES_V2_SHADOW",
                schema_version="2.2.0",
                engine_name="TitleEngineV2",
                engine_version="2.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="analysis/titles_v2_shadow.json",
                inputs=inputs,
                config_hashes=cfg,
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 9. Markers
        markers_path = self.job_dir / "analysis" / "markers.json"
        if markers_path.exists() and "markers" not in self.artifacts:
            h = compute_file_sha256(markers_path)
            self.artifacts["markers"] = ArtifactEnvelope(
                artifact_id="markers",
                artifact_type="MARKERS",
                schema_version="1.0.0",
                engine_name="StudioMarkers",
                engine_version="1.0.0",
                generated_at="",
                git_commit=git_commit,
                content_hash=h,
                relative_path="analysis/markers.json",
                provenance_mode=ProvenanceMode.UNKNOWN
            )

        # 10. Renders
        out_dir = self.job_dir / "output"
        if out_dir.exists():
            for f in sorted(out_dir.glob("output_roughcut_v*.mp4")):
                aid = f.stem
                if aid not in self.artifacts:
                    h = compute_file_sha256(f)
                    self.artifacts[aid] = ArtifactEnvelope(
                        artifact_id=aid,
                        artifact_type="RENDER",
                        schema_version="1.0.0",
                        engine_name="FFmpegRenderer",
                        engine_version="1.0.0",
                        generated_at="",
                        git_commit=git_commit,
                        content_hash=h,
                        relative_path=f"output/{f.name}",
                        provenance_mode=ProvenanceMode.UNKNOWN
                    )

        if self.artifacts:
            self.save()

    def save(self) -> None:
        """Persists the registry to artifact_registry.json using assert_safe_write_path."""
        assert_safe_write_path(self.registry_file, "salvar artifact_registry.json")
        payload = {
            "version": "1.0.0",
            "job_id": self.job_dir.name,
            "artifacts": {k: v.model_dump() for k, v in self.artifacts.items()}
        }
        with open(self.registry_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

    def load(self) -> None:
        """Loads envelopes from artifact_registry.json."""
        try:
            with open(self.registry_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.artifacts = {
                k: ArtifactEnvelope.model_validate(v)
                for k, v in data.get("artifacts", {}).items()
            }
        except Exception as e:
            logger.warning(f"Failed to load {self.registry_file}: {e}")
            self.artifacts = {}

        # Upgrade provenance and sync engine version if validated files are present
        for aid, env in self.artifacts.items():
            if env.artifact_type == "VIDEO_CONTEXT":
                p = self.job_dir / "analysis" / "video_context.json"
                tx_p = self.job_dir / "transcript" / "transcript.json"
                if p.exists():
                    try:
                        from video_editor.brain.schema import VideoContextDoc, validate_video_context_provenance, GenerationMode
                        with open(p, "r", encoding="utf-8") as pf:
                            doc = VideoContextDoc.model_validate(json.load(pf))
                        tx_text = ""
                        if tx_p.exists():
                            with open(tx_p, "r", encoding="utf-8") as tf:
                                tx_data = json.load(tf)
                                if isinstance(tx_data, dict):
                                    tx_text = tx_data.get("full_text", "")
                                    if not tx_text and "segments" in tx_data:
                                        tx_text = " ".join(s.get("transcript", s.get("text", "")) for s in tx_data["segments"])
                                elif isinstance(tx_data, list):
                                    tx_text = " ".join(s.get("transcript", s.get("text", "")) for s in tx_data)
                        is_valid, reason = validate_video_context_provenance(doc, tx_p if tx_p.exists() else (tx_text if tx_text else None))
                        if is_valid and doc.generation_record:
                            if doc.context_quality == "LLM_VERIFIED" and doc.generation_record.generation_mode == GenerationMode.LLM:
                                env.provenance_mode = ProvenanceMode.LLM
                                env.engine_version = "1.0.0"
                            elif doc.context_quality == "FALLBACK" and doc.generation_record.generation_mode == GenerationMode.DETERMINISTIC_FALLBACK:
                                env.provenance_mode = ProvenanceMode.DETERMINISTIC_FALLBACK
                                env.engine_version = "1.0.0"
                            elif doc.generation_record.generation_mode == GenerationMode.MANUAL_FIXTURE:
                                env.provenance_mode = ProvenanceMode.MANUAL_FIXTURE
                            else:
                                env.provenance_mode = ProvenanceMode.UNKNOWN
                        else:
                            env.provenance_mode = ProvenanceMode.UNKNOWN
                    except Exception:
                        env.provenance_mode = ProvenanceMode.UNKNOWN
            elif env.artifact_type in ("CLAIMS", "GROUNDING_RESULTS", "RESEARCH_SOURCES", "TITLES_V2_SHADOW"):
                if env.artifact_type == "RESEARCH_SOURCES":
                    fname = "research/sources.json"
                elif env.artifact_type == "CLAIMS":
                    fname = "analysis/claims.json"
                elif env.artifact_type == "TITLES_V2_SHADOW":
                    fname = "analysis/titles_v2_shadow.json"
                else:
                    fname = "analysis/grounding_results.json"
                p = self.job_dir / fname
                if p.exists():
                    try:
                        with open(p, "r", encoding="utf-8") as pf:
                            data = json.load(pf)
                            ver = data.get("version")
                            if ver in ("2.0.0", "2.2.0"):
                                if data.get("status") in (None, "SUCCESS"):
                                    env.provenance_mode = ProvenanceMode.REAL
                                    env.engine_version = "2.0.0"
                                elif data.get("status") == "GENERATION_UNAVAILABLE":
                                    env.provenance_mode = ProvenanceMode.DETERMINISTIC_FALLBACK
                                    env.engine_version = "2.0.0"
                    except Exception:
                        pass

    def to_dict(self) -> Dict[str, Any]:
        """Returns serialized registry with current status evaluation for API."""
        statuses = self.evaluate_all()
        return {
            "version": "1.0.0",
            "job_id": self.job_dir.name,
            "statuses": statuses,
            "artifacts": {k: v.model_dump() for k, v in self.artifacts.items()}
        }
