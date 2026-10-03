# video_editor/trim/damage_evaluator.py
"""
Damage Evaluator for Editorial Trim V1.
Answers the fundamental editorial question:
'O que deixa de funcionar se este bloco desaparecer?'

Integrates EditorialDependencyGraph to detect:
- SETUP_WITHOUT_PAYOFF (e.g. cutting unit_049 weakens unit_051's punchline)
- PAYOFF_WITHOUT_SETUP
- CALLBACK_BREAK
- MAJOR_COHERENCE_BREAK
- ARGUMENT_GAP
- TRANSITION_BREAK
- PERSONALITY_LOSS
- MINOR_CONTEXT_LOSS
- NONE
"""

from typing import Tuple, Optional, List
from video_editor.trim.schema import (
    EditorUnit,
    RemovabilityDimensions,
    SemanticRole,
    RemovalDamageCategory,
    DependencyRelation
)


class DamageEvaluator:
    """Evaluates the editorial damage incurred if a unit is removed."""

    def evaluate_damage(
        self,
        unit: EditorUnit,
        dims: RemovabilityDimensions
    ) -> Tuple[RemovalDamageCategory, str]:
        """
        Determines the category of damage and an explanatory justification,
        using both local dimensions and narrative dependencies.
        Returns: (RemovalDamageCategory, explanation)
        """
        # 0. Pure technical production aside or blooper has NO narrative damage
        if unit.semantic_role in [SemanticRole.PRODUCTION_ASIDE, SemanticRole.BLOOPER]:
            return (
                RemovalDamageCategory.NONE,
                "Problema técnico de gravação / reclamação de autofoco; remoção limpa o vídeo sem perda narrativa."
            )

        # 1. Dependency Graph: SETUP_FOR (prepares a downstream joke, conclusion or argument)
        setup_edges = [e for e in unit.dependencies_outgoing if e.relation == DependencyRelation.SETUP_FOR]
        if setup_edges:
            targets_str = ", ".join(e.target_unit_id for e in setup_edges)
            return (
                RemovalDamageCategory.SETUP_WITHOUT_PAYOFF,
                f"A remoção quebra a premissa de sustentação necessária para o clímax ou punchline em {targets_str}."
            )

        # 2. Dependency Graph: Incoming REQUIRES_CONTEXT_FROM (next unit grammatically relies on this one)
        context_dep_edges = [e for e in unit.dependencies_incoming if e.relation == DependencyRelation.REQUIRES_CONTEXT_FROM]
        if context_dep_edges:
            dep_targets = ", ".join(e.source_unit_id for e in context_dep_edges)
            return (
                RemovalDamageCategory.MAJOR_COHERENCE_BREAK,
                f"O bloco subsequente ({dep_targets}) depende sintática e contextualmente do sujeito introduzido aqui."
            )

        # 3. Dependency Graph: CALLBACK_TO
        if unit.semantic_role == SemanticRole.CALLBACK or any(e.relation == DependencyRelation.CALLBACK_TO for e in unit.dependencies_outgoing):
            return (
                RemovalDamageCategory.CALLBACK_BREAK,
                "Quebra a referência circular ou piada recorrente estabelecida em blocos anteriores."
            )

        # 4. Critical Argument Gap (thesis, arguments, evidence)
        if unit.semantic_role in [SemanticRole.THESIS, SemanticRole.ARGUMENT, SemanticRole.EVIDENCE]:
            if dims.thesis_relevance >= 0.40 or dims.information_gain >= 0.45:
                return (
                    RemovalDamageCategory.ARGUMENT_GAP,
                    "A remoção quebra a sustentação lógica ou a evidência empírica central da tese do vídeo."
                )

        # 5. Major Coherence Break (high cross-unit dependencies)
        if dims.context_dependency >= 0.70 and dims.setup_dependency >= 0.60:
            return (
                RemovalDamageCategory.MAJOR_COHERENCE_BREAK,
                "O bloco está fortemente entrelaçado no discurso; removê-lo gerará quebra sintática e descontinuidade temporal brusca."
            )

        # 6. Setup without Payoff (dimension heuristic fallback)
        if dims.setup_dependency >= 0.65:
            return (
                RemovalDamageCategory.SETUP_WITHOUT_PAYOFF,
                "Trecho serve de preparação / contexto indispensável para punchline ou conclusão que ocorre adiante."
            )

        # 7. Transition Break
        if unit.semantic_role == SemanticRole.TRANSITION or dims.transition_importance >= 0.70:
            return (
                RemovalDamageCategory.TRANSITION_BREAK,
                "Remove o elo de ligação estrutural entre capítulos ou mudanças temáticas do vídeo."
            )

        # 8. Personality Loss (specifically for side content carrying humor or persona)
        if unit.semantic_role in [SemanticRole.JOKE, SemanticRole.TANGENT, SemanticRole.ANECDOTE, SemanticRole.ANALOGY, SemanticRole.OTHER]:
            if dims.personality_value >= 0.45 or dims.humor_payoff >= 0.45:
                return (
                    RemovalDamageCategory.PERSONALITY_LOSS,
                    "O vídeo perde o tom irônico, o absurdo ou a piada que confere identidade autoral à apresentação."
                )

        # 9. Minor Context Loss
        if dims.information_gain >= 0.30 or dims.thesis_relevance >= 0.25:
            return (
                RemovalDamageCategory.MINOR_CONTEXT_LOSS,
                "Perda de detalhes contextuais ou nuances explicativas secundárias."
            )

        # 10. None
        return (
            RemovalDamageCategory.NONE,
            "Trecho puramente redundante ou digressão estéril sem perda de lógica, humor ou coerência narrativa."
        )
