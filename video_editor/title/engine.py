import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional, List

from video_editor.title.schema import TitleEngineResult, TitleCandidate
from video_editor.title.generator import TitleGeneratorV2, PROMPT_VERSION, SCHEMA_VERSION
from video_editor.title.factsafe_context import FactSafeTitleContext, FactSafeContextBuilder
from video_editor.brain.schema import VideoContextDoc
from video_editor.core.llm.provider import LLMProvider
from video_editor.grounding.schema import ClaimItem, ClaimLedgerDoc
from video_editor.artifacts.schema import (
    ArtifactEnvelope, ArtifactType, ProvenanceMode, InputArtifactRef, ConfigHashes
)
from video_editor.artifacts.registry import ArtifactRegistry
from video_editor.artifacts.dag import (
    compute_data_sha256, compute_file_sha256, get_persona_hash, get_current_git_commit
)

logger = logging.getLogger(__name__)


class TitleEngineV2:
    """
    Facade for Title Engine V2.
    Integrates with VideoBrain, executes generation, implication analysis,
    enforces factual grounding safety gates against the FactSafeTitleContext,
    and supports both legacy compatibility and strict SHADOW mode (FASE 1D).
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.generator = TitleGeneratorV2(provider=provider)

    def process_and_save(
        self,
        video_context: VideoContextDoc,
        source_filename: str,
        job_dir: Optional[Path] = None,
        claims: Optional[List[ClaimItem]] = None
    ) -> TitleEngineResult:
        """Legacy productive runner (pre-1D). Retained for backward compatibility."""
        if claims is None and job_dir:
            claims_file = job_dir / "analysis" / "claims.json"
            if claims_file.exists():
                try:
                    with open(claims_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        doc = ClaimLedgerDoc.model_validate(data)
                        claims = doc.claims
                except Exception as e:
                    logger.warning(f"Could not load claims from {claims_file}: {e}")

        result = self.generator.generate_titles(
            video_context=video_context,
            source_filename=source_filename,
            claims=claims
        )

        if job_dir and job_dir.exists():
            meta_file = job_dir / "job_metadata.json"
            meta_data: Dict[str, Any] = {}
            if meta_file.exists():
                try:
                    with open(meta_file, "r", encoding="utf-8") as f:
                        meta_data = json.load(f)
                except Exception as e:
                    logger.warning(f"Failed to read existing job_metadata.json: {e}")

            formatted_youtube_titles = [
                {"style": cand.angle.replace("_", " ").title(), "title": cand.title}
                for cand in result.selected_titles
            ]

            meta_data["display_title"] = result.display_title
            meta_data["youtube_titles"] = formatted_youtube_titles
            meta_data["title_engine_version"] = "2.0.0"
            meta_data["title_provenance"] = result.provenance.model_dump()

            try:
                with open(meta_file, "w", encoding="utf-8") as f:
                    json.dump(meta_data, f, indent=2, ensure_ascii=False)
                logger.info(f"Updated {meta_file} with TitleEngineV2 suggestions.")
            except Exception as e:
                logger.warning(f"Failed to save job_metadata.json: {e}")

        return result

    def process_shadow(
        self,
        job_dir: Path,
        source_filename: str = "",
        video_context: Optional[VideoContextDoc] = None,
        factsafe_context: Optional[FactSafeTitleContext] = None
    ) -> Dict[str, Any]:
        """
        Executes TitleEngine V2 in strict SHADOW MODE (FASE 1D):
        - Consumes structured FactSafeTitleContext (no raw external documents).
        - Enforces factual safety gates without ever falling back to V1 ('Mano Exemplo Cara').
        - Writes EXCLUSIVELY to analysis/titles_v2_shadow.json.
        - NEVER overwrites titles.json, job_metadata.json, or productive V1 artifacts.
        - Registers TITLES_V2_SHADOW in ArtifactRegistry.
        """
        job_path = Path(job_dir).resolve()
        now_iso = datetime.now(timezone.utc).isoformat()
        git_commit = get_current_git_commit()
        persona_hash = get_persona_hash()

        registry = ArtifactRegistry(job_path)

        # 1. Build or use provided FactSafeTitleContext
        f_ctx = factsafe_context or FactSafeContextBuilder.build_from_job(job_path, registry=registry)

        # 2. Resolve VideoContextDoc
        vcontext = video_context
        if vcontext is None:
            vc_file = job_path / "analysis" / "video_context.json"
            if vc_file.exists():
                try:
                    with open(vc_file, "r", encoding="utf-8") as f:
                        vcontext = VideoContextDoc.model_validate(json.load(f))
                except Exception as e:
                    logger.warning(f"Could not load video_context.json in {job_path.name}: {e}")

        # Quality check: if video_context is missing or invalid, fail with GENERATION_UNAVAILABLE
        if vcontext is None or vcontext.context_quality != "LLM_VERIFIED":
            logger.warning(f"VideoContext invalid or missing in {job_path.name}. Returning GENERATION_UNAVAILABLE.")
            shadow_payload = {
                "version": "2.0.0",
                "job_id": job_path.name,
                "status": "GENERATION_UNAVAILABLE",
                "error_reason": "MISSING_OR_UNVERIFIED_VIDEO_CONTEXT",
                "engine_name": "TitleEngineV2",
                "engine_version": "2.0.0",
                "schema_version": SCHEMA_VERSION,
                "generated_at": now_iso,
                "factsafe_context_summary": {
                    "claims_total": len(f_ctx.claims),
                    "claims_supported": len(f_ctx.get_supported_claims()),
                    "claims_contradicted": len(f_ctx.get_contradicted_claims()),
                    "claims_unverified": len(f_ctx.get_unverified_claims())
                },
                "selected_titles": [],
                "all_generated_count": 0
            }
            # Save unavailable status
            out_file = job_path / "analysis" / "titles_v2_shadow.json"
            out_file.parent.mkdir(parents=True, exist_ok=True)
            with open(out_file, "w", encoding="utf-8") as f:
                json.dump(shadow_payload, f, indent=2, ensure_ascii=False)

            # Register envelope in ArtifactRegistry
            out_hash = compute_file_sha256(out_file)
            inputs = []
            for aid in ["video_context", "claims", "grounding_results"]:
                parent_env = registry.get_envelope(aid)
                if parent_env:
                    inputs.append(InputArtifactRef(
                        artifact_id=parent_env.artifact_id,
                        artifact_type=parent_env.artifact_type,
                        content_hash=parent_env.content_hash
                    ))
            envelope = ArtifactEnvelope(
                artifact_id="titles_v2_shadow",
                artifact_type="TITLES_V2_SHADOW",
                schema_version=SCHEMA_VERSION,
                engine_name="TitleEngineV2",
                engine_version="2.0.0",
                generated_at=now_iso,
                git_commit=git_commit,
                content_hash=out_hash,
                relative_path="analysis/titles_v2_shadow.json",
                inputs=inputs,
                provenance_mode=ProvenanceMode.UNKNOWN,
                provider="fallback",
                model="local_model"
            )
            registry.register_artifact(envelope, relative_path="analysis/titles_v2_shadow.json")
            return shadow_payload

        # 3. Generate titles strictly via V2 pipeline
        try:
            result = self.generator.generate_titles(
                video_context=vcontext,
                source_filename=source_filename,
                factsafe_context=f_ctx
            )
        except Exception as e:
            logger.error(f"TitleEngineV2 generation failed in {job_path.name}: {e}")
            shadow_payload = {
                "version": "2.0.0",
                "job_id": job_path.name,
                "status": "GENERATION_UNAVAILABLE",
                "error_reason": f"GENERATION_ERROR: {e}",
                "engine_name": "TitleEngineV2",
                "engine_version": "2.0.0",
                "schema_version": SCHEMA_VERSION,
                "generated_at": now_iso,
                "selected_titles": [],
                "all_generated_count": 0
            }
            out_file = job_path / "analysis" / "titles_v2_shadow.json"
            out_file.parent.mkdir(parents=True, exist_ok=True)
            with open(out_file, "w", encoding="utf-8") as f:
                json.dump(shadow_payload, f, indent=2, ensure_ascii=False)
            return shadow_payload

        # 4. Assemble shadow candidate models
        selected_dicts = [cand.model_dump() for cand in result.selected_titles]
        top_10_dicts = [cand.model_dump() for cand in result.top_10_pre_ranked]
        comparisons_dicts = [c.model_dump() for c in result.pairwise_comparisons]

        # 5. Build envelope dependencies
        inputs = []
        for dep_type in ["video_context", "claims", "grounding_results"]:
            parent_env = registry.get_envelope(dep_type)
            if parent_env:
                inputs.append(InputArtifactRef(
                    artifact_id=parent_env.artifact_id,
                    artifact_type=parent_env.artifact_type,
                    content_hash=parent_env.content_hash
                ))

        config_hashes = ConfigHashes(
            persona_hash=persona_hash,
            prompt_hash=PROMPT_VERSION,
            model_config_hash=self.generator.provider.model_name
        )

        content_body = {
            "display_title": result.display_title,
            "selected_titles": selected_dicts,
            "top_10_pre_ranked": top_10_dicts,
            "all_generated_count": result.all_generated_count
        }
        content_hash = compute_data_sha256(content_body)

        envelope = ArtifactEnvelope(
            artifact_id="titles_v2_shadow",
            artifact_type="TITLES_V2_SHADOW",
            schema_version=SCHEMA_VERSION,
            engine_name="TitleEngineV2",
            engine_version="2.0.0",
            generated_at=now_iso,
            git_commit=git_commit,
            content_hash=content_hash,
            relative_path="analysis/titles_v2_shadow.json",
            inputs=inputs,
            config_hashes=config_hashes,
            provenance_mode=ProvenanceMode.REAL,
            provider=getattr(self.generator.provider, "provider", "local"),
            model=self.generator.provider.model_name
        )

        shadow_payload = {
            "version": "2.0.0",
            "job_id": job_path.name,
            "status": "SUCCESS" if result.selected_titles else "EMPTY_SELECTION",
            "engine_name": "TitleEngineV2",
            "engine_version": "2.0.0",
            "schema_version": SCHEMA_VERSION,
            "generated_at": now_iso,
            "envelope": envelope.model_dump(),
            "factsafe_context_summary": {
                "claims_total": len(f_ctx.claims),
                "claims_supported": len(f_ctx.get_supported_claims()),
                "claims_contradicted": len(f_ctx.get_contradicted_claims()),
                "claims_unverified": len(f_ctx.get_unverified_claims()),
                "provenance_hashes": f_ctx.provenance_hashes
            },
            "display_title": result.display_title,
            "selected_titles": selected_dicts,
            "top_10_pre_ranked": top_10_dicts,
            "pairwise_comparisons": comparisons_dicts,
            "all_generated_count": result.all_generated_count,
            "rewrite_metrics": result.rewrite_metrics.model_dump() if result.rewrite_metrics else None
        }

        # 6. Save exclusively to analysis/titles_v2_shadow.json
        out_file = job_path / "analysis" / "titles_v2_shadow.json"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(shadow_payload, f, indent=2, ensure_ascii=False)

        # 7. Register envelope in ArtifactRegistry with exact disk hash
        envelope.content_hash = compute_file_sha256(out_file)
        registry.register_artifact(envelope, relative_path="analysis/titles_v2_shadow.json")
        logger.info(f"Registered TITLES_V2_SHADOW in {job_path.name} artifact_registry.json")

        return shadow_payload
