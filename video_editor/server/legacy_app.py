import os
import re
import json
import shutil
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse

from datetime import datetime
from pydantic import BaseModel

from video_editor.analyzer.base import DecisionsDoc, SegmentCategory
from video_editor.core.audio_extractor import AudioExtractor
from video_editor.core.vad import SilenceDetector
from video_editor.core.transcriber import Transcriber
from video_editor.core.segmenter import Segmenter
from video_editor.analyzer.pipeline import AnalysisPipeline
from video_editor.cut_engine.ffmpeg_renderer import FFmpegRenderer
from video_editor.cut_engine.srt_generator import SRTGenerator
from video_editor.core.security import assert_safe_write_path, assert_safe_ffmpeg_output, assert_safe_job_id, InvalidJobIdError
from video_editor.core.job_manager import JobManager, JobContext
from config.settings import DEFAULT_WHISPER_MODEL, WHISPER_DEVICE, WHISPER_COMPUTE_TYPE, JOBS_DIR
from video_editor.core.title_generator import TitleGenerator

from video_editor.artifacts.schema import (
    ArtifactEnvelope, ArtifactStatus, ProvenanceMode, InputArtifactRef, ArtifactType
)
from video_editor.artifacts.registry import ArtifactRegistry
from video_editor.artifacts.dag import (
    compute_file_sha256, compute_data_sha256, compute_decisions_hash, get_persona_hash, get_current_git_commit
)
from video_editor.core.canonical_hash import build_effective_render_plan, canonical_decisions_hash
from video_editor.core.atomic_io import safe_atomic_write, safe_atomic_write_json, atomic_read_json
from video_editor.core.job_lock import job_lock, JobLockTimeoutError
from video_editor.core.job_manifest import create_or_load_manifest, update_manifest_stage, derive_render_status

logger = logging.getLogger(__name__)

app = FastAPI(title="VideoEditor Local API", version="0.2.0")

@app.exception_handler(InvalidJobIdError)
async def invalid_job_id_handler(request: Request, exc: InvalidJobIdError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})

# Global state in memory for local single-user workflow
STATE: Dict[str, Any] = {
    "project_dir": Path(".").resolve(),
    "video_path": None,
    "decisions_path": None,
    "decisions": None,
    "job_context": None,
    "rendering": False,
    "render_result": None
}

class OverrideRequest(BaseModel):
    job_id: Optional[str] = None
    segment_id: Optional[int] = None
    flag_id: Optional[str] = None
    silence_id: Optional[int] = None
    action: str  # "KEEP", "CUT", "COMPRESS", "CREATIVE_PAUSE", "WRONG_DETECTION"
    reason: Optional[str] = None
    expected_revision: Optional[int] = None


class RenderRequest(BaseModel):
    job_id: Optional[str] = None
    custom_output_name: Optional[str] = None

class CreateJobRequest(BaseModel):
    video_path: str
    mode: str = "FAST_READONLY"
    compute_sha256: bool = False


class SaveMarkersRequest(BaseModel):
    markers: List[Dict[str, Any]]

@app.get("/")
async def index():
    studio_html = Path(__file__).resolve().parent.parent.parent / "ui" / "studio.html"
    if studio_html.exists():
        return FileResponse(studio_html)
    review_html = Path(__file__).resolve().parent.parent.parent / "ui" / "review.html"
    if review_html.exists():
        return FileResponse(review_html)
    return HTMLResponse("<h1>VideoEditor Studio Server Running</h1>")

@app.get("/studio")
async def studio_page():
    studio_html = Path(__file__).resolve().parent.parent.parent / "ui" / "studio.html"
    if studio_html.exists():
        return FileResponse(studio_html)
    return HTMLResponse("<h1>Studio Dashboard</h1>")

@app.get("/review")
@app.get("/review.html")
async def review_page():
    review_html = Path(__file__).resolve().parent.parent.parent / "ui" / "review.html"
    if review_html.exists():
        return FileResponse(review_html)
    return HTMLResponse("<h1>Review Page Not Found</h1>")

@app.get("/title_review")
@app.get("/title_review.html")
async def title_review_page():
    tr_html = Path(__file__).resolve().parent.parent.parent / "ui" / "title_review.html"
    if tr_html.exists():
        return FileResponse(tr_html)
    return HTMLResponse("<h1>Title Review Page Not Found</h1>")

@app.get("/api/studio/library")
async def get_studio_library():
    """Scans and returns the library from D:\\Videos (READ-ONLY) with OBS dates, durations, and job statuses."""
    jm = JobManager()
    return jm.scan_source_library()

from video_editor.core.persona import get_persona_context, reload_persona

@app.get("/api/persona")
async def get_persona_info():
    """Returns current PERSONA.md status and metadata."""
    return get_persona_context()

@app.post("/api/persona/reload")
async def reload_persona_info():
    """Forces reload of PERSONA.md from disk."""
    return reload_persona()

from video_editor.core.llm.resource_manager import get_llm_resource_manager

@app.get("/api/llm/status")
async def get_llm_status():
    """Returns current local LLM lifecycle status, RAM metrics, and loaded models."""
    rm = get_llm_resource_manager()
    return rm.get_status()

@app.post("/api/llm/load")
async def load_llm_model(req: Optional[Dict[str, Any]] = None):
    """Explicitly loads the local LLM model into RAM with memory guard check."""
    rm = get_llm_resource_manager()
    model_name = req.get("model") if req else None
    success, msg = rm.load_model(model_name)
    status = rm.get_status()
    if not success:
        return JSONResponse(status_code=400, content={"success": False, "message": msg, "status": status})
    return {"success": True, "message": msg, "status": status}

@app.post("/api/llm/unload")
async def unload_llm_model(req: Optional[Dict[str, Any]] = None):
    """Explicitly unloads the local LLM model from memory to free RAM."""
    rm = get_llm_resource_manager()
    emergency_all = bool(req.get("all", False)) if req else False
    model_name = req.get("model") if req else None
    success, msg = rm.unload_model(model_name=model_name, emergency_all=emergency_all)
    status = rm.get_status()
    return {"success": success, "message": msg, "status": status}

@app.get("/api/source/videos")
async def list_source_videos():
    """Lists video files available in the read-only D:\\Videos folder."""
    jm = JobManager()
    return jm.list_source_videos()

def apply_containment_guards(dec: Dict[str, Any], job_dir: Path) -> Dict[str, Any]:
    """
    FASE 0 Containment Guardrails:
    1. Grounding: any source lacking real fetch/snapshot/hash MUST NOT display
       SUPPORTED or CONTRADICTED. Instead, marked as UNVERIFIED_PROVENANCE / SOURCE_DECLARED_ONLY.
    2. Titles: if metadata was generated by TitleGenerator V1, mark as LEGACY_TITLE_ARTIFACT.
    3. Artifacts: if decisions lack valid provenance metadata/hashes, mark as UNKNOWN_PROVENANCE.
    """
    sources = dec.get("research_sources", [])
    valid_source_ids = set()
    for s in sources:
        # Check if source has genuine snapshot on disk and valid content_hash
        has_hash = bool(s.get("content_hash"))
        doc_path = job_dir / "research" / "documents" / f"{s.get('source_id')}.txt"
        if has_hash and doc_path.exists():
            valid_source_ids.add(s.get("source_id"))
            s["provenance_status"] = "SOURCE_FETCHED"
        else:
            s["provenance_status"] = "SOURCE_DECLARED_ONLY"

    claims = dec.get("claims", [])
    for c in claims:
        # If claim asserts SUPPORTED, CONTRADICTED, or VERIFIED without valid provenance source:
        v_status = c.get("verification_status")
        if v_status in ["SUPPORTED", "CONTRADICTED", "VERIFIED", "PARTIALLY_SUPPORTED"]:
            cited = (c.get("supporting_source_ids") or []) + (c.get("contradicting_source_ids") or [])
            if not cited or any(sid not in valid_source_ids for sid in cited):
                c["original_verification_status"] = v_status
                c["verification_status"] = "UNVERIFIED_PROVENANCE"
                c["provenance_mode"] = "SOURCE_DECLARED_ONLY"
                orig_notes = c.get("grounding_notes") or ""
                if "[UNVERIFIED_PROVENANCE" not in orig_notes:
                    c["grounding_notes"] = f"[UNVERIFIED_PROVENANCE / SOURCE_DECLARED_ONLY] {orig_notes}".strip()

    # Titles containment
    metadata = dec.get("job_metadata", {})
    if metadata:
        if metadata.get("engine_version") != "TitleEngineV2":
            metadata["provenance_status"] = "LEGACY_TITLE_ARTIFACT"
            metadata["engine_name"] = "TitleGenerator_V1"

    # Artifacts containment
    if not dec.get("provenance") and not dec.get("content_hash"):
        dec["provenance_status"] = "UNKNOWN_PROVENANCE"

    return dec


@app.post("/api/jobs/{job_id}/select")
async def select_job(job_id: str):
    """Loads an existing job as the active project for review and rendering."""
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    j_dir = job_ctx.job_dir
    d_path = job_ctx.decisions_json_path
    if not d_path.exists():
        raise HTTPException(status_code=404, detail=f"decisions.json não encontrado no job '{job_id}'.")

    with open(d_path, "r", encoding="utf-8") as f:
        dec = json.load(f)

    # Read metadata or generate if missing
    meta_path = j_dir / "job_metadata.json"
    metadata = {}
    if meta_path.exists():
        try:
            with open(meta_path, "r", encoding="utf-8") as mf:
                metadata = json.load(mf)
        except Exception:
            pass
    else:
        # Generate on the fly from transcript
        t_path = job_ctx.transcript_json_path
        if t_path.exists():
            try:
                with open(t_path, "r", encoding="utf-8") as tf:
                    t_raw = json.load(tf)
                text = " ".join(s.get("text", "") for s in t_raw)
                metadata = TitleGenerator().generate_titles(text, job_ctx.input_video.name, job_dir=j_dir)
            except Exception:
                pass

    dec["job_metadata"] = metadata
    dec["job_id"] = job_id

    markers_path = j_dir / "analysis" / "markers.json"
    markers = []
    if markers_path.exists():
        try:
            with open(markers_path, "r", encoding="utf-8") as mkf:
                markers = json.load(mkf)
        except Exception:
            pass
    dec["markers"] = markers

    # Attach claims if available
    claims_path = j_dir / "analysis" / "claims.json"
    claims = []
    if claims_path.exists():
        try:
            with open(claims_path, "r", encoding="utf-8") as cf:
                c_doc = json.load(cf)
                claims = c_doc.get("claims", [])
        except Exception:
            pass
    dec["claims"] = claims

    # Attach research sources if available
    sources_path = j_dir / "research" / "sources.json"
    sources = []
    if sources_path.exists():
        try:
            with open(sources_path, "r", encoding="utf-8") as sf:
                sources = json.load(sf)
        except Exception:
            pass
    dec["research_sources"] = sources
    dec = apply_containment_guards(dec, j_dir)

    set_project_state(
        project_dir=j_dir,
        video_path=job_ctx.input_video,
        decisions_path=d_path,
        job_context=job_ctx
    )

    return {"status": "success", "job_id": job_id, "decisions": dec, "metadata": metadata, "markers": markers}


@app.post("/api/jobs/create")
async def create_and_process_job(req: CreateJobRequest):
    """
    Creates an isolated job, copies the raw video from D:\\Videos, validates integrity,
    and runs the full audio extraction, transcription, and analysis pipeline.
    """
    jm = JobManager()
    try:
        job = jm.create_job(req.video_path, mode=req.mode, compute_sha256=req.compute_sha256)
    except Exception as e:
        logger.error(f"Erro ao criar job: {e}")
        raise HTTPException(status_code=400, detail=str(e))

    try:
        # 1. Media info & audio extraction from local workspace copy
        extractor = AudioExtractor()
        media_info = extractor.get_media_info(job.input_video)
        extractor.extract_audio_wav(job.input_video, job.wav_path)

        # 2. Silence detection
        silence_detector = SilenceDetector()
        silences = silence_detector.detect_silences(job.wav_path)

        # 3. Transcription with word timestamps
        transcriber = Transcriber(model_size=DEFAULT_WHISPER_MODEL, device=WHISPER_DEVICE, compute_type=WHISPER_COMPUTE_TYPE)
        raw_whisper_segments = transcriber.transcribe(job.wav_path)

        # 4. Sentence segmentation & risk/mechanical analysis
        segmenter = Segmenter()
        segments = segmenter.segment_transcript(raw_whisper_segments, silences)

        pipeline = AnalysisPipeline()
        decisions_doc = pipeline.run(
            raw_segments=segments,
            media_info=media_info,
            whisper_model=DEFAULT_WHISPER_MODEL,
            whisper_device=WHISPER_DEVICE
        )

        # 5. Generate friendly display_title and 3-5 YouTube title suggestions
        rm = get_llm_resource_manager()
        with rm.session(task_name=f"Job Analysis {job.job_id}"):
            transcript_text = " ".join(s.get("text", "") for s in raw_whisper_segments)
            title_gen = TitleGenerator()
            metadata = title_gen.generate_titles(
                transcript_text=transcript_text,
                source_filename=job.input_video.name,
                job_dir=job.job_dir
            )

        # 6. Save transcript.json, transcript.srt, and decisions.json
        with open(job.transcript_json_path, "w", encoding="utf-8") as f:
            json.dump(raw_whisper_segments, f, ensure_ascii=False, indent=2)

        srt_gen = SRTGenerator()
        srt_gen.export_srt(
            [s.model_dump() for s in decisions_doc.segments],
            job.transcript_srt_path,
            cut_mode=False
        )

        doc_dict = decisions_doc.model_dump()
        doc_dict["job_metadata"] = metadata
        doc_dict["job_id"] = job.job_id

        with open(job.decisions_json_path, "w", encoding="utf-8") as f:
            json.dump(doc_dict, f, ensure_ascii=False, indent=2)

        # Copy review.html into job/review/
        source_review_html = Path(__file__).resolve().parent.parent.parent / "ui" / "review.html"
        if source_review_html.exists():
            shutil.copy2(source_review_html, job.review_html_path)

        # Update state for virtual rough cut playback
        set_project_state(
            project_dir=job.job_dir,
            video_path=job.input_video,
            decisions_path=job.decisions_json_path,
            job_context=job
        )

        return {
            "status": "success",
            "job_id": job.job_id,
            "decisions": doc_dict,
            "metadata": metadata
        }
    except Exception as e:

        logger.error(f"Erro no processamento do job: {e}")
        raise HTTPException(status_code=500, detail=f"Erro ao processar vídeo: {str(e)}")

@app.get("/api/project")
async def get_project(job_id: Optional[str] = None):
    target_job_id = job_id
    if not target_job_id:
        target_job_id = STATE.get("active_job_id")
        if not target_job_id and STATE.get("job_context"):
            target_job_id = getattr(STATE["job_context"], "job_id", None)
        if not target_job_id and STATE.get("decisions_path"):
            p = Path(STATE["decisions_path"]).resolve()
            if p.parent.name == "analysis":
                target_job_id = p.parent.parent.name

        if not target_job_id:
            # Compatibility adapter for legacy tests / pages
            if STATE.get("decisions"):
                logger.warning("DEPRECATED: /api/project chamado sem job_id. Retornando STATE['decisions'] legado.")
                return STATE["decisions"]
            raise HTTPException(status_code=400, detail="JOB_ID_REQUIRED: 'job_id' é obrigatório para carregar projeto.")
        logger.warning(f"DEPRECATED: /api/project chamado sem job_id explícito. Usando active_job_id legada: {target_job_id}")

    assert_safe_job_id(target_job_id)
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(target_job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Job '{target_job_id}' não encontrado: {e}")

    j_dir = job_ctx.job_dir
    d_path = job_ctx.decisions_json_path
    if not d_path.exists():
        raise HTTPException(status_code=404, detail=f"decisions.json não encontrado para o job '{target_job_id}'.")

    dec = atomic_read_json(d_path)

    meta_path = j_dir / "job_metadata.json"
    meta = {}
    if meta_path.exists():
        try:
            with open(meta_path, "r", encoding="utf-8") as mf:
                meta = json.load(mf)
        except Exception:
            pass
    dec["job_metadata"] = meta
    dec["job_id"] = target_job_id

    markers_path = j_dir / "analysis" / "markers.json"
    markers = []
    if markers_path.exists():
        try:
            with open(markers_path, "r", encoding="utf-8") as mkf:
                markers = json.load(mkf)
        except Exception:
            pass
    dec["markers"] = markers

    # Attach claims if available
    claims_path = j_dir / "analysis" / "claims.json"
    claims = []
    if claims_path.exists():
        try:
            with open(claims_path, "r", encoding="utf-8") as cf:
                c_doc = json.load(cf)
                claims = c_doc.get("claims", [])
        except Exception:
            pass
    dec["claims"] = claims

    # Attach research sources if available
    sources_path = j_dir / "research" / "sources.json"
    sources = []
    if sources_path.exists():
        try:
            with open(sources_path, "r", encoding="utf-8") as sf:
                sources = json.load(sf)
        except Exception:
            pass
    dec["research_sources"] = sources

    # Attach video context if available
    vctx_path = j_dir / "analysis" / "video_context.json"
    if vctx_path.exists():
        try:
            with open(vctx_path, "r", encoding="utf-8") as vf:
                dec["video_context"] = json.load(vf)
        except Exception:
            pass

    # Evaluate and attach ArtifactRegistry per-job
    reg = ArtifactRegistry(j_dir)
    dec["artifact_registry"] = reg.to_dict()

    # Observability manifest load / reconcile
    try:
        manifest = create_or_load_manifest(job_ctx)
    except Exception as me:
        logger.debug(f"Manifest observability read skipped: {me}")
        manifest = {}

    # Canonical hash & dynamic staleness derivation
    current_dec_hash = canonical_decisions_hash(dec)
    decision_revision = dec.get("decision_revision", 0)

    render_status, render_is_stale = derive_render_status(manifest, current_dec_hash)

    # Dynamic status on versions list for client display
    versions = dec.get("versions", [])
    for v in versions:
        stored_h = v.get("rendered_with_decisions_hash") or v.get("decisions_hash")
        if stored_h and stored_h == current_dec_hash:
            v["is_stale"] = False
            v["status"] = "CURRENT"
        else:
            v["is_stale"] = True
            v["status"] = "STALE"

    dec["decision_revision"] = decision_revision
    dec["decisions_hash"] = current_dec_hash
    dec["render_status"] = render_status
    dec["render_is_stale"] = render_is_stale

    dec = apply_containment_guards(dec, j_dir)
    return dec


@app.get("/api/jobs/{job_id}/markers")
async def get_job_markers(job_id: str):
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))
    markers_path = job_ctx.job_dir / "analysis" / "markers.json"
    if markers_path.exists():
        try:
            with open(markers_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

@app.post("/api/jobs/{job_id}/markers")
async def save_job_markers(job_id: str, req: SaveMarkersRequest):
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))
    markers_path = job_ctx.job_dir / "analysis" / "markers.json"
    markers_path.parent.mkdir(parents=True, exist_ok=True)
    with open(markers_path, "w", encoding="utf-8") as f:
        json.dump(req.markers, f, ensure_ascii=False, indent=2)
    return {"status": "success", "count": len(req.markers)}

class AddSourceRequest(BaseModel):
    title: str
    publisher: str
    text: str
    source_type: Optional[str] = "REPUTABLE_JOURNALISM"
    authority_level: Optional[int] = 4
    url_or_path: Optional[str] = ""

@app.get("/api/jobs/{job_id}/claims")
async def get_job_claims(job_id: str):
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))
    c_path = job_ctx.job_dir / "analysis" / "claims.json"
    if c_path.exists():
        try:
            with open(c_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"claims": []}
    return {"claims": []}

@app.get("/api/jobs/{job_id}/research/sources")
async def get_job_research_sources(job_id: str):
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))
    s_path = job_ctx.job_dir / "research" / "sources.json"
    if s_path.exists():
        try:
            with open(s_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

@app.get("/api/jobs/{job_id}/context")
async def get_job_video_context(job_id: str):
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))
    ctx_path = job_ctx.job_dir / "analysis" / "video_context.json"
    if ctx_path.exists():
        try:
            with open(ctx_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

@app.post("/api/jobs/{job_id}/research/add")
async def add_job_research_source(job_id: str, req: AddSourceRequest):
    from video_editor.grounding.research_index import ResearchIndex
    from video_editor.grounding.schema import SourceType
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))
    r_dir = job_ctx.job_dir / "research"
    index = ResearchIndex(research_dir=r_dir)
    st = getattr(SourceType, req.source_type, SourceType.REPUTABLE_JOURNALISM)
    slug = re.sub(r"[^a-zA-Z0-9_]+", "_", req.title.lower())[:30].strip("_")
    sid = f"src_{slug}_{int(datetime.now().timestamp())}"
    source = index.ingest_manual_text(
        source_id=sid,
        publisher=req.publisher,
        title=req.title,
        text=req.text,
        source_type=st,
        authority_level=req.authority_level,
        url_or_path=req.url_or_path
    )
    return {"status": "success", "source": source.model_dump()}


class EditorialTrimFeedbackRequest(BaseModel):
    job_id: str
    unit_id: str
    decision: str  # KEEP, REMOVE, SHORTEN, UNSURE
    decision_mode: Optional[str] = "DIRECT"  # SHORTEN_AS_SUGGESTED, SHORTEN_ADJUST, DIRECT
    was_blind: Optional[bool] = True
    human_reason: Optional[str] = None  # PACING, REDUNDANCY, PERSONALITY, CLARITY, CALLBACK, HUMOR, OTHER
    features: Optional[Dict[str, Any]] = None
    system_recommendation: Optional[str] = None
    removability_score: Optional[float] = 0.0
    kept_spans: Optional[List[Dict[str, Any]]] = None
    removed_spans: Optional[List[Dict[str, Any]]] = None
    adjusted_spans: Optional[List[Dict[str, Any]]] = None
    human_keep_ranges: Optional[List[Dict[str, Any]]] = None
    human_remove_ranges: Optional[List[Dict[str, Any]]] = None
    notes: Optional[str] = None
    editorial_trim_artifact_id: Optional[str] = None


@app.get("/api/jobs/{job_id}/editorial_trim")
async def get_job_editorial_trim(job_id: str):
    """Returns analysis/editorial_trim.json, generating it via EditorialTrimEngine if not found."""
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

    t_path = job_ctx.job_dir / "analysis" / "editorial_trim.json"
    if not t_path.exists():
        from video_editor.trim.engine import EditorialTrimEngine
        engine = EditorialTrimEngine()
        try:
            engine.analyze_job(job_ctx.job_dir)
        except Exception as e:
            logger.error(f"Failed to compute editorial trim for {job_id}: {e}")
            raise HTTPException(status_code=500, detail=str(e))

    if t_path.exists():
        try:
            with open(t_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error reading editorial_trim.json: {e}")
    return {"total_units": 0, "summary_counts": {}, "assessments": []}


@app.post("/api/editorial_trim/feedback")
async def record_editorial_trim_feedback(req: EditorialTrimFeedbackRequest):
    """Records human review decision to editor_memory/editorial_trim_feedback.jsonl and returns revealed item."""
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(req.job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

    # Stale artifact guard: reject voting on stale editorial_trim artifact
    reg = ArtifactRegistry(job_ctx.job_dir)
    trim_status = reg.evaluate_status("editorial_trim")
    if trim_status == ArtifactStatus.STALE:
        raise HTTPException(
            status_code=409,
            detail="STALE_ARTIFACT_ERROR: A análise editorial deste job está desatualizada (STALE). Recarregue a análise editorial antes de votar."
        )

    from video_editor.trim.feedback_store import FeedbackStore
    store = FeedbackStore()
    record = store.record_decision(
        unit_id=req.unit_id,
        video_id=req.job_id,
        editorial_trim_artifact_id=req.editorial_trim_artifact_id or "editorial_trim",
        features=req.features or {},
        system_recommendation=req.system_recommendation or "",
        removability_score=req.removability_score or 0.0,
        human_decision=req.decision,
        decision_mode=req.decision_mode or "DIRECT",
        was_blind=req.was_blind if req.was_blind is not None else True,
        human_reason=req.human_reason,
        kept_spans=req.kept_spans,
        removed_spans=req.removed_spans,
        adjusted_spans=req.adjusted_spans,
        human_keep_ranges=req.human_keep_ranges,
        human_remove_ranges=req.human_remove_ranges,
        notes=req.notes
    )


    # Load unredacted item to return to client immediately post-vote
    revealed_item = None
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(req.job_id)
        q_path = job_ctx.job_dir / "analysis" / "human_review_queue.json"
        if q_path.exists():
            with open(q_path, "r", encoding="utf-8") as f:
                q_data = json.load(f)
            target = next((it for it in q_data.get("items", []) if it.get("unit_id") == req.unit_id), None)
            if target:
                revealed_item = dict(target)
                revealed_item["is_redacted"] = False
                revealed_item["user_decision"] = record
    except Exception as e:
        logger.debug(f"Could not load revealed item for {req.unit_id}: {e}")

    return {"success": True, "record": record, "revealed_item": revealed_item}


class TitleReviewVoteRequest(BaseModel):
    job_id: str
    review_round_id: str
    candidate_id: str
    vote: Optional[str] = None
    human_label: Optional[str] = None
    would_click: Optional[str] = None
    tags: Optional[List[str]] = None
    comment: Optional[str] = None
    notes: Optional[str] = None


class TitleReviewPairwiseRequest(BaseModel):
    job_id: str
    review_round_id: str
    candidate_a_id: str
    candidate_b_id: str
    winner: str
    question: Optional[str] = "Qual título você publicaria?"
    comment: Optional[str] = None


@app.post("/api/title_review/vote")
async def record_title_review_vote(req: TitleReviewVoteRequest):
    """
    Records a human vote on a blind title candidate.
    Stale upstream guard:
    Rejects voting if any upstream artifact of the job or review round is STALE or UNKNOWN_PROVENANCE.
    Persists feedback to editor_memory/title_review_feedback.jsonl with provenance HUMAN_REVIEW.
    """
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(req.job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Job '{req.job_id}' not found: {e}")

    # Validate title review round integrity, upstream artifacts, provenance, and cohort
    from video_editor.title.review_validator import validate_title_review_round
    is_valid, reason, details = validate_title_review_round(
        job_dir=job_ctx.job_dir,
        review_round_id=req.review_round_id,
        candidate_id=req.candidate_id
    )
    if not is_valid:
        raise HTTPException(
            status_code=409,
            detail=reason
        )

    # Determine human_label
    label = req.human_label or req.vote or "APPROVED"
    comment = req.comment or req.notes

    # Collect upstream hashes for audit trail
    upstream_hashes = {}
    analysis_dir = job_ctx.job_dir / "analysis"
    for aid in ["video_context", "claims", "grounding_results", "titles_v2_shadow"]:
        ap = analysis_dir / f"{aid}.json"
        if ap.exists():
            upstream_hashes[aid] = compute_file_sha256(ap)

    from video_editor.title.feedback_store import TitleFeedbackStore
    store = TitleFeedbackStore()
    try:
        rec = store.record_vote(
            review_round_id=req.review_round_id,
            job_id=req.job_id,
            candidate_id=req.candidate_id,
            human_label=label,
            would_click=req.would_click,
            tags=req.tags,
            comment=comment,
            upstream_hashes=upstream_hashes
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    return {
        "status": "success",
        "job_id": req.job_id,
        "review_round_id": req.review_round_id,
        "candidate_id": req.candidate_id,
        "vote": label,
        "human_label": label,
        "record": rec
    }


@app.post("/api/title_review/pairwise")
async def record_title_review_pairwise(req: TitleReviewPairwiseRequest):
    """
    Records a human pairwise comparison between two titles of the SAME video.
    Rejects voting if any upstream artifact is stale or if candidates belong to different videos.
    """
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(req.job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Job '{req.job_id}' not found: {e}")

    # Validate candidates against the active round
    from video_editor.title.review_validator import validate_title_review_round
    for cid in [req.candidate_a_id, req.candidate_b_id]:
        is_valid, reason, details = validate_title_review_round(
            job_dir=job_ctx.job_dir,
            review_round_id=req.review_round_id,
            candidate_id=cid
        )
        if not is_valid:
            raise HTTPException(
                status_code=409,
                detail=f"Candidate {cid} validation failed: {reason}"
            )

    # Collect upstream hashes for audit trail
    upstream_hashes = {}
    analysis_dir = job_ctx.job_dir / "analysis"
    for aid in ["video_context", "claims", "grounding_results", "titles_v2_shadow"]:
        ap = analysis_dir / f"{aid}.json"
        if ap.exists():
            upstream_hashes[aid] = compute_file_sha256(ap)

    from video_editor.title.feedback_store import TitleFeedbackStore
    store = TitleFeedbackStore()
    try:
        rec = store.record_pairwise(
            review_round_id=req.review_round_id,
            job_id=req.job_id,
            candidate_a_id=req.candidate_a_id,
            candidate_b_id=req.candidate_b_id,
            winner=req.winner,
            question=req.question or "Qual título você publicaria?",
            comment=req.comment,
            upstream_hashes=upstream_hashes
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    return {
        "status": "success",
        "job_id": req.job_id,
        "review_round_id": req.review_round_id,
        "candidate_a_id": req.candidate_a_id,
        "candidate_b_id": req.candidate_b_id,
        "winner": req.winner,
        "record": rec
    }


@app.get("/api/title_review/queue")
async def get_title_review_queue(
    round_id: Optional[str] = None,
    only_v2: bool = True,
    include_control: bool = True
):
    """
    Returns strictly the blind review queue for the active review round.
    Hides all engine names, V1/V2 labels, ranks, scores, personas, and verdicts.
    Only exposes: job_id, candidate_id, title, angle, and control flag.
    """
    if round_id == "round_2_final_with_real_holdout":
        blind_path = Path("TITLE_R2_FINAL_REVIEW_BLIND.json")
        reveal_path = Path("TITLE_R2_FINAL_REVIEW_REVEAL.json")
    else:
        blind_path = Path("TITLE_V2_REVIEW_BLIND.json")
        reveal_path = Path("TITLE_V2_REVIEW_REVEAL.json")

    if not blind_path.exists() or not reveal_path.exists():
        raise HTTPException(status_code=404, detail="Review manifests not found.")

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_data = json.load(f)
    with open(reveal_path, "r", encoding="utf-8") as f:
        reveal_data = json.load(f)

    active_round = reveal_data.get("review_round_id")
    if round_id and round_id != active_round:
        raise HTTPException(status_code=400, detail=f"Requested round '{round_id}' does not match active round '{active_round}'.")

    reveal_manifest = reveal_data.get("reveal_manifest", {})
    queue = []
    control_job = "vorcaro_test_sample_2026-09-30_211927"

    for item in blind_data.get("blind_review_queue", []):
        cid = item.get("candidate_id")
        jid = item.get("job_id")
        meta = reveal_manifest.get(cid, {})

        if only_v2 and meta.get("identity") not in ("V2_SHADOW", "V2_CHALLENGER_R2", "V2_BASELINE_R1"):
            continue

        is_control = (jid == control_job)
        if not include_control and is_control:
            continue

        queue.append({
            "job_id": jid,
            "candidate_id": cid,
            "title": item.get("title"),
            "angle": item.get("angle"),
            "is_control": is_control,
            "review_round_id": active_round
        })

    return {
        "review_round_id": active_round,
        "review_cohort": reveal_data.get("review_cohort", "DETERMINISTIC_CONTEXT"),
        "total_items": len(queue),
        "items": queue
    }


@app.get("/api/title_review/metrics")
async def get_title_review_metrics(
    round_id: Optional[str] = "round_2_clean_shadow_fase_1d2",
    exclude_fixtures: bool = True
):
    """
    Returns summary human editorial calibration metrics for the specified round.
    """
    from video_editor.title.feedback_store import TitleFeedbackStore
    store = TitleFeedbackStore()
    return store.compute_metrics(review_round_id=round_id, exclude_fixtures=exclude_fixtures)


@app.get("/api/title_review/feedback")
async def get_title_review_feedback(round_id: Optional[str] = "round_2_clean_shadow_fase_1d2"):
    """
    Returns recorded feedback records for the specified round to rehydrate review state.
    """
    from video_editor.title.feedback_store import TitleFeedbackStore
    store = TitleFeedbackStore()
    return store.get_records(review_round_id=round_id)


@app.get("/api/jobs/{job_id}/editorial_review_queue")
async def get_job_editorial_review_queue(job_id: str):
    """
    Returns analysis/human_review_queue.json with server-side blind redaction.
    Before the human vote is persisted, internal model fields are redacted server-side:
    - system_recommendation
    - removability_score
    - review_category
    - why_remove
    - why_keep
    - editorial_conflict
    - removal_damage
    - review_flags
    - review_note
    - dependencies_outgoing
    - dependencies_incoming
    - optional_spans
    """
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

    q_path = job_ctx.job_dir / "analysis" / "human_review_queue.json"
    if not q_path.exists():
        t_path = job_ctx.job_dir / "analysis" / "editorial_trim.json"
        if not t_path.exists():
            from video_editor.trim.engine import EditorialTrimEngine
            engine = EditorialTrimEngine()
            engine.analyze_job(job_ctx.job_dir)
        with open(t_path, "r", encoding="utf-8") as f:
            from video_editor.trim.schema import EditorialTrimDoc
            trim_doc = EditorialTrimDoc.model_validate_json(f.read())
        from video_editor.trim.review_queue import ReviewQueueBuilder
        builder = ReviewQueueBuilder()
        q_doc = builder.build_queue(trim_doc)
        builder.save_queue(q_doc, job_ctx.job_dir)

    if q_path.exists():
        try:
            with open(q_path, "r", encoding="utf-8") as f:
                queue_data = json.load(f)

            # Check logged decisions to enforce server-side blind redaction
            from video_editor.trim.feedback_store import FeedbackStore
            store = FeedbackStore()
            decisions = store.get_decisions_for_video(job_id)
            dec_map = {d.get("unit_id"): d for d in decisions}

            for item in queue_data.get("items", []):
                uid = item.get("unit_id")
                if uid not in dec_map:
                    # REDACT internal model fields
                    item["recommendation"] = "REDACTED"
                    item["removability_score"] = None
                    item["review_category"] = "REDACTED"
                    item["why_remove"] = "REDACTED"
                    item["why_keep"] = "REDACTED"
                    item["editorial_conflict"] = "REDACTED"
                    item["removal_damage"] = "REDACTED"
                    item["review_flags"] = []
                    item["review_note"] = None
                    item["dependencies_outgoing"] = []
                    item["dependencies_incoming"] = []
                    item["optional_spans"] = []
                    item["is_redacted"] = True
                else:
                    item["is_redacted"] = False
                    item["user_decision"] = dec_map[uid]

            return queue_data
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error reading human_review_queue.json: {e}")
    raise HTTPException(status_code=404, detail="Review queue not found")


@app.get("/api/jobs/{job_id}/editorial_review_item/{unit_id}")
async def get_job_editorial_review_item(job_id: str, unit_id: str):
    """
    Returns an individual review item from human_review_queue.json.
    Server-side Blind Redaction Rule:
    - Pre-vote: returns redacted item (model fields concealed).
    - Post-vote: reveals full unredacted system analysis.
    """
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

    q_path = job_ctx.job_dir / "analysis" / "human_review_queue.json"
    if not q_path.exists():
        raise HTTPException(status_code=404, detail="Review queue not found")

    with open(q_path, "r", encoding="utf-8") as f:
        queue_data = json.load(f)

    target_item = next((it for it in queue_data.get("items", []) if it.get("unit_id") == unit_id), None)
    if not target_item:
        raise HTTPException(status_code=404, detail=f"Unit {unit_id} not found in review queue")

    from video_editor.trim.feedback_store import FeedbackStore
    store = FeedbackStore()
    has_voted = store.has_decision(job_id, unit_id)

    item_copy = dict(target_item)
    if not has_voted:
        item_copy["recommendation"] = "REDACTED"
        item_copy["removability_score"] = None
        item_copy["review_category"] = "REDACTED"
        item_copy["why_remove"] = "REDACTED"
        item_copy["why_keep"] = "REDACTED"
        item_copy["editorial_conflict"] = "REDACTED"
        item_copy["removal_damage"] = "REDACTED"
        item_copy["review_flags"] = []
        item_copy["review_note"] = None
        item_copy["dependencies_outgoing"] = []
        item_copy["dependencies_incoming"] = []
        item_copy["optional_spans"] = []
        item_copy["is_redacted"] = True
    else:
        item_copy["is_redacted"] = False
        decisions = store.get_decisions_for_video(job_id)
        user_dec = next((d for d in decisions if d.get("unit_id") == unit_id), None)
        item_copy["user_decision"] = user_dec

    return item_copy


@app.get("/api/jobs/{job_id}/editorial_metrics")
async def get_job_editorial_metrics(job_id: str):
    """Calculates evaluation metrics if human reviews exist in feedback store."""
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(job_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))

    q_path = job_ctx.job_dir / "analysis" / "human_review_queue.json"
    if not q_path.exists():
        raise HTTPException(status_code=400, detail="Fila de revisão humana não foi gerada para este job.")

    with open(q_path, "r", encoding="utf-8") as f:
        from video_editor.trim.schema import HumanEditorialReviewQueueDoc
        queue_doc = HumanEditorialReviewQueueDoc.model_validate_json(f.read())

    from video_editor.trim.feedback_store import FeedbackStore
    from video_editor.trim.evaluation_metrics import EditorialMetricsEvaluator

    store = FeedbackStore()
    records = store.get_decisions_for_video(job_id)
    if not records:
        raise HTTPException(status_code=400, detail="HUMAN_REVIEW_REQUIRED: Nenhuma decisão humana foi registrada para este job ainda.")

    decisions_map = {r["unit_id"]: r for r in records}
    evaluator = EditorialMetricsEvaluator()
    try:
        result = evaluator.compute_metrics(queue_doc, decisions_map)
        return result.model_dump()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/project/override")
async def override_decision(req: OverrideRequest, job_id: Optional[str] = None):
    target_job_id = req.job_id or job_id
    if not target_job_id:
        raise HTTPException(
            status_code=400,
            detail="JOB_ID_REQUIRED: Operações de override exigem 'job_id' explícito. Não é permitido inferir job de estado global."
        )

    assert_safe_job_id(target_job_id)
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(target_job_id)
        decisions_path = job_ctx.decisions_json_path
        if not decisions_path.exists():
            raise HTTPException(status_code=404, detail=f"decisions.json não encontrado no job '{target_job_id}'.")
        feedback_file = job_ctx.feedback_history_path
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Job '{target_job_id}' não encontrado: {e}")

    try:
        with job_lock(job_ctx, timeout=10.0):
            dec = atomic_read_json(decisions_path)
            current_revision = dec.get("decision_revision", 0)

            if req.expected_revision is not None and req.expected_revision != current_revision:
                raise HTTPException(
                    status_code=409,
                    detail=f"REVISION_CONFLICT: Revisão esperada {req.expected_revision}, mas o documento atual está na revisão {current_revision}."
                )

            modified = False
            target_seg = None
            suggested_action = "KEEP"
            suggested_category = "KEEP"

            # Override on segment
            if req.segment_id is not None:
                for seg in dec.get("segments", []):
                    if seg["id"] == req.segment_id:
                        target_seg = seg
                        suggested_category = seg.get("category", "KEEP")
                        suggested_action = "CUT" if seg.get("status") == "CUT_AUTO" else "KEEP"

                        if req.action in ["KEEP", "WRONG_DETECTION"]:
                            seg["status"] = "KEEP"
                            if req.action == "WRONG_DETECTION":
                                seg["cut_reason"] = "Falso positivo descartado pelo usuário"
                        elif req.action == "CREATIVE_PAUSE":
                            seg["status"] = "KEEP"
                            seg["category"] = "CREATIVE_PAUSE"
                            seg["cut_reason"] = "Pausa criativa declarada pelo usuário"
                        elif req.action == "CUT":
                            seg["status"] = "CUT_AUTO"
                            if not seg.get("cut_reason"):
                                seg["cut_reason"] = "Corte aprovado pelo usuário"

                        dec.setdefault("user_overrides", {})[str(req.segment_id)] = req.action
                        modified = True
                        break

            # Override on flag
            if req.flag_id is not None:
                for flag in dec.get("flags", []):
                    if flag["flag_id"] == req.flag_id:
                        flag["user_override"] = req.action
                        seg_id = flag["segment_id"]
                        for seg in dec.get("segments", []):
                            if seg["id"] == seg_id:
                                target_seg = seg
                                suggested_category = flag.get("category", "REVIEW")
                                suggested_action = "KEEP"

                                if req.action in ["KEEP", "CREATIVE_PAUSE", "WRONG_DETECTION"]:
                                    seg["status"] = "KEEP"
                                    if req.action == "CREATIVE_PAUSE":
                                        seg["category"] = "CREATIVE_PAUSE"
                                elif req.action == "CUT":
                                    seg["status"] = "CUT_AUTO"

                                dec.setdefault("user_overrides", {})[str(seg_id)] = req.action
                                modified = True
                                break
                        break

            # Override on silence
            target_silence = None
            if req.silence_id is not None:
                for sil in dec.get("silences", []):
                    if sil["id"] == req.silence_id:
                        target_silence = sil
                        suggested_category = sil.get("category", "SILENCE")
                        suggested_action = sil.get("suggested_action", "KEEP")

                        if req.action == "COMPRESS":
                            sil["status"] = "COMPRESS"
                        elif req.action == "CREATIVE_PAUSE":
                            sil["status"] = "KEEP"
                            sil["category"] = "CREATIVE_PAUSE"
                            sil["protected_by_creative"] = True
                            sil["cut_start_time"] = None
                            sil["cut_end_time"] = None
                            sil["time_saved_if_compressed"] = 0.0
                        elif req.action == "WRONG_DETECTION":
                            sil["status"] = "KEEP"
                            sil["category"] = "WRONG_DETECTION"
                            sil["cut_start_time"] = None
                            sil["cut_end_time"] = None
                            sil["time_saved_if_compressed"] = 0.0
                        else:  # KEEP
                            sil["status"] = "KEEP"

                        dec.setdefault("user_overrides", {})[f"silence_{req.silence_id}"] = req.action
                        modified = True
                        break

            next_revision = current_revision
            new_hash = canonical_decisions_hash(dec)

            if modified:
                # Recalculate summary metrics
                total_orig = dec.get("metadata", {}).get("duration", 0.0)
                removed = 0.0
                auto_cuts = []
                possible_cuts_count = 0

                for s in dec.get("segments", []):
                    if s.get("category") == "POSSIBLE_CUT" and s.get("status") == "KEEP":
                        possible_cuts_count += 1
                    if s["status"] == "CUT_AUTO":
                        dur = round(s["end_time"] - s["start_time"], 3)
                        removed += dur
                        auto_cuts.append({
                            "segment_id": s["id"],
                            "start_time": s["start_time"],
                            "end_time": s["end_time"],
                            "duration": dur,
                            "transcript": s["transcript"],
                            "reason": s.get("cut_reason") or "Corte manual pelo usuário",
                            "rule": s.get("rule_matched") or "USER_CUT"
                        })

                # Add approved silence compressions
                for sil in dec.get("silences", []):
                    if sil.get("status") == "COMPRESS":
                        removed += sil.get("time_saved_if_compressed", 0.0)

                # Calculate human review statistics
                overrides = dec.get("user_overrides", {})
                accepted_cuts = sum(1 for act in overrides.values() if act in ["CUT", "COMPRESS"])
                rejected_cuts = sum(1 for act in overrides.values() if act in ["KEEP", "WRONG_DETECTION"])
                creative_pauses = sum(1 for act in overrides.values() if act == "CREATIVE_PAUSE")

                total_reviewed_cuts = accepted_cuts + rejected_cuts
                precision = round(accepted_cuts / total_reviewed_cuts, 2) if total_reviewed_cuts > 0 else 1.0
                minutes_saved = round((removed * 1.5) / 60.0, 1)

                dec.setdefault("summary", {})
                dec["summary"]["total_removed_seconds"] = round(removed, 2)
                dec["summary"]["suggested_duration_seconds"] = max(0.0, round(total_orig - removed, 2))
                dec["summary"]["auto_cuts_count"] = len(auto_cuts)
                dec["summary"]["possible_cuts_count"] = possible_cuts_count
                dec["summary"]["cut_auto_accepted"] = accepted_cuts
                dec["summary"]["cut_auto_rejected"] = rejected_cuts
                dec["summary"]["creative_pauses_marked"] = creative_pauses
                dec["summary"]["cut_auto_precision"] = precision
                dec["summary"]["minutes_saved"] = minutes_saved
                dec["auto_cuts"] = auto_cuts

                # Monotonic revision increment
                next_revision = current_revision + 1
                dec["decision_revision"] = next_revision

                # Decisions have changed, so existing renders become STALE
                for v in dec.get("versions", []):
                    v["status"] = "STALE"
                    v["is_stale"] = True
                dec["render_status"] = "STALE"

                # Persist updated decisions.json safely and atomically
                safe_atomic_write_json(decisions_path, dec, description="salvar decisions.json com nova revisão")

                new_hash = canonical_decisions_hash(dec)

                # Update manifest shadow tracking
                try:
                    update_manifest_stage(job_ctx, "decisions", {"canonical_decisions_hash": new_hash})
                except Exception as me:
                    logger.debug(f"Manifest shadow update skipped: {me}")

                # Update ArtifactRegistry if in a job context
                try:
                    reg = ArtifactRegistry(job_ctx.job_dir)
                    reg.register_artifact(
                        ArtifactEnvelope(
                            artifact_id="decisions",
                            artifact_type=ArtifactType.DECISIONS,
                            schema_version="1.0.0",
                            engine_name="AnalysisPipeline",
                            engine_version="1.0.0",
                            generated_at=datetime.now().isoformat(),
                            git_commit=get_current_git_commit(),
                            content_hash=compute_file_sha256(decisions_path),
                            relative_path="analysis/decisions.json",
                            provenance_mode=ProvenanceMode.REAL
                        )
                    )
                except Exception as e:
                    logger.warning(f"Could not register decisions in ArtifactRegistry: {e}")

                # Log decision into analysis/feedback_history.jsonl safely
                actual_job_id = job_ctx.job_id
                source_f = dec.get("metadata", {}).get("source_file", "")
                video_id = Path(source_f).name if source_f else "unknown_video"

                if feedback_file and (target_seg or target_silence):
                    assert_safe_write_path(feedback_file, "gravar feedback_history.jsonl")
                    reason_text = req.reason
                    if not reason_text:
                        if req.action == "CREATIVE_PAUSE":
                            reason_text = "Pausa cômica ou reflexiva com valor estilístico"
                        elif req.action == "WRONG_DETECTION":
                            reason_text = "Falso positivo do motor de corte"
                        elif req.action == "CUT":
                            reason_text = "Corte aprovado pelo editor"
                        elif req.action == "COMPRESS":
                            reason_text = "Compressão de silêncio aprovada pelo editor"
                        else:
                            reason_text = "Manter trecho"

                    start_t = target_silence["start_time"] if target_silence else target_seg["start_time"]
                    end_t = target_silence["end_time"] if target_silence else target_seg["end_time"]
                    trans_t = f"[SILÊNCIO {target_silence['original_duration']}s]" if target_silence else target_seg["transcript"]

                    entry = {
                        "job_id": actual_job_id,
                        "video_id": video_id,
                        "start_time": start_t,
                        "end_time": end_t,
                        "transcript": trans_t,
                        "suggested_category": suggested_category,
                        "suggested_action": suggested_action,
                        "human_action": req.action,
                        "reason": reason_text,
                        "created_at": datetime.now().isoformat()
                    }
                    try:
                        with open(feedback_file, "a", encoding="utf-8") as f:
                            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                    except Exception as e:
                        logger.warning(f"Could not write feedback history: {e}")

            return {
                "status": "success",
                "summary": dec.get("summary", {}),
                "job_id": target_job_id,
                "decision_revision": next_revision,
                "decisions_hash": new_hash,
                "render_status": "STALE",
                "render_is_stale": True
            }
    except JobLockTimeoutError as te:
        raise HTTPException(status_code=409, detail=f"JOB_LOCKED: {str(te)}")

def compute_keep_intervals(dec: Dict[str, Any], total_duration: float) -> List[Dict[str, float]]:
    """Calculates non-destructive KEEP intervals by inverting the union of approved CUTs and compressed silences."""
    return build_effective_render_plan(dec, total_duration=total_duration)["keep_intervals_sec"]

def render_rough_cut_version(job_ctx: JobContext, dec: Dict[str, Any]) -> Dict[str, Any]:
    """Renders a non-destructive versioned rough cut (v1, v2, etc.) and updates preview pointer."""
    total_duration = dec.get("metadata", {}).get("duration", 0.0)

    # 1. HASH = PLANO REAL DO RENDERER
    plan = build_effective_render_plan(dec, total_duration=total_duration)
    keep_intervals = plan["keep_intervals_sec"]
    snapshot_hash = canonical_decisions_hash(dec, total_duration=total_duration)

    # 2. Determine version monotonic counter safely
    existing_versions = dec.get("versions", [])
    on_disk = []
    for f in job_ctx.output_dir.glob("output_roughcut_v*.mp4"):
        m = re.search(r"output_roughcut_v(\d+)\.mp4", f.name)
        if m:
            on_disk.append(int(m.group(1)))

    next_v = max([v.get("version", 1) for v in existing_versions] + on_disk, default=0) + 1

    out_filename = f"output_roughcut_v{next_v}.mp4"
    out_path = job_ctx.output_dir / out_filename
    preview_path = job_ctx.output_dir / "output_roughcut_preview.mp4"
    srt_path = job_ctx.output_dir / f"transcript_roughcut_v{next_v}.srt"
    preview_srt_path = job_ctx.transcript_srt_path

    # Security write safety checks: never overwrite source video!
    assert_safe_ffmpeg_output(job_ctx.input_video, out_path)
    assert_safe_write_path(preview_path, "cópia de preview do roughcut")
    assert_safe_write_path(srt_path, "saída de legendas SRT")

    renderer = FFmpegRenderer()
    srt_gen = SRTGenerator()

    logger.info(f"[AUTO_ROUGH_CUT] Rendering {out_filename} with {len(keep_intervals)} keep intervals...")
    rendered_path = renderer.render_rough_cut(
        input_video=job_ctx.input_video,
        keep_intervals=keep_intervals,
        output_video=out_path,
        total_duration=total_duration,
        padding_seconds=0.0
    )

    try:
        shutil.copy2(rendered_path, preview_path)
    except Exception as e:
        logger.warning(f"Could not update preview copy: {e}")

    kept_segments = [s for s in dec.get("segments", []) if s.get("status") != "CUT_AUTO"]
    srt_gen.export_srt(kept_segments, srt_path, cut_mode=True)
    try:
        shutil.copy2(srt_path, preview_srt_path)
    except Exception:
        pass

    source_hash = compute_file_sha256(job_ctx.input_video) if job_ctx.input_video.exists() else ""
    render_artifact_id = f"render_v{next_v}"

    # Under lock, re-read latest decisions to handle any concurrent mutations that happened during ffmpeg render
    with job_lock(job_ctx, timeout=10.0):
        if job_ctx.decisions_json_path.exists():
            latest_dec = atomic_read_json(job_ctx.decisions_json_path)
        else:
            latest_dec = dec

        # Compute current hash after render finished
        current_dec_hash = canonical_decisions_hash(latest_dec)
        render_is_stale = (current_dec_hash != snapshot_hash)
        render_status = "CURRENT" if not render_is_stale else "STALE"

        version_entry = {
            "version": next_v,
            "render_artifact_id": render_artifact_id,
            "filename": out_filename,
            "relative_path": f"output/{out_filename}",
            "created_at": datetime.now().isoformat(),
            "total_removed_seconds": latest_dec.get("summary", {}).get("total_removed_seconds", 0.0),
            "suggested_duration_seconds": latest_dec.get("summary", {}).get("suggested_duration_seconds", total_duration),
            "decisions_hash": snapshot_hash,
            "rendered_with_decisions_hash": snapshot_hash,
            "source_hash": source_hash,
            "status": render_status,
            "is_stale": render_is_stale
        }
        latest_dec.setdefault("versions", []).append(version_entry)
        latest_dec["active_version"] = next_v
        latest_dec["render_status"] = render_status

        # Register render in ArtifactRegistry
        try:
            reg = ArtifactRegistry(job_ctx.job_dir)
            reg.register_artifact(
                ArtifactEnvelope(
                    artifact_id=render_artifact_id,
                    artifact_type=ArtifactType.RENDER,
                    schema_version="1.0.0",
                    engine_name="FFmpegRenderer",
                    engine_version="1.0.0",
                    generated_at=datetime.now().isoformat(),
                    git_commit=get_current_git_commit(),
                    content_hash=compute_file_sha256(rendered_path),
                    relative_path=f"output/{out_filename}",
                    inputs=[
                        InputArtifactRef(
                            artifact_id="decisions",
                            artifact_type=ArtifactType.DECISIONS,
                            content_hash=snapshot_hash
                        )
                    ],
                    provenance_mode=ProvenanceMode.REAL
                )
            )
        except Exception as e:
            logger.warning(f"Could not register render in ArtifactRegistry: {e}")

        # Atomic write of decisions.json
        safe_atomic_write_json(job_ctx.decisions_json_path, latest_dec, description="salvar decisions.json com versão")

        # Update manifest in shadow
        try:
            update_manifest_stage(job_ctx, "render", {
                "status": "COMPLETED",
                "latest_version": next_v,
                "rendered_with_decisions_hash": snapshot_hash,
                "output_video": str(rendered_path)
            })
        except Exception as me:
            logger.debug(f"Manifest shadow update skipped: {me}")

    return {
        "status": "success",
        "version": next_v,
        "render_artifact_id": render_artifact_id,
        "output_video": str(rendered_path),
        "output_srt": str(srt_path),
        "active_version": next_v,
        "versions": latest_dec.get("versions", []),
        "render_status": render_status,
        "render_is_stale": render_is_stale,
        "rendered_with_decisions_hash": snapshot_hash
    }

@app.post("/api/render")
async def render_roughcut(req: RenderRequest, job_id: Optional[str] = None):
    target_job_id = req.job_id or job_id
    if not target_job_id:
        target_job_id = STATE.get("active_job_id")
        if not target_job_id:
            raise HTTPException(
                status_code=400,
                detail="JOB_ID_REQUIRED: Operações de renderização exigem 'job_id' explícito. Não é permitido inferir job de estado global."
            )
        logger.warning(f"DEPRECATED: /api/render chamado sem job_id explícito. Usando active_job_id legada: {target_job_id}")

    assert_safe_job_id(target_job_id)
    jm = JobManager()
    try:
        job_ctx = jm.get_job_context(target_job_id)
        if not job_ctx.decisions_json_path.exists():
            raise HTTPException(status_code=404, detail=f"decisions.json não encontrado no job '{target_job_id}'.")
        dec = atomic_read_json(job_ctx.decisions_json_path)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Job '{target_job_id}' não encontrado: {e}")

    if not dec or not job_ctx:
        raise HTTPException(status_code=400, detail="Projeto ou JobContext não encontrado para renderização.")

    if not job_ctx.input_video or not job_ctx.input_video.exists():
        raise HTTPException(status_code=400, detail=f"Vídeo de entrada não encontrado: {job_ctx.input_video}")

    try:
        logger.info(f"Executing rough cut render for job '{job_ctx.job_id}'...")
        res = render_rough_cut_version(job_ctx, dec)
        return res
    except JobLockTimeoutError as te:
        raise HTTPException(status_code=409, detail=f"JOB_LOCKED: {str(te)}")
    except Exception as e:
        logger.error(f"Render error: {e}")
        raise HTTPException(status_code=500, detail=f"Erro ao renderizar rough cut: {str(e)}")
        logger.error(f"Render error: {e}")
        raise HTTPException(status_code=500, detail=f"Erro ao renderizar rough cut: {str(e)}")

@app.get("/api/video/stream")
async def stream_video(
    request: Request,
    job_id: Optional[str] = None,
    view: Optional[str] = None,
    version: Optional[int] = None
):
    """Streams the source video or rough cut with full HTTP Range request support for seeking in HTML5."""
    video_path = None
    job_ctx = None
    if job_id:
        assert_safe_job_id(job_id)
        try:
            jm = JobManager()
            job_ctx = jm.get_job_context(job_id)
        except Exception as e:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' não encontrado para streaming: {e}")

    if not job_ctx:
        job_ctx = STATE.get("job_context")

    if job_ctx:
        active_ver = 1
        d_path = job_ctx.decisions_json_path
        if d_path.exists():
            try:
                with open(d_path, "r", encoding="utf-8") as df:
                    d_data = json.load(df)
                    active_ver = d_data.get("active_version", 1)
            except Exception:
                pass

        target_ver = version or active_ver
        roughcut_version_path = job_ctx.output_dir / f"output_roughcut_v{target_ver}.mp4"
        roughcut_preview_path = job_ctx.output_dir / "output_roughcut_preview.mp4"

        roughcut_file = None
        if roughcut_version_path.exists():
            roughcut_file = roughcut_version_path
        elif roughcut_preview_path.exists():
            roughcut_file = roughcut_preview_path
        else:
            any_rc = sorted(job_ctx.output_dir.glob("output_roughcut_*.mp4"))
            if any_rc:
                roughcut_file = any_rc[-1]

        # View selection: "source" / "bruto" vs "roughcut" (default: rough cut if available)
        if view in ["source", "bruto"]:
            video_path = job_ctx.input_video
        elif view == "roughcut":
            video_path = roughcut_file or job_ctx.input_video
        else:
            video_path = roughcut_file or job_ctx.input_video

    if not video_path:
        video_path = STATE.get("video_path")

    if not video_path or not Path(video_path).exists():
        raise HTTPException(status_code=404, detail="Arquivo de vídeo não encontrado.")

    path = Path(video_path).resolve()
    file_size = path.stat().st_size
    range_header = request.headers.get("range")

    # Hard chunk limit: 2MB per HTTP range response (prevents high memory consumption on giant video files)
    MAX_CHUNK_SIZE = 2 * 1024 * 1024

    if range_header:
        range_clean = range_header.replace("bytes=", "").strip()
        parts = range_clean.split("-")
        start = int(parts[0]) if parts[0] else 0
        end_req = int(parts[1]) if len(parts) > 1 and parts[1] else (start + MAX_CHUNK_SIZE - 1)
        end = min(end_req, start + MAX_CHUNK_SIZE - 1, file_size - 1)
    else:
        start = 0
        end = min(MAX_CHUNK_SIZE - 1, file_size - 1)

    start = max(0, min(start, file_size - 1))
    end = max(start, min(end, file_size - 1))
    chunk_size = (end - start) + 1

    def iterfile():
        with open(path, "rb") as f:
            f.seek(start)
            bytes_left = chunk_size
            while bytes_left > 0:
                read_size = min(65536, bytes_left)  # 64KB generator buffer
                data = f.read(read_size)
                if not data:
                    break
                bytes_left -= len(data)
                yield data

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(chunk_size),
        "Content-Type": "video/mp4"
    }

    return StreamingResponse(iterfile(), status_code=206, headers=headers)



# Mount static files for UI (CSS, JS)
ui_path = Path(__file__).resolve().parent.parent.parent / "ui"
if ui_path.exists():
    app.mount("/static", StaticFiles(directory=str(ui_path)), name="static")

def set_project_state(
    project_dir: Path,
    video_path: Path,
    decisions_path: Path,
    job_context: Optional[JobContext] = None
):
    STATE["project_dir"] = Path(project_dir).resolve()
    STATE["video_path"] = Path(video_path).resolve()
    STATE["decisions_path"] = Path(decisions_path).resolve()
    STATE["job_context"] = job_context
    if decisions_path.exists():
        with open(decisions_path, "r", encoding="utf-8") as f:
            STATE["decisions"] = json.load(f)
