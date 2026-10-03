import os
from pathlib import Path
from video_editor.cut_engine.srt_generator import SRTGenerator
from video_editor.cut_engine.edl_exporter import EDLExporter

def test_srt_generator(tmp_path):
    gen = SRTGenerator()
    segments = [
        {"start_time": 1.0, "end_time": 4.5, "transcript": "Primeira frase de teste.", "status": "KEEP"},
        {"start_time": 4.6, "end_time": 6.0, "transcript": "Não, pera aí.", "status": "CUT_AUTO"},
        {"start_time": 6.5, "end_time": 10.0, "transcript": "Segunda frase mantida.", "status": "KEEP"}
    ]

    out_file = tmp_path / "test.srt"
    gen.export_srt(segments, out_file, cut_mode=True)

    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "Primeira frase de teste." in content
    assert "Segunda frase mantida." in content
    # The CUT_AUTO segment should NOT be in cut_mode SRT
    assert "Não, pera aí." not in content

def test_edl_exporter(tmp_path):
    edl = EDLExporter()
    flags = [
        {
            "start_time": 10.0,
            "end_time": 15.0,
            "category": "LEGAL_REVIEW",
            "risk_level": "HIGH",
            "reason": "Acusação direta sem fonte"
        }
    ]
    out_file = tmp_path / "test.edl"
    edl.export_edl(flags, out_file)

    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "LEGAL_REVIEW_HIGH" in content
    assert "Acusação direta sem fonte" in content
