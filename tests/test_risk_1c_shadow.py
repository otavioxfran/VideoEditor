import pytest
import json
from pathlib import Path
from datetime import datetime, timezone

from video_editor.analyzer.base import SegmentCategory, RiskLevel, Flag
from video_editor.risk.engine import RiskEngineV2
from video_editor.risk.schema import (
    DiscourseType, TargetType, AssertionType, AmbiguityStatus, TargetInfo, ContextualRiskAssessment
)
from video_editor.risk.factual_adapter import RiskFactualContextAdapter, RiskFactualContext
from video_editor.grounding.schema import (
    ClaimItem, ClaimType, VerificationStatus, GroundingVerdict, GroundingEvaluation,
    EvidenceRelation, EntailmentRelation, SourceKind, SupportSpan
)
from video_editor.artifacts.registry import ArtifactRegistry, compute_file_sha256
from video_editor.artifacts.schema import ArtifactEnvelope, ArtifactType, ArtifactStatus, ProvenanceMode, InputArtifactRef


# ==============================================================================
# 1. NEGATIVE SAFETY GATES TESTS
# ==============================================================================

def test_negative_gate_a_not_enough_evidence_never_contradicted():
    """
    Gate A: NOT_ENOUGH_EVIDENCE must NEVER be treated as CONTRADICTED or SUPPORTED.
    """
    claim = ClaimItem(
        id="c_001",
        text="Empresa X participou de consórcio irregular",
        normalized_claim="Empresa X participou de consórcio irregular",
        claim_type=ClaimType.ALLEGATION,
        segment_ids=[10]
    )
    eval_item = GroundingEvaluation(
        claim_id="c_001",
        verdict=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
        confidence=0.5,
        provenance_valid=True,
        reason="Nenhum documento confirma ou nega a alegação."
    )
    adapter = RiskFactualContextAdapter(claims=[claim], grounding_evaluations=[eval_item])
    ctx = adapter.contexts_by_claim_id["c_001"]

    assert ctx.grounding_verdict == GroundingVerdict.NOT_ENOUGH_EVIDENCE
    assert ctx.grounding_verdict != GroundingVerdict.CONTRADICTED
    assert ctx.grounding_verdict != GroundingVerdict.SUPPORTED


def test_negative_gate_b_semantic_review_required_never_certainty():
    """
    Gate B: SEMANTIC_REVIEW_REQUIRED must NEVER be treated as factual certainty.
    is_calibrated must remain False and confidence cannot be treated as 1.0 certainty.
    """
    claim = ClaimItem(
        id="c_002",
        text="Criminalidade caiu 20% no Brasil",
        normalized_claim="Criminalidade caiu 20% no Brasil",
        claim_type=ClaimType.STATISTICAL,
        segment_ids=[12]
    )
    eval_item = GroundingEvaluation(
        claim_id="c_002",
        verdict=GroundingVerdict.SEMANTIC_REVIEW_REQUIRED,
        confidence=0.7,
        provenance_valid=True,
        is_calibrated=False,
        reason="Divergência de escopo geográfico: dado era do Acre, não do Brasil."
    )
    adapter = RiskFactualContextAdapter(claims=[claim], grounding_evaluations=[eval_item])
    ctx = adapter.contexts_by_claim_id["c_002"]

    assert ctx.grounding_verdict == GroundingVerdict.SEMANTIC_REVIEW_REQUIRED
    assert ctx.is_calibrated is False


def test_negative_gate_c_attributed_allegation_never_direct_fact():
    """
    Gate C: Acusação atribuída a terceiros NÃO constitui suporte factual de crime consumado,
    e NÃO infla autonomamente para LEGAL_REVIEW HIGH sem critérios legais estritos (alvo identificável no mundo real).
    """
    claim = ClaimItem(
        id="c_003",
        text="Segundo a reportagem, empresa é investigada por suposta fraude",
        normalized_claim="Empresa é investigada por suposta fraude",
        claim_type=ClaimType.ATTRIBUTED,
        attribution="reportagem",
        segment_ids=[4]
    )
    eval_item = GroundingEvaluation(
        claim_id="c_003",
        verdict=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
        confidence=0.5,
        provenance_valid=True,
        reason="Mera citação de reportagem sem denúncia formal ou condenação judicial."
    )
    adapter = RiskFactualContextAdapter(claims=[claim], grounding_evaluations=[eval_item])

    segment = {
        "id": 4,
        "start_time": 10.0,
        "end_time": 15.0,
        "transcript": "Segundo a reportagem, a empresa é investigada por suposta fraude."
    }
    engine = RiskEngineV2()
    assessment = engine.assess_segment(segment, factual_adapter=adapter)

    # Without identifiable named real-world entity, cannot force LEGAL_REVIEW HIGH
    assert not assessment.legal_review_required
    assert assessment.target.target_type not in (TargetType.PUBLIC_PERSON, TargetType.PRIVATE_PERSON)


def test_negative_gate_d_conditional_evidence_not_contradiction():
    """
    Gate D: Hipóteses e evidências condicionais ('Se subir 15%...') não contradizem afirmações de fato consumado.
    """
    claim = ClaimItem(
        id="c_004",
        text="A taxa Selic subiu para 15% ao ano",
        normalized_claim="A taxa Selic subiu para 15% ao ano",
        claim_type=ClaimType.STATISTICAL,
        segment_ids=[20]
    )
    eval_item = GroundingEvaluation(
        claim_id="c_004",
        verdict=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
        confidence=0.5,
        provenance_valid=True,
        adjudication=EvidenceRelation(
            relation=EntailmentRelation.IRRELEVANT,
            adjudication_mode="DETERMINISTIC_HEURISTIC",
            is_calibrated=False,
            confidence=0.5
        ),
        reason="Evidência condicional ('caso a Selic suba') não refuta nem comprova a consumação do fato."
    )
    adapter = RiskFactualContextAdapter(claims=[claim], grounding_evaluations=[eval_item])
    ctx = adapter.contexts_by_claim_id["c_004"]

    assert ctx.grounding_verdict == GroundingVerdict.NOT_ENOUGH_EVIDENCE
    assert ctx.grounding_verdict != GroundingVerdict.CONTRADICTED


def test_negative_gate_e_staleness_invalidation(tmp_path):
    """
    Gate E: Invalidação de artefatos em cascata.
    Se grounding_results se torna STALE, risk_assessment deve ser avaliado como STALE pelo ArtifactRegistry.
    """
    job_dir = tmp_path / "job_staleness"
    analysis_dir = job_dir / "analysis"
    analysis_dir.mkdir(parents=True)

    # Create dummy files
    transcript_file = analysis_dir / "transcript.json"
    transcript_file.write_text("[]", encoding="utf-8")
    claims_file = analysis_dir / "claims.json"
    claims_file.write_text("{}", encoding="utf-8")
    grounding_file = analysis_dir / "grounding_results.json"
    grounding_file.write_text("{}", encoding="utf-8")
    risk_file = analysis_dir / "risk_1c_shadow.json"
    risk_file.write_text("{}", encoding="utf-8")

    reg = ArtifactRegistry(job_dir)
    reg.artifacts["transcript"] = ArtifactEnvelope(
        artifact_id="transcript",
        artifact_type=ArtifactType.TRANSCRIPT,
        schema_version="1.0.0",
        engine_name="WhisperTranscriber",
        engine_version="1.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(transcript_file),
        relative_path="analysis/transcript.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[]
    )
    reg.artifacts["claims"] = ArtifactEnvelope(
        artifact_id="claims",
        artifact_type=ArtifactType.CLAIMS,
        schema_version="2.0.0",
        engine_name="ClaimLedgerManager",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(claims_file),
        relative_path="analysis/claims.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[InputArtifactRef(
            artifact_id="transcript",
            artifact_type="TRANSCRIPT",
            content_hash=reg.artifacts["transcript"].content_hash
        )]
    )
    reg.artifacts["grounding_results"] = ArtifactEnvelope(
        artifact_id="grounding_results",
        artifact_type=ArtifactType.GROUNDING_RESULTS,
        schema_version="2.0.0",
        engine_name="GroundingJudge",
        engine_version="2.0.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(grounding_file),
        relative_path="analysis/grounding_results.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[InputArtifactRef(
            artifact_id="claims",
            artifact_type="CLAIMS",
            content_hash=reg.artifacts["claims"].content_hash
        )]
    )
    reg.artifacts["risk_assessment"] = ArtifactEnvelope(
        artifact_id="risk_assessment",
        artifact_type=ArtifactType.RISK_ASSESSMENT,
        schema_version="2.1.0",
        engine_name="RiskEngineV2",
        engine_version="2.1.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        content_hash=compute_file_sha256(risk_file),
        relative_path="analysis/risk_1c_shadow.json",
        provenance_mode=ProvenanceMode.REAL,
        inputs=[
            InputArtifactRef(
                artifact_id="claims",
                artifact_type="CLAIMS",
                content_hash=reg.artifacts["claims"].content_hash
            ),
            InputArtifactRef(
                artifact_id="grounding_results",
                artifact_type="GROUNDING_RESULTS",
                content_hash=reg.artifacts["grounding_results"].content_hash
            )
        ]
    )
    reg.save()

    # Initial state: all CURRENT
    assert reg.evaluate_status("risk_assessment") == ArtifactStatus.CURRENT

    # Modify grounding_file on disk -> invalidates hash
    grounding_file.write_text('{"modified": true}', encoding="utf-8")
    assert reg.evaluate_status("grounding_results") == ArtifactStatus.STALE
    # Cascade: risk_assessment must also become STALE
    assert reg.evaluate_status("risk_assessment") == ArtifactStatus.STALE


def test_negative_gate_f_unverified_provenance_cannot_produce_certainty():
    """
    Gate F: Se provenance_valid=False, o veredito SUPPORTED é forçado para UNVERIFIED_PROVENANCE.
    """
    claim = ClaimItem(
        id="c_006",
        text="Dado sem procedência arquivística",
        normalized_claim="Dado sem procedência arquivística",
        claim_type=ClaimType.STATISTICAL,
        segment_ids=[30]
    )
    eval_item = GroundingEvaluation(
        claim_id="c_006",
        verdict=GroundingVerdict.SUPPORTED,
        confidence=0.9,
        provenance_valid=False,  # INVALID PROVENANCE
        reason="Tentativa de suporte sem snapshot SHA-256."
    )
    adapter = RiskFactualContextAdapter(claims=[claim], grounding_evaluations=[eval_item])
    ctx = adapter.contexts_by_claim_id["c_006"]

    assert ctx.grounding_verdict == GroundingVerdict.UNVERIFIED_PROVENANCE
    assert ctx.grounding_verdict != GroundingVerdict.SUPPORTED


# ==============================================================================
# 2. HIERARCHICAL CLAIM LINKING & AMBIGUITY TESTS
# ==============================================================================

def test_claim_linking_hierarchy_temporal_distance_rejection():
    """
    A claim with timestamps [555.0s, 557.0s] must NOT link to segment at [5.0s, 10.0s],
    even if segment_id was coincidentally recorded as 3.
    """
    claim = ClaimItem(
        id="c_ponzi",
        text="Basicamente um esquema Ponzi",
        normalized_claim="Banco Master funcionava como esquema Ponzi",
        claim_type=ClaimType.ALLEGATION,
        start_time=555.0,
        end_time=557.0,
        segment_ids=[3]
    )
    adapter = RiskFactualContextAdapter(claims=[claim], grounding_evaluations=[])

    early_segment = {
        "id": 3,
        "start_time": 5.0,
        "end_time": 9.0,
        "transcript": "Olá a todos, bem-vindos ao canal."
    }
    ctx, conf, amb = adapter.link_segment(early_segment)
    # Must reject due to temporal distance (> 500s)
    assert ctx is None


def test_claim_linking_multi_claim_collision_ambiguous_link():
    """
    When multiple claims match a segment at the same hierarchy level,
    returns AMBIGUOUS_CLAIM_LINK with confidence 0.50.
    """
    c1 = ClaimItem(
        id="c_stat_1",
        text="O índice subiu 15% em janeiro",
        normalized_claim="O índice subiu 15% em janeiro",
        claim_type=ClaimType.STATISTICAL,
        segment_ids=[50],
        start_time=100.0,
        end_time=105.0
    )
    c2 = ClaimItem(
        id="c_stat_2",
        text="A inflação acumulou 15% no período",
        normalized_claim="A inflação acumulou 15% no período",
        claim_type=ClaimType.STATISTICAL,
        segment_ids=[50],
        start_time=100.0,
        end_time=105.0
    )
    adapter = RiskFactualContextAdapter(claims=[c1, c2], grounding_evaluations=[])

    segment = {
        "id": 50,
        "start_time": 100.0,
        "end_time": 105.0,
        "transcript": "O índice subiu 15% em janeiro e acumulou 15% no período."
    }
    ctx, conf, amb = adapter.link_segment(segment)
    assert ctx is None
    assert amb == AmbiguityStatus.AMBIGUOUS_CLAIM_LINK
    assert conf == 0.50


def test_claim_linking_entity_conflict_blocking():
    """
    Target with RPPS entity must NOT match claim belonging to FGC.
    """
    claim = ClaimItem(
        id="c_fgc",
        text="O FGC garante depósitos até 250 mil",
        normalized_claim="FGC garante depósitos até 250 mil",
        claim_type=ClaimType.STATISTICAL,
        segment_ids=[60],
        entities=["FGC"]
    )
    adapter = RiskFactualContextAdapter(claims=[claim], grounding_evaluations=[])

    target = TargetInfo(
        target_text="RPPS",
        target_type=TargetType.INSTITUTION,
        is_identifiable=True,
        is_real_world_entity=True,
        pronoun_antecedent="Fundo Previdenciário Municipal"
    )
    segment = {
        "id": 60,
        "start_time": 200.0,
        "end_time": 205.0,
        "transcript": "O fundo previdenciário municipal não possui cobertura."
    }
    ctx, conf, amb = adapter.link_segment(segment, target=target)
    # Entity conflict blocks association
    assert ctx is None


# ==============================================================================
# 3. BASELINE PATH IDENTITY & PROVENANCE POPULATION
# ==============================================================================

def test_baseline_path_identity_when_factual_adapter_none():
    """
    When factual_adapter is None, assess_segment produces identical baseline output
    with grounding_status = N/A and default baseline confidence.
    """
    engine = RiskEngineV2()
    segment = {
        "id": 1,
        "start_time": 10.0,
        "end_time": 15.0,
        "transcript": "Dado de 45 % registrado pela pesquisa."
    }
    assessment = engine.assess_segment(segment, factual_adapter=None)

    assert assessment.grounding_status is None
    assert assessment.grounding_confidence == 0.5
    assert len(assessment.flags) > 0
    assert assessment.flags[0].factual_context_mode is None


def test_grounded_mode_populates_provenance_metadata():
    """
    In grounded mode, Flag and ContextualRiskAssessment carry all grounding provenance fields:
    grounding_artifact_id, grounding_verdict, adjudication_mode, evidence_chunk_ids, provenance_valid.
    """
    claim = ClaimItem(
        id="c_prov",
        text="A Selic fechou em 10,75%",
        normalized_claim="A Selic fechou em 10,75%",
        claim_type=ClaimType.STATISTICAL,
        segment_ids=[70],
        start_time=300.0,
        end_time=305.0
    )
    eval_item = GroundingEvaluation(
        claim_id="c_prov",
        verdict=GroundingVerdict.CONTRADICTED,
        confidence=0.95,
        provenance_valid=True,
        source_id="src_copom_ata",
        evidence_chunk_ids=["src_copom_ata_ch_1"],
        reason="Ata do Copom fixa a taxa em 11,25%.",
        adjudication=EvidenceRelation(
            relation=EntailmentRelation.CONTRADICTS,
            adjudication_mode="DETERMINISTIC_HEURISTIC",
            confidence=0.95
        )
    )
    adapter = RiskFactualContextAdapter(claims=[claim], grounding_evaluations=[eval_item])
    engine = RiskEngineV2()

    segment = {
        "id": 70,
        "start_time": 300.0,
        "end_time": 305.0,
        "transcript": "A taxa Selic fechou em 10,75% de acordo com dados."
    }
    assessment = engine.assess_segment(segment, factual_adapter=adapter)

    assert assessment.grounding_status == "CONTRADICTED"
    assert assessment.grounding_confidence >= 0.90

    fact_flags = [f for f in assessment.flags if f.category == SegmentCategory.FACT_CHECK]
    assert len(fact_flags) > 0
    f = fact_flags[0]
    assert f.grounding_verdict == "CONTRADICTED"
    assert f.adjudication_mode == "DETERMINISTIC_HEURISTIC"
    assert f.evidence_chunk_ids == ["src_copom_ata_ch_1"]
    assert f.provenance_valid is True
    assert f.factual_context_mode == "DETERMINISTIC_CONSERVATIVE"


# ==============================================================================
# 5. FASE 1C.1 REGRESSION TESTS: REAL PROVENANCE & DAG SAFETY
# ==============================================================================

def test_manual_grounding_evaluation_prohibited_in_real_shadow_runner():
    """
    Regression Test 1: scripts/run_risk_1c_real_shadow.py must NEVER hardcode
    manual GroundingEvaluation(...) constructors. All evaluations must emerge
    from GroundingJudge.evaluate_claim.
    """
    runner_path = Path("scripts/run_risk_1c_real_shadow.py")
    assert runner_path.exists()
    content = runner_path.read_text(encoding="utf-8")
    
    # Assert no manual instantiation of GroundingEvaluation(verdict=...) in runner
    import re
    manual_constructors = re.findall(r"GroundingEvaluation\s*\(\s*[^)]*verdict\s*=", content)
    assert len(manual_constructors) == 0, f"Found prohibited manual GroundingEvaluation constructors: {manual_constructors}"


def test_missing_real_grounding_yields_no_real_factual_input(tmp_path):
    """
    Regression Test 2: If a job lacks real grounding results, RiskFactualContextAdapter
    sets factual_context_mode='UNAVAILABLE' and does NOT fabricate verdicts.
    """
    job_dir = tmp_path / "job_no_grounding"
    job_dir.mkdir(parents=True)
    analysis_dir = job_dir / "analysis"
    analysis_dir.mkdir(parents=True)
    
    # Only claims.json, NO grounding_results.json
    claims = [
        ClaimItem(
            id="c_unbacked",
            text="Dado sem pesquisa documental prévia",
            normalized_claim="Dado sem pesquisa documental prévia",
            claim_type=ClaimType.STATISTICAL,
            segment_ids=[1]
        )
    ]
    with open(analysis_dir / "claims.json", "w", encoding="utf-8") as f:
        json.dump({"claims": [c.model_dump(mode="json") for c in claims]}, f)

    adapter = RiskFactualContextAdapter.from_job(job_dir)
    assert len(adapter.grounding_evaluations) == 0
    
    ctx = adapter.contexts_by_claim_id["c_unbacked"]
    assert ctx.grounding_verdict == GroundingVerdict.NOT_ENOUGH_EVIDENCE
    assert ctx.adjudication_mode == "UNAVAILABLE"
    assert ctx.provenance_valid is False


def test_synthetic_grounding_cannot_produce_real_shadow_artifact(tmp_path):
    """
    Regression Test 3: If grounding_results has provenance_mode=SYNTHETIC,
    the resulting shadow artifact registered in ArtifactRegistry must be SYNTHETIC,
    NEVER REAL.
    """
    job_dir = tmp_path / "job_synthetic"
    job_dir.mkdir(parents=True)
    reg = ArtifactRegistry(job_dir)

    # Register transcript as SYNTHETIC
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="transcript",
        artifact_type=ArtifactType.TRANSCRIPT,
        schema_version="1.0.0",
        engine_name="WhisperTranscriber",
        engine_version="1.0.0",
        generated_at="",
        content_hash="hash_tx",
        relative_path="transcript/transcript.json",
        provenance_mode=ProvenanceMode.SYNTHETIC
    ))

    # Register claims as SYNTHETIC
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="claims",
        artifact_type=ArtifactType.CLAIMS,
        schema_version="2.0.0",
        engine_name="ClaimLedgerManager",
        engine_version="2.0.0",
        generated_at="",
        content_hash="hash_c",
        relative_path="analysis/claims.json",
        provenance_mode=ProvenanceMode.SYNTHETIC
    ))

    # Register grounding_results as SYNTHETIC
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="grounding_results",
        artifact_type=ArtifactType.GROUNDING_RESULTS,
        schema_version="2.0.0",
        engine_name="GroundingJudge",
        engine_version="2.0.0",
        generated_at="",
        content_hash="hash_gr",
        relative_path="analysis/grounding_results.json",
        provenance_mode=ProvenanceMode.SYNTHETIC
    ))

    engine = RiskEngineV2()
    engine.save_risk_assessment_with_envelope(
        job_dir=job_dir,
        shadow_results={"summary": {}, "deltas": []},
        grounded=True,
        is_shadow=True,
        output_filename="risk_1c_real_shadow.json"
    )

    reg.load()
    shadow_env = reg.artifacts.get("risk_shadow_assessment")
    assert shadow_env is not None
    assert shadow_env.provenance_mode == ProvenanceMode.SYNTHETIC
    assert shadow_env.provenance_mode != ProvenanceMode.REAL
    assert shadow_env.artifact_type == ArtifactType.RISK_SHADOW_ASSESSMENT


def test_legacy_claims_not_promoted_to_current(tmp_path):
    """
    Regression Test 4: Files existing on disk with obsolete schema or missing provenance
    are evaluated as LEGACY or UNKNOWN_PROVENANCE, and NEVER promoted to CURRENT.
    """
    job_dir = tmp_path / "job_legacy"
    job_dir.mkdir(parents=True)
    reg = ArtifactRegistry(job_dir)

    # Register a legacy claim envelope
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="claims",
        artifact_type=ArtifactType.CLAIMS,
        schema_version="1.0.0",
        engine_name="ClaimLedger",
        engine_version="1.0.0",
        generated_at="",
        content_hash="old_hash",
        relative_path="analysis/claims.json",
        provenance_mode=ProvenanceMode.LEGACY
    ))

    status = reg.evaluate_status("claims")
    assert status == ArtifactStatus.LEGACY
    assert status != ArtifactStatus.CURRENT


def test_provenance_mode_preserved_downstream(tmp_path):
    """
    Regression Test 5: ProvenanceMode (REAL, SYNTHETIC, UNKNOWN) is strictly
    propagated downstream without leakage or false elevation.
    """
    job_dir = tmp_path / "job_prov_chain"
    job_dir.mkdir(parents=True)
    reg = ArtifactRegistry(job_dir)

    # All inputs REAL
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="transcript",
        artifact_type=ArtifactType.TRANSCRIPT,
        schema_version="1.0.0",
        engine_name="WhisperTranscriber",
        engine_version="1.0.0",
        generated_at="",
        content_hash="hash_tx",
        relative_path="transcript/transcript.json",
        provenance_mode=ProvenanceMode.REAL
    ))
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="claims",
        artifact_type=ArtifactType.CLAIMS,
        schema_version="2.0.0",
        engine_name="ClaimLedgerManager",
        engine_version="2.0.0",
        generated_at="",
        content_hash="hash_c",
        relative_path="analysis/claims.json",
        provenance_mode=ProvenanceMode.REAL
    ))
    reg.register_artifact(ArtifactEnvelope(
        artifact_id="grounding_results",
        artifact_type=ArtifactType.GROUNDING_RESULTS,
        schema_version="2.0.0",
        engine_name="GroundingJudge",
        engine_version="2.0.0",
        generated_at="",
        content_hash="hash_gr",
        relative_path="analysis/grounding_results.json",
        provenance_mode=ProvenanceMode.REAL
    ))

    engine = RiskEngineV2()
    engine.save_risk_assessment_with_envelope(
        job_dir=job_dir,
        shadow_results={"summary": {}, "deltas": []},
        grounded=True,
        is_shadow=True,
        output_filename="risk_1c_real_shadow.json"
    )

    reg.load()
    shadow_env = reg.artifacts.get("risk_shadow_assessment")
    assert shadow_env.provenance_mode == ProvenanceMode.REAL
