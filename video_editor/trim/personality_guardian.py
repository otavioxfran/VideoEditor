# video_editor/trim/personality_guardian.py
"""
Personality Guardian for Editorial Trim V1.
Protects digressions, anecdotes, analogies, and jokes in OTÁVIO's persona
from being flagged as unneeded tangents. Ensures that entertaining or
memorable off-thesis moments are marked as KEEP_PERSONALITY.
"""

from typing import Tuple
from video_editor.trim.schema import (
    EditorUnit,
    RemovabilityDimensions,
    SemanticRole
)


class PersonalityGuardian:
    """Guards high-personality and humorous digressions from editorial removal."""

    def should_protect_personality(
        self,
        unit: EditorUnit,
        dims: RemovabilityDimensions,
        vb_tangents: list
    ) -> Tuple[bool, str]:
        """
        Evaluates whether a digression/tangent/joke qualifies for KEEP_PERSONALITY.
        Returns: (is_protected, explanation)
        """
        # Only tangents, anecdotes, analogies, jokes or side-comments need personality protection
        # (core arguments are protected as KEEP_STRONG)
        is_side_content = unit.semantic_role in [
            SemanticRole.TANGENT,
            SemanticRole.ANECDOTE,
            SemanticRole.ANALOGY,
            SemanticRole.JOKE,
            SemanticRole.OTHER
        ]

        # 1. VideoBrain Tangents explicitly tagged as non-removable or rich in authorial voice
        for tg in vb_tangents:
            ev = tg.get("evidence", {}) if isinstance(tg, dict) else getattr(tg, "evidence", None)
            if ev:
                ev_start = ev.get("start_time", 0.0) if isinstance(ev, dict) else getattr(ev, "start_time", 0.0)
                ev_end = ev.get("end_time", 0.0) if isinstance(ev, dict) else getattr(ev, "end_time", 0.0)
                overlap = max(0.0, min(unit.end_time, ev_end) - max(unit.start_time, ev_start))
                if overlap >= 3.0:
                    removable = tg.get("removable_without_thesis_loss", True) if isinstance(tg, dict) else getattr(tg, "removable_without_thesis_loss", True)
                    if not removable or dims.personality_value >= 0.40 or dims.humor_payoff >= 0.35:
                        return True, "Tangente/digressão com voz autoral autêntica, humor e caracterização essencial do canal."

        if not is_side_content:
            return False, ""

        # 2. Strong humor payoff or punchline
        if dims.humor_payoff >= 0.50 or unit.semantic_role == SemanticRole.JOKE:
            return True, "Momento com punchline cômica ou quebra irônica essencial à experiência da persona."

        # 3. Side story / anecdote / analogy with good personality or storytelling
        if unit.semantic_role in [SemanticRole.ANECDOTE, SemanticRole.ANALOGY, SemanticRole.TANGENT]:
            if dims.personality_value >= 0.45 or (dims.personality_value >= 0.35 and dims.story_value >= 0.40):
                return True, "História paralela ou analogia que humaniza o ensaio e torna a argumentação memorável."

        # 4. Pure high personality conversational mark
        if dims.personality_value >= 0.60:
            return True, "Expressão autêntica da persona investigativa e irônica do canal."

        return False, ""
