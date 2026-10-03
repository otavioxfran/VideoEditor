import json
import pytest
import shutil
from pathlib import Path
from config.settings import SOURCE_VIDEOS_DIR
from video_editor.core.security import (
    assert_safe_write_path,
    assert_safe_ffmpeg_output,
    is_protected_source_path,
    SourceDirectoryProtectionError,
    safe_open,
    safe_delete,
    safe_rename,
    safe_move
)
from video_editor.core.job_manager import JobManager, JobContext
from video_editor.core.audio_extractor import AudioExtractor
from video_editor.cut_engine.ffmpeg_renderer import FFmpegRenderer

def test_security_blocks_write_to_source():
    # Attempting to write a file in D:\Videos must raise SourceDirectoryProtectionError
    protected_file = SOURCE_VIDEOS_DIR / "temp_output.mp4"
    with pytest.raises(SourceDirectoryProtectionError):
        assert_safe_write_path(protected_file, "escrita")

    protected_subdir_file = SOURCE_VIDEOS_DIR / "subfolder" / "file.wav"
    with pytest.raises(SourceDirectoryProtectionError):
        assert_safe_write_path(protected_subdir_file, "exclusão")

def test_security_allows_safe_workspace_writes(tmp_path):
    safe_path = tmp_path / "output.mp4"
    assert assert_safe_write_path(safe_path) == safe_path.resolve()

def test_security_blocks_ffmpeg_overwrite_and_source():
    in_file = SOURCE_VIDEOS_DIR / "video.mp4"
    out_file = SOURCE_VIDEOS_DIR / "video.mp4"

    # Input and output identical
    with pytest.raises(ValueError):
        assert_safe_ffmpeg_output(in_file, out_file)

    # Output pointing into D:\Videos
    safe_in = Path("C:/Temp/safe_input.mp4")
    with pytest.raises(SourceDirectoryProtectionError):
        assert_safe_ffmpeg_output(safe_in, in_file)

def test_security_blocks_ffmpeg_modules_from_writing_to_source(tmp_path):
    # Proves AudioExtractor and FFmpegRenderer cannot write output to source
    dummy_input = tmp_path / "input.mp4"
    dummy_input.write_bytes(b"dummy")

    protected_target = SOURCE_VIDEOS_DIR / "forbidden_output.wav"
    extractor = AudioExtractor()
    with pytest.raises(SourceDirectoryProtectionError):
        extractor.extract_audio_wav(dummy_input, protected_target)

    protected_video_target = SOURCE_VIDEOS_DIR / "forbidden_cut.mp4"
    renderer = FFmpegRenderer()
    with pytest.raises(SourceDirectoryProtectionError):
        renderer.render_rough_cut(dummy_input, [{"start": 0, "end": 1}], protected_video_target, 1.0)

def test_security_blocks_opening_source_in_write_modes():
    # Proves safe_open prevents opening any file in source directory in write/append/modify modes
    protected_file = SOURCE_VIDEOS_DIR / "recording.mp4"

    for forbidden_mode in ["w", "wb", "a", "ab", "w+", "r+", "x"]:
        with pytest.raises(SourceDirectoryProtectionError):
            safe_open(protected_file, mode=forbidden_mode)

def test_security_blocks_delete_rename_move_on_source(tmp_path):
    protected_file = SOURCE_VIDEOS_DIR / "source_video.mp4"
    external_file = tmp_path / "dest.mp4"

    # Delete
    with pytest.raises(SourceDirectoryProtectionError):
        safe_delete(protected_file)

    # Rename
    with pytest.raises(SourceDirectoryProtectionError):
        safe_rename(protected_file, external_file)
    with pytest.raises(SourceDirectoryProtectionError):
        safe_rename(external_file, protected_file)

    # Move
    with pytest.raises(SourceDirectoryProtectionError):
        safe_move(protected_file, external_file)
    with pytest.raises(SourceDirectoryProtectionError):
        safe_move(external_file, protected_file)

def test_fast_readonly_job_workflow(tmp_path):
    """
    Validates FAST_READONLY (new default):
    - No input_original.mp4 is created in the job workspace (saves copy time on multi-GB files)
    - source_info.json is created with source_path, source_size, mtime, and mode='FAST_READONLY'
    - input_video points directly to the original file in read-only mode
    - All job subdirectories and output destinations remain inside the job workspace
    - Original file remains 100% untouched
    """
    mock_source_dir = tmp_path / "mock_source"
    mock_source_dir.mkdir()
    sample_video = mock_source_dir / "large_raw_video.mp4"
    content = b"SIMULATED_LARGE_VIDEO_STREAM_BYTES_987654321"
    sample_video.write_bytes(content)

    mock_jobs_dir = tmp_path / "mock_jobs"
    mock_jobs_dir.mkdir()

    jm = JobManager(source_dir=mock_source_dir, jobs_dir=mock_jobs_dir)

    # 1. Create Job in FAST_READONLY mode (default)
    job = jm.create_job(sample_video, mode="FAST_READONLY")

    assert isinstance(job, JobContext)
    assert job.mode == "FAST_READONLY"
    assert job.job_dir.exists()

    # Crucial: input_original.mp4 must NOT exist
    assert not (job.job_dir / "input_original.mp4").exists()

    # input_video points to source
    assert job.input_video == sample_video.resolve()

    # Subdirectories exist
    assert job.audio_dir.exists()
    assert job.transcript_dir.exists()
    assert job.analysis_dir.exists()
    assert job.output_dir.exists()
    assert job.review_dir.exists()

    # All output target files are strictly inside job_dir
    assert str(job.wav_path).startswith(str(job.job_dir))
    assert str(job.transcript_json_path).startswith(str(job.job_dir))
    assert str(job.transcript_srt_path).startswith(str(job.job_dir))
    assert str(job.decisions_json_path).startswith(str(job.job_dir))
    assert str(job.output_video_path).startswith(str(job.job_dir))

    # source_info.json validation
    assert job.source_info_path.exists()
    with open(job.source_info_path, "r", encoding="utf-8") as f:
        info = json.load(f)

    assert info["mode"] == "FAST_READONLY"
    assert info["source_path"] == str(sample_video.resolve())
    assert info["source_filename"] == "large_raw_video.mp4"
    assert info["source_size"] == len(content)
    assert info["source_size_bytes"] == len(content)
    assert info["copy_verified"] is False
    assert info["copied_path"] is None
    assert info["sha256"] is None
    assert "mtime" in info

    # Original is untouched
    assert sample_video.exists()
    assert sample_video.read_bytes() == content

def test_safe_copy_job_workflow(tmp_path):
    """
    Validates SAFE_COPY (legacy/explicit copy mode):
    - Full byte copy is created as input_original.mp4
    - source_info.json records mode='SAFE_COPY', copy_verified=True, and sha256
    - input_video points to the copied file inside the job workspace
    """
    mock_source_dir = tmp_path / "mock_source"
    mock_source_dir.mkdir()
    sample_video = mock_source_dir / "my_recording.mp4"
    content = b"TEST_VIDEO_BYTES_1234567890"
    sample_video.write_bytes(content)

    mock_jobs_dir = tmp_path / "mock_jobs"
    mock_jobs_dir.mkdir()

    jm = JobManager(source_dir=mock_source_dir, jobs_dir=mock_jobs_dir)

    job = jm.create_job(sample_video, mode="SAFE_COPY", compute_sha256=True)
    assert job.mode == "SAFE_COPY"
    assert job.input_video.name == "input_original.mp4"
    assert (job.job_dir / "input_original.mp4").exists()
    assert job.input_video.read_bytes() == content

    with open(job.source_info_path, "r", encoding="utf-8") as f:
        info = json.load(f)

    assert info["mode"] == "SAFE_COPY"
    assert info["copy_verified"] is True
    assert info["sha256"] is not None
    assert info["copied_path"] == str(job.input_video)

def test_get_job_context_resolves_both_modes(tmp_path):
    mock_source_dir = tmp_path / "mock_source"
    mock_source_dir.mkdir()
    vid1 = mock_source_dir / "vid1.mp4"
    vid1.write_bytes(b"VID1")
    vid2 = mock_source_dir / "vid2.mp4"
    vid2.write_bytes(b"VID2")

    mock_jobs_dir = tmp_path / "mock_jobs"
    mock_jobs_dir.mkdir()

    jm = JobManager(source_dir=mock_source_dir, jobs_dir=mock_jobs_dir)

    job_fast = jm.create_job(vid1, mode="FAST_READONLY")
    job_copy = jm.create_job(vid2, mode="SAFE_COPY")

    # Recover job_fast
    recovered_fast = jm.get_job_context(job_fast.job_id)
    assert recovered_fast.mode == "FAST_READONLY"
    assert recovered_fast.input_video == vid1.resolve()

    # Recover job_copy
    recovered_copy = jm.get_job_context(job_copy.job_id)
    assert recovered_copy.mode == "SAFE_COPY"
    assert recovered_copy.input_video == (job_copy.job_dir / "input_original.mp4").resolve()

def test_job_manager_aborts_on_corrupt_copy(tmp_path, monkeypatch):
    mock_source_dir = tmp_path / "mock_source"
    mock_source_dir.mkdir()
    sample_video = mock_source_dir / "my_recording.mp4"
    sample_video.write_bytes(b"FULL_ORIGINAL_DATA_12345")

    mock_jobs_dir = tmp_path / "mock_jobs"
    mock_jobs_dir.mkdir()

    jm = JobManager(source_dir=mock_source_dir, jobs_dir=mock_jobs_dir)

    # Simulate copy failure where copied file has fewer bytes
    def mock_copy2(src, dst):
        with open(dst, "wb") as f:
            f.write(b"CORRUPT")

    monkeypatch.setattr(shutil, "copy2", mock_copy2)

    with pytest.raises(ValueError, match="Falha na integridade da cópia"):
        jm.create_job(sample_video, mode="SAFE_COPY")

    # Original must remain untouched!
    assert sample_video.read_bytes() == b"FULL_ORIGINAL_DATA_12345"

