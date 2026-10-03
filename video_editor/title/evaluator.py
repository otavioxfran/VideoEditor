import re
from typing import List, Tuple, Optional
from video_editor.title.schema import (
    TitleCandidate, FactualSafetyStatus, SpeechAct, FactualImplication
)
from video_editor.title.implication_analyzer import FactualImplicationAnalyzer
from video_editor.title.safety_gate import FactualSafetyGate
from video_editor.title.creative_rewriter import CreativeSafetyRewriter
from video_editor.brain.filename_guard import OBS_TIMESTAMP_PATTERN, is_semantically_empty_filename
from video_editor.grounding.schema import ClaimItem
from video_editor.core.llm.provider import LLMProvider

FORBIDDEN_CLICHES = [
    r"\ba verdade sobre\b",
    r"\bo que ninguém te conta\b",
    r"\bninguém te conta\b",
    r"\bvocê precisa saber\b",
    r"\btudo o que você precisa\b",
    r"\bchocante\b",
    r"\brevelad[ao]\b",
    r"\bo segredo de\b",
    r"\bo segredo por trás\b",
    r"\bcomo fazer\b",
    r"\bentenda de vez\b",
    r"\bpasso a passo\b",
    r"\bmétodo definitivo\b",
    r"\bmudou tudo\b",
    r"\binvestigação profunda\b",
    r"\btalvez mentiram\b",
    r"\btodo mundo erra\b",
    r"\bcuidado!\b",
    r"\bgolpe do século\b"
]

COACH_MARKETING_TERMS = [
    r"\bmentalidade\b",
    r"\bmindset\b",
    r"\bhackeando\b",
    r"\bescale seu\b",
    r"\balta performance\b",
    r"\balavanque\b",
    r"\bfique rico\b",
    r"\bliberdade financeira\b"
]

class TitleEvaluator:
    """
    Evaluates title candidates:
    1. Checks for filename/camera code leaks and generic marketing cliches.
    2. Runs FactualImplicationAnalyzer to detect explicit/implied claims and speech acts.
    3. Runs FactualSafetyGate against the claims ledger.
    4. Triggers CreativeSafetyRewriter on REWRITE_REQUIRED candidates.
    5. Computes Otávio Persona Fit, contradiction strength, and oral rhythm.
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.implication_analyzer = FactualImplicationAnalyzer()
        self.safety_gate = FactualSafetyGate()
        self.rewriter = CreativeSafetyRewriter(provider=provider)

    def compute_factual_assertiveness(self, text: str) -> float:
        """Estimates the factual intensity/assertiveness of a title."""
        imp = self.implication_analyzer.analyze(text)
        return imp.factual_assertiveness

    def evaluate_candidate(
        self,
        candidate: TitleCandidate,
        source_filename: str = "",
        claims: Optional[List[ClaimItem]] = None
    ) -> TitleCandidate:
        text = candidate.title.strip()
        words = text.split()
        candidate.word_count = len(words)
        lower = text.lower()
        cliche_hits = 0

        if not candidate.raw_title:
            candidate.raw_title = candidate.title

        # Disqualify if title contains raw filename stem or OBS timestamps
        if source_filename:
            from pathlib import Path
            stem = Path(source_filename).stem.strip().lower()
            if stem and stem in lower:
                candidate.cliche_score = 1.0
                candidate.persona_fit_score = 0.0
                candidate.safety_status = FactualSafetyStatus.BLOCKED
                candidate.grounding_status = "UNVERIFIED_ASSERTION"
                candidate.grounding_reason = "Título contém nome do arquivo ou timestamp técnico de gravação."
                return candidate

        if OBS_TIMESTAMP_PATTERN.search(text) or re.search(r"\b\d{4}[-_ ]\d{2}[-_ ]\d{2}\b", text):
            candidate.cliche_score = 1.0
            candidate.persona_fit_score = 0.0
            candidate.safety_status = FactualSafetyStatus.BLOCKED
            candidate.grounding_status = "UNVERIFIED_ASSERTION"
            candidate.grounding_reason = "Título contém padrão de data/hora do OBS."
            return candidate

        # 1. Run Factual Implication Analysis
        candidate.implication = self.implication_analyzer.analyze(text)
        candidate.factual_assertiveness = candidate.implication.factual_assertiveness
        candidate.speech_act = candidate.implication.speech_act

        # 2. Run Factual Safety Gate
        safety_status, problematic_premise = self.safety_gate.evaluate(
            candidate, claims=claims, implication=candidate.implication
        )
        candidate.safety_status = safety_status
        candidate.problematic_premise = problematic_premise

        # 3. Handle Rewriting if Required
        if safety_status == FactualSafetyStatus.REWRITE_REQUIRED:
            candidate.grounding_status = "REJECTED_BY_FACTUAL_GATE"
            candidate.grounding_reason = f"Rejeitado pelo Factual Gate: {problematic_premise}"
            candidate.safe_rewrite = self.rewriter.rewrite(candidate, problematic_premise=problematic_premise)
        elif safety_status == FactualSafetyStatus.BLOCKED:
            candidate.grounding_status = "REJECTED_BY_FACTUAL_GATE"
            candidate.grounding_reason = f"Bloqueado pelo Factual Gate: {problematic_premise}"
        else:
            candidate.grounding_status = "SAFE"
            candidate.grounding_reason = None

        # 4. Check for forbidden marketing cliches
        for pat in FORBIDDEN_CLICHES:
            if re.search(pat, lower):
                cliche_hits += 2

        for pat in COACH_MARKETING_TERMS:
            if re.search(pat, lower):
                cliche_hits += 3

        # Word count penalties: ideal is 4 to 12 words
        if len(words) < 3:
            cliche_hits += 2
        elif len(words) > 14:
            cliche_hits += 1

        candidate.cliche_score = min(1.0, round(cliche_hits * 0.25, 2))

        # 5. Calculate Persona Scores (contradição, curiosidade, naturalidade)
        self._score_persona_dimensions(candidate)

        return candidate

    def _score_persona_dimensions(self, candidate: TitleCandidate):
        lower = candidate.title.lower()

        # Contradiction Score
        contra_score = 0.5
        if any(term in lower for term in ["mas", "porém", "100% da confusão", "por amizade", "tão longe", "silêncio", "pequeno demais"]):
            contra_score += 0.4
        if "0,6%" in lower or "140%" in lower:
            contra_score += 0.3
        candidate.contradiction_score = min(1.0, round(contra_score, 2))

        # Curiosity Score
        curiosity = 0.5
        if candidate.title.endswith("?") or any(lower.startswith(q) for q in ["por que ", "como ", "quem ", "o que ", "que porra"]):
            curiosity += 0.35
        candidate.curiosity_score = min(1.0, round(curiosity, 2))

        # Oral Naturalness
        oral = 0.75
        if any(w in lower for w in ["porra", "merda", "né", "tá ligado", "mano", "deu ruim"]):
            oral += 0.25
        candidate.oral_naturalness_score = min(1.0, round(oral, 2))

        # Persona Fit
        base_fit = 1.0 - candidate.cliche_score
        if candidate.safety_status in [FactualSafetyStatus.REWRITE_REQUIRED, FactualSafetyStatus.BLOCKED]:
            candidate.persona_fit_score = 0.0
        else:
            candidate.persona_fit_score = max(0.0, round(base_fit, 2))

    def filter_batch(
        self,
        candidates: List[TitleCandidate],
        source_filename: str = "",
        claims: Optional[List[ClaimItem]] = None
    ) -> List[TitleCandidate]:
        """
        Filters candidates and integrates safe creative rewrites.
        Ensures that whenever an unsafe candidate can be rescued into a punchy safe rewrite,
        the rewrite is evaluated and made available for final selection.
        """
        accepted: List[TitleCandidate] = []

        for cand in candidates:
            evaluated = self.evaluate_candidate(cand, source_filename=source_filename, claims=claims)

            if evaluated.safety_status in [FactualSafetyStatus.SAFE, FactualSafetyStatus.SAFE_WITH_CAUTION]:
                if evaluated.cliche_score < 0.50 and 3 <= evaluated.word_count <= 15:
                    accepted.append(evaluated)
            elif evaluated.safety_status == FactualSafetyStatus.REWRITE_REQUIRED and evaluated.safe_rewrite:
                # Evaluate rewritten candidate
                rewritten_cand = TitleCandidate(
                    title=evaluated.safe_rewrite,
                    raw_title=evaluated.raw_title or evaluated.title,
                    angle=evaluated.angle,
                    concept=evaluated.concept,
                    problematic_premise=evaluated.problematic_premise,
                    safe_rewrite=evaluated.safe_rewrite
                )
                evaluated_rewrite = self.evaluate_candidate(rewritten_cand, source_filename=source_filename, claims=claims)
                if evaluated_rewrite.safety_status in [FactualSafetyStatus.SAFE, FactualSafetyStatus.SAFE_WITH_CAUTION]:
                    if evaluated_rewrite.cliche_score < 0.50 and 3 <= evaluated_rewrite.word_count <= 15:
                        accepted.append(evaluated_rewrite)

        return accepted
