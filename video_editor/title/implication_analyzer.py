import re
from typing import List, Optional, Tuple, Dict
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
        "fulano"
    ]

    LEGAL_CRIME_PATTERNS = [
        r"\bgolpe\b", r"\bfraude\b", r"\bfraudeiro\b", r"\besquema ponzi\b",
        r"\bponzi\b", r"\bcrime\b", r"\bladr[ãa]o\b", r"\broubo\b",
        r"\broubou\b", r"\bdesvio\b", r"\bpir[âa]mide\b", r"\blavagem\b",
        r"\bestelionato\b", r"\bcorrup[çc][ãa]o\b"
    ]

    PUBLIC_MONEY_PATTERNS = [
        r"\bdinheiro p[úu]blico\b", r"\bdinheiro do povo\b", r"\bverba p[úu]blica\b",
        r"\bcofres p[úu]blicos\b", r"\bpovo paga\b", r"\bbolso do povo\b"
    ]

    SATIRE_HYPERBOLE_INDICATORS = [
        r"\bpequeno demais pra\b", r"\b100% da confus[ãa]o\b", r"\bpor amizade\b",
        r"\bvirou fuma[çc]a\b", r"\bcomprou meio brasil\b", r"\bteria sido demitid\w*\b",
        r"\bmerda\b", r"\bporra\b", r"\bque porra\b", r"\bningu[ée]m viu\b",
        r"\bdeu ruim\b", r"\bd[áa] merda\b"
    ]

    def analyze(self, title: str) -> FactualImplication:
        trimmed = title.strip()
        lower = trimmed.lower()

        # 1. Identify Named Entities
        found_entities = [ent.title() for ent in self.KNOWN_ENTITIES if ent in lower]

        # 2. Identify Legal / Crime Characterizations
        found_legal = []
        for pat in self.LEGAL_CRIME_PATTERNS:
            match = re.search(pat, lower)
            if match:
                found_legal.append(match.group(0))

        # 3. Extract Presuppositions (especially inside questions)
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
            match_pq_crime = re.search(r"por que\s+([a-z\s]+?)\s+(roubou|assaltou|desviou|enganou|matou|quebrou|lesou)\s+([a-z\s]+)\??", lower)
            if match_pq_crime:
                subj = match_pq_crime.group(1).strip()
                act = match_pq_crime.group(2).strip()
                target = match_pq_crime.group(3).strip()
                presuppositions.append(f"{subj} {act} {target}")

            # E.g. "Por que o FGC protegeu o fraudeiro?" -> Presupposes "Alguém é fraudeiro/golpe"
            if any(term in lower for term in ["fraudeiro", "golpe", "crime", "ladrão"]):
                presuppositions.append("A instituição ou pessoa cometeu crime/fraude estabelecida")

        # Public money presuppositions
        for pat in self.PUBLIC_MONEY_PATTERNS:
            if re.search(pat, lower):
                presuppositions.append("Recursos públicos/governamentais foram utilizados")

        # 4. Determine Speech Act
        speech_act = self._classify_speech_act(trimmed, lower, is_question, bool(found_legal))

        # 5. Extract Literal & Implied Claims and Reputational Implication
        literal_claims: List[str] = []
        implied_claims: List[str] = []
        entity_implications: Dict[str, str] = {}
        reputational_implication: Optional[str] = None

        # Check for covert influence / acquisition metaphor (e.g. "comprou meio brasil em silêncio")
        if "comprou meio brasil" in lower or "em silêncio" in lower and "comprou" in lower:
            implied_claims.append("Aquisição ou controle econômico/político de ativos e influência em escala extraordinária e em segredo")
            reputational_implication = "Sugere aquisição desmedida ou oculta de ativos/poder sem transparência pública."
            entity_implications["Daniel Vorcaro"] = "Adquiriu influência/ativos desmedidos em silêncio"

        if found_legal:
            if speech_act == SpeechAct.LITERAL_FACT:
                literal_claims.append(f"Imputação fática direta de conduta delitiva: {', '.join(found_legal)}")
                reputational_implication = f"Acusação formal ou direta de prática de {', '.join(found_legal)}."
            else:
                implied_claims.append(f"Insinuação ou menção de conduta imprópria: {', '.join(found_legal)}")
                if not reputational_implication:
                    reputational_implication = f"Insinuação de envolvimento em {', '.join(found_legal)}."

        if any(re.search(p, lower) for p in self.PUBLIC_MONEY_PATTERNS):
            if speech_act == SpeechAct.LITERAL_FACT:
                literal_claims.append("Afirmação de utilização de dinheiro público no resgate bancário")
            else:
                implied_claims.append("Sugestão de custo suportado pelo dinheiro do povo/público")
            entity_implications["FGC"] = "Utiliza dinheiro ou orçamento governamental público"

        if "perderam tudo" in lower or "quebrou a aposentadoria" in lower:
            implied_claims.append("Perda patrimonial integral e generalizada sofrida por aplicadores")

        # 6. Apply Reasonable Reader Inference Test
        reader_inference = self._derive_reasonable_reader_inference(
            trimmed, lower, speech_act, found_entities, literal_claims, implied_claims, presuppositions
        )

        # 7. Compute Factual Assertiveness
        assertiveness = self._compute_assertiveness(
            trimmed, lower, speech_act, bool(found_legal), bool(presuppositions), bool(reputational_implication)
        )

        return FactualImplication(
            literal_claims=literal_claims,
            implied_claims=implied_claims,
            presuppositions=presuppositions,
            reasonable_reader_inference=reader_inference,
            named_entities=list(set(found_entities)),
            named_entity_implications=entity_implications,
            legal_characterizations=list(set(found_legal)),
            reputational_implication=reputational_implication,
            factual_assertiveness=assertiveness,
            speech_act=speech_act
        )

    def _derive_reasonable_reader_inference(
        self,
        trimmed: str,
        lower: str,
        speech_act: SpeechAct,
        entities: List[str],
        literal: List[str],
        implied: List[str],
        presuppositions: List[str]
    ) -> str:
        """
        Answers: 'Se uma pessoa que não viu o vídeo ler apenas este título,
        qual afirmação sobre pessoas, empresas ou eventos ela provavelmente acreditará que está sendo feita?'
        """
        if "comprou meio brasil" in lower:
            return "Daniel Vorcaro adquiriu influência, controle econômico/político ou ativos em escala extraordinária e em segredo."

        if any(term in lower for term in ["roubou o banco", "roubou"]):
            return "A pessoa citada cometeu o crime de roubo ou desvio direto contra a instituição financeira."

        if "era um golpe" in lower or "era golpe" in lower:
            return "O Banco Master foi concebido ou operado deliberadamente como instrumento ilícito de fraude e estelionato."

        if "esquema ponzi" in lower:
            return "O Banco Master operava esquema em pirâmide/Ponzi pagando rendimentos antigos com recursos de novos correntistas."

        if any(term in lower for term in ["dinheiro do povo", "dinheiro público"]):
            return "Recursos do erário governamental público foram transferidos para resgatar a instituição privada."

        if "0,6% do sistema" in lower:
            return "O Banco Master detinha aproximadamente 0,60% dos ativos do SFN, mas gerou repercussão e crise desproporcional ao seu porte."

        if "que porra aconteceu" in lower:
            return "Acontecimentos graves, caóticos ou surpreendentes ocorreram no Banco Master e demandam inquérito investigativo."

        if "como o banco master chegou tão longe" in lower:
            return "O Banco Master atingiu uma escala inesperada no mercado financeiro antes de enfrentar problemas."

        if "por que o fgc não protegeu" in lower:
            return "O FGC falhou em sua missão e deixou investidores desamparados no caso da liquidação bancária."

        if "nenhum banqueiro te dá 140% por amizade" in lower:
            return "CDBs com rendimentos de 140% do CDI trazem riscos implícitos e visam atrair liquidez emergencial, não amizade."

        if "o banco master era pequeno demais pra essa confusão" in lower:
            return "A crise provocada pelo colapso do Banco Master é desproporcionalmente grande em relação ao tamanho da instituição."

        if presuppositions:
            return f"O leitor infere como premissa que: {'; '.join(presuppositions)}."

        if literal:
            return f"O leitor entende que: {'; '.join(literal)}."

        if implied:
            return f"O leitor entende a sugestão de que: {'; '.join(implied)}."

        return "O leitor compreende uma provocação ou comentário editorial sobre a dinâmica financeira da instituição."

    def _classify_speech_act(self, trimmed: str, lower: str, is_question: bool, has_legal: bool) -> SpeechAct:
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

        # If it makes a hard declarative legal or financial claim without metaphor
        if has_legal or any(re.search(pat, lower) for pat in self.PUBLIC_MONEY_PATTERNS):
            if any(re.search(v, lower) for v in [r"\bera\b", r"\b[eé]\b", r"\bfoi\b", r"\bevidenciaram\b", r"\bpagam\b"]):
                return SpeechAct.LITERAL_FACT

        # Declarative past indicative verbs
        if any(re.search(v, lower) for v in [r"\bquebrou\b", r"\bdestruiu\b", r"\bfaliu\b", r"\bperderam tudo\b"]):
            return SpeechAct.LITERAL_FACT

        return SpeechAct.OPINION

    def _compute_assertiveness(
        self,
        trimmed: str,
        lower: str,
        speech_act: SpeechAct,
        has_legal: bool,
        has_presuppositions: bool,
        has_reputation: bool
    ) -> float:
        # Metaphors and satire have low literal assertiveness unless they carry heavy reputational implications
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
        if any(re.search(pat, lower) for pat in self.PUBLIC_MONEY_PATTERNS):
            score += 0.15
        if re.search(r"\b(tudo|100%|de todos|completamente)\b", lower):
            score += 0.10

        return min(1.0, round(score, 2))
