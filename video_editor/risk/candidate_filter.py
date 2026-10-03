import re
from typing import Dict, Any, List, Optional
from config.settings import load_rule_file
from video_editor.grounding.schema import ClaimItem
from video_editor.brain.schema import VideoContextDoc

class RiskCandidateFilter:
    """
    Performs fast, lightweight pre-screening of transcript segments.
    Filters out completely benign segments so heavy semantic or LLM analysis
    is only invoked for segments with potential risk triggers.
    """

    def __init__(self):
        privacy_cfg = load_rule_file("privacy_patterns.json")
        yt_policy_cfg = load_rule_file("yt_policy.json")
        legal_cfg = load_rule_file("legal_keywords.json")

        self.privacy_regexes = [
            re.compile(p["regex"], re.IGNORECASE) for p in privacy_cfg.get("patterns", [])
        ]

        monetization_cfg = yt_policy_cfg.get("monetization", {})
        self.critical_window = monetization_cfg.get("first_seconds_critical_window", 30.0)
        self.profanities = [w.lower() for w in monetization_cfg.get("profanities", [])]
        self.profanity_regexes = [
            re.compile(self.build_morphological_pattern(w), re.IGNORECASE) for w in self.profanities
        ]
        self.sensitive_topics = [w.lower() for w in monetization_cfg.get("sensitive_topics", [])]

        yt_cfg = yt_policy_cfg.get("yt_policy", {})
        self.threats = [w.lower() for w in yt_cfg.get("threats_harassment", [])]
        self.violence = [w.lower() for w in yt_cfg.get("self_harm_violence", [])]
        self.copyright_cues = [w.lower() for w in yt_policy_cfg.get("copyright_cues", [])]

        self.legal_triggers = [
            w.lower() for w in legal_cfg.get("accusation_terms", [])
        ] + [
            "ponzi", "pirâmide", "piramide", "gangster", "esquema", "ilícito", "ilicito",
            "lavou", "desvio", "propina", "suborno", "cadeia", "preso", "processo",
            "inquérito", "inquerito", "polícia federal", "policia federal", "ministério público",
            "denúncia", "denuncia", "investigado", "suspeito", "acusado", "prejudicou", "laranja"
        ]

        self.attribution_cues = [
            w.lower() for w in legal_cfg.get("mitigating_attribution_terms", [])
        ] + [
            "segundo", "conforme", "de acordo com", "apurou", "noticiou", "informou", "afirmou"
        ]

        # Numeric / statistical / financial claim pattern (structural)
        self.stats_regex = re.compile(
            r"(\b\d+([.,]\d+)?\s*%|\bR\$\s*\d+([.,]\d+)?|\b\d+([.,]\d+)?\s*(bilh|milh|trilh)(ão|ões|ao|oes)?\b|\b\d+\s*(em|a|de|para)\s*cada\s*\d+\b|\b\d+\s*em\s*\d+\b)",
            re.IGNORECASE
        )

    @staticmethod
    def build_morphological_pattern(term: str) -> str:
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

    def is_candidate(
        self,
        segment: Dict[str, Any],
        claims: Optional[List[ClaimItem]] = None,
        video_context: Optional[VideoContextDoc] = None
    ) -> bool:
        text = segment.get("transcript", "")
        if not text:
            return False

        lower = text.lower()
        start_time = segment.get("start_time", 0.0)
        end_time = segment.get("end_time", 0.0)
        seg_id = segment.get("id")

        # 1. Overlaps with an existing claim in ClaimLedger
        if claims:
            for c in claims:
                overlap = max(0.0, min(end_time, c.end_time) - max(start_time, c.start_time))
                if overlap >= 0.3:
                    return True
                c_norm = c.text.lower()
                if len(c_norm) > 10 and (c_norm in lower or lower in c_norm):
                    return True
                if seg_id is not None and seg_id in c.segment_ids and abs(start_time - c.start_time) <= 5.0:
                    return True

        # 2. Privacy triggers
        if any(rgx.search(text) for rgx in self.privacy_regexes):
            return True

        # 3. Monetization triggers
        if any(rgx.search(lower) for rgx in self.profanity_regexes):
            return True
        if any(t in lower for t in self.sensitive_topics):
            return True

        # 4. YT Policy & Copyright triggers
        if any(t in lower for t in self.threats) or any(v in lower for v in self.violence):
            return True
        if any(c in lower for c in self.copyright_cues):
            return True

        # 5. Statistical / Data claims
        if self.stats_regex.search(text):
            return True

        # 6. Legal triggers & Attributions
        if any(trig in lower for trig in self.legal_triggers):
            return True
        if any(att in lower for att in self.attribution_cues):
            return True

        # 7. Mentions of central entities from VideoBrain
        if video_context:
            for ent in video_context.entities:
                ent_name = ent.name if hasattr(ent, "name") else (ent.get("name") if isinstance(ent, dict) else str(ent))
                if ent_name and ent_name.lower() in lower:
                    return True

        return False
