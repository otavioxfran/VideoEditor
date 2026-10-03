import json
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List

from video_editor.title.schema import TitleEngineResult
from video_editor.title.generator import TitleGeneratorV2
from video_editor.brain.schema import VideoContextDoc
from video_editor.core.llm.provider import LLMProvider

logger = logging.getLogger(__name__)

from video_editor.grounding.schema import ClaimItem, ClaimLedgerDoc

class TitleEngineV2:
    """
    Facade for Title Engine V2.
    Integrates with VideoBrain, executes generation, evaluation, clustering,
    enforces factual grounding safety gates against the ClaimLedger,
    and updates job_metadata.json while maintaining full compatibility with the Studio Dashboard.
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
        # Auto-load claims from analysis/claims.json if not explicitly provided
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

            # Map to Studio Dashboard compatible format: list of {"style": str, "title": str}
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
