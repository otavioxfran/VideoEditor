import pytest
from pathlib import Path
from video_editor.brain.schema import (
    VideoContextDoc, ProvenanceMeta, TemporalEvidence, ThesisAssertion, ChapterMarker
)
from video_editor.brain.cache import (
    compute_sha256, is_context_cache_valid, save_video_context, load_cached_video_context
)
from video_editor.brain.context_extractor import VideoBrainExtractor, PROMPT_VERSION

def test_provenance_and_evidence_schema():
    prov = ProvenanceMeta(
        provider="gemini",
        model="gemini-2.5-flash",
        prompt_version="brain_v1.0.0",
        schema_version="1.0.0",
        input_hash="hash_input_123",
        transcript_hash="hash_transcript_456",
        persona_hash="hash_persona_789",
        generated_at="2026-10-01T10:00:00Z"
    )

    evidence = TemporalEvidence(
        start_time=12.5,
        end_time=25.0,
        evidence_segment_ids=[2, 3],
        quote="O problema real do Brasil é a produtividade estagnada.",
        confidence=0.95
    )

    doc = VideoContextDoc(
        provenance=prov,
        actual_topic="Produtividade Brasileira",
        central_question="Por que o Brasil não cresce há 40 anos?",
        main_thesis=ThesisAssertion(
            text="A produtividade brasileira está estagnada desde 1980.",
            evidence=evidence
        ),
        counter_thesis="A culpa é apenas do imposto alto.",
        summary_concise="Vídeo analisa a estagnação da produtividade nacional.",
        summary_detailed="Desenvolvimento histórico dos últimos 40 anos e comparação internacional.",
        tone="Investigativo e irônico",
        chapters=[
            ChapterMarker(
                index=1,
                title="Introdução",
                start_time=0.0,
                end_time=30.0,
                role="INTRO",
                evidence_segment_ids=[1, 2]
            )
        ]
    )

    assert doc.main_thesis.evidence.start_time == 12.5
    assert doc.main_thesis.evidence.evidence_segment_ids == [2, 3]
    assert doc.chapters[0].role == "INTRO"

def test_cache_validation_and_invalidation(tmp_path):
    cache_file = tmp_path / "video_context.json"
    t_hash = compute_sha256("Transcrição original")
    p_hash = compute_sha256("Persona original")

    prov = ProvenanceMeta(
        provider="gemini",
        model="gemini-2.5-flash",
        prompt_version=PROMPT_VERSION,
        schema_version="1.0.0",
        input_hash="ihash",
        transcript_hash=t_hash,
        persona_hash=p_hash,
        generated_at="2026-10-01T10:00:00Z"
    )

    evidence = TemporalEvidence(
        start_time=0.0, end_time=10.0, evidence_segment_ids=[1], quote="quote", confidence=1.0
    )
    doc = VideoContextDoc(
        provenance=prov,
        actual_topic="Topic",
        central_question="Question",
        main_thesis=ThesisAssertion(text="Thesis", evidence=evidence),
        summary_concise="Summary",
        summary_detailed="Detailed",
        tone="Tone"
    )

    save_video_context(doc, cache_file)
    assert cache_file.exists()

    # 1. Identical inputs -> Cache valid
    assert is_context_cache_valid(
        cache_path=cache_file,
        current_transcript_hash=t_hash,
        current_persona_hash=p_hash,
        expected_prompt_version=PROMPT_VERSION,
        expected_model="gemini-2.5-flash"
    ) is True

    # 2. Changed transcript -> Stale
    new_t_hash = compute_sha256("Transcrição modificada")
    assert is_context_cache_valid(
        cache_path=cache_file,
        current_transcript_hash=new_t_hash,
        current_persona_hash=p_hash,
        expected_prompt_version=PROMPT_VERSION,
        expected_model="gemini-2.5-flash"
    ) is False

    # 3. Changed model -> Stale
    assert is_context_cache_valid(
        cache_path=cache_file,
        current_transcript_hash=t_hash,
        current_persona_hash=p_hash,
        expected_prompt_version=PROMPT_VERSION,
        expected_model="gpt-4o"
    ) is False

from video_editor.core.llm.provider import LLMProvider, LLMResponse

class MockBrainProvider(LLMProvider):
    def __init__(self):
        super().__init__(model_name="mock-brain")

    def generate_text(self, prompt: str, system_prompt=None, temperature=0.2) -> LLMResponse:
        return LLMResponse(raw_text="mock", provider="mock", model="mock")

    def generate_structured(self, prompt: str, schema, system_prompt=None, temperature=0.1):
        if schema == VideoContextDoc:
            prov = ProvenanceMeta(
                provider="mock", model="mock-brain", prompt_version="brain_v1.0.0", schema_version="1.0.0",
                input_hash="ihash", transcript_hash="thash", persona_hash="phash", generated_at="now"
            )
            ev = TemporalEvidence(start_time=0.0, end_time=5.0, quote="Daniel Vorcaro", confidence=0.9)
            return VideoContextDoc(
                provenance=prov,
                context_quality="LLM_VERIFIED",
                actual_topic="Banco Master e Daniel Vorcaro",
                central_question="Como o Banco Master cresceu tão rápido?",
                main_thesis=ThesisAssertion(
                    text="O banco cresceu emitindo dívida agressiva garantida pelo FGC.",
                    evidence=ev
                ),
                summary_concise="Análise do caso Banco Master.",
                summary_detailed="Risco de liquidez e papel do FGC no ecossistema bancário.",
                tone="Irônico e analítico",
                chapters=[
                    ChapterMarker(index=1, title="Abertura", start_time=0.0, end_time=5.0, role="INTRO", evidence_segment_ids=[1])
                ]
            )
        return schema()

def test_extractor_extract_and_cache(tmp_path):
    job_dir = tmp_path / "job_test"
    mock_p = MockBrainProvider()
    extractor = VideoBrainExtractor(provider=mock_p)
    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 4.0, "transcript": "Primeira frase do vídeo."},
        {"id": 2, "start_time": 4.5, "end_time": 9.0, "transcript": "Segunda frase desenvolvendo a tese."}
    ]

    doc = extractor.extract_context(
        segments=segments,
        source_filename="video_teste.mp4",
        job_dir=job_dir
    )

    assert doc.actual_topic == "Banco Master e Daniel Vorcaro"
    assert doc.context_quality == "LLM_VERIFIED"
    assert doc.main_thesis.evidence.start_time >= 0.0
    cache_path = job_dir / "analysis" / "video_context.json"
    assert cache_path.exists()

    # Re-extract should load from cache
    doc_cached = extractor.extract_context(
        segments=segments,
        source_filename="video_teste.mp4",
        job_dir=job_dir
    )
    assert doc_cached.provenance.transcript_hash == doc.provenance.transcript_hash

def test_regression_source_filename_prohibited(tmp_path):
    """
    Regression test:
    source_filename: 2026-09-26 21-22-22.mp4
    transcript: fala sobre Daniel Vorcaro, Banco Master, FGC e captação de CDBs.
    Expected: actual_topic related to transcript content, NEVER '2026-09-26 21-22-22'.
    """
    job_dir = tmp_path / "job_vorcaro"
    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 5.0, "transcript": "Daniel Vorcaro, onde vive o que faz, o que come, por que esse cara começou a aparecer em tanto lugar?"},
        {"id": 2, "start_time": 5.0, "end_time": 10.0, "transcript": "O Banco Master começou a crescer muito rápido oferecendo CDB pagando 130% do CDI garantido pelo FGC."},
        {"id": 3, "start_time": 10.0, "end_time": 15.0, "transcript": "A pergunta que ninguém quer calar: isso é sustentável ou a conta do FGC vai estourar?"}
    ]

    mock_p = MockBrainProvider()
    extractor = VideoBrainExtractor(provider=mock_p)
    doc = extractor.extract_context(
        segments=segments,
        source_filename="2026-09-26 21-22-22.mp4",
        job_dir=job_dir
    )

    # STRICT ASSERTIONS:
    # 1. Prohibited: actual_topic == "2026-09-26 21-22-22"
    assert doc.actual_topic != "2026-09-26 21-22-22"
    assert doc.actual_topic != "2026 09 26 21 22 22"
    assert "2026-09-26" not in doc.actual_topic
    assert "21-22-22" not in doc.actual_topic

    # 2. Central question cannot be "O que está por trás de 2026-09-26 21-22-22?"
    assert "2026-09-26" not in doc.central_question
    assert "21-22-22" not in doc.central_question

    # 3. Context quality must be LLM_VERIFIED
    assert doc.context_quality == "LLM_VERIFIED"
    assert doc.error_reason is None

def test_deterministic_fallback_marks_quality_and_forbids_filename(tmp_path):
    """
    Verifies that when offline, fallback marks quality FALLBACK, records error_reason,
    and never uses the filename as the topic or central question.
    """
    prov = ProvenanceMeta(
        provider="local", model="mock", prompt_version="v1", schema_version="1",
        input_hash="ihash", transcript_hash="thash", persona_hash="phash", generated_at="now"
    )
    extractor = VideoBrainExtractor()
    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 5.0, "transcript": "Fala teste sobre economia."}
    ]
    doc = extractor._generate_deterministic_fallback(
        segments=segments,
        source_filename="2026-09-26 21-22-22.mp4",
        provenance=prov,
        total_duration=5.0,
        error_reason="LLM_OFFLINE"
    )
    assert doc.context_quality == "FALLBACK"
    assert doc.error_reason == "LLM_OFFLINE"
    assert "2026-09-26" not in doc.actual_topic
    assert "2026-09-26" not in doc.central_question
    assert doc.actual_topic != "2026 09 26 21 22 22"


