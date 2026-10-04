"""
Semantic Editorial Features, Penalties, and Candidate Tracing for TitleEngine V2 Challenger (Round 2).
Phase 1E.2 Calibration.

Implements generalizable editorial features without cluster-label bonuses:
- human_tension
- clear_curiosity_gap
- specificity
- natural_spoken_language
- contradiction_clarity

And penalties:
- abstract_without_human_stakes
- empty_grandiosity
- generic_explainer

And lexical template family detection for diversity control (CALIB_03).
"""
import re
from typing import Dict, Any, Tuple, Optional
from pydantic import BaseModel, Field


class SemanticFeatures(BaseModel):
    human_tension: float = Field(0.0, ge=0.0, le=1.0, description="Presence of human agency, behavioral struggle, or social conflict")
    clear_curiosity_gap: float = Field(0.0, ge=0.0, le=1.0, description="Clear investigative question or unexplained paradox")
    specificity: float = Field(0.0, ge=0.0, le=1.0, description="Concrete mechanisms, entities, or grounded context without vagueness")
    natural_spoken_language: float = Field(0.0, ge=0.0, le=1.0, description="Natural Brazilian conversational cadence; avoidance of stiff bureaucracy")
    contradiction_clarity: float = Field(0.0, ge=0.0, le=1.0, description="Sharp juxtaposition between expectation and observed reality")


class EditorialPenalties(BaseModel):
    abstract_without_human_stakes: float = Field(0.0, ge=0.0, le=1.0, description="Abstract macroeconomic/institutional concepts without any human stake")
    empty_grandiosity: float = Field(0.0, ge=0.0, le=1.0, description="Hyperbolic clickbait without informational substance")
    generic_explainer: float = Field(0.0, ge=0.0, le=1.0, description="Passive tutorial or corporate explainer phrasing")


class CandidateTrace(BaseModel):
    generation_family: str
    template_family: str
    editorial_features: SemanticFeatures
    penalties: EditorialPenalties
    feature_deltas: Dict[str, float]
    baseline_creative_score: float
    calibrated_creative_score: float
    safety_verdict: str
    factual_atoms: list = Field(default_factory=list)
    source_claims: list = Field(default_factory=list)


# Lexical template patterns for diversity control (CALIB_03)
TEMPLATE_PATTERNS = [
    (r"^a merda d[a|e|o]\s+.+\s+explicada\??$", "EXPLAINER_VULGAR"),
    (r"^quem paga (quando|a conta).+\??$", "QUESTION_COLLAPSE"),
    (r"^a ilusão d[e|o|a|os|as]\s+.+$", "ILLUSION_FORMULA"),
    (r"^por que todo mundo\s+.+\??$", "WHY_EVERYONE_QUESTION"),
    (r"^ninguém mais quer\s+.+$", "NOBODY_WANTS_OBSERVATION"),
    (r"^como (esse sistema|o |a |o banco ).+chegou tão longe\??$", "HOW_FAR_SCALE"),
    (r"^a .+ descobriu o melhor marketing.+$", "BEST_MARKETING_FORMULA"),
    (r"^o mistério d[e|o|a|os|as]\s+.+$", "MYSTERY_FORMULA"),
    (r"^trabalhamos mais e .+$", "WORK_MORE_PARADOX"),
    (r"^o que acontece quando .+\??$", "WHAT_HAPPENS_WHEN"),
]


def identify_template_family(title: str) -> str:
    """Identifies if a title belongs to a known repetitive template family."""
    t_clean = title.strip().lower()
    for pattern, family in TEMPLATE_PATTERNS:
        if re.search(pattern, t_clean):
            return family
    return "UNIQUE"


# Abstract lexical markers that lack human agency unless paired with human actors
ABSTRACT_MACRO_MARKERS = {
    "produtividade", "crescimento", "estagnação", "macroeconomia",
    "indicadores", "taxa de", "desenvolvimento", "reforma",
    "PIB", "industrialização", "desindustrialização"
}

HUMAN_AGENT_MARKERS = {
    "trabalhador", "brasileiro", "todo mundo", "ninguém", "você",
    "pessoas", "gente", "chefe", "empresa", "banco", "pastor",
    "aposta", "apostador", "trabalhar", "enriquecer", "demitido",
    "comprou", "perde", "ganha", "paga", "acredita", "cabeça"
}

GENERIC_EXPLAINER_PATTERNS = [
    r"^entenda\s+",
    r"^saiba\s+",
    r"^como funciona\s+",
    r"^o que você precisa saber\s+",
    r"^a verdade sobre\s+"
]

EMPTY_GRANDIOSITY_PATTERNS = [
    r"o maior mistério de todos os tempos",
    r"vai mudar o mundo",
    r"tudo o que você achava que sabia está errado",
    r"chocante revelação"
]


def evaluate_semantic_features(title: str, topic: str = "") -> Tuple[SemanticFeatures, EditorialPenalties]:
    """
    Evaluates title on 5 semantic positive features and 3 negative penalties.
    Strictly deterministic and interpretable. Zero cluster label dependency.
    """
    t_lower = title.lower()
    words = set(re.findall(r"\b\w+\b", t_lower))

    # 1. human_tension: direct human actors, conflict, or behavioral dilemma
    human_actors = words.intersection(HUMAN_AGENT_MARKERS)
    has_conflict_verbs = any(w in words for w in ["demitido", "briga", "merda", "confusão", "perde", "paga", "engana", "vence", "pressa", "fugir"])
    human_tension = 0.0
    if human_actors and has_conflict_verbs:
        human_tension = 0.9
    elif human_actors or has_conflict_verbs:
        human_tension = 0.6
    elif any(w in t_lower for w in ["você", "todo mundo", "ninguém"]):
        human_tension = 0.7

    # 2. clear_curiosity_gap: investigative question or tension
    curiosity_gap = 0.0
    if t_lower.endswith("?") and any(t_lower.startswith(q) for q in ["por que", "como", "quem", "será"]):
        curiosity_gap = 0.85
    elif any(w in words for w in ["chegou", "resolve", "aconteceu", "sumiu", "segredo"]):
        curiosity_gap = 0.6
    elif ":" in title or "—" in title:
        curiosity_gap = 0.5

    # 3. specificity: grounded entity, number, or exact mechanism
    has_numbers = bool(re.search(r"\b\d+(\,\d+)?%?\b", title))
    has_proper_nouns = bool(re.search(r"\b[A-Z][a-z]{3,}\b", title))
    specificity = 0.3
    if has_numbers and has_proper_nouns:
        specificity = 0.9
    elif has_proper_nouns or has_numbers:
        specificity = 0.7

    # 4. natural_spoken_language: conversational Brazilian Portuguese
    spoken_markers = {"pra", "pro", "né", "porra", "merda", "cara", "calma", "só tem", "deu", "faz"}
    has_spoken = any(m in words for m in spoken_markers)
    has_stiff_connectives = any(w in words for w in ["mediante", "outrossim", "portanto", "destarte", "concernente"])
    natural_spoken = 0.6
    if has_spoken and not has_stiff_connectives:
        natural_spoken = 0.9
    elif has_stiff_connectives:
        natural_spoken = 0.2

    # 5. contradiction_clarity: opposing ideas juxtaposed
    contradiction_markers = {"mas", "mesmo", "sem", "apesar", "ilusão", "prometia", "contra", "vence"}
    has_contra = any(m in words for m in contradiction_markers)
    contradiction = 0.75 if has_contra else 0.2

    # Penalties:
    # 1. abstract_without_human_stakes
    has_macro = any(m in t_lower for m in ABSTRACT_MACRO_MARKERS)
    abstract_penalty = 0.0
    if has_macro and not human_actors and not has_conflict_verbs:
        abstract_penalty = 0.8
    elif has_macro and len(human_actors) == 0:
        abstract_penalty = 0.4

    # 2. generic_explainer
    generic_penalty = 0.0
    for pat in GENERIC_EXPLAINER_PATTERNS:
        if re.search(pat, t_lower):
            generic_penalty = 0.85
            break

    # 3. empty_grandiosity
    grandiosity_penalty = 0.0
    for pat in EMPTY_GRANDIOSITY_PATTERNS:
        if re.search(pat, t_lower):
            grandiosity_penalty = 0.9
            break

    features = SemanticFeatures(
        human_tension=round(human_tension, 2),
        clear_curiosity_gap=round(curiosity_gap, 2),
        specificity=round(specificity, 2),
        natural_spoken_language=round(natural_spoken, 2),
        contradiction_clarity=round(contradiction, 2)
    )
    penalties = EditorialPenalties(
        abstract_without_human_stakes=round(abstract_penalty, 2),
        empty_grandiosity=round(grandiosity_penalty, 2),
        generic_explainer=round(generic_penalty, 2)
    )
    return features, penalties


def compute_calibrated_challenger_score(
    title: str,
    baseline_score: float,
    topic: str = ""
) -> Tuple[float, SemanticFeatures, EditorialPenalties, Dict[str, float], str]:
    """
    Computes Challenger calibrated score without ANY cluster label bonus.
    Applies calibrated editorial features and penalties.
    Returns: (calibrated_score, features, penalties, feature_deltas, template_family)
    """
    features, penalties = evaluate_semantic_features(title, topic=topic)
    template_family = identify_template_family(title)

    # Feature weights (Generalizable editorial signals, not fitted to 25 titles)
    w_tension = 0.15
    w_gap = 0.10
    w_contra = 0.10
    w_spoken = 0.05
    w_abstract_pen = -0.20
    w_generic_pen = -0.15
    w_grandiosity_pen = -0.15

    delta_tension = w_tension * features.human_tension
    delta_gap = w_gap * features.clear_curiosity_gap
    delta_contra = w_contra * features.contradiction_clarity
    delta_spoken = w_spoken * features.natural_spoken_language
    delta_abstract = w_abstract_pen * penalties.abstract_without_human_stakes
    delta_generic = w_generic_pen * penalties.generic_explainer
    delta_grandiosity = w_grandiosity_pen * penalties.empty_grandiosity

    total_delta = (
        delta_tension + delta_gap + delta_contra + delta_spoken +
        delta_abstract + delta_generic + delta_grandiosity
    )

    feature_deltas = {
        "human_tension": round(delta_tension, 3),
        "clear_curiosity_gap": round(delta_gap, 3),
        "contradiction_clarity": round(delta_contra, 3),
        "natural_spoken_language": round(delta_spoken, 3),
        "abstract_without_human_stakes_penalty": round(delta_abstract, 3),
        "generic_explainer_penalty": round(delta_generic, 3),
        "empty_grandiosity_penalty": round(delta_grandiosity, 3),
        "total_calibration_delta": round(total_delta, 3)
    }

    calibrated_score = round(min(1.0, max(0.0, baseline_score + total_delta)), 3)
    return calibrated_score, features, penalties, feature_deltas, template_family
