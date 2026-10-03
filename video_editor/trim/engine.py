# video_editor/trim/engine.py
"""
Editorial Trim Engine V1.1.
Analyzes discourse blocks (EditorUnits) to identify candidates for editorial
trimming without ever performing automatic cuts. Integrates VideoBrain,
ClaimLedger, PERSONA.md principles, EditorialDependencyGraph, SubspanAnalyzer,
and Virtual Rough Cut preview hooks.
"""

import json
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime

from video_editor.trim.schema import (
    SemanticRole,
    EditorialRecommendation,
    RemovalDamageCategory,
    EditorUnit,
    RemovabilityDimensions,
    PreviewInfo,
    EditorialTrimAssessment,
    EditorialUnitsDoc,
    EditorialTrimDoc,
    DependencyEdge
)
from video_editor.trim.segment_grouper import SegmentGrouper
from video_editor.trim.role_classifier import RoleClassifier
from video_editor.trim.dimensions_evaluator import DimensionsEvaluator
from video_editor.trim.personality_guardian import PersonalityGuardian
from video_editor.trim.damage_evaluator import DamageEvaluator
from video_editor.trim.dependency_graph import EditorialDependencyGraph
from video_editor.trim.subspan_analyzer import SubspanAnalyzer

logger = logging.getLogger(__name__)


class EditorialTrimEngine:
    """
    Core engine for Editorial Trim V1.
    Evaluates explainable dimensions, respects authorial voice (OTÁVIO),
    guards against argument gaps, and generates explicit editorial trade-offs.
    """

    def __init__(self):
        self.grouper = SegmentGrouper()
        self.role_classifier = RoleClassifier()
        self.dimensions_evaluator = DimensionsEvaluator()
        self.personality_guardian = PersonalityGuardian()
        self.damage_evaluator = DamageEvaluator()
        self.dependency_graph = EditorialDependencyGraph()
        self.subspan_analyzer = SubspanAnalyzer()

    def process(
        self,
        segments: List[Dict[str, Any]],
        video_brain_data: Optional[Dict[str, Any]] = None,
        claims_data: Optional[List[Dict[str, Any]]] = None,
        job_id: str = "unknown_job"
    ) -> Tuple[EditorialUnitsDoc, EditorialTrimDoc]:
        """
        Executes full Editorial Trim pipeline on video segments and contextual brain artifacts.
        """
        # Build quick segment lookup map
        raw_segments_map = {s.get("id", i + 1): s for i, s in enumerate(segments)}

        # 1. Discursive Grouping into EditorUnits
        units_doc = self.grouper.group_segments(
            segments=segments,
            video_brain_data=video_brain_data,
            job_id=job_id
        )
        units = units_doc.units

        vb_tangents = (video_brain_data or {}).get("tangents", [])

        # 2. Semantic Role Classification & Annotations
        for unit in units:
            role, conf = self.role_classifier.classify_unit(unit, video_brain_data, claims_data)
            unit.semantic_role = role
            unit.role_confidence = conf

        # 3. Construct Editorial Dependency Graph
        dep_edges = self.dependency_graph.build_graph(units, video_brain_data)

        # 4. Extract Core vs Optional Sub-Spans for Shorten Operations
        for unit in units:
            core_spans, opt_spans = self.subspan_analyzer.analyze_unit_spans(
                unit=unit,
                raw_segments_map=raw_segments_map,
                video_brain_data=video_brain_data,
                claims_data=claims_data
            )
            unit.core_spans = core_spans
            unit.optional_spans = opt_spans
            unit.core_span = core_spans[0] if core_spans else None

        # 5. Multidimensional Evaluation & Recommendation
        assessments: List[EditorialTrimAssessment] = []
        summary_counts: Dict[str, int] = {
            EditorialRecommendation.KEEP_STRONG.value: 0,
            EditorialRecommendation.KEEP_PERSONALITY.value: 0,
            EditorialRecommendation.TANGENT_CANDIDATE.value: 0,
            EditorialRecommendation.REDUNDANCY_CANDIDATE.value: 0,
            EditorialRecommendation.COMPRESSION_CANDIDATE.value: 0,
            EditorialRecommendation.REMOVAL_RISK_HIGH.value: 0
        }

        for unit in units:
            dims = self.dimensions_evaluator.evaluate_unit(
                unit=unit,
                all_units=units,
                video_brain_data=video_brain_data,
                claims_data=claims_data
            )

            # Personality Protection evaluation
            is_protected_persona, persona_reason = self.personality_guardian.should_protect_personality(
                unit=unit,
                dims=dims,
                vb_tangents=vb_tangents
            )

            # Damage Evaluation (incorporates dependency graph)
            damage_cat, damage_reason = self.damage_evaluator.evaluate_damage(unit, dims)

            # Removability Score Calculation
            score = self._compute_removability_score(dims, is_protected_persona, damage_cat)

            # Recommendation Assignment (Precedence rule: high damage suppresses direct removal)
            rec = self._determine_recommendation(unit, dims, score, is_protected_persona, damage_cat)
            summary_counts[rec.value] = summary_counts.get(rec.value, 0) + 1

            # Explicit Editorial Conflict Generation
            why_rem, why_kp, conflict = self._formulate_editorial_conflict(
                unit=unit,
                dims=dims,
                rec=rec,
                damage_cat=damage_cat,
                is_protected_persona=is_protected_persona,
                persona_reason=persona_reason,
                damage_reason=damage_reason
            )

            # Preview Info for Virtual Rough Cut A/B testing
            pre_start = max(0.0, unit.start_time - 8.0)
            shorten_skips = [{"start": s.start_time, "end": s.end_time} for s in unit.optional_spans]

            preview_info = PreviewInfo(
                pre_context_start=round(pre_start, 2),
                pre_context_end=round(unit.start_time, 2),
                post_context_start=round(unit.end_time, 2),
                post_context_end=round(unit.end_time + 8.0, 2),
                skip_start=round(unit.start_time, 2),
                skip_end=round(unit.end_time, 2),
                unit_start=round(unit.start_time, 2),
                unit_end=round(unit.end_time, 2),
                shorten_skip_intervals=shorten_skips
            )

            summary_text = (unit.text[:95] + "...") if len(unit.text) > 95 else unit.text

            assessment = EditorialTrimAssessment(
                unit_id=unit.unit_id,
                start_time=unit.start_time,
                end_time=unit.end_time,
                duration=unit.duration,
                text=unit.text,
                summary=summary_text,
                chapter_id=unit.chapter_id,
                chapter_title=unit.chapter_title,
                semantic_role=unit.semantic_role,
                semantic_annotations=unit.semantic_annotations,
                dimensions=dims,
                dependencies_outgoing=unit.dependencies_outgoing,
                dependencies_incoming=unit.dependencies_incoming,
                removability_score=round(score, 3),
                recommendation=rec,
                removal_damage=damage_cat,
                why_remove=why_rem,
                why_keep=why_kp,
                editorial_conflict=conflict,
                core_span=unit.core_span,
                core_spans=unit.core_spans,
                optional_spans=unit.optional_spans,
                all_spans=unit.all_spans,
                preview_info=preview_info
            )
            assessments.append(assessment)

        trim_doc = EditorialTrimDoc(
            version="1.1.0",
            job_id=job_id,
            generated_at=datetime.now().isoformat(),
            total_units=len(assessments),
            summary_counts=summary_counts,
            assessments=assessments,
            dependency_graph=dep_edges
        )

        return units_doc, trim_doc

    def _compute_removability_score(
        self,
        dims: RemovabilityDimensions,
        is_protected_persona: bool,
        damage_cat: RemovalDamageCategory
    ) -> float:
        """
        Explainable removability scoring:
        Positive forces: pacing_cost, redundancy, removal_coherence.
        Negative forces: thesis_relevance, information_gain, personality_value, humor_payoff, setup_dependency.
        """
        removal_pull = (
            dims.pacing_cost * 0.40 +
            dims.redundancy * 0.35 +
            dims.removal_coherence * 0.25
        )

        retention_anchor = (
            dims.thesis_relevance * 0.30 +
            dims.information_gain * 0.20 +
            dims.personality_value * 0.20 +
            dims.humor_payoff * 0.15 +
            dims.setup_dependency * 0.15
        )

        raw_score = removal_pull - (retention_anchor * 0.55)

        if is_protected_persona:
            raw_score -= 0.35

        # High narrative damages strictly inhibit removability
        if damage_cat in [RemovalDamageCategory.ARGUMENT_GAP, RemovalDamageCategory.MAJOR_COHERENCE_BREAK]:
            raw_score -= 0.45
        elif damage_cat in [RemovalDamageCategory.SETUP_WITHOUT_PAYOFF, RemovalDamageCategory.PAYOFF_WITHOUT_SETUP]:
            raw_score -= 0.35

        return min(1.0, max(0.0, raw_score))

    def _determine_recommendation(
        self,
        unit: EditorUnit,
        dims: RemovabilityDimensions,
        score: float,
        is_protected_persona: bool,
        damage_cat: RemovalDamageCategory
    ) -> EditorialRecommendation:
        """
        Assigns editorial triage recommendation.
        Rule 5: Removal damage has absolute precedence over removability score.
        """
        # 1. Personality Protection for authorial digressions/jokes
        if is_protected_persona or damage_cat == RemovalDamageCategory.PERSONALITY_LOSS:
            return EditorialRecommendation.KEEP_PERSONALITY

        # 2. Structural risks / Critical damages: NEVER recommend REMOVE directly
        critical_damages = [
            RemovalDamageCategory.ARGUMENT_GAP,
            RemovalDamageCategory.SETUP_WITHOUT_PAYOFF,
            RemovalDamageCategory.PAYOFF_WITHOUT_SETUP,
            RemovalDamageCategory.CALLBACK_BREAK,
            RemovalDamageCategory.MAJOR_COHERENCE_BREAK
        ]

        if damage_cat in critical_damages:
            # If unit has a removable sub-span (e.g. camera aside), suggest SHORTEN
            has_aside_span = any(s.span_type == "OPTIONAL" and "PRODUCTION_ASIDE" in (s.reason or "") for s in unit.optional_spans)
            if has_aside_span:
                return EditorialRecommendation.COMPRESSION_CANDIDATE
            if score >= 0.40:
                return EditorialRecommendation.REMOVAL_RISK_HIGH
            return EditorialRecommendation.KEEP_STRONG

        # 3. Production Asides & Technical Bloopers
        if unit.semantic_role in [SemanticRole.PRODUCTION_ASIDE, SemanticRole.BLOOPER]:
            # If there is substantive core content, recommend compression; else redundancy/tangent candidate
            if unit.core_spans and len(unit.optional_spans) >= 1 and unit.duration >= 20.0:
                return EditorialRecommendation.COMPRESSION_CANDIDATE
            return EditorialRecommendation.TANGENT_CANDIDATE

        # 4. Units containing removable optional spans (Shorten candidate)
        if unit.optional_spans and len(unit.optional_spans) >= 1:
            if "PRODUCTION_ASIDE" in unit.semantic_annotations or dims.redundancy >= 0.30 or unit.duration >= 30.0:
                return EditorialRecommendation.COMPRESSION_CANDIDATE

        # 5. Editorial Redundancy
        if dims.redundancy >= 0.45 and dims.information_gain <= 0.35:
            return EditorialRecommendation.REDUNDANCY_CANDIDATE

        # 6. Tangent with low personality
        if unit.semantic_role == SemanticRole.TANGENT:
            if not is_protected_persona:
                return EditorialRecommendation.TANGENT_CANDIDATE
            return EditorialRecommendation.KEEP_PERSONALITY

        # 7. Fallback based on score
        if score >= 0.55:
            if dims.redundancy >= 0.35:
                return EditorialRecommendation.REDUNDANCY_CANDIDATE
            return EditorialRecommendation.TANGENT_CANDIDATE
        elif score >= 0.42 and unit.duration >= 30.0:
            return EditorialRecommendation.COMPRESSION_CANDIDATE

        return EditorialRecommendation.KEEP_STRONG

    def _formulate_editorial_conflict(
        self,
        unit: EditorUnit,
        dims: RemovabilityDimensions,
        rec: EditorialRecommendation,
        damage_cat: RemovalDamageCategory,
        is_protected_persona: bool,
        persona_reason: str,
        damage_reason: str
    ) -> Tuple[str, str, str]:
        """
        Formulates clear, explicit editorial arguments for WHY_REMOVE, WHY_KEEP,
        and the resulting EDITORIAL_CONFLICT trade-off.
        """
        # WHY_REMOVE
        if "PRODUCTION_ASIDE" in unit.semantic_annotations or unit.semantic_role == SemanticRole.PRODUCTION_ASIDE:
            why_rem = f"Interrupção técnica / reclamação de autofoco da câmera ({unit.duration:.1f}s) que quebra a linha de raciocínio."
        elif rec == EditorialRecommendation.REDUNDANCY_CANDIDATE or dims.redundancy >= 0.45:
            why_rem = f"Repete conceitos ou explicações já abordados anteriormente (redundância: {dims.redundancy:.2f}) sem novos dados."
        elif rec == EditorialRecommendation.TANGENT_CANDIDATE:
            why_rem = f"Digressão lateral com baixa relação com a tese central (relevância: {dims.thesis_relevance:.2f}) e custo de ritmo ({unit.duration:.1f}s)."
        elif rec == EditorialRecommendation.COMPRESSION_CANDIDATE:
            why_rem = f"Extensão considerável ({unit.duration:.1f}s) com sub-trecho secundário/blooper dispensável que atrasa o avanço narrativo."
        elif dims.pacing_cost >= 0.45:
            why_rem = f"Custo de ritmo elevado ({unit.duration:.1f}s) frente à densidade informativa introduzida."
        else:
            why_rem = "Trecho poderia ser omitido para acelerar o ritmo geral do vídeo se houver meta estrita de tempo."

        # WHY_KEEP
        if is_protected_persona:
            why_kp = f"Preserva a voz autoral do canal: {persona_reason}"
        elif damage_cat == RemovalDamageCategory.SETUP_WITHOUT_PAYOFF:
            why_kp = f"Premissa narrativa indispensável: {damage_reason}"
        elif damage_cat == RemovalDamageCategory.ARGUMENT_GAP:
            why_kp = f"Contém sustentação lógica essencial: {damage_reason}"
        elif rec == EditorialRecommendation.KEEP_STRONG:
            why_kp = f"Essencial para o argumento: sustenta diretamente a tese do vídeo (relevância: {dims.thesis_relevance:.2f}) com dados informativos."
        elif dims.humor_payoff >= 0.50:
            why_kp = "Contém punchline cômica ou quebra irônica marcante que valoriza o vídeo."
        elif dims.information_gain >= 0.55:
            why_kp = f"Introduz volume substancial de novas informações ({dims.information_gain:.2f}) para o espectador."
        else:
            why_kp = "Mantém a naturalidade da fala e a transição orgânica entre raciocínios."

        # EDITORIAL_CONFLICT
        if rec == EditorialRecommendation.COMPRESSION_CANDIDATE:
            core_dur = sum(s.duration for s in unit.core_spans) if unit.core_spans else unit.duration * 0.65
            opt_dur = unit.duration - core_dur
            conflict = f"O bloco possui núcleo expositivo válido ({core_dur:.1f}s), mas cauda/blooper redutível ({opt_dur:.1f}s); sugere-se SHORTEN (pular optional_spans) em vez de corte total."
        elif damage_cat == RemovalDamageCategory.SETUP_WITHOUT_PAYOFF:
            conflict = f"Trecho atua como premissa de sustentação; sua remoção custa pouco tempo ({unit.duration:.1f}s), mas enfraquece o clímax ou punchline posterior."
        elif rec == EditorialRecommendation.KEEP_PERSONALITY:
            conflict = f"Digressão que custa {unit.duration:.1f}s de ritmo, mas entrega o humor seco e a identidade autoral que definem o canal."
        elif rec == EditorialRecommendation.TANGENT_CANDIDATE:
            conflict = f"Desvia da tese principal por {unit.duration:.1f}s com baixo ganho de humor; remoção tornaria o capítulo mais enxuto e direto."
        elif rec == EditorialRecommendation.REDUNDANCY_CANDIDATE:
            conflict = f"Reitera explicações anteriores gerando lentidão narrativa; a eliminação limpa a redundância sem prejudicar a clareza."
        elif rec == EditorialRecommendation.REMOVAL_RISK_HIGH:
            conflict = f"Apesar da extensão ({unit.duration:.1f}s), a remoção gera {damage_cat.value}: {damage_reason}"
        else:
            conflict = f"Bloco de sustentação central da tese ({unit.duration:.1f}s); corte comprometeria a solidez investigativa do vídeo."

        return why_rem, why_kp, conflict

    def analyze_job(self, job_dir: Path) -> Tuple[EditorialUnitsDoc, EditorialTrimDoc]:
        """
        Executes Editorial Trim analysis on a specific Job directory and persists
        analysis/editor_units.json and analysis/editorial_trim.json.
        """
        job_dir = Path(job_dir)
        analysis_dir = job_dir / "analysis"
        analysis_dir.mkdir(parents=True, exist_ok=True)

        # 1. Load segments from decisions.json or transcript/transcript.json
        segments = []
        decisions_path = analysis_dir / "decisions.json"
        if decisions_path.exists():
            with open(decisions_path, "r", encoding="utf-8") as f:
                dec_data = json.load(f)
                segments = dec_data.get("segments", [])

        if not segments:
            tr_path = job_dir / "transcript" / "transcript.json"
            if tr_path.exists():
                with open(tr_path, "r", encoding="utf-8") as f:
                    raw_tr = json.load(f)
                    if isinstance(raw_tr, list):
                        segments = raw_tr
                    elif isinstance(raw_tr, dict):
                        segments = raw_tr.get("segments", [])

        # 2. Load VideoBrain context
        video_brain_data = None
        vc_path = analysis_dir / "video_context.json"
        if vc_path.exists():
            with open(vc_path, "r", encoding="utf-8") as f:
                video_brain_data = json.load(f)

        # 3. Load Claims data
        claims_data = None
        claims_path = analysis_dir / "claims.json"
        if claims_path.exists():
            with open(claims_path, "r", encoding="utf-8") as f:
                cl_doc = json.load(f)
                claims_data = cl_doc.get("claims", []) if isinstance(cl_doc, dict) else cl_doc

        job_id = job_dir.name

        # Process pipeline
        units_doc, trim_doc = self.process(
            segments=segments,
            video_brain_data=video_brain_data,
            claims_data=claims_data,
            job_id=job_id
        )

        # Persist artifacts
        editor_units_path = analysis_dir / "editor_units.json"
        with open(editor_units_path, "w", encoding="utf-8") as f:
            f.write(units_doc.model_dump_json(indent=2))

        editorial_trim_path = analysis_dir / "editorial_trim.json"
        with open(editorial_trim_path, "w", encoding="utf-8") as f:
            f.write(trim_doc.model_dump_json(indent=2))

        logger.info(f"Persisted {editor_units_path} and {editorial_trim_path} for job {job_id}")
        return units_doc, trim_doc
