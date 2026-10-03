import pytest
from video_editor.risk.engine import RiskEngineV2
from video_editor.risk.schema import DiscourseType, TargetType, AssertionType, AmbiguityStatus
from video_editor.analyzer.base import SegmentCategory, RiskLevel
from video_editor.grounding.schema import ClaimItem, ClaimType, VerificationStatus

@pytest.fixture
def risk_engine():
    return RiskEngineV2()

def test_regression_case_a_generic_hypothetical_no_legal_review(risk_engine):
    """
    CASO A:
    'eu acho que você quer comprar aqui e me dá um golpe'
    Contexto: exemplo genérico de uma transação.
    Esperado:
    discourse_type = EXAMPLE / HYPOTHETICAL
    target = GENERIC / NONE
    assertion = HYPOTHETICAL
    LEGAL_REVIEW = NONE
    """
    seg = {
        "id": 1,
        "start_time": 10.0,
        "end_time": 14.0,
        "transcript": "eu acho que você quer comprar aqui e me dá um golpe"
    }
    context_window = {
        "previous_1": "imagina uma transação numa loja qualquer",
        "current": seg["transcript"]
    }
    assessment = risk_engine.assess_segment(seg, context_window=context_window)

    assert assessment.discourse_type in [DiscourseType.EXAMPLE, DiscourseType.HYPOTHETICAL]
    assert assessment.target.target_type in [TargetType.GENERIC, TargetType.NONE]
    assert assessment.target.is_identifiable is False
    assert assessment.assertion_type == AssertionType.HYPOTHETICAL
    assert assessment.legal_review_required is False
    legal_flags = [f for f in assessment.flags if f.category == SegmentCategory.LEGAL_REVIEW]
    assert len(legal_flags) == 0  # PALAVRA 'GOLPE' ISOLADA NUNCA GERA LEGAL_REVIEW!

def test_regression_case_b_group_statistical_claim_fact_check_not_legal(risk_engine):
    """
    CASO B:
    '8 em cada 10 brasileiros sofreram tentativas de golpes digitais'
    Esperado:
    discourse_type = STATISTICAL_CLAIM
    target = GROUP_GENERIC
    FACT_CHECK = YES
    LEGAL_REVIEW = NONE
    """
    seg = {
        "id": 2,
        "start_time": 20.0,
        "end_time": 25.0,
        "transcript": "8 em cada 10 brasileiros sofreram tentativas de golpes digitais"
    }
    assessment = risk_engine.assess_segment(seg, context_window={"current": seg["transcript"]})

    assert assessment.discourse_type == DiscourseType.STATISTICAL_CLAIM
    assert assessment.target.target_type == TargetType.GROUP_GENERIC
    assert assessment.target.is_identifiable is False
    assert assessment.legal_review_required is False
    assert assessment.fact_check_required is True

    legal_flags = [f for f in assessment.flags if f.category == SegmentCategory.LEGAL_REVIEW]
    fact_flags = [f for f in assessment.flags if f.category == SegmentCategory.FACT_CHECK]

    assert len(legal_flags) == 0
    assert len(fact_flags) == 1
    assert "8 em cada 10" in fact_flags[0].reason

def test_regression_case_c_identifiable_target_allegation_legal_review_high(risk_engine):
    """
    CASO C:
    'Fulano aplicou um golpe nos clientes'
    Esperado:
    discourse_type = ALLEGATION
    target = identifiable real-world entity
    assertion = ASSERTED_AS_FACT ou ALLEGED
    LEGAL_REVIEW = HIGH
    grounding deve ser consultado.
    """
    seg = {
        "id": 3,
        "start_time": 30.0,
        "end_time": 35.0,
        "transcript": "Fulano aplicou um golpe nos clientes"
    }
    assessment = risk_engine.assess_segment(seg, context_window={"current": seg["transcript"]})

    assert assessment.discourse_type == DiscourseType.ALLEGATION
    assert assessment.target.is_identifiable is True
    assert assessment.target.is_real_world_entity is True
    assert assessment.target.target_text == "Fulano"
    assert assessment.assertion_type in [AssertionType.ASSERTED_AS_FACT, AssertionType.ALLEGED]
    assert assessment.legal_review_required is True
    assert assessment.legal_risk_level == RiskLevel.HIGH

    legal_flags = [f for f in assessment.flags if f.category == SegmentCategory.LEGAL_REVIEW]
    assert len(legal_flags) == 1
    assert legal_flags[0].risk_level == RiskLevel.HIGH
    assert "palavra 'golpe' detectada" not in legal_flags[0].reason.lower()
    assert "TIPO: ALLEGATION" in legal_flags[0].reason
    assert "ALVO: Fulano" in legal_flags[0].reason

def test_regression_case_d_attributed_claim_moderate_legal_and_fact_check(risk_engine):
    """
    CASO D:
    'Segundo a Polícia Federal, Fulano é investigado por fraude'
    Esperado:
    discourse_type = ATTRIBUTED_CLAIM
    target = identifiable
    source_required = YES
    FACT_CHECK = YES
    LEGAL_REVIEW contextual/moderado.
    Nunca transformar: 'investigado' em 'culpado' ou 'condenado'.
    """
    seg = {
        "id": 4,
        "start_time": 40.0,
        "end_time": 46.0,
        "transcript": "Segundo a Polícia Federal, Fulano é investigado por fraude"
    }
    assessment = risk_engine.assess_segment(seg, context_window={"current": seg["transcript"]})

    assert assessment.discourse_type == DiscourseType.ATTRIBUTED_CLAIM
    assert assessment.target.is_identifiable is True
    assert assessment.assertion_type == AssertionType.ATTRIBUTED
    assert assessment.legal_review_required is True
    assert assessment.fact_check_required is True
    assert assessment.legal_risk_level in [RiskLevel.LOW, RiskLevel.MEDIUM]

    legal_flags = [f for f in assessment.flags if f.category == SegmentCategory.LEGAL_REVIEW]
    fact_flags = [f for f in assessment.flags if f.category == SegmentCategory.FACT_CHECK]

    assert len(legal_flags) == 1
    assert len(fact_flags) == 1
    # Ensure reason respects official attribution and never transforms into condemnation
    assert "investigação" in legal_flags[0].reason.lower() or "inquérito" in legal_flags[0].reason.lower()
    assert "condenação" not in legal_flags[0].reason.lower()

def test_grounding_integration_supported_vs_contradicted(risk_engine):
    """
    Validates ClaimLedger grounding interaction:
    - CONTRADICTED: triggers strong HIGH flag
    - SUPPORTED: reduces factual uncertainty, without declaring legally safe
    """
    claim_contra = ClaimItem(
        id="c_contra",
        text="Ele é dinheiro público",
        normalized_claim="FGC utiliza verba pública",
        start_time=50.0, end_time=52.0, speaker="Narrador",
        claim_type=ClaimType.FINANCIAL, entities=["FGC"],
        source_required=True, risk_level=RiskLevel.HIGH,
        verification_status=VerificationStatus.CONTRADICTED,
        grounding_notes="O FGC é entidade privada sem verba pública."
    )

    seg_contra = {
        "id": 5,
        "start_time": 50.0,
        "end_time": 52.0,
        "transcript": "Ele é dinheiro público"
    }

    assessment = risk_engine.assess_segment(
        seg_contra,
        context_window={"current": seg_contra["transcript"]},
        claims=[claim_contra]
    )

    assert assessment.fact_check_required is True
    assert assessment.fact_check_risk_level == RiskLevel.HIGH
    fact_flags = [f for f in assessment.flags if f.category == SegmentCategory.FACT_CHECK]
    assert len(fact_flags) == 1
    assert "CONTRADICTED" in fact_flags[0].reason

def test_context_window_suppresses_example_across_adjacent_segments(risk_engine):
    """
    Validates that a scenario setup in previous segment protects next segment:
    Segment 1: "Vamos supor um exemplo prático aqui:"
    Segment 2: "Você compra a mercadoria e depois me aplica um golpe."
    """
    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 3.0, "transcript": "Vamos supor um exemplo prático aqui:"},
        {"id": 2, "start_time": 3.0, "end_time": 6.0, "transcript": "Você compra a mercadoria e depois me aplica um golpe."}
    ]

    all_flags = risk_engine.analyze_all_segments(segments)
    legal_flags = [f for f in all_flags if f.category == SegmentCategory.LEGAL_REVIEW]
    # No legal review because segment 2 is inside the example started in segment 1!
    assert len(legal_flags) == 0

def test_regression_case_segment_176_coreference_prevents_false_contradicted(risk_engine):
    """
    REGRESSÃO SEGMENTO #176:
    'E o fundo previdenciário que eu acabei de falar, que é o RPPS Ele é dinheiro público'
    O claim no ClaimLedger afirma 'FGC utiliza verba pública' (CONTRADICTED).
    Esperado:
    - O pronome 'Ele' tem como antecedente 'RPPS' / 'fundo previdenciário', e NÃO FGC.
    - Conflito de entidade detectado (RPPS != FGC).
    - ambiguity_status = ENTITY_AMBIGUOUS.
    - NÃO declarar CONTRADICTED automaticamente!
    """
    claim_fgc = ClaimItem(
        id="claim_6",
        text="Ele é dinheiro público",
        normalized_claim="FGC utiliza verba e recursos públicos governamentais",
        start_time=1646.19,
        end_time=1647.41,
        segment_ids=[6],
        entities=["FGC", "Governo"],
        claim_type=ClaimType.FINANCIAL,
        source_required=True,
        verification_status=VerificationStatus.CONTRADICTED,
        grounding_notes="O FGC é associação civil privada mantida por bancos associados, e não dinheiro público."
    )

    seg_176 = {
        "id": 176,
        "start_time": 1641.59,
        "end_time": 1656.01,
        "transcript": "E o fundo previdenciário que eu acabei de falar, que é o RPPS Ele é dinheiro público Previdenciário que foi exposto diretamente no Banco Máster Ou seja, quem pagou isso aí foi a tua vó"
    }

    assessment = risk_engine.assess_segment(
        seg_176,
        context_window={"current": seg_176["transcript"]},
        claims=[claim_fgc]
    )

    # Coreference resolution verification
    assert assessment.target.current_entity in ["RPPS", "Fundo Previdenciário"]
    assert assessment.target.pronoun_antecedent == "RPPS"
    assert "RPPS" in assessment.target.candidate_antecedents

    # Ambiguity check
    assert assessment.ambiguity_status == AmbiguityStatus.ENTITY_AMBIGUOUS

    # Must NOT declare CONTRADICTED for FGC!
    contradicted_flags = [
        f for f in assessment.flags
        if f.category == SegmentCategory.FACT_CHECK and f.risk_level == RiskLevel.HIGH and "CONTRADICTED" in f.reason
    ]
    assert len(contradicted_flags) == 0

def test_regression_case_segment_73_numerical_continuation_flags_fact_check(risk_engine):
    """
    REGRESSÃO SEGMENTO #73:
    '40 bilhões, 600 milhões de reais Isso foi o tamanho da merda que ele fez'
    Continuação numérica do claim_4 ('40 bilhões de ressarcimentos...', 'R$ 40,6 bilhões...', NOT_ENOUGH_EVIDENCE).
    Esperado:
    - Reconhecer continuidade numérica e vincular ao claim_4.
    - Gerar FACT_CHECK (MEDIUM) porque o claim tem source_required=True e NOT_ENOUGH_EVIDENCE.
    - Gerar MONETIZATION_REVIEW para a profanidade ('merda').
    """
    claim_4 = ClaimItem(
        id="claim_4",
        text="40 bilhões de ressarcimentos para cerca de 800 mil investidores relacionados à quebra",
        normalized_claim="R$ 40,6 bilhões de ressarcimentos para cerca de 800 mil investidores no histórico do FGC",
        start_time=606.16,
        end_time=611.68,
        segment_ids=[72],
        entities=["Banco Master", "FGC"],
        claim_type=ClaimType.FINANCIAL,
        source_required=True,
        verification_status=VerificationStatus.NOT_ENOUGH_EVIDENCE,
        grounding_notes="Estimativas históricas mencionam R$ 40 bilhões mas divergem de ressarcimentos oficiais do Master."
    )

    seg_73 = {
        "id": 73,
        "start_time": 616.18,
        "end_time": 622.90,
        "transcript": "40 bilhões, 600 milhões de reais Isso foi o tamanho da merda que ele fez"
    }
    context_window = {
        "previous_1": "Que a Hortes estimulou que 40 bilhões de ressarcimentos para cerca de 800 mil investidores",
        "current": seg_73["transcript"]
    }

    assessment = risk_engine.assess_segment(
        seg_73,
        context_window=context_window,
        claims=[claim_4]
    )

    # FACT_CHECK must be triggered due to numerical continuation with unverified claim
    assert assessment.fact_check_required is True
    assert assessment.fact_check_risk_level == RiskLevel.MEDIUM

    # MONETIZATION_REVIEW must be triggered due to 'merda'
    assert assessment.monetization_review_required is True

    fact_flags = [f for f in assessment.flags if f.category == SegmentCategory.FACT_CHECK]
    monet_flags = [f for f in assessment.flags if f.category == SegmentCategory.MONETIZATION_REVIEW]

    assert len(fact_flags) >= 1
    assert len(monet_flags) >= 1

def test_ambiguity_states_handling(risk_engine):
    """
    Verifica que ambiguidade é um estado válido e bem representado:
    - NEEDS_CONTEXT para fragmentos orais minúsculos sem sentido autônomo
    - ENTITY_AMBIGUOUS quando antecedentes entram em conflito
    """
    seg_short = {
        "id": 10,
        "start_time": 100.0,
        "end_time": 101.0,
        "transcript": "Que..."
    }
    assessment = risk_engine.assess_segment(seg_short, context_window={"current": "Que..."})
    assert assessment.ambiguity_status == AmbiguityStatus.NEEDS_CONTEXT

def test_claim_linking_priority_exact_mapping_over_semantic(risk_engine):
    """
    Verifica a hierarquia de Claim Linking:
    1. exact segment_id mapping
    2. temporal overlap
    3. entity + normalized claim match
    4. semantic similarity
    """
    claim_exact = ClaimItem(
        id="claim_exact",
        text="Texto qualquer sem semelhança",
        normalized_claim="Claim por segment id",
        start_time=10.0,
        end_time=15.0,
        segment_ids=[42],
        entities=["Banco Master"],
        claim_type=ClaimType.FINANCIAL,
        source_required=True,
        verification_status=VerificationStatus.SUPPORTED
    )
    claim_semantic = ClaimItem(
        id="claim_semantic",
        text="A empresa comprou o banco em 2024",
        normalized_claim="Compra do banco em 2024",
        start_time=200.0,
        end_time=205.0,
        segment_ids=[999],
        entities=["Banco Master"],
        claim_type=ClaimType.FINANCIAL,
        source_required=True,
        verification_status=VerificationStatus.NOT_ENOUGH_EVIDENCE
    )

    seg = {
        "id": 42,
        "start_time": 11.0,
        "end_time": 14.0,
        "transcript": "A empresa comprou o banco em 2024"
    }

    # Deve mapear para claim_exact (Priority 1) e não para claim_semantic (Priority 4),
    # pois segment_id e temporal bounds de claim_exact casam com seg id 42!
    claim, conf, status = risk_engine.map_claim(seg, claims=[claim_exact, claim_semantic])
    assert claim is not None
    assert claim.id == "claim_exact"
    assert conf >= 0.90


def test_regression_v21_productivity_growth_statistical_claim(risk_engine):
    """
    REGRESSÃO OBRIGATÓRIA A:
    'a produtividade cresceu 0,27% ao ano' => STATISTICAL_CLAIM / FACT_CHECK candidate.
    """
    seg = {
        "id": 101,
        "start_time": 10.0,
        "end_time": 15.0,
        "transcript": "desde 1981, a produtividade do trabalho cresceu 0,27% ao ano em média"
    }
    assert risk_engine.candidate_filter.is_candidate(seg) is True
    res = risk_engine.assess_segment(seg, {"current": seg["transcript"]})
    assert res.discourse_type == DiscourseType.STATISTICAL_CLAIM
    fact_flags = [f for f in res.flags if f.category == SegmentCategory.FACT_CHECK]
    assert len(fact_flags) == 1
    assert fact_flags[0].risk_level in [RiskLevel.LOW, RiskLevel.MEDIUM]


def test_regression_v21_comparative_productivity_statistical_claim(risk_engine):
    """
    REGRESSÃO OBRIGATÓRIA B:
    'o trabalhador brasileiro produz 11% do que o americano' => STATISTICAL_CLAIM / FACT_CHECK candidate.
    """
    seg = {
        "id": 102,
        "start_time": 20.0,
        "end_time": 25.0,
        "transcript": "Ou seja, em 1950, um trabalhador brasileiro produz 11% do que o americano"
    }
    assert risk_engine.candidate_filter.is_candidate(seg) is True
    res = risk_engine.assess_segment(seg, {"current": seg["transcript"]})
    assert res.discourse_type == DiscourseType.STATISTICAL_CLAIM
    fact_flags = [f for f in res.flags if f.category == SegmentCategory.FACT_CHECK]
    assert len(fact_flags) == 1


def test_regression_v21_proportion_scam_statistical_claim(risk_engine):
    """
    REGRESSÃO OBRIGATÓRIA C:
    '7 a cada 10 pessoas relataram tentativa de golpe' => STATISTICAL_CLAIM.
    """
    seg = {
        "id": 103,
        "start_time": 30.0,
        "end_time": 35.0,
        "transcript": "Que é cerca de 7 a cada 10 pessoas relataram tentativa de golpe nos últimos 12 meses"
    }
    assert risk_engine.candidate_filter.is_candidate(seg) is True
    res = risk_engine.assess_segment(seg, {"current": seg["transcript"]})
    assert res.discourse_type == DiscourseType.STATISTICAL_CLAIM
    fact_flags = [f for f in res.flags if f.category == SegmentCategory.FACT_CHECK]
    assert len(fact_flags) == 1


def test_regression_v21_plural_profanity_monetization_review(risk_engine):
    """
    REGRESSÃO OBRIGATÓRIA D:
    'nenhuma dessas merdas aí' => MONETIZATION_REVIEW igual a 'merda'.
    """
    seg = {
        "id": 104,
        "start_time": 40.0,
        "end_time": 45.0,
        "transcript": "te toquei nenhuma dessas merdas aí, que você só vê bobagem"
    }
    assert risk_engine.candidate_filter.is_candidate(seg) is True
    res = risk_engine.assess_segment(seg, {"current": seg["transcript"]})
    monet_flags = [f for f in res.flags if f.category == SegmentCategory.MONETIZATION_REVIEW]
    assert len(monet_flags) == 1
    assert "merda" in monet_flags[0].reason.lower()


def test_regression_v21_coach_imitation_parody_suppresses_fact_check(risk_engine):
    """
    REGRESSÃO OBRIGATÓRIA E:
    contexto: 'coach fica larpando na internet e fala assim: como eu fui do zero a 100 mil reais por mês'
    => JOKE_SATIRE / QUOTE / EXAMPLE => NÃO tratar '100 mil' como afirmação factual do narrador.
    """
    seg = {
        "id": 105,
        "start_time": 50.0,
        "end_time": 56.0,
        "transcript": "ele fica larpando na internet, postando notificaçãozinha deitiva assim, nossa, como eu saí do zero a 100 mil reais por mês, tá ligado?"
    }
    res = risk_engine.assess_segment(seg, {"current": seg["transcript"]})
    assert res.discourse_type in [DiscourseType.JOKE_SATIRE, DiscourseType.EXAMPLE]
    assert res.assertion_type in [AssertionType.JOKE, AssertionType.HYPOTHETICAL, AssertionType.QUOTED]
    fact_flags = [f for f in res.flags if f.category == SegmentCategory.FACT_CHECK]
    # FACT_CHECK must be suppressed because it is an imitation/parody quote!
    assert len(fact_flags) == 0


def test_regression_v21_parody_scope_does_not_leak_to_next_factual_segment(risk_engine):
    """
    REGRESSÃO PARODY SCOPE (Item 2):
    Segment A:
    "coach fica larpando: 'eu faço 100 mil reais por mês'"
    Segment B:
    "mas uma pesquisa mostrou que 38% dos jovens perderam dinheiro"

    Esperado:
    Segment A: JOKE_SATIRE / QUOTED, sem FACT_CHECK para 100 mil.
    Segment B: STATISTICAL_CLAIM, FACT_CHECK candidate para 38%.
    """
    seg_a = {
        "id": 201,
        "start_time": 10.0,
        "end_time": 15.0,
        "transcript": "coach fica larpando: 'eu faço 100 mil reais por mês'"
    }
    seg_b = {
        "id": 202,
        "start_time": 15.5,
        "end_time": 20.0,
        "transcript": "mas uma pesquisa mostrou que 38% dos jovens perderam dinheiro"
    }

    # Evaluate Segment A
    res_a = risk_engine.assess_segment(seg_a, {"current": seg_a["transcript"]})
    assert res_a.discourse_type in [DiscourseType.JOKE_SATIRE, DiscourseType.QUOTE, DiscourseType.EXAMPLE]
    assert res_a.assertion_type in [AssertionType.JOKE, AssertionType.QUOTED, AssertionType.HYPOTHETICAL]
    fact_flags_a = [f for f in res_a.flags if f.category == SegmentCategory.FACT_CHECK]
    assert len(fact_flags_a) == 0

    # Evaluate Segment B with Segment A in context window (previous_1)
    context_b = {
        "previous_1": seg_a["transcript"],
        "current": seg_b["transcript"]
    }
    res_b = risk_engine.assess_segment(seg_b, context_b)
    assert res_b.discourse_type == DiscourseType.STATISTICAL_CLAIM
    assert res_b.assertion_type == AssertionType.ASSERTED_AS_FACT
    fact_flags_b = [f for f in res_b.flags if f.category == SegmentCategory.FACT_CHECK]
    assert len(fact_flags_b) == 1
    assert fact_flags_b[0].risk_level in [RiskLevel.LOW, RiskLevel.MEDIUM]


