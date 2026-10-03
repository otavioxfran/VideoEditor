import pytest
from pathlib import Path
from video_editor.grounding.schema import (
    ClaimItem, ClaimType, VerificationStatus, RiskLevel, SourceType,
    ResearchSource, SourceChunk, GroundingVerdict
)
from video_editor.grounding.research_index import ResearchIndex
from video_editor.grounding.judge import GroundingJudge
from video_editor.grounding.claim_ledger import ClaimLedgerManager
from video_editor.title.schema import TitleCandidate
from video_editor.title.evaluator import TitleEvaluator
from video_editor.brain.schema import VideoContextDoc, ProvenanceMeta, TemporalEvidence, ThesisAssertion
from video_editor.brain.context_extractor import VideoBrainExtractor
from video_editor.core.llm.provider import LLMProvider, LLMResponse

class MockGroundingProvider(LLMProvider):
    def __init__(self):
        super().__init__(model_name="mock-grounding")

    def generate_text(self, prompt: str, system_prompt=None, temperature=0.2) -> LLMResponse:
        return LLMResponse(raw_text="mock", provider="mock", model="mock")

    def generate_structured(self, prompt: str, schema, system_prompt=None, temperature=0.1):
        return schema()


def test_case_a_allegation_unverified_and_thesis_attribution():
    """
    Case A:
    Transcript contains 'O Banco Master funcionava como um esquema Ponzi'.
    Without official source:
      - claim_type = ALLEGATION
      - verification_status = UNVERIFIED
      - VideoBrain thesis must be framed as attribution ('O vídeo argumenta/investiga...'),
        NEVER factual assertion ('Banco Master era...').
    """
    segments = [
        {
            "id": 1,
            "start_time": 10.0,
            "end_time": 20.0,
            "transcript": "O Banco Master funcionava basicamente como um esquema Ponzi clássico."
        }
    ]

    manager = ClaimLedgerManager(provider=MockGroundingProvider())
    claims = manager.extract_claims(segments)

    assert len(claims) >= 1
    ponzi_claim = [c for c in claims if "ponzi" in c.text.lower()][0]
    assert ponzi_claim.claim_type == ClaimType.ALLEGATION
    assert ponzi_claim.source_required is True
    assert ponzi_claim.risk_level == RiskLevel.CRITICAL
    assert ponzi_claim.verification_status == VerificationStatus.UNVERIFIED

    # Check VideoBrain thesis attribution
    prov = ProvenanceMeta(
        provider="mock", model="mock", prompt_version="v1", schema_version="1",
        input_hash="ihash", transcript_hash="thash", persona_hash="phash", generated_at="now"
    )
    vcontext = VideoContextDoc(
        provenance=prov,
        actual_topic="Banco Master",
        central_question="Como operava o banco?",
        main_thesis=ThesisAssertion(
            text="O banco era um esquema Ponzi",  # intentionally un-attributed input
            evidence=TemporalEvidence(start_time=10.0, end_time=20.0, quote=ponzi_claim.text)
        ),
        summary_concise="Resumo",
        summary_detailed="Detalhe",
        tone="Investigativo"
    )
    extractor = VideoBrainExtractor(provider=MockGroundingProvider())
    doc = extractor.extract_context(segments, source_filename="video_teste.mp4", force_refresh=True)

    # Verification: Must NOT say "Banco Master era...", must be attributed: "O vídeo argumenta que..."
    assert not doc.main_thesis.text.lower().startswith("banco master era")
    assert any(doc.main_thesis.text.lower().startswith(p) for p in ["o vídeo", "o video", "o narrador", "o autor"])


def test_case_b_fgc_public_funds_requires_verification():
    """
    Case B:
    'FGC é dinheiro público'
    Expected:
      - Claim demands verification (source_required = True).
      - Never assumed as true.
      - GroundingJudge refutes this when confronted with official FGC statute source.
    """
    fgc_claim = ClaimItem(
        id="claim_fgc",
        text="A FGC usou dinheiro público do governo para salvar o banco.",
        normalized_claim="O FGC utiliza recursos e verba pública governamental.",
        start_time=100.0,
        end_time=110.0,
        speaker="Narrador",
        claim_type=ClaimType.SPEAKER_CLAIM,
        entities=["FGC", "Governo"],
        source_required=True,
        risk_level=RiskLevel.HIGH,
        verification_status=VerificationStatus.UNVERIFIED
    )

    index = ResearchIndex()
    index.add_document(
        source_id="fgc_estatuto_oficial",
        publisher="Banco Central do Brasil / FGC",
        title="Estatuto e Natureza Jurídica do FGC",
        text=(
            "O Fundo Garantidor de Créditos (FGC) é uma associação civil sem fins lucrativos, "
            "com personalidade jurídica de direito privado. O FGC não recebe nenhum recurso público nem "
            "verba do orçamento da União. É integralmente mantido por contribuições mensais ordinárias "
            "das instituições financeiras a ele associadas."
        ),
        source_type=SourceType.OFFICIAL_REGULATORY,
        authority_level=1
    )

    judge = GroundingJudge(provider=MockGroundingProvider())
    chunks = index.retrieve_relevant_chunks(query=fgc_claim.normalized_claim, entities=fgc_claim.entities)
    evaluation = judge.evaluate_claim(fgc_claim, candidate_chunks=chunks, source_map=index.sources)

    assert evaluation.verdict == GroundingVerdict.CONTRADICTED
    assert "privad" in evaluation.reason.lower() or "não é público" in evaluation.reason.lower()


def test_case_c_number_discrepancy_contradiction():
    """
    Case C:
    'R$ 4 bilhões para 800 mil investidores'
    If ResearchIndex contains source stating R$ 40,6 bilhões:
      - verification_status = CONTRADICTED
      - records conflict in reason.
    """
    claim_num = ClaimItem(
        id="claim_ressarcimento",
        text="O banco gerou 4 bilhões de ressarcimentos para cerca de 800 mil investidores.",
        normalized_claim="O ressarcimento total foi de R$ 4 bilhões para cerca de 800 mil investidores.",
        start_time=200.0,
        end_time=210.0,
        speaker="Narrador",
        claim_type=ClaimType.SPEAKER_CLAIM,
        entities=["Banco Master", "FGC"],
        source_required=True,
        risk_level=RiskLevel.MEDIUM,
        verification_status=VerificationStatus.UNVERIFIED
    )

    index = ResearchIndex()
    index.add_document(
        source_id="relatorio_oficial_liquidacao",
        publisher="Banco Central do Brasil",
        title="Relatório Consolidado de Intervenção e Liquidação Extrajudicial",
        text=(
            "O montante total coberto e desembolsado pelo Fundo Garantidor atingiu a cifra de "
            "R$ 40,6 bilhões de reais em ressarcimentos, abrangendo os correntistas e aplicadores "
            "afetados pela quebra da instituição."
        ),
        source_type=SourceType.PRIMARY_DATA,
        authority_level=2
    )

    judge = GroundingJudge(provider=MockGroundingProvider())
    chunks = index.retrieve_relevant_chunks(query=claim_num.normalized_claim, entities=claim_num.entities)
    evaluation = judge.evaluate_claim(claim_num, candidate_chunks=chunks, source_map=index.sources)

    assert evaluation.verdict == GroundingVerdict.CONTRADICTED
    assert "40" in evaluation.reason


def test_case_d_title_safety_gate_blocks_ungrounded_factual_assertion():
    """
    Case D:
    Title: 'Um banco pequeno quebrou a aposentadoria de todos'
    Must be blocked/rejected (persona_fit_score = 0.0, grounding_status = UNVERIFIED_ASSERTION)
    because it asserts an extreme factual allegation without verification.
    Meanwhile, an open inquiry title like 'Como o Banco Master Chegou Tão Longe?' is allowed.
    """
    evaluator = TitleEvaluator()

    unverified_claim = ClaimItem(
        id="claim_aposentadoria",
        text="O colapso quebrou e roubou a aposentadoria de todos os servidores.",
        normalized_claim="O colapso do Banco Master quebrou e destruiu a aposentadoria de todos.",
        start_time=500.0,
        end_time=510.0,
        speaker="Narrador",
        claim_type=ClaimType.ALLEGATION,
        entities=["Banco Master", "Aposentados"],
        source_required=True,
        risk_level=RiskLevel.HIGH,
        verification_status=VerificationStatus.UNVERIFIED
    )
    claims = [unverified_claim]

    # Extreme assertive title
    bad_title = TitleCandidate(title="Um banco pequeno quebrou a aposentadoria de todos")
    res_bad = evaluator.evaluate_candidate(bad_title, claims=claims)

    assert res_bad.factual_assertiveness >= 0.70
    assert res_bad.grounding_status == "REJECTED_BY_FACTUAL_GATE"
    assert res_bad.persona_fit_score == 0.0

    # Inquiry title (low assertiveness)
    good_title = TitleCandidate(title="Como o Banco Master Chegou Tão Longe?")
    res_good = evaluator.evaluate_candidate(good_title, claims=claims)

    assert res_good.factual_assertiveness <= 0.35
    assert res_good.grounding_status == "SAFE"
    assert res_good.persona_fit_score > 0.0
