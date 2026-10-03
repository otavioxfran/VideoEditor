# video_editor/trim/dependency_graph.py
"""
Editorial Dependency Graph for Editorial Trim V1.
Constructs directed dependencies between EditorUnits:
- SETUP_FOR / PAYOFF_OF
- CALLBACK_TO
- EXPLAINS / ELABORATES
- CONTRASTS_WITH
- REQUIRES_CONTEXT_FROM
- TRANSITION_TO

Prevents narrative breakage (e.g. cutting a setup that leaves a punchline or climax hanging).
"""

import re
from typing import List, Dict, Any, Optional, Set
from video_editor.trim.schema import (
    EditorUnit,
    DependencyRelation,
    DependencyEdge,
    SemanticRole
)


DEICTIC_STARTERS = [
    "e aí ele", "mas esse cara", "disso tudo", "por causa disso", "nesse sentido",
    "esse mesmo", "essa regra", "isso significa", "ele então", "com isso",
    "e aí que entra", "inclusive a minha", "e agora tem", "por isso"
]

PENSION_PREMISE_TERMS = {
    "servidor", "aposentado", "aposentada", "pensionista", "fundo previdenciário",
    "rpps", "dinheiro público", "vó", "precatório"
}

PUNCHLINE_CLIMAX_TERMS = {
    "aposentada", "pagar a festa", "tua vó", "chupar a pica de um bandido",
    "foi um criminoso", "gangster", "festa do alok"
}


class EditorialDependencyGraph:
    """Discovers and manages semantic and narrative relationships between EditorUnits."""

    def build_graph(
        self,
        units: List[EditorUnit],
        video_brain_data: Optional[Dict[str, Any]] = None
    ) -> List[DependencyEdge]:
        """
        Builds dependency graph across all units and populates their
        dependencies_outgoing and dependencies_incoming lists.
        """
        edges: List[DependencyEdge] = []
        unit_map = {u.unit_id: u for u in units}

        for i, u in enumerate(units):
            u_text_lower = u.text.lower()
            prev_units = units[max(0, i - 4):i]
            next_units = units[i + 1:min(len(units), i + 5)]

            # 1. SETUP_FOR -> PAYOFF_OF detection
            # Check if current unit sets up pension/grandma/consequence payoff in downstream units
            has_pension_premise = any(term in u_text_lower for term in PENSION_PREMISE_TERMS) and u.semantic_role != SemanticRole.JOKE
            if has_pension_premise:
                for target in next_units:
                    target_lower = target.text.lower()
                    if any(term in target_lower for term in PUNCHLINE_CLIMAX_TERMS) or target.semantic_role == SemanticRole.JOKE:
                        edge = DependencyEdge(
                            source_unit_id=u.unit_id,
                            target_unit_id=target.unit_id,
                            relation=DependencyRelation.SETUP_FOR,
                            weight=1.0,
                            description=f"Premissa/contexto indispensável para o clímax/punchline em {target.unit_id}"
                        )
                        edges.append(edge)
                        u.dependencies_outgoing.append(edge)
                        target.dependencies_incoming.append(edge)

                        # Reciprocal PAYOFF_OF
                        payoff_edge = DependencyEdge(
                            source_unit_id=target.unit_id,
                            target_unit_id=u.unit_id,
                            relation=DependencyRelation.PAYOFF_OF,
                            weight=1.0,
                            description=f"Clímax/punchline que depende da premissa estabelecida em {u.unit_id}"
                        )
                        edges.append(payoff_edge)
                        target.dependencies_outgoing.append(payoff_edge)
                        u.dependencies_incoming.append(payoff_edge)

            # 2. REQUIRES_CONTEXT_FROM (syntactic / deictic forward dependence)
            if any(u_text_lower.startswith(d) for d in DEICTIC_STARTERS) and i > 0:
                prev_u = units[i - 1]
                edge = DependencyEdge(
                    source_unit_id=u.unit_id,
                    target_unit_id=prev_u.unit_id,
                    relation=DependencyRelation.REQUIRES_CONTEXT_FROM,
                    weight=0.85,
                    description=f"Início de frase dêitico requer o sujeito ou contexto imediato de {prev_u.unit_id}"
                )
                edges.append(edge)
                u.dependencies_outgoing.append(edge)
                prev_u.dependencies_incoming.append(edge)

            # 3. TRANSITION_TO
            if u.semantic_role == SemanticRole.TRANSITION and i < len(units) - 1:
                next_u = units[i + 1]
                edge = DependencyEdge(
                    source_unit_id=u.unit_id,
                    target_unit_id=next_u.unit_id,
                    relation=DependencyRelation.TRANSITION_TO,
                    weight=0.9,
                    description=f"Elo de transição narrativa encaminhando para {next_u.unit_id}"
                )
                edges.append(edge)
                u.dependencies_outgoing.append(edge)
                next_u.dependencies_incoming.append(edge)

            # 4. CALLBACK_TO
            if u.semantic_role == SemanticRole.CALLBACK or any(w in u_text_lower for w in ["como eu falei lá atrás", "lembra que eu falei", "aquele cara de antes"]):
                for earlier in units[:i]:
                    # Find matching entity or theme
                    u_words = set(w for w in u_text_lower.split() if len(w) >= 5)
                    earlier_words = set(w for w in earlier.text.lower().split() if len(w) >= 5)
                    if len(u_words.intersection(earlier_words)) >= 3:
                        edge = DependencyEdge(
                            source_unit_id=u.unit_id,
                            target_unit_id=earlier.unit_id,
                            relation=DependencyRelation.CALLBACK_TO,
                            weight=0.8,
                            description=f"Referência circular / callback ao bloco {earlier.unit_id}"
                        )
                        edges.append(edge)
                        u.dependencies_outgoing.append(edge)
                        earlier.dependencies_incoming.append(edge)
                        break

            # 5. EXPLAINS / ELABORATES
            if u.semantic_role in [SemanticRole.EXAMPLE, SemanticRole.ANALOGY] and i > 0:
                prev_u = units[i - 1]
                if prev_u.semantic_role in [SemanticRole.ARGUMENT, SemanticRole.THESIS]:
                    edge = DependencyEdge(
                        source_unit_id=u.unit_id,
                        target_unit_id=prev_u.unit_id,
                        relation=DependencyRelation.ELABORATES,
                        weight=0.75,
                        description=f"Ilustra ou exemplifica o argumento de {prev_u.unit_id}"
                    )
                    edges.append(edge)
                    u.dependencies_outgoing.append(edge)
                    prev_u.dependencies_incoming.append(edge)

        return edges
