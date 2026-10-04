"""
video_editor.core.canonical_hash
================================
Defines the canonical render plan and hashing contract for Minimal V1.

Core principles:
1. Determinism: Logical equivalence produces identical 64-char SHA-256 hashes regardless
   of JSON indentation, dictionary key ordering, or volatile metadata (timestamps, etc.).
2. Zero Divergence: The canonical hash is computed directly from the effective render plan
   that the renderer executes.
3. Integer Millisecond Precision: Floating-point time intervals are normalized to integer
   milliseconds to prevent floating-point serialization jitter.
"""

import json
import hashlib
from typing import Dict, Any, List, Optional, Tuple


RENDER_CONTRACT_VERSION = 1


def build_effective_render_plan(
    decisions: Dict[str, Any],
    total_duration: Optional[float] = None
) -> Dict[str, Any]:
    """
    Builds the effective rough cut render plan from decisions.json.
    
    This function is the SINGLE SOURCE OF TRUTH shared between:
    - canonical_decisions_hash (to determine staleness)
    - render_rough_cut_version (to generate FFmpeg cut/keep segments)

    Any editorial decision change (CUT_AUTO <-> KEEP, silence COMPRESS <-> KEEP)
    directly modifies the keep intervals returned by this plan.
    """
    if total_duration is None:
        total_duration = float(decisions.get("metadata", {}).get("duration", 0.0))
        if total_duration <= 0.0:
            # Fallback to maximum segment end time if metadata duration is 0
            segs = decisions.get("segments", [])
            if segs:
                total_duration = max(float(s.get("end_time", 0.0)) for s in segs)

    silences = decisions.get("silences", [])
    raw_cuts: List[Tuple[float, float]] = []

    # 1. Segments marked as CUT_AUTO or overridden to cut
    for s in decisions.get("segments", []):
        if s.get("status") == "CUT_AUTO":
            start_t = float(s.get("start_time", 0.0))
            end_t = float(s.get("end_time", 0.0))
            if end_t > start_t:
                raw_cuts.append((start_t, end_t))

    # 2. Silences marked as COMPRESS
    for sil in silences:
        if sil.get("status") == "COMPRESS":
            cs = sil.get("cut_start_time")
            ce = sil.get("cut_end_time")
            if cs is not None and ce is not None:
                cs_f = float(cs)
                ce_f = float(ce)
                if ce_f > cs_f:
                    raw_cuts.append((cs_f, ce_f))

    # If no cuts, keep the whole video
    if not raw_cuts:
        if total_duration > 0.0:
            keep_sec = [{"start": 0.0, "end": round(total_duration, 3)}]
            keep_ms = [{"start_ms": 0, "end_ms": int(round(total_duration * 1000.0))}]
        else:
            keep_sec = []
            keep_ms = []

        return {
            "render_contract_version": RENDER_CONTRACT_VERSION,
            "total_duration_ms": int(round(total_duration * 1000.0)),
            "keep_intervals_ms": keep_ms,
            "cut_intervals_ms": [],
            "keep_intervals_sec": keep_sec,
        }

    # Sort cuts chronologically
    sorted_cuts = sorted(raw_cuts, key=lambda x: x[0])

    # Merge overlapping or adjacent cuts within 50ms tolerance (matches renderer behavior)
    merged_cuts: List[Tuple[float, float]] = []
    cur_s, cur_e = sorted_cuts[0]
    for s, e in sorted_cuts[1:]:
        if s <= cur_e + 0.05:
            cur_e = max(cur_e, e)
        else:
            merged_cuts.append((cur_s, cur_e))
            cur_s, cur_e = s, e
    merged_cuts.append((cur_s, cur_e))

    # Invert cuts to derive keep intervals
    keep_sec: List[Dict[str, float]] = []
    keep_ms: List[Dict[str, int]] = []
    cut_ms: List[Dict[str, int]] = []

    last_end = 0.0
    for cs, ce in merged_cuts:
        c_start_ms = int(round(cs * 1000.0))
        c_end_ms = int(round(ce * 1000.0))
        cut_ms.append({"start_ms": c_start_ms, "end_ms": c_end_ms})

        if cs - last_end > 0.05:
            k_start = round(last_end, 3)
            k_end = round(cs, 3)
            keep_sec.append({"start": k_start, "end": k_end})
            keep_ms.append({
                "start_ms": int(round(k_start * 1000.0)),
                "end_ms": int(round(k_end * 1000.0)),
            })
        last_end = ce

    if total_duration - last_end > 0.05:
        k_start = round(last_end, 3)
        k_end = round(total_duration, 3)
        keep_sec.append({"start": k_start, "end": k_end})
        keep_ms.append({
            "start_ms": int(round(k_start * 1000.0)),
            "end_ms": int(round(k_end * 1000.0)),
        })

    return {
        "render_contract_version": RENDER_CONTRACT_VERSION,
        "total_duration_ms": int(round(total_duration * 1000.0)),
        "keep_intervals_ms": keep_ms,
        "cut_intervals_ms": cut_ms,
        "keep_intervals_sec": keep_sec,
    }


def canonical_decisions_hash(
    decisions: Dict[str, Any],
    total_duration: Optional[float] = None
) -> str:
    """
    Computes a deterministic, collision-resistant 64-hex SHA-256 hash of the
    editorial decisions affecting the rough cut render.

    Invariants:
    - Key order, whitespace, and indentation in decisions.json do NOT affect the hash.
    - Volatile fields (decision_revision, metadata.titles, timestamps, feedbacks) do NOT affect the hash.
    - Any change affecting the rendered milliseconds changes the hash.
    - Output is always 64 hexadecimal characters.
    """
    plan = build_effective_render_plan(decisions, total_duration=total_duration)

    canonical_payload = {
        "render_contract_version": plan["render_contract_version"],
        "total_duration_ms": plan["total_duration_ms"],
        "keep_intervals_ms": plan["keep_intervals_ms"],
    }

    serialized = json.dumps(
        canonical_payload,
        sort_keys=True,
        separators=(',', ':'),
        ensure_ascii=True,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
