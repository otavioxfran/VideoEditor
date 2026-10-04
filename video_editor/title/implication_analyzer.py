import re
from typing import List, Optional, Tuple, Dict, Any
from video_editor.title.schema import FactualImplication, SpeechAct

class FactualImplicationAnalyzer:
    """
    Deconstructs title candidates into explicit/implied factual claims,
    presuppositions, named entities, legal characterizations, and speech acts.
    Applies the 'Reasonable Reader Inference' test:
    'Se uma pessoa que não viu o vídeo ler apenas este título, qual afirmação
    sobre pessoas, empresas ou eventos ela provavelmente acreditará que está sendo feita?'
    """

    KNOWN_ENTITIES = [
        "banco master", "master", "fgc", "fundo garantidor", "daniel vorcaro",
        "vorcaro", "bacen", "banco central", "cdb", "cdbs", "governo", "brasil",
        "empresa x", "empresa alpha", "empresa beta", "selic", "pt", "lula", "bolsonaro",
        "apostas", "bets", "igreja", "nubank"
    ]

    LEGAL_CRIME_PATTERNS = [
        r"\bgolpe\b", r"\bfraude\b", r"\bfraudeiro\b", r"\besquema ponzi\b",
        r"\bponzi\b", r"\bcrime\b", r"\bladr[ãa]o\b", r"\broubo\b",
        r"\broubou\b", r"\bdesvio\b", r"\bpir[âa]mide\b", r"\blavagem\b",
        r"\bestelionato\b", r"\bcorrup[çc][ãa]o\b", r"\bcometeu crime\b",
        r"\bcometeu fraude\b"
    ]

    PUBLIC_MONEY_PATTERNS = [
        r"\bdinheiro p[úu]blico\b", r"\bdinheiro do povo\b", r"\bverba p[úu]blica\b",
        r"\bcofres p[úu]blicos\b", r"\bpovo paga\b", r"\bbolso do povo\b",
        r"\bquem pagou a conta\b", r"\bconta do povo\b"
    ]

    PROOF_CONFIRMATION_PATTERNS = [
        r"\bo dado que prova\b", r"\ba prova de que\b", r"\bprovou que\b",
        r"\best[áa] provado\b", r"\bprova conclusiva\b", r"\bprova definitiva\b"
    ]

    TOTALIZING_PATTERNS = [
        r"\btodo mundo foi enganado\b", r"\bperderam tudo\b", r"\bquebrou a aposentadoria\b",
        r"\bpagam as contas\b", r"\btodos foram enganados\b"
    ]

    SATIRE_HYPERBOLE_INDICATORS = [
        r"\bpequeno demais pra\b", r"\b100% da confus[ãa]o\b", r"\bpor amizade\b",
        r"\bvirou fuma[çc]a\b", r"\bcomprou meio brasil\b", r"\bteria sido demitid\w*\b",
        r"\bmerda\b", r"\bporra\b", r"\bque porra\b", r"\bningu[ée]m viu\b",
        r"\bdeu ruim\b", r"\bd[áa] merda\b"
    ]

    def analyze(self, title: str, claims: Optional[List[Any]] = None) -> FactualImplication:
        trimmed = title.strip()
        lower = trimmed.lower()

        # 1. Identify Named Entities
        found_entities = [ent.title() for ent in self.KNOWN_ENTITIES if ent in lower]
        if claims:
            for c in claims:
                ents = getattr(c, "entities", []) or []
                for e in ents:
                    if e.lower() in lower and e.title() not in found_entities:
                        found_entities.append(e.title())

        # 2. Identify Legal / Crime Characterizations
        found_legal = []
        for pat in self.LEGAL_CRIME_PATTERNS:
            match = re.search(pat, lower)
            if match:
                found_legal.append(match.group(0))

        # 3. Identify Proof / Confirmation Claims
        found_proof = []
        for pat in self.PROOF_CONFIRMATION_PATTERNS:
            match = re.search(pat, lower)
            if match:
                found_proof.append(match.group(0))

        # 4. Identify Totalizing Claims
        found_totalizing = []
        for pat in self.TOTALIZING_PATTERNS:
            match = re.search(pat, lower)
            if match:
                found_totalizing.append(match.group(0))

        # 5. Extract Presuppositions (especially inside questions)
        presuppositions: List[str] = []
        is_question = trimmed.endswith("?") or any(lower.startswith(q) for q in ["como ", "por que ", "o que ", "quem ", "qual ", "onde ", "que porra "])

        if is_question:
            # E.g. "Por que o FGC não protegeu?" -> Presupposes "O FGC não protegeu"
            match_pq_nao = re.search(r"por que (?:o|a|os|as)?\s*([a-z\s]+?)\s*n[ãa]o\s+([a-z\s]+)\??", lower)
            if match_pq_nao:
                subject = match_pq_nao.group(1).strip()
                verb = match_pq_nao.group(2).strip()
                presuppositions.append(f"{subject} não {verb}")

            # E.g. "Por que Fulano roubou o banco?" -> Presupposes "Fulano roubou o banco"
            match_pq_crime = re.search(r"por que\s+([a-z\s]+?)\s+(roubou|assaltou|desviou|enganou|matou|quebrou|lesou|fraudou)\s+([a-z\s]+)\??", lower)
            if match_pq_crime:
                subj = match_pq_crime.group(1).strip()
                act = match_pq_crime.group(2).strip()
                target = match_pq_crime.group(3).strip()
                presuppositions.append(f"{subj} {act} {target}")

            # E.g. "Por Que o Mercado Temia a Taxa a 15%?" -> Presupposes "O mercado temia a taxa a 15%"
            match_pq_predicate = re.search(r"por que (?:o|a|os|as)?\s*([a-z\s]+?)\s+(temia|subiu|caiu|comprou|virou|perdeu|adotou)\s+([a-z\s0-9%.,]+)\??", lower)
            if match_pq_predicate:
                subj = match_pq_predicate.group(1).strip()
                verb = match_pq_predicate.group(2).strip()
                obj = match_pq_predicate.group(3).strip()
                presuppositions.append(f"{subj} {verb} {obj}")

            # E.g. "Como X Roubou o Banco?" -> Presupposes "X roubou o banco"
            match_como_crime = re.search(r"como\s+([a-z\s]+?)\s+(roubou|assaltou|desviou|enganou|quebrou|lesou|fraudou)\s+([a-z\s]+)\??", lower)
            if match_como_crime:
                presuppositions.append(f"{match_como_crime.group(1).strip()} {match_como_crime.group(2).strip()} {match_como_crime.group(3).strip()}")

            # E.g. "Por que o FGC protegeu o fraudeiro?" -> Presupposes "Alguém é fraudeiro/golpe"
            if any(term in lower for term in ["fraudeiro", "golpe", "crime", "ladrão"]):
                presuppositions.append("A instituição ou pessoa cometeu crime/fraude estabelecida")

        # Public money presuppositions
        for pat in self.PUBLIC_MONEY_PATTERNS:
            if re.search(pat, lower) and ("quem" not in lower):
                presuppositions.append("Recursos públicos/governamentais foram utilizados")

        # 6. Determine Speech Act
        speech_act = self._classify_speech_act(trimmed, lower, is_question, bool(found_legal), bool(found_proof))

        # 7. Extract Literal & Implied Claims and Reputational Implication
        literal_claims: List[str] = []
        implied_claims: List[str] = []
        entity_implications: Dict[str, str] = {}
        reputational_implication: Optional[str] = None

        if "comprou meio brasil" in lower or ("em silêncio" in lower and "comprou" in lower):
            implied_claims.append("Aquisição ou controle econômico/político de ativos e influência em escala extraordinária e em segredo")
            reputational_implication = "Sugere aquisição desmedida ou oculta de ativos/poder sem transparência pública."
            if "Daniel Vorcaro" in found_entities:
                entity_implications["Daniel Vorcaro"] = "Adquiriu influência/ativos desmedidos em silêncio"

        if found_legal:
            if speech_act == SpeechAct.LITERAL_FACT:
                literal_claims.append(f"Imputação fática direta de conduta delitiva: {', '.join(found_legal)}")
                reputational_implication = f"Acusação formal ou direta de prática de {', '.join(found_legal)}."
            else:
                implied_claims.append(f"Insinuação ou menção de conduta imprópria: {', '.join(found_legal)}")
                if not reputational_implication:
                    reputational_implication = f"Insinuação de envolvimento em {', '.join(found_legal)}."

        if any(re.search(p, lower) for p in self.PUBLIC_MONEY_PATTERNS) and "quem" not in lower:
            if speech_act == SpeechAct.LITERAL_FACT:
                literal_claims.append("Afirmação de utilização de dinheiro público no resgate bancário")
            else:
                implied_claims.append("Sugestão de custo suportado pelo dinheiro do povo/público")
            entity_implications["FGC"] = "Utiliza dinheiro ou orçamento governamental público"

        if found_proof:
            literal_claims.append("Alegação expressa de existência de prova documental conclusiva")

        if found_totalizing:
            implied_claims.append("Alegação totalizante de perda ou engano financeiro generalizado")

        # 8. Match claims from FactSafeContext or ClaimItem list
        matched_claim_ids: List[str] = []
        if claims:
            for c in claims:
                cid = getattr(c, "claim_id", None) or getattr(c, "id", "")
                norm_text = (getattr(c, "normalized_claim", "") or getattr(c, "text", "")).lower()
                c_ents = [e.lower() for e in (getattr(c, "entities", []) or [])]

                # Match by entity
                has_entity_match = any(e in lower for e in c_ents) if c_ents else False

                # Match by numbers / percentage with strict numeric normalization
                has_num_match = False
                from video_editor.title.atom_provenance import normalize_number_str
                c_nums = re.findall(r"\b\d+(?:[.,]\d+)?%?", norm_text)
                title_nums = re.findall(r"\b\d+(?:[.,]\d+)?%?", lower)
                for num in c_nums:
                    norm_c_num = normalize_number_str(num)
                    for t_num in title_nums:
                        # Only match if both are percent or both are plain numbers
                        if ("%" in num) == ("%" in t_num):
                            if norm_c_num == normalize_number_str(t_num) or (len(num) >= 3 and num in lower):
                                has_num_match = True
                                break
                    if has_num_match:
                        break

                # Match by crime / legal keywords
                has_crime_match = any(term in norm_text for term in found_legal) if found_legal else False

                # Match by general token overlap
                title_words = set(re.findall(r"\b\w{4,}\b", lower))
                claim_words = set(re.findall(r"\b\w{4,}\b", norm_text))
                common_words = title_words.intersection(claim_words)
                has_token_overlap = len(common_words) >= 2 or (len(common_words) >= 1 and (has_entity_match or has_num_match))

                if has_entity_match or has_num_match or has_crime_match or has_token_overlap:
                    if cid and cid not in matched_claim_ids:
                        matched_claim_ids.append(cid)

        # 9. Apply Reasonable Reader Inference Test
        reader_inference = self._derive_reasonable_reader_inference(
            trimmed, lower, speech_act, found_entities, literal_claims, implied_claims, presuppositions, found_legal, found_proof
        )

        # 10. Compute Factual Assertiveness & Implication Strength
        assertiveness = self._compute_assertiveness(
            trimmed, lower, speech_act, bool(found_legal), bool(presuppositions), bool(reputational_implication), bool(found_proof)
        )

        implication_strength = assertiveness
        if speech_act == SpeechAct.RHETORICAL_QUESTION and not presuppositions:
            implication_strength = 0.25
        elif speech_act in [SpeechAct.METAPHOR, SpeechAct.SATIRE, SpeechAct.HYPERBOLE]:
            implication_strength = 0.35 if not reputational_implication else 0.65

        return FactualImplication(
            literal_title=trimmed,
            literal_claims=literal_claims,
            implied_claims=implied_claims,
            presuppositions=presuppositions,
            reasonable_reader_inference=reader_inference,
            named_entities=list(set(found_entities)),
            named_entity_implications=entity_implications,
            legal_characterizations=list(set(found_legal)),
            reputational_implication=reputational_implication,
            factual_assertiveness=assertiveness,
            implication_strength=round(implication_strength, 2),
            speech_act=speech_act,
            related_claim_ids=matched_claim_ids,
            matched_claim_ids=matched_claim_ids
        )

    def _derive_reasonable_reader_inference(
        self,
        trimmed: str,
        lower: str,
        speech_act: SpeechAct,
        entities: List[str],
        literal: List[str],
        implied: List[str],
        presuppositions: List[str],
        legal: List[str],
        proof: List[str]
    ) -> str:
        """
        Dynamically answers: 'Se uma pessoa que não viu o vídeo ler apenas este título,
        qual afirmação sobre pessoas, empresas ou eventos ela provavelmente acreditará que está sendo feita?'
        """
        if proof:
            return "O leitor infere que o vídeo apresentará um dado factual que comprova de maneira irrefutável a tese."

        if presuppositions:
            return f"O leitor infere como premissa factual consumada que: {'; '.join(presuppositions)}."

        if legal and speech_act == SpeechAct.LITERAL_FACT:
            ent_str = f" sobre {', '.join(entities)}" if entities else ""
            return f"O leitor entende como acusação fática categórica de prática de {', '.join(legal)}{ent_str}."

        if legal and speech_act != SpeechAct.LITERAL_FACT:
            return f"O leitor compreende uma insinuação ou questionamento crítico sobre conduta suspeita envolvendo {', '.join(legal)}."

        if literal:
            return f"O leitor entende literalmente que: {'; '.join(literal)}."

        if implied:
            return f"O leitor entende a sugestão implícita de que: {'; '.join(implied)}."

        if speech_act == SpeechAct.RHETORICAL_QUESTION:
            ent_str = f" sobre {', '.join(entities)}" if entities else ""
            return f"O leitor compreende uma pergunta investigativa aberta{ent_str} sem imputação de fato consumado."

        if speech_act in [SpeechAct.METAPHOR, SpeechAct.SATIRE, SpeechAct.HYPERBOLE]:
            return "O leitor compreende uma metáfora ou provocação editorial de humor sobre a dinâmica abordada."

        return "O leitor compreende uma observação ou comentário editorial analítico."

    def _classify_speech_act(
        self,
        trimmed: str,
        lower: str,
        is_question: bool,
        has_legal: bool,
        has_proof: bool
    ) -> SpeechAct:
        if is_question:
            return SpeechAct.RHETORICAL_QUESTION

        # Check for Metaphor or Satire / Hyperbole
        if any(re.search(pat, lower) for pat in self.SATIRE_HYPERBOLE_INDICATORS):
            if "confusão" in lower or "brasil" in lower or "amizade" in lower:
                return SpeechAct.METAPHOR
            return SpeechAct.SATIRE

        # Humor / swear expressions in title (e.g. "a merda do banco", "que porra")
        if "merda" in lower or "porra" in lower:
            return SpeechAct.OPINION

        # Proof assertions are literal claims
        if has_proof:
            return SpeechAct.LITERAL_FACT

        # If it makes a hard declarative legal or financial claim without metaphor
        if has_legal or any(re.search(pat, lower) for pat in self.PUBLIC_MONEY_PATTERNS):
            if any(re.search(v, lower) for v in [r"\bera\b", r"\b[eé]\b", r"\bfoi\b", r"\bevidenciaram\b", r"\bpagam\b"]):
                return SpeechAct.LITERAL_FACT

        # Declarative past indicative verbs
        if any(re.search(v, lower) for v in [r"\bquebrou\b", r"\bdestruiu\b", r"\bfaliu\b", r"\bperderam tudo\b", r"\bcometeu\b", r"\bchegou a\b"]):
            return SpeechAct.LITERAL_FACT

        return SpeechAct.OPINION

    def _compute_assertiveness(
        self,
        trimmed: str,
        lower: str,
        speech_act: SpeechAct,
        has_legal: bool,
        has_presuppositions: bool,
        has_reputation: bool,
        has_proof: bool
    ) -> float:
        if speech_act in [SpeechAct.METAPHOR, SpeechAct.SATIRE, SpeechAct.HYPERBOLE]:
            if has_reputation:
                return 0.60
            return 0.25

        if speech_act == SpeechAct.RHETORICAL_QUESTION:
            if has_presuppositions or has_reputation:
                return 0.65
            return 0.20

        if speech_act == SpeechAct.OPINION:
            return 0.45

        # LITERAL_FACT: high assertiveness
        score = 0.70
        if has_legal:
            score += 0.20
        if has_proof:
            score += 0.20
        if any(re.search(pat, lower) for pat in self.PUBLIC_MONEY_PATTERNS):
            score += 0.15
        if re.search(r"\b(tudo|100%|de todos|completamente|irrefut[áa]vel)\b", lower):
            score += 0.10

        return min(1.0, round(score, 2))
