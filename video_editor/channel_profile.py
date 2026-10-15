"""Learned channel profile and dynamic preferences adapted from editing actions."""

import json
from pathlib import Path
from video_editor.settings import BASE_DIR

DEFAULT_PROFILE = {
    "version": 1,
    "channel": "OTÁVIO",
    "cadence_pause_seconds": 0.55,
    "min_silence_gap": 0.8,
    "max_expressive_pause": 1.8,
    "noise_floor_db": -53.6,
    "speech_margin_lead": 0.22,
    "speech_margin_tail": 0.16,
    "min_word_prob": 0.45,
    "auto_cut_silence": True,
    "auto_cut_retakes": True,
    "feedback_count": 0,
    "restored_intervals": [],
    "manual_cuts": [],
    "protected_phrases": [],
}


import copy


def profile_path() -> Path:
    return BASE_DIR / "channel_profile.json"


def load_profile() -> dict:
    path = profile_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            merged = copy.deepcopy(DEFAULT_PROFILE)
            merged.update(data)
            return merged
        except (json.JSONDecodeError, OSError):
            pass
    return copy.deepcopy(DEFAULT_PROFILE)


def save_profile(profile: dict) -> None:
    path = profile_path()
    path.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")


def record_feedback(action: str, details: dict) -> dict:
    """Learn from human interactions (restore, cut, protect)."""
    prof = load_profile()
    prof["feedback_count"] = prof.get("feedback_count", 0) + 1

    if action == "restore":
        duration = details.get("end", 0) - details.get("start", 0)
        prof.setdefault("restored_intervals", []).append({
            "start": details.get("start"),
            "end": details.get("end"),
            "duration": round(duration, 3),
            "reason": details.get("reason", ""),
        })
        if details.get("text"):
            prof.setdefault("protected_phrases", []).append(details["text"])
        if 0.5 <= duration <= 1.2:
            prof["min_silence_gap"] = min(1.5, round(prof["min_silence_gap"] + 0.05, 2))

    elif action == "cut":
        duration = details.get("end", 0) - details.get("start", 0)
        prof.setdefault("manual_cuts", []).append({
            "start": details.get("start"),
            "end": details.get("end"),
            "duration": round(duration, 3),
        })
        if 0.4 <= duration < prof["min_silence_gap"]:
            prof["min_silence_gap"] = max(0.6, round(prof["min_silence_gap"] - 0.05, 2))

    save_profile(prof)
    return prof


def detect_speech_gaps(transcript: dict, duration: float, profile: dict | None = None) -> list:
    """Find dead gaps between timed words respecting margins and speech boundaries."""
    if profile is None:
        profile = load_profile()

    min_gap = profile.get("min_silence_gap", 0.8)
    margin_lead = profile.get("speech_margin_lead", 0.22)
    margin_tail = profile.get("speech_margin_tail", 0.16)
    max_expressive = profile.get("max_expressive_pause", 1.8)

    words = sorted(
        [w for s in transcript.get("segments", []) for w in s.get("words", []) if "start" in w and "end" in w],
        key=lambda w: (w["start"], w["end"]),
    )
    if not words:
        return []

    cands = []
    # Check initial silence before first word
    if words[0]["start"] >= min_gap:
        c_end = max(0, words[0]["start"] - margin_tail)
        if c_end > 0.08:
            cands.append(dict(
                id=f"gap-start-1",
                start=0.0,
                end=c_end,
                kind="silence",
                auto=True,
                reason="Pausa inicial antes da primeira fala.",
                evidence=dict(speech_margins=[0.0, margin_tail], pause_duration=words[0]["start"]),
            ))

    # Gaps between consecutive words
    for i in range(len(words) - 1):
        w1, w2 = words[i], words[i + 1]
        gap = w2["start"] - w1["end"]
        if gap < min_gap:
            continue

        c_start = round(w1["end"] + margin_lead, 3)
        c_end = round(w2["start"] - margin_tail, 3)
        if c_end <= c_start or (c_end - c_start) < 0.08:
            continue

        # Expressive pause check: if gap is short (<= max_expressive) and previous word ended with punctuation
        prev_text = w1.get("text", "").rstrip()
        is_expressive = gap <= max_expressive and prev_text.endswith(("?", "!", "...", "…"))

        cands.append(dict(
            id=f"gap-{len(cands) + 1}",
            start=c_start,
            end=c_end,
            kind="silence",
            auto=not is_expressive,
            reason="Pausa expressiva preservada." if is_expressive else f"Pausa morta de {gap:.1f}s eliminada mantendo respiro natural.",
            evidence=dict(
                before_word=w1["text"],
                after_word=w2["text"],
                gap_seconds=round(gap, 3),
                speech_margins=[margin_lead, margin_tail],
            ),
        ))

    # Check trailing silence after last word
    if duration - words[-1]["end"] >= min_gap:
        c_start = round(words[-1]["end"] + margin_lead, 3)
        if duration - c_start > 0.08:
            cands.append(dict(
                id=f"gap-end-{len(cands) + 1}",
                start=c_start,
                end=duration,
                kind="silence",
                auto=True,
                reason="Silêncio final após o término da fala.",
                evidence=dict(speech_margins=[margin_lead, 0.0], pause_duration=duration - words[-1]["end"]),
            ))

    return cands
