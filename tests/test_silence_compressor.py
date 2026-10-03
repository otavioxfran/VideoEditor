import pytest
from video_editor.analyzer.silence_compressor import SilenceCompressor
from video_editor.analyzer.pipeline import AnalysisPipeline

def test_silence_under_one_second_is_ignored():
    compressor = SilenceCompressor()
    segments = [
        {"id": 1, "start_time": 0.5, "end_time": 2.0, "transcript": "Primeira frase."},
        {"id": 2, "start_time": 2.7, "end_time": 4.5, "transcript": "Segunda frase."}
    ]
    # Gap is 2.7 - 2.0 = 0.7s (< 1.0s)
    silences = compressor.analyze_silences(segments, total_duration=5.0)
    # The gap of 0.7s should not appear as candidate cut
    inter_gaps = [s for s in silences if s["start_time"] == 2.0]
    assert len(inter_gaps) == 0

def test_silence_between_one_and_two_point_five_is_possible_cut():
    compressor = SilenceCompressor()
    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 2.0, "transcript": "Primeira frase."},
        {"id": 2, "start_time": 3.8, "end_time": 5.5, "transcript": "Segunda frase."}
    ]
    # Gap is 3.8 - 2.0 = 1.8s
    silences = compressor.analyze_silences(segments, total_duration=6.0)
    gap = [s for s in silences if s["start_time"] == 2.0][0]
    assert gap["category"] == "POSSIBLE_SILENCE_CUT"
    assert gap["suggested_action"] == "KEEP"
    assert gap["status"] == "KEEP"
    assert gap["original_duration"] == 1.8
    assert gap["suggested_duration"] == 1.8

def test_silence_over_two_point_five_is_compression_candidate_with_auto_compress():
    compressor = SilenceCompressor(auto_compress_candidates=True)
    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 2.0, "transcript": "Primeira frase explicativa."},
        {"id": 2, "start_time": 6.2, "end_time": 8.5, "transcript": "Segunda frase que continua o tema."}
    ]
    # Gap is 6.2 - 2.0 = 4.2s
    silences = compressor.analyze_silences(segments, total_duration=10.0)
    gap = [s for s in silences if s["start_time"] == 2.0][0]
    assert gap["category"] == "SILENCE_COMPRESSION_CANDIDATE"
    assert gap["suggested_action"] == "COMPRESS"
    # In AUTO_ROUGH_CUT mode, status is COMPRESS for auto-rendering
    assert gap["status"] == "COMPRESS"
    assert gap["original_duration"] == 4.2
    assert gap["suggested_duration"] == 0.65
    assert gap["cut_start_time"] is not None
    assert gap["cut_end_time"] is not None
    assert gap["cut_end_time"] > gap["cut_start_time"]
    assert gap["time_saved_if_compressed"] > 0.0

    # In manual mode (auto_compress_candidates=False), status remains KEEP
    manual_comp = SilenceCompressor(auto_compress_candidates=False)
    manual_sil = manual_comp.analyze_silences(segments, total_duration=10.0)
    manual_gap = [s for s in manual_sil if s["start_time"] == 2.0][0]
    assert manual_gap["status"] == "KEEP"

def test_rhythm_protection_for_rhetorical_question_and_punchline():
    compressor = SilenceCompressor()
    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 2.0, "transcript": "Você entendeu o que aconteceu?"},
        {"id": 2, "start_time": 5.5, "end_time": 8.0, "transcript": "Pois é, exatamente isso."}
    ]
    # Gap is 3.5s after a rhetorical question ending in ?
    silences = compressor.analyze_silences(segments, total_duration=10.0)
    gap = [s for s in silences if s["start_time"] == 2.0][0]
    assert gap["category"] == "CREATIVE_PAUSE"
    assert gap["suggested_action"] == "KEEP"
    assert gap["status"] == "KEEP"
    assert gap["protected_by_creative"] is True

def test_retake_silence_detection():
    compressor = SilenceCompressor(auto_compress_candidates=True)
    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 2.0, "transcript": "Eu acho que nós temos que", "status": "CUT_AUTO"},
        {"id": 2, "start_time": 5.0, "end_time": 8.0, "transcript": "Não, pera, eu acho que nós devemos começar de novo."}
    ]
    # Gap between cut attempt and restart
    silences = compressor.analyze_silences(segments, total_duration=10.0)
    gap = [s for s in silences if s["start_time"] == 2.0][0]
    assert gap["category"] == "RETAKE_SILENCE"
    assert gap["suggested_action"] == "COMPRESS"
    assert gap["status"] == "COMPRESS"  # auto-compressed in AUTO_ROUGH_CUT

    # In manual mode, status is KEEP
    manual_comp = SilenceCompressor(auto_compress_candidates=False)
    manual_sil = manual_comp.analyze_silences(segments, total_duration=10.0)
    manual_gap = [s for s in manual_sil if s["start_time"] == 2.0][0]
    assert manual_gap["status"] == "KEEP"

def test_pipeline_integrates_silence_compressor():
    pipeline = AnalysisPipeline()
    raw_segments = [
        {"id": 1, "start_time": 0.0, "end_time": 2.0, "transcript": "Introdução rápida.", "words": []},
        {"id": 2, "start_time": 5.5, "end_time": 8.0, "transcript": "Continuação da fala.", "words": []}
    ]
    media_info = {"duration": 10.0, "source_file": "test.mp4"}
    doc = pipeline.run(raw_segments, media_info)
    assert len(doc.silences) > 0
    assert doc.summary.silence_gaps_count == len(doc.silences)
    assert doc.summary.silence_candidates_count >= 1
