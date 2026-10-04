"""
Challenger Title Engine Package (Phase 1E.2).
"""
from video_editor.title.challenger.engine import TitleEngineChallengerR2
from video_editor.title.challenger.generator import TitleGeneratorChallengerR2
from video_editor.title.challenger.clusterer import ChallengerClusterer
from video_editor.title.challenger.features import (
    compute_calibrated_challenger_score,
    identify_template_family,
    SemanticFeatures,
    EditorialPenalties,
    CandidateTrace
)

__all__ = [
    "TitleEngineChallengerR2",
    "TitleGeneratorChallengerR2",
    "ChallengerClusterer",
    "compute_calibrated_challenger_score",
    "identify_template_family",
    "SemanticFeatures",
    "EditorialPenalties",
    "CandidateTrace",
]
