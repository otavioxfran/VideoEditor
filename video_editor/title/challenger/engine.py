"""
Challenger Title Engine Facade (Round 2).
Phase 1E.2 Minimal Human Calibration.

Coordinates execution of Challenger Title Engine in SHADOW mode,
ensuring zero regression on factual safety gates while generating
calibrated candidate shortlists and detailed candidate traces.
"""
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional

from video_editor.title.challenger.generator import TitleGeneratorChallengerR2, CHALLENGER_SCHEMA_VERSION
from video_editor.title.factsafe_context import FactSafeTitleContext, FactSafeContextBuilder
from video_editor.brain.schema import VideoContextDoc
from video_editor.artifacts.schema import ArtifactEnvelope, InputArtifactRef, ProvenanceMode
from video_editor.artifacts.registry import ArtifactRegistry, compute_file_sha256
from video_editor.artifacts.dag import get_persona_hash, get_current_git_commit

logger = logging.getLogger(__name__)


class TitleEngineChallengerR2:
    """
    Facade for Title Engine Challenger R2.
    Executes in strict SHADOW mode without modifying baseline outputs.
    """

    def __init__(self, provider: Optional[Any] = None):
        self.generator = TitleGeneratorChallengerR2(provider=provider)

    def process_shadow(
        self,
        job_dir: Path,
        source_filename: str = "",
        video_context: Optional[VideoContextDoc] = None,
        factsafe_context: Optional[FactSafeTitleContext] = None
    ) -> Dict[str, Any]:
        job_path = Path(job_dir).resolve()
        now_iso = datetime.now(timezone.utc).isoformat()
        git_commit = get_current_git_commit()
        registry = ArtifactRegistry(job_path)

        f_ctx = factsafe_context or FactSafeContextBuilder.build_from_job(job_path, registry=registry)

        vcontext = video_context
        if vcontext is None:
            vc_file = job_path / "analysis" / "video_context.json"
            if vc_file.exists():
                try:
                    with open(vc_file, "r", encoding="utf-8") as f:
                        vcontext = VideoContextDoc.model_validate(json.load(f))
                except Exception as e:
                    logger.warning(f"Could not load video_context.json in {job_path.name}: {e}")

        # Quality check: if video_context is invalid, return UNAVAILABLE
        if vcontext is None or vcontext.context_quality != "LLM_VERIFIED":
            payload = {
                "version": "2.3.0",
                "job_id": job_path.name,
                "status": "GENERATION_UNAVAILABLE",
                "error_reason": "MISSING_OR_UNVERIFIED_VIDEO_CONTEXT",
                "engine_name": "TitleEngineChallengerR2",
                "engine_version": "2.3.0",
                "generated_at": now_iso,
                "selected_titles": [],
                "candidate_traces": {}
            }
            out_file = job_path / "analysis" / "titles_v2_challenger.json"
            out_file.parent.mkdir(parents=True, exist_ok=True)
            with open(out_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
            return payload

        res = self.generator.generate_titles(
            video_context=vcontext,
            source_filename=source_filename,
            claims=f_ctx.claims,
            factsafe_context=f_ctx
        )

        selected_dicts = [t.model_dump() for t in res.selected_titles]
        payload = {
            "version": "2.3.0",
            "job_id": job_path.name,
            "status": "SUCCESS",
            "engine_name": "TitleEngineChallengerR2",
            "engine_version": "2.3.0",
            "generated_at": now_iso,
            "display_title": res.display_title,
            "selected_titles": selected_dicts,
            "candidate_traces": self.generator.last_candidate_traces,
            "rewrite_metrics": res.rewrite_metrics.model_dump() if res.rewrite_metrics else None
        }

        out_file = job_path / "analysis" / "titles_v2_challenger.json"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

        return payload
