# video_editor/trim/role_classifier.py
"""
Semantic Role Classifier for EditorUnits.
Categorizes discursive role:
THESIS, ARGUMENT, EVIDENCE, EXAMPLE, ANECDOTE, ANALOGY, JOKE,
TANGENT, TRANSITION, COUNTERARGUMENT, CALLBACK, CONCLUSION,
PRODUCTION_ASIDE, META_COMMENTARY, BLOOPER, OTHER.

Rule: Being located inside an ARGUMENTATIVE chapter does NOT automatically
make the content an ARGUMENT.
"""

import re
import difflib
from typing import Dict, Any, List, Optional, Tuple

from video_editor.trim.schema import SemanticRole, EditorUnit


class RoleClassifier:
    """Classifies semantic/discursive role of each EditorUnit."""

    def __init__(self):
        # Compiled regexes for discourse roles
        self.aside_patterns = [
            re.compile(r"\b(câmera\s+(não|perdeu|tá)\s+(foca|foco)|essa câmera|não foca|ajuste de foco)\b", re.I),
            re.compile(r"\b(microfone|espera aí|vou beber água|tá gravando|perdi o foco)\b", re.I),
            re.compile(r"\b(cara,\s*essa câmera|que porra é essa, velho|meu deus do céu,\s*véi)\b", re.I)
        ]

        self.meta_patterns = [
            re.compile(r"\b(no começo do vídeo|deixar na edição|o editor vai cortar|pro algoritmo|canal do youtube|no roteiro|no corte)\b", re.I)
        ]

        self.blooper_patterns = [
            re.compile(r"\b(engasguei|espera, errei|começar de novo|falei errado)\b", re.I)
        ]

        self.analogy_patterns = [
            re.compile(r"\bcomo se fosse[sm]?\b", re.I),
            re.compile(r"\b(é|era) como se\b", re.I),
            re.compile(r"\btipo uma?\b", re.I),
            re.compile(r"\bespécie de\b", re.I),
            re.compile(r"\bcomparado a\b", re.I),
            re.compile(r"\bmetáfora\b", re.I),
            re.compile(r"\banalogia\b", re.I)
        ]

        self.example_patterns = [
            re.compile(r"\bpor exemplo\b", re.I),
            re.compile(r"\btipo assim\b", re.I),
            re.compile(r"\bvou dar um exemplo\b", re.I),
            re.compile(r"\bdando um exemplo\b", re.I),
            re.compile(r"\bcomo exemplo\b", re.I),
            re.compile(r"\bvamos supor\b", re.I),
            re.compile(r"\bimagina que\b", re.I),
            re.compile(r"\bolha o caso\b", re.I)
        ]

        self.anecdote_patterns = [
            re.compile(r"\buma vez eu\b", re.I),
            re.compile(r"\bquando eu tava\b", re.I),
            re.compile(r"\beu lembro que\b", re.I),
            re.compile(r"\baconteceu comigo\b", re.I),
            re.compile(r"\bum amigo meu\b", re.I),
            re.compile(r"\beu fui pesquisar essa porra\b", re.I),
            re.compile(r"\beu fui pesquisar\b", re.I),
            re.compile(r"\beu conheci um\b", re.I)
        ]

        self.transition_patterns = [
            re.compile(r"\bmas voltando\b", re.I),
            re.compile(r"\bvoltando ao assunto\b", re.I),
            re.compile(r"\bfechando parênteses\b", re.I),
            re.compile(r"\bfecha parênteses\b", re.I),
            re.compile(r"\bmas enfim\b", re.I),
            re.compile(r"\bagora vamos\b", re.I),
            re.compile(r"\bpassando para\b", re.I),
            re.compile(r"\bo próximo ponto\b", re.I)
        ]

        self.counterargument_patterns = [
            re.compile(r"\bpor outro lado\b", re.I),
            re.compile(r"\balguém pode dizer\b", re.I),
            re.compile(r"\bvocê pode pensar que\b", re.I),
            re.compile(r"\bmas aí você me diz\b", re.I),
            re.compile(r"\baí vão argumentar\b", re.I),
            re.compile(r"\bmuita gente acha que\b", re.I)
        ]

        self.callback_patterns = [
            re.compile(r"\bcomo eu falei lá atrás\b", re.I),
            re.compile(r"\blembram que eu falei\b", re.I),
            re.compile(r"\bcomo eu comentei\b", re.I),
            re.compile(r"\bvoltando àquele ponto\b", re.I),
            re.compile(r"\bo mesmo cara de antes\b", re.I)
        ]

        self.conclusion_patterns = [
            re.compile(r"\bem suma\b", re.I),
            re.compile(r"\bresumindo\b", re.I),
            re.compile(r"\bno final das contas\b", re.I),
            re.compile(r"\ba conclusão é\b", re.I),
            re.compile(r"\bo que a gente aprende\b", re.I),
            re.compile(r"\bno fim do dia\b", re.I),
            re.compile(r"\bo resumo da ópera\b", re.I)
        ]

    def _matches_quote(self, text_lower: str, quote: str) -> bool:
        """Verifies if quote distinctly matches the unit text."""
        if not quote or len(quote) < 8:
            return False
        q_norm = re.sub(r"[^\w\s]", " ", quote.lower()).strip()
        words = q_norm.split()
        if len(words) < 3:
            return q_norm in text_lower
        for i in range(len(words) - 2):
            ngram = " ".join(words[i:i+3])
            if ngram in text_lower:
                return True
        return False

    def classify_unit(
        self,
        unit: EditorUnit,
        video_brain_data: Optional[Dict[str, Any]] = None,
        claims_data: Optional[List[Dict[str, Any]]] = None
    ) -> Tuple[SemanticRole, float]:
        """
        Determines the semantic role and annotations for the EditorUnit.
        Returns: (SemanticRole, confidence)
        """
        text_lower = unit.text.lower()
        u_start = unit.start_time
        u_end = unit.end_time

        vb = video_brain_data or {}

        # 1. Production Asides & Technical Bloopers
        has_aside = any(p.search(text_lower) for p in self.aside_patterns)
        if has_aside:
            if "PRODUCTION_ASIDE" not in unit.semantic_annotations:
                unit.semantic_annotations.append("PRODUCTION_ASIDE")
            # If the unit begins with or is predominantly an aside (e.g. camera focus complaint)
            if any(text_lower.startswith(w) for w in ["cara, essa câmera", "eu tô vendo que essa câmera", "essa câmera"]) or len(unit.text.split()) < 22:
                return SemanticRole.PRODUCTION_ASIDE, 0.92

        has_meta = any(p.search(text_lower) for p in self.meta_patterns)
        if has_meta and "META_COMMENTARY" not in unit.semantic_annotations:
            unit.semantic_annotations.append("META_COMMENTARY")

        has_blooper = any(p.search(text_lower) for p in self.blooper_patterns)
        if has_blooper and "BLOOPER" not in unit.semantic_annotations:
            unit.semantic_annotations.append("BLOOPER")

        # 2. VideoBrain Tangents (temporal overlap or exact distinctive quote match)
        tangents = vb.get("tangents", [])
        for tg in tangents:
            ev = tg.get("evidence", {}) if isinstance(tg, dict) else getattr(tg, "evidence", None)
            if ev:
                ev_start = ev.get("start_time", 0.0) if isinstance(ev, dict) else getattr(ev, "start_time", 0.0)
                ev_end = ev.get("end_time", 0.0) if isinstance(ev, dict) else getattr(ev, "end_time", 0.0)
                overlap = max(0.0, min(u_end, ev_end) - max(u_start, ev_start))
                if overlap >= 3.0:
                    return SemanticRole.TANGENT, 0.95
                quote = ev.get("quote", "") if isinstance(ev, dict) else getattr(ev, "quote", "")
                if self._matches_quote(text_lower, quote):
                    return SemanticRole.TANGENT, 0.90

        # 3. VideoBrain Jokes (temporal overlap or exact distinctive quote match)
        jokes = vb.get("jokes_and_punchlines", [])
        for jk in jokes:
            ev = jk if isinstance(jk, dict) else (jk.model_dump() if hasattr(jk, "model_dump") else {})
            ev_start = ev.get("start_time", 0.0)
            ev_end = ev.get("end_time", 0.0)
            overlap = max(0.0, min(u_end, ev_end) - max(u_start, ev_start))
            if overlap >= 3.0:
                return SemanticRole.JOKE, 0.95
            quote = ev.get("quote", "")
            if self._matches_quote(text_lower, quote):
                return SemanticRole.JOKE, 0.90

        # 4. VideoBrain Thesis overlap check
        main_thesis = vb.get("main_thesis")
        if main_thesis:
            t_ev = main_thesis.get("evidence", {}) if isinstance(main_thesis, dict) else getattr(main_thesis, "evidence", None)
            if t_ev:
                t_start = t_ev.get("start_time", 0.0) if isinstance(t_ev, dict) else getattr(t_ev, "start_time", 0.0)
                t_end = t_ev.get("end_time", 0.0) if isinstance(t_ev, dict) else getattr(t_ev, "end_time", 0.0)
                overlap = max(0.0, min(u_end, t_end) - max(u_start, t_start))
                if overlap >= 3.0:
                    return SemanticRole.THESIS, 0.95

        # 5. VideoBrain Analogies & Examples overlap check
        for an in vb.get("analogies", []):
            an_ev = an if isinstance(an, dict) else {}
            if max(0.0, min(u_end, an_ev.get("end_time", 0.0)) - max(u_start, an_ev.get("start_time", 0.0))) >= 3.0:
                return SemanticRole.ANALOGY, 0.90

        for ex in vb.get("examples", []):
            ex_ev = ex if isinstance(ex, dict) else {}
            if max(0.0, min(u_end, ex_ev.get("end_time", 0.0)) - max(u_start, ex_ev.get("start_time", 0.0))) >= 3.0:
                return SemanticRole.EXAMPLE, 0.90

        # 6. Claims data check (Evidence role)
        if claims_data:
            for cl in claims_data:
                cl_start = cl.get("start_time", 0.0)
                cl_end = cl.get("end_time", 0.0)
                if max(0.0, min(u_end, cl_end) - max(u_start, cl_start)) >= 3.0:
                    if cl.get("claim_type") in ["STATISTICAL", "FINANCIAL", "HISTORICAL"] and cl.get("verification_status") in ["SUPPORTED", "PARTIALLY_SUPPORTED"]:
                        return SemanticRole.EVIDENCE, 0.85

        # 7. Linguistic pattern matches
        if any(p.search(text_lower) for p in self.transition_patterns):
            return SemanticRole.TRANSITION, 0.85

        if any(p.search(text_lower) for p in self.callback_patterns):
            return SemanticRole.CALLBACK, 0.80

        if any(p.search(text_lower) for p in self.conclusion_patterns):
            return SemanticRole.CONCLUSION, 0.85

        if any(p.search(text_lower) for p in self.counterargument_patterns):
            return SemanticRole.COUNTERARGUMENT, 0.85

        if any(p.search(text_lower) for p in self.analogy_patterns):
            return SemanticRole.ANALOGY, 0.85

        if any(p.search(text_lower) for p in self.example_patterns):
            return SemanticRole.EXAMPLE, 0.80

        if any(p.search(text_lower) for p in self.anecdote_patterns):
            return SemanticRole.ANECDOTE, 0.80

        # 8. Chapter context heuristics (Only for CONCLUSION)
        if unit.chapter_title:
            ch_lower = unit.chapter_title.lower()
            if ("conclusão" in ch_lower or "final" in ch_lower) and any(w in text_lower for w in ["ou seja", "então", "portanto", "fim"]):
                return SemanticRole.CONCLUSION, 0.75

        # 9. Explanatory Argument vs Other
        # (Being inside an ARGUMENTATIVE chapter does NOT make non-arguments into arguments)
        if any(w in text_lower for w in ["porque", "ou seja", "por isso", "acontece que", "o fato é", "basicamente", "funciona assim"]):
            return SemanticRole.ARGUMENT, 0.75

        if has_aside:
            return SemanticRole.PRODUCTION_ASIDE, 0.80

        return SemanticRole.ARGUMENT if unit.duration >= 20.0 else SemanticRole.OTHER, 0.60
