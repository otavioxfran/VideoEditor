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
from video_editor.core.security import assert_safe_write_path
from video_editor.core.job_manager import JobManager, JobContext
from config.settings import DEFAULT_WHISPER_MODEL, WHISPER_DEVICE, WHISPER_COMPUTE_TYPE, JOBS_DIR
from video_editor.core.title_generator import TitleGenerator

logger = logging.getLogger(__name__)

app = FastAPI(title="VideoEditor Local API", version="0.2.0")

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
    segment_id: Optional[int] = None
    flag_id: Optional[str] = None
    silence_id: Optional[int] = None
    action: str  # "KEEP", "CUT", "COMPRESS", "CREATIVE_PAUSE", "WRONG_DETECTION"
    reason: Optional[str] = None


class RenderRequest(BaseModel):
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
    if job_id:
        j_dir = Path(JOBS_DIR).resolve() / job_id
        d_path = j_dir / "analysis" / "decisions.json"
        if not d_path.exists():
            raise HTTPException(status_code=404, detail=f"decisions.json não encontrado para o job '{job_id}'.")
        with open(d_path, "r", encoding="utf-8") as f:
            dec = json.load(f)
        meta_path = j_dir / "job_metadata.json"
        meta = {}
        if meta_path.exists():
            try:
                with open(meta_path, "r", encoding="utf-8") as mf:
                    meta = json.load(mf)
            except Exception:
                pass
        dec["job_metadata"] = meta
        dec["job_id"] = job_id

        markers_path = j_dir / "analysis" / "markers.json"
        markers = []
        if markers_path.exists():
            try:
                with open(markers_path, "r", encoding="utf-8") as mkf:
                    markers = json.load(mkf)
            except Exception:
                pass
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

        # Synchronize global state for video streaming and overrides
        jm = JobManager()
        try:
            job_ctx = jm.get_job_context(job_id)
            set_project_state(
                project_dir=job_ctx.job_dir,
                video_path=job_ctx.input_video,
                decisions_path=job_ctx.decisions_json_path,
                job_context=job_ctx
            )
        except Exception as e:
            logger.debug(f"Could not load job context for {job_id}: {e}")

        return dec

    if not STATE["decisions"]:
        decisions_path = STATE["decisions_path"]
        if decisions_path and Path(decisions_path).exists():
            with open(decisions_path, "r", encoding="utf-8") as f:
                STATE["decisions"] = json.load(f)
        else:
            raise HTTPException(status_code=404, detail="Nenhum projeto carregado.")

    # Attach job_metadata if available in job_context or project_dir
    p_dir = STATE.get("project_dir")
    if p_dir:
        meta_path = Path(p_dir) / "job_metadata.json"
        if meta_path.exists() and "job_metadata" not in STATE["decisions"]:
            try:
                with open(meta_path, "r", encoding="utf-8") as mf:
                    STATE["decisions"]["job_metadata"] = json.load(mf)
            except Exception:
                pass

    return STATE["decisions"]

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
    from video_editor.trim.feedback_store import FeedbackStore
    store = FeedbackStore()
    record = store.record_decision(
        unit_id=req.unit_id,
        video_id=req.job_id,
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
async def override_decision(req: OverrideRequest):
    dec = STATE.get("decisions")
    if not dec:
        raise HTTPException(status_code=404, detail="Nenhum projeto carregado.")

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

                dec["user_overrides"][str(req.segment_id)] = req.action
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

                        dec["user_overrides"][str(seg_id)] = req.action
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

                dec["user_overrides"][f"silence_{req.silence_id}"] = req.action
                modified = True
                break

    if modified:
        # Recalculate summary metrics
        total_orig = dec["metadata"]["duration"]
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

        # Persist updated decisions.json
        if STATE["decisions_path"]:
            with open(STATE["decisions_path"], "w", encoding="utf-8") as f:
                json.dump(dec, f, ensure_ascii=False, indent=2)

        # Log decision into analysis/feedback_history.jsonl
        feedback_file = None
        job_id = "default_job"
        video_id = Path(dec["metadata"]["source_file"]).name

        if STATE.get("job_context"):
            feedback_file = STATE["job_context"].feedback_history_path
            job_id = STATE["job_context"].job_id
        else:
            p_dir = STATE.get("project_dir", Path("."))
            if (p_dir / "analysis").exists():
                feedback_file = p_dir / "analysis" / "feedback_history.jsonl"
            else:
                feedback_file = p_dir / "feedback_history.jsonl"

        if feedback_file and (target_seg or target_silence):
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
                "job_id": job_id,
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

    return {"status": "success", "summary": dec["summary"]}

def compute_keep_intervals(dec: Dict[str, Any], total_duration: float) -> List[Dict[str, float]]:
    """Calculates non-destructive KEEP intervals by inverting the union of approved CUTs and compressed silences."""
    silences = dec.get("silences", [])
    cuts = []

    # 1. Segments marked as CUT_AUTO or overridden to CUT
    for s in dec.get("segments", []):
        if s.get("status") == "CUT_AUTO":
            cuts.append((s["start_time"], s["end_time"]))

    # 2. Approved COMPRESS silences
    for sil in silences:
        if sil.get("status") == "COMPRESS":
            cs = sil.get("cut_start_time")
            ce = sil.get("cut_end_time")
            if cs is not None and ce is not None and ce > cs:
                cuts.append((cs, ce))

    if not cuts:
        return [{"start": 0.0, "end": total_duration}]

    cuts = sorted(cuts, key=lambda x: x[0])
    merged_cuts = []
    cur_s, cur_e = cuts[0]
    for s, e in cuts[1:]:
        if s <= cur_e + 0.05:
            cur_e = max(cur_e, e)
        else:
            merged_cuts.append((cur_s, cur_e))
            cur_s, cur_e = s, e
    merged_cuts.append((cur_s, cur_e))

    keep_intervals = []
    last_end = 0.0
    for cs, ce in merged_cuts:
        if cs - last_end > 0.05:
            keep_intervals.append({"start": round(last_end, 3), "end": round(cs, 3)})
        last_end = ce
    if total_duration - last_end > 0.05:
        keep_intervals.append({"start": round(last_end, 3), "end": round(total_duration, 3)})

    return keep_intervals

def render_rough_cut_version(job_ctx: JobContext, dec: Dict[str, Any]) -> Dict[str, Any]:
    """Renders a non-destructive versioned rough cut (v1, v2, etc.) and updates preview pointer."""
    total_duration = dec.get("metadata", {}).get("duration", 0.0)
    keep_intervals = compute_keep_intervals(dec, total_duration)

    existing_versions = dec.get("versions", [])
    if existing_versions:
        next_v = max([v.get("version", 1) for v in existing_versions], default=0) + 1
    else:
        on_disk = []
        for f in job_ctx.output_dir.glob("output_roughcut_v*.mp4"):
            m = re.search(r"output_roughcut_v(\d+)\.mp4", f.name)
            if m:
                on_disk.append(int(m.group(1)))
        next_v = max(on_disk, default=0) + 1

    out_filename = f"output_roughcut_v{next_v}.mp4"
    out_path = job_ctx.output_dir / out_filename
    preview_path = job_ctx.output_dir / "output_roughcut_preview.mp4"
    srt_path = job_ctx.output_dir / f"transcript_roughcut_v{next_v}.srt"
    preview_srt_path = job_ctx.transcript_srt_path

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

    version_entry = {
        "version": next_v,
        "filename": out_filename,
        "relative_path": f"output/{out_filename}",
        "created_at": datetime.now().isoformat(),
        "total_removed_seconds": dec.get("summary", {}).get("total_removed_seconds", 0.0),
        "suggested_duration_seconds": dec.get("summary", {}).get("suggested_duration_seconds", total_duration)
    }
    dec.setdefault("versions", []).append(version_entry)
    dec["active_version"] = next_v

    if job_ctx.decisions_json_path.exists():
        with open(job_ctx.decisions_json_path, "w", encoding="utf-8") as f:
            json.dump(dec, f, ensure_ascii=False, indent=2)

    return {
        "status": "success",
        "version": next_v,
        "output_video": str(rendered_path),
        "output_srt": str(srt_path),
        "active_version": next_v,
        "versions": dec["versions"]
    }

@app.post("/api/render")
async def render_roughcut(req: RenderRequest):
    dec = STATE.get("decisions")
    video_path = STATE.get("video_path")
    if not dec or not video_path:
        raise HTTPException(status_code=400, detail="Projeto ou vídeo original não disponível para renderização.")

    job_ctx = STATE.get("job_context")
    if not job_ctx:
        raise HTTPException(status_code=400, detail="JobContext não encontrado para renderização.")

    try:
        STATE["rendering"] = True
        logger.info("Executing rough cut render...")
        res = render_rough_cut_version(job_ctx, dec)
        STATE["rendering"] = False
        STATE["render_result"] = res
        return res
    except Exception as e:
        STATE["rendering"] = False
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
        try:
            jm = JobManager()
            job_ctx = jm.get_job_context(job_id)
        except Exception as e:
            logger.debug(f"Could not resolve job context for stream: {e}")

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
