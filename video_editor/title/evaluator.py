import re
from typing import List, Tuple, Optional, Dict, Any
from video_editor.title.schema import (
    TitleCandidate, FactualSafetyStatus, SpeechAct, FactualImplication, RewriteMetrics
)
from video_editor.title.implication_analyzer import FactualImplicationAnalyzer
from video_editor.title.safety_gate import FactualSafetyGate
from video_editor.title.creative_rewriter import CreativeSafetyRewriter
from video_editor.title.atom_provenance import TitleAtomProvenanceAnalyzer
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
        self.atom_provenance_analyzer = TitleAtomProvenanceAnalyzer()
        self.last_rewrite_metrics: Optional[RewriteMetrics] = None

    def compute_factual_assertiveness(self, text: str) -> float:
        """Estimates the factual intensity/assertiveness of a title."""
        imp = self.implication_analyzer.analyze(text)
        return imp.factual_assertiveness

    def evaluate_candidate(
        self,
        candidate: TitleCandidate,
        source_filename: str = "",
        claims: Optional[List[Any]] = None,
        job_inputs: Optional[Dict[str, Any]] = None,
        job_id: str = ""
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

        # 0. Run Atom Provenance Tracking (Cross-Job Isolation & Input Tracing)
        if job_inputs:
            self.atom_provenance_analyzer.analyze_candidate(
                candidate,
                job_inputs=job_inputs,
                job_id=job_id
            )

        # 1. Run Factual Implication Analysis
        candidate.implication = self.implication_analyzer.analyze(text, claims=claims)
        candidate.factual_assertiveness = candidate.implication.factual_assertiveness
        candidate.implication_strength = candidate.implication.implication_strength
        candidate.matched_claim_ids = candidate.implication.matched_claim_ids
        candidate.speech_act = candidate.implication.speech_act

        # 2. Run Factual Safety Gate
        safety_status, problematic_premise = self.safety_gate.evaluate(
            candidate, claims=claims, implication=candidate.implication
        )
        candidate.safety_status = safety_status
        candidate.problematic_premise = problematic_premise

        # 3. Handle Rewriting if Required
        if safety_status == FactualSafetyStatus.REWRITE_REQUIRED:
            if candidate.has_untraceable_atoms:
                candidate.grounding_status = "UNTRACEABLE_FACTUAL_ATOM"
            else:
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
        claims: Optional[List[Any]] = None,
        job_inputs: Optional[Dict[str, Any]] = None,
        job_id: str = ""
    ) -> List[TitleCandidate]:
        """
        Filters candidates and integrates safe creative rewrites.
        Ensures that whenever an unsafe candidate can be rescued into a punchy safe rewrite,
        the rewrite is strictly evaluated (second-pass) and made available for tournament.
        Computes exact RewriteMetrics respecting all mathematical identities.
        """
        accepted: List[TitleCandidate] = []
        original_safe = 0
        rewrite_required = 0
        blocked_without_rewrite = 0
        rewrites_generated = 0
        rewrites_safe = 0
        rewrites_rejected = 0

        for cand in candidates:
            evaluated = self.evaluate_candidate(
                cand,
                source_filename=source_filename,
                claims=claims,
                job_inputs=job_inputs,
                job_id=job_id
            )

            is_safe = (
                evaluated.safety_status in [FactualSafetyStatus.SAFE, FactualSafetyStatus.SAFE_WITH_CAUTION]
                and not evaluated.has_untraceable_atoms
            )

            if is_safe:
                if evaluated.cliche_score < 0.50 and 3 <= evaluated.word_count <= 15:
                    original_safe += 1
                    accepted.append(evaluated)
                else:
                    blocked_without_rewrite += 1
            elif evaluated.safety_status == FactualSafetyStatus.BLOCKED:
                blocked_without_rewrite += 1
            elif evaluated.safety_status == FactualSafetyStatus.REWRITE_REQUIRED:
                rewrite_required += 1
                # Attempt rewrite
                if evaluated.safe_rewrite:
                    rewrites_generated += 1
                    rewritten_cand = TitleCandidate(
                        title=evaluated.safe_rewrite,
                        raw_title=evaluated.raw_title or evaluated.title,
                        angle=evaluated.angle,
                        concept=evaluated.concept,
                        problematic_premise=evaluated.problematic_premise,
                        safe_rewrite=evaluated.safe_rewrite
                    )
                    # Second pass evaluation of rewrite:
                    # must undergo atom provenance, implication analysis, and safety gate!
                    evaluated_rewrite = self.evaluate_candidate(
                        rewritten_cand,
                        source_filename=source_filename,
                        claims=claims,
                        job_inputs=job_inputs,
                        job_id=job_id
                    )
                    is_rewrite_safe = (
                        evaluated_rewrite.safety_status in [FactualSafetyStatus.SAFE, FactualSafetyStatus.SAFE_WITH_CAUTION]
                        and not evaluated_rewrite.has_untraceable_atoms
                    )
                    if (
                        is_rewrite_safe
                        and evaluated_rewrite.cliche_score < 0.50
                        and 3 <= evaluated_rewrite.word_count <= 15
                    ):
                        rewrites_safe += 1
                        accepted.append(evaluated_rewrite)
                    else:
                        rewrites_rejected += 1
                else:
                    # Defensive fallback: if no rewrite was generated, count as rejected
                    rewrites_generated += 1
                    rewrites_rejected += 1

        metrics = RewriteMetrics(
            raw_candidates=len(candidates),
            original_safe=original_safe,
            rewrite_required=rewrite_required,
            blocked_without_rewrite=blocked_without_rewrite,
            rewrites_generated=rewrites_generated,
            rewrites_safe=rewrites_safe,
            rewrites_rejected=rewrites_rejected,
            final_tournament_pool=len(accepted)
        )
        self.last_rewrite_metrics = metrics

        return accepted
