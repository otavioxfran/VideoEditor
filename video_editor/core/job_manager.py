import os
import re
import json
import shutil
import hashlib
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

from config.settings import SOURCE_VIDEOS_DIR, JOBS_DIR, ALLOWED_VIDEO_EXTENSIONS
from video_editor.core.security import assert_safe_write_path, assert_safe_job_id

logger = logging.getLogger(__name__)

def format_size(size_bytes: int) -> str:
    """Formats bytes into human readable string (KB, MB, GB)."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"

@dataclass
class JobContext:
    job_id: str
    job_dir: Path
    input_video: Path
    source_info_path: Path
    audio_dir: Path
    transcript_dir: Path
    analysis_dir: Path
    output_dir: Path
    review_dir: Path
    wav_path: Path
    transcript_json_path: Path
    transcript_srt_path: Path
    decisions_json_path: Path
    feedback_history_path: Path
    output_video_path: Path
    review_html_path: Path
    mode: str = "FAST_READONLY"


class JobManager:
    r"""
    Manages isolated processing workspaces (Jobs) in D:\Workspace\Projetos\VideoEditor\jobs.
    Treats D:\Videos as strictly READ-ONLY.
    """

    def __init__(self, source_dir: Optional[Path] = None, jobs_dir: Optional[Path] = None):
        self.source_dir = Path(source_dir or SOURCE_VIDEOS_DIR).resolve()
        self.jobs_dir = Path(jobs_dir or JOBS_DIR).resolve()

    def list_source_videos(self) -> List[Dict[str, Any]]:
        r"""
        Lists all valid raw video files from D:\Videos (READ-ONLY).
        """
        return self.scan_source_library()

    def scan_source_library(self) -> List[Dict[str, Any]]:
        r"""
        Scans D:\Videos (READ-ONLY), extracts durations via ffprobe (with caching),
        parses OBS timestamps/recording dates, and links any existing Job in jobs/.
        """
        if not self.source_dir.exists():
            logger.warning(f"Source videos directory does not exist: {self.source_dir}")
            return []

        # Load duration cache if present
        cache_file = self.jobs_dir / ".library_cache.json"
        duration_cache: Dict[str, float] = {}
        if cache_file.exists():
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    duration_cache = json.load(f)
            except Exception:
                duration_cache = {}

        # Pre-scan existing jobs in JOBS_DIR
        existing_jobs: Dict[str, List[Dict[str, Any]]] = {}
        if self.jobs_dir.exists():
            for j_dir in self.jobs_dir.iterdir():
                if j_dir.is_dir() and not j_dir.name.startswith("."):
                    info_file = j_dir / "source_info.json"
                    if info_file.exists():
                        try:
                            with open(info_file, "r", encoding="utf-8") as f:
                                s_info = json.load(f)
                            src_name = s_info.get("source_filename")
                            src_path = s_info.get("source_path")
                            job_data = {
                                "job_id": j_dir.name,
                                "job_dir": str(j_dir),
                                "created_at": s_info.get("created_at", ""),
                                "source_size_bytes": s_info.get("source_size_bytes", 0),
                                "sha256": s_info.get("sha256")
                            }
                            if src_name:
                                existing_jobs.setdefault(src_name, []).append(job_data)
                            if src_path and src_path != src_name:
                                existing_jobs.setdefault(src_path, []).append(job_data)
                        except Exception as e:
                            logger.debug(f"Could not read source_info.json in {j_dir}: {e}")

        month_names_pt = ["JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"]
        cache_updated = False
        videos: List[Dict[str, Any]] = []

        for item in self.source_dir.iterdir():
            if not item.is_file() or item.suffix.lower() not in ALLOWED_VIDEO_EXTENSIONS:
                continue

            try:
                stat = item.stat()
                cache_key = f"{item.name}_{stat.st_size}_{int(stat.st_mtime)}"

                # Fast duration probe with cache
                duration = duration_cache.get(cache_key)
                if duration is None:
                    duration = self._probe_duration_fast(item)
                    if duration is not None:
                        duration_cache[cache_key] = duration
                        cache_updated = True

                # Parse OBS filename timestamp e.g. "2026-09-26 23-13-07.mp4"
                obs_match = re.match(
                    r"^(\d{4})-(\d{2})-(\d{2})[ _](\d{2})[-:](\d{2})[-:](\d{2})",
                    item.stem
                )
                if obs_match:
                    year, month, day, hour, minute, second = map(int, obs_match.groups())
                    recorded_dt = datetime(year, month, day, hour, minute, second)
                else:
                    recorded_dt = datetime.fromtimestamp(stat.st_mtime)

                recorded_timestamp = recorded_dt.timestamp()
                day_label = f"{recorded_dt.day:02d} {month_names_pt[recorded_dt.month - 1]} {recorded_dt.year}"
                time_label = f"{recorded_dt.hour:02d}:{recorded_dt.minute:02d}"

                # Match existing job
                matched_jobs = existing_jobs.get(item.name) or existing_jobs.get(str(item)) or []
                status = "NÃO PROCESSADO"
                active_job_id = None
                display_title = None
                youtube_titles = []
                job_stats = None

                if matched_jobs:
                    # Pick most recent job
                    latest_job = sorted(matched_jobs, key=lambda j: j.get("created_at", ""), reverse=True)[0]
                    active_job_id = latest_job["job_id"]
                    j_path = Path(latest_job["job_dir"])

                    has_preview = (j_path / "output" / "output_roughcut_preview.mp4").exists() or any((j_path / "output").glob("*.mp4"))
                    feedback_file = j_path / "analysis" / "feedback_history.jsonl"
                    decisions_file = j_path / "analysis" / "decisions.json"
                    meta_file = j_path / "job_metadata.json"

                    has_feedback = False
                    if feedback_file.exists() and feedback_file.stat().st_size > 0:
                        has_feedback = True

                    has_overrides = False
                    if decisions_file.exists():
                        try:
                            with open(decisions_file, "r", encoding="utf-8") as df:
                                d_data = json.load(df)
                            if d_data.get("user_overrides"):
                                has_overrides = True
                            summary = d_data.get("summary", {})
                            job_stats = {
                                "original_duration": summary.get("original_duration_seconds"),
                                "suggested_duration": summary.get("suggested_duration_seconds"),
                                "total_removed_seconds": summary.get("total_removed_seconds"),
                                "flags_count": summary.get("flags_count", 0),
                                "auto_cuts_count": summary.get("auto_cuts_count", 0),
                                "minutes_saved": summary.get("minutes_saved", 0.0)
                            }
                        except Exception:
                            pass

                    if has_preview:
                        status = "RENDERIZADO"
                    elif decisions_file.exists():
                        if has_feedback or has_overrides:
                            status = "REVISADO"
                        else:
                            status = "VIRTUAL ROUGH CUT PRONTO"
                    elif active_job_id:
                        status = "ANALISANDO"
                    else:
                        status = "NÃO PROCESSADO"


                    # Load metadata (display_title, youtube_titles)
                    if meta_file.exists():
                        try:
                            with open(meta_file, "r", encoding="utf-8") as mf:
                                m_data = json.load(mf)
                            display_title = m_data.get("display_title")
                            youtube_titles = m_data.get("youtube_titles", [])
                        except Exception:
                            pass

                dur_fmt = self._format_duration(duration) if duration is not None else "--:--"

                videos.append({
                    "filename": item.name,
                    "path": str(item),
                    "size_bytes": stat.st_size,
                    "size_formatted": format_size(stat.st_size),
                    "modified_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    "recorded_at": recorded_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "recorded_date_str": recorded_dt.strftime("%Y-%m-%d"),
                    "recorded_day_label": day_label,
                    "recorded_time_str": time_label,
                    "recorded_timestamp": recorded_timestamp,
                    "duration_seconds": duration,
                    "duration_formatted": dur_fmt,
                    "status": status,
                    "job_id": active_job_id,
                    "display_title": display_title,
                    "youtube_titles": youtube_titles,
                    "job_stats": job_stats
                })

            except Exception as e:
                logger.warning(f"Error scanning source video '{item}': {e}")

        # Save cache if new items probed
        if cache_updated:
            try:
                self.jobs_dir.mkdir(parents=True, exist_ok=True)
                with open(cache_file, "w", encoding="utf-8") as f:
                    json.dump(duration_cache, f, indent=2)
            except Exception as e:
                logger.debug(f"Could not save library cache: {e}")

        # Default sort: Mais recente primeiro
        videos.sort(key=lambda v: v.get("recorded_timestamp", 0), reverse=True)
        return videos

    def _probe_duration_fast(self, video_path: Path) -> Optional[float]:
        """Fast duration probe using ffprobe."""
        import subprocess
        try:
            cmd = [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(video_path)
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=5)
            val = float(res.stdout.strip())
            return round(val, 2)
        except Exception:
            return None

    def _format_duration(self, seconds: Optional[float]) -> str:
        if seconds is None:
            return "--:--"
        s = int(seconds)
        h = s // 3600
        m = (s % 3600) // 60
        sec = s % 60
        if h > 0:
            return f"{h:02d}:{m:02d}:{sec:02d}"
        return f"{m:02d}:{sec:02d}"

    def create_job(
        self,
        source_video_path: str | Path,
        mode: str = "FAST_READONLY",
        compute_sha256: bool = False
    ) -> JobContext:
        """
        1. Validates that source video exists and is accessible.
        2. Creates an isolated job folder in jobs/<stem>_<timestamp>/.
        3. If mode == 'FAST_READONLY' (default):
           - Original video stays in D:\\Videos (strictly READ-ONLY).
           - Does NOT create input_original.mp4 (avoids copying multi-GB files).
           - Registers source_path, source_size, mtime, optional sha256 in source_info.json.
           - JobContext points to source as input.
        4. If mode == 'SAFE_COPY':
           - Copies the raw video to job_folder/input_original.<ext>.
           - Validates byte-for-byte size equality and optional sha256.
           - Registers copy_verified = True in source_info.json.
           - JobContext points to copied file as input.
        5. Returns structured JobContext.
        """
        src = Path(source_video_path).resolve()
        if not src.exists():
            raise FileNotFoundError(f"Vídeo de origem não encontrado: {src}")

        mode_normalized = mode.strip().upper() if isinstance(mode, str) else "FAST_READONLY"
        if mode_normalized not in ("FAST_READONLY", "SAFE_COPY"):
            raise ValueError(f"Modo inválido: '{mode}'. Modos suportados: 'FAST_READONLY', 'SAFE_COPY'")

        # Sanitize stem for folder name
        clean_stem = re.sub(r"[^\w\-_.]", "_", src.stem).strip("_")
        timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        job_id = f"{clean_stem}_{timestamp}"

        job_dir = self.jobs_dir / job_id
        assert_safe_write_path(job_dir, "criação de pasta de job")

        # Subdirectories inside the job workspace
        audio_dir = job_dir / "audio"
        transcript_dir = job_dir / "transcript"
        analysis_dir = job_dir / "analysis"
        output_dir = job_dir / "output"
        review_dir = job_dir / "review"

        for d in [job_dir, audio_dir, transcript_dir, analysis_dir, output_dir, review_dir]:
            d.mkdir(parents=True, exist_ok=True)

        stat = src.stat()
        src_size = stat.st_size
        sha256_hash = None

        if mode_normalized == "SAFE_COPY":
            copied_video = job_dir / f"input_original{src.suffix}"
            assert_safe_write_path(copied_video, "cópia do arquivo bruto")

            logger.info(f"[SAFE_COPY] Copiando bruto '{src.name}' ({format_size(src_size)}) para o job '{job_id}'...")
            try:
                # Copy file with metadata preservation
                shutil.copy2(src, copied_video)
            except Exception as e:
                if copied_video.exists():
                    copied_video.unlink(missing_ok=True)
                raise IOError(f"Falha ao copiar vídeo de origem para o workspace: {e}")

            # Validation
            if not copied_video.exists():
                raise IOError(f"Falha na validação: arquivo copiado '{copied_video}' não foi criado.")

            copied_size = copied_video.stat().st_size
            if copied_size != src_size:
                copied_video.unlink(missing_ok=True)
                raise ValueError(
                    f"Falha na integridade da cópia! Tamanho original: {src_size} bytes, "
                    f"tamanho copiado: {copied_size} bytes. Processamento abortado."
                )

            if compute_sha256:
                logger.info("Calculando hash SHA-256 do arquivo copiado...")
                sha = hashlib.sha256()
                with open(copied_video, "rb") as f:
                    while chunk := f.read(1024 * 1024 * 8):  # 8MB chunk
                        sha.update(chunk)
                sha256_hash = sha.hexdigest()

            input_video_path = copied_video
            copied_path_str = str(copied_video)
            copy_verified = True
            logger.info(f"Job '{job_id}' inicializado em modo SAFE_COPY. Cópia verificada e segura.")

        else:
            # FAST_READONLY: do not copy, read source directly
            logger.info(f"[FAST_READONLY] Vinculando bruto de '{src.name}' ({format_size(src_size)}) sem cópia prévia...")
            if compute_sha256:
                logger.info("Calculando hash SHA-256 do arquivo de origem (modo leitura)...")
                sha = hashlib.sha256()
                with open(src, "rb") as f:
                    while chunk := f.read(1024 * 1024 * 8):
                        sha.update(chunk)
                sha256_hash = sha.hexdigest()

            input_video_path = src
            copied_path_str = None
            copy_verified = False
            logger.info(f"Job '{job_id}' inicializado em modo FAST_READONLY. Início imediato garantido.")

        # Generate source_info.json
        source_info_path = job_dir / "source_info.json"
        source_info = {
            "source_path": str(src),
            "source_filename": src.name,
            "source_size": src_size,
            "source_size_bytes": src_size,
            "mtime": stat.st_mtime,
            "mtime_iso": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "sha256": sha256_hash,
            "mode": mode_normalized,
            "copied_path": copied_path_str,
            "copy_verified": copy_verified,
            "created_at": datetime.now().isoformat()
        }

        with open(source_info_path, "w", encoding="utf-8") as f:
            json.dump(source_info, f, ensure_ascii=False, indent=2)

        return JobContext(
            job_id=job_id,
            job_dir=job_dir,
            input_video=input_video_path,
            source_info_path=source_info_path,
            audio_dir=audio_dir,
            transcript_dir=transcript_dir,
            analysis_dir=analysis_dir,
            output_dir=output_dir,
            review_dir=review_dir,
            wav_path=audio_dir / "extracted_16k.wav",
            transcript_json_path=transcript_dir / "transcript.json",
            transcript_srt_path=transcript_dir / "transcript.srt",
            decisions_json_path=analysis_dir / "decisions.json",
            feedback_history_path=analysis_dir / "feedback_history.jsonl",
            output_video_path=output_dir / "output_roughcut_preview.mp4",
            review_html_path=review_dir / "review.html",
            mode=mode_normalized
        )

    def get_job_context(self, job_id: str) -> JobContext:
        """
        Loads an existing Job workspace by its job_id.
        Resolves input_video whether it was created under SAFE_COPY or FAST_READONLY.
        """
        safe_id = assert_safe_job_id(job_id, jobs_dir=self.jobs_dir)
        job_dir = (self.jobs_dir / safe_id).resolve()
        assert_safe_write_path(job_dir, "acesso ao workspace do job")
        if not job_dir.exists():
            raise FileNotFoundError(f"Job '{safe_id}' não encontrado em {self.jobs_dir}")

        source_info_path = job_dir / "source_info.json"
        mode = "FAST_READONLY"
        source_path = None
        if source_info_path.exists():
            try:
                with open(source_info_path, "r", encoding="utf-8") as f:
                    s_info = json.load(f)
                mode = s_info.get("mode", "FAST_READONLY")
                source_path = s_info.get("source_path")
            except Exception:
                pass

        # Resolve input_video
        input_video = None
        # 1. Look for copied input_original.*
        for f in job_dir.glob("input_original.*"):
            if f.is_file():
                input_video = f
                break

        # 2. If not found or if FAST_READONLY, resolve from source_path
        if input_video is None and source_path:
            p = Path(source_path).resolve()
            if p.exists():
                input_video = p

        # 3. Fallback: check source_dir
        if input_video is None and source_path:
            p = (self.source_dir / Path(source_path).name).resolve()
            if p.exists():
                input_video = p

        if input_video is None:
            raise FileNotFoundError(f"Vídeo de entrada não encontrado para o job '{job_id}'.")

        return JobContext(
            job_id=job_id,
            job_dir=job_dir,
            input_video=input_video,
            source_info_path=source_info_path,
            audio_dir=job_dir / "audio",
            transcript_dir=job_dir / "transcript",
            analysis_dir=job_dir / "analysis",
            output_dir=job_dir / "output",
            review_dir=job_dir / "review",
            wav_path=job_dir / "audio" / "extracted_16k.wav",
            transcript_json_path=job_dir / "transcript" / "transcript.json",
            transcript_srt_path=job_dir / "transcript" / "transcript.srt",
            decisions_json_path=job_dir / "analysis" / "decisions.json",
            feedback_history_path=job_dir / "analysis" / "feedback_history.jsonl",
            output_video_path=job_dir / "output" / "output_roughcut_preview.mp4",
            review_html_path=job_dir / "review" / "review.html",
            mode=mode
        )

