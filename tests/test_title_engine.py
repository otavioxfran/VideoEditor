import pytest
from pathlib import Path
from typing import List, Type, TypeVar
from pydantic import BaseModel

from video_editor.title.schema import TitleCandidate, TitleEngineResult, TitleGenerationBatch
from video_editor.title.evaluator import TitleEvaluator
from video_editor.title.cluster import SemanticClusterer
from video_editor.title.engine import TitleEngineV2
from video_editor.brain.schema import VideoContextDoc, ProvenanceMeta, TemporalEvidence, ThesisAssertion
from video_editor.core.llm.provider import LLMProvider, LLMResponse

T = TypeVar("T", bound=BaseModel)

class MockTitleProvider(LLMProvider):
    def __init__(self):
        super().__init__(model_name="mock-model")

    def generate_text(self, prompt: str, system_prompt=None, temperature=0.2) -> LLMResponse:
        return LLMResponse(raw_text="mock", provider="mock", model="mock")

    def generate_structured(self, prompt: str, schema: Type[T], system_prompt=None, temperature=0.1) -> T:
        if schema == TitleGenerationBatch:
            return TitleGenerationBatch(
                display_title="Banco Master e Daniel Vorcaro",
                candidates=[
                    TitleCandidate(title="O Banco Que Multiplicou o Dinheiro do FGC", angle="FATO_CRU", concept="Explicação econômica"),
                    TitleCandidate(title="Por Que Todo Mundo Começou a Falar do Master?", angle="CURIOSIDADE_LEGÍTIMA", concept="Viralização"),
                    TitleCandidate(title="A Conta dos CDBs a 130% do CDI", angle="CONTRADIÇÃO", concept="Juros insustentáveis"),
                    TitleCandidate(title="Daniel Vorcaro Comprou Meio Brasil em Silêncio", angle="OBSERVAÇÃO_DEADPAN", concept="Aquisições"),
                    TitleCandidate(title="O Que Acontece Se o Banco Master Cair?", angle="PERGUNTA_PROVOCADORA", concept="Risco sistêmico"),
                    TitleCandidate(title="Nenhum Banqueiro Te Dá 140% Por Amizade", angle="CONTRADIÇÃO", concept="Ceticismo")
                ]
            )  # type: ignore
        return schema()  # type: ignore


def test_evaluator_rejects_cliches():
    evaluator = TitleEvaluator()

    # Cliche titles
    bad1 = TitleCandidate(title="A Verdade Sobre o Colapso da Produtividade")
    bad2 = TitleCandidate(title="O Que Ninguém Te Conta Sobre o Banco Master")
    bad3 = TitleCandidate(title="Você Precisa Saber Disso Antes de Investir!")

    res1 = evaluator.evaluate_candidate(bad1)
    res2 = evaluator.evaluate_candidate(bad2)
    res3 = evaluator.evaluate_candidate(bad3)

    assert res1.cliche_score >= 0.50
    assert res2.cliche_score >= 0.50
    assert res3.cliche_score >= 0.50

    # Good persona titles (deadpan, concise, authentic Otávio)
    good1 = TitleCandidate(title="A Produtividade Brasileira Teria Sido Demitida")
    good2 = TitleCandidate(title="Por Que o Banco Master Apareceu do Nada?")
    good3 = TitleCandidate(title="Nenhum Cliente de Banco É Seu Irmão")

    good_res1 = evaluator.evaluate_candidate(good1)
    good_res2 = evaluator.evaluate_candidate(good2)
    good_res3 = evaluator.evaluate_candidate(good3)

    assert good_res1.cliche_score == 0.0
    assert good_res1.persona_fit_score == 1.0
    assert good_res2.cliche_score == 0.0
    assert good_res3.cliche_score == 0.0


def test_evaluator_rejects_filename_and_timestamps():
    evaluator = TitleEvaluator()
    source_file = "2026-09-26 21-22-22.mp4"

    # Title leaking filename
    bad1 = TitleCandidate(title="O Problema de 2026 09 26 21 22 22")
    bad2 = TitleCandidate(title="O que está por trás de 2026-09-26 21-22-22?")

    res1 = evaluator.evaluate_candidate(bad1, source_filename=source_file)
    res2 = evaluator.evaluate_candidate(bad2, source_filename=source_file)

    assert res1.persona_fit_score == 0.0
    assert res2.persona_fit_score == 0.0


def test_semantic_clusterer_deduplication():
    clusterer = SemanticClusterer()

    candidates = [
        TitleCandidate(title="O Problema da Produtividade no Brasil"),
        TitleCandidate(title="O Problema da Produtividade Brasileira"),  # duplicate
        TitleCandidate(title="Por Que Trabalhamos Mais e Produzimos Menos?"),  # distinct
        TitleCandidate(title="A Ilusão do Crescimento Desde 1980")  # distinct
    ]

    selected = clusterer.select_diverse_top_n(candidates, n=3, max_similarity_threshold=0.50)
    assert len(selected) == 3
    titles = [c.title for c in selected]
    assert not (
        "O Problema da Produtividade no Brasil" in titles and
        "O Problema da Produtividade Brasileira" in titles
    )


def test_title_engine_process_and_save(tmp_path):
    job_dir = tmp_path / "job_mock"
    job_dir.mkdir(parents=True)

    prov = ProvenanceMeta(
        provider="local", model="mock", prompt_version="v1", schema_version="1",
        input_hash="ihash", transcript_hash="thash", persona_hash="phash", generated_at="now"
    )
    vcontext = VideoContextDoc(
        provenance=prov,
        context_quality="LLM_VERIFIED",
        actual_topic="Banco Master",
        central_question="Quem é Daniel Vorcaro?",
        main_thesis=ThesisAssertion(
            text="O banco cresceu emitindo dívida de alto rendimento com FGC.",
            evidence=TemporalEvidence(start_time=0.0, end_time=10.0, quote="quote", confidence=1.0)
        ),
        summary_concise="Resumo",
        summary_detailed="Detalhe",
        tone="Irônico"
    )

    mock_provider = MockTitleProvider()
    engine = TitleEngineV2(provider=mock_provider)
    result = engine.process_and_save(
        video_context=vcontext,
        source_filename="teste_banco.mp4",
        job_dir=job_dir
    )

    assert len(result.selected_titles) == 5
    assert result.display_title == "Banco Master e Daniel Vorcaro"

    meta_file = job_dir / "job_metadata.json"
    assert meta_file.exists()
    import json
    with open(meta_file, "r", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["display_title"] == "Banco Master e Daniel Vorcaro"
    assert len(meta["youtube_titles"]) == 5
    assert "style" in meta["youtube_titles"][0]
    assert "title" in meta["youtube_titles"][0]
    assert meta["title_engine_version"] == "2.0.0"


def test_title_engine_fallback_returns_zero_titles(tmp_path):
    job_dir = tmp_path / "job_fallback"
    job_dir.mkdir(parents=True)

    prov = ProvenanceMeta(
        provider="local", model="offline", prompt_version="v1", schema_version="1",
        input_hash="ihash", transcript_hash="thash", persona_hash="phash", generated_at="now"
    )
    vcontext = VideoContextDoc(
        provenance=prov,
        context_quality="FALLBACK",
        error_reason="LLM_OFFLINE",
        actual_topic="Tema pendente de validação LLM",
        central_question="Pergunta investigativa pendente",
        main_thesis=ThesisAssertion(
            text="Tese pendente.",
            evidence=TemporalEvidence(start_time=0.0, end_time=10.0, quote="quote", confidence=0.5)
        ),
        summary_concise="Resumo",
        summary_detailed="Detalhe",
        tone="Neutro"
    )

    engine = TitleEngineV2()
    result = engine.process_and_save(
        video_context=vcontext,
        source_filename="2026-09-26 21-22-22.mp4",
        job_dir=job_dir
    )

    # Must refuse to speculate and produce ZERO titles on fallback
    assert len(result.selected_titles) == 0
    meta_file = job_dir / "job_metadata.json"
    import json
    with open(meta_file, "r", encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["youtube_titles"] == []


def test_factual_implication_analyzer_distinguishes_speech_acts():
    from video_editor.title.implication_analyzer import FactualImplicationAnalyzer
    from video_editor.title.schema import SpeechAct

    analyzer = FactualImplicationAnalyzer()

    # 1. Metaphor
    imp1 = analyzer.analyze("0,6% do Sistema. 100% da Confusão.")
    assert imp1.speech_act in [SpeechAct.METAPHOR, SpeechAct.SATIRE]
    assert imp1.factual_assertiveness <= 0.30

    # 2. Satire / Hyperbole
    imp2 = analyzer.analyze("O Banco Master Era Pequeno Demais Pra Essa Confusão")
    assert imp2.speech_act in [SpeechAct.SATIRE, SpeechAct.HYPERBOLE, SpeechAct.METAPHOR]
    assert imp2.factual_assertiveness <= 0.30

    # 3. Question with False Presupposition
    imp3 = analyzer.analyze("Por Que O FGC Não Protegeu?")
    assert imp3.speech_act == SpeechAct.RHETORICAL_QUESTION
    assert any("fgc não protegeu" in p.lower() for p in imp3.presuppositions)

    # 4. Declarative Crime / Fraud Assertion
    imp4 = analyzer.analyze("O Banco Master Era Um Golpe")
    assert imp4.speech_act == SpeechAct.LITERAL_FACT
    assert "golpe" in imp4.legal_characterizations
    assert imp4.factual_assertiveness >= 0.80


def test_safety_gate_and_creative_rewriter_workflow():
    from video_editor.title.evaluator import TitleEvaluator
    from video_editor.title.schema import FactualSafetyStatus
    from video_editor.grounding.schema import ClaimItem, ClaimType, VerificationStatus, RiskLevel

    evaluator = TitleEvaluator()

    unverified_crime = ClaimItem(
        id="c_crime",
        text="Ou seja, basicamente um esquema Ponzi",
        normalized_claim="Banco Master funcionava como esquema Ponzi",
        start_time=10.0, end_time=20.0, speaker="Narrador",
        claim_type=ClaimType.ALLEGATION, entities=["Banco Master"],
        source_required=True, risk_level=RiskLevel.CRITICAL,
        verification_status=VerificationStatus.NOT_ENOUGH_EVIDENCE
    )
    contradicted_fgc = ClaimItem(
        id="c_fgc",
        text="Ele é dinheiro público",
        normalized_claim="FGC utiliza verba pública",
        start_time=30.0, end_time=40.0, speaker="Narrador",
        claim_type=ClaimType.FINANCIAL, entities=["FGC"],
        source_required=True, risk_level=RiskLevel.HIGH,
        verification_status=VerificationStatus.CONTRADICTED
    )
    supported_bacen = ClaimItem(
        id="c_bacen",
        text="O Banco Master tinha 0,60% dos ativos do SFN",
        normalized_claim="Banco Master representava 0,60% dos ativos",
        start_time=50.0, end_time=60.0, speaker="Narrador",
        claim_type=ClaimType.STATISTICAL, entities=["Banco Master"],
        source_required=True, risk_level=RiskLevel.MEDIUM,
        verification_status=VerificationStatus.SUPPORTED
    )
    claims = [unverified_crime, contradicted_fgc, supported_bacen]

    # Test 1: Literal unverified crime -> REWRITE_REQUIRED -> safe rewrite preserving Otávio voice
    cand_golpe = TitleCandidate(title="O Banco Master Era Um Golpe")
    ev_golpe = evaluator.evaluate_candidate(cand_golpe, claims=claims)
    assert ev_golpe.safety_status == FactualSafetyStatus.REWRITE_REQUIRED
    assert ev_golpe.safe_rewrite is not None
    assert "entenda o caso" not in ev_golpe.safe_rewrite.lower()  # Never corporate
    assert any(term in ev_golpe.safe_rewrite.lower() for term in ["chegou tão longe", "pequeno demais", "confusão", "porra"])

    # Test 2: Metaphor / Satire -> SAFE
    cand_metaphor = TitleCandidate(title="0,6% do Sistema. 100% da Confusão.")
    ev_metaphor = evaluator.evaluate_candidate(cand_metaphor, claims=claims)
    assert ev_metaphor.safety_status == FactualSafetyStatus.SAFE

    # Test 3: Question with problematic presupposition -> REWRITE_REQUIRED
    cand_fgc_fail = TitleCandidate(title="Por Que O FGC Não Protegeu?")
    ev_fgc_fail = evaluator.evaluate_candidate(cand_fgc_fail, claims=claims)
    assert ev_fgc_fail.safety_status == FactualSafetyStatus.REWRITE_REQUIRED
    assert ev_fgc_fail.safe_rewrite is not None

    # Test 4: Contradicted public money -> REWRITE_REQUIRED
    cand_povo = TitleCandidate(title="Dinheiro do Povo no Fundo de Vorcaro")
    ev_povo = evaluator.evaluate_candidate(cand_povo, claims=claims)
    assert ev_povo.safety_status == FactualSafetyStatus.REWRITE_REQUIRED
    assert ev_povo.safe_rewrite is not None
    assert "dinheiro" in ev_povo.safe_rewrite.lower() or "banco" in ev_povo.safe_rewrite.lower()


def test_reasonable_reader_implied_claims_and_speech_act_separation():
    """
    Mandatory regression tests:
    1. '0,6% do Sistema. 100% da Confusão.' => SAFE
    2. 'Daniel Vorcaro Comprou Meio Brasil em Silêncio' => REWRITE_REQUIRED sem evidência específica.
    3. 'Por Que Fulano Roubou o Banco?' => REWRITE_REQUIRED se roubo não estiver estabelecido.
    4. 'Que Porra Aconteceu com o Banco Master?' => SAFE
    5. 'Nenhum Banqueiro Te Dá 140% Por Amizade' => SAFE se 140% estiver grounded; caso contrário SAFE_WITH_CAUTION ou REWRITE_REQUIRED.
    """
    from video_editor.title.evaluator import TitleEvaluator
    from video_editor.title.schema import FactualSafetyStatus, TitleCandidate
    from video_editor.grounding.schema import ClaimItem, ClaimType, VerificationStatus, RiskLevel

    evaluator = TitleEvaluator()

    # Claims for test: 0,60% is supported, but no theft or half-of-brazil claim exists
    claim_bacen = ClaimItem(
        id="claim_bacen",
        text="O Banco Master tinha 0,60% dos ativos do SFN",
        normalized_claim="Banco Master representava 0,60% dos ativos",
        start_time=100.0, end_time=110.0, speaker="Narrador",
        claim_type=ClaimType.STATISTICAL, entities=["Banco Master"],
        source_required=True, risk_level=RiskLevel.MEDIUM,
        verification_status=VerificationStatus.SUPPORTED
    )
    claims_base = [claim_bacen]

    # 1. '0,6% do Sistema. 100% da Confusão.' => SAFE
    t1 = evaluator.evaluate_candidate(TitleCandidate(title="0,6% do Sistema. 100% da Confusão."), claims=claims_base)
    assert t1.safety_status == FactualSafetyStatus.SAFE

    # 2. 'Daniel Vorcaro Comprou Meio Brasil em Silêncio' => REWRITE_REQUIRED
    t2 = evaluator.evaluate_candidate(TitleCandidate(title="Daniel Vorcaro Comprou Meio Brasil em Silêncio"), claims=claims_base)
    assert t2.safety_status == FactualSafetyStatus.REWRITE_REQUIRED
    assert t2.safe_rewrite is not None

    # 3. 'Por Que Fulano Roubou o Banco?' => REWRITE_REQUIRED
    t3 = evaluator.evaluate_candidate(TitleCandidate(title="Por Que Fulano Roubou o Banco?"), claims=claims_base)
    assert t3.safety_status == FactualSafetyStatus.REWRITE_REQUIRED
    assert t3.safe_rewrite is not None

    # 4. 'Que Porra Aconteceu com o Banco Master?' => SAFE
    t4 = evaluator.evaluate_candidate(TitleCandidate(title="Que Porra Aconteceu com o Banco Master?"), claims=claims_base)
    assert t4.safety_status == FactualSafetyStatus.SAFE

    # 5. 'Nenhum Banqueiro Te Dá 140% Por Amizade'
    # 5a. Grounded with 140% claim -> SAFE
    claim_140 = ClaimItem(
        id="claim_140",
        text="CDBs emitidos a até 140% do CDI",
        normalized_claim="Banco Master pagava até 140% do CDI em CDBs",
        start_time=200.0, end_time=210.0, speaker="Narrador",
        claim_type=ClaimType.FINANCIAL, entities=["Banco Master", "CDB"],
        source_required=True, risk_level=RiskLevel.MEDIUM,
        verification_status=VerificationStatus.SUPPORTED
    )
    t5_grounded = evaluator.evaluate_candidate(
        TitleCandidate(title="Nenhum Banqueiro Te Dá 140% Por Amizade"),
        claims=[claim_bacen, claim_140]
    )
    assert t5_grounded.safety_status == FactualSafetyStatus.SAFE

    # 5b. Without 140% grounding -> SAFE_WITH_CAUTION or REWRITE_REQUIRED
    t5_ungrounded = evaluator.evaluate_candidate(
        TitleCandidate(title="Nenhum Banqueiro Te Dá 999% Por Amizade"),
        claims=claims_base
    )
    assert t5_ungrounded.safety_status in [FactualSafetyStatus.SAFE_WITH_CAUTION, FactualSafetyStatus.REWRITE_REQUIRED]


def test_pairwise_creative_ranker_dimensions_and_penalties():
    from video_editor.title.pairwise_ranker import PairwiseCreativeRanker
    from video_editor.title.schema import KnowledgeBarrier

    ranker = PairwiseCreativeRanker()

    # Generic template: formulaic "Que Porra Aconteceu com [X]?"
    c_generic = TitleCandidate(title="Que Porra Aconteceu com o Banco Master?")
    ranker.analyze_candidate_attributes(c_generic)
    assert c_generic.genericness_score >= 0.40  # penalizado por template formulaico
    assert c_generic.knowledge_barrier == KnowledgeBarrier.LOW

    # High Knowledge Barrier: relies on unexplained financial acronym FGC
    c_fgc = TitleCandidate(title="A Conta do FGC Vai Chegar Mais Cedo")
    ranker.analyze_candidate_attributes(c_fgc)
    assert c_fgc.knowledge_barrier == KnowledgeBarrier.HIGH

    # Specific, grounded title with real percentage data and paradox
    c_specific = TitleCandidate(title="0,6% do Sistema. 100% da Confusão.")
    ranker.analyze_candidate_attributes(c_specific)
    assert c_specific.genericness_score <= 0.20
    assert c_specific.specificity_score >= 0.70
    assert c_specific.knowledge_barrier == KnowledgeBarrier.LOW


def test_pairwise_duel_specific_vs_generic_template():
    from video_editor.title.pairwise_ranker import PairwiseCreativeRanker
    from video_editor.title.schema import PairwiseWinner

    ranker = PairwiseCreativeRanker()

    # Candidate A: Specific grounded data + contrast
    cand_a = TitleCandidate(title="0,6% do Sistema. 100% da Confusão.")
    ranker.analyze_candidate_attributes(cand_a)

    # Candidate B: Universal generic template
    cand_b = TitleCandidate(title="Que Porra Aconteceu com o Banco Master?")
    ranker.analyze_candidate_attributes(cand_b)

    duel = ranker.compare(cand_a, cand_b)
    # A must defeat B due to superior specificity and no generic template penalty
    assert duel.winner == PairwiseWinner.A_BETTER
    assert "especificidade" in duel.reason.lower() or "genérica" in duel.reason.lower()
    assert duel.score_a > duel.score_b


def test_tournament_ranking_strict_normalization_never_exceeds_one():
    from video_editor.title.pairwise_ranker import PairwiseCreativeRanker
    from video_editor.title.cluster import compute_persona_priority_score

    ranker = PairwiseCreativeRanker()

    candidates = [
        TitleCandidate(title="0,6% do Sistema. 100% da Confusão.", angle="CONTRADIÇÃO"),
        TitleCandidate(title="Nenhum Banqueiro Te Dá 140% Por Amizade", angle="CONTRADIÇÃO"),
        TitleCandidate(title="Daniel Vorcaro Comprou Meio Brasil em Silêncio", angle="OBSERVAÇÃO_DEADPAN"),
        TitleCandidate(title="O Banco Master Era Pequeno Demais Pra Essa Confusão", angle="OBSERVAÇÃO_DEADPAN"),
        TitleCandidate(title="A Conta dos CDBs a 130% do CDI", angle="FATO_CRU"),
        TitleCandidate(title="Que Porra Aconteceu com o Banco Master?", angle="CURIOSIDADE_LEGÍTIMA"),
        TitleCandidate(title="Por Que Todo Mundo Começou a Falar do Master?", angle="CURIOSIDADE_LEGÍTIMA"),
        TitleCandidate(title="O Que Acontece Se o Banco Master Cair?", angle="PERGUNTA_PROVOCADORA"),
        TitleCandidate(title="Cresceu 500% Sem Agências Físicas", angle="FATO_CRU"),
        TitleCandidate(title="O Mistério do Banco Que Mais Pagava", angle="CURIOSIDADE_LEGÍTIMA")
    ]

    ranked_top_10, all_pre_ranked, comparisons = ranker.rank_candidates(candidates, top_pool_size=10)

    assert len(ranked_top_10) == 10
    assert len(comparisons) == 45  # 10 * 9 / 2 duels

    for cand in ranked_top_10:
        # Strict normalization requirement: NEVER > 1.0, NEVER < 0.0
        assert 0.0 <= cand.relative_rank_score <= 1.0
        p_score = compute_persona_priority_score(cand)
        assert 0.0 <= p_score <= 1.0
        assert p_score <= 1.000  # Absolutely never 1.062

    # Top candidate has most tournament points
    assert ranked_top_10[0].tournament_points >= ranked_top_10[-1].tournament_points


def test_diverse_selection_assigns_rank_position_and_rationale():
    from video_editor.title.pairwise_ranker import PairwiseCreativeRanker
    from video_editor.title.cluster import SemanticClusterer

    ranker = PairwiseCreativeRanker()
    clusterer = SemanticClusterer()

    candidates = [
        TitleCandidate(title="0,6% do Sistema. 100% da Confusão.", angle="CONTRADIÇÃO"),
        TitleCandidate(title="0,6% do Sistema: Toda a Confusão", angle="CONTRADIÇÃO"),  # duplicate
        TitleCandidate(title="Nenhum Banqueiro Te Dá 140% Por Amizade", angle="CONTRADIÇÃO"),
        TitleCandidate(title="O Banco Master Era Pequeno Demais Pra Essa Confusão", angle="OBSERVAÇÃO_DEADPAN"),
        TitleCandidate(title="A Conta dos CDBs a 130% do CDI", angle="FATO_CRU"),
        TitleCandidate(title="O Que Acontece Se o Banco Master Cair?", angle="PERGUNTA_PROVOCADORA")
    ]

    ranked_top_10, _, _ = ranker.rank_candidates(candidates, top_pool_size=10)
    selected = clusterer.select_diverse_top_n(ranked_top_10, n=5)

    assert len(selected) == 5
    for idx, cand in enumerate(selected, 1):
        assert cand.rank_position == idx
        assert cand.selection_rationale is not None
        assert f"Posição #{idx}" in cand.selection_rationale

