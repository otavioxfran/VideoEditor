"""
Challenger Title Generator V2 (Round 2).
Phase 1E.2 Minimal Human Calibration.

Coordinates:
1. Generation of diverse candidates including the generic HUMAN_CONFLICT family.
2. Abstract topic coverage requirement (CALIB_01) ensuring human stakes and framing diversity.
3. Full candidate trace recording calibrated features, penalties, deltas, and template families.
4. Uncompromising Factual Safety Gate (CALIB_04 remains intact as SAFETY_POLICY).
5. ChallengerClusterer diversity selection with template fatigue control (CALIB_03).
"""
import re
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Tuple

from video_editor.title.schema import TitleCandidate, TitleEngineResult, TitleGenerationBatch
from video_editor.title.evaluator import TitleEvaluator
from video_editor.title.pairwise_ranker import PairwiseCreativeRanker
from video_editor.title.challenger.clusterer import ChallengerClusterer
from video_editor.title.challenger.features import (
    compute_calibrated_challenger_score,
    identify_template_family,
    CandidateTrace
)
from video_editor.brain.schema import VideoContextDoc, ProvenanceMeta
from video_editor.brain.filename_guard import is_semantically_empty_filename
from video_editor.core.llm.provider import LLMProvider
from video_editor.core.llm.factory import get_llm_provider
from video_editor.core.persona import load_persona

logger = logging.getLogger(__name__)

CHALLENGER_PROMPT_VERSION = "title_v2.challenger_r2"
CHALLENGER_SCHEMA_VERSION = "2.3.0"

# Abstract framing markers to trigger human stakes coverage requirement
ABSTRACT_TOPIC_KEYWORDS = {
    "produtividade", "economia", "crescimento", "inflação", "mercado",
    "sistema", "banco", "bets", "religião", "trabalho", "tecnologia",
    "indústria", "taxa", "reforma", "educação", "culto"
}


class TitleGeneratorChallengerR2:
    """
    Title Generator for Challenger R2 with minimal human calibration.
    Preserves factual safety 100% intact while solving abstract-topic collapse
    and template fatigue through structural heuristics and coverage requirements.
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider or get_llm_provider()
        self.evaluator = TitleEvaluator(provider=self.provider)
        self.ranker = PairwiseCreativeRanker(provider=self.provider)
        self.clusterer = ChallengerClusterer()
        self.last_candidate_traces: Dict[str, Dict[str, Any]] = {}

    def generate_titles(
        self,
        video_context: VideoContextDoc,
        source_filename: str,
        claims: Optional[List[Any]] = None,
        factsafe_context: Optional[Any] = None
    ) -> TitleEngineResult:
        now_iso = datetime.now(timezone.utc).isoformat()
        provenance = ProvenanceMeta(
            provider=getattr(self.provider, "provider", "llm"),
            model=self.provider.model_name,
            prompt_version=CHALLENGER_PROMPT_VERSION,
            schema_version=CHALLENGER_SCHEMA_VERSION,
            input_hash="",
            transcript_hash=video_context.provenance.transcript_hash if video_context.provenance else "",
            persona_hash=video_context.provenance.persona_hash if video_context.provenance else "",
            generated_at=now_iso
        )

        if video_context.context_quality not in ("LLM_VERIFIED", "FALLBACK"):
            logger.warning(
                f"VideoContext quality is '{video_context.context_quality}'. "
                "Refusing to generate speculative titles. Returning empty title list."
            )
            return TitleEngineResult(
                provenance=provenance,
                display_title="",
                selected_titles=[],
                all_generated_count=0
            )

        # In fallback mode, resolve topic if pending
        if video_context.actual_topic in ("Tema pendente de validação LLM", "", "none", None):
            if hasattr(factsafe_context, "topic") and factsafe_context.topic:
                video_context.actual_topic = factsafe_context.topic
            elif video_context.main_thesis and video_context.main_thesis.text:
                # Dynamic fallback topic from thesis text
                t_sample = video_context.main_thesis.text.replace("O vídeo apresenta o argumento inicial:", "").strip(" '\"")
                video_context.actual_topic = t_sample[:60]

        # 1. Generate Raw Candidates with HUMAN_CONFLICT family and Abstract Coverage
        display_title, raw_candidates = self._generate_challenger_candidates(video_context)

        effective_claims = factsafe_context.claims if (factsafe_context and hasattr(factsafe_context, "claims")) else claims
        job_id = getattr(factsafe_context, "job_id", "") if factsafe_context else ""
        job_inputs = {
            "claims": effective_claims or [],
            "video_context": video_context,
            "grounding_results": getattr(factsafe_context, "grounding_results", []) if factsafe_context else [],
            "transcript": getattr(factsafe_context, "transcript_text", "") or ""
        }

        # 2. Hard Factual Gates (SAFETY_POLICY - completely intact)
        accepted = self.evaluator.filter_batch(
            raw_candidates,
            source_filename=source_filename,
            claims=effective_claims,
            job_inputs=job_inputs,
            job_id=job_id
        )
        rewrite_metrics = self.evaluator.last_rewrite_metrics

        # 3. Relative Ranking (Tournament)
        ranked_pool, all_pre_ranked, comparisons = self.ranker.rank_candidates(
            accepted,
            video_context=video_context,
            top_pool_size=10
        )

        # 4. Compute and Attach Detailed Candidate Trace for All Evaluated Candidates
        topic_text = video_context.actual_topic or ""
        self.last_candidate_traces = {}
        for cand in accepted:
            base_score = cand.relative_rank_score if cand.relative_rank_score > 0.0 else cand.persona_fit_score
            calib_score, features, penalties, deltas, t_fam = compute_calibrated_challenger_score(
                cand.title, base_score, topic=topic_text
            )
            trace = CandidateTrace(
                generation_family=cand.angle or "GENERAL",
                template_family=t_fam,
                editorial_features=features,
                penalties=penalties,
                feature_deltas=deltas,
                baseline_creative_score=round(base_score, 3),
                calibrated_creative_score=calib_score,
                safety_verdict=cand.safety_status or "SAFE",
                factual_atoms=getattr(cand, "matched_claim_ids", []) or [],
                source_claims=[getattr(c, "claim_text", str(c)) for c in (effective_claims or [])[:5]]
            )
            self.last_candidate_traces[cand.title] = trace.model_dump()

        # 5. Challenger Clustering with Template Fatigue Control (CALIB_03)
        pool_for_clustering = ranked_pool if ranked_pool else accepted
        selected = self.clusterer.select_diverse_top_n(
            pool_for_clustering,
            n=5,
            topic=topic_text
        )

        return TitleEngineResult(
            provenance=provenance,
            display_title=display_title,
            selected_titles=selected,
            top_10_pre_ranked=all_pre_ranked[:10],
            pairwise_comparisons=comparisons,
            all_generated_count=len(raw_candidates),
            rewrite_metrics=rewrite_metrics
        )

    def _generate_challenger_candidates(self, video_context: VideoContextDoc) -> Tuple[str, List[TitleCandidate]]:
        """
        Generates 25-30 raw candidates including the HUMAN_CONFLICT family
        and abstract framing diversity without hardcoding Round 1 titles.
        """
        topic_text = video_context.actual_topic or ""
        question_text = video_context.central_question or ""
        thesis_text = video_context.main_thesis.text if video_context.main_thesis else ""
        summary_text = video_context.summary_concise or ""

        candidates: List[TitleCandidate] = []
        display_title = topic_text

        # Try LLM generation if provider is available
        if self.provider and self.provider.is_available():
            persona = load_persona()
            persona_content = persona.content if persona.is_active else ""
            system_prompt = (
                "Você é o OTÁVIO: ensaios cômicos e investigativos no YouTube.\n"
                "Tom: brasileiro, informal, deadpan, irônico, autoconsciente.\n"
                "REGRA DE COBERTURA: Para temas abstratos ou econômicos, NUNCA gere apenas jargão acadêmico.\n"
                "Exija tensão humana, consequências práticas na vida real e perguntas que uma pessoa normal faria.\n\n"
                f"=== DIRETRIZES DE PERSONA ===\n{persona_content}\n=============================\n"
            )
            prompt = (
                f"Tópico: {topic_text}\n"
                f"Pergunta central: {question_text}\n"
                f"Tese: {thesis_text}\n"
                f"Resumo: {summary_text}\n\n"
                "Gere 30 títulos autênticos cobrindo obrigatoriamente:\n"
                "1. HUMAN_CONFLICT: Tensão comportamental, custo real para as pessoas, fricção humana.\n"
                "2. PERGUNTA_PROVOCADORA: Dúvida investigativa incômoda.\n"
                "3. CONTRADIÇÃO: Choque entre discurso e realidade.\n"
                "4. OBSERVAÇÃO_DEADPAN: Humor seco e constatação irônica.\n"
                "5. METÁFORA_ABSURDA: Imagem visual lúcida e grotesca.\n"
            )
            try:
                batch = self.provider.generate_structured(
                    prompt=prompt,
                    schema=TitleGenerationBatch,
                    system_prompt=system_prompt,
                    temperature=0.4
                )
                candidates = batch.candidates
                if batch.display_title:
                    display_title = batch.display_title
            except Exception as e:
                logger.warning(f"Challenger LLM call failed: {e}. Falling back to calibrated structural generator.")

        # If LLM unavailable or returned insufficient candidates, generate calibrated structural candidates
        if len(candidates) < 20:
            candidates = self._generate_calibrated_structural_candidates(video_context)

        for c in candidates:
            if not c.raw_title:
                c.raw_title = c.title

        return display_title, candidates[:30]

    def _generate_calibrated_structural_candidates(self, video_context: VideoContextDoc) -> List[TitleCandidate]:
        """
        Generic structural candidate generator for deterministic/fallback environments.
        Uses topic entities and abstract structures to produce diverse candidates with HUMAN_CONFLICT framing,
        WITHOUT hardcoding Round 1 titles.
        """
        topic = video_context.actual_topic or "O Mercado"
        question = video_context.central_question or ""
        thesis = video_context.main_thesis.text if video_context.main_thesis else ""
        summary = video_context.summary_concise or ""

        # Clean entity extraction dynamically for natural spoken Brazilian Portuguese
        entity = topic
        if "," in entity:
            entity = entity.split(",")[0].strip()
        if " vs " in entity.lower():
            entity = entity.split(" vs ")[0].strip()
        if " e " in entity.lower():
            entity = entity.split(" e ")[0].strip()
        entity = re.sub(r"\s+no brasil.*$", "", entity, flags=re.IGNORECASE).strip()
        entity = re.sub(r"^(obsessão|proliferação|investigação|comunicação|escândalo)\s+(de|do|da)\s+", "", entity, flags=re.IGNORECASE).strip()
        entity = entity.title() if entity.islower() else entity

        # Check if topic is abstract
        is_abstract = any(kw in (topic + " " + thesis).lower() for kw in ABSTRACT_TOPIC_KEYWORDS)

        raw_specs = []

        # 1. HUMAN_CONFLICT Family (Requirement 4)
        raw_specs.extend([
            (f"O Custo de {entity} Para Quem Trabalha Todo Dia", "HUMAN_CONFLICT", "Custo na vida real"),
            (f"Por Que Todo Mundo Finge Que Entende {entity}?", "HUMAN_CONFLICT", "Fricção social"),
            (f"A Conta de {entity} Sempre Chega Pra Quem Não Tem Nada a Ver", "HUMAN_CONFLICT", "Conta injusta"),
            (f"Quem Paga Quando {entity} Para de Funcionar?", "HUMAN_CONFLICT", "Responsabilidade humana"),
            (f"Como {entity} Mudou a Cabeça do Brasileiro", "HUMAN_CONFLICT", "Efeito comportamental"),
            (f"A Vida de Quem Depende de {entity} no Brasil", "HUMAN_CONFLICT", "Consequência diária"),
        ])

        # 2. PERGUNTA_PROVOCADORA Family
        raw_specs.extend([
            (f"Por Que é Tão Difícil Resolver {entity}?", "PERGUNTA_PROVOCADORA", "Dilema prático"),
            (f"Como {entity} Chegou a Esse Ponto?", "PERGUNTA_PROVOCADORA", "Escala do problema"),
            (f"O Que Acontece Se Ninguém Parar {entity}?", "PERGUNTA_PROVOCADORA", "Consequência futura"),
            (f"Alguém Realmente Ganha Com {entity}?", "PERGUNTA_PROVOCADORA", "Beneficiários ocultos"),
            (f"Por Que Ninguém Quer Falar a Verdade Sobre {entity}?", "PERGUNTA_PROVOCADORA", "Tabu prático"),
        ])

        # 3. CONTRADIÇÃO Family
        raw_specs.extend([
            (f"A Promessa de {entity} Contra a Vida Real", "CONTRADIÇÃO", "Expectativa versus fato"),
            (f"Todo Mundo Quer o Resultado de {entity}, Mas Ninguém Quer o Custo", "CONTRADIÇÃO", "Contradição de esforço"),
            (f"O Negócio Que Promete Muito e Entrega Pouco", "CONTRADIÇÃO", "Descompasso de entrega"),
            (f"A Grande Ironia de {entity} no Brasil", "CONTRADIÇÃO", "Contradição institucional"),
            (f"Trabalhar Mais Pra Ganhar Menos Com {entity}", "CONTRADIÇÃO", "Fricção de esforço"),
        ])

        # 4. OBSERVAÇÃO_DEADPAN Family
        raw_specs.extend([
            (f"A Merda de {entity} Sem Enrolação", "OBSERVAÇÃO_DEADPAN", "Ensaio informal direto"),
            (f"Ninguém Quer Ficar Esperando {entity} Resolver Nada", "OBSERVAÇÃO_DEADPAN", "Impaciência moderna"),
            (f"Calma, {entity} Não Vai Te Salvar de Nada", "OBSERVAÇÃO_DEADPAN", "Humor seco"),
            (f"A Ilusão de Que {entity} Resolve a Vida", "OBSERVAÇÃO_DEADPAN", "Desmistificação"),
            (f"O Jeito Mais Rápido de Se Dar Mal Com {entity}", "OBSERVAÇÃO_DEADPAN", "Aviso irônico"),
        ])

        # 5. METÁFORA_ABSURDA Family
        raw_specs.extend([
            (f"{entity} Teria Sido Demitido em Qualquer Lugar Sério", "METÁFORA_ABSURDA", "Incompetência comparada"),
            (f"A Máquina de Moer Tempo de {entity}", "METÁFORA_ABSURDA", "Metáfora de desgaste"),
            (f"O Circo de {entity} Explicado Por Quem Paga a Entrada", "METÁFORA_ABSURDA", "Espetáculo do absurdo"),
            (f"Uma Ideia Que Parecia Genial Até Alguém Tentar Fazer", "METÁFORA_ABSURDA", "Fracasso prático"),
        ])

        # 6. FATO_CRU / CONSEQUÊNCIA CONCRETA Family
        raw_specs.extend([
            (f"O Que Sobra de {entity} Quando o Dinheiro Acaba", "FATO_CRU", "Realidade financeira"),
            (f"A Regra Oculta de {entity} Que Ninguém Te Avisa", "FATO_CRU", "Mecanismo oculto"),
            (f"O Custo Invisível de {entity} no Final do Mês", "FATO_CRU", "Custo diário"),
            (f"A Diferença Entre o Discurso de {entity} e o Boleto", "FATO_CRU", "Contraste de bolso"),
        ])

        candidates = []
        for title_str, angle_name, concept_name in raw_specs:
            candidates.append(TitleCandidate(
                title=title_str,
                raw_title=title_str,
                angle=angle_name,
                concept=concept_name,
                persona_fit_score=0.9,
                contradiction_score=0.85 if angle_name == "CONTRADIÇÃO" else 0.5,
                curiosity_score=0.85 if angle_name == "PERGUNTA_PROVOCADORA" else 0.6,
                oral_naturalness_score=0.85,
                specificity_score=0.75,
                cliche_score=0.0,
                genericness_score=0.0,
                factual_assertiveness=0.25,
                speech_act="RHETORICAL_QUESTION" if title_str.endswith("?") else "OPINION"
            ))

        return candidates
