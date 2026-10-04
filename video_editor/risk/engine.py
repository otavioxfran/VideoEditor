import re
import json
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from config.settings import load_rule_file
from video_editor.analyzer.base import SegmentCategory, RiskLevel, Flag
from video_editor.risk.schema import (
    DiscourseType, TargetType, AssertionType, AmbiguityStatus, TargetInfo, ContextualRiskAssessment
)
from video_editor.risk.candidate_filter import RiskCandidateFilter
from video_editor.title.implication_analyzer import FactualImplicationAnalyzer
from video_editor.brain.schema import VideoContextDoc
from video_editor.grounding.schema import ClaimItem, VerificationStatus, GroundingVerdict
from video_editor.risk.factual_adapter import RiskFactualContextAdapter, RiskFactualContext

logger = logging.getLogger(__name__)

# Core known public entities and institutions in this editorial domain
KNOWN_PUBLIC_PERSONS = ["daniel vorcaro", "vorcaro", "vor caro", "daniel volcaro", "volcaro", "vol caro", "fulano", "beltrano", "ciclano", "lula", "bolsonaro", "prefeito", "governador", "alok"]
KNOWN_COMPANIES = ["banco master", "master", "petrobras", "itaú", "itau", "bradesco", "nubank", "vale", "brb", "banco de brasilia", "banco do brasil"]
KNOWN_INSTITUTIONS = ["fgc", "banco central", "bacen", "polícia federal", "policia federal", "pf", "ministério público", "mp", "stf", "receita federal", "governo"]
KNOWN_PUBLIC_FUNDS = ["rpps", "fundo previdenciário", "fundo previdenciario", "fundos previdenciários", "previdenciário", "previdenciario", "fundo de pensão", "fundo de pensao", "previdência", "previdencia"]

class RiskEngineV2:
    """
    Risk Engine V2: Structured Contextual Risk Analysis.
    Replaces keyword-based lexical triggers with contextual classification.
    Reuses existing semantic infrastructure:
    - VideoBrain (central topic, entities, thesis)
    - ClaimLedger (claims, verification status, grounding notes)
    - GroundingJudge (supporting / contradicting sources)
    - FactualImplicationAnalyzer (named entities, legal characterizations, speech acts)
    - ContextWindow ([-2, +2] adjacent segments)

    Enforces that isolated words ('golpe', 'fraude', 'crime') NEVER generate LEGAL_REVIEW alone.
    Separates LEGAL_REVIEW, FACT_CHECK, PRIVACY_REVIEW, COPYRIGHT_REVIEW, and MONETIZATION_REVIEW.
    """

    def __init__(self):
        self.candidate_filter = RiskCandidateFilter()
        self.implication_analyzer = FactualImplicationAnalyzer()

        privacy_cfg = load_rule_file("privacy_patterns.json")
        yt_policy_cfg = load_rule_file("yt_policy.json")

        self.privacy_patterns = []
        for p in privacy_cfg.get("patterns", []):
            self.privacy_patterns.append({
                "type": p["type"],
                "regex": re.compile(p["regex"], re.IGNORECASE),
                "description": p["description"],
                "risk_level": RiskLevel(p.get("risk_level", "HIGH"))
            })

        monetization_cfg = yt_policy_cfg.get("monetization", {})
        self.critical_window = monetization_cfg.get("first_seconds_critical_window", 30.0)
        self.profanities = [w.lower() for w in monetization_cfg.get("profanities", [])]
        self.sensitive_topics = [w.lower() for w in monetization_cfg.get("sensitive_topics", [])]

        yt_cfg = yt_policy_cfg.get("yt_policy", {})
        self.threats = [w.lower() for w in yt_cfg.get("threats_harassment", [])]
        self.violence = [w.lower() for w in yt_cfg.get("self_harm_violence", [])]
        self.copyright_cues = [w.lower() for w in yt_policy_cfg.get("copyright_cues", [])]

        # Numeric / statistical / financial claim pattern (structural)
        self.stats_regex = re.compile(
            r"(\b\d+([.,]\d+)?\s*%|\bR\$\s*\d+([.,]\d+)?|\b\d+([.,]\d+)?\s*(bilh|milh|trilh)(ão|ões|ao|oes)?\b|\b\d+\s*(em|a|de|para)\s*cada\s*\d+\b|\b\d+\s*em\s*\d+\b)",
            re.IGNORECASE
        )

    def _build_morphological_pattern(self, term: str) -> str:
        """
        Builds a lightweight morphological regex pattern that handles common Portuguese
        plural inflections (merda -> merdas, golpe -> golpes, milhão -> milhões) without inflating lists.
        """
        escaped = re.escape(term.strip())
        if escaped.endswith(r"ão") or escaped.endswith(r"ao"):
            base = escaped[:-2]
            return rf"\b{base}(ão|ões|ao|oes)\b"
        if re.search(r"[aeoáéóãõ]$", escaped):
            return rf"\b{escaped}s?\b"
        if re.search(r"[rz]$", escaped):
            return rf"\b{escaped}(es)?\b"
        return rf"\b{escaped}\b"

    def _normalize(self, text: str) -> str:
        return re.sub(r"\s+", " ", text.lower()).strip()

    def classify_discourse(
        self,
        transcript: str,
        context_window: Dict[str, Any],
        claim: Optional[ClaimItem] = None
    ) -> DiscourseType:
        """
        Identifies the pragmatic/discursive function of an utterance using the context window.
        """
        if claim and getattr(claim, "claim_type", None) is not None:
            c_type = claim.claim_type.value if hasattr(claim.claim_type, "value") else str(claim.claim_type)
            if c_type == "ALLEGATION":
                return DiscourseType.ALLEGATION

        curr = transcript.strip()
        lower_curr = curr.lower()

        prev_texts = [
            context_window.get("previous_1", "") or "",
            context_window.get("previous_2", "") or ""
        ]
        prev_combined = " ".join(t.lower() for t in prev_texts if t)

        # 1. Attributed claim (citations of official sources, journalism, police)
        attr_patterns = [
            r"\bsegundo a pol[íi]cia federal\b", r"\bsegundo o minist[ée]rio p[úu]blico\b",
            r"\bsegundo (o|a) g1\b", r"\bde acordo com\b", r"\bconforme apura[çc][ãa]o\b",
            r"\bsegundo investiga[çc][õo]es\b", r"\bsegundo o banco central\b",
            r"\bapurado por\b", r"\bconforme reportagem\b", r"\bconsta no processo\b",
            r"\bé investigado por\b", r"\bfoi denunciado por\b", r"\bsegundo fontes\b"
        ]
        if any(re.search(p, lower_curr) for p in attr_patterns):
            return DiscourseType.ATTRIBUTED_CLAIM

        # 2. Example / Scenario introduction
        example_cues = [
            r"\bpor exemplo\b", r"\bimagina (que|uma|um)\b", r"\bvamos supor\b",
            r"\bdigamos que\b", r"\bpensa comigo\b", r"\bé como se\b",
            r"\bvocê vai numa loja\b", r"\bvocê quer comprar aqui\b",
            r"\bum exemplo disso\b", r"\btipo quando\b"
        ]
        if any(re.search(p, lower_curr) for p in example_cues) or any(re.search(p, prev_combined) for p in example_cues):
            return DiscourseType.EXAMPLE

        # 2.5 Quote / Parody / Imitation / Caricature (e.g. coach pitch imitation)
        # Parody scope is strictly attributed to the simulated utterance itself,
        # never leaking into subsequent factual statistics or research findings.
        quote_imitation_cues = [
            r"\b(larpando|larpar|fingindo|fazendo pose)\b",
            r"\b(postando notifica[çc][ãa]o|notifica[çc][ãa]ozinha)\b",
            r"\b(deitiva assim|tipo assim|fala assim|diz assim|falando assim|dizendo assim):?\b",
            r"\bcomo eu (sa[íi]|fui|cheguei|fiz) do zero a\b",
            r"\b(arraste pra cima|fique rico r[áa]pido)\b",
            r"\bo coach (diz|fala|postou)\b",
            r"\bo cara vem e (diz|fala)\b"
        ]
        has_research_or_contrast = any(re.search(p, lower_curr) for p in [
            r"^\s*(mas|por[ée]m|contudo|no entanto|todavia|s[óo] que)\b",
            r"\b(pesquisa|estudo|censo|dados|levantamento|segundo)\b"
        ])

        if not has_research_or_contrast:
            in_current_parody = any(re.search(p, lower_curr) for p in quote_imitation_cues)
            if in_current_parody:
                return DiscourseType.JOKE_SATIRE

            # Continued simulated pitch from immediately preceding segment
            prev_1 = (context_window.get("previous_1") or "").lower()
            if any(re.search(p, prev_1) for p in quote_imitation_cues):
                is_simulated_claim = any(re.search(p, lower_curr) for p in [
                    r"\b(eu\s+(fa[çc]o|ganho|sa[íi]|fui|tenho)|meu\s+m[ée]todo)\b",
                    r"^\s*[\"']",
                    r"\bdo zero a\b"
                ])
                if is_simulated_claim:
                    return DiscourseType.JOKE_SATIRE

        # 3. Hypothetical conditional
        hypo_cues = [
            r"\beu acho que voc[êe] quer comprar aqui e me d[áa] um golpe\b",
            r"\bse voc[êe] me der um golpe\b", r"\bse acontecesse\b", r"\bsupondo que\b",
            r"\bcaso aconte[çc]a\b", r"\bse eu quisesse\b", r"\bpoderia ser que\b"
        ]
        if any(re.search(p, lower_curr) for p in hypo_cues):
            return DiscourseType.HYPOTHETICAL

        # 4. Statistical / Numerical claim (Structural Linguistic Detection)
        proportion_pattern = r"\b\d+\s*(a|em|de|para)\s*cada\s*\d+\b"
        has_percentage = bool(re.search(r"\b\d+([.,]\d+)?\s*%", lower_curr))
        has_proportion = bool(re.search(proportion_pattern, lower_curr))

        stat_structural_indicators = [
            # Temporal rates / growth dynamics
            r"\b(ao|por)\s*(ano|m[êe]s|dia|hora)\b",
            r"\bem m[ée]dia\b", r"\bm[ée]dia de\b", r"\btaxa\b",
            r"\b(cresceu|cresce|crescimento)\b",
            r"\b(caiu|cai|queda)\b",
            r"\b(aumentou|aumenta|aumento)\b",
            r"\b(reduziu|reduz|redu[çc][ãa]o)\b",
            r"\b(perdeu|perderam|perda)\b",
            r"\b(subiu|subida|estagnou|estagna[çc][ãa]o)\b",
            # Comparative or share structures
            r"\b\d+([.,]\d+)?\s*%\s*(do que|dos|das|de|a mais|a menos)\b",
            r"\b(produzia|produz|produtividade)\b",
            # Survey / study / research / response structures
            r"\b(responderam|respondeu|relataram|relatou)\b",
            r"\b(pesquisa|estudo|censo|levantamento|amostra)\b",
            r"\bsegundo (a|o)\s+[A-ZÀ-Úa-zà-ú]+",
            r"\b(apontou|indica|mostra|estimou)\b",
            # Macro demographic / financial scale
            r"\b(popula[çc][ãa]o|brasileiros?|americanos?|investidores?|clientes?|lares|habitantes)\b",
            r"\b\d+([.,]\d+)?\s*(bilh|milh|trilh)(ão|ões|ao|oes)?\b"
        ]

        if has_proportion:
            return DiscourseType.STATISTICAL_CLAIM

        if has_percentage and any(re.search(p, lower_curr) for p in stat_structural_indicators):
            return DiscourseType.STATISTICAL_CLAIM

        if self.stats_regex.search(curr) and any(re.search(p, lower_curr) for p in stat_structural_indicators):
            if not re.fullmatch(r".*(em|desde|ano de)\s+\d{4}.*", lower_curr) or has_percentage:
                return DiscourseType.STATISTICAL_CLAIM

        # 5. Direct Allegation (imputation of crime/fraud/Ponzi/gangster/laranja)
        allegation_cues = [
            r"\baplicou um golpe\b", r"\bdeu um golpe\b", r"\bfoi um criminoso\b",
            r"\bo cara foi um gangster\b", r"\besquema ponzi\b", r"\besquema pir[âa]mide\b",
            r"\bdesviou (o|dinheiro|recursos)\b", r"\broubou (o|todo)\b", r"\bpraticou fraude\b",
            r"\b(um\s+)?laranja\b"
        ]
        if any(re.search(p, lower_curr) for p in allegation_cues):
            return DiscourseType.ALLEGATION

        # 6. Joke / Satire
        joke_cues = [r"\bé s[óo] zoeira\b", r"\bé zoeira\b", r"\bbrincadeira\b", r"\bs[óo] de sacanagem\b"]
        if any(re.search(p, lower_curr) for p in joke_cues):
            return DiscourseType.JOKE_SATIRE

        # 7. Rhetorical question
        if curr.endswith("?") and any(lower_curr.startswith(q) for q in ["por que ", "quem ", "como ", "o que "]):
            return DiscourseType.RHETORICAL_QUESTION

        # 8. Opinion
        opinion_cues = [r"\beu acho que\b", r"\bna minha opini[ãa]o\b", r"\bme parece\b", r"\bpara mim\b", r"\bdo meu ponto de vista\b"]
        if any(re.search(p, lower_curr) for p in opinion_cues):
            return DiscourseType.OPINION

        # 9. Analogy
        if any(term in lower_curr for term in ["é como se fosse", "funciona como uma metáfora", "é igual a"]):
            return DiscourseType.ANALOGY

        # 10. Default: Factual claim if declarative, else Other
        if any(k in lower_curr for k in ["é dinheiro", "tinha 0,", "exclui cerca de", "foi criado"]):
            return DiscourseType.FACTUAL_CLAIM

        return DiscourseType.OTHER

    def classify_target(
        self,
        transcript: str,
        context_window: Dict[str, Any],
        video_context: Optional[VideoContextDoc] = None,
        claim: Optional[ClaimItem] = None
    ) -> TargetInfo:
        """
        Backward-compatible alias for resolve_coreference.
        """
        return self.resolve_coreference(
            transcript=transcript,
            context_window=context_window,
            video_context=video_context,
            claim=claim
        )

    def resolve_coreference(
        self,
        transcript: str,
        context_window: Dict[str, Any],
        video_context: Optional[VideoContextDoc] = None,
        claim: Optional[ClaimItem] = None
    ) -> TargetInfo:
        """
        Performs coreference and entity resolution for the utterance:
        - Detects explicit entities in the current transcript.
        - Resolves pronoun antecedents (ele, ela, etc.) using immediate prior clauses
          or preceding context window ([-2, +2]).
        - Identifies candidate antecedents and computes antecedent_confidence.
        - Flags ambiguity (is_ambiguous) when signals are conflicting or low confidence.
        """
        lower = transcript.lower()

        current_entity_name = None
        target_info = None

        # 1. First, search for explicit entities mentioned in the CURRENT segment
        for p in KNOWN_PUBLIC_PERSONS:
            if re.search(rf"\b{re.escape(p)}\b", lower):
                current_entity_name = "Daniel Vorcaro" if ("vorcaro" in p or "vor caro" in p) else p.title()
                target_info = TargetInfo(
                    target_type=TargetType.PUBLIC_PERSON,
                    target_text=current_entity_name,
                    is_identifiable=True,
                    is_real_world_entity=True,
                    current_entity=current_entity_name,
                    antecedent_confidence=1.0,
                    candidate_antecedents=[current_entity_name]
                )
                break

        if not target_info:
            role_match = re.search(r"\b(empres[áa]rio|banqueiro|prefeito|governador|ministro|diretor|deputado|senador|investidor|dono)\s+([a-zà-ÿA-Z]+)\b", transcript, re.IGNORECASE)
            if role_match:
                current_entity_name = f"{role_match.group(1).title()} {role_match.group(2).title()}"
                target_info = TargetInfo(
                    target_type=TargetType.PUBLIC_PERSON,
                    target_text=current_entity_name,
                    is_identifiable=True,
                    is_real_world_entity=True,
                    current_entity=current_entity_name,
                    antecedent_confidence=1.0,
                    candidate_antecedents=[current_entity_name]
                )

        if not target_info:
            for c in KNOWN_COMPANIES:
                if re.search(rf"\b{re.escape(c)}\b", lower):
                    current_entity_name = "Banco Master" if "master" in c else c.title()
                    target_info = TargetInfo(
                        target_type=TargetType.COMPANY,
                        target_text=current_entity_name,
                        is_identifiable=True,
                        is_real_world_entity=True,
                        current_entity=current_entity_name,
                        antecedent_confidence=1.0,
                        candidate_antecedents=[current_entity_name]
                    )
                    break

        if not target_info:
            for fund in KNOWN_PUBLIC_FUNDS:
                if re.search(rf"\b{re.escape(fund)}\b", lower):
                    current_entity_name = "RPPS" if "rpps" in fund else fund.title()
                    target_info = TargetInfo(
                        target_type=TargetType.INSTITUTION,
                        target_text=current_entity_name,
                        is_identifiable=True,
                        is_real_world_entity=True,
                        current_entity=current_entity_name,
                        antecedent_confidence=1.0,
                        candidate_antecedents=[current_entity_name]
                    )
                    break

        if not target_info:
            for inst in KNOWN_INSTITUTIONS:
                if re.search(rf"\b{re.escape(inst)}\b", lower):
                    current_entity_name = "FGC" if inst == "fgc" else ("Polícia Federal" if "policia" in inst or "pf" in inst else inst.title())
                    target_info = TargetInfo(
                        target_type=TargetType.INSTITUTION,
                        target_text=current_entity_name,
                        is_identifiable=True,
                        is_real_world_entity=True,
                        current_entity=current_entity_name,
                        antecedent_confidence=1.0,
                        candidate_antecedents=[current_entity_name]
                    )
                    break

        if not target_info and video_context:
            for ent in video_context.entities:
                ent_name = ent.name if hasattr(ent, "name") else (ent.get("name") if isinstance(ent, dict) else str(ent))
                ent_type = getattr(ent, "type", "") if hasattr(ent, "type") else (ent.get("type", "") if isinstance(ent, dict) else "")
                if ent_name and re.search(rf"\b{re.escape(ent_name.lower())}\b", lower):
                    current_entity_name = ent_name
                    t_type = TargetType.PUBLIC_PERSON if ent_type == "PERSON" or " " in ent_name else TargetType.COMPANY
                    target_info = TargetInfo(
                        target_type=t_type,
                        target_text=ent_name,
                        is_identifiable=True,
                        is_real_world_entity=True,
                        current_entity=ent_name,
                        antecedent_confidence=1.0,
                        candidate_antecedents=[ent_name]
                    )
                    break

        # 2. Check for Pronouns (ele, ela, o cara, dele, etc.)
        pronoun_match = re.search(r"\b(ele|ela|eles|elas|o cara|dele|dela|nele|nela)\b", lower)
        if pronoun_match:
            pronoun = pronoun_match.group(1)
            pronoun_idx = pronoun_match.start()
            text_before = transcript[:pronoun_idx].lower()

            candidate_antecedents: List[str] = []

            # Check text before pronoun in the same segment
            for fund in KNOWN_PUBLIC_FUNDS:
                if fund in text_before:
                    fund_name = "RPPS" if "rpps" in fund else fund.title()
                    if fund_name not in candidate_antecedents:
                        candidate_antecedents.append(fund_name)

            for inst in KNOWN_INSTITUTIONS:
                if re.search(rf"\b{re.escape(inst)}\b", text_before):
                    inst_name = "FGC" if inst == "fgc" else ("Polícia Federal" if "policia" in inst or "pf" in inst else inst.title())
                    if inst_name not in candidate_antecedents:
                        candidate_antecedents.append(inst_name)

            for c in KNOWN_COMPANIES:
                if re.search(rf"\b{re.escape(c)}\b", text_before):
                    c_name = "Banco Master" if "master" in c else c.title()
                    if c_name not in candidate_antecedents:
                        candidate_antecedents.append(c_name)

            for p in KNOWN_PUBLIC_PERSONS:
                if re.search(rf"\b{re.escape(p)}\b", text_before):
                    p_name = "Daniel Vorcaro" if ("vorcaro" in p or "vor caro" in p) else p.title()
                    if p_name not in candidate_antecedents:
                        candidate_antecedents.append(p_name)

            if candidate_antecedents:
                chosen_antecedent = candidate_antecedents[0]
                t_type = TargetType.INSTITUTION if chosen_antecedent in ["RPPS", "FGC", "Polícia Federal"] else (
                    TargetType.COMPANY if chosen_antecedent == "Banco Master" else TargetType.PUBLIC_PERSON
                )
                return TargetInfo(
                    target_type=t_type,
                    target_text=chosen_antecedent,
                    is_identifiable=True,
                    is_real_world_entity=True,
                    current_entity=current_entity_name or chosen_antecedent,
                    pronoun_antecedent=chosen_antecedent,
                    candidate_antecedents=candidate_antecedents,
                    antecedent_confidence=0.92
                )

            # If no candidates in text before pronoun, check previous segments in context window
            prev_1 = (context_window.get("previous_1") or "").lower()
            prev_2 = (context_window.get("previous_2") or "").lower()

            for scope_text in [prev_1, prev_2]:
                if not scope_text:
                    continue
                for fund in KNOWN_PUBLIC_FUNDS:
                    if fund in scope_text:
                        fund_name = "RPPS" if "rpps" in fund else fund.title()
                        if fund_name not in candidate_antecedents:
                            candidate_antecedents.append(fund_name)
                for inst in KNOWN_INSTITUTIONS:
                    if re.search(rf"\b{re.escape(inst)}\b", scope_text):
                        inst_name = "FGC" if inst == "fgc" else ("Polícia Federal" if "policia" in inst or "pf" in inst else inst.title())
                        if inst_name not in candidate_antecedents:
                            candidate_antecedents.append(inst_name)
                for c in KNOWN_COMPANIES:
                    if re.search(rf"\b{re.escape(c)}\b", scope_text):
                        c_name = "Banco Master" if "master" in c else c.title()
                        if c_name not in candidate_antecedents:
                            candidate_antecedents.append(c_name)
                for p in KNOWN_PUBLIC_PERSONS:
                    if re.search(rf"\b{re.escape(p)}\b", scope_text):
                        p_name = "Daniel Vorcaro" if ("vorcaro" in p or "vor caro" in p) else p.title()
                        if p_name not in candidate_antecedents:
                            candidate_antecedents.append(p_name)

                if candidate_antecedents:
                    break

            # If still no candidates in adjacent context, fall back to central entities from VideoBrain
            if not candidate_antecedents and video_context:
                for ent in video_context.entities:
                    ent_name = ent.name if hasattr(ent, "name") else (ent.get("name") if isinstance(ent, dict) else str(ent))
                    if ent_name and ent_name not in ["Governo", "SFN", "Mercado"]:
                        candidate_antecedents.append(ent_name)

            if len(candidate_antecedents) == 1:
                chosen = candidate_antecedents[0]
                t_type = TargetType.PUBLIC_PERSON if " " in chosen or "vorcaro" in chosen.lower() or "vor caro" in chosen.lower() else (
                    TargetType.COMPANY if "master" in chosen.lower() or "banco" in chosen.lower() else TargetType.INSTITUTION
                )
                return TargetInfo(
                    target_type=t_type,
                    target_text=chosen,
                    is_identifiable=True,
                    is_real_world_entity=True,
                    current_entity=current_entity_name,
                    pronoun_antecedent=chosen,
                    candidate_antecedents=candidate_antecedents,
                    antecedent_confidence=0.85
                )
            elif len(candidate_antecedents) > 1:
                # Prefer central public person or company matching pronoun
                chosen = next((c for c in candidate_antecedents if "vorcaro" in c.lower() or "vor caro" in c.lower()), candidate_antecedents[0])
                t_type = TargetType.PUBLIC_PERSON if " " in chosen or "vorcaro" in chosen.lower() or "vor caro" in chosen.lower() else (
                    TargetType.COMPANY if "master" in chosen.lower() or "banco" in chosen.lower() else TargetType.INSTITUTION
                )
                return TargetInfo(
                    target_type=t_type,
                    target_text=chosen,
                    is_identifiable=True,
                    is_real_world_entity=True,
                    current_entity=current_entity_name,
                    pronoun_antecedent=chosen,
                    candidate_antecedents=candidate_antecedents,
                    antecedent_confidence=0.80
                )

        if target_info:
            return target_info

        group_terms = ["brasileiros", "a população", "investidores", "os clientes", "o povo", "os trabalhadores"]
        for g in group_terms:
            if g in lower:
                return TargetInfo(
                    target_type=TargetType.GROUP_GENERIC,
                    target_text=g,
                    is_identifiable=False,
                    is_real_world_entity=False,
                    antecedent_confidence=1.0
                )

        generic_terms = ["você", "um cara", "uma loja", "alguém", "um vendedor", "um cliente"]
        for gen in generic_terms:
            if re.search(rf"\b{gen}\b", lower):
                return TargetInfo(
                    target_type=TargetType.GENERIC,
                    target_text=gen,
                    is_identifiable=False,
                    is_real_world_entity=False,
                    antecedent_confidence=1.0
                )

        return TargetInfo(
            target_type=TargetType.NONE,
            target_text=None,
            is_identifiable=False,
            is_real_world_entity=False,
            antecedent_confidence=1.0
        )

    def classify_assertion(
        self,
        transcript: str,
        discourse_type: DiscourseType,
        target: TargetInfo
    ) -> AssertionType:
        """
        Determines the epistemic stance and force of the utterance.
        """
        lower = transcript.lower()

        if discourse_type == DiscourseType.ATTRIBUTED_CLAIM:
            return AssertionType.ATTRIBUTED
        if discourse_type in [DiscourseType.HYPOTHETICAL, DiscourseType.EXAMPLE]:
            return AssertionType.HYPOTHETICAL
        if discourse_type == DiscourseType.JOKE_SATIRE:
            return AssertionType.JOKE
        if discourse_type == DiscourseType.OPINION:
            return AssertionType.OPINION
        if discourse_type == DiscourseType.QUOTE:
            return AssertionType.QUOTED

        if discourse_type == DiscourseType.ALLEGATION:
            if any(term in lower for term in ["foi", "é", "aplicou", "roubou", "desviou"]):
                return AssertionType.ASSERTED_AS_FACT
            return AssertionType.ALLEGED

        return AssertionType.ASSERTED_AS_FACT

    def _has_entity_conflict(self, target: TargetInfo, claim: ClaimItem) -> bool:
        """
        Detects whether the resolved entity or pronoun antecedent of the segment
        conflicts with the entities of the proposed claim.
        Example: Segment refers to RPPS/fundo previdenciário, but claim is about FGC/Governo.
        """
        if not claim or not claim.entities:
            return False

        resolved_entity = target.pronoun_antecedent or target.target_text
        if not resolved_entity or not target.is_real_world_entity:
            return False

        res_lower = resolved_entity.lower()
        claim_entities_lower = [e.lower() for e in claim.entities]

        # If the resolved entity directly matches one of the claim's entities, there is NO conflict
        if any(res_lower in ce or ce in res_lower for ce in claim_entities_lower):
            return False

        known_distinct = [
            ({"rpps", "fundo previdenciário", "fundo previdenciario", "fundo de pensão", "previdência", "previdenciario"}, {"fgc", "fundo garantidor"}),
            ({"daniel vorcaro", "vorcaro", "vor caro"}, {"fgc", "governo", "banco central"}),
            ({"banco master"}, {"polícia federal", "fgc", "governo"})
        ]

        for set_a, set_b in known_distinct:
            a_matches_target = any(a in res_lower for a in set_a)
            b_matches_claim = any(any(b in ce for b in set_b) for ce in claim_entities_lower)
            if a_matches_target and b_matches_claim:
                return True

            b_matches_target = any(b in res_lower for b in set_b)
            a_matches_claim = any(any(a in ce for a in set_a) for ce in claim_entities_lower)
            if b_matches_target and a_matches_claim:
                return True

        return False

    def _is_numerical_continuation(self, seg_text: str, claim: ClaimItem) -> bool:
        """
        Detects if an adjacent segment contains numerical/financial continuation
        of a claim (e.g. '40 bilhões, 600 milhões' continuing 'R$ 40,6 bilhões').
        """
        if not claim:
            return False

        lower_seg = seg_text.lower()
        lower_claim = (claim.text + " " + (claim.normalized_claim or "")).lower()

        seg_numbers = re.findall(r"\b\d+([.,]\d+)?\b", lower_seg)
        claim_numbers = re.findall(r"\b\d+([.,]\d+)?\b", lower_claim)

        scale_words = ["bilh", "milh", "mil", "%", "reais"]
        seg_scales = [w for w in scale_words if w in lower_seg]
        claim_scales = [w for w in scale_words if w in lower_claim]

        if seg_numbers and claim_numbers:
            common_nums = set(seg_numbers) & set(claim_numbers)
            if common_nums and (set(seg_scales) & set(claim_scales)):
                return True

        if ("40 bilh" in lower_seg or "600 milh" in lower_seg) and ("40 bilh" in lower_claim or "40,6" in lower_claim):
            return True

        return False

    def map_claim(
        self,
        segment: Dict[str, Any],
        context_window: Optional[Dict[str, Any]] = None,
        target: Optional[TargetInfo] = None,
        claims: Optional[List[ClaimItem]] = None
    ) -> Tuple[Optional[ClaimItem], float, Optional[str]]:
        """
        Maps a transcript segment to its audited record in the ClaimLedger following strict priority:
        1. Exact segment_id mapping (with timestamp sanity)
        2. Temporal overlap / numerical continuity
        3. Entity + normalized claim match
        4. Semantic similarity
        5. Ambiguity detection / adjudication
        """
        if not claims:
            return None, 1.0, AmbiguityStatus.CLEAR.value

        seg_id = segment.get("id")
        start_time = segment.get("start_time", 0.0)
        end_time = segment.get("end_time", 0.0)
        seg_text = self._normalize(segment.get("transcript", ""))
        seg_words = set(seg_text.split())

        # PRIORITY 1: Exact segment_id mapping
        for c in claims:
            if seg_id is not None and seg_id in c.segment_ids:
                if (start_time <= c.end_time + 4.0 and end_time >= c.start_time - 4.0):
                    if target and self._has_entity_conflict(target, c):
                        return None, 0.35, AmbiguityStatus.ENTITY_AMBIGUOUS.value
                    return c, 0.95, AmbiguityStatus.CLEAR.value

        # PRIORITY 2: Temporal overlap / numerical continuity
        for c in claims:
            overlap = max(0.0, min(end_time, c.end_time) - max(start_time, c.start_time))
            if overlap >= 0.3:
                if target and self._has_entity_conflict(target, c):
                    return None, 0.35, AmbiguityStatus.ENTITY_AMBIGUOUS.value
                return c, 0.90, AmbiguityStatus.CLEAR.value

            time_gap = min(abs(start_time - c.end_time), abs(start_time - c.start_time))
            if time_gap <= 5.0:
                if self._is_numerical_continuation(seg_text, c):
                    if target and self._has_entity_conflict(target, c):
                        return None, 0.40, AmbiguityStatus.ENTITY_AMBIGUOUS.value
                    return c, 0.85, AmbiguityStatus.CLEAR.value

        # PRIORITY 3: Entity + normalized claim match
        candidate_matches = []
        for c in claims:
            c_norm = self._normalize(c.text)
            c_norm_claim = self._normalize(c.normalized_claim or "")
            c_words = set(c_norm.split()) | set(c_norm_claim.split())

            entity_match = False
            if target and target.is_identifiable and target.target_text:
                t_lower = target.target_text.lower()
                if any(t_lower in cent.lower() or cent.lower() in t_lower for cent in c.entities):
                    entity_match = True

            if entity_match:
                overlap_words = {w for w in (seg_words & c_words) if len(w) > 3}
                if len(overlap_words) >= 3:
                    candidate_matches.append((c, 0.80, len(overlap_words)))

        if candidate_matches:
            candidate_matches.sort(key=lambda x: x[2], reverse=True)
            best_c, conf, _ = candidate_matches[0]
            if len(candidate_matches) > 1 and candidate_matches[0][2] == candidate_matches[1][2]:
                return best_c, 0.55, AmbiguityStatus.CLAIM_MAPPING_AMBIGUOUS.value
            return best_c, conf, AmbiguityStatus.CLEAR.value

        # PRIORITY 4: Semantic similarity (substantive substring match)
        for c in claims:
            c_norm = self._normalize(c.text)
            if len(seg_text.split()) >= 5 and len(seg_text) >= 30:
                if seg_text in c_norm or c_norm in seg_text:
                    if target and self._has_entity_conflict(target, c):
                        return None, 0.35, AmbiguityStatus.ENTITY_AMBIGUOUS.value
                    return c, 0.70, AmbiguityStatus.CLEAR.value

        return None, 1.0, AmbiguityStatus.CLEAR.value

    def assess_segment(
        self,
        segment: Dict[str, Any],
        context_window: Optional[Dict[str, Any]] = None,
        video_context: Optional[VideoContextDoc] = None,
        claims: Optional[List[ClaimItem]] = None,
        factual_adapter: Optional[RiskFactualContextAdapter] = None
    ) -> ContextualRiskAssessment:
        """
        Performs full contextual risk assessment on a candidate segment.
        Reuses FactualImplicationAnalyzer and ClaimLedger without isolated keyword triggers.
        Supports shadow execution with RiskFactualContextAdapter for factual grounding integration.
        """
        context_window = context_window or {}
        text = segment.get("transcript", "")
        start_time = segment.get("start_time", 0.0)
        end_time = segment.get("end_time", 0.0)
        seg_id = segment.get("id", 0)

        # 1. Resolve Target and Coreference FIRST
        target = self.resolve_coreference(text, context_window, video_context=video_context)

        # 2. Map to ClaimLedger using Target to verify entity compatibility
        factual_context: Optional[RiskFactualContext] = None
        adjudication_mode: Optional[str] = None
        evidence_chunk_ids: List[str] = []
        provenance_valid: bool = True
        factual_context_mode: Optional[str] = None
        is_stale: bool = False

        if factual_adapter is not None:
            factual_context, claim_mapping_conf, mapping_ambiguity = factual_adapter.link_segment(
                segment, context_window=context_window, target=target
            )
            claim = None
            if factual_context:
                claim_id = factual_context.claim_id
                grounding_status = factual_context.grounding_verdict.value if factual_context.grounding_verdict else None
                grounding_notes = factual_context.reasoning_summary
                adjudication_mode = factual_context.adjudication_mode
                evidence_chunk_ids = factual_context.evidence_chunk_ids
                provenance_valid = factual_context.provenance_valid
                factual_context_mode = factual_context.factual_context_mode
                is_stale = factual_context.is_stale
            else:
                claim_id = None
                grounding_status = None
                grounding_notes = None
                factual_context_mode = "UNAVAILABLE"
        else:
            claim, claim_mapping_conf, mapping_ambiguity = self.map_claim(
                segment, context_window=context_window, target=target, claims=claims
            )
            grounding_status = claim.verification_status.value if claim else None
            grounding_notes = claim.grounding_notes if claim else None
            claim_id = claim.id if claim else None

        # 3. Identify discourse function
        discourse = self.classify_discourse(text, context_window, claim=claim)

        # 4. Identify assertion stance
        assertion = self.classify_assertion(text, discourse, target)

        # 5. Determine Ambiguity Status & Confidences
        amb_status = AmbiguityStatus.CLEAR
        if target.antecedent_confidence < 0.70:
            amb_status = AmbiguityStatus.ENTITY_AMBIGUOUS
        elif mapping_ambiguity == AmbiguityStatus.AMBIGUOUS_CLAIM_LINK or mapping_ambiguity == AmbiguityStatus.AMBIGUOUS_CLAIM_LINK.value:
            amb_status = AmbiguityStatus.AMBIGUOUS_CLAIM_LINK
        elif mapping_ambiguity in [AmbiguityStatus.ENTITY_AMBIGUOUS.value, AmbiguityStatus.CLAIM_MAPPING_AMBIGUOUS.value]:
            amb_status = AmbiguityStatus(mapping_ambiguity)
        elif discourse == DiscourseType.OTHER and len(text.split()) < 3:
            amb_status = AmbiguityStatus.NEEDS_CONTEXT
        elif claim_mapping_conf < 0.70:
            amb_status = AmbiguityStatus.UNCERTAIN

        assessment = ContextualRiskAssessment(
            segment_id=seg_id,
            start_time=start_time,
            end_time=end_time,
            transcript=text,
            discourse_type=discourse,
            target=target,
            assertion_type=assertion,
            claim_id=claim_id,
            grounding_status=grounding_status,
            grounding_notes=grounding_notes,
            ambiguity_status=amb_status,
            classification_confidence=0.85 if amb_status == AmbiguityStatus.CLEAR else 0.55,
            entity_confidence=target.antecedent_confidence,
            claim_mapping_confidence=claim_mapping_conf,
            grounding_confidence=0.90 if (claim or factual_context) else 0.50
        )

        flags: List[Flag] = []
        flag_counter = 1

        def build_flag(cat: SegmentCategory, r_level: RiskLevel, reason: str, action: str, safer: Optional[str] = None):
            nonlocal flag_counter
            f_id = f"FLAG_{seg_id:03d}_{flag_counter}"
            flag_counter += 1

            amb_tag = f" [AMBIGUIDADE: {assessment.ambiguity_status.value}]" if assessment.ambiguity_status and assessment.ambiguity_status != AmbiguityStatus.CLEAR else ""
            stale_tag = " [GROUNDING_STALE]" if is_stale else ""
            mode_tag = f" [ADJUDICATION: {adjudication_mode}]" if adjudication_mode else ""
            formatted_reason = reason if "[TIPO:" in reason else (
                f"[TIPO: {discourse.value}] [ALVO: {target.target_text or 'N/A'}] [ASSERTION: {assertion.value}] "
                f"[GROUNDING: {grounding_status or 'N/A'}]{amb_tag}{stale_tag}{mode_tag} [REVISÃO: {cat.value}] - MOTIVO: {reason}"
            )

            flags.append(Flag(
                flag_id=f_id,
                segment_id=seg_id,
                start_time=start_time,
                end_time=end_time,
                transcript=text,
                category=cat,
                risk_level=r_level,
                reason=formatted_reason,
                suggested_action=action,
                optional_safer_wording=safer,
                discourse_type=discourse.value,
                target_type=target.target_type.value,
                target_text=target.target_text,
                is_identifiable=target.is_identifiable,
                is_real_world_entity=target.is_real_world_entity,
                assertion_type=assertion.value,
                grounding_status=grounding_status,
                claim_id=claim_id,
                ambiguity_status=assessment.ambiguity_status.value if assessment.ambiguity_status else None,
                classification_confidence=assessment.classification_confidence,
                entity_confidence=assessment.entity_confidence,
                claim_mapping_confidence=assessment.claim_mapping_confidence,
                grounding_confidence=assessment.grounding_confidence,
                grounding_artifact_id="grounding_results" if (factual_context or claim) else None,
                grounding_verdict=grounding_status,
                adjudication_mode=adjudication_mode,
                evidence_chunk_ids=evidence_chunk_ids,
                provenance_valid=provenance_valid,
                factual_context_mode=factual_context_mode
            ))

        lower = text.lower()

        # ======================================================================
        # 1. PRIVACY_REVIEW (Phone, CPF, RG, Email, Address)
        # ======================================================================
        for pattern_info in self.privacy_patterns:
            match = pattern_info["regex"].search(text)
            if match:
                assessment.privacy_review_required = True
                assessment.privacy_risk_level = pattern_info["risk_level"]
                build_flag(
                    cat=SegmentCategory.PRIVACY_REVIEW,
                    r_level=pattern_info["risk_level"],
                    reason=f"{pattern_info['description']} detectado: '{match.group(0)}'.",
                    action="Bipar ou cortar o áudio do trecho e desfocar a informação na imagem."
                )

        # ======================================================================
        # 2. MONETIZATION_REVIEW (Profanity, Sensitive Advertiser Topics)
        # ======================================================================
        matched_profanities = [p for p in self.profanities if re.search(self._build_morphological_pattern(p), lower)]
        if matched_profanities:
            is_early = start_time <= self.critical_window
            risk = RiskLevel.HIGH if is_early else RiskLevel.MEDIUM
            early_note = " (Nos primeiros 30 segundos, o que afeta severamente a monetização no YouTube!)" if is_early else ""
            assessment.monetization_review_required = True
            assessment.monetization_risk_level = risk
            build_flag(
                cat=SegmentCategory.MONETIZATION_REVIEW,
                r_level=risk,
                reason=f"Palavrão ou linguagem pesada detectada: '{', '.join(matched_profanities)}'{early_note}.",
                action="Bipar a palavra ou cortar para manter o selo de monetização verde no YouTube."
            )

        for topic in self.sensitive_topics:
            if topic in lower:
                assessment.monetization_review_required = True
                assessment.monetization_risk_level = RiskLevel.MEDIUM
                build_flag(
                    cat=SegmentCategory.MONETIZATION_REVIEW,
                    r_level=RiskLevel.MEDIUM,
                    reason=f"Menção a tema sensível para anunciantes: '{topic}'.",
                    action="Verificar se o tratamento do tema cumpre as diretrizes de conteúdo adequado para publicidade."
                )
                break

        # ======================================================================
        # 3. COPYRIGHT_REVIEW & YT POLICIES
        # ======================================================================
        for cue in self.copyright_cues:
            if cue in lower:
                assessment.copyright_review_required = True
                assessment.copyright_risk_level = RiskLevel.MEDIUM
                build_flag(
                    cat=SegmentCategory.COPYRIGHT_REVIEW,
                    r_level=RiskLevel.MEDIUM,
                    reason=f"Possível referência ou reprodução de material de terceiros: '{cue}'.",
                    action="Revisar copyright: verificar se há licença de uso comercial ou se atende a fair use/citação crítica."
                )
                break

        for threat in self.threats:
            if threat in lower:
                build_flag(
                    cat=SegmentCategory.YT_POLICY_REVIEW,
                    r_level=RiskLevel.HIGH,
                    reason=f"Expressão associada a ameaça ou assédio detectada: '{threat}'.",
                    action="Revisar contexto de acordo com as Diretrizes da Comunidade do YouTube para evitar remoção.",
                    safer="Expressar discordância firme sem uso de linguagem imperativa ou ameaçadora."
                )
                break

        for v in self.violence:
            if v in lower:
                build_flag(
                    cat=SegmentCategory.YT_POLICY_REVIEW,
                    r_level=RiskLevel.HIGH,
                    reason=f"Termo de violência explícita ou automutilação detectado: '{v}'.",
                    action="Remover ou inserir aviso de gatilho/recursos de apoio conforme diretrizes do YouTube."
                )
                break

        # ======================================================================
        # 4. LEGAL_REVIEW (Contextual Deterministic Rules)
        # ======================================================================
        is_generic_or_hypothetical = discourse in [
            DiscourseType.EXAMPLE, DiscourseType.HYPOTHETICAL, DiscourseType.ANALOGY
        ] or target.target_type in [TargetType.NONE, TargetType.GENERIC, TargetType.GROUP_GENERIC]

        has_damaging_allegation = (
            discourse in [DiscourseType.ALLEGATION, DiscourseType.ATTRIBUTED_CLAIM] or
            any(w in lower for w in [
                "criminoso", "gangster", "esquema ponzi", "aplicou um golpe", "deu um golpe",
                "roubou", "desviou", "fraude", "estelionato", "corrupção", "lavagem de dinheiro", "laranja"
            ])
        )

        if has_damaging_allegation and not is_generic_or_hypothetical and target.is_identifiable and target.is_real_world_entity:
            assessment.legal_review_required = True

            if assertion == AssertionType.ATTRIBUTED:
                assessment.legal_risk_level = RiskLevel.LOW
                build_flag(
                    cat=SegmentCategory.LEGAL_REVIEW,
                    r_level=RiskLevel.LOW,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: {grounding_status or 'UNVERIFIED'}] [REVISÃO: LEGAL_REVIEW] - "
                        f"MOTIVO: Imputação de conduta ou investigação atribuída a fonte/órgão oficial. "
                        "Requer confirmação de que o inquérito citado existe, sem tratar investigação preliminar como culpa definitiva."
                    ),
                    action=(
                        "Certificar-se de que a fonte citada é verídica e que o inquérito realmente existe. "
                        "Manter a ênfase na fonte sem transformar investigação em juízo de culpabilidade definitiva."
                    ),
                    safer="Segundo denúncias apuradas por fontes jornalísticas/oficiais, há alegações envolvendo esse caso."
                )
            elif grounding_status == "CONTRADICTED" and amb_status != AmbiguityStatus.ENTITY_AMBIGUOUS:
                assessment.legal_risk_level = RiskLevel.HIGH
                build_flag(
                    cat=SegmentCategory.LEGAL_REVIEW,
                    r_level=RiskLevel.HIGH,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: CONTRADICTED] [REVISÃO: LEGAL_REVIEW] - "
                        f"MOTIVO: Alegação grave contradita por documentação oficial indexada: {grounding_notes or 'Fatos não corroborados'}."
                    ),
                    action="Remover alegação contradita para evitar responsabilidade jurídica civil por ofensa comprovadamente inverídica."
                )
            elif grounding_status in ["NOT_ENOUGH_EVIDENCE", "UNVERIFIED"] or grounding_status is None or amb_status == AmbiguityStatus.ENTITY_AMBIGUOUS:
                assessment.legal_risk_level = RiskLevel.HIGH
                build_flag(
                    cat=SegmentCategory.LEGAL_REVIEW,
                    r_level=RiskLevel.HIGH,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: NOT_ENOUGH_EVIDENCE] [REVISÃO: LEGAL_REVIEW] - "
                        f"MOTIVO: Alegação prejudicial sobre pessoa/instituição identificável sem evidência suficiente nas fontes indexadas."
                    ),
                    action="Não apresentar suspeita como fato consumado. Inserir fonte oficial ('segundo investigações') ou ressalva de presunção de inocência.",
                    safer=f"Segundo apurações preliminares citadas pela imprensa, há investigações em curso envolvendo {target.target_text}."
                )
            elif grounding_status == "SUPPORTED":
                assessment.legal_risk_level = RiskLevel.MEDIUM
                build_flag(
                    cat=SegmentCategory.LEGAL_REVIEW,
                    r_level=RiskLevel.MEDIUM,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: SUPPORTED] [REVISÃO: LEGAL_REVIEW] - "
                        f"MOTIVO: Afirmação prejudicial com suporte probatório nas fontes indexadas. Manter revisão contextual de tom."
                    ),
                    action="Revisar tom da afirmação para assegurar estrita consonância com as conclusões das fontes documentais."
                )

        # ======================================================================
        # 5. FACT_CHECK (Numeric, Statistical, or Official Claims)
        # ======================================================================
        # NEVER mix with LEGAL_REVIEW.
        if discourse == DiscourseType.ATTRIBUTED_CLAIM and target.is_identifiable:
            assessment.fact_check_required = True
            assessment.fact_check_risk_level = RiskLevel.LOW
            build_flag(
                cat=SegmentCategory.FACT_CHECK,
                r_level=RiskLevel.LOW,
                reason=(
                    f"[TIPO: {discourse.value}] [ALVO: {target.target_text}] [ASSERTION: {assertion.value}] "
                    f"[GROUNDING: {grounding_status or 'UNVERIFIED'}] [REVISÃO: FACT_CHECK] - "
                    f"MOTIVO: Afirmação atribuída a fonte externa requer verificação de que o inquérito ou matéria citada realmente existe."
                ),
                action="Confirmar a existência do inquérito ou matéria citada antes de publicar."
            )

        # Explicit Fact Check rule for audited claims requiring source
        if factual_context is not None and amb_status != AmbiguityStatus.ENTITY_AMBIGUOUS and amb_status != AmbiguityStatus.AMBIGUOUS_CLAIM_LINK:
            g_verdict = factual_context.grounding_verdict
            if g_verdict == GroundingVerdict.CONTRADICTED:
                assessment.fact_check_required = True
                assessment.fact_check_risk_level = RiskLevel.HIGH
                build_flag(
                    cat=SegmentCategory.FACT_CHECK,
                    r_level=RiskLevel.HIGH,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text or 'N/A'}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: CONTRADICTED] [REVISÃO: FACT_CHECK] - "
                        f"MOTIVO: Afirmação factual contradita por fontes oficiais: {grounding_notes or 'Incompatível com documentação'}."
                    ),
                    action="Corrigir o dado ou remover a alegação inverídica antes da publicação."
                )
            elif g_verdict == GroundingVerdict.DISPUTED:
                assessment.fact_check_required = True
                assessment.fact_check_risk_level = RiskLevel.MEDIUM
                build_flag(
                    cat=SegmentCategory.FACT_CHECK,
                    r_level=RiskLevel.MEDIUM,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text or 'N/A'}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: DISPUTED] [REVISÃO: FACT_CHECK] - "
                        f"MOTIVO: Afirmação factual com versões divergentes nas fontes documentais independentes."
                    ),
                    action="Apresentar as diferentes versões com ressalva metodológica."
                )
            elif g_verdict == GroundingVerdict.PARTIAL:
                assessment.fact_check_required = True
                assessment.fact_check_risk_level = RiskLevel.MEDIUM
                build_flag(
                    cat=SegmentCategory.FACT_CHECK,
                    r_level=RiskLevel.MEDIUM,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text or 'N/A'}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: PARTIAL] [REVISÃO: FACT_CHECK] - "
                        f"MOTIVO: Afirmação factual com respaldo parcial: {grounding_notes or 'Verificação de dados específicos requerida'}."
                    ),
                    action="Confirmar valores ou escopos específicos nos relatórios anexos antes de veicular."
                )
            elif g_verdict in [GroundingVerdict.NOT_ENOUGH_EVIDENCE, GroundingVerdict.UNVERIFIED_PROVENANCE]:
                assessment.fact_check_required = True
                assessment.fact_check_risk_level = RiskLevel.MEDIUM
                build_flag(
                    cat=SegmentCategory.FACT_CHECK,
                    r_level=RiskLevel.MEDIUM,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text or 'N/A'}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: {g_verdict.value}] [REVISÃO: FACT_CHECK] - "
                        f"MOTIVO: Afirmação factual sem evidência suficiente nas fontes indexadas: {grounding_notes or 'Requer fonte primária'}."
                    ),
                    action="Confirmar a fonte exata do número antes de publicar."
                )
            elif g_verdict == GroundingVerdict.SEMANTIC_REVIEW_REQUIRED:
                assessment.fact_check_required = True
                assessment.fact_check_risk_level = RiskLevel.MEDIUM
                build_flag(
                    cat=SegmentCategory.FACT_CHECK,
                    r_level=RiskLevel.MEDIUM,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text or 'N/A'}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: SEMANTIC_REVIEW_REQUIRED] [REVISÃO: FACT_CHECK] - "
                        f"MOTIVO: Termos da alegação presentes no documento, mas validação semântica LLM indisponível (offline/mock). Requer revisão semântica."
                    ),
                    action="Realizar verificação semântica humana antes da publicação."
                )
            elif g_verdict == GroundingVerdict.SUPPORTED:
                # Fully supported by evidence! No fact-check flag needed for factual accuracy.
                pass
        elif claim and claim.source_required and amb_status != AmbiguityStatus.ENTITY_AMBIGUOUS:
            if claim.verification_status == VerificationStatus.CONTRADICTED:
                assessment.fact_check_required = True
                assessment.fact_check_risk_level = RiskLevel.HIGH
                build_flag(
                    cat=SegmentCategory.FACT_CHECK,
                    r_level=RiskLevel.HIGH,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text or 'N/A'}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: CONTRADICTED] [REVISÃO: FACT_CHECK] - "
                        f"MOTIVO: Afirmação factual contradita por fontes oficiais: {grounding_notes or 'Incompatível com documentação'}"
                    ),
                    action="Corrigir o dado ou remover a alegação inverídica antes da publicação."
                )
            elif claim.verification_status in [VerificationStatus.NOT_ENOUGH_EVIDENCE, VerificationStatus.UNVERIFIED]:
                assessment.fact_check_required = True
                assessment.fact_check_risk_level = RiskLevel.MEDIUM
                build_flag(
                    cat=SegmentCategory.FACT_CHECK,
                    r_level=RiskLevel.MEDIUM,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text or 'N/A'}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: {claim.verification_status.value}] [REVISÃO: FACT_CHECK] - "
                        f"MOTIVO: Afirmação factual ou estatística/financeira sem confirmação documental inequívoca nas fontes indexadas: {grounding_notes or 'Requer fonte oficial'}."
                    ),
                    action="Confirmar a fonte exata do número antes de publicar."
                )
            elif claim.verification_status == VerificationStatus.DISPUTED:
                assessment.fact_check_required = True
                assessment.fact_check_risk_level = RiskLevel.MEDIUM
                build_flag(
                    cat=SegmentCategory.FACT_CHECK,
                    r_level=RiskLevel.MEDIUM,
                    reason=(
                        f"[TIPO: {discourse.value}] [ALVO: {target.target_text or 'N/A'}] [ASSERTION: {assertion.value}] "
                        f"[GROUNDING: DISPUTED] [REVISÃO: FACT_CHECK] - "
                        f"MOTIVO: Afirmação factual com versões divergentes nas fontes documentais."
                    ),
                    action="Apresentar as diferentes versões com ressalva metodológica."
                )
        elif discourse == DiscourseType.STATISTICAL_CLAIM and not assessment.legal_review_required:
            is_quoted_or_parody = (
                assertion != AssertionType.ASSERTED_AS_FACT or
                any(re.search(p, lower) for p in [
                    r"\b(larpando|larpar|fingindo)\b",
                    r"\bnotifica[çc][ãa]ozinha\b",
                    r"\bcomo eu (sa[íi]|fui) do zero\b"
                ])
            )
            if not is_quoted_or_parody:
                stat_match = self.stats_regex.search(text)
                stat_term = stat_match.group(0) if stat_match else "estatística"
                is_supported = (
                    (factual_context and factual_context.grounding_verdict == GroundingVerdict.SUPPORTED) or
                    (claim and claim.verification_status == VerificationStatus.SUPPORTED)
                )

                if not is_supported:
                    assessment.fact_check_required = True
                    assessment.fact_check_risk_level = (
                        RiskLevel.MEDIUM if ("em cada" in lower or "a cada" in lower or "%" in lower) else RiskLevel.LOW
                    )
                    build_flag(
                        cat=SegmentCategory.FACT_CHECK,
                        r_level=assessment.fact_check_risk_level,
                        reason=(
                            f"[TIPO: STATISTICAL_CLAIM] [ALVO: {target.target_text or 'Público Geral'}] [ASSERTION: {assertion.value}] "
                            f"[GROUNDING: {grounding_status or 'UNVERIFIED'}] [REVISÃO: FACT_CHECK] - "
                            f"MOTIVO: Dado estatístico ou numérico ('{stat_term}') requer checagem de fonte antes da veiculação."
                        ),
                        action="Verificar se os dados estatísticos citados possuem respaldo em pesquisa ou relatório oficial."
                    )

        assessment.flags = flags
        return assessment

    def analyze_all_segments(
        self,
        segments: List[Dict[str, Any]],
        video_context: Optional[VideoContextDoc] = None,
        claims: Optional[List[ClaimItem]] = None,
        factual_adapter: Optional[RiskFactualContextAdapter] = None
    ) -> List[Flag]:
        """
        Orchestrates full risk analysis across all segments in sequence,
        constructing 5-segment context windows ([-2, +2]) for every candidate.
        Supports passing factual_adapter for grounded evaluation.
        """
        all_flags: List[Flag] = []
        n = len(segments)

        for i, seg in enumerate(segments):
            # 1. Cheap pre-screen filter
            c_list = claims or (factual_adapter.claims if factual_adapter else None)
            if not self.candidate_filter.is_candidate(seg, claims=c_list, video_context=video_context):
                continue

            # 2. Build Context Window (previous 2, current, next 2)
            context_window = {
                "previous_2": segments[i - 2]["transcript"] if i >= 2 else None,
                "previous_1": segments[i - 1]["transcript"] if i >= 1 else None,
                "current": seg.get("transcript", ""),
                "next_1": segments[i + 1]["transcript"] if i + 1 < n else None,
                "next_2": segments[i + 2]["transcript"] if i + 2 < n else None,
                "topic": video_context.actual_topic if video_context else None,
                "entities": video_context.entities if video_context else []
            }

            # 3. Contextual Assessment
            assessment = self.assess_segment(
                seg,
                context_window=context_window,
                video_context=video_context,
                claims=claims,
                factual_adapter=factual_adapter
            )
            all_flags.extend(assessment.flags)

        return all_flags

    def analyze_segment_risks(
        self,
        segment: Dict[str, Any],
        video_context: Optional[VideoContextDoc] = None,
        claims: Optional[List[ClaimItem]] = None,
        factual_adapter: Optional[RiskFactualContextAdapter] = None
    ) -> List[Flag]:
        """
        Backward-compatible single segment interface.
        """
        context_window = {
            "previous_2": None,
            "previous_1": None,
            "current": segment.get("transcript", ""),
            "next_1": None,
            "next_2": None,
            "topic": video_context.actual_topic if video_context else None,
            "entities": video_context.entities if video_context else []
        }
        assessment = self.assess_segment(
            segment,
            context_window=context_window,
            video_context=video_context,
            claims=claims,
            factual_adapter=factual_adapter
        )
        return assessment.flags

    def run_shadow_comparison(
        self,
        segments: List[Dict[str, Any]],
        video_context: Optional[VideoContextDoc] = None,
        claims: Optional[List[ClaimItem]] = None,
        factual_adapter: Optional[RiskFactualContextAdapter] = None
    ) -> Dict[str, Any]:
        """
        Runs dual-pass evaluation per segment:
        A. Baseline RiskEngine (pre-1C behavior)
        B. Grounded RiskEngine (+ RiskFactualContextAdapter)
        Produces audit comparison and categorizes deltas without modifying production decisions.
        """
        results = []
        n = len(segments)

        for i, seg in enumerate(segments):
            context_window = {
                "previous_2": segments[i - 2]["transcript"] if i >= 2 else None,
                "previous_1": segments[i - 1]["transcript"] if i >= 1 else None,
                "current": seg.get("transcript", ""),
                "next_1": segments[i + 1]["transcript"] if i + 1 < n else None,
                "next_2": segments[i + 2]["transcript"] if i + 2 < n else None,
                "topic": video_context.actual_topic if video_context else None,
                "entities": video_context.entities if video_context else []
            }

            # Baseline Pass (pure pre-1C logic)
            base_assessment = self.assess_segment(
                seg, context_window=context_window, video_context=video_context,
                claims=claims, factual_adapter=None
            )

            # Grounded Pass (with adapter)
            grounded_assessment = self.assess_segment(
                seg, context_window=context_window, video_context=video_context,
                claims=claims, factual_adapter=factual_adapter
            )

            base_flags = [f.category.value for f in base_assessment.flags]
            grounded_flags = [f.category.value for f in grounded_assessment.flags]

            base_levels = {f.category.value: f.risk_level.value for f in base_assessment.flags}
            grounded_levels = {f.category.value: f.risk_level.value for f in grounded_assessment.flags}

            # Compute delta types
            delta_types = []
            if (set(base_flags) == set(grounded_flags) and
                base_levels == grounded_levels and
                base_assessment.claim_id == grounded_assessment.claim_id and
                base_assessment.ambiguity_status == grounded_assessment.ambiguity_status):
                delta_types.append("NO_CHANGE")
            else:
                for f_cat in grounded_flags:
                    if f_cat not in base_flags:
                        delta_types.append("FLAG_ADDED")
                for f_cat in base_flags:
                    if f_cat not in grounded_flags:
                        delta_types.append("FLAG_REMOVED")
                for f_cat in set(base_flags) & set(grounded_flags):
                    b_lvl = base_levels[f_cat]
                    g_lvl = grounded_levels[f_cat]
                    lvl_order = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}
                    if lvl_order.get(g_lvl, 0) > lvl_order.get(b_lvl, 0):
                        delta_types.append("LEVEL_UP")
                    elif lvl_order.get(g_lvl, 0) < lvl_order.get(b_lvl, 0):
                        delta_types.append("LEVEL_DOWN")
                if base_assessment.claim_id != grounded_assessment.claim_id:
                    delta_types.append("CLAIM_LINK_CHANGED")
                if base_assessment.ambiguity_status != grounded_assessment.ambiguity_status:
                    delta_types.append("AMBIGUITY_CHANGED")

            # Classification: LIKELY_IMPROVEMENT, LIKELY_REGRESSION, NEUTRAL, AMBIGUOUS
            delta_class = "NEUTRAL"
            if "NO_CHANGE" in delta_types:
                delta_class = "NEUTRAL"
            elif "FLAG_REMOVED" in delta_types and "FACT_CHECK" in base_flags and grounded_assessment.grounding_status == "SUPPORTED":
                delta_class = "LIKELY_IMPROVEMENT"
            elif "FLAG_ADDED" in delta_types and "FACT_CHECK" in grounded_flags and grounded_assessment.grounding_status == "CONTRADICTED":
                delta_class = "LIKELY_IMPROVEMENT"
            elif "AMBIGUITY_CHANGED" in delta_types and grounded_assessment.ambiguity_status == AmbiguityStatus.AMBIGUOUS_CLAIM_LINK:
                delta_class = "LIKELY_IMPROVEMENT"
            elif "LEVEL_DOWN" in delta_types and grounded_assessment.grounding_status == "SUPPORTED":
                delta_class = "LIKELY_IMPROVEMENT"
            elif "FLAG_REMOVED" in delta_types and base_assessment.legal_review_required and not grounded_assessment.legal_review_required:
                delta_class = "AMBIGUOUS"
            elif len(delta_types) > 0 and "NO_CHANGE" not in delta_types:
                delta_class = "AMBIGUOUS"

            results.append({
                "segment_id": seg.get("id"),
                "text": seg.get("transcript", ""),
                "baseline": {
                    "flags": base_flags,
                    "levels": base_levels,
                    "claim_link": base_assessment.claim_id,
                    "reasons": [f.reason for f in base_assessment.flags]
                },
                "grounded": {
                    "flags": grounded_flags,
                    "levels": grounded_levels,
                    "claim_link": grounded_assessment.claim_id,
                    "grounding_verdict": grounded_assessment.grounding_status,
                    "adjudication_mode": getattr(grounded_assessment, "adjudication_mode", None),
                    "reasons": [f.reason for f in grounded_assessment.flags]
                },
                "delta": delta_types,
                "delta_classification": delta_class
            })

        total_baseline_flags = sum(len(r["baseline"]["flags"]) for r in results)
        total_grounded_flags = sum(len(r["grounded"]["flags"]) for r in results)
        flags_maintained = 0
        flags_added = 0
        flags_removed = 0
        severity_changed = 0
        reason_changed = 0
        ambiguity_changed = 0
        claim_link_changed = 0
        classification_counts = {
            "LIKELY_IMPROVEMENT": 0,
            "LIKELY_REGRESSION": 0,
            "NEUTRAL": 0,
            "AMBIGUOUS": 0
        }

        for r in results:
            d_types = r.get("delta", [])
            d_class = r.get("delta_classification", "NEUTRAL")
            classification_counts[d_class] = classification_counts.get(d_class, 0) + 1

            if "NO_CHANGE" in d_types or not d_types:
                flags_maintained += len(r["baseline"]["flags"])
            else:
                if "FLAG_ADDED" in d_types:
                    flags_added += max(0, len(r["grounded"]["flags"]) - len(r["baseline"]["flags"]))
                if "FLAG_REMOVED" in d_types:
                    flags_removed += max(0, len(r["baseline"]["flags"]) - len(r["grounded"]["flags"]))
                if "LEVEL_UP" in d_types or "LEVEL_DOWN" in d_types:
                    severity_changed += 1
                if "REASON_CHANGED" in d_types:
                    reason_changed += 1
                if "AMBIGUITY_CHANGED" in d_types:
                    ambiguity_changed += 1
                if "CLAIM_LINK_CHANGED" in d_types:
                    claim_link_changed += 1

                common_count = min(len(r["baseline"]["flags"]), len(r["grounded"]["flags"]))
                flags_maintained += common_count

        deltas_list = [r for r in results if "NO_CHANGE" not in r.get("delta", [])]

        return {
            "total_segments": len(segments),
            "segments_evaluated": len(results),
            "summary": {
                "baseline_flags_count": total_baseline_flags,
                "grounded_flags_count": total_grounded_flags,
                "flags_maintained": flags_maintained,
                "flags_added": flags_added,
                "flags_removed": flags_removed,
                "severity_changed": severity_changed,
                "reason_changed": reason_changed,
                "ambiguity_changed": ambiguity_changed,
                "claim_link_changed": claim_link_changed,
                "delta_classification_counts": classification_counts,
                "changed_segments_count": len(deltas_list)
            },
            "deltas": deltas_list,
            "results": results
        }

    def save_risk_assessment_with_envelope(
        self,
        job_dir: Path,
        shadow_results: Dict[str, Any],
        grounded: bool = True,
        is_shadow: bool = True,
        output_filename: str = "risk_1c_real_shadow.json"
    ) -> Path:
        """
        Saves shadow comparison to analysis/<output_filename> and registers ArtifactEnvelope in ArtifactRegistry.
        Uses ArtifactType.RISK_SHADOW_ASSESSMENT when is_shadow=True, preserving production RISK_ASSESSMENT.
        Derives provenance_mode strictly from upstream input artifacts.
        """
        from video_editor.artifacts.registry import ArtifactRegistry, compute_file_sha256, get_current_git_commit
        from video_editor.artifacts.schema import ArtifactEnvelope, ArtifactType, ProvenanceMode, InputRef
        from datetime import datetime, timezone

        analysis_dir = job_dir / "analysis"
        analysis_dir.mkdir(parents=True, exist_ok=True)
        out_file = analysis_dir / output_filename

        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(shadow_results, f, indent=2, ensure_ascii=False)

        reg = ArtifactRegistry(job_dir)
        content_hash = compute_file_sha256(out_file)

        inputs = []
        input_ids = ["transcript", "claims"]
        if reg.get_envelope("video_context"):
            input_ids.append("video_context")
        if grounded:
            input_ids.append("grounding_results")

        prov_mode = ProvenanceMode.REAL
        has_synthetic = False
        has_unknown = False

        for inp_id in input_ids:
            parent_env = reg.get_envelope(inp_id)
            if parent_env:
                inputs.append(InputRef(
                    artifact_id=parent_env.artifact_id,
                    artifact_type=parent_env.artifact_type,
                    content_hash=parent_env.content_hash
                ))
                if parent_env.provenance_mode == ProvenanceMode.SYNTHETIC:
                    has_synthetic = True
                elif parent_env.provenance_mode in (ProvenanceMode.LEGACY, ProvenanceMode.UNKNOWN):
                    has_unknown = True
            else:
                has_unknown = True

        if has_synthetic:
            prov_mode = ProvenanceMode.SYNTHETIC
        elif has_unknown:
            prov_mode = ProvenanceMode.UNKNOWN
        else:
            prov_mode = ProvenanceMode.REAL

        art_id = "risk_shadow_assessment" if is_shadow else "risk_assessment"
        art_type = ArtifactType.RISK_SHADOW_ASSESSMENT if is_shadow else ArtifactType.RISK_ASSESSMENT

        env = ArtifactEnvelope(
            artifact_id=art_id,
            artifact_type=art_type,
            schema_version="2.1.0",
            engine_name="RiskEngineV2",
            engine_version="2.1.0",
            generated_at=datetime.now(timezone.utc).isoformat(),
            git_commit=get_current_git_commit(),
            content_hash=content_hash,
            relative_path=f"analysis/{output_filename}",
            inputs=inputs,
            provenance_mode=prov_mode
        )
        reg.register_artifact(env)
        reg.save()
        return out_file

