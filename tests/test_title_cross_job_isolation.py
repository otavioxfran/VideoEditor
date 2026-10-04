import pytest
from pathlib import Path

from video_editor.title.engine import TitleEngineV2
from video_editor.title.generator import TitleGeneratorV2
from video_editor.title.evaluator import TitleEvaluator
from video_editor.title.creative_generator import CreativeGenerator
from video_editor.title.schema import TitleCandidate, FactualSafetyStatus
from video_editor.brain.schema import VideoContextDoc, ThesisAssertion, TemporalEvidence


def test_prompt_sanitization_uses_abstract_placeholders():
    gen = CreativeGenerator()
    doc = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        actual_topic="Economia de Teste",
        central_question="Como funciona?",
        main_thesis=ThesisAssertion(text="O vídeo argumenta que o modelo funciona.")
    )

    # In creative_generator, prompt construction must NOT have hardcoded Banco Master, 140%, 0,6%
    display, cands = gen.generate_raw_titles(video_context=doc, target_count=5)
    # Check that in default prompt, abstract placeholders are used
    import inspect
    src = inspect.getsource(gen.generate_raw_titles)
    assert "<PERCENT>" in src
    assert "<ENTITY>" in src
    assert "<SISTEMA>" in src


def test_cross_job_isolation_consecutive_runs():
    gen = CreativeGenerator()

    # Job A: Banco Master
    doc_a = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        actual_topic="Banco Master, Daniel Vorcaro e o FGC",
        central_question="Que porra aconteceu com o Banco Master?",
        main_thesis=ThesisAssertion(
            text="O vídeo argumenta que o Banco Master operava CDBs de alto risco.",
            evidence=TemporalEvidence(start_time=0.0, end_time=10.0, quote="Banco Master operava CDBs")
        )
    )
    _, cands_a = gen.generate_raw_titles(video_context=doc_a, target_count=30)
    assert any("banco master" in c.title.lower() or "vorcaro" in c.title.lower() for c in cands_a)

    # Job B: Produtividade (completely unrelated topic)
    doc_b = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        actual_topic="Produtividade no Brasil e estagnação de 40 anos",
        central_question="Por que o Brasil parou de crescer em 1980?",
        main_thesis=ThesisAssertion(
            text="O vídeo argumenta que a produtividade brasileira está estagnada há 40 anos.",
            evidence=TemporalEvidence(start_time=0.0, end_time=10.0, quote="produtividade brasileira")
        )
    )
    _, cands_b = gen.generate_raw_titles(video_context=doc_b, target_count=30)

    # Strict isolation invariant: Job B MUST NOT contain any Job A entities or numbers!
    for cand in cands_b:
        c_lower = cand.title.lower()
        assert "banco master" not in c_lower, f"Leaked 'banco master' into Job B: {cand.title}"
        assert "vorcaro" not in c_lower, f"Leaked 'vorcaro' into Job B: {cand.title}"
        assert "fgc" not in c_lower, f"Leaked 'fgc' into Job B: {cand.title}"
        assert "140%" not in c_lower, f"Leaked '140%' into Job B: {cand.title}"
        assert "0,6%" not in c_lower and "0.6%" not in c_lower, f"Leaked '0,6%' into Job B: {cand.title}"
        assert "15%" not in c_lower, f"Leaked '15%' into Job B: {cand.title}"


def test_cross_job_isolation_bets():
    gen = CreativeGenerator()

    # Job C: Bets
    doc_c = VideoContextDoc(
        context_quality="LLM_VERIFIED",
        actual_topic="Proliferação de Bets e Casas de Apostas Online",
        central_question="Proibir as bets resolve alguma coisa?",
        main_thesis=ThesisAssertion(
            text="O vídeo argumenta que proibir bets na internet é placebo legal.",
            evidence=TemporalEvidence(start_time=0.0, end_time=10.0, quote="proibir as bets")
        )
    )
    _, cands_c = gen.generate_raw_titles(video_context=doc_c, target_count=30)

    for cand in cands_c:
        c_lower = cand.title.lower()
        assert "banco master" not in c_lower
        assert "vorcaro" not in c_lower
        assert "fgc" not in c_lower
        assert "140%" not in c_lower
        assert "15%" not in c_lower


def test_neutral_fallback_reservoir_zero_contamination():
    gen = CreativeGenerator()

    # Video with an unknown topic: should fall back to neutral reservoir, NEVER Banco Master
    doc_unknown = VideoContextDoc(
        context_quality="FALLBACK",
        actual_topic="Tema Genérico Desconhecido",
        central_question="Pergunta genérica",
        main_thesis=ThesisAssertion(text="O vídeo apresenta considerações gerais.")
    )
    _, cands = gen.generate_raw_titles(video_context=doc_unknown, target_count=30)

    for cand in cands:
        c_lower = cand.title.lower()
        assert "banco master" not in c_lower
        assert "vorcaro" not in c_lower
        assert "fgc" not in c_lower
        assert "140%" not in c_lower
        assert "0,6%" not in c_lower
        assert "bets" not in c_lower
        assert "dízimo" not in c_lower
