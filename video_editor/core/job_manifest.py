"""
video_editor.core.job_manifest
==============================
Read-model and observability manifest for VideoEditor Minimal V1.

Strict Invariants:
1. Observability Only: job_manifest.json is a shadow tracking document for job stages
   (safe_job, audio, whisper, decisions, render).
2. Revision Ownership: decision_revision belongs EXCLUSIVELY to decisions.json.
   It is NEVER persisted into job_manifest.json as authoritative state.
3. Derived Staleness: render staleness is NEVER persisted as a boolean flag.
   It is DERIVED at query time:
     render_is_stale = (canonical_decisions_hash(current_decisions) != render.rendered_with_decisions_hash)
4. Self-Healing: If manifest stage hash lags behind actual decisions.json, it automatically reconciles.
"""

import os
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, Optional, Tuple

from video_editor.core.canonical_hash import canonical_decisions_hash
from video_editor.core.atomic_io import safe_atomic_write_json, atomic_read_json

logger = logging.getLogger(__name__)


def create_or_load_manifest(job_ctx: Any) -> Dict[str, Any]:
    """
    Loads or initializes job_manifest.json for the given job.
    Reconciles decisions hash if actual decisions.json is ahead.
    """
    manifest_path = job_ctx.job_dir / "job_manifest.json"
    
    if manifest_path.exists():
        try:
            manifest = atomic_read_json(manifest_path)
        except Exception as e:
            logger.warning(f"Failed to read existing manifest at {manifest_path}, recreating: {e}")
            manifest = _init_default_manifest(job_ctx)
    else:
        manifest = _init_default_manifest(job_ctx)

    # Reconcile decisions stage with actual decisions.json if present
    dec_path = job_ctx.decisions_json_path
    if dec_path.exists():
        try:
            dec = atomic_read_json(dec_path)
            cur_hash = canonical_decisions_hash(dec)
            dec_stage = manifest.setdefault("stages", {}).setdefault("decisions", {})
            if dec_stage.get("canonical_decisions_hash") != cur_hash:
                dec_stage["canonical_decisions_hash"] = cur_hash
                dec_stage["updated_at"] = datetime.now().isoformat()
                safe_atomic_write_json(manifest_path, manifest, description="reconciliação do manifesto")
        except Exception as e:
            logger.debug(f"Manifest reconciliation skipped: {e}")

    return manifest


def _init_default_manifest(job_ctx: Any) -> Dict[str, Any]:
    manifest = {
        "manifest_version": 1,
        "mode": "OBSERVABILITY_ONLY",
        "job_id": job_ctx.job_id,
        "created_at": datetime.now().isoformat(),
        "input_video": str(job_ctx.input_video),
        "stages": {
            "safe_job": {
                "status": "COMPLETED" if job_ctx.job_dir.exists() else "PENDING",
                "completed_at": datetime.now().isoformat()
            },
            "audio": {
                "status": "COMPLETED" if getattr(job_ctx, "audio_wav_path", None) and job_ctx.audio_wav_path.exists() else "PENDING",
            },
            "whisper": {
                "status": "COMPLETED" if getattr(job_ctx, "transcript_json_path", None) and job_ctx.transcript_json_path.exists() else "PENDING",
            },
            "decisions": {
                "status": "COMPLETED" if job_ctx.decisions_json_path.exists() else "PENDING",
                "canonical_decisions_hash": "",
                "updated_at": datetime.now().isoformat()
            },
            "render": {
                "status": "PENDING",
                "latest_version": 0,
                "rendered_with_decisions_hash": "",
                "updated_at": None
            }
        }
    }
    return manifest


def update_manifest_stage(
    job_ctx: Any,
    stage_name: str,
    stage_data: Dict[str, Any]
) -> Dict[str, Any]:
    """Atomically updates a stage in job_manifest.json."""
    manifest_path = job_ctx.job_dir / "job_manifest.json"
    manifest = create_or_load_manifest(job_ctx)
    stage = manifest.setdefault("stages", {}).setdefault(stage_name, {})
    stage.update(stage_data)
    stage["updated_at"] = datetime.now().isoformat()
    safe_atomic_write_json(manifest_path, manifest, description=f"atualização do estágio {stage_name} no manifesto")
    return manifest


def derive_render_status(
    manifest: Dict[str, Any],
    current_decisions_hash: str
) -> Tuple[str, bool]:
    """
    Derives render status dynamically. Never reads or writes a persisted 'is_stale' field.
    
    Returns:
        (render_status, render_is_stale)
        where render_status is "CURRENT", "STALE", or "MISSING".
    """
    render_stage = manifest.get("stages", {}).get("render", {})
    rendered_hash = render_stage.get("rendered_with_decisions_hash", "")
    latest_version = render_stage.get("latest_version", 0)

    if not rendered_hash or latest_version == 0:
        return "MISSING", True

    if rendered_hash == current_decisions_hash:
        return "CURRENT", False
    else:
        return "STALE", True
