import pytest
from video_editor.analyzer.risk_analyzer import RiskAnalyzer
from video_editor.analyzer.base import SegmentCategory, RiskLevel
from video_editor.analyzer.pipeline import AnalysisPipeline

@pytest.fixture
def risk_analyzer():
    return RiskAnalyzer()

def test_privacy_detection(risk_analyzer):
    seg = {
        "id": 1,
        "start_time": 10.0,
        "end_time": 13.0,
        "transcript": "Meu número é 11 98765-4321, pode ligar a qualquer hora.",
        "words": []
    }
    flags = risk_analyzer.analyze_segment_risks(seg)
    privacy_flags = [f for f in flags if f.category == SegmentCategory.PRIVACY_REVIEW]
    assert len(privacy_flags) == 1
    assert privacy_flags[0].risk_level == RiskLevel.HIGH
    assert "telefone" in privacy_flags[0].reason.lower()

def test_legal_defamation_direct_vs_sourced(risk_analyzer):
    # Direct accusation -> HIGH RISK
    direct_seg = {
        "id": 2,
        "start_time": 40.0,
        "end_time": 44.0,
        "transcript": "Aquele empresário Fulano roubou todo o fundo de investimento dos clientes.",
        "words": []
    }
    flags_direct = risk_analyzer.analyze_segment_risks(direct_seg)
    legal_direct = [f for f in flags_direct if f.category == SegmentCategory.LEGAL_REVIEW]
    assert len(legal_direct) == 1
    assert legal_direct[0].risk_level == RiskLevel.HIGH
    assert legal_direct[0].optional_safer_wording is not None

    # Sourced accusation -> LOWER RISK
    sourced_seg = {
        "id": 3,
        "start_time": 50.0,
        "end_time": 55.0,
        "transcript": "Segundo reportagem do G1, o empresário Fulano é investigado por suspeita de desvio de dinheiro.",
        "words": []
    }
    flags_sourced = risk_analyzer.analyze_segment_risks(sourced_seg)
    legal_sourced = [f for f in flags_sourced if f.category == SegmentCategory.LEGAL_REVIEW]
    assert len(legal_sourced) == 1
    assert legal_sourced[0].risk_level == RiskLevel.LOW

def test_monetization_early_window(risk_analyzer):
    # Profanity within first 30 seconds -> HIGH RISK for monetization
    early_seg = {
        "id": 4,
        "start_time": 5.0,
        "end_time": 8.0,
        "transcript": "Fala pessoal, essa porra de economia não para de subir!",
        "words": []
    }
    flags_early = risk_analyzer.analyze_segment_risks(early_seg)
    monetization_flags = [f for f in flags_early if f.category == SegmentCategory.MONETIZATION_REVIEW]
    assert len(monetization_flags) == 1
    assert monetization_flags[0].risk_level == RiskLevel.HIGH
    assert "primeiros 30 segundos" in monetization_flags[0].reason

def test_fundamental_principle_protects_risky_segment_from_auto_cut():
    """Verify that a segment with verbal reset + accusation is NOT auto-cut!"""
    pipeline = AnalysisPipeline()
    segments = [
        {
            "id": 1,
            "start_time": 5.0,
            "end_time": 10.0,
            "transcript": "Não, pera, o prefeito roubou o dinheiro da saúde pública e aplicou em golpe.",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]
    media_info = {"duration": 15.0, "source_file": "test.mp4"}
    result = pipeline.run(segments, media_info)

    seg = result.segments[0]
    # The segment had a verbal reset ("não, pera"), BUT contains a legal accusation!
    # By our fundamental principle, it must NOT be automatically deleted!
    assert seg.status != "CUT_AUTO"
    assert seg.status == "FLAGGED"
    assert len(seg.flags) > 0
