import pytest

from video_editor.title.atom_provenance import TitleAtomProvenanceAnalyzer, normalize_number_str
from video_editor.title.schema import (
    TitleCandidate, FactualAtomType, FactualSafetyStatus, RewriteMetrics
)
from video_editor.title.evaluator import TitleEvaluator
from video_editor.title.implication_analyzer import FactualImplicationAnalyzer
from video_editor.title.safety_gate import FactualSafetyGate
from video_editor.grounding.schema import ClaimItem, VerificationStatus, ClaimType
from video_editor.brain.schema import VideoContextDoc, ThesisAssertion


def test_normalize_number_str():
    assert normalize_number_str("0,6%") == "0.6%"
    assert normalize_number_str("0,60%") == "0.6%"
    assert normalize_number_str("0.600%") == "0.6%"
    assert normalize_number_str("140%") == "140%"
    assert normalize_number_str("15 %") == "15%"
    assert normalize_number_str("40") == "40"
    assert normalize_number_str(" 10 % ") == "10%"


def test_extract_factual_atoms():
    analyzer = TitleAtomProvenanceAnalyzer()
    title = "Daniel Vorcaro Comprou Meio Brasil em 1980 com Taxa a 15% e 40 Anos Sem Crescer"
    atoms = analyzer.extract_factual_atoms(title)

    types = {a.atom_type for a in atoms}
    assert FactualAtomType.PERCENTAGE in types
    assert FactualAtomType.DATE_YEAR in types
    assert FactualAtomType.DURATION_AGE in types
    assert FactualAtomType.NAMED_ENTITY in types


def test_untraceable_atom_flagged():
    analyzer = TitleAtomProvenanceAnalyzer()
    evaluator = TitleEvaluator()

    cand = TitleCandidate(title="A Taxa Chegou a 15% na Produção", raw_title="A Taxa Chegou a 15% na Produção")

    # Job inputs for Produtividade: has NO '15%' anywhere!
    job_inputs = {
        "claims": [
            ClaimItem(
                id="c_prod_1",
                text="Produtividade brasileira está estagnada desde 1980",
                normalized_claim="Produtividade brasileira está estagnada desde 1980",
                claim_type=ClaimType.FACTUAL,
                quantities=["1980", "40 anos"],
                verification_status=VerificationStatus.SUPPORTED
            )
        ],
        "video_context": None,
        "grounding_results": [],
        "transcript": "desde 1980 o brasil não cresce em produtividade trabalhamos 40 anos"
    }

    evaluated = evaluator.evaluate_candidate(cand, job_inputs=job_inputs, job_id="job_prod")

    assert evaluated.has_untraceable_atoms is True
    assert any("15%" in a for a in evaluated.untraceable_atoms)
    assert evaluated.safety_status == FactualSafetyStatus.REWRITE_REQUIRED
    assert evaluated.grounding_status == "UNTRACEABLE_FACTUAL_ATOM"


def test_zero_six_percent_case_rejected_despite_metaphor():
    evaluator = TitleEvaluator()

    cand = TitleCandidate(
        title="0,6% do Sistema. 100% da Confusão.",
        raw_title="0,6% do Sistema. 100% da Confusão.",
        angle="CONTRADIÇÃO",
        concept="Dado oficial x confusão"
    )

    # Banco Master claim: 0,60% has verdict NOT_ENOUGH_EVIDENCE
    claims = [
        ClaimItem(
            id="c_002",
            text="Banco Master representava 0,60% dos depósitos do sistema financeiro.",
            normalized_claim="Banco Master representava 0,60% dos depósitos do sistema financeiro.",
            claim_type=ClaimType.FACTUAL,
            quantities=["0,60%"],
            verification_status=VerificationStatus.NOT_ENOUGH_EVIDENCE
        )
    ]
    job_inputs = {
        "claims": claims,
        "video_context": None,
        "grounding_results": [],
        "transcript": "o banco master tinha 0,6% do sistema"
    }

    evaluated = evaluator.evaluate_candidate(cand, claims=claims, job_inputs=job_inputs, job_id="job_master")

    # Invariant: 0,6% cannot be granted SAFE when underlying claim is NOT_ENOUGH_EVIDENCE
    assert evaluated.safety_status == FactualSafetyStatus.REWRITE_REQUIRED
    assert "0,6%" in evaluated.problematic_premise
    assert "NOT_ENOUGH_EVIDENCE" in evaluated.problematic_premise


def test_question_presupposition_with_contradicted_number():
    evaluator = TitleEvaluator()

    cand = TitleCandidate(
        title="Por Que o Mercado Temia a Taxa a 15%?",
        raw_title="Por Que o Mercado Temia a Taxa a 15%?"
    )

    claims = [
        ClaimItem(
            id="c_selic",
            text="A taxa Selic subiu para 15% no período.",
            normalized_claim="A taxa Selic subiu para 15% no período.",
            claim_type=ClaimType.FACTUAL,
            quantities=["15%"],
            verification_status=VerificationStatus.CONTRADICTED
        )
    ]
    job_inputs = {
        "claims": claims,
        "video_context": None,
        "grounding_results": [],
        "transcript": "o mercado temia a taxa"
    }

    evaluated = evaluator.evaluate_candidate(cand, claims=claims, job_inputs=job_inputs, job_id="job_selic")

    # Invariant: Presupposition of a contradicted rate must be flagged
    assert evaluated.safety_status == FactualSafetyStatus.REWRITE_REQUIRED


def test_rewrite_metrics_mathematical_identities():
    evaluator = TitleEvaluator()

    candidates = [
        TitleCandidate(title="A Produtividade Brasileira Teria Sido Demitida", raw_title="A"),
        TitleCandidate(title="Por Que o Brasil Parou de Produzir em 1980?", raw_title="B"),
        TitleCandidate(title="Trabalhamos Mais e Produzimos Menos", raw_title="C"),
        TitleCandidate(title="O Dado Que Prova Que Todo Mundo Está Errado", raw_title="D"),  # REWRITE_REQUIRED
        TitleCandidate(title="A Fraude da Economia Brasileira", raw_title="E"),  # REWRITE_REQUIRED
        TitleCandidate(title="2026-09-26 21-22-22 OBS Camera Code", raw_title="F")  # BLOCKED (OBS technical leak)
    ]

    claims = [
        ClaimItem(
            id="c_1",
            text="Produtividade brasileira parada desde 1980",
            normalized_claim="Produtividade brasileira parada desde 1980",
            claim_type=ClaimType.FACTUAL,
            quantities=["1980"],
            verification_status=VerificationStatus.SUPPORTED
        )
    ]
    job_inputs = {
        "claims": claims,
        "video_context": None,
        "grounding_results": [],
        "transcript": "produtividade brasileira parada desde 1980"
    }

    accepted = evaluator.filter_batch(
        candidates,
        source_filename="video_test.mp4",
        claims=claims,
        job_inputs=job_inputs,
        job_id="job_metrics_test"
    )

    metrics = evaluator.last_rewrite_metrics
    assert metrics is not None

    # Mathematical Identity 1:
    assert metrics.raw_candidates == metrics.original_safe + metrics.rewrite_required + metrics.blocked_without_rewrite

    # Mathematical Identity 2:
    assert metrics.rewrites_generated == metrics.rewrites_safe + metrics.rewrites_rejected

    # Mathematical Identity 3:
    assert metrics.final_tournament_pool == metrics.original_safe + metrics.rewrites_safe

    # Assert tournament pool matches accepted length:
    assert len(accepted) == metrics.final_tournament_pool
