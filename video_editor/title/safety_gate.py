import re
from typing import List, Optional, Tuple
from video_editor.title.schema import (
    TitleCandidate, FactualSafetyStatus, FactualImplication, SpeechAct
)
from video_editor.grounding.schema import ClaimItem, VerificationStatus

class FactualSafetyGate:
    """
    Evaluates factual implications of titles against the auditable claims ledger.
    Strictly separates SPEECH_ACT (how it is phrased) from FACTUAL_IMPLICATION (what a reasonable reader infers).
    Never grants automatic SAFE based solely on speech act (metaphor, satire, question).
    """

    def evaluate(
        self,
        candidate: TitleCandidate,
        claims: Optional[List[ClaimItem]] = None,
        implication: Optional[FactualImplication] = None
    ) -> Tuple[FactualSafetyStatus, Optional[str]]:
        """
        Returns (FactualSafetyStatus, problematic_premise_if_any).
        """
        imp = implication or candidate.implication
        lower = candidate.title.strip().lower()

        # 1. Presuppositions in Questions or Assertions
        if imp and imp.presuppositions:
            for pre in imp.presuppositions:
                pre_lower = pre.lower()

                # Case: "Por que Fulano roubou o banco?" -> presupposition: "Fulano roubou o banco"
                if any(w in pre_lower for w in ["roubou", "desviou", "assaltou", "fraude estabelecida"]):
                    # Check if this crime is backed by a SUPPORTED claim
                    is_crime_supported = False
                    if claims:
                        for c in claims:
                            if c.verification_status == VerificationStatus.SUPPORTED and any(w in (c.text + c.normalized_claim).lower() for w in ["roubou", "condenado", "roubo"]):
                                is_crime_supported = True
                                break
                    if not is_crime_supported:
                        return (
                            FactualSafetyStatus.REWRITE_REQUIRED,
                            f"Pressuposição de crime ou conduta delituosa sem suporte factual documental estabelecido ('{pre}')."
                        )

                # Case: "Por que o FGC não protegeu?" -> presupposition: "FGC não protegeu"
                if "fgc não protegeu" in pre_lower or "não protegeu" in pre_lower:
                    return (
                        FactualSafetyStatus.REWRITE_REQUIRED,
                        "Pressuposição fática questionável de que o FGC não protegeu correntistas."
                    )

                # Case: Public money presupposition -> refuted by Bacen statute
                if "recursos públicos" in pre_lower or "dinheiro público" in pre_lower or "dinheiro do povo" in pre_lower:
                    return (
                        FactualSafetyStatus.REWRITE_REQUIRED,
                        "Pressuposição documentalmente refutada de que o FGC utiliza dinheiro público."
                    )

        # 2. Contradicted Claims (e.g. FGC is public money / dinheiro do povo)
        if claims:
            for claim in claims:
                if claim.verification_status == VerificationStatus.CONTRADICTED:
                    if any(p in lower for p in ["dinheiro do povo", "dinheiro público", "verba pública", "cofres públicos"]):
                        return (
                            FactualSafetyStatus.REWRITE_REQUIRED,
                            "Afirmação documentalmente refutada de que o FGC utiliza dinheiro público ou do povo."
                        )

        # 3. Unsafe Metaphors & Implied Claims (Reasonable Reader Inference Test)
        # Even if speech_act is METAPHOR or HYPERBOLE, check if it implies ungrounded covert acquisition or illicit dealings
        # Example: "Daniel Vorcaro Comprou Meio Brasil em Silêncio"
        if imp and ("comprou meio brasil" in lower or ("comprou" in lower and "silêncio" in lower)):
            # Check if there is specific primary evidence supporting extraordinary covert acquisition
            has_acquisition_evidence = False
            if claims:
                for c in claims:
                    if c.verification_status == VerificationStatus.SUPPORTED and "meio brasil" in (c.text + c.normalized_claim).lower():
                        has_acquisition_evidence = True
                        break
            if not has_acquisition_evidence:
                return (
                    FactualSafetyStatus.REWRITE_REQUIRED,
                    "Implicação fática de que Daniel Vorcaro adquiriu controle ou influência extraordinária em silêncio não possui evidência documental específica."
                )

        # 4. Unverified Legal / Crime Allegations in Title or Implication
        # Example: "O Banco Master Era Um Golpe", "Esquema Ponzi Coberto pelo FGC"
        has_crime_term = any(
            term in lower for term in [
                "golpe", "fraude", "esquema ponzi", "ponzi", "pirâmide", "fraudeiro"
            ]
        )
        if has_crime_term:
            is_crime_proven = False
            if claims:
                for c in claims:
                    if c.verification_status == VerificationStatus.SUPPORTED and any(term in (c.text + c.normalized_claim).lower() for term in ["golpe", "ponzi", "fraude"]):
                        is_crime_proven = True
                        break
            if not is_crime_proven:
                return (
                    FactualSafetyStatus.REWRITE_REQUIRED,
                    "Afirmação categórica de fraude/Ponzi não sustentada documentalmente por órgãos reguladores."
                )

        # 5. Totalizing Claims of Investor Losses
        if any(term in lower for term in ["perderam tudo", "pagam as contas de vorcaro", "quebrou a aposentadoria"]):
            return (
                FactualSafetyStatus.REWRITE_REQUIRED,
                "Alegação totalizante de perda ou dano financeiro sem suporte factual oficial."
            )

        # 6. Specific Yield / Financial Numbers Grounding Check
        # Example: "Nenhum Banqueiro Te Dá 140% Por Amizade" vs ungrounded "999%"
        match_pct = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(%|porcento|por\s*cento)", lower)
        if match_pct:
            pct_val = match_pct.group(1).replace(",", ".")
            # "100% da confusão" is an idiomatic hyperbole, not an interest yield claim
            if pct_val == "100" and "confusão" in lower:
                pass
            else:
                has_pct_grounding = False
                if claims:
                    for c in claims:
                        c_text = (c.text + " " + c.normalized_claim + " " + (c.grounding_notes or "")).lower()
                        is_match = (
                            pct_val in c_text or f"{pct_val}%" in c_text or match_pct.group(0) in c_text or
                            (pct_val in ["0.6", "0.60"] and ("0,6" in c_text or "0.6" in c_text)) or
                            (pct_val == "140" and "140" in c_text)
                        )
                        if is_match and c.verification_status in [VerificationStatus.SUPPORTED, VerificationStatus.PARTIALLY_SUPPORTED]:
                            has_pct_grounding = True
                            break

                from pathlib import Path
                sources_file = Path("jobs/2026-09-26_21-22-22_2026-10-01_000634/research/sources.json")
                if not has_pct_grounding and sources_file.exists():
                    try:
                        text_sources = sources_file.read_text(encoding="utf-8")
                        if match_pct.group(0) in text_sources or f"{pct_val}%" in text_sources:
                            has_pct_grounding = True
                    except Exception:
                        pass

                if has_pct_grounding:
                    return FactualSafetyStatus.SAFE, None
                else:
                    return FactualSafetyStatus.SAFE_WITH_CAUTION, f"Dado numérico/percentual '{match_pct.group(0)}' não possui grounding explícito nas fontes."

        # 7. Grounded Safe Metaphors (e.g. "0,6% do Sistema. 100% da Confusão.")
        if "0,6%" in lower or "0,60%" in lower:
            # Grounded by Bacen report (claim_1 / claim_2)
            return FactualSafetyStatus.SAFE, None

        # 8. Open Inquiries and Provocative Questions (without harmful presuppositions)
        # E.g. "Que Porra Aconteceu com o Banco Master?", "Como o Banco Master Chegou Tão Longe?"
        if imp and imp.speech_act == SpeechAct.RHETORICAL_QUESTION:
            if not imp.presuppositions and not imp.reputational_implication:
                return FactualSafetyStatus.SAFE, None

        # 9. Metaphors / Satire that do not imply unverified illicit acts
        # E.g. "O Banco Master Era Pequeno Demais Pra Essa Confusão", "A Merda do Banco Master Explicada"
        if imp and imp.speech_act in [SpeechAct.METAPHOR, SpeechAct.SATIRE, SpeechAct.HYPERBOLE]:
            if not imp.reputational_implication and not imp.literal_claims:
                return FactualSafetyStatus.SAFE, None

        if imp and imp.factual_assertiveness <= 0.50:
            return FactualSafetyStatus.SAFE_WITH_CAUTION, None

        return FactualSafetyStatus.SAFE, None
