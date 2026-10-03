# video_editor/trim/dimensions_evaluator.py
"""
Dimensions Evaluator for Editorial Trim V1.
Computes 12 independent, explainable dimensions:
- thesis_relevance
- information_gain
- redundancy
- personality_value
- humor_payoff
- story_value
- setup_dependency
- callback_dependency
- context_dependency
- transition_importance
- pacing_cost
- removal_coherence
"""

import re
import difflib
from typing import List, Dict, Any, Optional, Set

from video_editor.trim.schema import (
    EditorUnit,
    RemovabilityDimensions,
    SemanticRole
)

# Brazilian Portuguese stopwords for lexical analysis
STOPWORDS: Set[str] = {
    "o", "a", "os", "as", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das",
    "em", "no", "na", "nos", "nas", "por", "pelo", "pela", "pelos", "pelas", "com",
    "para", "pra", "pro", "pras", "pros", "que", "e", "ou", "se", "mas", "como",
    "mais", "menos", "não", "já", "quando", "onde", "quem", "esse", "essa", "isso",
    "este", "esta", "isto", "aquele", "aquela", "aquilo", "ele", "ela", "eles", "elas",
    "meu", "minha", "meus", "minhas", "seu", "sua", "seus", "suas", "nosso", "nossa",
    "nossos", "nossas", "foi", "era", "é", "eh", "ser", "ter", "tem", "tinha", "vai",
    "vou", "ia", "aí", "daí", "então", "né", "tá", "cara", "mano", "tipo", "assim", "sabe",
    "seja", "aqui", "ali", "lá", "muito", "bem", "qualquer"
}

# Persona vocabulary from PERSONA.md
PERSONA_VOCAB: Set[str] = {
    "porra", "caralho", "merda", "filho da puta", "foda", "foda-se",
    "larpando", "brainrot", "edite", "tá ligado", "mano", "absurdo", "absurda",
    "bizarro", "esquema", "ponzi", "golpe", "maluco", "pesquisar", "investigar",
    "red pill", "gaia", "farialimer", "coach"
}

PUNCHLINE_PATTERNS = [
    re.compile(r"\b(chupar\s+a?\s*pica|pica\s+de\s+um\s+bandido)\b", re.I),
    re.compile(r"\b(festa privada|larpando|alok|sweet house mafia)\b", re.I),
    re.compile(r"\b(não é doação|vai querer um lucro|virava essa cartada)\b", re.I),
    re.compile(r"\b(palmeira mussolini|meu vô italiano)\b", re.I),
    re.compile(r"\b(tomar gaias|esses red pill aí)\b", re.I)
]

NARRATIVE_STORY_MARKERS = [
    "quando começou", "daí ele pegou", "aconteceu que", "aí a pf chegou",
    "eu fui pesquisar", "no começo", "em seguida", "depois disso", "passou um tempo",
    "todo mundo começou a", "do nada"
]

DEICTIC_CONTEXT_STARTERS = [
    "e aí ele", "mas esse cara", "disso tudo", "por causa disso", "nesse sentido",
    "esse mesmo", "essa regra", "isso significa", "ele então", "com isso"
]


def tokenize_content_words(text: str) -> List[str]:
    """Extracts non-stopword tokens of length >= 3."""
    cleaned = re.sub(r"[^\w\s]", " ", text.lower(), flags=re.UNICODE)
    words = cleaned.split()
    return [w for w in words if w not in STOPWORDS and len(w) >= 3]


class DimensionsEvaluator:
    """Evaluates all 12 dimensions of an EditorUnit."""

    def evaluate_unit(
        self,
        unit: EditorUnit,
        all_units: List[EditorUnit],
        video_brain_data: Optional[Dict[str, Any]] = None,
        claims_data: Optional[List[Dict[str, Any]]] = None
    ) -> RemovabilityDimensions:
        """Computes RemovabilityDimensions for a single unit within video context."""
        vb = video_brain_data or {}
        unit_idx = next((i for i, u in enumerate(all_units) if u.unit_id == unit.unit_id), 0)
        prev_units = all_units[:unit_idx]
        next_units = all_units[unit_idx + 1:]

        u_tokens = tokenize_content_words(unit.text)
        u_text_lower = unit.text.lower()

        # 1. thesis_relevance
        thesis_rel = self._compute_thesis_relevance(u_tokens, u_text_lower, vb, claims_data)

        # 2. information_gain
        info_gain = self._compute_information_gain(u_tokens, prev_units)

        # 3. redundancy
        redundancy = self._compute_redundancy(u_tokens, prev_units)

        # 4. personality_value
        pers_val = self._compute_personality_value(u_text_lower, unit)

        # 5. humor_payoff
        humor_pay = self._compute_humor_payoff(unit, vb)

        # 6. story_value
        story_val = self._compute_story_value(u_text_lower, unit)

        # 7. setup_dependency
        setup_dep = self._compute_setup_dependency(unit, next_units)

        # 8. callback_dependency
        callback_dep = self._compute_callback_dependency(u_text_lower, prev_units)

        # 9. context_dependency
        context_dep = self._compute_context_dependency(u_text_lower)

        # 10. transition_importance
        trans_imp = self._compute_transition_importance(unit, all_units, unit_idx)

        # 11. pacing_cost
        pacing_cost = self._compute_pacing_cost(unit.duration, info_gain, pers_val)

        # 12. removal_coherence
        removal_coh = self._compute_removal_coherence(context_dep, setup_dep, trans_imp)

        return RemovabilityDimensions(
            thesis_relevance=round(thesis_rel, 3),
            information_gain=round(info_gain, 3),
            redundancy=round(redundancy, 3),
            personality_value=round(pers_val, 3),
            humor_payoff=round(humor_pay, 3),
            story_value=round(story_val, 3),
            setup_dependency=round(setup_dep, 3),
            callback_dependency=round(callback_dep, 3),
            context_dependency=round(context_dep, 3),
            transition_importance=round(trans_imp, 3),
            pacing_cost=round(pacing_cost, 3),
            removal_coherence=round(removal_coh, 3)
        )

    def _compute_thesis_relevance(
        self,
        u_tokens: List[str],
        u_text_lower: str,
        vb: Dict[str, Any],
        claims_data: Optional[List[Dict[str, Any]]]
    ) -> float:
        """Measures lexical and semantic connection to video thesis and topic."""
        thesis_text = ""
        topic_text = vb.get("actual_topic", "")
        main_thesis = vb.get("main_thesis")
        if main_thesis:
            thesis_text = main_thesis.get("text", "") if isinstance(main_thesis, dict) else getattr(main_thesis, "text", "")

        ref_tokens = tokenize_content_words(f"{thesis_text} {topic_text}")
        if not ref_tokens or not u_tokens:
            return 0.3

        overlap = sum(1 for w in u_tokens if any(difflib.SequenceMatcher(None, w, rw).ratio() >= 0.85 for rw in ref_tokens))
        ratio = overlap / max(1, len(u_tokens))

        # Check if unit contains supported core financial/statistical claims
        if claims_data:
            for cl in claims_data:
                cl_text = cl.get("text", "").lower()
                if any(w in cl_text for w in u_tokens[:5]):
                    if cl.get("claim_type") in ["STATISTICAL", "FINANCIAL"]:
                        ratio = max(ratio, 0.75)

        return min(1.0, max(0.05, ratio * 2.0))

    def _compute_information_gain(self, u_tokens: List[str], prev_units: List[EditorUnit]) -> float:
        """Measures fraction of novel content words introduced relative to all previous units."""
        if not u_tokens:
            return 0.1
        if not prev_units:
            return 0.95

        all_prev_tokens: Set[str] = set()
        for pu in prev_units:
            all_prev_tokens.update(tokenize_content_words(pu.text))

        novel_tokens = [w for w in u_tokens if w not in all_prev_tokens]
        gain = len(novel_tokens) / len(u_tokens)
        return min(1.0, max(0.05, gain))

    def _compute_redundancy(self, u_tokens: List[str], prev_units: List[EditorUnit]) -> float:
        """Measures if unit repeats an earlier unit's content without novel contribution."""
        if not u_tokens or not prev_units:
            return 0.0

        max_overlap = 0.0
        for pu in prev_units[-10:]:
            pu_tokens = tokenize_content_words(pu.text)
            if not pu_tokens:
                continue
            matched = sum(1 for w in u_tokens if w in pu_tokens)
            overlap = matched / len(u_tokens)
            if overlap > max_overlap:
                max_overlap = overlap

        if max_overlap >= 0.55:
            return min(1.0, max_overlap * 1.2)
        elif max_overlap >= 0.35:
            return 0.45
        return round(max_overlap * 0.5, 3)

    def _compute_personality_value(self, u_text_lower: str, unit: EditorUnit) -> float:
        """Evaluates presence of Otávio persona traits (irony, brazilian slang, skepticism)."""
        score = 0.10

        matches = sum(1 for term in PERSONA_VOCAB if term in u_text_lower)
        if matches >= 3:
            score += 0.45
        elif matches >= 1:
            score += 0.25

        if "eu fui pesquisar" in u_text_lower or "a gente quer entender" in u_text_lower:
            score += 0.25

        if unit.semantic_role in [SemanticRole.JOKE, SemanticRole.ANECDOTE]:
            score += 0.20

        return min(1.0, score)

    def _compute_humor_payoff(self, unit: EditorUnit, vb: Dict[str, Any]) -> float:
        """Measures comedic payoff, punchlines, and humorous digressions."""
        score = 0.05
        u_text_lower = unit.text.lower()

        # Check VideoBrain jokes timestamp overlap
        for jk in vb.get("jokes_and_punchlines", []):
            jk_start = jk.get("start_time", 0.0) if isinstance(jk, dict) else getattr(jk, "start_time", 0.0)
            jk_end = jk.get("end_time", 0.0) if isinstance(jk, dict) else getattr(jk, "end_time", 0.0)
            if max(0.0, min(unit.end_time, jk_end) - max(unit.start_time, jk_start)) >= 3.0:
                score = max(score, 0.90)

        # Check targeted punchline regexes
        if any(p.search(u_text_lower) for p in PUNCHLINE_PATTERNS):
            score = max(score, 0.70)

        if unit.semantic_role == SemanticRole.JOKE:
            score = max(score, 0.85)

        return min(1.0, score)

    def _compute_story_value(self, u_text_lower: str, unit: EditorUnit) -> float:
        """Measures narrative flow and storytelling progression."""
        score = 0.10
        if any(m in u_text_lower for m in NARRATIVE_STORY_MARKERS):
            score += 0.40

        if unit.semantic_role in [SemanticRole.ANECDOTE, SemanticRole.EXAMPLE]:
            score += 0.35

        return min(1.0, score)

    def _compute_setup_dependency(self, unit: EditorUnit, next_units: List[EditorUnit]) -> float:
        """Checks if subsequent units depend on entities/premises introduced here."""
        if not next_units:
            return 0.0

        u_tokens = set(tokenize_content_words(unit.text))
        if not u_tokens:
            return 0.1

        dep_score = 0.1
        for nu in next_units[:3]:
            nu_text_lower = nu.text.lower()
            if any(nu_text_lower.startswith(d) for d in DEICTIC_CONTEXT_STARTERS):
                dep_score += 0.3
            nu_tokens = set(tokenize_content_words(nu.text))
            shared = u_tokens.intersection(nu_tokens)
            if len(shared) >= 3:
                dep_score += 0.2

        return min(1.0, dep_score)

    def _compute_callback_dependency(self, u_text_lower: str, prev_units: List[EditorUnit]) -> float:
        """Checks if unit explicitly refers back to an earlier element."""
        if not prev_units:
            return 0.0
        if any(w in u_text_lower for w in ["como eu falei", "lembra que", "aquele cara que"]):
            return 0.85
        return 0.05

    def _compute_context_dependency(self, u_text_lower: str) -> float:
        """Measures grammatical/syntactic dependency on immediately preceding sentence."""
        if any(u_text_lower.startswith(d) for d in DEICTIC_CONTEXT_STARTERS):
            return 0.80
        if u_text_lower.startswith("e ") or u_text_lower.startswith("mas "):
            return 0.45
        return 0.15

    def _compute_transition_importance(self, unit: EditorUnit, all_units: List[EditorUnit], unit_idx: int) -> float:
        """Checks if unit bridges chapters or topics."""
        if unit.semantic_role == SemanticRole.TRANSITION:
            return 0.85

        if unit_idx > 0 and unit_idx < len(all_units) - 1:
            prev_ch = all_units[unit_idx - 1].chapter_id
            curr_ch = unit.chapter_id
            next_ch = all_units[unit_idx + 1].chapter_id
            if (prev_ch != curr_ch) or (curr_ch != next_ch):
                return 0.70

        return 0.10

    def _compute_pacing_cost(self, duration: float, info_gain: float, pers_val: float) -> float:
        """
        Pacing drag: proportional to duration, penalized when both information
        gain and personality value are low.
        """
        base_cost = min(1.0, duration / 45.0)
        density = (info_gain + pers_val) / 2.0
        pacing = base_cost * (1.1 - density)
        return min(1.0, max(0.05, pacing))

    def _compute_removal_coherence(self, context_dep: float, setup_dep: float, trans_imp: float) -> float:
        """Smoothness of excision."""
        total_entanglement = (context_dep * 0.4) + (setup_dep * 0.4) + (trans_imp * 0.2)
        coherence = 1.0 - total_entanglement
        return min(1.0, max(0.05, coherence))
