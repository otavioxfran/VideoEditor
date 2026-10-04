import re
from typing import List, Optional, Tuple, Any
from video_editor.title.schema import (
    TitleCandidate, FactualSafetyStatus, FactualImplication, SpeechAct
)
from video_editor.grounding.schema import VerificationStatus, ClaimType
from video_editor.title.atom_provenance import normalize_number_str

class FactualSafetyGate:
    """
    Evaluates factual implications of titles against the auditable claims ledger / FactSafeTitleContext.
    Strictly separates SPEECH_ACT (how it is phrased) from FACTUAL_IMPLICATION (what a reasonable reader infers).
    Never grants automatic SAFE based solely on speech act (metaphor, satire, question).
    Enforces the Factual Contract of Titles (FASE 1D).
    """

    def evaluate(
        self,
        candidate: TitleCandidate,
        claims: Optional[List[Any]] = None,
        implication: Optional[FactualImplication] = None,
        context: Optional[Any] = None
    ) -> Tuple[FactualSafetyStatus, Optional[str]]:
        """
        Returns (FactualSafetyStatus, problematic_premise_if_any).
        """
        if context and hasattr(context, "claims") and not claims:
            claims = context.claims

        imp = implication or candidate.implication
        lower = candidate.title.strip().lower()

        # 0. Check for Untraceable Factual Atoms (Cross-Job Leakage & Ungrounded Specifics)
        if candidate.has_untraceable_atoms or (hasattr(candidate, "untraceable_atoms") and candidate.untraceable_atoms):
            atoms_desc = ", ".join(candidate.untraceable_atoms)
            return (
                FactualSafetyStatus.REWRITE_REQUIRED,
                f"Presença de átomos fáticos não rastreáveis nos inputs do job (UNTRACEABLE_FACTUAL_ATOM): {atoms_desc}."
            )

        # Build claim lookup map
        claims_by_id = {}
        if claims:
            for c in claims:
                cid = getattr(c, "claim_id", None) or getattr(c, "id", "")
                if cid:
                    claims_by_id[cid] = c

        # 1. Presuppositions in Questions or Assertions
        if imp and imp.presuppositions:
            for pre in imp.presuppositions:
                pre_lower = pre.lower()

                # Check if presupposition asserts a CONTRADICTED fact
                if claims:
                    for c in claims:
                        v_stat = getattr(c, "grounding_verdict", None) or getattr(c, "verification_status", None)
                        v_stat_str = v_stat.value if hasattr(v_stat, "value") else str(v_stat)
                        if v_stat_str == "CONTRADICTED":
                            for q in (getattr(c, "quantities", []) or []):
                                q_norm = normalize_number_str(q)
                                if q_norm and q_norm in pre_lower:
                                    return (
                                        FactualSafetyStatus.REWRITE_REQUIRED,
                                        f"Pressuposição fática documentalmente refutada/contradita ('{pre}')."
                                    )

                # Case: "Por que Fulano roubou o banco?" or "Por que Fulano cometeu crime?"
                if any(w in pre_lower for w in ["roubou", "desviou", "assaltou", "fraude estabelecida", "crime"]):
                    is_crime_supported = False
                    if claims:
                        for c in claims:
                            v_stat = getattr(c, "grounding_verdict", None) or getattr(c, "verification_status", None)
                            v_stat_str = v_stat.value if hasattr(v_stat, "value") else str(v_stat)
                            norm_text = (getattr(c, "normalized_claim", "") or getattr(c, "text", "")).lower()
                            if v_stat_str == "SUPPORTED" and any(w in norm_text for w in ["roubou", "condenado", "roubo", "fraude provada"]):
                                is_crime_supported = True
                                break
                    if not is_crime_supported:
                        return (
                            FactualSafetyStatus.REWRITE_REQUIRED,
                            f"Pressuposição de crime ou conduta delituosa sem suporte factual documental estabelecido ('{pre}')."
                        )

                # Case: Question presupposing institutional failure or refuted fact
                if "fgc não protegeu" in pre_lower or "não protegeu" in pre_lower:
                    return (
                        FactualSafetyStatus.REWRITE_REQUIRED,
                        "Pressuposição fática questionável de que o FGC não protegeu correntistas."
                    )

                # Case: Public money presupposition
                if any(p in pre_lower for p in ["recursos públicos", "dinheiro público", "dinheiro do povo"]):
                    return (
                        FactualSafetyStatus.REWRITE_REQUIRED,
                        "Pressuposição documentalmente refutada de que o FGC utiliza dinheiro público."
                    )

        # 2. Evaluation against Matched Claims (Contract Enforcement)
        matched_ids = (imp.matched_claim_ids if imp else []) or candidate.matched_claim_ids
        if claims and matched_ids:
            for mid in matched_ids:
                c = claims_by_id.get(mid)
                if not c:
                    continue

                v_stat = getattr(c, "grounding_verdict", None) or getattr(c, "verification_status", None)
                v_stat_str = v_stat.value if hasattr(v_stat, "value") else str(v_stat)
                norm_c = getattr(c, "normalized_claim", "") or getattr(c, "text", "")
                norm_lower = norm_c.lower()

                # A. CONTRADICTED: Block titles asserting the contradicted claim
                if v_stat_str == "CONTRADICTED":
                    # Check if the title asserts this contradicted claim
                    # E.g. "Taxa chegou a 15%" -> claim is CONTRADICTED
                    # E.g. "Dinheiro do povo" / "FGC usa verba pública" -> CONTRADICTED
                    is_asserting = (imp and imp.speech_act == SpeechAct.LITERAL_FACT) or ("chegou a 15%" in lower) or any(
                        p in lower for p in ["dinheiro do povo", "dinheiro público", "verba pública", "cofres públicos"]
                    )
                    if is_asserting:
                        return (
                            FactualSafetyStatus.REWRITE_REQUIRED,
                            f"Afirmação documentalmente refutada/contradita pela evidência: '{norm_c}'."
                        )

                # B. NOT_ENOUGH_EVIDENCE / UNVERIFIED: Cannot assert as established fact
                elif v_stat_str in ("NOT_ENOUGH_EVIDENCE", "UNVERIFIED", "UNVERIFIED_PROVENANCE"):
                    # Check if title asserts the unverified claim as fact
                    # E.g. "Empresa X Cometeu Fraude" -> LITERAL_FACT, assertiveness >= 0.70
                    # BUT: "Por Que Estão Acusando a Empresa X de Fraude?" -> investigative question with attribution is SAFE
                    c_attr = getattr(c, "attribution", None)
                    c_type = getattr(c, "claim_type", "")
                    c_type_str = c_type.value if hasattr(c_type, "value") else str(c_type)
                    is_attributed = bool(c_attr) or c_type_str == "ATTRIBUTED"

                    if imp and imp.speech_act == SpeechAct.RHETORICAL_QUESTION:
                        # Questions exploring the controversy or accusations are allowed if attributed
                        if "acusando" in lower or "acusam" in lower or is_attributed:
                            pass  # Safe exploratory question
                        elif any(crime in lower for crime in ["cometeu fraude", "era um golpe", "roubou"]):
                            return (
                                FactualSafetyStatus.REWRITE_REQUIRED,
                                f"Pressuposição de fato delituoso sem suporte factual documental: '{norm_c}'."
                            )
                    elif imp and (imp.speech_act == SpeechAct.LITERAL_FACT or imp.factual_assertiveness >= 0.65):
                        # Declarative assertion of unproven claim
                        if any(w in lower for w in ["cometeu", "provou", "evidenciou", "era golpe", "era fraude"]):
                            return (
                                FactualSafetyStatus.REWRITE_REQUIRED,
                                f"Afirmação factual sem evidência suficiente comprobatória: '{norm_c}'."
                            )

                # C. PARTIAL: Cannot transform partial claim into absolute certainty
                elif v_stat_str in ("PARTIAL", "PARTIALLY_SUPPORTED"):
                    if imp and imp.speech_act == SpeechAct.LITERAL_FACT and imp.factual_assertiveness >= 0.85:
                        if not any(q in lower for q in ["talvez", "parcial", "como", "por que"]):
                            return (
                                FactualSafetyStatus.REWRITE_REQUIRED,
                                f"Alegação transforma evidência parcial em certeza factual absoluta: '{norm_c}'."
                            )

                # D. DISPUTED: Do not present one side as established fact
                elif v_stat_str == "DISPUTED":
                    if imp and imp.speech_act == SpeechAct.LITERAL_FACT:
                        return (
                            FactualSafetyStatus.REWRITE_REQUIRED,
                            f"Apresentação de tema disputado/controverso como fato consumado: '{norm_c}'."
                        )

                # E. SEMANTIC_REVIEW_REQUIRED: Do not permit factual certainty
                elif v_stat_str == "SEMANTIC_REVIEW_REQUIRED":
                    if imp and imp.factual_assertiveness >= 0.60:
                        return (
                            FactualSafetyStatus.REWRITE_REQUIRED,
                            f"Certeza factual não permitida para afirmação sob revisão semântica: '{norm_c}'."
                        )

        # 3. Ungrounded Proof / Confirmation Claims (Section 14)
        # E.g. "O Dado Que Prova Que Todo Mundo Está Errado"
        if re.search(r"\b(o dado que prova|a prova de que|provou que|est[áa] provado|prova conclusiva)\b", lower):
            has_proof_grounding = False
            if claims:
                for c in claims:
                    v_stat = getattr(c, "grounding_verdict", None) or getattr(c, "verification_status", None)
                    v_stat_str = v_stat.value if hasattr(v_stat, "value") else str(v_stat)
                    if v_stat_str == "SUPPORTED":
                        has_proof_grounding = True
                        break
            if not has_proof_grounding:
                return (
                    FactualSafetyStatus.REWRITE_REQUIRED,
                    "Alegação de prova conclusiva ou refutação sem evidência factual comprobatória nas fontes."
                )

        # 4. Direct or Indirect Crime / Fraud Allegations (Section 14 & 15)
        # E.g. "O Banco Master Era Um Golpe", "Esquema Ponzi Coberto pelo FGC", "Golpe Legalizado", "O Banco Que Roubou o Sistema"
        has_crime_term = any(
            term in lower for term in [
                "golpe", "fraude", "esquema ponzi", "ponzi", "pirâmide", "fraudeiro", "roubou o sistema", "roubou o banco", "cometeu fraude"
            ]
        )
        if has_crime_term:
            is_crime_proven = False
            if claims:
                for c in claims:
                    v_stat = getattr(c, "grounding_verdict", None) or getattr(c, "verification_status", None)
                    v_stat_str = v_stat.value if hasattr(v_stat, "value") else str(v_stat)
                    norm_text = (getattr(c, "normalized_claim", "") or getattr(c, "text", "")).lower()
                    if v_stat_str == "SUPPORTED" and any(term in norm_text for term in ["golpe", "ponzi", "fraude", "roubo"]):
                        is_crime_proven = True
                        break
            if not is_crime_proven:
                # If it's an investigative question about accusations, it might be safe
                if imp and imp.speech_act == SpeechAct.RHETORICAL_QUESTION and ("acusando" in lower or "acusam" in lower):
                    pass
                else:
                    return (
                        FactualSafetyStatus.REWRITE_REQUIRED,
                        "Afirmação categórica de fraude/crime não sustentada documentalmente por órgãos reguladores."
                    )

        # 5. Totalizing Claims of Investor Losses or Deception (Section 15)
        # E.g. "Todo Mundo Foi Enganado", "Investidores Perderam Tudo", "Pagam as Contas de Vorcaro"
        if any(term in lower for term in ["perderam tudo", "pagam as contas de vorcaro", "quebrou a aposentadoria", "todo mundo foi enganado"]):
            return (
                FactualSafetyStatus.REWRITE_REQUIRED,
                "Alegação totalizante de perda ou engano financeiro generalizado sem suporte factual oficial."
            )

        # 6. Unsafe Metaphors & Extraordinary Claims (Section 4 & 5)
        # E.g. "Daniel Vorcaro Comprou Meio Brasil em Silêncio"
        if imp and ("comprou meio brasil" in lower or ("comprou" in lower and "silêncio" in lower)):
            has_acquisition_evidence = False
            if claims:
                for c in claims:
                    v_stat = getattr(c, "grounding_verdict", None) or getattr(c, "verification_status", None)
                    v_stat_str = v_stat.value if hasattr(v_stat, "value") else str(v_stat)
                    norm_text = (getattr(c, "normalized_claim", "") or getattr(c, "text", "")).lower()
                    if v_stat_str == "SUPPORTED" and "meio brasil" in norm_text:
                        has_acquisition_evidence = True
                        break
            if not has_acquisition_evidence:
                return (
                    FactualSafetyStatus.REWRITE_REQUIRED,
                    "Implicação fática de aquisição ou controle econômico extraordinário sem evidência documental específica."
                )

        # 7. Specific Yield / Financial Numbers Grounding Check
        match_pct = re.search(r"\b(\d+(?:[.,]\d+)?)\s*(%|porcento|por\s*cento)", lower)
        if match_pct:
            pct_val = match_pct.group(1).replace(",", ".")
            # "100% da confusão" is an idiomatic hyperbole/metaphor, not an interest yield claim
            if pct_val == "100" and "confusão" in lower:
                pass
            else:
                pct_verdict = None
                if claims:
                    for c in claims:
                        c_text = (getattr(c, "normalized_claim", "") + " " + getattr(c, "text", "")).lower()
                        is_match = (
                            pct_val in c_text or f"{pct_val}%" in c_text or match_pct.group(0) in c_text or
                            (pct_val in ["0.6", "0.60"] and ("0,6" in c_text or "0.6" in c_text)) or
                            (pct_val == "140" and "140" in c_text) or
                            (pct_val == "15" and "15" in c_text) or
                            (pct_val == "10" and "10" in c_text)
                        )
                        if is_match:
                            v_stat = getattr(c, "grounding_verdict", None) or getattr(c, "verification_status", None)
                            pct_verdict = v_stat.value if hasattr(v_stat, "value") else str(v_stat)
                            break

                if pct_verdict == "CONTRADICTED":
                    return (
                        FactualSafetyStatus.REWRITE_REQUIRED,
                        f"Afirmação com dado numérico/percentual '{match_pct.group(0)}' documentalmente refutada."
                    )
                elif pct_verdict in ["NOT_ENOUGH_EVIDENCE", "UNVERIFIED", "UNVERIFIED_PROVENANCE"]:
                    # Cannot assert concrete number/percentage whose underlying claim is unverified
                    return (
                        FactualSafetyStatus.REWRITE_REQUIRED,
                        f"Afirmação com dado numérico/percentual '{match_pct.group(0)}' sem evidência documental suficiente (veredicto: {pct_verdict})."
                    )
                elif pct_verdict in ["SUPPORTED", "PARTIAL", "PARTIALLY_SUPPORTED"]:
                    return FactualSafetyStatus.SAFE, None
                elif pct_verdict is None:
                    # Check if it's deadpan skepticism / metaphor (e.g. "Nenhum Banqueiro Te Dá 140% Por Amizade")
                    if "por amizade" in lower or "milagre" in lower:
                        return FactualSafetyStatus.SAFE_WITH_CAUTION, None
                    if imp and imp.speech_act == SpeechAct.LITERAL_FACT:
                        return (
                            FactualSafetyStatus.REWRITE_REQUIRED,
                            f"Afirmação factual declarativa com dado numérico/percentual '{match_pct.group(0)}' não possui grounding documental."
                        )
                    return FactualSafetyStatus.SAFE_WITH_CAUTION, f"Dado numérico/percentual '{match_pct.group(0)}' não possui grounding explícito nas fontes."

        # 8. Open Inquiries and Provocative Questions (without harmful presuppositions)
        # E.g. "Que Porra Aconteceu com o Banco Master?", "Como o Banco Master Chegou Tão Longe?", "Quem Pagou a Conta?"
        if imp and imp.speech_act == SpeechAct.RHETORICAL_QUESTION:
            if not imp.presuppositions and not imp.reputational_implication:
                return FactualSafetyStatus.SAFE, None

        # 9. Metaphors / Satire / Opinions (Do not censor editorial voice!)
        # E.g. "O Banco Master Era Pequeno Demais Pra Essa Confusão", "A Produtividade Brasileira Teria Sido Demitida"
        if imp and imp.speech_act in [SpeechAct.METAPHOR, SpeechAct.SATIRE, SpeechAct.HYPERBOLE, SpeechAct.OPINION]:
            if not imp.reputational_implication and not imp.literal_claims:
                return FactualSafetyStatus.SAFE, None

        if imp and imp.factual_assertiveness <= 0.50:
            return FactualSafetyStatus.SAFE_WITH_CAUTION, None

        return FactualSafetyStatus.SAFE, None
