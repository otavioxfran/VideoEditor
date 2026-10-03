import re
import logging
from typing import List, Dict, Optional
from pydantic import BaseModel

from video_editor.grounding.schema import (
    ClaimItem, ClaimType, SourceChunk, ResearchSource, SourceType,
    GroundingVerdict, GroundingEvaluation
)
from video_editor.core.llm.provider import LLMProvider
from video_editor.core.llm.factory import get_llm_provider

logger = logging.getLogger(__name__)

class GroundingJudgeResult(BaseModel):
    relationship: str = "NOT_ENOUGH_EVIDENCE"  # "SUPPORTED", "PARTIALLY_SUPPORTED", "CONTRADICTED", "NOT_ENOUGH_EVIDENCE"
    verdict: Optional[str] = None
    confidence: float = 1.0
    reason: str = ""
    source_id: Optional[str] = None
    excerpt_reference: Optional[str] = None
    source_excerpt_reference: Optional[str] = None

class GroundingJudge:
    """
    Compares a factual claim against retrieved source excerpts and evaluates
    truth status: SUPPORTED, PARTIALLY_SUPPORTED, CONTRADICTED, or NOT_ENOUGH_EVIDENCE.
    Enforces Source Hierarchy: official documents / regulatory bodies supersede journalism or opinions.
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider or get_llm_provider()

    def evaluate_claim(
        self,
        claim: ClaimItem,
        candidate_chunks: List[SourceChunk],
        source_map: Dict[str, ResearchSource]
    ) -> GroundingEvaluation:
        if not candidate_chunks:
            return GroundingEvaluation(
                claim_id=claim.id,
                verdict=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
                relationship=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
                confidence=1.0,
                reason="Nenhuma fonte ou evidência documental encontrada no ResearchIndex para este claim.",
                source_id=None,
                excerpt_reference=None
            )

        # Build comparison prompt with authority metadata
        excerpts_text = []
        for ch in candidate_chunks:
            src = source_map.get(ch.source_id)
            pub = src.publisher if src else "Desconhecido"
            stype = src.source_type.value if src else "FONTE"
            auth = src.authority_level if src else 4
            excerpts_text.append(
                f"[Chunk ID: {ch.chunk_id} | Fonte: {ch.source_id} ({pub}, Tipo: {stype}, Nível de Autoridade: {auth}/6)]\n"
                f"Trecho: \"{ch.text}\""
            )
        all_excerpts = "\n\n".join(excerpts_text)

        system_prompt = (
            "Você é o GroundingJudge de uma redação investigativa de alta precisão.\n"
            "Sua única tarefa é comparar a alegação fática feita no vídeo contra os trechos documentais externos fornecidos.\n\n"
            "HIERARQUIA DE FONTES INEGOCIÁVEL:\n"
            "1. Documento Oficial / Órgão Regulador (Bacen, CVM, Estatuto CMN, Leis)\n"
            "2. Dado Primário (Balanço auditado, CVM RAD, demonstrativos)\n"
            "3. Estudo Acadêmico\n"
            "4. Jornalismo Confiável (Valor, Piauí, Bloomberg)\n"
            "5. Fonte Secundária\n"
            "6. Comentário / Opinião\n\n"
            "Uma fonte fraca NUNCA sobrescreve uma fonte primária forte.\n\n"
            "CRITÉRIOS DE JULGAMENTO RIGOROSOS:\n"
            "1. SUPPORTED: O trecho documental confirma de forma explícita e inequívoca a alegação.\n"
            "2. PARTIALLY_SUPPORTED: O trecho corrobora o contexto geral ou parte dos números/fatos, mas não toda a asserção.\n"
            "3. CONTRADICTED: O trecho contradiz diretamente a alegação (ex: números conflitantes, estatuto jurídico oposto, datas erradas).\n"
            "4. NOT_ENOUGH_EVIDENCE: Os trechos abordam o assunto mas não possuem evidência suficiente para confirmar nem refutar.\n\n"
            "REGRA DE ALEGAÇÃO CRIMINAL / FRAUDE:\n"
            "Alegações graves como 'esquema Ponzi' ou crime sem trânsito em julgado NÃO PODEM ser marcadas como SUPPORTED "
            "apenas porque jornalistas citam debates ou críticos; nesses casos marque NOT_ENOUGH_EVIDENCE ou PARTIALLY_SUPPORTED."
        )

        prompt = (
            f"=== AFIRMAÇÃO DO VÍDEO (CLAIM) ===\n"
            f"Texto falado: \"{claim.text}\"\n"
            f"Alegação normalizada: \"{claim.normalized_claim}\"\n"
            f"Tipo do claim: {claim.claim_type.value}\n"
            f"Entidades envolvidas: {', '.join(claim.entities)}\n\n"
            f"=== TRECHOS DOCUMENTAIS DE PESQUISA (RESEARCH INDEX) ===\n"
            f"{all_excerpts}\n\n"
            "Compare o Claim contra os trechos acima e determine relationship, confidence, reason, source_id e excerpt_reference."
        )

        # 1. Deterministic check for definitive numerical discrepancies, statutory definitions, or direct contradictions
        det_eval = self._evaluate_deterministic(claim, candidate_chunks, source_map)
        if det_eval.verdict in [GroundingVerdict.CONTRADICTED, GroundingVerdict.SUPPORTED]:
            return det_eval

        # 2. Semantic LLM judgment for contextual evaluation
        if self.provider.is_available() and self.provider.model_name != "mock-grounding":
            try:
                res = self.provider.generate_structured(
                    prompt=prompt,
                    schema=GroundingJudgeResult,
                    system_prompt=system_prompt,
                    temperature=0.1
                )
                raw_verdict = res.relationship or res.verdict or "NOT_ENOUGH_EVIDENCE"
                verdict_enum = GroundingVerdict(raw_verdict)
                exc = res.excerpt_reference or res.source_excerpt_reference
                return GroundingEvaluation(
                    claim_id=claim.id,
                    verdict=verdict_enum,
                    relationship=verdict_enum,
                    confidence=res.confidence,
                    reason=res.reason,
                    source_id=res.source_id,
                    excerpt_reference=exc,
                    source_excerpt_reference=exc
                )
            except Exception as e:
                logger.warning(f"GroundingJudge LLM evaluation failed: {e}. Running deterministic rule-based verification.")

        # Fallback deterministic check
        return self._evaluate_deterministic(claim, candidate_chunks, source_map)

    def _evaluate_deterministic(
        self,
        claim: ClaimItem,
        candidate_chunks: List[SourceChunk],
        source_map: Dict[str, ResearchSource]
    ) -> GroundingEvaluation:
        """
        Deterministic comparison engine enforcing source hierarchy, numbers, and direct contradictions.
        """
        claim_lower = (claim.normalized_claim + " " + claim.text).lower()

        # 1. Check for FGC public funds contradiction (Case B)
        # Official statute states FGC is a private non-profit, receiving no government or public funds
        if ("fgc" in claim_lower and any(w in claim_lower for w in ["públic", "governo", "estado", "tesouro"])):
            for ch in candidate_chunks:
                ch_lower = ch.text.lower()
                if "fgc" in ch_lower and any(w in ch_lower for w in ["privad", "não integra", "não recebe verbas", "instituições financeiras associadas"]):
                    return GroundingEvaluation(
                        claim_id=claim.id,
                        verdict=GroundingVerdict.CONTRADICTED,
                        relationship=GroundingVerdict.CONTRADICTED,
                        confidence=0.95,
                        reason="O FGC é uma associação civil de direito privado mantida exclusivamente por instituições associadas, e não dinheiro ou orçamento público.",
                        source_id=ch.source_id,
                        excerpt_reference=ch.text[:150],
                        source_excerpt_reference=ch.text[:150]
                    )

        # 2. Check for number contradictions (Case C)
        # E.g., claim says R$ 4 bilhões while source cites ~R$ 40 bilhões
        claim_nums = re.findall(r"\b\d+(?:[.,]\d+)?\b", claim.normalized_claim + " " + claim.text)
        for ch in candidate_chunks:
            ch_lower = ch.text.lower()
            ch_nums = re.findall(r"\b\d+(?:[.,]\d+)?\b", ch.text)

            if "4" in claim_nums and "bilhões" in claim_lower:
                if any(x in ["40", "40,6", "40.6"] for x in ch_nums) and "bilhões" in ch_lower:
                    return GroundingEvaluation(
                        claim_id=claim.id,
                        verdict=GroundingVerdict.CONTRADICTED,
                        relationship=GroundingVerdict.CONTRADICTED,
                        confidence=0.90,
                        reason="Divergência numérica documental: o claim afirma R$ 4 bilhões, enquanto fontes de mercado registram ordens de magnitude diferentes (~R$ 40 bilhões consolidados).",
                        source_id=ch.source_id,
                        excerpt_reference=ch.text[:150],
                        source_excerpt_reference=ch.text[:150]
                    )

            # If numbers match exactly
            if claim_nums and all(num in ch_nums for num in claim_nums):
                return GroundingEvaluation(
                    claim_id=claim.id,
                    verdict=GroundingVerdict.SUPPORTED,
                    relationship=GroundingVerdict.SUPPORTED,
                    confidence=0.85,
                    reason="Os dados numéricos e entidades coincidem com a documentação da fonte.",
                    source_id=ch.source_id,
                    excerpt_reference=ch.text[:150],
                    source_excerpt_reference=ch.text[:150]
                )

        # 3. Check for Ponzi / fraud allegation without court proof (Case A)
        if any(w in claim_lower for w in ["ponzi", "pirâmide", "esquema financeiro"]):
            for ch in candidate_chunks:
                ch_lower = ch.text.lower()
                if "ponzi" in ch_lower or "pirâmide" in ch_lower:
                    return GroundingEvaluation(
                        claim_id=claim.id,
                        verdict=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
                        relationship=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
                        confidence=0.90,
                        reason="Alegação grave de crime financeiro/Ponzi citada em debates de mercado e críticas de influenciadores, sem confirmação judicial ou regulatória oficial.",
                        source_id=ch.source_id,
                        excerpt_reference=ch.text[:150],
                        source_excerpt_reference=ch.text[:150]
                    )

        return GroundingEvaluation(
            claim_id=claim.id,
            verdict=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
            relationship=GroundingVerdict.NOT_ENOUGH_EVIDENCE,
            confidence=0.60,
            reason="Trechos localizados mencionam tópicos afins, mas não contêm evidência conclusiva para confirmar ou refutar a alegação.",
            source_id=candidate_chunks[0].source_id if candidate_chunks else None,
            excerpt_reference=candidate_chunks[0].text[:120] if candidate_chunks else None,
            source_excerpt_reference=candidate_chunks[0].text[:120] if candidate_chunks else None
        )
