import json
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from video_editor.brain.schema import (
    VideoContextDoc, ProvenanceMeta, TemporalEvidence, ThesisAssertion,
    ChapterMarker, ClaimStatement, TangentDigression, GenerationMode, GenerationRecord
)
from video_editor.brain.cache import (
    compute_sha256, is_context_cache_valid, load_cached_video_context, save_video_context
)
from video_editor.brain.filename_guard import (
    is_semantically_empty_filename, sanitize_topic_or_title
)
from video_editor.core.llm.provider import LLMProvider, LLMOfflineError, LLMSchemaValidationError
from video_editor.core.llm.factory import get_llm_provider
from video_editor.core.persona import load_persona

logger = logging.getLogger(__name__)

PROMPT_VERSION = "brain_v1.0.0"
SCHEMA_VERSION = "1.0.0"


class VideoBrainExtractor:
    """
    Extracts global narrative context, thesis, chapters, claims, analogies and tangents
    from the complete video transcript in a single pass.
    Strictly auditable: every major inference links to timestamps and transcript evidence.
    """

    def __init__(self, provider: Optional[LLMProvider] = None):
        self.provider = provider or get_llm_provider()

    @staticmethod
    def _build_transcript_text_with_timestamps(segments: List[Dict[str, Any]]) -> str:
        """Formats segments into a clean timestamped transcript string, grouping short consecutive utterances."""
        if not segments:
            return ""

        paragraphs = []
        cur_text = []
        cur_start = segments[0].get("start_time", segments[0].get("start", 0.0))
        cur_end = cur_start
        cur_ids = []

        for s in segments:
            sid = s.get("id", 0)
            start = s.get("start_time", s.get("start", 0.0))
            end = s.get("end_time", s.get("end", 0.0))
            txt = s.get("transcript", s.get("text", "")).strip()

            cur_text.append(txt)
            cur_ids.append(sid)
            cur_end = end

            # Form paragraph on sentence boundary or if accumulated length > 200 chars
            combined = " ".join(cur_text)
            if (len(combined) > 200 and txt.endswith((".", "!", "?"))) or len(combined) > 350:
                paragraphs.append(f"[{cur_ids[0]}-{cur_ids[-1]}] ({cur_start:.1f}s - {cur_end:.1f}s): {combined}")
                cur_text = []
                cur_start = end
                cur_ids = []

        if cur_text:
            combined = " ".join(cur_text)
            paragraphs.append(f"[{cur_ids[0]}-{cur_ids[-1]}] ({cur_start:.1f}s - {cur_end:.1f}s): {combined}")

        return "\n\n".join(paragraphs)

    def extract_context(
        self,
        segments: List[Dict[str, Any]],
        source_filename: str,
        job_dir: Optional[Path] = None,
        force_refresh: bool = False
    ) -> VideoContextDoc:
        """
        Extracts or loads cached VideoContextDoc for the provided video segments.
        Checks cache freshness against transcript and persona hashes.
        """
        persona = load_persona()
        persona_content = persona.content if persona.is_active else ""
        transcript_text = self._build_transcript_text_with_timestamps(segments)

        transcript_hash = compute_sha256(transcript_text)
        persona_hash = compute_sha256(persona_content)

        cache_path = (job_dir / "analysis" / "video_context.json") if job_dir else None

        # 1. Check Cache
        if cache_path and not force_refresh:
            if is_context_cache_valid(
                cache_path=cache_path,
                current_transcript_hash=transcript_hash,
                current_persona_hash=persona_hash,
                expected_prompt_version=PROMPT_VERSION,
                expected_model=self.provider.model_name
            ):
                cached_doc = load_cached_video_context(cache_path)
                if cached_doc:
                    # Verify cache doesn't have filename pollution
                    if not is_semantically_empty_filename(cached_doc.actual_topic):
                        logger.info(f"Loaded valid cached VideoContextDoc from {cache_path}")
                        return cached_doc

        # 2. Build Structured Inference Prompt
        total_duration = segments[-1].get("end_time", segments[-1].get("end", 0.0)) if segments else 0.0

        system_prompt = (
            "Você é o VideoBrain: um analista editorial sênior de vídeo investigativo e informativo (YouTube).\n"
            "Sua missão é compreender a narrativa global, a tese central, os capítulos, as afirmações e as tangentes "
            "do vídeo com RIGOR AUDITÁVEL e baseando-se EXCLUSIVAMENTE na transcrição da fala.\n\n"
            "REGRA FUNDAMENTAL DE EPISTEMOLOGIA E FACTUAL GROUNDING:\n"
            "O VideoBrain DESCREVE O CONTEÚDO DO VÍDEO, mas NÃO É UMA FONTE FACTUAL SOBRE O MUNDO.\n"
            "Nunca transforme acusações ou falas do apresentador em conclusões factuais do sistema.\n"
            "A 'main_thesis' DEVE SER SEMPRE formulada atribuindo o argumento ao vídeo, por exemplo:\n"
            "  'O vídeo argumenta que...' ou 'O narrador sustenta que...' ou 'O vídeo investiga se...'\n"
            "NUNCA afirme categorias jurídicas ou acusações (ex: 'O banco era um esquema Ponzi') como verdade absoluta;\n"
            "sempre formule: 'O vídeo sustenta que o banco operava como um esquema Ponzi...'.\n\n"
            "REGRA ABSOLUTA DE SEGURANÇA EDITORIAL:\n"
            "O nome do arquivo fonte (ex: 2026-09-26 21-22-22.mp4) é apenas um metadado técnico de gravação e NÃO POSSUI TEMA.\n"
            "É TERMINANTEMENTE PROIBIDO usar o nome do arquivo, timestamps de arquivo ou números de data como actual_topic, "
            "central_question, main_thesis ou títulos. O tema do vídeo deve ser extraído 100% da fala contida na transcrição.\n\n"
            "REGRA DE EVIDÊNCIA: Toda conclusão importante (tese, capítulos, claims, piadas, tangentes) DEVE CONTER "
            "as referências temporais exatas (start_time, end_time, quote e IDs de segmentos) baseadas estritamente na transcrição fornecida."
        )

        prompt = (
            f"Metadado de arquivo: {source_filename} (ignorar semanticamente, apenas metadado técnico)\n"
            f"Duração total: {total_duration:.1f}s ({total_duration/60:.1f} min)\n"
            f"=== PERSONA EDITORIAL DO CANAL ===\n"
            f"{persona_content}\n"
            f"==================================\n\n"
            f"=== TRANSCRIÇÃO COMPLETA COM TIMESTAMPS ===\n"
            f"{transcript_text}\n"
            f"===========================================\n\n"
            "Analise a totalidade da fala acima e gere o documento de contexto editorial global preenchendo todos os campos requeridos.\n"
            "Certifique-se de identificar:\n"
            "1. actual_topic: O assunto real profundo do vídeo extraído da fala (NUNCA o nome do arquivo).\n"
            "2. central_question: A pergunta condutora do roteiro investigativo.\n"
            "3. main_thesis: A tese defendida pelo narrador, OBRIGATORIAMENTE formulada como 'O vídeo argumenta que...' ou 'O vídeo investiga se...', com timestamps e quote exatos.\n"
            "4. counter_thesis: A tese oposta/senso comum que o vídeo desconstrói.\n"
            "5. summary_concise: Resumo descritivo em 2-3 frases ('O vídeo analisa...').\n"
            "6. summary_detailed: Resumo estruturado do raciocínio completo do vídeo.\n"
            "7. tone: Tom editorial (ex: irônico, investigativo, sério, indignado).\n"
            "8. chapters: Divisão natural em 3 a 5 capítulos cronológicos com timestamps de início e fim e papel narrativo.\n"
            "9. claims: Fatos, números, estatísticas ou afirmações jurídicas chave com timestamps.\n"
            "10. tangents: Desvios de assunto reconhecidos pelo autor que poderiam ser cortados sem perda da tese.\n"
            "11. jokes_and_punchlines: Piadas, comentários sarcásticos ou deadpan que DEVEM SER PRESERVADOS.\n"
            "12. potential_hooks: Melhores frases de impacto inicial (ganchos).\n\n"
            "DIRETRIZ DE COMPLETUDE E CONCISÃO:\n"
            "O JSON DEVE SER 100% COMPLETO E VÁLIDO (fechando todas as aspas, chaves e colchetes).\n"
            "Responda diretamente com o JSON iniciando em '{', sem texto de introdução, sem análises em inglês e sem blocos de pensamento preliminares.\n"
            "Para manter a resposta concisa e dentro do limite:\n"
            "- chapters: de 3 a 4 capítulos cronológicos.\n"
            "- claims: 2 a 3 afirmações mais importantes.\n"
            "- tangents: até 2 desvios.\n"
            "- jokes_and_punchlines: até 2 piadas.\n"
            "- potential_hooks: 1 a 2 ganchos fortes.\n"
            "- Preencha todos os campos do schema sem omitir o fechamento das estruturas."
        )

        input_hash = compute_sha256(prompt)
        now_iso = datetime.now(timezone.utc).isoformat()

        provenance = ProvenanceMeta(
            provider=getattr(self.provider, "provider", "llm"),
            model=self.provider.model_name,
            prompt_version=PROMPT_VERSION,
            schema_version=SCHEMA_VERSION,
            input_hash=input_hash,
            transcript_hash=transcript_hash,
            persona_hash=persona_hash,
            generated_at=now_iso
        )

        # 3. Check Provider Availability
        if not self.provider.is_available():
            logger.warning("LLM provider is not available. Generating fallback VideoContextDoc with LLM_OFFLINE.")
            fallback_doc = self._generate_deterministic_fallback(
                segments=segments,
                source_filename=source_filename,
                provenance=provenance,
                total_duration=total_duration,
                error_reason="LLM_OFFLINE"
            )
            if cache_path:
                save_video_context(fallback_doc, cache_path)
            return fallback_doc

        # 4. Execute Structured Inference
        try:
            logger.info(f"Extracting VideoBrain context using {self.provider.model_name}...")
            context_doc = self.provider.generate_structured(
                prompt=prompt,
                schema=VideoContextDoc,
                system_prompt=system_prompt,
                temperature=0.1
            )
            # Ensure provenance and quality tags
            context_doc.provenance = provenance
            context_doc.context_quality = "LLM_VERIFIED"
            context_doc.generation_record = GenerationRecord(
                generation_id=f"gen_ctx_{now_iso.replace(':', '').replace('-', '')}_{transcript_hash[:8]}",
                engine_name="VideoBrain",
                engine_version="1.0.0",
                provider=getattr(self.provider, "provider", "llm"),
                model=self.provider.model_name,
                provider_available=True,
                prompt_version=PROMPT_VERSION,
                prompt_hash=input_hash,
                input_transcript_hash=transcript_hash,
                persona_hash=persona_hash,
                started_at=now_iso,
                completed_at=datetime.now(timezone.utc).isoformat(),
                raw_model_response_hash=compute_sha256(json.dumps(context_doc.model_dump(), sort_keys=True, default=str)),
                generation_mode=GenerationMode.LLM
            )
            # Ensure thesis attribution framing
            t_text = context_doc.main_thesis.text.strip()
            t_lower = t_text.lower()
            if not any(t_lower.startswith(p) for p in ["o vídeo", "o video", "o narrador", "o autor", "o ensaio", "este vídeo"]):
                context_doc.main_thesis.text = f"O vídeo argumenta que {t_text[0].lower() + t_text[1:]}"
            context_doc.main_thesis.type = "SPEAKER_ARGUMENT"
            context_doc.main_thesis.thesis_type = "SPEAKER_ARGUMENT"

            # Check if claims exist to link related_claim_ids and verification_status
            if job_dir:
                claims_file = job_dir / "analysis" / "claims.json"
                if claims_file.exists():
                    try:
                        with open(claims_file, "r", encoding="utf-8") as cf:
                            c_data = json.load(cf)
                        raw_c = c_data.get("claims", [])
                        related_ids = [c["id"] for c in raw_c if c.get("id")]
                        context_doc.main_thesis.related_claim_ids = related_ids[:4]
                        
                        statuses = [c.get("verification_status") for c in raw_c]
                        if any(s in ["PARTIALLY_SUPPORTED", "CONTRADICTED"] for s in statuses):
                            context_doc.main_thesis.verification_status = "PARTIALLY_SUPPORTED"
                            context_doc.main_thesis.thesis_verification_status = "PARTIALLY_SUPPORTED"
                        else:
                            context_doc.main_thesis.verification_status = "UNVERIFIED"
                            context_doc.main_thesis.thesis_verification_status = "UNVERIFIED"
                    except Exception as err:
                        logger.debug(f"Failed to link claims to thesis: {err}")

            # Guard against filename leakage in topic/question
            if is_semantically_empty_filename(context_doc.actual_topic) or (
                source_filename and Path(source_filename).stem.lower() in context_doc.actual_topic.lower()
            ):
                logger.warning("LLM returned filename in actual_topic! Sanitizing topic.")
                context_doc.actual_topic = sanitize_topic_or_title(context_doc.actual_topic, source_filename)

        except Exception as e:
            err_msg = str(e)
            if "LLM_SCHEMA_VALIDATION_FAILED" in err_msg:
                error_code = "LLM_SCHEMA_VALIDATION_FAILED"
            elif "LLM_OFFLINE" in err_msg:
                error_code = "LLM_OFFLINE"
            else:
                error_code = f"LLM_ERROR: {err_msg}"

            logger.warning(f"VideoBrain LLM inference failed: {error_code}. Generating deterministic structural fallback.")
            context_doc = self._generate_deterministic_fallback(
                segments=segments,
                source_filename=source_filename,
                provenance=provenance,
                total_duration=total_duration,
                error_reason=error_code
            )

        # 5. Save Cache
        if cache_path:
            save_video_context(context_doc, cache_path)

        return context_doc

    def _generate_deterministic_fallback(
        self,
        segments: List[Dict[str, Any]],
        source_filename: str,
        provenance: ProvenanceMeta,
        total_duration: float,
        error_reason: str = "LLM_OFFLINE"
    ) -> VideoContextDoc:
        """
        Creates a structurally valid VideoContextDoc when LLM inference is unavailable.
        Extracts temporal chapters and anchors directly from segment bounds.
        NEVER uses source_filename as actual_topic or central_question.
        """
        first_text = segments[0].get("transcript", segments[0].get("text", "")) if segments else ""
        first_end = segments[0].get("end_time", segments[0].get("end", 5.0)) if segments else 5.0

        # Construct 3 basic chronological chapters
        chapters = []
        if segments:
            step = max(1, len(segments) // 3)
            seg_c1 = segments[0]
            seg_c1_end = segments[min(step, len(segments) - 1)]
            chapters.append(ChapterMarker(
                index=1,
                title="Introdução e Abertura",
                start_time=seg_c1.get("start_time", seg_c1.get("start", 0.0)),
                end_time=seg_c1_end.get("end_time", seg_c1_end.get("end", 10.0)),
                role="INTRO",
                evidence_segment_ids=[seg_c1.get("id", 1)]
            ))
            if len(segments) > step:
                seg_c2 = segments[step]
                seg_c2_end = segments[min(step * 2, len(segments) - 1)]
                chapters.append(ChapterMarker(
                    index=2,
                    title="Desenvolvimento",
                    start_time=seg_c2.get("start_time", seg_c2.get("start", 10.0)),
                    end_time=seg_c2_end.get("end_time", seg_c2_end.get("end", 20.0)),
                    role="DEEP_DIVE",
                    evidence_segment_ids=[seg_c2.get("id", 2)]
                ))
            if len(segments) > step * 2:
                seg_c3 = segments[step * 2]
                seg_c3_end = segments[-1]
                chapters.append(ChapterMarker(
                    index=3,
                    title="Conclusão",
                    start_time=seg_c3.get("start_time", seg_c3.get("start", 20.0)),
                    end_time=seg_c3_end.get("end_time", seg_c3_end.get("end", total_duration)),
                    role="CONCLUSION",
                    evidence_segment_ids=[seg_c3.get("id", 3)]
                ))

        thesis_evidence = TemporalEvidence(
            start_time=0.0,
            end_time=min(30.0, total_duration),
            evidence_segment_ids=[1] if segments else [],
            quote=first_text[:120],
            confidence=0.50
        )

        gen_id = f"gen_ctx_{provenance.generated_at.replace(':', '').replace('-', '')}_{provenance.transcript_hash[:8]}"
        rec = GenerationRecord(
            generation_id=gen_id,
            engine_name="VideoBrain",
            engine_version="1.0.0",
            provider=provenance.provider,
            model=provenance.model,
            provider_available=False,
            prompt_version=provenance.prompt_version,
            prompt_hash=provenance.input_hash,
            input_transcript_hash=provenance.transcript_hash,
            persona_hash=provenance.persona_hash,
            started_at=provenance.generated_at,
            completed_at=datetime.now(timezone.utc).isoformat(),
            raw_model_response_hash=None,
            generation_mode=GenerationMode.DETERMINISTIC_FALLBACK
        )

        return VideoContextDoc(
            provenance=provenance,
            context_quality="FALLBACK",
            error_reason=error_reason,
            generation_record=rec,
            actual_topic="Tema pendente de validação LLM",
            central_question="Pergunta investigativa pendente de validação LLM",
            main_thesis=ThesisAssertion(
                text=f"O vídeo apresenta o argumento inicial: '{first_text[:160]}'" if first_text else "O vídeo investiga os temas apresentados no relato.",
                evidence=thesis_evidence,
                thesis_type="SPEAKER_ARGUMENT",
                thesis_verification_status="UNVERIFIED"
            ),
            counter_thesis=None,
            summary_concise=first_text[:250] if first_text else "Resumo pendente de análise.",
            summary_detailed=f"Análise estrutural preliminar baseada em {len(segments)} segmentos de fala (Modo Fallback: {error_reason}).",
            tone="Neutro / Pendente",
            chapters=chapters,
            entities=[],
            claims=[],
            examples=[],
            analogies=[],
            jokes_and_punchlines=[],
            tangents=[],
            potential_hooks=[thesis_evidence]
        )

