import os
import re
import json
import difflib
import logging
from typing import List, Dict, Any, Tuple, Optional

from video_editor.analyzer.base import SegmentCategory
from video_editor.core.persona import load_persona

logger = logging.getLogger(__name__)

# Brazilian Portuguese discourse fillers common in talking head videos
FILLERS = {
    "é", "eh", "ah", "tipo", "assim", "né", "então", "ó", "cara", "mano",
    "pera", "peraí", "sabe", "veja", "olha", "aqui", "bem", "quer dizer",
    "ou seja", "aí", "daí", "bom"
}

# Equivalence mapping for common spoken contractions and Whisper ASR variations
WORD_EQUIVALENCES = {
    "pra": "para", "pras": "paras", "pro": "para", "pros": "paras",
    "tá": "está", "tava": "estava", "tô": "estou", "tão": "estão",
    "cê": "você", "cês": "vocês",
    "dum": "de um", "duma": "de uma", "num": "em um", "numa": "em uma",
    "né": "não é"
}

# Number words in Portuguese
NUMBER_WORDS = {
    "zero", "um", "uma", "dois", "duas", "três", "quatro", "cinco", "seis", "sete",
    "oito", "nove", "dez", "onze", "doze", "treze", "quatorze", "quinze", "dezesseis",
    "dezessete", "dezoito", "dezenove", "vinte", "trinta", "quarenta", "cinquenta",
    "sessenta", "setenta", "oitenta", "noventa", "cem", "cento", "duzentos", "trezentos",
    "quatrocentos", "quinhentos", "seiscentos", "setecentos", "oitocentos", "novecentos",
    "mil", "milhão", "milhões", "bilhão", "bilhões", "trilhão", "trilhões"
}

# Rhetorical intensifiers
INTENSIFIERS = {
    "muito", "muita", "muitos", "muitas", "demais", "extremamente", "absurdamente",
    "super", "hiper", "mega", "bastante", "enorme", "enormes", "gigante", "gigantes",
    "terrível", "terríveis", "incrível", "incríveis", "realmente", "totalmente",
    "completamente", "de verdade", "de vez", "em dobro"
}

# Corrective / reformulation markers that introduce a semantic alternative
REFORMULATION_MARKERS = [
    "na verdade", "ou seja", "quer dizer", "melhor dizendo", "ou melhor",
    "digo", "em outras palavras", "isto é", "não mas"
]

# Cues indicating that segment A was an acknowledged tangent or digression
DIGRESSION_CUES = [
    "não vou ficar entrando nesse tópico",
    "não vou entrar nesse tópico",
    "não vou entrar nesse",
    "não vou ficar entrando",
    "não é o assunto do vídeo",
    "não é o assunto aqui",
    "não é o foco aqui",
    "não é o foco do vídeo",
    "mas não vou entrar",
    "mas isso é outro assunto",
    "mas isso é outra história",
    "mas enfim",
    "fechando parênteses",
    "fecha parênteses",
    "deixa pra lá",
    "nem vou entrar nisso",
    "não cabe aqui",
    "mas voltando",
    "voltando ao assunto",
    "voltando aqui"
]

# Markers introducing concrete examples
EXAMPLE_CUES = [
    "por exemplo", "tipo assim", "vou dar um exemplo", "dando um exemplo",
    "como exemplo", "pra você ter uma ideia", "pra você entender", "vamos supor", "imagina que"
]

# Patterns introducing metaphors, comparisons or analogies
ANALOGY_CUES = [
    r"\bcomo se fosse[sm]?\b",
    r"\btipo uma?\b",
    r"\bespécie de\b",
    r"\bé como se\b",
    r"\bcomparado a\b"
]

# Stopwords for semantic content overlap calculation
SEMANTIC_STOPWORDS = {
    "o", "a", "os", "as", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das",
    "em", "no", "na", "nos", "nas", "por", "pelo", "pela", "pelos", "pelas", "com",
    "para", "pra", "pro", "pras", "pros", "que", "e", "ou", "se", "mas", "como",
    "mais", "menos", "não", "já", "quando", "onde", "quem", "esse", "essa", "isso",
    "este", "esta", "isto", "aquele", "aquela", "aquilo", "ele", "ela", "eles", "elas",
    "meu", "minha", "meus", "minhas", "seu", "sua", "seus", "suas", "nosso", "nossa",
    "nossos", "nossas", "foi", "era", "é", "eh", "ser", "ter", "tem", "tinha", "vai",
    "vou", "ia", "aí", "daí", "então", "né", "tá", "cara", "mano", "tipo", "assim", "sabe",
    "seja"
}

# Semantic root/derivation equivalences
SEMANTIC_EQUIVALENCES = {
    "produz": "produtividade",
    "produzir": "produtividade",
    "produção": "produtividade",
    "frança": "francês",
    "alemanha": "alemão",
    "brasil": "brasileiro",
    "estados unidos": "americano",
    "eua": "americano"
}


def normalize_text(text: str) -> str:
    """Lowercases and strips punctuation, keeping alphanumeric words."""
    cleaned = re.sub(r"[^\w\s]", " ", text.lower(), flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def tokenize(text: str) -> List[str]:
    """Tokenizes normalized text into word tokens."""
    norm = normalize_text(text)
    return norm.split() if norm else []


def are_words_matching(w1: str, w2: str) -> bool:
    """Checks if two words are identical or equivalent under ASR variation."""
    if w1 == w2:
        return True
    w1_norm = WORD_EQUIVALENCES.get(w1, w1)
    w2_norm = WORD_EQUIVALENCES.get(w2, w2)
    if w1_norm == w2_norm:
        return True
    # If both length >= 4, allow small ASR typos or plural variations (e.g. problema vs problemas)
    if len(w1) >= 4 and len(w2) >= 4:
        ratio = difflib.SequenceMatcher(None, w1, w2).ratio()
        if ratio >= 0.80:
            return True
    return False


def are_semantic_words_matching(w1: str, w2: str) -> bool:
    """Checks semantic word equivalence (lemmas, derivations, nationalities)."""
    if w1 == w2:
        return True
    if are_words_matching(w1, w2):
        return True
    if SEMANTIC_EQUIVALENCES.get(w1) == w2 or SEMANTIC_EQUIVALENCES.get(w2) == w1:
        return True
    if len(w1) >= 4 and len(w2) >= 4:
        if w1[:4] == w2[:4] and (w1.startswith("fran") or w1.startswith("prod") or w1.startswith("bras")):
            return True
        if difflib.SequenceMatcher(None, w1, w2).ratio() >= 0.75:
            return True
    return False


def get_content_words(tokens: List[str]) -> List[str]:
    """Extracts non-stopword lexical tokens for information analysis."""
    return [w for w in tokens if w not in SEMANTIC_STOPWORDS and len(w) >= 3]


def compute_information_overlap(tokens_a: List[str], tokens_b: List[str]) -> Tuple[float, float]:
    """
    Computes bidirectional semantic information overlap:
    - a_information_covered_by_b: fraction of content words of A covered in B
    - b_new_information: fraction of content words in B not present in A
    """
    cw_a = get_content_words(tokens_a)
    cw_b = get_content_words(tokens_b)
    if not cw_a:
        return 0.0, 1.0 if cw_b else 0.0
    if not cw_b:
        return 0.0, 0.0

    matched_a = sum(1 for wa in cw_a if any(are_semantic_words_matching(wa, wb) for wb in cw_b))
    matched_b = sum(1 for wb in cw_b if any(are_semantic_words_matching(wb, wa) for wa in cw_a))

    a_cov = matched_a / len(cw_a)
    b_new = (len(cw_b) - matched_b) / len(cw_b)
    return round(a_cov, 3), round(b_new, 3)


def strip_leading_fillers(tokens: List[str]) -> Tuple[List[str], List[str]]:
    """Separates leading filler words from the core lexical tokens."""
    stripped_fillers = []
    idx = 0
    while idx < len(tokens) and tokens[idx] in FILLERS:
        stripped_fillers.append(tokens[idx])
        idx += 1
    return tokens[idx:], stripped_fillers


class RetakeDetectorV2:
    """
    Advanced Retake and Redundancy Detector V2:
    1. Word-level alignment and Whisper timestamp awareness.
    2. Prefix containment (asymmetric coverage for false starts repeated at start of next take).
    3. Suffix-prefix overlap (anadiplosis / restart points).
    4. Asymmetric metrics: containment_score, prefix_score, suffix_prefix_score.
    5. Intentional repetition guard (protects numbers, rhetorical intensification, persona timing).
    6. Semantic retake candidates (reformulation markers).
    7. LLM Judge (Gemini API with conservative structured fallback).
    8. Final take bias for solo talking head videos.
    """

    def __init__(self):
        self.api_key = os.getenv("GEMINI_API_KEY")
        self.client = None
        if self.api_key:
            try:
                from google import genai
                self.client = genai.Client(api_key=self.api_key)
                logger.info("Gemini API client initialized for RetakeDetectorV2 LLM Judge.")
            except Exception as e:
                logger.warning(f"Could not initialize Gemini API: {e}")

    # =========================================================================
    # 1. Asymmetric Metrics
    # =========================================================================

    def compute_prefix_containment(
        self,
        tokens_a: List[str],
        tokens_b: List[str]
    ) -> Tuple[float, int, int]:
        """
        Computes the fraction of tokens in A that appear in the prefix of B.
        Returns: (coverage, matched_words, extra_words_in_b)
        """
        if not tokens_a or not tokens_b:
            return 0.0, 0, 0

        # Lookahead up to len(A) + 3 in B to allow for small word insertions/hesitations
        lookahead_limit = min(len(tokens_b), len(tokens_a) + 3)
        b_window = tokens_b[:lookahead_limit]

        matched = 0
        b_idx = 0
        for a_word in tokens_a:
            found_idx = -1
            for j in range(b_idx, min(len(b_window), b_idx + 3)):
                if are_words_matching(a_word, b_window[j]):
                    found_idx = j
                    break
            if found_idx != -1:
                matched += 1
                b_idx = found_idx + 1

        coverage = matched / len(tokens_a)
        extra_words_in_b = max(0, len(tokens_b) - len(tokens_a))
        return round(coverage, 3), matched, extra_words_in_b

    def compute_general_containment(
        self,
        tokens_a: List[str],
        tokens_b: List[str]
    ) -> Tuple[float, int]:
        """
        Computes the fraction of tokens in A that appear anywhere inside B.
        Returns: (containment_score, matched_words)
        """
        if not tokens_a or not tokens_b:
            return 0.0, 0
        if len(tokens_a) > len(tokens_b) + 2:
            return 0.0, 0

        best_matched = 0
        max_start = min(6, max(1, len(tokens_b) - len(tokens_a) + 1))
        for start_b in range(max_start):
            matched = 0
            b_idx = start_b
            for a_word in tokens_a:
                for j in range(b_idx, min(len(tokens_b), b_idx + 3)):
                    if are_words_matching(a_word, tokens_b[j]):
                        matched += 1
                        b_idx = j + 1
                        break
            if matched > best_matched:
                best_matched = matched

        coverage = best_matched / len(tokens_a)
        return round(coverage, 3), best_matched

    def compute_suffix_prefix_overlap(
        self,
        tokens_a: List[str],
        tokens_b: List[str]
    ) -> Tuple[float, int, List[str]]:
        """
        Detects overlap between the end (suffix) of A and the beginning (prefix) of B.
        Example: A ends with '...o problema é produtividade', B starts with 'produtividade é o problema...'
        Returns: (overlap_score, overlap_count, overlap_tokens)
        """
        if len(tokens_a) < 2 or len(tokens_b) < 2:
            return 0.0, 0, []

        # Strict suffix: k must be strictly less than both lengths so it's not a full prefix match
        max_k = min(8, len(tokens_a) - 1, len(tokens_b) - 1)
        best_overlap = 0
        best_tokens: List[str] = []

        if max_k >= 2:
            for k in range(2, max_k + 1):
                suffix_a = tokens_a[-k:]
                prefix_b = tokens_b[:k]

                # In a true suffix-prefix overlap, the entire suffix of length k must match the prefix of length k
                all_match = True
                for i in range(k):
                    if not are_words_matching(suffix_a[i], prefix_b[i]):
                        all_match = False
                        break

                if all_match and k > best_overlap:
                    best_overlap = k
                    best_tokens = prefix_b

        # If no multi-word overlap, check if the single final content word of A matches the initial word of B
        if best_overlap == 0 and tokens_a and tokens_b:
            last_a = tokens_a[-1]
            first_b = tokens_b[0]
            if last_a not in FILLERS and len(last_a) >= 4 and are_words_matching(last_a, first_b):
                best_overlap = 1
                best_tokens = [first_b]

        score = best_overlap / max(2, min(len(tokens_a), 5))
        return round(score, 3), best_overlap, best_tokens

    def compute_symmetric_similarity(self, tokens_a: List[str], tokens_b: List[str]) -> float:
        """Standard sequence similarity ratio (2 * M / (T_a + T_b))."""
        if not tokens_a or not tokens_b:
            return 0.0
        matcher = difflib.SequenceMatcher(None, tokens_a, tokens_b)
        return round(matcher.ratio(), 3)

    # =========================================================================
    # 2. Intentional Repetition Guard
    # =========================================================================

    def is_intentional_repetition(
        self,
        seg_a: Dict[str, Any],
        seg_b: Dict[str, Any],
        tokens_a: List[str],
        tokens_b: List[str]
    ) -> Tuple[bool, str]:
        """
        Detects intentional rhetorical repetition:
        1. Number representations: '588. Quinhentos e oitenta e oito.'
        2. Intensification / emphasis: 'É caro. É MUITO caro.' / 'São problemas. Problemas enormes.'
        3. Rhetorical questions or deadpan punchlines protected by PERSONA.md.
        """
        text_a = seg_a.get("transcript", "").strip()
        text_b = seg_b.get("transcript", "").strip()

        # Rule 1: Number repetition (Digits vs Words)
        digits_a = re.findall(r"\b\d+\b", text_a)
        digits_b = re.findall(r"\b\d+\b", text_b)
        num_words_a = [w for w in tokens_a if w in NUMBER_WORDS]
        num_words_b = [w for w in tokens_b if w in NUMBER_WORDS]

        if digits_a and (num_words_b or digits_b == digits_a):
            return True, f"Repetição intencional de número ('{text_a}' -> '{text_b}') para clareza"
        if num_words_a and (digits_b or num_words_b):
            return True, f"Repetição intencional de valor numérico por extenso/dígito"

        # Rule 2: Adjective / Adverb Intensification
        # Case A: A is short statement, B adds an intensifier
        if len(tokens_a) <= 5:
            # Check if B contains an intensifier word that wasn't in A
            new_intensifiers = [w for w in tokens_b if w in INTENSIFIERS and w not in tokens_a]
            if new_intensifiers:
                # Check if core nouns/adjectives of A are in B
                core_a = [w for w in tokens_a if w not in FILLERS]
                if core_a and any(w in tokens_b for w in core_a):
                    return True, f"Ênfase retórica intencional com intensificador ('{new_intensifiers[0]}')"

        # Case B: Anadiplosis / rhetorical emphasis ("São problemas. Problemas enormes.")
        if len(tokens_a) <= 6 and len(tokens_b) <= 6:
            overlap = set(tokens_a).intersection(set(tokens_b)) - FILLERS
            if overlap:
                # If B has an adjective or intensifier extending the keyword
                if any(w in INTENSIFIERS for w in tokens_b) or text_a.endswith("!"):
                    return True, "Construção de ênfase dramática (repetição de palavra-chave com expansão)"

        # Rule 3: PERSONA.md guidance
        try:
            persona = load_persona()
            if persona.is_active:
                p_text = persona.content.lower()
                # Rhetorical question followed by answer
                if text_a.endswith("?") and not text_b.endswith("?"):
                    return True, "Par de pergunta retórica e resposta (protegido pela Persona)"
                # Deadpan punchlines
                if ("deadpan" in p_text or "punchline" in p_text or "pausas podem ser intencionais" in p_text):
                    if any(w in tokens_a for w in ["né", "pois é", "entendeu", "maravilha", "sabe"]):
                        return True, "Pontuação rítmica / fechamento cômico protegido pela Persona"
        except Exception:
            pass

        return False, ""

    # =========================================================================
    # 3. Semantic Relationship Evaluation
    # =========================================================================

    def evaluate_semantic_relationship(
        self,
        seg_a: Dict[str, Any],
        seg_b: Dict[str, Any],
        tokens_a: List[str],
        tokens_b: List[str],
        time_gap: float,
        prev_seg: Optional[Dict[str, Any]] = None,
        next_seg: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Evaluates the semantic relationship between segment A and segment B:
        - TOPIC_RETURN: A is an acknowledged digression, B returns to core topic ("Possível divagação removível")
        - SPECIFICATION: B adds temporal, numerical or named precision to A
        - EXAMPLE: B introduces a practical example
        - ELABORATION: B explains an analogy or adds new substantive information
        - SEMANTIC_RETAKE: A and B communicate essentially the same proposition, B replaces A
        - CONTINUATION: B naturally continues the line of thought
        Discourse markers (ou seja, na verdade, quer dizer, melhor dizendo) serve ONLY as auxiliary signals.
        All semantic categories return status="KEEP" for human editorial review (never auto-cut).
        """
        if time_gap > 5.0 or len(tokens_a) == 0 or len(tokens_b) == 0:
            return None

        text_a = seg_a.get("transcript", "").strip()
        text_b = seg_b.get("transcript", "").strip()
        text_a_lower = text_a.lower()
        text_b_lower = text_b.lower()

        # Check for auxiliary reformulation / discourse markers
        matched_marker = None
        for marker in REFORMULATION_MARKERS:
            if text_b_lower.startswith(marker) or f" {marker}" in text_b_lower[:len(marker) + 5]:
                matched_marker = marker
                break

        has_digression = any(cue in text_a_lower for cue in DIGRESSION_CUES)
        has_example = any(text_b_lower.startswith(cue) or f" {cue}" in text_b_lower[:len(cue) + 5] for cue in EXAMPLE_CUES)
        has_analogy = any(re.search(pat, text_a_lower) for pat in ANALOGY_CUES)

        a_cov, b_new = compute_information_overlap(tokens_a, tokens_b)

        # Trigger condition: auxiliary marker present, or specific discourse cue present
        if not (matched_marker or has_digression or has_example or has_analogy):
            return None

        # 1. LLM Judge if Gemini API is available
        if self.client:
            try:
                prompt = (
                    f"Você é o Juiz Editorial Sênior de corte de vídeo (YouTube Talking Head).\n"
                    f"Analise a relação semântica entre os segmentos A e B a seguir:\n\n"
                    f"Contexto:\n"
                    f"- Fala A: \"{text_a}\"\n"
                    f"- Intervalo de pausa: {time_gap:.2f}s\n"
                    f"- Fala B: \"{text_b}\"\n\n"
                    f"Classificações permitidas:\n"
                    f"- SEMANTIC_RETAKE: A e B comunicam essencialmente a mesma proposição, e B substitui A de forma mais clara ou completa.\n"
                    f"- SPECIFICATION: B torna A mais específico (precisão temporal, quantitativa ou nominal).\n"
                    f"- ELABORATION: B explica o mecanismo operacional ou acrescenta nova informação relevante a A.\n"
                    f"- EXAMPLE: B introduz um exemplo ilustrativo para A.\n"
                    f"- TOPIC_RETURN: A é um desvio/divagação reconhecido e B retoma o assunto principal do vídeo.\n"
                    f"- CONTINUATION: B continua naturalmente a linha de raciocínio de A.\n\n"
                    f"Responda EXCLUSIVAMENTE em JSON no schema:\n"
                    f"{{\n"
                    f"  \"relationship\": \"SEMANTIC_RETAKE\" | \"SPECIFICATION\" | \"ELABORATION\" | \"EXAMPLE\" | \"TOPIC_RETURN\" | \"CONTINUATION\",\n"
                    f"  \"a_information_covered_by_b\": 0.0 a 1.0,\n"
                    f"  \"b_new_information\": 0.0 a 1.0,\n"
                    f"  \"a_preserved_if_removed\": true | false,\n"
                    f"  \"confidence\": 0.0 a 1.0,\n"
                    f"  \"reason\": \"Justificativa editorial concisa\"\n"
                    f"}}"
                )
                response = self.client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt
                )
                if response and response.text:
                    clean_json = response.text.strip()
                    if clean_json.startswith("```json"):
                        clean_json = clean_json[7:]
                    if clean_json.endswith("```"):
                        clean_json = clean_json[:-3]
                    data = json.loads(clean_json.strip())
                    rel = data.get("relationship", "CONTINUATION")
                    cat = getattr(SegmentCategory, rel, SegmentCategory.CONTINUATION).value
                    return {
                        "target_segment_id": seg_a["id"],
                        "category": cat,
                        "status": "KEEP",
                        "suggested_action": "KEEP",
                        "rule_matched": rel,
                        "reason": data.get("reason", "Avaliação semântica via Juiz Editorial LLM"),
                        "confidence": float(data.get("confidence", 0.85)),
                        "metrics": {
                            "a_information_covered_by_b": float(data.get("a_information_covered_by_b", a_cov)),
                            "b_new_information": float(data.get("b_new_information", b_new)),
                            "a_preserved_if_removed": bool(data.get("a_preserved_if_removed", False)),
                            "time_gap": time_gap
                        }
                    }
            except Exception as e:
                logger.warning(f"Semantic LLM call failed: {e}. Falling back to deterministic heuristic evaluation.")

        # 2. Deterministic Heuristic Evaluation (Local / Offline mode)
        # TOPIC_RETURN: A acknowledged a tangent/digression, B returns to topic
        if has_digression:
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.TOPIC_RETURN.value,
                "status": "KEEP",
                "suggested_action": "KEEP",
                "rule_matched": "TOPIC_RETURN",
                "reason": "Possível divagação removível (retorno ao argumento principal após desvio)",
                "confidence": 0.92,
                "metrics": {
                    "a_information_covered_by_b": a_cov,
                    "b_new_information": b_new,
                    "a_preserved_if_removed": True,
                    "time_gap": time_gap
                }
            }

        # SPECIFICATION: B adds temporal, numerical or named precision
        a_has_duration = bool(re.search(r"\b(há\s+\d+\s+anos|estagnad[ao]\s+há|muito\s+tempo|décadas|anos\s+atrás)\b", text_a_lower))
        b_has_date = bool(re.search(r"\b(desde\s+\d{4}|em\s+\d{4}|a\s+partir\s+de\s+\d{4}|no\s+ano\s+de\s+\d{4})\b", text_b_lower))
        digits_a = re.findall(r"\b\d+\b", text_a)
        digits_b = re.findall(r"\b\d+\b", text_b)
        has_general_quant_a = bool(re.search(r"\b(vários|muitos|poucos|cerca\s+de|alguns)\b", text_a_lower))

        if (a_has_duration and b_has_date) or (has_general_quant_a and digits_b and not digits_a):
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.SPECIFICATION.value,
                "status": "KEEP",
                "suggested_action": "KEEP",
                "rule_matched": "SPECIFICATION",
                "reason": "B torna A mais específico (precisão temporal/quantitativa)",
                "confidence": 0.90,
                "metrics": {
                    "a_information_covered_by_b": a_cov,
                    "b_new_information": b_new,
                    "a_preserved_if_removed": False,
                    "time_gap": time_gap
                }
            }

        # EXAMPLE: B introduces an example
        if has_example:
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.EXAMPLE.value,
                "status": "KEEP",
                "suggested_action": "KEEP",
                "rule_matched": "EXAMPLE",
                "reason": "B introduz um exemplo ilustrativo para o conceito em A",
                "confidence": 0.90,
                "metrics": {
                    "a_information_covered_by_b": a_cov,
                    "b_new_information": b_new,
                    "a_preserved_if_removed": False,
                    "time_gap": time_gap
                }
            }

        # ELABORATION (Analogy unpacking): A presents an analogy, B explains mechanism
        if has_analogy:
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.ELABORATION.value,
                "status": "KEEP",
                "suggested_action": "KEEP",
                "rule_matched": "ELABORATION",
                "reason": "B desdobra o mecanismo operacional ou explica a analogia de A",
                "confidence": 0.88,
                "metrics": {
                    "a_information_covered_by_b": a_cov,
                    "b_new_information": b_new,
                    "a_preserved_if_removed": False,
                    "time_gap": time_gap
                }
            }

        # SEMANTIC_RETAKE: A and B communicate essentially the same proposition, B replaces A
        a_trailing = tokens_a and tokens_a[-1] in ["é", "que", "de", "com", "o", "a", "para", "em", "por", "virou"]
        if (a_cov >= 0.65 and b_new <= 0.45) or (a_cov >= 0.55 and a_trailing) or (a_cov >= 0.60 and b_new <= 0.35):
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.SEMANTIC_RETAKE.value,
                "status": "KEEP",
                "suggested_action": "KEEP",
                "rule_matched": "SEMANTIC_RETAKE",
                "reason": "A e B comunicam essencialmente a mesma proposição; B substitui A de forma mais clara ou completa",
                "confidence": 0.85,
                "metrics": {
                    "a_information_covered_by_b": a_cov,
                    "b_new_information": b_new,
                    "a_preserved_if_removed": True,
                    "time_gap": time_gap
                }
            }

        # ELABORATION: General substantive expansion with new information
        if b_new >= 0.50 and len(tokens_b) >= 8:
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.ELABORATION.value,
                "status": "KEEP",
                "suggested_action": "KEEP",
                "rule_matched": "ELABORATION",
                "reason": "B acrescenta nova informação relevante ao argumento de A",
                "confidence": 0.82,
                "metrics": {
                    "a_information_covered_by_b": a_cov,
                    "b_new_information": b_new,
                    "a_preserved_if_removed": False,
                    "time_gap": time_gap
                }
            }

        # CONTINUATION: Discourse marker connects adjacent ideas naturally
        if matched_marker:
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.CONTINUATION.value,
                "status": "KEEP",
                "suggested_action": "KEEP",
                "rule_matched": "CONTINUATION",
                "reason": "B é continuação natural do raciocínio de A",
                "confidence": 0.80,
                "metrics": {
                    "a_information_covered_by_b": a_cov,
                    "b_new_information": b_new,
                    "a_preserved_if_removed": False,
                    "time_gap": time_gap
                }
            }

        return None

    # =========================================================================
    # 4. LLM Judge
    # =========================================================================

    def llm_judge(
        self,
        seg_a: Dict[str, Any],
        seg_b: Dict[str, Any],
        prev_seg: Optional[Dict[str, Any]] = None,
        next_seg: Optional[Dict[str, Any]] = None,
        time_gap: float = 0.0
    ) -> Dict[str, Any]:
        """
        Structured LLM Judge:
        Sends candidate A, candidate B, surrounding context, pause, and Persona to Gemini.
        Returns: {
            "classification": "RETAKE_KEEP_SECOND" | "RETAKE_KEEP_FIRST" | "INTENTIONAL_REPETITION" | "CONTINUATION" | "BOTH_NEEDED" | "UNCERTAIN",
            "confidence": float,
            "rationale": str,
            "engine": "gemini" | "heuristic"
        }
        """
        transcript_a = seg_a.get("transcript", "").strip()
        transcript_b = seg_b.get("transcript", "").strip()
        prev_text = prev_seg.get("transcript", "").strip() if prev_seg else "(início do bloco)"
        next_text = next_seg.get("transcript", "").strip() if next_seg else "(fim do bloco)"

        persona_summary = "Canal de talking head solo informativo/investigativo. Erre sempre para o lado de MANTER. Não corte pausas cômicas ou ênfases."
        try:
            persona = load_persona()
            if persona.is_active:
                persona_summary = persona.content[:300].replace("\n", " ")
        except Exception:
            pass

        # 1. Try Gemini API if client is available
        if self.client:
            try:
                prompt = (
                    f"Você é o Juiz Editorial Sênior de corte de vídeo (YouTube Talking Head).\n"
                    f"Analise o par de falas a seguir e determine se o Candidato A foi um falso começo / retake descartado "
                    f"que deve ser removido em favor do Candidato B, ou se ambos devem ser mantidos.\n\n"
                    f"Contexto:\n"
                    f"- Fala anterior: \"{prev_text}\"\n"
                    f"- Candidato A: \"{transcript_a}\"\n"
                    f"- Pausa entre falas: {time_gap:.2f} segundos\n"
                    f"- Candidato B: \"{transcript_b}\"\n"
                    f"- Próxima fala: \"{next_text}\"\n"
                    f"- Estilo / Persona: {persona_summary}\n\n"
                    f"Pergunta central:\n"
                    f"\"Se eu remover o Candidato A, a fala fica mais direta sem perder informação, ritmo, humor, ênfase ou construção retórica?\"\n\n"
                    f"Classificações permitidas:\n"
                    f"- RETAKE_KEEP_SECOND: A é tentativa falha ou incompleta; B é a versão final que a substitui.\n"
                    f"- RETAKE_KEEP_FIRST: A é boa; B foi repetição desnecessária ou gagueira.\n"
                    f"- INTENTIONAL_REPETITION: Repetição retórica, ênfase dramática, número ou piada intencional.\n"
                    f"- CONTINUATION: B é continuação natural do raciocínio de A.\n"
                    f"- BOTH_NEEDED: Ambas as falas agregam conteúdo distinto e necessário.\n"
                    f"- UNCERTAIN: Caso ambíguo; manter por cautela editorial.\n\n"
                    f"Responda EXCLUSIVAMENTE em formato JSON com o seguinte schema:\n"
                    f"{{\n"
                    f"  \"classification\": \"RETAKE_KEEP_SECOND\" | \"RETAKE_KEEP_FIRST\" | \"INTENTIONAL_REPETITION\" | \"CONTINUATION\" | \"BOTH_NEEDED\" | \"UNCERTAIN\",\n"
                    f"  \"confidence\": 0.0 a 1.0,\n"
                    f"  \"rationale\": \"Uma frase concisa justificando a decisão editorial\"\n"
                    f"}}"
                )

                response = self.client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt
                )
                if response and response.text:
                    clean_json = response.text.strip()
                    if clean_json.startswith("```json"):
                        clean_json = clean_json[7:]
                    if clean_json.endswith("```"):
                        clean_json = clean_json[:-3]
                    data = json.loads(clean_json.strip())
                    data["engine"] = "gemini"
                    return data
            except Exception as e:
                logger.warning(f"LLM Judge call failed: {e}. Falling back to deterministic heuristic judge.")

        # 2. Deterministic Heuristic Judge (Offline / fallback mode)
        tokens_a = tokenize(transcript_a)
        tokens_b = tokenize(transcript_b)
        cov, matched, extra = self.compute_prefix_containment(tokens_a, tokens_b)

        # Check intentional repetition first
        is_rep, rep_reason = self.is_intentional_repetition(seg_a, seg_b, tokens_a, tokens_b)
        if is_rep:
            return {
                "classification": "INTENTIONAL_REPETITION",
                "confidence": 0.95,
                "rationale": rep_reason,
                "engine": "heuristic"
            }

        # Strong prefix containment with continuation in B
        if cov >= 0.88 and extra >= 3:
            return {
                "classification": "RETAKE_KEEP_SECOND",
                "confidence": 0.98,
                "rationale": f"{int(cov * 100)}% das palavras do trecho anterior reaparecem no início da próxima fala, que continua por mais {extra} palavras.",
                "engine": "heuristic"
            }

        # Verbatim repetition
        sim = self.compute_symmetric_similarity(tokens_a, tokens_b)
        if sim >= 0.95 and time_gap <= 2.5:
            return {
                "classification": "RETAKE_KEEP_SECOND",
                "confidence": 0.96,
                "rationale": f"Repetição quase idêntica em sequência imediata (similaridade: {int(sim*100)}%).",
                "engine": "heuristic"
            }

        # Moderate similarity / ambiguity
        if sim >= 0.50 or cov >= 0.50:
            return {
                "classification": "UNCERTAIN",
                "confidence": 0.70,
                "rationale": "Variação de vocabulário ou reformulação moderada; manter para revisão humana.",
                "engine": "heuristic"
            }

        return {
            "classification": "BOTH_NEEDED",
            "confidence": 0.90,
            "rationale": "Falhas ou ideias distintas que devem ser preservadas.",
            "engine": "heuristic"
        }

    # =========================================================================
    # 5. Core Pair Analysis Engine
    # =========================================================================

    def analyze_pair(
        self,
        seg_a: Dict[str, Any],
        seg_b: Dict[str, Any],
        prev_seg: Optional[Dict[str, Any]] = None,
        next_seg: Optional[Dict[str, Any]] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Analyzes an adjacent pair of speech segments.
        Returns a decision dict if a retake, repetition, or candidate was detected, else None.
        """
        tokens_a = tokenize(seg_a.get("transcript", ""))
        tokens_b = tokenize(seg_b.get("transcript", ""))

        if not tokens_a or not tokens_b:
            return None

        time_gap = max(0.0, round(seg_b["start_time"] - seg_a["end_time"], 3))

        # Check Intentional Repetition Guard first (protects rhetorical repetitions)
        is_intentional, int_reason = self.is_intentional_repetition(seg_a, seg_b, tokens_a, tokens_b)
        if is_intentional:
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.INTENTIONAL_REPETITION.value,
                "status": "KEEP",
                "suggested_action": "KEEP",
                "rule_matched": "INTENTIONAL_REPETITION",
                "reason": int_reason,
                "confidence": 0.95
            }

        # 1. Asymmetric Prefix Containment (RETAKE_PREFIX)
        # Raw tokens check
        cov, matched, extra_words = self.compute_prefix_containment(tokens_a, tokens_b)

        # Also test with leading fillers stripped (e.g. 'Então, são problemas...' -> 'São problemas...')
        core_a, fillers_a = strip_leading_fillers(tokens_a)
        core_b, fillers_b = strip_leading_fillers(tokens_b)
        if core_a and core_b and cov < 0.88:
            core_cov, core_matched, core_extra = self.compute_prefix_containment(core_a, core_b)
            if core_cov > cov:
                cov = core_cov
                matched = core_matched
                extra_words = max(0, len(tokens_b) - len(tokens_a))

        # Prefix Retake Trigger:
        # coverage >= 0.88 AND B has significant continuation (>= 3 words) AND time gap <= 5.0s
        if cov >= 0.88 and extra_words >= 3 and time_gap <= 5.0:
            pct_str = f"{int(cov * 100)}%"
            is_multiword = len(tokens_a) >= 2
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.RETAKE_PREFIX.value if is_multiword else SegmentCategory.POSSIBLE_CUT.value,
                "status": "CUT_AUTO" if is_multiword else "KEEP",
                "suggested_action": "CUT" if is_multiword else "KEEP",
                "rule_matched": "RETAKE_PREFIX",
                "reason": f"{pct_str} das palavras do trecho anterior reaparecem no início da próxima fala, que continua por mais {extra_words} palavras.",
                "confidence": round(0.90 + (cov * 0.10), 2),
                "metrics": {
                    "prefix_coverage": cov,
                    "matched_words": matched,
                    "extra_words_in_b": extra_words,
                    "time_gap": time_gap
                }
            }

        # 2. Verbatim Repetition (High symmetric similarity >= 0.95 and close gap <= 2.5s)
        sim = self.compute_symmetric_similarity(tokens_a, tokens_b)
        if sim >= 0.95 and time_gap <= 2.5:
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.CUT_AUTO.value,
                "status": "CUT_AUTO",
                "suggested_action": "CUT",
                "rule_matched": "VERBATIM_REPETITION",
                "reason": f"Repetição quase idêntica em sequência imediata (similaridade: {int(sim * 100)}%, intervalo: {time_gap:.1f}s)",
                "confidence": 0.98,
                "metrics": {"similarity": sim, "time_gap": time_gap}
            }

        # 3. Suffix-Prefix Overlap (RETAKE_SUFFIX_PREFIX)
        overlap_score, overlap_count, overlap_tokens = self.compute_suffix_prefix_overlap(tokens_a, tokens_b)
        if overlap_count >= 1 and time_gap <= 4.0:
            overlap_str = " ".join(overlap_tokens)
            # If A was short (<= 6 words) and 2+ words overlapped, suggest CUT; else KEEP
            if len(tokens_a) <= 6 and overlap_count >= 2:
                return {
                    "target_segment_id": seg_a["id"],
                    "category": SegmentCategory.RETAKE_SUFFIX_PREFIX.value,
                    "status": "CUT_AUTO",
                    "suggested_action": "CUT",
                    "rule_matched": "RETAKE_SUFFIX_PREFIX",
                    "reason": f"Final da fala anterior sobrepõe o início da próxima fala ('{overlap_str}') como falso começo.",
                    "confidence": 0.88,
                    "metrics": {"overlap_count": overlap_count, "time_gap": time_gap}
                }
            else:
                return {
                    "target_segment_id": seg_a["id"],
                    "category": SegmentCategory.RETAKE_SUFFIX_PREFIX.value,
                    "status": "KEEP",
                    "suggested_action": "KEEP",
                    "rule_matched": "RETAKE_SUFFIX_PREFIX",
                    "reason": f"Sobreposição lexical entre fim da fala e início da próxima ('{overlap_str}'). Mantido para revisão humana.",
                    "confidence": 0.75,
                    "metrics": {"overlap_count": overlap_count, "time_gap": time_gap}
                }

        # 4. Semantic Relationship Analysis (Reformulation, Specification, Tangents, Elaboration)
        sem_decision = self.evaluate_semantic_relationship(
            seg_a, seg_b, tokens_a, tokens_b, time_gap, prev_seg, next_seg
        )
        if sem_decision:
            return sem_decision

        # 5. Borderline cases -> LLM Judge
        if (0.70 <= cov < 0.88) or (0.75 <= sim < 0.95):
            judge_res = self.llm_judge(seg_a, seg_b, prev_seg, next_seg, time_gap)
            cls = judge_res.get("classification")
            conf = judge_res.get("confidence", 0.5)
            rationale = judge_res.get("rationale", "")

            if cls == "RETAKE_KEEP_SECOND" and conf >= 0.90 and time_gap <= 4.0:
                return {
                    "target_segment_id": seg_a["id"],
                    "category": SegmentCategory.RETAKE_PREFIX.value,
                    "status": "CUT_AUTO",
                    "suggested_action": "CUT",
                    "rule_matched": "LLM_VALIDATED_RETAKE",
                    "reason": f"Retake validado pelo Juiz Editorial: {rationale} (confiança: {int(conf * 100)}%)",
                    "confidence": conf
                }
            elif cls == "INTENTIONAL_REPETITION":
                return {
                    "target_segment_id": seg_a["id"],
                    "category": SegmentCategory.INTENTIONAL_REPETITION.value,
                    "status": "KEEP",
                    "suggested_action": "KEEP",
                    "rule_matched": "INTENTIONAL_REPETITION",
                    "reason": f"Repetição intencional validada pelo Juiz Editorial: {rationale}",
                    "confidence": conf
                }
            else:
                return {
                    "target_segment_id": seg_a["id"],
                    "category": SegmentCategory.POSSIBLE_CUT.value,
                    "status": "KEEP",
                    "suggested_action": "KEEP",
                    "rule_matched": "POSSIBLE_CUT",
                    "reason": f"Possível retake ou reformulação (similaridade: {int(sim*100)}%, cobertura: {int(cov*100)}%). Mantido para decisão humana.",
                    "confidence": 0.65
                }

        # 6. Moderate variation (45% to 74% similarity) -> POSSIBLE_CUT
        if 0.45 <= sim < 0.75 and time_gap <= 3.5:
            return {
                "target_segment_id": seg_a["id"],
                "category": SegmentCategory.POSSIBLE_CUT.value,
                "status": "KEEP",
                "suggested_action": "KEEP",
                "rule_matched": "POSSIBLE_CUT",
                "reason": f"Hesitação ou variação discursiva (similaridade: {int(sim * 100)}%)",
                "confidence": 0.60
            }

        return None

    # =========================================================================
    # 6. Full Analysis Pipeline for Segments
    # =========================================================================

    def process_segments(self, segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Executes RetakeDetectorV2 over a list of segments.
        Applies decisions to segments in-place and preserves conservative guarantees.
        """
        n = len(segments)
        for i in range(n - 1):
            seg_a = segments[i]
            # Don't override segments already cut by verbal resets
            if seg_a.get("status") == "CUT_AUTO" and seg_a.get("rule_matched") in ["VERBAL_RESET", "ABANDONED_FALSE_START"]:
                continue

            seg_b = segments[i + 1]
            prev_seg = segments[i - 1] if i > 0 else None
            next_seg = segments[i + 2] if i + 2 < n else None

            decision = self.analyze_pair(seg_a, seg_b, prev_seg, next_seg)
            if decision:
                seg_a["category"] = decision["category"]
                seg_a["status"] = decision["status"]
                seg_a["cut_reason"] = decision["reason"]
                seg_a["rule_matched"] = decision["rule_matched"]
                seg_a["confidence"] = decision["confidence"]

        return segments
