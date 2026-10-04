# tests/test_editorial_trim.py
"""
Test Suite for Editorial Trim V1.
Validates:
- Discursive grouping of ASR segments into EditorUnits
- Semantic role classification
- 12 Explainable dimensions evaluation
- Personality protection (tangents with humor/voice are KEEP_PERSONALITY)
- Editorial redundancy detection
- Compression candidate identification (core vs optional spans)
- Removal damage calculation (ARGUMENT_GAP, PERSONALITY_LOSS, etc.)
- Explainable editorial trade-offs (WHY_REMOVE vs WHY_KEEP)
- Virtual Rough Cut preview hook generation
- Editor memory feedback recording
"""

import os
import json
import pytest
from pathlib import Path

from video_editor.trim.schema import (
    SemanticRole,
    EditorialRecommendation,
    RemovalDamageCategory,
    EditorUnit,
    RemovabilityDimensions,
    EditorialTrimAssessment
)
from video_editor.trim.segment_grouper import SegmentGrouper
from video_editor.trim.role_classifier import RoleClassifier
from video_editor.trim.dimensions_evaluator import DimensionsEvaluator
from video_editor.trim.personality_guardian import PersonalityGuardian
from video_editor.trim.damage_evaluator import DamageEvaluator
from video_editor.trim.feedback_store import FeedbackStore
from video_editor.trim.engine import EditorialTrimEngine
from video_editor.trim.dependency_graph import EditorialDependencyGraph
from video_editor.trim.subspan_analyzer import SubspanAnalyzer


@pytest.fixture
def mock_video_brain():
    return {
        "actual_topic": "O colapso do Banco Master e a atuação de Daniel Vorcaro.",
        "central_question": "Como um banco desconhecido captou bilhões via FGC?",
        "main_thesis": {
            "text": "O Banco Master operou esquema de captação de CDBs de alto risco alavancados pela garantia do FGC.",
            "evidence": {
                "start_time": 100.0,
                "end_time": 130.0,
                "quote": "E ele tinha os 0,60% dos ativos do sistema financeiro nacional",
                "confidence": 1.0
            }
        },
        "chapters": [
            {"index": 1, "title": "Introdução", "start_time": 0.0, "end_time": 30.0, "role": "INTRO"},
            {"index": 2, "title": "Mecânica Financeira", "start_time": 30.0, "end_time": 200.0, "role": "ARGUMENTATION"}
        ],
        "jokes_and_punchlines": [
            {"start_time": 150.0, "end_time": 165.0, "quote": "CDB não é doação, o cara vai querer lucro"}
        ],
        "tangents": [
            {
                "topic": "História do vô italiano",
                "evidence": {"start_time": 70.0, "end_time": 95.0, "quote": "meu vô italiano veio pra cá"},
                "acknowledged_by_author": True,
                "removable_without_thesis_loss": False
            }
        ]
    }


def test_segment_grouper_coherence():
    grouper = SegmentGrouper(min_unit_duration=10.0, target_unit_duration=25.0, max_unit_duration=50.0)

    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 5.0, "transcript": "Começando o vídeo sobre o Banco Master."},
        {"id": 2, "start_time": 5.5, "end_time": 12.0, "transcript": "Daniel Vorcaro apareceu do nada na mídia."},
        {"id": 3, "start_time": 12.2, "end_time": 26.0, "transcript": "E todo mundo se pergunta de onde veio essa fortuna."},
        # Big pause here (2.5s)
        {"id": 4, "start_time": 28.5, "end_time": 36.0, "transcript": "Mas voltando ao ponto principal da mecânica."},
        {"id": 5, "start_time": 36.5, "end_time": 50.0, "transcript": "O CDB pagava 140% do CDI com garantia estatal."}
    ]

    doc = grouper.group_segments(segments, job_id="test_job")
    assert doc.total_units >= 2
    u1 = doc.units[0]
    assert u1.start_time == 0.0
    assert 1 in u1.segment_ids and 2 in u1.segment_ids and 3 in u1.segment_ids
    assert "Começando o vídeo" in u1.text


def test_personality_protection_for_authorial_tangent(mock_video_brain):
    """
    Validates that a digression with strong persona/humor is protected as KEEP_PERSONALITY.
    (TANGENT != REMOVE).
    """
    guardian = PersonalityGuardian()
    damage_eval = DamageEvaluator()

    tangent_unit = EditorUnit(
        unit_id="unit_tg",
        start_time=70.0,
        end_time=95.0,
        duration=25.0,
        text="meu vô italiano veio pra cá, né mano? E o cara achava que ia ficar milionário em dois dias, que porra é essa!",
        semantic_role=SemanticRole.TANGENT
    )

    dims = RemovabilityDimensions(
        thesis_relevance=0.15,
        information_gain=0.30,
        redundancy=0.10,
        personality_value=0.65,
        humor_payoff=0.55,
        story_value=0.60,
        pacing_cost=0.35,
        removal_coherence=0.85
    )

    is_protected, reason = guardian.should_protect_personality(
        unit=tangent_unit,
        dims=dims,
        vb_tangents=mock_video_brain["tangents"]
    )

    assert is_protected is True
    assert "autoral" in reason or "humor" in reason or "persona" in reason

    damage_cat, _ = damage_eval.evaluate_damage(tangent_unit, dims)
    assert damage_cat == RemovalDamageCategory.PERSONALITY_LOSS


def test_editorial_redundancy_detection():
    """
    Validates that repeating an explanation already given without new facts
    or jokes is classified as REDUNDANCY_CANDIDATE.
    """
    evaluator = DimensionsEvaluator()
    unit_prev = EditorUnit(
        unit_id="u_prev",
        start_time=30.0,
        end_time=55.0,
        duration=25.0,
        text="O CDB do Banco Master oferecia rentabilidade anormal acima do mercado coberto pelo FGC.",
        semantic_role=SemanticRole.ARGUMENT
    )

    unit_curr = EditorUnit(
        unit_id="u_curr",
        start_time=90.0,
        end_time=120.0,
        duration=30.0,
        text="O CDB do Banco Master oferecia rentabilidade acima do mercado coberto pelo FGC para captar.",
        semantic_role=SemanticRole.ARGUMENT
    )

    dims = evaluator.evaluate_unit(
        unit=unit_curr,
        all_units=[unit_prev, unit_curr]
    )

    assert dims.redundancy >= 0.50
    assert dims.information_gain <= 0.35


def test_compression_candidate_core_vs_optional_spans():
    """
    Validates that long rambling units identify core vs optional spans.
    """
    grouper = SegmentGrouper(target_unit_duration=35.0, max_unit_duration=70.0)
    segs = [
        {"id": 1, "start_time": 0.0, "end_time": 15.0, "transcript": "O mecanismo central do Master era captar via corretoras digitais."},
        {"id": 2, "start_time": 15.5, "end_time": 30.0, "transcript": "Essas corretoras recebiam comissões generosas para empurrar o papel."},
        {"id": 3, "start_time": 30.5, "end_time": 45.0, "transcript": "E aí tinha um assessor que mandava mensagem no WhatsApp todo dia oferecendo essa oferta."}
    ]

    doc = grouper.group_segments(segs)
    assert doc.total_units == 1
    u = doc.units[0]
    assert u.duration >= 40.0
    assert u.core_span is not None
    assert len(u.optional_spans) >= 1
    assert "O mecanismo central" in u.core_span.text


def test_removal_damage_guards_core_argument():
    """
    Validates that removing a core empirical argument triggers ARGUMENT_GAP
    and is protected against removal.
    """
    damage_eval = DamageEvaluator()
    unit = EditorUnit(
        unit_id="u_core",
        start_time=100.0,
        end_time=125.0,
        duration=25.0,
        text="O Banco Central apurou que 85% dos ativos do banco eram créditos podres sem liquidez real.",
        semantic_role=SemanticRole.ARGUMENT
    )

    dims = RemovabilityDimensions(
        thesis_relevance=0.85,
        information_gain=0.75,
        redundancy=0.05,
        personality_value=0.20,
        humor_payoff=0.05
    )

    damage_cat, reason = damage_eval.evaluate_damage(unit, dims)
    assert damage_cat == RemovalDamageCategory.ARGUMENT_GAP
    assert "sustentação lógica" in reason or "tese" in reason


def test_feedback_store(tmp_path):
    """
    Validates that human review decisions are durably logged to JSONL.
    """
    store = FeedbackStore(memory_dir=tmp_path)
    record = store.record_decision(
        unit_id="unit_003",
        video_id="master_video",
        features={"redundancy": 0.65, "pacing_cost": 0.40},
        system_recommendation="REDUNDANCY_CANDIDATE",
        removability_score=0.58,
        human_decision="REMOVE",
        notes="Usuário concordou que o trecho repete sem humor."
    )

    assert record["human_decision"] == "REMOVE"
    all_records = store.get_all_records()
    assert len(all_records) == 1
    assert all_records[0]["unit_id"] == "unit_003"
    assert all_records[0]["human_decision"] == "REMOVE"


def test_end_to_end_editorial_trim_engine(mock_video_brain, tmp_path):
    """
    Executes end-to-end EditorialTrimEngine on simulated video data.
    """
    engine = EditorialTrimEngine()

    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 10.0, "transcript": "Começando a investigação sobre o Banco Master."},
        {"id": 2, "start_time": 10.5, "end_time": 25.0, "transcript": "Daniel Vorcaro captou bilhões prometendo retornos surreais."},
        {"id": 3, "start_time": 26.0, "end_time": 45.0, "transcript": "E ele tinha os 0,60% dos ativos do sistema financeiro nacional."},
        {"id": 4, "start_time": 70.0, "end_time": 95.0, "transcript": "meu vô italiano veio pra cá, né mano? Que loucura essa história."},
        {"id": 5, "start_time": 100.0, "end_time": 125.0, "transcript": "O CDB do Banco Master oferecia retorno acima do mercado."},
        {"id": 6, "start_time": 130.0, "end_time": 155.0, "transcript": "O CDB do Banco Master oferecia retorno acima do mercado de novo sem novidade."}
    ]

    units_doc, trim_doc = engine.process(
        segments=segments,
        video_brain_data=mock_video_brain,
        job_id="test_simulated_job"
    )

    assert units_doc.total_units >= 3
    assert trim_doc.total_units == units_doc.total_units

    # Confirm that every assessment has explicit editorial trade-offs
    for assessment in trim_doc.assessments:
        assert assessment.why_remove != ""
        assert assessment.why_keep != ""
        assert assessment.editorial_conflict != ""
        assert assessment.preview_info is not None
        assert 0.0 <= assessment.removability_score <= 1.0

    # Personality protection was triggered for the Italian tangent
    personality_units = [a for a in trim_doc.assessments if "vô italiano" in a.text]
    assert len(personality_units) >= 1
    assert personality_units[0].recommendation == EditorialRecommendation.KEEP_PERSONALITY


def test_regression_unit_035_and_unit_045_production_asides():
    """
    REGRESSION TEST:
    unit_035 and unit_045 contain camera autofocus complaints.
    - Must be annotated with PRODUCTION_ASIDE.
    - SubspanAnalyzer must split into core_spans (substantive) and optional_spans (camera aside).
    - Unit must become COMPRESSION_CANDIDATE rather than pure ARGUMENT.
    """
    raw_segments = {
        351: {"id": 351, "start_time": 1061.62, "end_time": 1063.14, "transcript": "E ele fez viagem."},
        352: {"id": 352, "start_time": 1065.36, "end_time": 1069.04, "transcript": "Cara, essa câmera não foca, mano Meu Deus do céu, véi."},
        353: {"id": 353, "start_time": 1081.42, "end_time": 1095.52, "transcript": "E aí entra a parte mais legal Porque muita gente falou assim, né?"},
        451: {"id": 451, "start_time": 1445.83, "end_time": 1449.03, "transcript": "eu tô vendo que essa câmera não foca, mano Que porra é essa, velho"},
        452: {"id": 452, "start_time": 1473.53, "end_time": 1484.85, "transcript": "E aí, você ainda tá se perguntando Meu Deus, mas eu não tenho nada a ver com isso"}
    }

    u35 = EditorUnit(
        unit_id="unit_035",
        start_time=1061.62,
        end_time=1095.52,
        duration=33.9,
        segment_ids=[351, 352, 353],
        text="E ele fez viagem. Cara, essa câmera não foca, mano Meu Deus do céu, véi. E aí entra a parte mais legal Porque muita gente falou assim, né?"
    )

    u45 = EditorUnit(
        unit_id="unit_045",
        start_time=1445.83,
        end_time=1484.85,
        duration=39.02,
        segment_ids=[451, 452],
        text="eu tô vendo que essa câmera não foca, mano Que porra é essa, velho E aí, você ainda tá se perguntando Meu Deus, mas eu não tenho nada a ver com isso"
    )

    classifier = RoleClassifier()
    subspan_analyzer = SubspanAnalyzer()

    # Classify
    r35, _ = classifier.classify_unit(u35)
    r45, _ = classifier.classify_unit(u45)

    assert "PRODUCTION_ASIDE" in u35.semantic_annotations
    assert "PRODUCTION_ASIDE" in u45.semantic_annotations
    assert r45 == SemanticRole.PRODUCTION_ASIDE

    # Analyze subspans
    c35, o35 = subspan_analyzer.analyze_unit_spans(u35, raw_segments)
    assert len(c35) >= 1
    assert len(o35) == 1
    assert "essa câmera não foca" in o35[0].text
    assert o35[0].span_type == "OPTIONAL"

    c45, o45 = subspan_analyzer.analyze_unit_spans(u45, raw_segments)
    assert len(c45) >= 1
    assert len(o45) == 1
    assert "câmera não foca" in o45[0].text


def test_regression_dependency_graph_unit_049_to_unit_051():
    """
    REGRESSION TEST:
    unit_049 prepares rhetorically the punchline/climax of unit_051.
    - Dependency graph must establish SETUP_FOR from unit_049 to unit_051.
    - Removal damage for unit_049 must elevate to SETUP_WITHOUT_PAYOFF (not MINOR_CONTEXT_LOSS).
    """
    u49 = EditorUnit(
        unit_id="unit_049",
        start_time=1603.81,
        end_time=1630.22,
        duration=26.41,
        text="Ou seja, você pode nunca ter comprado um CDB na vida. Só que se você for um servidor, um aposentado, teve ali um fundo previdenciário envolvido.",
        semantic_role=SemanticRole.ARGUMENT
    )

    u50 = EditorUnit(
        unit_id="unit_050",
        start_time=1639.38,
        end_time=1656.01,
        duration=16.63,
        text="E o fundo previdenciário RPPS é dinheiro público. Ou seja, quem pagou isso aí foi a tua vó.",
        semantic_role=SemanticRole.ARGUMENT
    )

    u51 = EditorUnit(
        unit_id="unit_051",
        start_time=1660.97,
        end_time=1681.28,
        duration=20.31,
        text="Inclusive a minha que é aposentada, né, coitada. Teve que pagar a festa do Alok dele, mano. O cara foi um criminoso, né.",
        semantic_role=SemanticRole.JOKE
    )

    graph_builder = EditorialDependencyGraph()
    edges = graph_builder.build_graph([u49, u50, u51])

    # Check setup edge from u49 to u51
    setup_to_51 = [e for e in u49.dependencies_outgoing if e.target_unit_id == "unit_051" and e.relation == "SETUP_FOR"]
    assert len(setup_to_51) >= 1

    # Check damage evaluation for unit_049
    damage_eval = DamageEvaluator()
    dims49 = RemovabilityDimensions(thesis_relevance=0.35, information_gain=0.40)
    damage_cat, reason = damage_eval.evaluate_damage(u49, dims49)

    assert damage_cat == RemovalDamageCategory.SETUP_WITHOUT_PAYOFF
    assert "unit_051" in reason


def test_precedence_rule_critical_damage_prevents_removal():
    """
    REGRESSION TEST:
    Rule 5: When removal damage is critical (ARGUMENT_GAP, SETUP_WITHOUT_PAYOFF),
    the engine MUST NOT recommend REMOVE directly, even if removability score is high.
    """
    engine = EditorialTrimEngine()

    u = EditorUnit(
        unit_id="unit_crit",
        start_time=100.0,
        end_time=130.0,
        duration=30.0,
        text="Este trecho é a premissa central indispensável para o clímax final.",
        semantic_role=SemanticRole.ARGUMENT
    )

    dims = RemovabilityDimensions(
        thesis_relevance=0.80,
        information_gain=0.70,
        pacing_cost=0.60,
        redundancy=0.50
    )

    rec = engine._determine_recommendation(
        unit=u,
        dims=dims,
        score=0.75,
        is_protected_persona=False,
        damage_cat=RemovalDamageCategory.SETUP_WITHOUT_PAYOFF
    )

    # Must be KEEP_STRONG or REMOVAL_RISK_HIGH, NEVER REDUNDANCY_CANDIDATE or TANGENT_CANDIDATE
    assert rec in [EditorialRecommendation.KEEP_STRONG, EditorialRecommendation.REMOVAL_RISK_HIGH]


def test_subspan_invariants_unit_035_and_unit_045(tmp_path):
    """
    REGRESSION TEST:
    Validates temporal sub-span invariants for unit_035 and unit_045:
    1. Spans strictly within EditorUnit boundaries;
    2. Spans cannot overlap;
    3. Spans strictly ordered by start_time;
    4. Every interval explicitly typed as CORE, OPTIONAL, NEUTRAL_KEEP, or NON_SPEECH_GAP
       with zero orphan time;
    5. OPTIONAL preview removes SOMENTE optional_spans;
    6. Any interval not OPTIONAL is preserved by default;
    7. Recommendations and scores remain strictly intact (COMPRESSION_CANDIDATE).
    """
    import shutil
    fixture_dir = Path("tests/fixtures/editorial_trim_historical")
    if not fixture_dir.exists():
        pytest.skip("Historical Editorial Trim fixture not found")

    banco_job = tmp_path / "banco_job_fixture"
    shutil.copytree(fixture_dir, banco_job)

    engine = EditorialTrimEngine()
    u_doc, t_doc = engine.analyze_job(banco_job)
    u_map = {u.unit_id: u for u in u_doc.units}
    a_map = {a.unit_id: a for a in t_doc.assessments}

    for uid in ["unit_035", "unit_045"]:
        assert uid in u_map, f"{uid} must exist in units"
        assert uid in a_map, f"{uid} must exist in assessments"
        u = u_map[uid]
        a = a_map[uid]

        # 1-6. Invariants check
        valid, errors = SubspanAnalyzer.validate_span_invariants(u, a.preview_info)
        assert valid, f"Invariants violated for {uid}: {errors}"

        # 7. No recommendation/score mutation
        assert a.recommendation == EditorialRecommendation.COMPRESSION_CANDIDATE
        if uid == "unit_035":
            assert a.removability_score == 0.284
            assert a.removal_damage == RemovalDamageCategory.MINOR_CONTEXT_LOSS
            # Verify aside span duration is ~3.7s
            opt_durs = [s.duration for s in a.optional_spans]
            assert any(abs(d - 3.68) < 0.1 for d in opt_durs)
        elif uid == "unit_045":
            assert a.removability_score == 0.467
            assert a.removal_damage == RemovalDamageCategory.NONE
            # Verify aside span duration is ~3.2s
            opt_durs = [s.duration for s in a.optional_spans]
            assert any(abs(d - 3.20) < 0.1 for d in opt_durs)


def test_preview_composition_and_silence_preservation_unit_035_and_unit_045(tmp_path):
    """
    REGRESSION TEST:
    Validates Virtual Rough Cut preview composition hierarchy:
    Source -> CUT_AUTO / Retakes -> Silence Compression -> Virtual Rough Cut -> Editorial Trim.
    Specifically checks for unit_035 (12.38s pause) and unit_045 (24.50s pause):
    1. Long compressed silences remain skipped in COM_TRECHO, SEM_TRECHO, and SHORTEN;
    2. SHORTEN skips strictly the aside/optional spans over baseline;
    3. Baseline cuts are preserved without introducing unedited dead air.
    """
    import json
    import shutil
    from video_editor.trim.schema import EditorialUnitsDoc
    from video_editor.trim.preview_composer import VirtualPreviewComposer

    fixture_dir = Path("tests/fixtures/editorial_trim_historical")
    if not fixture_dir.exists():
        pytest.skip("Historical Editorial Trim fixture not found")

    banco_job = tmp_path / "banco_job_fixture"
    if not banco_job.exists():
        shutil.copytree(fixture_dir, banco_job)

    # Analyze to produce editor_units.json in isolated tmp_path
    engine = EditorialTrimEngine()
    engine.analyze_job(banco_job)

    with open(banco_job / "analysis" / "decisions.json", "r", encoding="utf-8") as f:
        dec_data = json.load(f)
    with open(banco_job / "analysis" / "editor_units.json", "r", encoding="utf-8") as f:
        u_doc = EditorialUnitsDoc.model_validate_json(f.read())

    u_map = {u.unit_id: u for u in u_doc.units}
    baseline_skips = VirtualPreviewComposer.extract_baseline_skips(dec_data)
    assert len(baseline_skips) > 0, "Baseline skips must not be empty"

    for uid in ["unit_035", "unit_045"]:
        assert uid in u_map, f"{uid} must exist in editor units"
        valid, delta_info = VirtualPreviewComposer.verify_preview_delta(u_map[uid], baseline_skips)
        assert valid, f"Preview delta verification failed for {uid}: {delta_info}"
        assert delta_info["unit_baseline_silences_count"] >= 1, f"Expected compressed silence in {uid}"


def test_semantic_core_guard_mandatory_regressions():
    """
    REGRESSION TEST (Section 5):
    Mandatory Regressions for SemanticCoreGuard:
    A) 'Cara, se o Brasil não conseguir aumentar a produtividade com IA, o problema é grave.' => CORE
    B) 'O problema do Brasil [...] é produtividade.' => CORE
    C) 'Não é fascismo, não é Mussolini, não é socialismo...' with POSSIBLE_LONG_RANGE_CALLBACK
       => NOT OPTIONAL (CORE or NEUTRAL_KEEP) until human resolution
    D) Blooper 'essa câmera não foca, mano' => OPTIONAL continues working
    E) Proven disposable repetition => OPTIONAL continues working
    """
    from video_editor.trim.semantic_core_guard import SemanticCoreGuard
    from video_editor.trim.subspan_analyzer import SubspanAnalyzer
    from video_editor.trim.schema import EditorUnit, SpanType

    # A) Consequence + thesis statement
    text_a = "Cara, se o Brasil não conseguir aumentar a produtividade com IA, o problema é grave."
    is_prot, reason, s_type = SemanticCoreGuard.evaluate_protection(text_a)
    assert is_prot is True
    assert s_type == SpanType.CORE

    # B) Video thesis / conclusion
    text_b = "O problema do Brasil, talvez da sua vida, da minha, com certeza, é produtividade, mano."
    is_prot, reason, s_type = SemanticCoreGuard.evaluate_protection(text_b)
    assert is_prot is True
    assert s_type == SpanType.CORE

    # C) Long-range callback motif + contrast resolution
    text_c = "Não é fascismo, não é Mussolini, não é socialismo, não é Che Guevara, não é nada dessas merdas, mano."
    unit_cb = EditorUnit(
        unit_id="unit_cb",
        start_time=100.0,
        end_time=120.0,
        duration=20.0,
        text=text_c,
        semantic_annotations=["POSSIBLE_LONG_RANGE_CALLBACK"]
    )
    is_prot, reason, s_type = SemanticCoreGuard.evaluate_protection(text_c, unit=unit_cb, is_callback_candidate=True)
    assert is_prot is True
    assert s_type in [SpanType.CORE, SpanType.NEUTRAL_KEEP]

    # Verify that in SubspanAnalyzer, text_a, text_b, and text_c are never OPTIONAL
    analyzer = SubspanAnalyzer()
    u_test = EditorUnit(
        unit_id="unit_test_core",
        start_time=0.0,
        end_time=50.0,
        duration=50.0,
        segment_ids=[1, 2, 3],
        text=f"{text_a} {text_b} {text_c}",
        semantic_annotations=["POSSIBLE_LONG_RANGE_CALLBACK"]
    )
    raw_segs = {
        1: {"id": 1, "start_time": 0.0, "end_time": 15.0, "transcript": text_a},
        2: {"id": 2, "start_time": 16.0, "end_time": 30.0, "transcript": text_b},
        3: {"id": 3, "start_time": 31.0, "end_time": 50.0, "transcript": text_c},
    }
    core_spans, opt_spans = analyzer.analyze_unit_spans(u_test, raw_segs)
    assert len(opt_spans) == 0, f"Expected 0 optional spans, got {len(opt_spans)}"
    assert len(core_spans) == 3

    # D) Blooper: 'essa câmera não foca, mano' => OPTIONAL
    text_d = "essa câmera não foca, mano"
    is_prot_d, _, _ = SemanticCoreGuard.evaluate_protection(text_d)
    assert is_prot_d is False
    u_blooper = EditorUnit(
        unit_id="unit_blooper",
        start_time=0.0,
        end_time=25.0,
        duration=25.0,
        segment_ids=[1, 2],
        text=f"Exposição substantiva do argumento. {text_d}"
    )
    segs_blooper = {
        1: {"id": 1, "start_time": 0.0, "end_time": 15.0, "transcript": "Exposição substantiva do argumento."},
        2: {"id": 2, "start_time": 16.0, "end_time": 25.0, "transcript": text_d},
    }
    core_b, opt_b = analyzer.analyze_unit_spans(u_blooper, segs_blooper)
    assert len(opt_b) == 1
    assert opt_b[0].text == text_d
    assert opt_b[0].span_type == SpanType.OPTIONAL.value

    # E) Proven disposable repetition => OPTIONAL
    text_e1 = "O CDB do Banco Master oferecia retorno acima do mercado com garantia."
    text_e2 = "O CDB do Banco Master oferecia retorno acima do mercado com garantia de novo sem novidade."
    u_rep = EditorUnit(
        unit_id="unit_rep",
        start_time=0.0,
        end_time=30.0,
        duration=30.0,
        segment_ids=[1, 2],
        text=f"{text_e1} {text_e2}"
    )
    segs_rep = {
        1: {"id": 1, "start_time": 0.0, "end_time": 14.0, "transcript": text_e1},
        2: {"id": 2, "start_time": 15.0, "end_time": 30.0, "transcript": text_e2},
    }
    core_r, opt_r = analyzer.analyze_unit_spans(u_rep, segs_rep)
    assert len(opt_r) == 1
    assert opt_r[0].text == text_e2
    assert opt_r[0].span_type == SpanType.OPTIONAL.value


def test_review_queue_and_metrics_evaluator():
    """
    Validates ReviewQueueBuilder composition and EditorialMetricsEvaluator guardrails:
    1. System candidates included;
    2. Controls (top KEEP_STRONG, random KEEP, persona non-protected) included;
    3. EditorialMetricsEvaluator strictly blocks metric calculation if human reviews are missing;
    4. Correctly computes metrics when human reviews are provided.
    """
    from video_editor.trim.review_queue import ReviewQueueBuilder
    from video_editor.trim.evaluation_metrics import EditorialMetricsEvaluator

    job_path = Path("jobs/2026-09-26_21-53-36_2026-09-30_235949")
    if not job_path.exists():
        pytest.skip("Second job directory not found")

    t_path = job_path / "analysis" / "editorial_trim.json"
    from video_editor.trim.schema import EditorialTrimDoc
    with open(t_path, "r", encoding="utf-8") as f:
        trim_doc = EditorialTrimDoc.model_validate_json(f.read())

    builder = ReviewQueueBuilder()
    q_doc = builder.build_queue(
        trim_doc=trim_doc,
        review_set_type="EXPOSED_REVIEW_SET",
        was_blind=False,
        exposure_reason="SYSTEM_SUGGESTIONS_SHOWN_BEFORE_REVIEW",
        is_valid_ground_truth=False
    )

    item_ids = {item.unit_id for item in q_doc.items}
    # Redundancy candidates
    expected_candidates = {"unit_016", "unit_031", "unit_041", "unit_050"}
    assert expected_candidates.issubset(item_ids), f"Missing candidates in queue: {expected_candidates - item_ids}"

    # Check controls present
    top_keep = [item for item in q_doc.items if item.review_category == "CONTROL_TOP_KEEP"]
    assert len(top_keep) == 5
    assert {i.unit_id for i in top_keep} == {"unit_020", "unit_026", "unit_024", "unit_044", "unit_021"}

    random_keep = [item for item in q_doc.items if item.review_category == "CONTROL_RANDOM_KEEP"]
    assert len(random_keep) == 3

    # Check MetricsEvaluator guardrail: cannot compute without human reviews
    evaluator = EditorialMetricsEvaluator()
    with pytest.raises(ValueError, match="HUMAN_REVIEW_REQUIRED"):
        evaluator.compute_metrics(q_doc, human_decisions={})

    # Test metric computation with mock human decisions
    mock_decisions = {
        "unit_016": {"decision": "REMOVE"},
        "unit_031": {"decision": "SHORTEN", "decision_mode": "SHORTEN_AS_SUGGESTED"},
        "unit_050": {"decision": "REMOVE"},
        "unit_041": {"decision": "KEEP", "notes": "Mantido por persona e tom de voz"},
        "unit_020": {"decision": "KEEP"},
        "unit_026": {"decision": "KEEP"},
        "unit_024": {"decision": "KEEP"},
        "unit_044": {"decision": "KEEP"},
        "unit_021": {"decision": "KEEP"},
    }

    metrics = evaluator.compute_metrics(q_doc, mock_decisions)
    assert metrics.candidate_precision == 0.75  # 3 of 4 accepted (unit_016, unit_031, unit_050)
    assert metrics.keep_precision == 1.0
    assert metrics.personality_miss_rate == 1.0  # unit_041 kept for persona
    assert metrics.shorten_quality == 1.0  # unit_031 accepted as suggested


def test_editorial_trim_historical_fixture_does_not_modify_real_job(tmp_path):
    """
    FASE 1D.2 REGRESSION TEST:
    Verifies that running EditorialTrim regression tests with tests/fixtures/editorial_trim_historical
    does NOT read from or mutate the live production job directory jobs/2026-09-26_21-22-22_2026-10-01_000634.
    """
    import shutil
    import hashlib
    from video_editor.trim.engine import EditorialTrimEngine

    real_job = Path("jobs/2026-09-26_21-22-22_2026-10-01_000634")
    real_vc = real_job / "analysis" / "video_context.json"
    real_hash_before = hashlib.sha256(real_vc.read_bytes()).hexdigest() if real_vc.exists() else None

    # Run pipeline on isolated fixture copy in tmp_path
    fixture_dir = Path("tests/fixtures/editorial_trim_historical")
    banco_fixture = tmp_path / "banco_isolated_fixture"
    shutil.copytree(fixture_dir, banco_fixture)

    engine = EditorialTrimEngine()
    u_doc, t_doc = engine.analyze_job(banco_fixture)

    assert len(u_doc.units) > 0
    assert len(t_doc.assessments) > 0

    # Ensure real job was never touched
    if real_vc.exists():
        real_hash_after = hashlib.sha256(real_vc.read_bytes()).hexdigest()
        assert real_hash_after == real_hash_before, "CRITICAL: Live production job was mutated by EditorialTrim test!"



