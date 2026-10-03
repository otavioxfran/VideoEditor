import re
import logging
from typing import List, Dict, Any, Optional
from config.settings import load_rule_file
from video_editor.analyzer.base import SegmentCategory, RiskLevel, Flag
from video_editor.risk.engine import RiskEngineV2
from video_editor.brain.schema import VideoContextDoc
from video_editor.grounding.schema import ClaimItem

logger = logging.getLogger(__name__)

class RiskAnalyzer:
    """
    Facade for Risk Analysis.
    Delegates to RiskEngineV2 for structured contextual evaluation (discourse, target, assertion, grounding)
    while preserving legacy methods for comparative benchmarking.
    """

    def __init__(self):
        self.engine_v2 = RiskEngineV2()

        # Legacy configurations for comparative evaluation
        privacy_cfg = load_rule_file("privacy_patterns.json")
        legal_cfg = load_rule_file("legal_keywords.json")
        yt_policy_cfg = load_rule_file("yt_policy.json")

        self.privacy_patterns = []
        for p in privacy_cfg.get("patterns", []):
            self.privacy_patterns.append({
                "type": p["type"],
                "regex": re.compile(p["regex"], re.IGNORECASE),
                "description": p["description"],
                "risk_level": RiskLevel(p.get("risk_level", "HIGH"))
            })

        self.accusations = [w.lower() for w in legal_cfg.get("accusation_terms", [])]
        self.attributions = [w.lower() for w in legal_cfg.get("mitigating_attribution_terms", [])]

        monetization_cfg = yt_policy_cfg.get("monetization", {})
        self.critical_window = monetization_cfg.get("first_seconds_critical_window", 30.0)
        self.profanities = [w.lower() for w in monetization_cfg.get("profanities", [])]
        self.sensitive_topics = [w.lower() for w in monetization_cfg.get("sensitive_topics", [])]

        yt_cfg = yt_policy_cfg.get("yt_policy", {})
        self.threats = [w.lower() for w in yt_cfg.get("threats_harassment", [])]
        self.violence = [w.lower() for w in yt_cfg.get("self_harm_violence", [])]
        self.copyright_cues = [w.lower() for w in yt_policy_cfg.get("copyright_cues", [])]

    def _normalize(self, text: str) -> str:
        return re.sub(r"\s+", " ", text.lower()).strip()

    def analyze_segment_risks(
        self,
        segment: Dict[str, Any],
        video_context: Optional[VideoContextDoc] = None,
        claims: Optional[List[ClaimItem]] = None
    ) -> List[Flag]:
        """
        Evaluates a single segment using RiskEngineV2.
        """
        return self.engine_v2.analyze_segment_risks(
            segment,
            video_context=video_context,
            claims=claims
        )

    def analyze_all_segments(
        self,
        segments: List[Dict[str, Any]],
        video_context: Optional[VideoContextDoc] = None,
        claims: Optional[List[ClaimItem]] = None
    ) -> List[Flag]:
        """
        Evaluates an entire sequence of segments with 5-segment context window ([-2, +2]).
        """
        return self.engine_v2.analyze_all_segments(
            segments,
            video_context=video_context,
            claims=claims
        )

    def analyze_segment_risks_legacy(self, segment: Dict[str, Any]) -> List[Flag]:
        """
        Previous lexical implementation retained for comparative regression and benchmarks.
        """
        flags: List[Flag] = []
        text = segment.get("transcript", "")
        norm_text = self._normalize(text)
        seg_id = segment.get("id", 0)
        start_time = segment.get("start_time", 0.0)
        end_time = segment.get("end_time", 0.0)
        flag_counter = 1

        def add_flag(category: SegmentCategory, risk: RiskLevel, reason: str, suggested_action: str, safer: Optional[str] = None):
            nonlocal flag_counter
            flag_id = f"FLAG_{seg_id:03d}_{flag_counter}"
            flag_counter += 1
            flags.append(Flag(
                flag_id=flag_id,
                segment_id=seg_id,
                start_time=start_time,
                end_time=end_time,
                transcript=text,
                category=category,
                risk_level=risk,
                reason=reason,
                suggested_action=suggested_action,
                optional_safer_wording=safer
            ))

        # 1. PRIVACY_REVIEW (Phone, CPF, RG, Email, Address)
        for pattern_info in self.privacy_patterns:
            match = pattern_info["regex"].search(text)
            if match:
                add_flag(
                    category=SegmentCategory.PRIVACY_REVIEW,
                    risk=pattern_info["risk_level"],
                    reason=f"{pattern_info['description']} detectado: '{match.group(0)}'.",
                    suggested_action="Bipar ou cortar o áudio do trecho e desfocar a informação na imagem.",
                    safer=None
                )

        # 2. YT_POLICY_REVIEW (Threats, Harassment, Violence, Self-Harm)
        for threat in self.threats:
            if threat in norm_text:
                add_flag(
                    category=SegmentCategory.YT_POLICY_REVIEW,
                    risk=RiskLevel.HIGH,
                    reason=f"Expressão associada a ameaça ou assédio detectada: '{threat}'.",
                    suggested_action="Revisar contexto de acordo com as Diretrizes da Comunidade do YouTube para evitar remoção.",
                    safer="Expressar discordância firme sem uso de linguagem imperativa ou ameaçadora."
                )
                break

        for v in self.violence:
            if v in norm_text:
                add_flag(
                    category=SegmentCategory.YT_POLICY_REVIEW,
                    risk=RiskLevel.HIGH,
                    reason=f"Termo de violência explícita ou automutilação detectado: '{v}'.",
                    suggested_action="Remover ou inserir aviso de gatilho/recursos de apoio conforme diretrizes do YouTube.",
                    safer=None
                )
                break

        # 3. MONETIZATION_REVIEW (Profanity, Sensitive Topics, First 30s rule)
        matched_profanities = [p for p in self.profanities if p in norm_text]
        if matched_profanities:
            is_early = start_time <= self.critical_window
            risk = RiskLevel.HIGH if is_early else RiskLevel.MEDIUM
            early_note = " (Nos primeiros 30 segundos, o que afeta severamente a monetização no YouTube!)" if is_early else ""
            add_flag(
                category=SegmentCategory.MONETIZATION_REVIEW,
                risk=risk,
                reason=f"Palavrão ou linguagem pesada detectada: '{', '.join(matched_profanities)}'{early_note}.",
                suggested_action="Bipar a palavra ou cortar para manter o selo de monetização verde no YouTube.",
                safer=None
            )

        for topic in self.sensitive_topics:
            if topic in norm_text:
                add_flag(
                    category=SegmentCategory.MONETIZATION_REVIEW,
                    risk=RiskLevel.MEDIUM,
                    reason=f"Menção a tema sensível para anunciantes: '{topic}'.",
                    suggested_action="Verificar se o tratamento do tema cumpre as diretrizes de conteúdo adequado para publicidade.",
                    safer=None
                )
                break

        # 4. COPYRIGHT_REVIEW (Music, clips, external videos)
        for cue in self.copyright_cues:
            if cue in norm_text:
                add_flag(
                    category=SegmentCategory.COPYRIGHT_REVIEW,
                    risk=RiskLevel.MEDIUM,
                    reason=f"Possível referência ou reprodução de material de terceiros: '{cue}'.",
                    suggested_action="Revisar copyright: verificar se há licença de uso comercial ou se atende a fair use/citação crítica.",
                    safer=None
                )
                break

        # 5. LEGAL_REVIEW (Defamation / Crime accusation against persons or entities)
        has_accusation = any(acc in norm_text for acc in self.accusations)
        if has_accusation:
            has_attribution = any(attr in norm_text for attr in self.attributions)
            terms_found = [acc for acc in self.accusations if acc in norm_text]

            if has_attribution:
                add_flag(
                    category=SegmentCategory.LEGAL_REVIEW,
                    risk=RiskLevel.LOW,
                    reason=f"Imputação de conduta lesiva ('{', '.join(terms_found)}') acompanhada de citação de fonte/investigação.",
                    suggested_action="Certificar-se de que a fonte citada é verídica e que o inquérito/processo realmente existe.",
                    safer="Manter a ênfase na fonte oficial ('conforme apuração de...')."
                )
            else:
                add_flag(
                    category=SegmentCategory.LEGAL_REVIEW,
                    risk=RiskLevel.HIGH,
                    reason=f"Afirmação categórica imputando crime, fraude ou conduta ilícita ('{', '.join(terms_found)}') sem citar fonte oficial ou processo judicial.",
                    suggested_action="Não apresentar suspeita como fato consumado. Inserir fonte oficial ('segundo investigações') ou ressalva de presunção de inocência.",
                    safer=f"Segundo denúncias apuradas por fontes jornalísticas/oficiais, há alegações envolvendo esse caso."
                )

        # 6. FACT_CHECK (Dates, Statistics, Percentages)
        stats_regex = re.compile(r"(\d+(?:[.,]\d+)?\s*%|\b\d{4}\b|\bR\$\s*\d+|\b\d+\s*(?:bilhões|milhões|mil)\b)", re.IGNORECASE)
        match_stats = stats_regex.search(text)
        if match_stats and not has_accusation:
            add_flag(
                category=SegmentCategory.FACT_CHECK,
                risk=RiskLevel.LOW,
                reason=f"Dado numérico, estatístico ou data expressa ('{match_stats.group(0)}') que pode demandar checagem prévia.",
                suggested_action="Checar a precisão do número ou percentual antes de publicar.",
                safer=None
            )

        return flags
