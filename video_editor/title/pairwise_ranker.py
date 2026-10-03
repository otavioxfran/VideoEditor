import re
import logging
from typing import List, Tuple, Optional, Dict, Any
from video_editor.title.schema import (
    TitleCandidate, KnowledgeBarrier, PairwiseWinner, PairwiseComparisonResult
)
from video_editor.brain.schema import VideoContextDoc
from video_editor.core.llm.provider import LLMProvider

logger = logging.getLogger(__name__)

# Universal generic templates that could apply to 100 different videos by replacing the subject
GENERIC_TEMPLATES = [
    (re.compile(r"^que porra aconteceu com\b", re.IGNORECASE), 0.85, "Template formulaico 'Que Porra Aconteceu com [X]'"),
    (re.compile(r"^o que (realmente )?(está por trás|aconteceu|ninguém te conta|você não sabe)\b", re.IGNORECASE), 0.80, "Template genérico de curiosidade"),
    (re.compile(r"^a história (oculta|secreta|completa|real)? de\b", re.IGNORECASE), 0.75, "Template biográfico genérico"),
    (re.compile(r"^o fim de\b", re.IGNORECASE), 0.70, "Template dramático genérico"),
    (re.compile(r"^por que todo mundo (está falando|começou a falar)\b", re.IGNORECASE), 0.75, "Template viral genérico"),
    (re.compile(r"^como .+ mudou tudo\b", re.IGNORECASE), 0.70, "Template de impacto genérico"),
    (re.compile(r"^o problema de\b", re.IGNORECASE), 0.65, "Template expositivo genérico"),
    (re.compile(r"^entenda o caso\b", re.IGNORECASE), 0.85, "Chamada jornalística genérica"),
    (re.compile(r"^a verdade sobre\b", re.IGNORECASE), 0.90, "Clichê clickbait proibido"),
    (re.compile(r"^o segredo de\b", re.IGNORECASE), 0.90, "Clichê clickbait proibido"),
]

# Knowledge barrier indicators
HIGH_BARRIER_TERMS = [
    r"\bfgc\b", r"\bsfn\b", r"\bbasileia\b", r"\bliquidação extrajudicial\b",
    r"\bresolução\b", r"\bmark to market\b", r"\bspread bancário\b"
]

MEDIUM_BARRIER_TERMS = [
    r"\bcdb\b", r"\bcdbs\b", r"\bcdi\b", r"\bbacen\b", r"\bselic\b",
    r"\bipca\b", r"\bpatrimônio líquido\b", r"\balavancagem\b"
]

class PairwiseCreativeRanker:
    """
    Ranks factually safe title candidates through pairwise tournament comparisons.
    Separates hard gates (which candidates passed earlier) from relative ranking.

    Evaluates 8 creative dimensions:
    1. curiosity_strength
    2. specificity
    3. contradiction_strength
    4. persona_authenticity
    5. oral_naturalness
    6. originality
    7. thesis_alignment
    8. memorability

    Applies penalties for:
    - genericness_penalty (templates usable on 100 topics)
    - knowledge_barrier (unexplained acronyms / technical finance jargon)
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider

    def analyze_candidate_attributes(
        self,
        candidate: TitleCandidate,
        video_context: Optional[VideoContextDoc] = None
    ) -> TitleCandidate:
        """
        Calculates fine-grained dimensional metrics, genericness, and knowledge barrier
        to eliminate binary saturation (1.0 vs 0.0) of persona_fit.
        """
        title = candidate.title.strip()
        lower = title.lower()

        # 1. Knowledge Barrier
        if any(re.search(pat, lower) for pat in HIGH_BARRIER_TERMS):
            candidate.knowledge_barrier = KnowledgeBarrier.HIGH
        elif any(re.search(pat, lower) for pat in MEDIUM_BARRIER_TERMS):
            candidate.knowledge_barrier = KnowledgeBarrier.MEDIUM
        else:
            candidate.knowledge_barrier = KnowledgeBarrier.LOW

        # 2. Genericness Score (Template detection)
        gen_score = 0.0
        for pat, score, _ in GENERIC_TEMPLATES:
            if pat.search(lower):
                gen_score = max(gen_score, score)

        # Unique grounded features reduce genericness
        has_specific_data = bool(re.search(r"\b\d+([,\.]\d+)?%|\bR\$\s*\d+|\b\d+\s*(bilh|milh)", lower))
        has_unique_juxtaposition = any(k in lower for k in ["por amizade", "100% da confusão", "meio brasil", "pequeno demais"])
        if has_specific_data or has_unique_juxtaposition:
            gen_score = max(0.0, gen_score - 0.40)
        elif gen_score == 0.0:
            # Baseline genericness if no template hit: check if it's very abstract
            words = lower.split()
            if len(words) <= 4 and not has_specific_data:
                gen_score = 0.30
            else:
                gen_score = 0.15

        candidate.genericness_score = round(gen_score, 2)

        # 3. Specificity Score
        spec = 0.35
        if has_specific_data:
            spec += 0.40
        if any(ent.lower() in lower for ent in ["banco master", "daniel vorcaro", "vorcaro", "master"]):
            spec += 0.20
        if any(w in lower for w in ["cdb", "cdbs", "fgc", "agências", "ativos", "investidores"]):
            spec += 0.15
        candidate.specificity_score = min(1.0, round(spec, 2))

        # 4. Originality Score
        orig = 0.60
        if gen_score >= 0.60:
            orig -= 0.35
        if has_unique_juxtaposition:
            orig += 0.30
        if candidate.angle in ["CONTRADIÇÃO", "OBSERVAÇÃO_DEADPAN", "METÁFORA_ABSURDA"]:
            orig += 0.10
        candidate.originality_score = min(1.0, max(0.1, round(orig, 2)))

        # 5. Persona Authenticity Score (Fine-grained, non-binary)
        auth = 0.65
        # Conversational / irreverent Otávio markers
        if any(w in lower for w in ["porra", "merda", "deu ruim", "mano", "né", "tá ligado"]):
            auth += 0.20
        if any(k in lower for k in ["por amizade", "tão longe", "confusão", "pequeno demais", "comprou meio brasil"]):
            auth += 0.15
        if candidate.angle in ["OBSERVAÇÃO_DEADPAN", "CONTRADIÇÃO"]:
            auth += 0.10
        if candidate.cliche_score > 0.0:
            auth -= candidate.cliche_score * 0.40
        candidate.persona_fit_score = min(1.0, max(0.2, round(auth, 2)))

        # 6. Oral Naturalness Score
        oral = 0.70
        word_count = len(title.split())
        if 5 <= word_count <= 9:
            oral += 0.20
        elif word_count > 12:
            oral -= 0.20
        if ":" in title or "." in title or "?" in title:
            oral += 0.10
        candidate.oral_naturalness_score = min(1.0, round(oral, 2))

        # 7. Contradiction Score
        contra = 0.40
        if any(w in lower for w in ["mas", "porém", "100% da confusão", "por amizade", "tão longe", "pequeno demais", "sem agências"]):
            contra += 0.40
        if "0,6%" in lower or "140%" in lower:
            contra += 0.20
        candidate.contradiction_score = min(1.0, round(contra, 2))

        # 8. Curiosity Score
        curiosity = 0.50
        if title.endswith("?"):
            curiosity += 0.25
        if any(lower.startswith(q) for q in ["por que ", "como ", "quem ", "o que ", "que porra"]):
            curiosity += 0.20
        if has_unique_juxtaposition or has_specific_data:
            curiosity += 0.15
        candidate.curiosity_score = min(1.0, round(curiosity, 2))

        # 9. Thesis Alignment Score
        align = 0.60
        if video_context:
            topic_lower = video_context.actual_topic.lower()
            if any(t in lower for t in topic_lower.split()):
                align += 0.20
            if "banco" in lower or "master" in lower:
                align += 0.15
        else:
            if "master" in lower or "banco" in lower or "vorcaro" in lower:
                align += 0.25
        candidate.thesis_alignment_score = min(1.0, round(align, 2))

        # 10. Memorability Score
        mem = 0.50
        if candidate.originality_score >= 0.70:
            mem += 0.20
        if candidate.contradiction_score >= 0.70:
            mem += 0.15
        if 4 <= word_count <= 8:
            mem += 0.15
        candidate.memorability_score = min(1.0, round(mem, 2))

        return candidate

    def compute_dimensional_vector(self, candidate: TitleCandidate) -> Dict[str, float]:
        """Returns the dictionary of 8 creative dimensions and 2 penalties."""
        # Penalty factors
        gen_penalty = round(candidate.genericness_score * 0.20, 3)
        barrier_penalty = 0.0
        if candidate.knowledge_barrier == KnowledgeBarrier.HIGH:
            barrier_penalty = 0.08
        elif candidate.knowledge_barrier == KnowledgeBarrier.MEDIUM:
            barrier_penalty = 0.04

        return {
            "curiosity_strength": candidate.curiosity_score,
            "specificity": candidate.specificity_score,
            "contradiction_strength": candidate.contradiction_score,
            "persona_authenticity": candidate.persona_fit_score,
            "oral_naturalness": candidate.oral_naturalness_score,
            "originality": candidate.originality_score,
            "thesis_alignment": candidate.thesis_alignment_score,
            "memorability": candidate.memorability_score,
            "genericness_penalty": gen_penalty,
            "knowledge_barrier_penalty": barrier_penalty
        }

    def compute_composite_creative_score(self, candidate: TitleCandidate) -> float:
        """
        Computes a strictly bounded baseline score in [0.0, 1.0].
        Weights sum to exactly 1.00 before penalties.
        """
        vec = self.compute_dimensional_vector(candidate)
        pos_score = (
            0.14 * vec["curiosity_strength"] +
            0.16 * vec["specificity"] +
            0.14 * vec["contradiction_strength"] +
            0.16 * vec["persona_authenticity"] +
            0.10 * vec["oral_naturalness"] +
            0.12 * vec["originality"] +
            0.09 * vec["thesis_alignment"] +
            0.09 * vec["memorability"]
        )
        total = pos_score - vec["genericness_penalty"] - vec["knowledge_barrier_penalty"]
        # Strictly clamped to [0.0, 1.0]
        return round(min(1.0, max(0.0, total)), 3)

    def compare(
        self,
        candidate_a: TitleCandidate,
        candidate_b: TitleCandidate,
        video_context: Optional[VideoContextDoc] = None
    ) -> PairwiseComparisonResult:
        """
        Compares two candidates pairwise (A vs B) across creative dimensions.
        Returns A_BETTER, B_BETTER, or TIE with an insightful rationale.
        """
        vec_a = self.compute_dimensional_vector(candidate_a)
        vec_b = self.compute_dimensional_vector(candidate_b)

        score_a = self.compute_composite_creative_score(candidate_a)
        score_b = self.compute_composite_creative_score(candidate_b)
        delta = round(score_a - score_b, 3)

        decisive_reasons = []

        # Compare specificity and genericness
        spec_diff = candidate_a.specificity_score - candidate_b.specificity_score
        gen_diff = candidate_b.genericness_score - candidate_a.genericness_score  # positive if A is less generic
        contra_diff = candidate_a.contradiction_score - candidate_b.contradiction_score
        persona_diff = candidate_a.persona_fit_score - candidate_b.persona_fit_score
        barrier_diff = (
            (1 if candidate_b.knowledge_barrier == KnowledgeBarrier.HIGH else 0) -
            (1 if candidate_a.knowledge_barrier == KnowledgeBarrier.HIGH else 0)
        )

        if delta >= 0.035:
            winner = PairwiseWinner.A_BETTER
            adv = []
            if spec_diff >= 0.20:
                adv.append(f"maior especificidade ({candidate_a.specificity_score:.2f} vs {candidate_b.specificity_score:.2f})")
            if gen_diff >= 0.20:
                adv.append("evita fórmula genérica/template universal")
            if contra_diff >= 0.20:
                adv.append("contradição conceitual mais evidente")
            if persona_diff >= 0.15:
                adv.append("maior autenticidade na persona (ironia/humor seco)")
            if barrier_diff > 0:
                adv.append(f"menor barreira de conhecimento ({candidate_a.knowledge_barrier.value} vs {candidate_b.knowledge_barrier.value})")

            reason = f"A supera B por {', '.join(adv) if adv else 'melhor equilíbrio de curiosidade e originalidade'}."
        elif delta <= -0.035:
            winner = PairwiseWinner.B_BETTER
            adv = []
            if -spec_diff >= 0.20:
                adv.append(f"maior especificidade ({candidate_b.specificity_score:.2f} vs {candidate_a.specificity_score:.2f})")
            if -gen_diff >= 0.20:
                adv.append("evita fórmula genérica/template universal")
            if -contra_diff >= 0.20:
                adv.append("contradição conceitual mais evidente")
            if -persona_diff >= 0.15:
                adv.append("maior autenticidade na persona (ironia/humor seco)")
            if barrier_diff < 0:
                adv.append(f"menor barreira de conhecimento ({candidate_b.knowledge_barrier.value} vs {candidate_a.knowledge_barrier.value})")

            reason = f"B supera A por {', '.join(adv) if adv else 'melhor equilíbrio de curiosidade e originalidade'}."
        else:
            winner = PairwiseWinner.TIE
            reason = "Empate técnico: ambos têm apelo editorial complementar em curiosidade e persona."

        return PairwiseComparisonResult(
            title_a=candidate_a.title,
            title_b=candidate_b.title,
            winner=winner,
            reason=reason,
            score_a=score_a,
            score_b=score_b,
            dimension_scores_a=vec_a,
            dimension_scores_b=vec_b,
            net_advantage=delta
        )

    def rank_candidates(
        self,
        survivors: List[TitleCandidate],
        video_context: Optional[VideoContextDoc] = None,
        top_pool_size: int = 10
    ) -> Tuple[List[TitleCandidate], List[TitleCandidate], List[PairwiseComparisonResult]]:
        """
        Executes the optimized ranking pipeline:
        1. Analyzes attributes on all survivors.
        2. Pre-ranks using cheap heuristic composite score to form the Top 10 pool.
        3. Runs pairwise tournament among the Top 10 pool.
        4. Calculates strictly normalized relative_rank_score in [0.0, 1.0].
        5. Returns (ranked_top_10, all_pre_ranked, comparisons).
        """
        if not survivors:
            return [], [], []

        # 1. Attribute Analysis & Pre-Ranking
        for cand in survivors:
            self.analyze_candidate_attributes(cand, video_context=video_context)

        # Sort all survivors by baseline composite score descending
        pre_ranked = sorted(survivors, key=lambda c: self.compute_composite_creative_score(c), reverse=True)

        # Deduplicate exact title strings so tournament slots are not wasted on identical strings
        unique_survivors: List[TitleCandidate] = []
        seen_titles = set()
        for cand in pre_ranked:
            norm = cand.title.strip().lower()
            if norm not in seen_titles:
                seen_titles.add(norm)
                unique_survivors.append(cand)

        # 2. Select Top Pool (e.g. 10 candidates)
        pool = unique_survivors[:top_pool_size]
        comparisons: List[PairwiseComparisonResult] = []

        # Reset pairwise stats
        for c in pool:
            c.pairwise_wins = 0
            c.pairwise_losses = 0
            c.pairwise_ties = 0
            c.tournament_points = 0

        # 3. Pairwise Tournament
        n = len(pool)
        for i in range(n):
            for j in range(i + 1, n):
                res = self.compare(pool[i], pool[j], video_context=video_context)
                comparisons.append(res)
                if res.winner == PairwiseWinner.A_BETTER:
                    pool[i].pairwise_wins += 1
                    pool[i].tournament_points += 3
                    pool[j].pairwise_losses += 1
                elif res.winner == PairwiseWinner.B_BETTER:
                    pool[j].pairwise_wins += 1
                    pool[j].tournament_points += 3
                    pool[i].pairwise_losses += 1
                else:
                    pool[i].pairwise_ties += 1
                    pool[j].pairwise_ties += 1
                    pool[i].tournament_points += 1
                    pool[j].tournament_points += 1

        # 4. Strict Normalization to [0.0, 1.0]
        max_possible_points = max(1, (n - 1) * 3) if n > 1 else 3
        for cand in pool:
            heuristic = self.compute_composite_creative_score(cand)
            tourney_ratio = cand.tournament_points / max_possible_points
            # Blended relative rank score: 70% tournament performance, 30% heuristic baseline
            rank_score = round(0.70 * tourney_ratio + 0.30 * heuristic, 3)
            cand.relative_rank_score = min(1.0, max(0.0, rank_score))

        # Sort pool by relative_rank_score descending, then tournament points
        ranked_pool = sorted(
            pool,
            key=lambda c: (c.relative_rank_score, c.tournament_points, c.pairwise_wins),
            reverse=True
        )

        return ranked_pool, unique_survivors, comparisons
