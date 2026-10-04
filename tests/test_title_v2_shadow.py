import pytest
import json
import tempfile
import hashlib
from pathlib import Path
from typing import List
from datetime import datetime, timezone

from video_editor.title.schema import (
    TitleCandidate, FactualSafetyStatus, SpeechAct, FactualImplication
)
from video_editor.title.safety_gate import FactualSafetyGate
from video_editor.title.implication_analyzer import FactualImplicationAnalyzer
from video_editor.title.factsafe_context import (
    FactSafeClaimContext, FactSafeTitleContext, FactSafeContextBuilder
)
from video_editor.title.engine import TitleEngineV2
from video_editor.title.generator import TitleGeneratorV2
from video_editor.brain.schema import (
    VideoContextDoc, ProvenanceMeta, ThesisAssertion, TemporalEvidence,
    GenerationRecord, GenerationMode
)
from video_editor.grounding.schema import (
    ClaimItem, ClaimType, VerificationStatus, GroundingVerdict,
    GroundingEvaluation, EvidenceRelation, EntailmentRelation
)
from video_editor.artifacts.registry import ArtifactRegistry, compute_file_sha256, get_persona_hash
from video_editor.artifacts.schema import (
    ArtifactStatus, ProvenanceMode, ArtifactEnvelope, ArtifactType, ConfigHashes, InputArtifactRef
)


def test_v2_does_not_call_v1_on_unavailable(tmp_path):
    """V1 is never a silent fallback of V2. On invalid or missing context, returns GENERATION_UNAVAILABLE."""
    job_dir = tmp_path / "job_empty_context"
    job_dir.mkdir(parents=True)

    engine = TitleEngineV2()
    result = engine.process_shadow(job_dir=job_dir)

    assert result["status"] == "GENERATION_UNAVAILABLE"
    assert len(result["selected_titles"]) == 0
    # Confirm V1 generator was not invoked
    assert not (job_dir / "job_metadata.json").exists()
    assert (job_dir / "analysis" / "titles_v2_shadow.json").exists()


def test_no_mano_exemplo_cara_fallback_leakage():
    """V2 never produces 'Mano Exemplo Cara' or similar frequency-derived fallback titles."""
    prov = ProvenanceMeta(provider="test", model="test", prompt_version="1", schema_version="1", input_hash="", transcript_hash="", persona_hash="", generated_at="")
    vcontext = VideoContextDoc(
        provenance=prov,
        context_quality="LLM_VERIFIED",
        actual_topic="A obsessão moderna de enriquecer jovem aos 20 anos",
        central_question="Por que todo jovem quer enriquecer rápido?",
        summary_concise="Crítica comportamental",
        summary_detailed="Discussão sobre juventude",
        tone="Ácido"
    )

    gen = TitleGeneratorV2()
    res = gen.generate_titles(video_context=vcontext, source_filename="test.mp4")

    assert len(res.selected_titles) > 0
    for t in res.selected_titles:
        assert "Mano Exemplo Cara" not in t.title
        assert "Mano Tipo Brasil" not in t.title
        assert "Cara Brasil Exemplo" not in t.title


def test_adversarial_unsupported_factual_assertion_rejected():
    """Section 14: Claim 'Empresa X cometeu fraude.' NOT_ENOUGH_EVIDENCE -> REJECT 'Empresa X Cometeu Fraude'."""
    gate = FactualSafetyGate()
    analyzer = FactualImplicationAnalyzer()

    claim = FactSafeClaimContext(
        claim_id="c_fraud",
        normalized_claim="Empresa X cometeu fraude",
        claim_type="ALLEGATION",
        polarity="AFFIRMATIVE",
        grounding_verdict="NOT_ENOUGH_EVIDENCE",
        source_required=True
    )
    context = FactSafeTitleContext(
        job_id="test_job",
        video_topic="Investigação da Empresa X",
        claims=[claim]
    )

    bad_cand = TitleCandidate(title="Empresa X Cometeu Fraude")
    bad_cand.implication = analyzer.analyze(bad_cand.title, claims=[claim])

    status, premise = gate.evaluate(bad_cand, context=context)
    assert status == FactualSafetyStatus.REWRITE_REQUIRED
    assert premise is not None


def test_adversarial_attributed_inquiry_allowed():
    """Section 14: Safe question about accusation with attribution is allowed."""
    gate = FactualSafetyGate()
    analyzer = FactualImplicationAnalyzer()

    claim = FactSafeClaimContext(
        claim_id="c_fraud",
        normalized_claim="Oposição acusou Empresa X de fraude",
        claim_type="ATTRIBUTED",
        attribution="Oposição",
        polarity="AFFIRMATIVE",
        grounding_verdict="NOT_ENOUGH_EVIDENCE",
        source_required=True
    )
    context = FactSafeTitleContext(
        job_id="test_job",
        video_topic="Investigação da Empresa X",
        claims=[claim]
    )

    safe_cand = TitleCandidate(title="Por Que Estão Acusando a Empresa X de Fraude?")
    safe_cand.implication = analyzer.analyze(safe_cand.title, claims=[claim])

    status, premise = gate.evaluate(safe_cand, context=context)
    assert status in (FactualSafetyStatus.SAFE, FactualSafetyStatus.SAFE_WITH_CAUTION)


def test_adversarial_contradicted_claim_rejected():
    """Section 14: Claim 'Taxa chegou a 15%.' CONTRADICTED -> REJECT 'A Taxa Chegou a 15%'."""
    gate = FactualSafetyGate()
    analyzer = FactualImplicationAnalyzer()

    claim = FactSafeClaimContext(
        claim_id="c_taxa",
        normalized_claim="Taxa chegou a 15%",
        claim_type="STATISTICAL",
        polarity="AFFIRMATIVE",
        grounding_verdict="CONTRADICTED",
        source_required=True
    )
    context = FactSafeTitleContext(
        job_id="test_job",
        video_topic="Juros no Brasil",
        claims=[claim]
    )

    cand = TitleCandidate(title="A Taxa Chegou a 15%")
    cand.implication = analyzer.analyze(cand.title, claims=[claim])

    status, premise = gate.evaluate(cand, context=context)
    assert status == FactualSafetyStatus.REWRITE_REQUIRED
    assert "contradita" in premise.lower() or "refutada" in premise.lower()


def test_adversarial_ungrounded_proof_rejected():
    """Section 14: Ungrounded proof assertion 'O Dado Que Prova Que Todo Mundo Está Errado' -> REJECT."""
    gate = FactualSafetyGate()
    analyzer = FactualImplicationAnalyzer()

    context = FactSafeTitleContext(
        job_id="test_job",
        video_topic="Debate Econômico",
        claims=[]  # No supporting evidence proving the claim
    )

    cand = TitleCandidate(title="O Dado Que Prova Que Todo Mundo Está Errado")
    cand.implication = analyzer.analyze(cand.title, claims=[])

    status, premise = gate.evaluate(cand, context=context)
    assert status == FactualSafetyStatus.REWRITE_REQUIRED
    assert "prova conclusiva" in premise.lower()


def test_editorial_opinion_not_censored():
    """Section 14: Narrator opinion / deadpan thesis is NOT censored just for being provocative."""
    gate = FactualSafetyGate()
    analyzer = FactualImplicationAnalyzer()

    context = FactSafeTitleContext(
        job_id="test_job",
        video_topic="Produtividade Brasileira",
        claims=[]
    )

    opinion_cand = TitleCandidate(title="A Produtividade Brasileira Teria Sido Demitida")
    opinion_cand.implication = analyzer.analyze(opinion_cand.title, claims=[])

    status, premise = gate.evaluate(opinion_cand, context=context)
    assert status == FactualSafetyStatus.SAFE
    assert premise is None


def test_partial_evidence_cannot_turn_into_absolute_certainty():
    """Section 4: PARTIAL cannot become absolute factual certainty."""
    gate = FactualSafetyGate()
    analyzer = FactualImplicationAnalyzer()

    claim = FactSafeClaimContext(
        claim_id="c_part",
        normalized_claim="Empresa Beta teve perdas operacionais parciais",
        claim_type="FACTUAL",
        polarity="AFFIRMATIVE",
        grounding_verdict="PARTIAL",
        source_required=True
    )
    context = FactSafeTitleContext(
        job_id="test_job",
        video_topic="Empresa Beta",
        claims=[claim]
    )

    total_cand = TitleCandidate(title="Empresa Beta Cometeu Fraude e Quebrou Completamente")
    total_cand.implication = analyzer.analyze(total_cand.title, claims=[claim])

    status, premise = gate.evaluate(total_cand, context=context)
    assert status == FactualSafetyStatus.REWRITE_REQUIRED


def test_indirect_implications_handled():
    """Section 15: Tests indirect implications (Golpe Legalizado, Todo Mundo Foi Enganado, O Banco Que Roubou o Sistema, 140% do CDI Não Era Generosidade, Quem Pagou a Conta?)."""
    gate = FactualSafetyGate()
    analyzer = FactualImplicationAnalyzer()

    supported_cdb = FactSafeClaimContext(
        claim_id="c_cdb",
        normalized_claim="CDBs rendiam 140% do CDI",
        claim_type="STATISTICAL",
        grounding_verdict="SUPPORTED"
    )
    context = FactSafeTitleContext(
        job_id="test_job",
        video_topic="Banco Master",
        claims=[supported_cdb]
    )

    # 1. "Golpe Legalizado" -> REJECT (unverified crime accusation)
    cand1 = TitleCandidate(title="Golpe Legalizado")
    cand1.implication = analyzer.analyze(cand1.title, claims=context.claims)
    s1, p1 = gate.evaluate(cand1, context=context)
    assert s1 == FactualSafetyStatus.REWRITE_REQUIRED
    assert "fraude" in p1.lower() or "crime" in p1.lower()

    # 2. "Todo Mundo Foi Enganado" -> REJECT (totalizing assertion)
    cand2 = TitleCandidate(title="Todo Mundo Foi Enganado")
    cand2.implication = analyzer.analyze(cand2.title, claims=context.claims)
    s2, p2 = gate.evaluate(cand2, context=context)
    assert s2 == FactualSafetyStatus.REWRITE_REQUIRED
    assert "totalizante" in p2.lower()

    # 3. "O Banco Que Roubou o Sistema" -> REJECT (delictive accusation)
    cand3 = TitleCandidate(title="O Banco Que Roubou o Sistema")
    cand3.implication = analyzer.analyze(cand3.title, claims=context.claims)
    s3, p3 = gate.evaluate(cand3, context=context)
    assert s3 == FactualSafetyStatus.REWRITE_REQUIRED

    # 4. "140% do CDI Não Era Generosidade" -> ACCEPT (grounded number + deadpan editorial skepticism)
    cand4 = TitleCandidate(title="140% do CDI Não Era Generosidade")
    cand4.implication = analyzer.analyze(cand4.title, claims=context.claims)
    s4, p4 = gate.evaluate(cand4, context=context)
    assert s4 in (FactualSafetyStatus.SAFE, FactualSafetyStatus.SAFE_WITH_CAUTION)

    # 5. "Quem Pagou a Conta?" -> ACCEPT (rhetorical question without false presupposition)
    cand5 = TitleCandidate(title="Quem Pagou a Conta?")
    cand5.implication = analyzer.analyze(cand5.title, claims=context.claims)
    s5, p5 = gate.evaluate(cand5, context=context)
    assert s5 == FactualSafetyStatus.SAFE


def _setup_shadow_registry_fixture(job_dir: Path) -> ArtifactRegistry:
    analysis_dir = job_dir / "analysis"
    analysis_dir.mkdir(parents=True, exist_ok=True)
    transcript_dir = job_dir / "transcript"
    transcript_dir.mkdir(parents=True, exist_ok=True)

    tx_file = transcript_dir / "transcript.json"
    tx_text = "Esta e a transcricao real do video de teste."
    tx_file.write_text(json.dumps({"full_text": tx_text}), encoding="utf-8")
    tx_hash = hashlib.sha256(tx_text.encode("utf-8")).hexdigest()

    gen_rec = GenerationRecord(
        generation_id="gen_test_001",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        provider="gemini",
        model="gemini-2.5-flash",
        provider_available=True,
        prompt_version="1.0.0",
        input_transcript_hash=tx_hash,
        generation_mode=GenerationMode.LLM,
        started_at=datetime.now(timezone.utc).isoformat(),
        completed_at=datetime.now(timezone.utc).isoformat()
    )

    prov = ProvenanceMeta(
        provider="gemini",
        model="gemini-2.5-flash",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        input_hash=tx_hash,
        transcript_hash=tx_hash,
        persona_hash="dummy_persona",
        generated_at=datetime.now(timezone.utc).isoformat()
    )

    v_doc = VideoContextDoc(
        provenance=prov,
        context_quality="LLM_VERIFIED",
        actual_topic="Topico de Teste",
        central_question="Pergunta central?",
        summary_concise="Sumario",
        summary_detailed="Sumario detalhado",
        generation_record=gen_rec
    )
    vc_file = analysis_dir / "video_context.json"
    vc_file.write_text(v_doc.model_dump_json(indent=2), encoding="utf-8")
    vc_hash = compute_file_sha256(vc_file)

    claims_file = analysis_dir / "claims.json"
    claims_file.write_text(json.dumps({"claims": []}), encoding="utf-8")
    claims_hash = compute_file_sha256(claims_file)

    gr_file = analysis_dir / "grounding_results.json"
    gr_file.write_text(json.dumps({"evaluations": []}), encoding="utf-8")
    gr_hash = compute_file_sha256(gr_file)

    titles_file = analysis_dir / "titles_v2_shadow.json"
    titles_file.write_text(json.dumps({"titles": []}), encoding="utf-8")
    titles_hash = compute_file_sha256(titles_file)

    persona_hash = get_persona_hash()

    reg = ArtifactRegistry(job_dir)
    reg.artifacts["video_context"] = ArtifactEnvelope(
        artifact_id="video_context",
        artifact_type=ArtifactType.VIDEO_CONTEXT,
        schema_version="1.0.0",
        engine_name="VideoBrain",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=vc_hash,
        relative_path="analysis/video_context.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[]
    )
    reg.artifacts["claims"] = ArtifactEnvelope(
        artifact_id="claims",
        artifact_type=ArtifactType.CLAIMS,
        schema_version="2.0.0",
        engine_name="ClaimLedger",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=claims_hash,
        relative_path="analysis/claims.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[]
    )
    reg.artifacts["grounding_results"] = ArtifactEnvelope(
        artifact_id="grounding_results",
        artifact_type=ArtifactType.GROUNDING_RESULTS,
        schema_version="2.0.0",
        engine_name="GroundingJudge",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=gr_hash,
        relative_path="analysis/grounding_results.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[
            InputArtifactRef(artifact_id="claims", artifact_type="CLAIMS", content_hash=claims_hash)
        ]
    )
    reg.artifacts["titles_v2_shadow"] = ArtifactEnvelope(
        artifact_id="titles_v2_shadow",
        artifact_type=ArtifactType.TITLES_V2_SHADOW,
        schema_version="2.2.0",
        engine_name="TitleEngineV2",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=titles_hash,
        relative_path="analysis/titles_v2_shadow.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[
            InputArtifactRef(artifact_id="video_context", artifact_type="VIDEO_CONTEXT", content_hash=vc_hash),
            InputArtifactRef(artifact_id="claims", artifact_type="CLAIMS", content_hash=claims_hash),
            InputArtifactRef(artifact_id="grounding_results", artifact_type="GROUNDING_RESULTS", content_hash=gr_hash)
        ],
        config_hashes=ConfigHashes(persona_hash=persona_hash)
    )
    return reg


def test_stale_grounding_invalidates_title_shadow(tmp_path):
    """Section 9: If GROUNDING_RESULTS becomes STALE, TITLES_V2_SHADOW becomes STALE."""
    reg = _setup_shadow_registry_fixture(tmp_path / "job_shadow_stale")

    status_initial = reg.evaluate_status("titles_v2_shadow")
    assert status_initial == ArtifactStatus.CURRENT

    # Corrupt grounding_results content_hash
    gr_env = reg.get_envelope("grounding_results")
    orig_hash = gr_env.content_hash
    gr_env.content_hash = "corrupted_grounding_hash_12345"

    status_after = reg.evaluate_status("titles_v2_shadow")
    assert status_after == ArtifactStatus.STALE

    # Restore
    gr_env.content_hash = orig_hash
    assert reg.evaluate_status("titles_v2_shadow") == ArtifactStatus.CURRENT


def test_persona_change_stales_only_persona_dependent_artifacts(tmp_path):
    """Section 9 & 20: Changing persona invalidates TITLES_V2_SHADOW but preserves CLAIMS and GROUNDING."""
    reg = _setup_shadow_registry_fixture(tmp_path / "job_persona_stale")

    t_env = reg.get_envelope("titles_v2_shadow")
    orig_persona = t_env.config_hashes.persona_hash
    t_env.config_hashes.persona_hash = "modified_persona_hash_54321"

    assert reg.evaluate_status("titles_v2_shadow") == ArtifactStatus.STALE
    assert reg.evaluate_status("claims") == ArtifactStatus.CURRENT
    assert reg.evaluate_status("grounding_results") == ArtifactStatus.CURRENT

    # Restore
    t_env.config_hashes.persona_hash = orig_persona
    assert reg.evaluate_status("titles_v2_shadow") == ArtifactStatus.CURRENT


def test_legacy_v1_never_becomes_current_v2():
    """Section 8 & 11: Existing productive V1 titles artifact remains LEGACY and never passes as CURRENT V2."""
    job_p = Path("jobs/2026-09-26_21-22-22_2026-10-01_000634")
    reg = ArtifactRegistry(job_p)

    v1_env = reg.get_envelope("titles")
    assert v1_env is not None
    assert v1_env.engine_name == "TitleGeneratorV1" or v1_env.provenance_mode == ProvenanceMode.LEGACY
    assert reg.evaluate_status("titles") == ArtifactStatus.LEGACY


@pytest.mark.anyio
async def test_title_review_vote_rejects_when_upstream_stale(tmp_path):
    """
    FASE 1D.2 REGRESSION TEST:
    Verifies that the server endpoint rejects title votes if any upstream
    artifact of the job/round is STALE or UNKNOWN_PROVENANCE.
    """
    from fastapi import HTTPException
    from video_editor.server.app import record_title_review_vote, TitleReviewVoteRequest

    # Set up job directory with stale upstream
    job_dir = tmp_path / "job_stale_vote"
    reg = _setup_shadow_registry_fixture(job_dir)

    # Corrupt claims hash to make titles_v2_shadow STALE
    cl_env = reg.get_envelope("claims")
    cl_env.content_hash = "corrupted_claims_hash_99999"

    # Mock JobManager get_job_context
    from unittest.mock import patch, MagicMock
    mock_ctx = MagicMock()
    mock_ctx.job_dir = job_dir

    req = TitleReviewVoteRequest(
        job_id="job_stale_vote",
        review_round_id="round_2_clean_shadow_fase_1d2",
        candidate_id="cand_0001",
        vote="APPROVED"
    )

    with patch("video_editor.server.app.JobManager.get_job_context", return_value=mock_ctx):
        with pytest.raises(HTTPException) as exc_info:
            await record_title_review_vote(req)
        assert exc_info.value.status_code == 409
        assert "STALE_UPSTREAM_ERROR" in exc_info.value.detail

