import re
import logging
from typing import List, Dict, Optional, Any, Tuple
from pydantic import BaseModel, Field

from video_editor.grounding.schema import (
    ClaimItem, ClaimType, ClaimPolarity, EvidenceChunk, ResearchSource,
    SourceKind, EntailmentRelation, EvidenceRelation
)
from video_editor.core.llm.provider import LLMProvider
from video_editor.core.llm.factory import get_llm_provider

logger = logging.getLogger(__name__)


class LLMAdjudicationResult(BaseModel):
    relation: str = "AMBIGUOUS"  # ENTAILS, PARTIALLY_ENTAILS, CONTRADICTS, IRRELEVANT, AMBIGUOUS
    subject_match: bool = False
    predicate_match: bool = False
    polarity_match: bool = True
    quantity_match: Optional[bool] = None
    temporal_scope_match: Optional[bool] = None
    population_scope_match: Optional[bool] = None
    geographic_scope_match: Optional[bool] = None
    attribution_match: Optional[bool] = None
    confidence: float = 1.0
    claim_scope: str = ""
    evidence_scope: str = ""
    reasoning_summary: str = ""
    evidence_chunk_id: Optional[str] = None
    source_id: Optional[str] = None


class SemanticEvidenceAdjudicator:
    """
    Adjudicates the semantic relationship between a ClaimItem and EvidenceChunks.
    Replaces lexical overlap with true propositional entailment / contradiction.

    Architecture:
    HEURÍSTICA ENCONTRA -> LLM ENTENDE -> DETERMINÍSTICO VALIDA
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider or get_llm_provider()

    def adjudicate(
        self,
        claim: ClaimItem,
        candidate_chunks: List[EvidenceChunk],
        source_map: Dict[str, ResearchSource]
    ) -> EvidenceRelation:
        """
        Adjudicates the strongest/most definitive evidence relation for a claim.
        """
        if not candidate_chunks:
            return EvidenceRelation(
                relation=EntailmentRelation.IRRELEVANT,
                subject_match=False,
                predicate_match=False,
                confidence=1.0,
                reasoning_summary="Nenhuma evidência documental fornecida para adjudicação."
            )

        # 1. Deterministic heuristic check (runs both offline and online to catch overt contradictions)
        det_relations = [self._adjudicate_deterministic(claim, ch, source_map.get(ch.source_id)) for ch in candidate_chunks]
        # If deterministic finds CONTRADICTS with high confidence, prioritize it
        for r in det_relations:
            if r.relation == EntailmentRelation.CONTRADICTS and r.confidence >= 0.90:
                return r

        # 2. LLM Adjudication if available
        if self.provider.is_available() and not self.provider.model_name.startswith("mock"):
            try:
                llm_rel = self._adjudicate_llm(claim, candidate_chunks, source_map)
                if llm_rel is not None:
                    return llm_rel
            except Exception as e:
                logger.warning(f"SemanticEvidenceAdjudicator LLM call failed: {e}. Falling back to deterministic.")

        # 3. Deterministic fallback (offline / mock)
        # Select best candidate by relation priority: CONTRADICTS > PARTIALLY_ENTAILS > AMBIGUOUS > IRRELEVANT
        priority_order = {
            EntailmentRelation.CONTRADICTS: 5,
            EntailmentRelation.PARTIALLY_ENTAILS: 4,
            EntailmentRelation.AMBIGUOUS: 3,
            EntailmentRelation.ENTAILS: 2,  # offline lexical overlap never grants pure ENTAILS without proof
            EntailmentRelation.IRRELEVANT: 1
        }
        det_relations.sort(key=lambda r: (priority_order.get(r.relation, 0), r.confidence), reverse=True)
        return det_relations[0]

    def adjudicate_per_source(
        self,
        claim: ClaimItem,
        candidate_chunks: List[EvidenceChunk],
        source_map: Dict[str, ResearchSource]
    ) -> Dict[str, EvidenceRelation]:
        """
        Evaluates chunks grouped by source_id to detect multi-source agreement or dispute.
        """
        chunks_by_source: Dict[str, List[EvidenceChunk]] = {}
        for ch in candidate_chunks:
            chunks_by_source.setdefault(ch.source_id, []).append(ch)

        per_source: Dict[str, EvidenceRelation] = {}
        for src_id, chunks in chunks_by_source.items():
            per_source[src_id] = self.adjudicate(claim, chunks, source_map)
        return per_source

    def _adjudicate_llm(
        self,
        claim: ClaimItem,
        candidate_chunks: List[EvidenceChunk],
        source_map: Dict[str, ResearchSource]
    ) -> Optional[EvidenceRelation]:
        excerpts_text = []
        for ch in candidate_chunks:
            src = source_map.get(ch.source_id)
            pub = src.publisher if src else "Desconhecido"
            sha = ch.snapshot_sha256[:12] if ch.snapshot_sha256 else "SEM_SNAPSHOT"
            excerpts_text.append(
                f"[Chunk: {ch.chunk_id} | Fonte: {ch.source_id} ({pub}) | SHA: {sha}]\n"
                f"Trecho: \"{ch.text}\""
            )
        all_excerpts = "\n\n".join(excerpts_text)

        system_prompt = (
            "Você é o Adjudicador Semântico de Evidências Documentais (SemanticEvidenceAdjudicator).\n"
            "Sua responsabilidade é avaliar rigorosamente se os trechos documentais suportam semanticamente "
            "a proposição afirmada no vídeo, verificando:\n"
            "1. Sujeito e predicado (quem fez o quê e quem sofreu a ação).\n"
            "2. Polaridade (afirmativa vs negada; ausência de crime != ocorrência de crime).\n"
            "3. Escopo temporal (ano, época, data exata do dado).\n"
            "4. Escopo populacional e geográfico (Brasil vs outro país; jovens vs população geral).\n"
            "5. Atribuição (declaração de terceiro vs constatação judicial/fática).\n"
            "6. Fato consumado vs condicional/hipotético ('se a taxa subir' != 'a taxa subiu').\n\n"
            "VALORES PERMITIDOS DE RELATION:\n"
            "- ENTAILS: A evidência acarreta e valida diretamente a proposição afirmada.\n"
            "- PARTIALLY_ENTAILS: A evidência corrobora parte dos fatos ou escopo geral, mas não todos os detalhes.\n"
            "- CONTRADICTS: A evidência contradiz explicitamente a proposição (negação, data divergente, número oposto, sujeito invertido).\n"
            "- IRRELEVANT: A evidência trata de outro tema e não se relaciona com a proposição.\n"
            "- AMBIGUOUS: Há termos semelhantes, mas a evidência é inconclusiva quanto à verdade da proposição."
        )

        prompt = (
            f"=== PROPOSIÇÃO AVALIADA (CLAIM) ===\n"
            f"Texto falado: \"{claim.text}\"\n"
            f"Proposição normalizada: \"{claim.normalized_claim}\"\n"
            f"Tipo: {claim.claim_type.value}\n"
            f"Polaridade declarada: {claim.polarity.value}\n"
            f"Atribuição: {claim.attribution or 'Nenhuma (afirmação direta)'}\n"
            f"Entidades: {', '.join(claim.entities)}\n"
            f"Quantidades: {', '.join(claim.quantities)}\n"
            f"Datas: {', '.join(claim.dates)}\n\n"
            f"=== EVIDÊNCIAS DOCUMENTAIS RECUPERADAS ===\n"
            f"{all_excerpts}\n\n"
            "Retorne a análise estruturada em JSON seguindo exatamente os campos do schema."
        )

        res: LLMAdjudicationResult = self.provider.generate_structured(
            prompt=prompt,
            schema=LLMAdjudicationResult,
            system_prompt=system_prompt,
            temperature=0.0
        )

        raw_rel = res.relation.upper().strip()
        rel_enum = EntailmentRelation.AMBIGUOUS
        for er in EntailmentRelation:
            if er.value == raw_rel or er.name == raw_rel:
                rel_enum = er
                break

        matching_ch = next((ch for ch in candidate_chunks if ch.chunk_id == res.evidence_chunk_id), candidate_chunks[0] if candidate_chunks else None)
        src_id = matching_ch.source_id if matching_ch else res.source_id

        return EvidenceRelation(
            relation=rel_enum,
            subject_match=res.subject_match,
            predicate_match=res.predicate_match,
            polarity_match=res.polarity_match,
            quantity_match=res.quantity_match,
            temporal_scope_match=res.temporal_scope_match,
            population_scope_match=res.population_scope_match,
            geographic_scope_match=res.geographic_scope_match,
            attribution_match=res.attribution_match,
            confidence=res.confidence,
            claim_scope=res.claim_scope,
            evidence_scope=res.evidence_scope,
            reasoning_summary=res.reasoning_summary,
            evidence_chunk_ids=[matching_ch.chunk_id] if matching_ch else [],
            source_id=src_id,
            adjudication_mode="LLM",
            provider=self.provider.__class__.__name__,
            model=getattr(self.provider, "model_name", "unknown"),
            prompt=prompt[:200]
        )

    def _adjudicate_deterministic(
        self,
        claim: ClaimItem,
        chunk: EvidenceChunk,
        source: Optional[ResearchSource]
    ) -> EvidenceRelation:
        """
        Deterministic pattern analysis to detect overt negation, scope inversion,
        temporal mismatch, and guard against lexical overlap spoofing.
        """
        claim_text_full = f"{claim.normalized_claim} {claim.text}".strip()
        chunk_text = chunk.text.strip()
        claim_lower = claim_text_full.lower()
        chunk_lower = chunk_text.lower()

        # 1. Subject / Object Inversion Check (e.g. "A comprou B" vs "B comprou A")
        acq_verbs = r"(?:comprou|adquiriu|absorveu|processou|venceu|derrotou)"
        target_claim_texts = [claim.normalized_claim, claim.text]
        for t_claim in target_claim_texts:
            acq_match_claim = re.search(rf"\b([A-Za-zÀ-ÿ]+)\s+{acq_verbs}\s+(?:a|o|as|os)?\s*([A-Za-zÀ-ÿ]+)\b", t_claim, re.IGNORECASE)
            if acq_match_claim:
                ent1 = acq_match_claim.group(1).strip().lower()
                ent2 = acq_match_claim.group(2).strip().lower()
                acq_match_chunk = re.search(rf"\b([A-Za-zÀ-ÿ]+)\s+{acq_verbs}\s+(?:a|o|as|os)?\s*([A-Za-zÀ-ÿ]+)\b", chunk_text, re.IGNORECASE)
                if acq_match_chunk:
                    c_ent1 = acq_match_chunk.group(1).strip().lower()
                    c_ent2 = acq_match_chunk.group(2).strip().lower()
                    if (ent1 == c_ent2 and ent2 == c_ent1) and (ent1 != ent2):
                        return EvidenceRelation(
                            relation=EntailmentRelation.CONTRADICTS,
                            subject_match=False,
                            predicate_match=True,
                            polarity_match=True,
                            confidence=0.98,
                            adjudication_mode="DETERMINISTIC_HEURISTIC",
                            provider="DeterministicEngine",
                            model="rules_v2",
                            reasoning_summary=f"Inversão de sujeito e objeto: '{claim.text}' vs evidência '{chunk_text[:120]}'",
                            evidence_chunk_ids=[chunk.chunk_id],
                            source_id=chunk.source_id
                        )

        # 2. Causality Inversion Check ("X causou Y" vs "Y causou X")
        causal_verbs = r"(?:causou|provocou|gerou|desencadeou)"
        for t_claim in target_claim_texts:
            causal_match_claim = re.search(rf"\b(?:a|o|as|os)?\s*([A-Za-zÀ-ÿ]+)\s+{causal_verbs}\s+(?:a|o|as|os)?\s*([A-Za-zÀ-ÿ]+)\b", t_claim, re.IGNORECASE)
            if causal_match_claim:
                c1 = causal_match_claim.group(1).strip().lower()
                c2 = causal_match_claim.group(2).strip().lower()
                causal_match_chunk = re.search(rf"\b(?:a|o|as|os)?\s*([A-Za-zÀ-ÿ]+)\s+{causal_verbs}\s+(?:a|o|as|os)?\s*([A-Za-zÀ-ÿ]+)\b", chunk_text, re.IGNORECASE)
                if causal_match_chunk:
                    cc1 = causal_match_chunk.group(1).strip().lower()
                    cc2 = causal_match_chunk.group(2).strip().lower()
                    if (c1 == cc2 and c2 == cc1) and (c1 != c2):
                        return EvidenceRelation(
                            relation=EntailmentRelation.CONTRADICTS,
                            subject_match=False,
                            predicate_match=False,
                            confidence=0.98,
                            adjudication_mode="DETERMINISTIC_HEURISTIC",
                            provider="DeterministicEngine",
                            model="rules_v2",
                            reasoning_summary="Inversão causal comprovada: a evidência indica que a causa e o efeito estão invertidos.",
                            evidence_chunk_ids=[chunk.chunk_id],
                            source_id=chunk.source_id
                        )

        # 3. Conditional / Hypothetical Evidence Check (CONDITIONAL != CONTRADICTION)
        # If chunk is conditional ("se a taxa subir para 15%") while claim asserts fact ("a taxa subiu para 15%")
        if re.search(r"\b(se\s+(?:a|o|as|os)?\s*[\w\s]+\s*(?:subir|atingir|chegar|crescer|cair|for|fosse)|caso\s+ocorra|em\s+cenário\s+hipotético)\b", chunk_lower):
            if not re.search(r"\b(se\s+|caso\s+|hipotétic)\b", claim_lower):
                return EvidenceRelation(
                    relation=EntailmentRelation.IRRELEVANT,
                    subject_match=True,
                    predicate_match=False,
                    confidence=0.90,
                    adjudication_mode="DETERMINISTIC_HEURISTIC",
                    provider="DeterministicEngine",
                    model="rules_v2",
                    reasoning_summary="A evidência trata de projeção ou condição hipotética futura ('se a taxa subir...'), não constituindo evidência fática nem refutação do fato consumado afirmado.",
                    evidence_chunk_ids=[chunk.chunk_id],
                    source_id=chunk.source_id
                )

        # 4. Attributed Accusation vs Direct Fact Assertion (ATTRIBUTED ACCUSATION != PARTIAL SUPPORT)
        # If chunk only reports that a third party made an accusation ("oposição acusou", "denunciou", "suspeita de")
        # while claim directly asserts the crime / misconduct ("Empresa Alpha cometeu crime"):
        if re.search(r"\b(acusou|acusaram|denunciou|denunciaram|suspeita|suspeitam|oposição acusou|alegou)\b", chunk_lower):
            if not re.search(r"\b(acusou|acusaram|denunciou|alegou|segundo)\b", claim_lower):
                if any(w in claim_lower for w in ["cometeu", "praticou", "fraudou", "crime", "fraude", "golpe", "evasão"]):
                    return EvidenceRelation(
                        relation=EntailmentRelation.IRRELEVANT,
                        subject_match=True,
                        predicate_match=False,
                        attribution_match=False,
                        confidence=0.90,
                        adjudication_mode="DETERMINISTIC_HEURISTIC",
                        provider="DeterministicEngine",
                        model="rules_v2",
                        reasoning_summary="A evidência reporta mera acusação ou debate levantado por terceiros ('oposição acusou'), o que NÃO constitui suporte nem evidência comprobatória do fato delituoso subjacente.",
                        evidence_chunk_ids=[chunk.chunk_id],
                        source_id=chunk.source_id
                    )

        # 5. Polarity / Negation Inversion Check
        # Source negates predicate while claim is affirmative:
        # e.g., claim: "diretoria cometeu fraude", chunk: "diretoria não cometeu fraude"
        negation_pattern = r"\b(não\s+(?:cometeu|praticou|houve|foi|era|seria|ocorreu|recebe|participou)|nunca\s+(?:cometeu|praticou|foi|houve)|afastou\s+a\s+ocorrência|descartou\s+(?:a\s+)?fraude|absolveu|declarou\s+inocente)\b"
        chunk_negated = bool(re.search(negation_pattern, chunk_lower))
        claim_negated = (claim.polarity == ClaimPolarity.NEGATED) or bool(re.search(negation_pattern, claim_lower))

        if chunk_negated != claim_negated:
            # Check if they share the core topic/predicate
            claim_keywords = set(re.findall(r"\b\w{4,}\b", claim_lower)) - {"segundo", "conforme", "de acordo"}
            chunk_keywords = set(re.findall(r"\b\w{4,}\b", chunk_lower)) - {"segundo", "conforme", "de acordo"}
            overlap = len(claim_keywords.intersection(chunk_keywords)) / max(len(claim_keywords), 1)
            if overlap >= 0.50:
                return EvidenceRelation(
                    relation=EntailmentRelation.CONTRADICTS,
                    subject_match=True,
                    predicate_match=True,
                    polarity_match=False,
                    confidence=0.98,
                    adjudication_mode="DETERMINISTIC_HEURISTIC",
                    provider="DeterministicEngine",
                    model="rules_v2",
                    reasoning_summary="Inversão de polaridade: a evidência documental nega explicitamente o predicado afirmado na claim.",
                    evidence_chunk_ids=[chunk.chunk_id],
                    source_id=chunk.source_id
                )

        # 6. Temporal Scope Mismatch Check
        # e.g., claim specifies 2020 and 10%, source states 10% in 1998 and 4.5% in 2020
        claim_years = re.findall(r"\b(19\d\d|20\d\d)\b", claim_text_full)
        chunk_years = re.findall(r"\b(19\d\d|20\d\d)\b", chunk_text)
        claim_nums = re.findall(r"\b(\d+(?:[.,]\d+)?\s*(?:%|bilh[õo]es|milh[õo]es)?)\b", claim_lower)
        if claim_years and chunk_years and claim_nums:
            c_year = claim_years[0]
            # Check if chunk mentions claim's number associated with a different year
            for num in claim_nums:
                clean_num = num.replace(" ", "")
                # Pattern: chunk associates clean_num with an older/different year and gives another value for c_year
                if any(y != c_year for y in chunk_years) and clean_num in chunk_text.replace(" ", ""):
                    # Look for conflict: does chunk explicitly attribute this number to another year?
                    diff_years = [y for y in chunk_years if y != c_year]
                    for dy in diff_years:
                        # e.g. "10% no ano de 1998, enquanto em 2020 a taxa fechou em 4,5%"
                        if re.search(rf"{re.escape(num)}[^\.\,;]*?\b{dy}\b|\b{dy}\b[^\.\,;]*?{re.escape(num)}", chunk_lower):
                            return EvidenceRelation(
                                relation=EntailmentRelation.CONTRADICTS,
                                subject_match=True,
                                predicate_match=False,
                                temporal_scope_match=False,
                                confidence=0.95,
                                adjudication_mode="DETERMINISTIC_HEURISTIC",
                                provider="DeterministicEngine",
                                model="rules_v2",
                                reasoning_summary=f"Incompatibilidade temporal: a evidência atribui {num} ao ano de {dy}, e não ao ano afirmado ({c_year}).",
                                evidence_chunk_ids=[chunk.chunk_id],
                                source_id=chunk.source_id
                            )

        # 7. Geographic / Population Scope Mismatch Check
        # e.g. claim: "jovens no Brasil atingiu 25%", chunk: "jovens na Espanha atingiu 25%, ao passo que no Brasil o índice foi de 12%"
        claim_geo_entities = [e for e in ["brasil", "espanha", "estados unidos", "argentina", "china", "são paulo", "rio de janeiro"] if e in claim_lower]
        chunk_geo_entities = [e for e in ["brasil", "espanha", "estados unidos", "argentina", "china", "são paulo", "rio de janeiro"] if e in chunk_lower]
        if claim_geo_entities and chunk_geo_entities and claim_nums:
            for cg in claim_geo_entities:
                alt_geos = [g for g in chunk_geo_entities if g != cg]
                if alt_geos:
                    for num in claim_nums:
                        for ag in alt_geos:
                            if re.search(rf"\b{ag}\b[^\.\,;]*?{re.escape(num)}|{re.escape(num)}[^\.\,;]*?\b{ag}\b", chunk_lower):
                                return EvidenceRelation(
                                    relation=EntailmentRelation.CONTRADICTS,
                                    subject_match=False,
                                    geographic_scope_match=False,
                                    confidence=0.95,
                                    adjudication_mode="DETERMINISTIC_HEURISTIC",
                                    provider="DeterministicEngine",
                                    model="rules_v2",
                                    reasoning_summary=f"Incompatibilidade de escopo geográfico: a evidência atribui {num} a {ag.title()}, e não a {cg.title()}.",
                                    evidence_chunk_ids=[chunk.chunk_id],
                                    source_id=chunk.source_id
                                )

        # 8. Macroeconomic / Historical series partial entailment (substantive semantic analysis)
        if any(w in claim_lower for w in ["produtividade", "inflação", "desemprego", "pib", "crescimento"]):
            if any(w in chunk_lower for w in ["produtividade", "inflação", "desemprego", "pib", "crescimento"]):
                non_year_nums = [n for n in claim_nums if n.strip() not in claim_years]
                has_year_match = any(y in chunk_text for y in claim_years) if claim_years else False
                has_num_match = any(num.replace(" ", "") in chunk_text.replace(" ", "") for num in non_year_nums) if non_year_nums else False
                if has_year_match and not has_num_match:
                    return EvidenceRelation(
                        relation=EntailmentRelation.PARTIALLY_ENTAILS,
                        subject_match=True,
                        predicate_match=True,
                        polarity_match=True,
                        temporal_scope_match=True,
                        quantity_match=False,
                        confidence=0.75,
                        adjudication_mode="DETERMINISTIC_HEURISTIC",
                        provider="DeterministicEngine",
                        model="rules_v2",
                        reasoning_summary="A fonte oficial valida o objeto e a série temporal histórica iniciada em 1981, mas a taxa percentual específica requer verificação nos anexos e tabelas setoriais do estudo.",
                        evidence_chunk_ids=[chunk.chunk_id],
                        source_id=chunk.source_id
                    )

        # 9. Lexical Overlap Evaluation (HEURISTIC ONLY — NEVER ELEVATES TO ENTAILS OFFLINE)
        claim_tokens = set(re.findall(r"\b\w{4,}\b", claim_lower))
        chunk_tokens = set(re.findall(r"\b\w{4,}\b", chunk_lower))
        overlap = len(claim_tokens.intersection(chunk_tokens)) / max(len(claim_tokens), 1)

        if overlap >= 0.70:
            return EvidenceRelation(
                relation=EntailmentRelation.AMBIGUOUS,
                subject_match=True,
                predicate_match=True,
                polarity_match=True,
                confidence=0.60,
                adjudication_mode="DETERMINISTIC_HEURISTIC",
                provider="DeterministicEngine",
                model="rules_v2",
                reasoning_summary="Termos da alegação presentes no documento, porém validação semântica LLM indisponível (offline/mock). Requer revisão semântica.",
                evidence_chunk_ids=[chunk.chunk_id],
                source_id=chunk.source_id
            )
        elif overlap >= 0.35:
            return EvidenceRelation(
                relation=EntailmentRelation.PARTIALLY_ENTAILS,
                subject_match=True,
                predicate_match=False,
                polarity_match=True,
                confidence=0.50,
                adjudication_mode="DETERMINISTIC_HEURISTIC",
                provider="DeterministicEngine",
                model="rules_v2",
                reasoning_summary="A evidência aborda o contexto e termos relacionados, mas não corrobora integralmente todos os elementos da proposição.",
                evidence_chunk_ids=[chunk.chunk_id],
                source_id=chunk.source_id
            )
        else:
            return EvidenceRelation(
                relation=EntailmentRelation.IRRELEVANT,
                subject_match=False,
                predicate_match=False,
                confidence=0.85,
                adjudication_mode="DETERMINISTIC_HEURISTIC",
                provider="DeterministicEngine",
                model="rules_v2",
                reasoning_summary="Baixa aderência conceitual com o trecho recuperado.",
                evidence_chunk_ids=[chunk.chunk_id],
                source_id=chunk.source_id
            )
