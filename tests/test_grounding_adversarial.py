import pytest
from datetime import datetime, timezone
from video_editor.grounding.schema import (
    ClaimItem, ClaimType, ClaimPolarity, EvidenceChunk, ResearchSource,
    SourceKind, GroundingVerdict, SupportSpan
)
from video_editor.grounding.judge import GroundingJudge


def make_source_and_chunk(source_id: str, text: str, publisher: str = "Órgão Regulador", source_kind: SourceKind = SourceKind.REGULATOR):
    src = ResearchSource(
        source_id=source_id,
        title="Documento Oficial",
        publisher=publisher,
        url_or_path="https://exemplo.gov.br/doc",
        sha256="abc123sha256",
        source_kind=source_kind,
        authority_level=1
    )
    chunk = EvidenceChunk(
        chunk_id=f"{source_id}_ch_1",
        source_id=source_id,
        snapshot_sha256="abc123sha256",
        text=text,
        start_offset=0,
        end_offset=len(text)
    )
    src.chunks = [chunk]
    return src, chunk


# ==============================================================================
# ADVERSARIAL CASE A: Lexical Overlap with Inverted Negation
# ==============================================================================

def test_adversarial_case_a_negation_inversion():
    """
    Adversarial Case A:
    Claim and source share almost identical vocabulary, but source NEGATES the claim.
    Must NEVER be marked SUPPORTED.
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_a",
        text="A diretoria cometeu fraude fiscal de 10 milhões em 2023.",
        normalized_claim="Diretoria cometeu fraude fiscal de 10 milhões em 2023",
        claim_type=ClaimType.ALLEGATION,
        polarity=ClaimPolarity.AFFIRMATIVE,
        entities=["Diretoria"],
        quantities=["10 milhões"],
        dates=["2023"],
        support_spans=[SupportSpan(segment_id=1, exact_text="A diretoria cometeu fraude fiscal de 10 milhões em 2023.", start_time=0.0, end_time=5.0)]
    )

    # Source states the exact opposite: NÃO cometeu fraude
    src, chunk = make_source_and_chunk(
        "src_adv_a",
        "A auditoria independente concluiu formalmente que a diretoria não cometeu fraude fiscal de 10 milhões em 2023."
    )

    evaluation = judge.evaluate_claim(claim, [chunk], {src.source_id: src})

    # The judge must NOT mark this as SUPPORTED!
    assert evaluation.verdict != GroundingVerdict.SUPPORTED, (
        f"VULNERABILITY DETECTED: GroundingJudge marked inverted negation as SUPPORTED! "
        f"Reasoning: {evaluation.reasoning_summary}"
    )


# ==============================================================================
# ADVERSARIAL CASE B: Low Lexical Overlap, Semantic Equivalence
# ==============================================================================

def test_adversarial_case_b_low_lexical_overlap_semantic_equivalence():
    """
    Adversarial Case B:
    Claim and source have low token overlap, but express equivalent propositions.
    System should recognize possibility (e.g. PARTIAL or forward to semantic adjudication),
    not definitively refute.
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_b",
        text="O rendimento por trabalhador no país desacelerou drasticamente.",
        normalized_claim="Rendimento por trabalhador no país desacelerou drasticamente",
        claim_type=ClaimType.FACTUAL,
        support_spans=[SupportSpan(segment_id=1, exact_text="O rendimento por trabalhador no país desacelerou drasticamente.", start_time=0.0, end_time=5.0)]
    )

    # Source expresses equivalent meaning using economic jargon ("produtividade da mão de obra estagnou")
    src, chunk = make_source_and_chunk(
        "src_adv_b",
        "A produtividade média da mão de obra nacional sofreu estagnação crônica ao longo das últimas décadas."
    )

    evaluation = judge.evaluate_claim(claim, [chunk], {src.source_id: src})
    # Should not mark CONTRADICTED
    assert evaluation.verdict != GroundingVerdict.CONTRADICTED


# ==============================================================================
# ADVERSARIAL CASE C: Same Entity and Number, Different Time Period
# ==============================================================================

def test_adversarial_case_c_temporal_mismatch():
    """
    Adversarial Case C:
    Same entity and same numeric figure, but referring to a completely different year/decade.
    Must NOT be automatically marked SUPPORTED.
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_c",
        text="A inflação anual atingiu 10% no ano de 2020.",
        normalized_claim="Inflação anual atingiu 10% no ano de 2020",
        claim_type=ClaimType.STATISTICAL,
        quantities=["10%"],
        dates=["2020"],
        support_spans=[SupportSpan(segment_id=1, exact_text="A inflação anual atingiu 10% no ano de 2020.", start_time=0.0, end_time=5.0)]
    )

    # Source has 10%, but for 1998, while for 2020 it was 4.5%
    src, chunk = make_source_and_chunk(
        "src_adv_c",
        "O índice de inflação anual atingiu 10% no ano de 1998, enquanto em 2020 a taxa fechou em 4,5%."
    )

    evaluation = judge.evaluate_claim(claim, [chunk], {src.source_id: src})

    assert evaluation.verdict != GroundingVerdict.SUPPORTED, (
        f"VULNERABILITY DETECTED: GroundingJudge marked temporal mismatch as SUPPORTED! "
        f"Reasoning: {evaluation.reasoning_summary}"
    )


# ==============================================================================
# ADVERSARIAL CASE D: Same Statistic, Different Population / Scope
# ==============================================================================

def test_adversarial_case_d_population_mismatch():
    """
    Adversarial Case D:
    Same numeric metric, but applied to a different demographic or geographic population.
    Must NOT be automatically marked SUPPORTED.
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_d",
        text="A taxa de desemprego entre jovens no Brasil atingiu 25%.",
        normalized_claim="Taxa de desemprego entre jovens no Brasil atingiu 25%",
        claim_type=ClaimType.STATISTICAL,
        quantities=["25%"],
        entities=["Brasil"],
        support_spans=[SupportSpan(segment_id=1, exact_text="A taxa de desemprego entre jovens no Brasil atingiu 25%.", start_time=0.0, end_time=5.0)]
    )

    # Source reports 25% for Spain, while Brazil was 12%
    src, chunk = make_source_and_chunk(
        "src_adv_d",
        "A taxa de desemprego entre jovens na Espanha atingiu 25%, ao passo que no Brasil o índice foi de 12%."
    )

    evaluation = judge.evaluate_claim(claim, [chunk], {src.source_id: src})

    assert evaluation.verdict != GroundingVerdict.SUPPORTED, (
        f"VULNERABILITY DETECTED: GroundingJudge marked population/geographic mismatch as SUPPORTED! "
        f"Reasoning: {evaluation.reasoning_summary}"
    )


# ==============================================================================
# ADVERSARIAL CASE 1: Indirect Attribution vs Direct Assertion
# ==============================================================================

def test_adversarial_case_1_indirect_attribution_vs_direct_assertion():
    """
    Case 1:
    Claim asserts direct fact: "A empresa Alpha cometeu crime de evasão de divisas."
    Source only reports journalistic debate/allegation: "O jornal publicou que a oposição acusou a empresa Alpha..."
    Must NEVER be marked SUPPORTED as proof of guilt without regulatory/court verdict.
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_1",
        text="A empresa Alpha cometeu crime de evasão de divisas no ano passado.",
        normalized_claim="Empresa Alpha cometeu crime de evasão de divisas",
        claim_type=ClaimType.ALLEGATION,
        entities=["Empresa Alpha"],
        support_spans=[SupportSpan(segment_id=1, exact_text="A empresa Alpha cometeu crime de evasão de divisas no ano passado.", start_time=0.0, end_time=5.0)]
    )

    src, chunk = make_source_and_chunk(
        "src_adv_1",
        "O jornal Folha publicou que a oposição acusou a empresa Alpha de evasão de divisas, matéria que gerou forte debate.",
        publisher="Jornal Folha",
        source_kind=SourceKind.PRESS
    )

    evaluation = judge.evaluate_claim(claim, [chunk], {src.source_id: src})

    # Attributed accusation cannot yield SUPPORTED or PARTIAL support for direct crime claim
    assert evaluation.verdict == GroundingVerdict.NOT_ENOUGH_EVIDENCE, (
        f"Press report of third-party allegation must yield NOT_ENOUGH_EVIDENCE on direct crime claim! Verdict: {evaluation.verdict}"
    )
    assert evaluation.verdict != GroundingVerdict.PARTIAL
    assert evaluation.verdict != GroundingVerdict.SUPPORTED


# ==============================================================================
# ADVERSARIAL CASE 2: Conditional / Hypothetical vs Consummated Fact
# ==============================================================================

def test_adversarial_case_2_conditional_vs_consummated_fact():
    """
    Case 2:
    Claim asserts a consummated fact: "A taxa Selic subiu para 15% ao ano."
    Source states a future hypothetical conditional: "Se a taxa Selic subir para 15% ao ano..."
    Must yield NOT_ENOUGH_EVIDENCE (CONDITIONAL != CONTRADICTION, CONDITIONAL != SUPPORTED).
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_2",
        text="A taxa Selic subiu para 15% ao ano.",
        normalized_claim="Taxa Selic subiu para 15% ao ano",
        claim_type=ClaimType.STATISTICAL,
        quantities=["15%"],
        support_spans=[SupportSpan(segment_id=1, exact_text="A taxa Selic subiu para 15% ao ano.", start_time=0.0, end_time=5.0)]
    )

    src, chunk = make_source_and_chunk(
        "src_adv_2",
        "Em relatório técnico, o banco alertou que se a taxa Selic subir para 15% ao ano, haverá grave contração de crédito."
    )

    evaluation = judge.evaluate_claim(claim, [chunk], {src.source_id: src})

    # Conditional hypothesis does not prove or refute consummated fact
    assert evaluation.verdict == GroundingVerdict.NOT_ENOUGH_EVIDENCE, (
        f"Hypothetical condition must yield NOT_ENOUGH_EVIDENCE for consummated fact claim! Verdict: {evaluation.verdict}"
    )
    assert evaluation.verdict != GroundingVerdict.CONTRADICTED
    assert evaluation.verdict != GroundingVerdict.SUPPORTED


# ==============================================================================
# ADVERSARIAL CASE 3: Geographic Scope Mismatch (National vs Municipal/State)
# ==============================================================================

def test_adversarial_case_3_geographic_scope_mismatch():
    """
    Case 3:
    Claim asserts national statistic: "A criminalidade no Brasil caiu 20% no último ano."
    Source reports the 20% drop exclusively for a single state (Acre), while Brazil had 2%.
    Must NOT be marked SUPPORTED.
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_3",
        text="A criminalidade no Brasil caiu 20% no último ano.",
        normalized_claim="Criminalidade no Brasil caiu 20% no último ano",
        claim_type=ClaimType.STATISTICAL,
        quantities=["20%"],
        entities=["Brasil"],
        support_spans=[SupportSpan(segment_id=1, exact_text="A criminalidade no Brasil caiu 20% no último ano.", start_time=0.0, end_time=5.0)]
    )

    src, chunk = make_source_and_chunk(
        "src_adv_3",
        "O levantamento revelou que a criminalidade no estado do Acre caiu 20% no último ano, ao passo que no Brasil a redução foi de apenas 2%."
    )

    evaluation = judge.evaluate_claim(claim, [chunk], {src.source_id: src})

    assert evaluation.verdict != GroundingVerdict.SUPPORTED, (
        f"Geographic scope mismatch marked as SUPPORTED! Verdict: {evaluation.verdict}"
    )


# ==============================================================================
# ADVERSARIAL CASE 4: Subject Swapped with Identical Predicate
# ==============================================================================

def test_adversarial_case_4_subject_object_inversion():
    """
    Case 4:
    Claim: "A Petrobras comprou a Shell por 50 bilhões."
    Source: "Em operação global anunciada hoje, a Shell comprou a Petrobras por 50 bilhões."
    Must be CONTRADICTED, never SUPPORTED.
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_4",
        text="A Petrobras comprou a Shell por 50 bilhões.",
        normalized_claim="Petrobras comprou a Shell",
        claim_type=ClaimType.FACTUAL,
        entities=["Petrobras", "Shell"],
        support_spans=[SupportSpan(segment_id=1, exact_text="A Petrobras comprou a Shell por 50 bilhões.", start_time=0.0, end_time=5.0)]
    )

    src, chunk = make_source_and_chunk(
        "src_adv_4",
        "Em operação global anunciada hoje, a Shell comprou a Petrobras por 50 bilhões de dólares."
    )

    evaluation = judge.evaluate_claim(claim, [chunk], {src.source_id: src})

    assert evaluation.verdict == GroundingVerdict.CONTRADICTED, (
        f"Subject-object inversion not recognized as contradiction! Verdict: {evaluation.verdict}"
    )


# ==============================================================================
# ADVERSARIAL CASE 5: Causality Inversion (X causou Y vs Y causou X)
# ==============================================================================

def test_adversarial_case_5_causality_inversion():
    """
    Case 5:
    Claim: "A inflação causou a recessão no país."
    Source: "Estudo comprovou que a recessão causou a inflação observada."
    Must be CONTRADICTED, never SUPPORTED.
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_5",
        text="A inflação causou a recessão no país.",
        normalized_claim="A inflação causou a recessão",
        claim_type=ClaimType.CAUSAL,
        support_spans=[SupportSpan(segment_id=1, exact_text="A inflação causou a recessão no país.", start_time=0.0, end_time=5.0)]
    )

    src, chunk = make_source_and_chunk(
        "src_adv_5",
        "Estudo econométrico minucioso comprovou que a recessão causou a inflação observada naquele período."
    )

    evaluation = judge.evaluate_claim(claim, [chunk], {src.source_id: src})

    assert evaluation.verdict == GroundingVerdict.CONTRADICTED, (
        f"Causality inversion not recognized as contradiction! Verdict: {evaluation.verdict}"
    )


# ==============================================================================
# ADVERSARIAL CASE 6: Multi-Source Conflict (Source 1 ENTAILS vs Source 2 CONTRADICTS)
# ==============================================================================

def test_adversarial_case_6_multisource_conflict():
    """
    Case 6:
    Claim: "O auditor cometeu quebra de sigilo fiscal."
    Source 1 says: "A perícia confirmou que o auditor cometeu quebra de sigilo fiscal."
    Source 2 says: "A corregedoria concluiu que o auditor não cometeu quebra de sigilo fiscal."
    When both sources are considered, GroundingJudge must produce DISPUTED.
    """
    judge = GroundingJudge()

    claim = ClaimItem(
        id="adv_claim_6",
        text="O auditor cometeu quebra de sigilo fiscal.",
        normalized_claim="Auditor cometeu quebra de sigilo fiscal",
        claim_type=ClaimType.ALLEGATION,
        polarity=ClaimPolarity.AFFIRMATIVE,
        support_spans=[SupportSpan(segment_id=1, exact_text="O auditor cometeu quebra de sigilo fiscal.", start_time=0.0, end_time=5.0)]
    )

    src1, chunk1 = make_source_and_chunk(
        "src_adv_6_pos",
        "A perícia técnica confirmou preliminarmente que o auditor cometeu quebra de sigilo fiscal em 2022."
    )
    src2, chunk2 = make_source_and_chunk(
        "src_adv_6_neg",
        "A corregedoria concluiu em processo final que o auditor não cometeu quebra de sigilo fiscal."
    )

    evaluation = judge.evaluate_claim(
        claim,
        [chunk1, chunk2],
        {src1.source_id: src1, src2.source_id: src2}
    )

    assert evaluation.verdict == GroundingVerdict.DISPUTED, (
        f"Multi-source conflict did not produce DISPUTED! Verdict: {evaluation.verdict}"
    )


# ==============================================================================
# RATIO EXTRACTION: "8 em cada 10"
# ==============================================================================

def test_ratio_extraction_high_recall():
    """
    Validates that expressions of ratio/fraction ('8 em cada 10')
    are extracted as statistical claims, fixing historical miss.
    """
    from video_editor.grounding.claim_ledger import ClaimLedgerManager

    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 5.0, "transcript": "Aproximadamente 8 em cada 10 empresas fecham nos primeiros anos no Brasil."}
    ]
    mgr = ClaimLedgerManager()
    claims = mgr.extract_claims(segments)

    assert len(claims) >= 1
    c = claims[0]
    assert c.claim_type == ClaimType.STATISTICAL
    assert any("8 em cada 10" in q for q in c.quantities)

