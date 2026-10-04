"""
tests/test_mechanical_vnext.py
==============================
Automated tests for MechanicalCutFinderVNext (Minimal V1 Phase 2).

Invariants verified:
1. Explicit verbal restart produces CUT_AUTO when accompanied by attempt.
2. Strict abandoned prefix produces CUT_AUTO.
3. Near literal repetition produces CUT_AUTO for full sentences.
4. Elaboration (discourse connectives like 'porque', 'além disso') NEVER produces CUT_AUTO.
5. Examples ('por exemplo') NEVER produce CUT_AUTO.
6. Topical similarity with contrast ('mas', 'porém') NEVER produces CUT_AUTO.
7. Short rhetorical/intentional repetition produces SEMANTIC_REVIEW_REQUIRED (not CUT_AUTO).
8. Deterministic output: same input produces identical candidates and hashes.
9. No video-specific hardcodes: test verifies absence of forbidden entity strings.
10. Shadow output writing does NOT alter decisions.json or its SHA-256 hash.
"""

import copy
import hashlib
from pathlib import Path
import pytest

from video_editor.analyzer.mechanical_vnext import (
    MechanicalCutFinderVNext,
    find_explicit_reset_marker,
    is_semantic_protected
)
from video_editor.core.atomic_io import safe_atomic_write_json, atomic_read_json
from video_editor.core.job_manager import JobContext


def test_explicit_restart():
    finder = MechanicalCutFinderVNext()
    segments = [
        {"id": 0, "start_time": 0.0, "end_time": 3.0, "transcript": "Não, pera, deixa eu falar de novo."},
        {"id": 1, "start_time": 3.5, "end_time": 8.0, "transcript": "O ponto principal é a inflação."}
    ]
    candidates = finder.find_candidates(segments, job_id="test_job")
    assert len(candidates) == 1
    c = candidates[0]
    assert c["candidate_type"] == "EXPLICIT_RESTART"
    assert c["suggested_action"] == "CUT_AUTO"
    assert c["signals"]["reset_marker"] is not None


def test_abandoned_prefix():
    finder = MechanicalCutFinderVNext()
    segments = [
        {"id": 0, "start_time": 0.0, "end_time": 2.5, "transcript": "Eu acho que o problema é"},
        {"id": 1, "start_time": 3.0, "end_time": 7.0, "transcript": "Eu acho que o problema é que ninguém prestou atenção nisso."}
    ]
    candidates = finder.find_candidates(segments, job_id="test_job")
    assert len(candidates) == 1
    c = candidates[0]
    assert c["candidate_type"] == "PREFIX_RESTART"
    assert c["suggested_action"] == "CUT_AUTO"
    assert c["signals"]["prefix_match_count"] >= 5


def test_near_literal_repetition():
    finder = MechanicalCutFinderVNext()
    segments = [
        {"id": 0, "start_time": 0.0, "end_time": 4.0, "transcript": "Nós precisamos avaliar esse cenário com muito cuidado."},
        {"id": 1, "start_time": 4.5, "end_time": 8.5, "transcript": "Nós precisamos avaliar esse cenário com muito cuidado."}
    ]
    candidates = finder.find_candidates(segments, job_id="test_job")
    assert len(candidates) == 1
    c = candidates[0]
    assert c["candidate_type"] == "NEAR_LITERAL_REPETITION"
    assert c["suggested_action"] == "CUT_AUTO"
    assert c["signals"]["lexical_overlap"] >= 0.90


def test_elaboration_never_cut_auto():
    finder = MechanicalCutFinderVNext()
    segments = [
        {"id": 0, "start_time": 0.0, "end_time": 4.0, "transcript": "A taxa de juros subiu no último trimestre."},
        {"id": 1, "start_time": 4.3, "end_time": 9.0, "transcript": "Porque a inflação continuava pressionando os preços além do esperado."}
    ]
    candidates = finder.find_candidates(segments, job_id="test_job")
    # Even if flagged, suggested_action must NEVER be CUT_AUTO
    for c in candidates:
        assert c["suggested_action"] != "CUT_AUTO"


def test_example_never_cut_auto():
    finder = MechanicalCutFinderVNext()
    segments = [
        {"id": 0, "start_time": 0.0, "end_time": 4.0, "transcript": "Muitas empresas tiveram dificuldades operacionais sérias."},
        {"id": 1, "start_time": 4.5, "end_time": 9.0, "transcript": "Como por exemplo o setor de aviação durante a crise."}
    ]
    candidates = finder.find_candidates(segments, job_id="test_job")
    for c in candidates:
        assert c["suggested_action"] != "CUT_AUTO"
        assert c["suggested_action"] == "SEMANTIC_REVIEW_REQUIRED"


def test_topical_similarity_with_contrast_never_cut_auto():
    finder = MechanicalCutFinderVNext()
    segments = [
        {"id": 0, "start_time": 0.0, "end_time": 4.0, "transcript": "O plano inicial parecia completamente infalível."},
        {"id": 1, "start_time": 4.2, "end_time": 8.5, "transcript": "Mas na prática as condições de mercado mudaram de repente."}
    ]
    candidates = finder.find_candidates(segments, job_id="test_job")
    for c in candidates:
        assert c["suggested_action"] != "CUT_AUTO"
        assert c["suggested_action"] == "SEMANTIC_REVIEW_REQUIRED"


def test_intentional_short_repetition_conservative():
    finder = MechanicalCutFinderVNext()
    # Rhetorical short cadence: "Nunca mais. Nunca mais."
    segments = [
        {"id": 0, "start_time": 0.0, "end_time": 1.2, "transcript": "Nunca mais."},
        {"id": 1, "start_time": 1.5, "end_time": 3.0, "transcript": "Nunca mais cometeremos esse erro."}
    ]
    candidates = finder.find_candidates(segments, job_id="test_job")
    for c in candidates:
        # Must not be CUT_AUTO (rhetorical / false start conservative)
        assert c["suggested_action"] in ["POSSIBLE_CUT", "SEMANTIC_REVIEW_REQUIRED"]


def test_deterministic_output():
    finder = MechanicalCutFinderVNext()
    segments = [
        {"id": 0, "start_time": 0.0, "end_time": 3.0, "transcript": "Não, pera, deixa eu falar de novo."},
        {"id": 1, "start_time": 3.5, "end_time": 8.0, "transcript": "O ponto principal é a inflação."}
    ]
    res1 = finder.find_candidates(segments, job_id="test_job")
    res2 = finder.find_candidates(segments, job_id="test_job")
    assert res1 == res2


def test_no_video_specific_hardcodes():
    """Grep test verifying absolute absence of video-specific entities."""
    source_path = Path(__file__).resolve().parent.parent / "video_editor" / "analyzer" / "mechanical_vnext.py"
    content = source_path.read_text(encoding="utf-8").lower()
    
    forbidden = [
        "banco master",
        "vorcaro",
        "bets",
        "produtividade",
        "igreja",
        "alok",
        "mussolini"
    ]
    for word in forbidden:
        assert word not in content, f"Forbidden entity '{word}' found in mechanical_vnext.py"


def test_shadow_output_does_not_mutate_decisions(tmp_path):
    """Verifies that analyze_job generates mechanical_vnext_shadow.json without altering decisions.json."""
    job_dir = tmp_path / "test_job"
    job_dir.mkdir(parents=True)
    analysis_dir = job_dir / "analysis"
    analysis_dir.mkdir(parents=True)

    decisions = {
        "job_id": "test_job",
        "decision_revision": 1,
        "segments": [
            {"id": 0, "start_time": 0.0, "end_time": 2.5, "transcript": "Eu acho que o problema é"},
            {"id": 1, "start_time": 3.0, "end_time": 7.0, "transcript": "Eu acho que o problema é que ninguém prestou atenção nisso."}
        ]
    }
    dec_path = analysis_dir / "decisions.json"
    safe_atomic_write_json(dec_path, decisions)

    # Compute initial hash
    initial_bytes = dec_path.read_bytes()
    initial_hash = hashlib.sha256(initial_bytes).hexdigest()

    ctx = JobContext(
        job_id="test_job",
        job_dir=job_dir,
        input_video=job_dir / "input.mp4",
        source_info_path=job_dir / "source_info.json",
        audio_dir=job_dir / "audio",
        transcript_dir=job_dir / "transcript",
        analysis_dir=analysis_dir,
        output_dir=job_dir / "output",
        review_dir=job_dir / "review",
        wav_path=analysis_dir / "audio.wav",
        transcript_json_path=analysis_dir / "transcript.json",
        transcript_srt_path=analysis_dir / "transcript.srt",
        decisions_json_path=dec_path,
        feedback_history_path=analysis_dir / "feedback_history.jsonl",
        output_video_path=job_dir / "output" / "output_roughcut_preview.mp4",
        review_html_path=job_dir / "review.html",
        mode="FAST_READONLY"
    )

    finder = MechanicalCutFinderVNext()
    shadow_result = finder.analyze_job(ctx)

    # 1. Shadow file exists
    shadow_file = analysis_dir / "mechanical_vnext_shadow.json"
    assert shadow_file.exists()
    assert shadow_result["summary"]["total_candidates"] == 1

    # 2. decisions.json remained completely untouched
    final_bytes = dec_path.read_bytes()
    final_hash = hashlib.sha256(final_bytes).hexdigest()
    assert initial_hash == final_hash
    assert initial_bytes == final_bytes
