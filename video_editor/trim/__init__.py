# video_editor/trim/__init__.py
"""
Editorial Trim V1 Module:
Identifies discourse blocks (EditorUnits) potentially removable for EDITORIAL reasons,
without ever removing them automatically. Every editorial trim requires human review.
"""

from video_editor.trim.schema import (
    SemanticRole,
    EditorialRecommendation,
    RemovalDamageCategory,
    EditorUnit,
    RemovabilityDimensions,
    EditorialTrimAssessment,
    EditorialUnitsDoc,
    EditorialTrimDoc
)

__all__ = [
    "SemanticRole",
    "EditorialRecommendation",
    "RemovalDamageCategory",
    "EditorUnit",
    "RemovabilityDimensions",
    "EditorialTrimAssessment",
    "EditorialUnitsDoc",
    "EditorialTrimDoc"
]
