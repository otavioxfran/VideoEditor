# video_editor/trim/semantic_core_guard.py
"""
Semantic Core Guard for Editorial Trim V1.1.
Enforces the mandatory rule:
"Na dúvida: CORE ou NEUTRAL_KEEP. OPTIONAL exige evidência positiva de dispensabilidade."

Topic-agnostic guardrail:
Derives semantic importance exclusively from:
1. VideoBrain.main_thesis / central_thesis;
2. Chapter context;
3. Claims data;
4. Semantic role & dependency graph (setup/payoff/callback);
5. Video-derived callback candidates / annotations;
6. Generic discursive linguistic patterns ("essa é a lição", "o ponto é", "em conclusão", "não é X, é Y", "se X, então Y").

NEVER contains hardcoded keywords or vocabulary from specific videos.
"""

import re
from typing import Dict, Any, List, Optional, Tuple
from video_editor.trim.schema import EditorUnit, SpanType, SemanticRole

# 1. Generic Discursive Conclusion & Consequence Patterns
GENERIC_CONCLUSION_PATTERNS = [
    re.compile(r"\b(essa\s+é\s+a\s+lição|a\s+lição\s+(do|desse)\s+vídeo|lição\s+do\s+vídeo)\b", re.I),
    re.compile(r"\b(o\s+problema\s+é|a\s+raiz\s+do\s+problema|a\s+raiz\s+da\s+questão)\b", re.I),
    re.compile(r"\b(o\s+problema\s+(do|da|de|nosso)\s+[a-zà-ú]+.*?é)\b", re.I),
    re.compile(r"\b(conclusão|em\s+suma|em\s+resumo|portanto|moral\s+da\s+história)\b", re.I),
    re.compile(r"\b(ou\s+seja,?\s+(essa\s+é|o\s+problema|a\s+raiz|a\s+lição|o\s+ponto))\b", re.I),
    re.compile(r"\b(no\s+fim\s+das\s+contas|o\s+ponto\s+central\s+é|o\s+ponto\s+é)\b", re.I),
    re.compile(r"\b(se\s+[a-zà-ú\s]{2,25}\s+.*?(o\s+problema\s+é\s+grave|fudeu|acabou|não\s+vai\s+mudar|vai\s+dar\s+ruim|dá\s+bosta))\b", re.I),
    re.compile(r"\b(se\s+[a-zà-ú\s]{2,20},?\s+então\s+[a-zà-ú\s]{2,20})\b", re.I),
]

# 2. Generic Contrast Resolution & Counterargument Refutation
GENERIC_CONTRAST_PATTERNS = [
    re.compile(r"\b(não\s+é\s+[a-zà-ú]{3,20},?\s+não\s+é\s+[a-zà-ú]{3,20})\b", re.I),
    re.compile(r"\b(não\s+é\s+[a-zà-ú]{3,20},?\s+(mas\s+sim|e\s+sim|é)\s+[a-zà-ú]{3,20})\b", re.I),
    re.compile(r"\b(não\s+é\s+nada\s+disso|não\s+é\s+nada\s+dessas?\s+(coisas|merdas))\b", re.I),
    re.compile(r"\b(não\s+adianta\s+nada\s+[a-zà-ú\s]{2,30}\s+porque\b)", re.I),
]

# 3. Generic Quantitative Evidence Patterns
GENERIC_QUANTITATIVE_PATTERNS = [
    re.compile(r"\b(\d+[\.,]?\d*\s*(%|por\s+cento|horas|dias|semanas|anos|trabalhadores|reais|dólares|bilhões|milhões))\b", re.I),
    re.compile(r"\b((um|1)\s+para\s+cada\s+\d+|\d+\s+por\s+\d+)\b", re.I),
    re.compile(r"\b(porque\s+[a-zà-ú\s]{2,15}\s+tem|por\s+isso\s+que|o\s+motivo\s+de|a\s+razão\s+disso)\b", re.I),
]

COMMON_STOPWORDS = {
    "sobre", "quando", "muito", "fazer", "porque", "então", "assim", "agora",
    "depois", "onde", "para", "com", "uma", "este", "esse", "isso", "esta",
    "essa", "pelo", "pela", "como", "mais", "menos", "tinha", "foram", "são"
}


class SemanticCoreGuard:
    """
    Evaluates sub-spans before any OPTIONAL classification is permitted.
    If strong semantic protection is found, OPTIONAL is strictly forbidden,
    forcing the span to CORE or NEUTRAL_KEEP.
    """

    @classmethod
    def evaluate_protection(
        cls,
        text: str,
        unit: Optional[EditorUnit] = None,
        video_brain_data: Optional[Dict[str, Any]] = None,
        claims_data: Optional[List[Dict[str, Any]]] = None,
        is_callback_candidate: bool = False
    ) -> Tuple[bool, str, SpanType]:
        """
        Returns:
            (is_protected: bool, reason: str, suggested_type: SpanType)
        """
        text_clean = text.strip()
        if not text_clean:
            return False, "Empty span", SpanType.NON_SPEECH_GAP

        # 1. Generic Conclusion & Explicit Consequence Language Check
        for pat in GENERIC_CONCLUSION_PATTERNS:
            if pat.search(text_clean):
                return True, "Encerramento/conclusão explícita ou implicação causal direta", SpanType.CORE

        # 2. Generic Contrast Resolution / Counterargument Refutation
        for pat in GENERIC_CONTRAST_PATTERNS:
            if pat.search(text_clean):
                return True, "Resolução de contraste ou refutação de contra-argumento", SpanType.CORE

        # 3. Contextual VideoBrain Main Thesis Overlap
        if video_brain_data:
            ct = (
                video_brain_data.get("main_thesis", "") or
                video_brain_data.get("central_thesis", "") or
                video_brain_data.get("thesis", "") or
                video_brain_data.get("core_message", "")
            )
            if isinstance(ct, dict):
                ct = ct.get("text", "")
            if ct:
                ct_words = {
                    w.lower() for w in re.findall(r"\b[a-zà-ú]{4,}\b", ct.lower())
                    if w.lower() not in COMMON_STOPWORDS
                }
                span_words = {
                    w.lower() for w in re.findall(r"\b[a-zà-ú]{4,}\b", text_clean.lower())
                    if w.lower() not in COMMON_STOPWORDS
                }
                overlap = ct_words.intersection(span_words)
                if len(overlap) >= 2:
                    return True, f"Forte sobreposição semântica com tese central do vídeo: {overlap}", SpanType.CORE

        # 4. Contextual Chapter Context Overlap
        if unit and unit.chapter_title:
            ch_words = {
                w.lower() for w in re.findall(r"\b[a-zà-ú]{4,}\b", unit.chapter_title.lower())
                if w.lower() not in COMMON_STOPWORDS
            }
            span_words = {
                w.lower() for w in re.findall(r"\b[a-zà-ú]{4,}\b", text_clean.lower())
                if w.lower() not in COMMON_STOPWORDS
            }
            if len(ch_words.intersection(span_words)) >= 2:
                return True, f"Sustentação direta do tema do capítulo '{unit.chapter_title}'", SpanType.CORE

        # 5. Contextual Semantic Role of Unit
        if unit:
            if unit.semantic_role in [SemanticRole.THESIS, SemanticRole.CONCLUSION, SemanticRole.COUNTERARGUMENT]:
                return True, f"Função discursiva estrutural protegida ({unit.semantic_role.value})", SpanType.CORE

        # 6. Contextual Dependency Graph Protection (setup/payoff/callback)
        if unit:
            if any(e.relation.value in ["REQUIRES_SETUP", "HAS_PAYOFF", "ELABORATES"] for e in unit.dependencies_incoming):
                return True, "Sustentação de dependência incoming (setup/payoff)", SpanType.CORE

            if any(e.relation.value == "CALLBACK_TO" for e in unit.dependencies_outgoing):
                return True, "Elemento de callback referencial na narrativa", SpanType.CORE

        # 7. Video-Derived Callback Candidates / Annotations
        unit_flags = unit.semantic_annotations if unit else []
        if is_callback_candidate or "POSSIBLE_LONG_RANGE_CALLBACK" in unit_flags or "CALLBACK" in unit_flags:
            return True, "Candidato a callback / recorrência temática protegido até resolução humana", SpanType.CORE

        # 8. Contextual Claims Data Overlap
        if claims_data and isinstance(claims_data, list):
            for claim in claims_data:
                c_text = ""
                if isinstance(claim, dict):
                    c_text = claim.get("claim", claim.get("statement", claim.get("text", "")))
                elif isinstance(claim, str):
                    c_text = claim
                if c_text:
                    c_words = {
                        w.lower() for w in re.findall(r"\b[a-zà-ú]{4,}\b", c_text.lower())
                        if w.lower() not in COMMON_STOPWORDS
                    }
                    span_words = {
                        w.lower() for w in re.findall(r"\b[a-zà-ú]{4,}\b", text_clean.lower())
                        if w.lower() not in COMMON_STOPWORDS
                    }
                    if len(c_words.intersection(span_words)) >= 2:
                        return True, "Ancoragem direta a claim factual/empírico catalogado", SpanType.CORE

        # 9. Generic Quantitative Evidence / Causal Claims
        for pat in GENERIC_QUANTITATIVE_PATTERNS:
            if pat.search(text_clean):
                return True, "Evidência quantitativa, relacional ou estatística substantiva", SpanType.CORE

        return False, "Sem proteção de núcleo semântico", SpanType.CORE
