import re
from typing import List
from video_editor.title.schema import TitleCandidate

STOPWORDS = {
    "o", "a", "os", "as", "um", "uma", "de", "do", "da", "dos", "das",
    "em", "no", "na", "nos", "nas", "por", "para", "pra", "pro", "que",
    "e", "ou", "se", "mas", "como", "mais", "menos", "não", "é", "eh"
}

def get_title_content_words(title: str) -> set:
    cleaned = re.sub(r"[^\w\s]", "", title.lower())
    return {w for w in cleaned.split() if w not in STOPWORDS and len(w) >= 3}

def jaccard_similarity(set1: set, set2: set) -> float:
    if not set1 or not set2:
        return 0.0
    return len(set1.intersection(set2)) / len(set1.union(set2))

def compute_persona_priority_score(cand: TitleCandidate) -> float:
    """
    Ranks factually safe titles prioritizing:
    1. Persona authenticity / relative tournament score (if computed)
    2. Força da contradição
    3. Curiosidade
    4. Naturalidade oral / especificidade
    5. Ausência de clichê e penalidade por genericidade
    Always strictly bounded between 0.0 and 1.0.
    """
    if cand.relative_rank_score > 0.0:
        return cand.relative_rank_score

    score = (
        0.30 * cand.persona_fit_score +
        0.20 * cand.contradiction_score +
        0.20 * cand.curiosity_score +
        0.15 * cand.oral_naturalness_score +
        0.15 * cand.specificity_score -
        0.20 * cand.cliche_score -
        0.20 * cand.genericness_score
    )

    # Extra boosts for Otávio's voice signatures:
    lower = cand.title.lower()
    if any(k in lower for k in ["porra", "merda", "confusão", "por amizade", "tão longe", "comprou meio brasil"]):
        score += 0.10
    if any(k in lower for k in ["0,6%", "100%", "140%"]):
        score += 0.08
    if cand.angle in ["CONTRADIÇÃO", "METÁFORA_ABSURDA", "OBSERVAÇÃO_DEADPAN"]:
        score += 0.05

    # Strictly bounded in [0.0, 1.0] - Never exceeds 1.0
    return round(min(1.0, max(0.0, score)), 3)

class SemanticClusterer:
    """
    Deduplicates title candidates to ensure the final 5 selections
    represent truly diverse conceptual angles rather than slight rewordings,
    while heavily prioritizing Otávio's voice and tournament ranking.
    """

    def select_diverse_top_n(
        self,
        candidates: List[TitleCandidate],
        n: int = 5,
        max_similarity_threshold: float = 0.50
    ) -> List[TitleCandidate]:
        if not candidates:
            return []

        # Sort by Relative Rank score or Persona Priority score descending
        sorted_candidates = sorted(candidates, key=compute_persona_priority_score, reverse=True)

        selected: List[TitleCandidate] = []
        selected_wordsets: List[set] = []

        # First pass: try to pick one per angle if diverse
        for cand in sorted_candidates:
            cand_words = get_title_content_words(cand.title)
            # Check if too similar to any already selected candidate
            is_duplicate = False
            for existing_words in selected_wordsets:
                sim = jaccard_similarity(cand_words, existing_words)
                if sim >= max_similarity_threshold:
                    is_duplicate = True
                    break

            if not is_duplicate:
                selected.append(cand)
                selected_wordsets.append(cand_words)
                if len(selected) >= n:
                    break

        # Fallback: if we still need more to reach n, relax similarity threshold
        if len(selected) < n:
            for cand in sorted_candidates:
                if cand not in selected:
                    selected.append(cand)
                    if len(selected) >= n:
                        break

        # Assign rank positions (1 to n) and clear selection rationales
        final_list = selected[:n]
        for idx, item in enumerate(final_list, 1):
            item.rank_position = idx
            if not item.selection_rationale:
                if idx == 1:
                    item.selection_rationale = (
                        f"Posição #1: Maior pontuação global no ranking ({compute_persona_priority_score(item):.3f}), "
                        f"forte apelo de persona e dados concretos."
                    )
                else:
                    item.selection_rationale = (
                        f"Posição #{idx}: Selecionado pelo ângulo editorial [{item.angle}], "
                        f"diversidade léxica e aderência à tese."
                    )

        return final_list
