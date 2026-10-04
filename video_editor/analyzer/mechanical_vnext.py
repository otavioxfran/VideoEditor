"""
video_editor.analyzer.mechanical_vnext
======================================
Mechanical Cut Finder VNext (Minimal V1 Phase 2).

Principles:
1. SHADOW ONLY: Does not mutate production decisions.json, does not affect renderer or UI.
2. PURELY MECHANICAL: No LLM, no deep semantic claims, purely observable textual/temporal cues.
3. CONSERVATIVE CUT_AUTO: CUT_AUTO is reserved ONLY for unambiguous mechanical evidence
   (explicit verbal resets and strict abandoned prefixes).
4. PROTECT SEMANTICS: Any elaboration, specification, example, contrast, or rhetorical repetition
   is routed to SEMANTIC_REVIEW_REQUIRED. When in doubt, never auto-cut.
5. UNIVERSAL HEURISTICS: Absolutely zero domain-specific or video-specific entities/hardcodes.
"""

import re
import difflib
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

from video_editor.core.atomic_io import safe_atomic_write_json, atomic_read_json


# Spoken Portuguese verbal reset markers (purely linguistic)
EXPLICIT_RESET_PATTERNS = [
    r"\bn[ãa]o\s*,\s*pera\b",
    r"\bn[ãa]o\s+pera\b",
    r"\bpera\s*,\s*deixa\b",
    r"\bdeixa\s+eu\s+falar\s+de\s+novo\b",
    r"\bdeixa\s+eu\s+come[çc]ar\s+de\s+novo\b",
    r"\bdeixa\s+eu\s+recome[çc]ar\b",
    r"\bdeixa\s+eu\s+voltar\b",
    r"\bcorta\s*,\s*vou\s+de\s+novo\b",
    r"\bvou\s+come[çc]ar\s+de\s+novo\b",
    r"\bvou\s+de\s+novo\b",
    r"\bvou\s+recome[çc]ar\b",
    r"\bpara\s+tudo\b",
    r"\bespera\s+a[íi]\b",
    r"\bpera[íi]\b",
    r"\bcalma\s+a[íi]\b",
]

# Universal semantic protection markers: discourse connectives indicating continuation/elaboration
CONTRAST_STARTERS = {
    "mas", "porém", "porem", "contudo", "todavia", "entretanto", "no entanto",
    "por outro lado", "ao contrário", "ao contrario"
}

EXAMPLE_MARKERS = [
    "por exemplo", "como por exemplo", "um exemplo", "tipo quando", "a exemplo de"
]

ELABORATION_STARTERS = {
    "porque", "pois", "já que", "ja que", "visto que", "além disso", "alem disso",
    "e também", "e tambem", "sendo que", "ou seja", "quer dizer", "isto é", "isto e"
}

# Portuguese contractions normalization for accurate lexical alignment
CONTRACTION_MAP = {
    "pra": "para", "pras": "paras", "pro": "para", "pros": "paras",
    "tá": "está", "ta": "está", "tava": "estava", "tô": "estou", "to": "estou",
    "tão": "estão", "tao": "estão", "cê": "você", "ce": "você",
    "dum": "de um", "duma": "de uma", "num": "em um", "numa": "em uma",
    "né": "não é", "ne": "não é"
}


def normalize_token(w: str) -> str:
    """Normalizes a single token for lexical comparison."""
    clean = re.sub(r"[^\w\sáàâãéêíóôõúçÁÀÂÃÉÊÍÓÔÕÚÇ]", "", w.lower()).strip()
    return CONTRACTION_MAP.get(clean, clean)


def tokenize(text: str) -> List[str]:
    """Tokenizes text into normalized words."""
    raw_tokens = text.split()
    tokens = [normalize_token(t) for t in raw_tokens]
    return [t for t in tokens if t]


def compute_prefix_match(tokens_a: List[str], tokens_b: List[str]) -> Tuple[int, float]:
    """Computes how many consecutive tokens from the start of A match the start of B."""
    match_count = 0
    for a, b in zip(tokens_a, tokens_b):
        if a == b:
            match_count += 1
        else:
            break
    overlap_ratio = match_count / len(tokens_a) if tokens_a else 0.0
    return match_count, overlap_ratio


def compute_lexical_similarity(tokens_a: List[str], tokens_b: List[str]) -> Tuple[float, float]:
    """Computes Jaccard word set overlap and SequenceMatcher token ratio."""
    if not tokens_a or not tokens_b:
        return 0.0, 0.0
    set_a = set(tokens_a)
    set_b = set(tokens_b)
    jaccard = len(set_a & set_b) / len(set_a | set_b)
    matcher = difflib.SequenceMatcher(None, tokens_a, tokens_b)
    seq_ratio = matcher.ratio()
    return round(jaccard, 3), round(seq_ratio, 3)


def find_explicit_reset_marker(text: str) -> Optional[str]:
    """Detects spoken verbal reset expressions."""
    text_lower = text.lower()
    for pattern in EXPLICIT_RESET_PATTERNS:
        m = re.search(pattern, text_lower)
        if m:
            return m.group(0)
    return None


def is_semantic_protected(text_b: str, tokens_b: List[str]) -> Tuple[bool, str]:
    """Checks if the second segment is protected by semantic discourse indicators."""
    text_lower = text_b.lower().strip()

    # 1. Example marker
    for ex in EXAMPLE_MARKERS:
        if ex in text_lower:
            return True, f"Marcador de exemplificação detectado ('{ex}')"

    # 2. Contrast starter
    for c in CONTRAST_STARTERS:
        if text_lower.startswith(c) or (tokens_b and tokens_b[0] == c):
            return True, f"Conjunção adversativa/contraste inicial ('{c}')"

    # 3. Elaboration starter
    for el in ELABORATION_STARTERS:
        if text_lower.startswith(el) or (tokens_b and tokens_b[0] == el):
            return True, f"Conector de elaboração/causa inicial ('{el}')"

    return False, ""


class MechanicalCutFinderVNext:
    """
    Purely deterministic, conservative mechanical cut candidate finder.
    
    Evaluates adjacent segment pairs (A, B) and identifies:
    - EXPLICIT_RESTART: Verbal reset in A leading into B.
    - PREFIX_RESTART: A is an abandoned prefix completed by B.
    - NEAR_LITERAL_REPETITION: A and B are adjacent near-identical repetitions.
    - FALSE_START: A is a short truncated/abandoned start.
    - SELF_CORRECTION_PATTERN: Immediate formulaic substitution.
    - SEMANTIC_REVIEW_REQUIRED: All ambiguous/protected candidates.
    """

    def find_candidates(
        self,
        segments: List[Dict[str, Any]],
        job_id: str
    ) -> List[Dict[str, Any]]:
        candidates: List[Dict[str, Any]] = []
        candidate_counter = 1

        for i in range(len(segments) - 1):
            seg_a = segments[i]
            seg_b = segments[i + 1]

            text_a = seg_a.get("transcript", "") or seg_a.get("text", "")
            text_b = seg_b.get("transcript", "") or seg_b.get("text", "")

            tokens_a = tokenize(text_a)
            tokens_b = tokenize(text_b)

            if not tokens_a or not tokens_b:
                continue

            start_t = float(seg_a.get("start_time", 0.0))
            end_t = float(seg_a.get("end_time", 0.0))
            next_start = float(seg_b.get("start_time", 0.0))
            time_gap_ms = max(0, int(round((next_start - end_t) * 1000.0)))

            # Signals
            match_count, prefix_overlap = compute_prefix_match(tokens_a, tokens_b)
            jaccard_overlap, seq_ratio = compute_lexical_similarity(tokens_a, tokens_b)
            reset_marker = find_explicit_reset_marker(text_a)
            if not reset_marker and time_gap_ms < 1000:
                # Also check start of B for immediate reset
                reset_marker_b = find_explicit_reset_marker(text_b[:30])
                if reset_marker_b:
                    reset_marker = reset_marker_b

            signals = {
                "lexical_overlap": seq_ratio,
                "jaccard_overlap": jaccard_overlap,
                "prefix_overlap": round(prefix_overlap, 3),
                "prefix_match_count": match_count,
                "time_gap_ms": time_gap_ms,
                "reset_marker": reset_marker,
                "previous_word_count": len(tokens_a),
                "current_word_count": len(tokens_b)
            }

            is_protected, protect_reason = is_semantic_protected(text_b, tokens_b)

            candidate_type = None
            suggested_action = None
            reason = None

            # -------------------------------------------------------------
            # RULE 1: EXPLICIT_RESTART
            # -------------------------------------------------------------
            if reset_marker and time_gap_ms <= 4000:
                candidate_type = "EXPLICIT_RESTART"
                is_pure_reset_utterance = len(tokens_a) <= 10
                if is_protected:
                    suggested_action = "SEMANTIC_REVIEW_REQUIRED"
                    reason = f"Marcador de reset '{reset_marker}', porém com discurso protegido: {protect_reason}"
                elif prefix_overlap >= 0.35 or seq_ratio >= 0.35 or is_pure_reset_utterance:
                    suggested_action = "CUT_AUTO"
                    reason = f"Re-tentativa com marcador explícito de reset '{reset_marker}'"
                else:
                    suggested_action = "POSSIBLE_CUT"
                    reason = f"Marcador de reset '{reset_marker}' com baixo alinhamento léxico"

            # -------------------------------------------------------------
            # RULE 2: NEAR_LITERAL_REPETITION (Entire sentence identical or near-identical)
            # -------------------------------------------------------------
            elif seq_ratio >= 0.80 and time_gap_ms <= 4000:
                candidate_type = "NEAR_LITERAL_REPETITION"
                if is_protected:
                    suggested_action = "SEMANTIC_REVIEW_REQUIRED"
                    reason = f"Repetição quase idêntica ({int(seq_ratio*100)}%), porém com discurso protegido: {protect_reason}"
                elif len(tokens_a) <= 3 and len(tokens_b) <= 3:
                    # Very short repeated phrases (e.g. "nunca mais! nunca mais!") may be rhetorical emphasis
                    suggested_action = "SEMANTIC_REVIEW_REQUIRED"
                    reason = "Frase curta repetida (potencial ênfase retórica ou estilística)"
                elif seq_ratio >= 0.90 and time_gap_ms <= 2500 and len(tokens_a) >= 4:
                    suggested_action = "CUT_AUTO"
                    reason = f"Repetição quase literal consecutiva ({int(seq_ratio*100)}% similaridade lexical)"
                else:
                    suggested_action = "POSSIBLE_CUT"
                    reason = f"Repetição de alta similaridade ({int(seq_ratio*100)}%) sujeita a julgamento"

            # -------------------------------------------------------------
            # RULE 3: PREFIX_RESTART (Abandoned Prefix)
            # -------------------------------------------------------------
            elif match_count >= 3 and time_gap_ms <= 3000 and len(tokens_b) > len(tokens_a):
                # Minimum 3 words from start match identically and B is a longer continuation
                is_strict_prefix = match_count >= len(tokens_a) or (match_count / len(tokens_a) >= 0.70)

                if is_strict_prefix and not is_protected:
                    candidate_type = "PREFIX_RESTART"
                    if match_count >= 4 or match_count == len(tokens_a):
                        suggested_action = "CUT_AUTO"
                        reason = f"Frase anterior de {len(tokens_a)} palavras é prefixo estrito abandonado da seguinte ({match_count} palavras coincidentes)"
                    else:
                        suggested_action = "POSSIBLE_CUT"
                        reason = f"Prefixo parcial de {match_count} palavras repetido na frase seguinte"
                elif is_protected:
                    candidate_type = "SEMANTIC_REVIEW_REQUIRED"
                    suggested_action = "SEMANTIC_REVIEW_REQUIRED"
                    reason = f"Prefixo coincidente ({match_count} palavras), mas bloqueado por discurso protegido: {protect_reason}"
                elif seq_ratio >= 0.50:
                    candidate_type = "PREFIX_RESTART"
                    suggested_action = "POSSIBLE_CUT"
                    reason = f"Prefixo inicial comum de {match_count} palavras com divergência no corpo"

            # -------------------------------------------------------------
            # RULE 4: FALSE_START
            # -------------------------------------------------------------
            elif len(tokens_a) <= 3 and (end_t - start_t) <= 2.0 and time_gap_ms <= 2000:
                candidate_type = "FALSE_START"
                if is_protected:
                    suggested_action = "SEMANTIC_REVIEW_REQUIRED"
                    reason = f"Início curto, porém protegido: {protect_reason}"
                elif match_count >= 1:
                    suggested_action = "POSSIBLE_CUT"
                    reason = f"Falso começo de {len(tokens_a)} palavra(s) abandonado e reformulado"
                else:
                    suggested_action = "SEMANTIC_REVIEW_REQUIRED"
                    reason = f"Fragmento curto isolado ({len(tokens_a)} palavras) antes de fala completa"

            # -------------------------------------------------------------
            # RULE 5: SELF_CORRECTION_PATTERN
            # -------------------------------------------------------------
            elif 3 <= len(tokens_a) <= 10 and abs(len(tokens_a) - len(tokens_b)) <= 2 and seq_ratio >= 0.65 and time_gap_ms <= 2500:
                if not is_protected:
                    candidate_type = "SELF_CORRECTION_PATTERN"
                    suggested_action = "POSSIBLE_CUT"
                    reason = f"Padrão de auto-correção imediata com frame similar ({int(seq_ratio*100)}%)"
                else:
                    candidate_type = "SEMANTIC_REVIEW_REQUIRED"
                    suggested_action = "SEMANTIC_REVIEW_REQUIRED"
                    reason = f"Frame similar, porém com continuidade: {protect_reason}"

            # -------------------------------------------------------------
            # RULE 6: MODERATE TOPICAL OVERLAP -> SEMANTIC REVIEW
            # -------------------------------------------------------------
            elif seq_ratio >= 0.50 and time_gap_ms <= 3000:
                candidate_type = "SEMANTIC_REVIEW_REQUIRED"
                suggested_action = "SEMANTIC_REVIEW_REQUIRED"
                if is_protected:
                    reason = f"Similaridade tópica moderada ({int(seq_ratio*100)}%): {protect_reason}"
                else:
                    reason = f"Sobreposição lexical moderada ({int(seq_ratio*100)}%) sem evidência mecânica estrita de descarte"

            if candidate_type and suggested_action:
                cand = {
                    "candidate_id": f"{job_id}_mvnext_{candidate_counter:04d}",
                    "job_id": job_id,
                    "start": start_t,
                    "end": end_t,
                    "previous_segment_id": seg_a.get("id", i),
                    "current_segment_id": seg_b.get("id", i + 1),
                    "texto_anterior": text_a,
                    "texto_atual": text_b,
                    "candidate_type": candidate_type,
                    "signals": signals,
                    "suggested_action": suggested_action,
                    "reason": reason
                }
                candidates.append(cand)
                candidate_counter += 1

        return candidates

    def analyze_job(self, job_ctx: Any) -> Dict[str, Any]:
        """
        Runs candidate detection in shadow mode and writes analysis/mechanical_vnext_shadow.json.
        Does NOT touch decisions.json or manifest.
        """
        job_id = job_ctx.job_id
        dec_path = job_ctx.decisions_json_path

        if not dec_path.exists():
            raise FileNotFoundError(f"decisions.json não encontrado para o job {job_id}")

        dec = atomic_read_json(dec_path)
        segments = dec.get("segments", [])

        candidates = self.find_candidates(segments, job_id)

        by_type: Dict[str, int] = {}
        for c in candidates:
            by_type[c["candidate_type"]] = by_type.get(c["candidate_type"], 0) + 1

        cut_auto_count = sum(1 for c in candidates if c["suggested_action"] == "CUT_AUTO")
        possible_cut_count = sum(1 for c in candidates if c["suggested_action"] == "POSSIBLE_CUT")
        semantic_review_count = sum(1 for c in candidates if c["suggested_action"] == "SEMANTIC_REVIEW_REQUIRED")

        output_doc = {
            "job_id": job_id,
            "generated_at": datetime.now().isoformat(),
            "engine": "MechanicalCutFinderVNext",
            "version": "1.0.0",
            "summary": {
                "total_segments_analyzed": len(segments),
                "total_candidates": len(candidates),
                "cut_auto_count": cut_auto_count,
                "possible_cut_count": possible_cut_count,
                "semantic_review_count": semantic_review_count,
                "by_type": by_type
            },
            "candidates": candidates
        }

        shadow_path = job_ctx.analysis_dir / "mechanical_vnext_shadow.json"
        safe_atomic_write_json(shadow_path, output_doc, description="gravação de shadow do mechanical vnext")
        return output_doc
