import pytest
from video_editor.analyzer.mechanical import MechanicalAnalyzer
from video_editor.analyzer.base import SegmentCategory

@pytest.fixture
def analyzer():
    return MechanicalAnalyzer()

def test_verbal_resets(analyzer):
    is_reset, reason = analyzer.is_verbal_reset("Não, pera, falei besteira")
    assert is_reset is True
    assert "não pera" in reason.lower() or "reinício" in reason.lower()

    is_reset, reason = analyzer.is_verbal_reset("Vou de novo aqui do começo")
    assert is_reset is True

    is_reset, reason = analyzer.is_verbal_reset("Corta isso na edição")
    assert is_reset is True

    is_reset, _ = analyzer.is_verbal_reset("Essa frase é completamente normal e correta.")
    assert is_reset is False

def test_retake_detection(analyzer):
    # Verbatim near-identical repetition (>= 95%) and temporally close -> CUT_AUTO
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 3.0,
            "transcript": "Hoje eu quero falar sobre inteligência artificial no mercado",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 3.2,
            "end_time": 6.5,
            "transcript": "Hoje eu quero falar sobre inteligência artificial no mercado",
            "words": [],
            "silence_before": 0.2,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    assert analyzed[0]["status"] == "CUT_AUTO"
    assert analyzed[0]["rule_matched"] == "VERBATIM_REPETITION"
    assert analyzed[1]["status"] == "KEEP"

def test_similarity_between_80_and_94_becomes_possible_cut(analyzer):
    # 85.7% similarity -> MUST NOT CUT_AUTO! Must become POSSIBLE_CUT and kept for human decision
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 3.0,
            "transcript": "Hoje eu quero falar sobre inteligência artificial aqui",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 3.2,
            "end_time": 6.5,
            "transcript": "Hoje eu quero falar sobre inteligência artificial agora",
            "words": [],
            "silence_before": 0.2,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    assert analyzed[0]["category"] == SegmentCategory.POSSIBLE_CUT.value
    assert analyzed[0]["status"] == "KEEP"

def test_possible_cut_for_moderate_similarity(analyzer):
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 3.0,
            "transcript": "Eu acho que esse modelo é muito interessante",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 3.5,
            "end_time": 7.0,
            "transcript": "Eu penso que esse modelo é muito promissor para o futuro",
            "words": [],
            "silence_before": 0.5,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    # Moderate similarity (0.45 - 0.81) -> marked POSSIBLE_CUT and KEPT for human decision
    assert analyzed[0]["category"] == SegmentCategory.POSSIBLE_CUT.value
    assert analyzed[0]["status"] == "KEEP"

def test_abandoned_false_start(analyzer):
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 1.2,
            "transcript": "No caso do...",
            "words": [{"word": "No"}, {"word": "caso"}, {"word": "do"}],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 1.3,
            "end_time": 3.0,
            "transcript": "Não, pera aí, deixa eu ir de novo.",
            "words": [{"word": "Não"}, {"word": "pera"}],
            "silence_before": 0.1,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    assert analyzed[0]["status"] == "CUT_AUTO"
    assert analyzed[0]["rule_matched"] == "ABANDONED_FALSE_START"
    assert analyzed[1]["status"] == "CUT_AUTO"
    assert analyzed[1]["rule_matched"] == "VERBAL_RESET"

def test_retake_detector_v2_prefix_containment_real_case(analyzer):
    """
    Explicit regression test for the user's real case:
    Segment A: 'São problemas, são, mas são problemas.'
    Segment B: 'São problemas, são, mas são problemas que foram acarretados por conta desse problema em específico que poucas pessoas falam sobre, que é a produtividade.'
    Expected: A => CUT, B => KEEP
    """
    segments = [
        {
            "id": 1,
            "start_time": 10.0,
            "end_time": 12.8,
            "transcript": "São problemas, são, mas são problemas.",
            "words": [
                {"word": "São", "start": 10.0, "end": 10.3},
                {"word": "problemas", "start": 10.3, "end": 10.9},
                {"word": "são", "start": 11.0, "end": 11.3},
                {"word": "mas", "start": 11.4, "end": 11.6},
                {"word": "são", "start": 11.7, "end": 12.0},
                {"word": "problemas", "start": 12.1, "end": 12.8}
            ],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 14.0,
            "end_time": 22.5,
            "transcript": "São problemas, são, mas são problemas que foram acarretados por conta desse problema em específico que poucas pessoas falam sobre, que é a produtividade.",
            "words": [
                {"word": "São", "start": 14.0, "end": 14.3},
                {"word": "problemas", "start": 14.3, "end": 14.8},
                {"word": "são", "start": 14.9, "end": 15.2},
                {"word": "mas", "start": 15.3, "end": 15.5},
                {"word": "são", "start": 15.6, "end": 15.8},
                {"word": "problemas", "start": 15.9, "end": 16.5}
            ],
            "silence_before": 1.2,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    
    # Segment A must be CUT_AUTO with RETAKE_PREFIX
    assert analyzed[0]["status"] == "CUT_AUTO"
    assert analyzed[0]["category"] == SegmentCategory.RETAKE_PREFIX.value
    assert analyzed[0]["rule_matched"] == "RETAKE_PREFIX"
    assert "100%" in analyzed[0]["cut_reason"] or "reaparecem" in analyzed[0]["cut_reason"]
    
    # Segment B must be KEPT
    assert analyzed[1]["status"] == "KEEP"

def test_intentional_repetition_guard(analyzer):
    # Case 1: Numbers (numeral vs words)
    segments_num = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 1.0,
            "transcript": "588.",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 1.5,
            "end_time": 3.5,
            "transcript": "Quinhentos e oitenta e oito.",
            "words": [],
            "silence_before": 0.5,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]
    analyzed_num = analyzer.analyze_segments(segments_num)
    assert analyzed_num[0]["category"] == SegmentCategory.INTENTIONAL_REPETITION.value
    assert analyzed_num[0]["status"] == "KEEP"

    # Case 2: Intensification ("É caro" -> "É MUITO caro")
    segments_intens = [
        {
            "id": 3,
            "start_time": 5.0,
            "end_time": 6.2,
            "transcript": "É caro.",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 4,
            "start_time": 6.6,
            "end_time": 8.0,
            "transcript": "É muito caro.",
            "words": [],
            "silence_before": 0.4,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]
    analyzed_intens = analyzer.analyze_segments(segments_intens)
    assert analyzed_intens[0]["category"] == SegmentCategory.INTENTIONAL_REPETITION.value
    assert analyzed_intens[0]["status"] == "KEEP"

def test_semantic_retake(analyzer):
    # A is a rough formulation, B replaces A with same proposition and cleaner wording
    segments = [
        {
            "id": 1,
            "start_time": 162.5,
            "end_time": 168.1,
            "transcript": "E aí, o brasileiro trabalha mais horas, por semana que o americano, a França.",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 169.5,
            "end_time": 173.8,
            "transcript": "Ou seja, o brasileiro trabalha mais do que o americano, o francês, o alemão.",
            "words": [],
            "silence_before": 1.4,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    # Must NOT be automatically cut! Must be kept for human review as SEMANTIC_RETAKE
    assert analyzed[0]["category"] == SegmentCategory.SEMANTIC_RETAKE.value
    assert analyzed[0]["status"] == "KEEP"


def test_semantic_specification(analyzer):
    # Regression Test 1: B adds temporal precision to general duration in A
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 3.0,
            "transcript": "Produtividade do Brasil tá estagnada há 40 anos.",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 3.5,
            "end_time": 5.0,
            "transcript": "Ou seja, desde 1980.",
            "words": [],
            "silence_before": 0.5,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    assert analyzed[0]["category"] == SegmentCategory.SPECIFICATION.value
    assert analyzed[0]["status"] == "KEEP"


def test_semantic_topic_return(analyzer):
    # Regression Test 2: A is an acknowledged digression, B returns to core topic
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 4.5,
            "transcript": "Sendo que fascismo é justamente ao contrário, mas não vou ficar entrando nesse tópico aqui, porque não é o assunto do vídeo.",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 5.0,
            "end_time": 10.0,
            "transcript": "Ou seja, se a produtividade brasileira fosse um funcionário, ela teria sido demitida em 1985.",
            "words": [],
            "silence_before": 0.5,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    assert analyzed[0]["category"] == SegmentCategory.TOPIC_RETURN.value
    assert analyzed[0]["status"] == "KEEP"
    assert "divagação" in analyzed[0]["cut_reason"].lower()


def test_semantic_elaboration(analyzer):
    # Regression Test 3: A is an analogy, B explains operational mechanism
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 2.5,
            "transcript": "Como se fosse uma seguradora de banco.",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 3.0,
            "end_time": 7.0,
            "transcript": "Ou seja, as próprias instituições pagam por ele para garantir a liquidez do sistema.",
            "words": [],
            "silence_before": 0.5,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    assert analyzed[0]["category"] == SegmentCategory.ELABORATION.value
    assert analyzed[0]["status"] == "KEEP"


def test_retake_prefix_unchanged(analyzer):
    # Regression Test 4: False start repeated at beginning of next take -> RETAKE_PREFIX (CUT_AUTO)
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 2.5,
            "transcript": "São problemas, são, mas são problemas.",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 3.0,
            "end_time": 8.0,
            "transcript": "São problemas, são, mas são problemas que foram acarretados por conta desse problema em específico que poucas pessoas falam sobre, que é a produtividade.",
            "words": [],
            "silence_before": 0.5,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    assert analyzed[0]["category"] == SegmentCategory.RETAKE_PREFIX.value
    assert analyzed[0]["status"] == "CUT_AUTO"


def test_semantic_continuation(analyzer):
    # Discourse marker connecting thoughts without retake -> CONTINUATION (KEEP)
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 3.0,
            "transcript": "o brasileiro trabalha muito mas produz pouco",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 4.0,
            "end_time": 7.5,
            "transcript": "na verdade nosso problema é produtividade baixa",
            "words": [],
            "silence_before": 1.0,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    assert analyzed[0]["category"] == SegmentCategory.CONTINUATION.value
    assert analyzed[0]["status"] == "KEEP"


def test_suffix_prefix_retake(analyzer):
    segments = [
        {
            "id": 1,
            "start_time": 0.0,
            "end_time": 2.0,
            "transcript": "o problema é produtividade",
            "words": [],
            "silence_before": 0.0,
            "category": "KEEP",
            "status": "KEEP"
        },
        {
            "id": 2,
            "start_time": 2.8,
            "end_time": 7.0,
            "transcript": "produtividade é justamente o que a gente precisa melhorar",
            "words": [],
            "silence_before": 0.8,
            "category": "KEEP",
            "status": "KEEP"
        }
    ]

    analyzed = analyzer.analyze_segments(segments)
    assert analyzed[0]["category"] == SegmentCategory.RETAKE_SUFFIX_PREFIX.value

