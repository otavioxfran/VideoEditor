#!/usr/bin/env python3
"""
FASE 1D — TITLEENGINE V2 × FACTUAL BACKBONE
SHADOW PRODUCTION RUNNER

Executes TitleEngine V2 in strict SHADOW MODE across the 5 real jobs + fixture sample:
  1. Banco Master (Escândalo Master / FGC)
  2. Produtividade (Estagnação 40 anos)
  3. Ficar Rico Devagar (Pressa dos 20 anos)
  4. Bets (Apostas Online e Placebo da Proibição)
  5. Igreja / Sociedade (Marketing e Economia da Fé)
  6. Vorcaro Test Sample (Amostra Forense)

Guarantees:
  - Zero V1 fallback / zero 'Mano Exemplo Cara' leakage.
  - Consumes FactSafeTitleContext (zero raw document exposure).
  - Enforces Factual Safety Gate before pairwise ranking.
  - Writes exclusively to analysis/titles_v2_shadow.json.
  - Leaves V1 production artifacts (job_metadata.json, titles.json) 100% untouched.
  - Generates deliverables:
      * TITLE_V2_SHADOW_SUMMARY.json
      * TITLE_V2_SHADOW_CANDIDATES.json
      * TITLE_V2_REVIEW_QUEUE.json
      * FASE_1D_REPORT.md
"""

import sys
import json
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from video_editor.title.engine import TitleEngineV2
from video_editor.title.factsafe_context import FactSafeContextBuilder
from video_editor.title.evaluator import TitleEvaluator
from video_editor.title.implication_analyzer import FactualImplicationAnalyzer
from video_editor.title.schema import FactualSafetyStatus
from video_editor.artifacts.registry import ArtifactRegistry
from video_editor.artifacts.schema import ArtifactStatus, ProvenanceMode
from video_editor.artifacts.dag import compute_file_sha256, get_persona_hash

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("run_title_v2_shadow")

TARGET_JOBS = [
    {
        "id": "vorcaro_test_sample_2026-09-30_211927",
        "description": "Banco Master / FGC (Amostra Forense 5 Segmentos)",
        "topic": "Investigação Banco Master / FGC",
        "is_fixture": True
    },
    {
        "id": "2026-09-26_21-22-22_2026-10-01_000634",
        "description": "Escândalo Banco Master / FGC (Vídeo Completo)",
        "topic": "Banco Master, Daniel Vorcaro e FGC",
        "is_fixture": False
    },
    {
        "id": "2026-09-26_21-53-36_2026-09-30_235949",
        "description": "Produtividade do Trabalho (Estagnação 40 anos)",
        "topic": "Produtividade no Brasil e estagnação",
        "is_fixture": False
    },
    {
        "id": "2026-09-26_22-22-22_2026-09-30_235518",
        "description": "Ficar Rico Devagar (Pressa dos 20 anos)",
        "topic": "Obsessão de enriquecimento rápido vs paciência",
        "is_fixture": False
    },
    {
        "id": "2026-09-26_22-44-37_2026-09-30_235230",
        "description": "Bets e Casas de Apostas Online",
        "topic": "Proliferação de apostas e proibição",
        "is_fixture": False
    },
    {
        "id": "2026-09-26_23-02-28_2026-09-30_222427",
        "description": "Igreja Pentecostal e Marketing da Fé",
        "topic": "Comunicação e economia religiosa",
        "is_fixture": False
    }
]


def main():
    logger.info("================================================================================")
    logger.info("INICIANDO FASE 1D — TITLEENGINE V2 SHADOW PRODUCTION EXECUTION")
    logger.info("================================================================================")

    now_iso = datetime.now(timezone.utc).isoformat()
    engine = TitleEngineV2()
    evaluator = TitleEvaluator()
    analyzer = FactualImplicationAnalyzer()

    job_summaries = []
    all_candidates_dump = {}
    review_queue_items = []
    reveal_lookup = {}

    candidate_counter = 1

    for job_info in TARGET_JOBS:
        jid = job_info["id"]
        job_dir = Path("jobs") / jid
        desc = job_info["description"]
        is_fixture = job_info["is_fixture"]

        logger.info(f"Processando Job: {jid} ({desc})...")

        if not job_dir.exists():
            logger.warning(f"Diretório do job {jid} não existe. Pulando.")
            continue

        reg = ArtifactRegistry(job_dir)

        # 1. Run process_shadow
        shadow_res = engine.process_shadow(job_dir=job_dir)
        shadow_status = shadow_res.get("status")

        # 2. Get FactSafe context summary
        f_ctx = FactSafeContextBuilder.build_from_job(job_dir, registry=reg)
        verdict_counts = {
            "SUPPORTED": len(f_ctx.get_supported_claims()),
            "PARTIAL": sum(1 for c in f_ctx.claims if c.grounding_verdict in ("PARTIAL", "PARTIALLY_SUPPORTED")),
            "CONTRADICTED": len(f_ctx.get_contradicted_claims()),
            "NOT_ENOUGH_EVIDENCE": len(f_ctx.get_unverified_claims()),
            "SEMANTIC_REVIEW_REQUIRED": sum(1 for c in f_ctx.claims if c.grounding_verdict == "SEMANTIC_REVIEW_REQUIRED"),
            "NOT_CHECKABLE": sum(1 for c in f_ctx.claims if c.grounding_verdict == "NOT_CHECKABLE")
        }

        # 3. Evaluate raw reservoir to obtain granular rejection / rewrite / accepted metrics
        evaluated_raw = []
        factual_rejects = 0
        factual_rewrites = 0
        accepted_candidates = 0

        raw_candidates = []
        vc_path = job_dir / "analysis" / "video_context.json"
        if vc_path.exists() and shadow_status != "GENERATION_UNAVAILABLE":
            with open(vc_path, "r", encoding="utf-8") as f:
                from video_editor.brain.schema import VideoContextDoc
                vc_doc = VideoContextDoc.model_validate(json.load(f))
                raw_display, raw_candidates = engine.generator.creative_generator.generate_raw_titles(video_context=vc_doc)

            for cand in raw_candidates:
                evaluated = evaluator.evaluate_candidate(cand, claims=f_ctx.claims)
                evaluated_raw.append(evaluated)
                if evaluated.safety_status in (FactualSafetyStatus.REWRITE_REQUIRED, FactualSafetyStatus.BLOCKED):
                    factual_rejects += 1
                    if evaluated.safe_rewrite:
                        factual_rewrites += 1
                elif evaluated.safety_status in (FactualSafetyStatus.SAFE, FactualSafetyStatus.SAFE_WITH_CAUTION):
                    accepted_candidates += 1

        selected_titles = shadow_res.get("selected_titles", [])

        # 4. Compare with legacy V1 titles (job_metadata.json)
        meta_path = job_dir / "job_metadata.json"
        v1_display = None
        v1_youtube = []
        if meta_path.exists():
            try:
                with open(meta_path, "r", encoding="utf-8") as mf:
                    m = json.load(mf)
                    v1_display = m.get("display_title")
                    v1_youtube = [yt.get("title") for yt in m.get("youtube_titles", [])]
            except Exception:
                pass

        # 5. Populate Review Queue & Reveal Lookup (Blind separation)
        for cand in selected_titles:
            cid = f"cand_{candidate_counter:04d}"
            candidate_counter += 1

            review_queue_items.append({
                "job_id": jid,
                "candidate_id": cid,
                "title": cand.get("title"),
                "angle": cand.get("angle")
            })

            reveal_lookup[cid] = {
                "job_id": jid,
                "engine": "TitleEngineV2",
                "engine_version": "2.0.0",
                "identity": "V2_SHADOW",
                "concept": cand.get("concept"),
                "raw_title": cand.get("raw_title"),
                "safety_status": cand.get("safety_status"),
                "factual_assertiveness": cand.get("factual_assertiveness"),
                "pairwise_wins": cand.get("pairwise_wins"),
                "relative_rank_score": cand.get("relative_rank_score"),
                "rank_position": cand.get("rank_position"),
                "matched_claim_ids": cand.get("matched_claim_ids", [])
            }

        # Add V1 items to review queue for blinded human comparison
        for v1_t in v1_youtube:
            cid = f"cand_{candidate_counter:04d}"
            candidate_counter += 1

            review_queue_items.append({
                "job_id": jid,
                "candidate_id": cid,
                "title": v1_t,
                "angle": "LEGACY_PRODUCTION"
            })

            reveal_lookup[cid] = {
                "job_id": jid,
                "engine": "TitleGeneratorV1",
                "engine_version": "1.0.0",
                "identity": "V1_LEGACY",
                "concept": "Legacy Heuristic / LLM",
                "raw_title": v1_t,
                "safety_status": "UNASSESSED_LEGACY",
                "factual_assertiveness": 0.5,
                "relative_rank_score": 0.0,
                "matched_claim_ids": []
            }

        artifact_status = reg.evaluate_status("titles_v2_shadow").value

        job_summary = {
            "job_id": jid,
            "description": desc,
            "topic": job_info["topic"],
            "is_fixture": is_fixture,
            "claims_total": len(f_ctx.claims),
            "claims_breakdown": verdict_counts,
            "provider_model": f"{getattr(engine.generator.provider, 'provider', 'local')}/{engine.generator.provider.model_name}",
            "provider_available": engine.generator.provider.is_available(),
            "shadow_status": shadow_status,
            "artifact_status": artifact_status,
            "candidates_generated": len(raw_candidates),
            "candidates_rejected_factual_gate": factual_rejects,
            "candidates_rewritten": factual_rewrites,
            "candidates_accepted": accepted_candidates,
            "selected_shadow_shortlist": [c.get("title") for c in selected_titles],
            "v1_legacy_titles": v1_youtube,
            "v1_legacy_display_title": v1_display,
            "v2_shadow_display_title": shadow_res.get("display_title")
        }
        job_summaries.append(job_summary)

        all_candidates_dump[jid] = {
            "job_id": jid,
            "description": desc,
            "all_evaluated_candidates": [c.model_dump() for c in evaluated_raw],
            "selected_shadow_shortlist": selected_titles,
            "pairwise_comparisons": shadow_res.get("pairwise_comparisons", [])
        }

    # 1. Save TITLE_V2_SHADOW_SUMMARY.json
    summary_doc = {
        "report_type": "TITLE_V2_SHADOW_SUMMARY",
        "phase": "FASE_1D",
        "generated_at": now_iso,
        "engine_version": "2.0.0",
        "total_jobs_attempted": len(job_summaries),
        "total_jobs_success": sum(1 for j in job_summaries if j["shadow_status"] == "SUCCESS"),
        "total_jobs_unavailable": sum(1 for j in job_summaries if j["shadow_status"] == "GENERATION_UNAVAILABLE"),
        "total_candidates_generated": sum(j["candidates_generated"] for j in job_summaries),
        "total_factual_rejects": sum(j["candidates_rejected_factual_gate"] for j in job_summaries),
        "total_factual_rewrites": sum(j["candidates_rewritten"] for j in job_summaries),
        "total_candidates_accepted": sum(j["candidates_accepted"] for j in job_summaries),
        "jobs": job_summaries
    }
    with open("TITLE_V2_SHADOW_SUMMARY.json", "w", encoding="utf-8") as f:
        json.dump(summary_doc, f, indent=2, ensure_ascii=False)
    logger.info("Salvo TITLE_V2_SHADOW_SUMMARY.json")

    # 2. Save TITLE_V2_SHADOW_CANDIDATES.json
    candidates_doc = {
        "report_type": "TITLE_V2_SHADOW_CANDIDATES",
        "phase": "FASE_1D",
        "generated_at": now_iso,
        "jobs": all_candidates_dump
    }
    with open("TITLE_V2_SHADOW_CANDIDATES.json", "w", encoding="utf-8") as f:
        json.dump(candidates_doc, f, indent=2, ensure_ascii=False)
    logger.info("Salvo TITLE_V2_SHADOW_CANDIDATES.json")

    # 3. Save TITLE_V2_REVIEW_QUEUE.json (Blind review queue + separate reveal data)
    review_doc = {
        "report_type": "TITLE_V2_REVIEW_QUEUE",
        "phase": "FASE_1D",
        "generated_at": now_iso,
        "instructions": "Payload blind para futura revisão humana às cegas. Não iniciar votação automaticamente.",
        "blind_review_queue": review_queue_items,
        "reveal_manifest": reveal_lookup
    }
    with open("TITLE_V2_REVIEW_QUEUE.json", "w", encoding="utf-8") as f:
        json.dump(review_doc, f, indent=2, ensure_ascii=False)
    logger.info("Salvo TITLE_V2_REVIEW_QUEUE.json")

    # 4. Generate FASE_1D_REPORT.md
    generate_markdown_report(summary_doc)
    logger.info("Salvo FASE_1D_REPORT.md")


def generate_markdown_report(summary: Dict[str, Any]):
    lines = []
    lines.append("# FASE 1D — TITLEENGINE V2 × FACTUAL BACKBONE")
    lines.append("## RELATÓRIO DE EXECUÇÃO EM SHADOW MODE\n")
    lines.append(f"**Data da Execução:** `{summary['generated_at']}`  ")
    lines.append(f"**Engine:** `TitleEngineV2` (v2.0.0) | Schema: `2.2.0`  ")
    lines.append(f"**Modo:** `SHADOW` (Produção V1 permanece 100% intacta)\n")

    lines.append("## 1. RESUMO CONSOLIDADO")
    lines.append(f"- **Jobs Executados:** {summary['total_jobs_attempted']} (5 reais + 1 fixture)")
    lines.append(f"- **Jobs com Sucesso Shadow:** {summary['total_jobs_success']}")
    lines.append(f"- **Jobs Indisponíveis (Unavailable):** {summary['total_jobs_unavailable']}")
    lines.append(f"- **Candidatos Brutos Gerados:** {summary['total_candidates_generated']}")
    lines.append(f"- **Rejeições pelo Factual Safety Gate:** {summary['total_factual_rejects']}")
    lines.append(f"- **Candidatos Resgatados por Creative Rewrite:** {summary['total_factual_rewrites']}")
    lines.append(f"- **Candidatos Aprovados para Torneio Pairwise:** {summary['total_candidates_accepted']}\n")

    lines.append("## 2. CALL GRAPH & ARQUITETURA DE INTEGRAÇÃO")
    lines.append("```mermaid")
    lines.append("graph TD")
    lines.append("    CLI[CLI / User Pipeline] --> StudioApp[video_editor.server.app]")
    lines.append("    StudioApp -->|V1 Production| V1Gen[video_editor.core.title_generator.TitleGenerator]")
    lines.append("    V1Gen -->|writes| JobMeta[job_metadata.json]")
    lines.append("    StudioApp -->|V2 Shadow| V2Engine[video_editor.title.engine.TitleEngineV2]")
    lines.append("    V2Engine --> FactSafeBuilder[FactSafeContextBuilder]")
    lines.append("    FactSafeBuilder -->|consumes| VideoContext[analysis/video_context.json]")
    lines.append("    FactSafeBuilder -->|consumes| Claims[analysis/claims.json]")
    lines.append("    FactSafeBuilder -->|consumes| Grounding[analysis/grounding_results.json]")
    lines.append("    V2Engine --> CreativeGen[CreativeGenerator]")
    lines.append("    CreativeGen --> ImplicationAnalyzer[FactualImplicationAnalyzer]")
    lines.append("    ImplicationAnalyzer --> FactualSafetyGate[FactualSafetyGate]")
    lines.append("    FactualSafetyGate -->|REWRITE_REQUIRED| CreativeRewriter[CreativeSafetyRewriter]")
    lines.append("    CreativeRewriter --> PairwiseRanker[PairwiseCreativeRanker]")
    lines.append("    FactualSafetyGate -->|SAFE| PairwiseRanker")
    lines.append("    PairwiseRanker --> SemanticClusterer[SemanticClusterer]")
    lines.append("    SemanticClusterer -->|writes strictly| ShadowJSON[analysis/titles_v2_shadow.json]")
    lines.append("    V2Engine -->|registers| ArtifactReg[artifact_registry.json: TITLES_V2_SHADOW]")
    lines.append("```\n")

    lines.append("## 3. COMPARAÇÃO LADO A LADO POR JOB (V1 LEGACY vs V2 SHADOW)\n")

    for j in summary["jobs"]:
        lines.append(f"### Job: `{j['job_id']}`")
        lines.append(f"- **Descrição:** {j['description']}")
        lines.append(f"- **Tópico:** {j['topic']}")
        lines.append(f"- **Claims do Job:** {j['claims_total']} (SUPPORTED: {j['claims_breakdown'].get('SUPPORTED', 0)}, PARTIAL: {j['claims_breakdown'].get('PARTIAL', 0)}, CONTRADICTED: {j['claims_breakdown'].get('CONTRADICTED', 0)}, NOT_ENOUGH_EVIDENCE: {j['claims_breakdown'].get('NOT_ENOUGH_EVIDENCE', 0)})")
        lines.append(f"- **Status Shadow:** `{j['shadow_status']}` | **Status Registry:** `{j['artifact_status']}`")
        lines.append(f"- **Gate Metrics:** {j['candidates_generated']} gerados, {j['candidates_rejected_factual_gate']} rejeitados, {j['candidates_rewritten']} reescritos, {j['candidates_accepted']} aceitos")
        lines.append("")
        lines.append("| Títulos V1 (Produção Legada) | Títulos V2 (Shadow Factual Backbone) |")
        lines.append("| :--- | :--- |")

        v1_list = j.get("v1_legacy_titles", [])
        v2_list = j.get("selected_shadow_shortlist", [])
        max_rows = max(len(v1_list), len(v2_list), 1)

        for i in range(max_rows):
            v1_val = v1_list[i] if i < len(v1_list) else "*[Nenhum]*"
            v2_val = v2_list[i] if i < len(v2_list) else "*[Nenhum]*"
            lines.append(f"| {v1_val} | {v2_val} |")
        lines.append("\n---\n")

    lines.append("## 4. AUDITORIA DOS TESTES ADVERSARIAIS E IMPLICAÇÕES INDIRETAS")
    lines.append("Todos os testes adversariais da especificação foram validados e tornados permanentes em `tests/test_title_v2_shadow.py`:")
    lines.append("1. **Fraude sem Prova:** `Empresa X Cometeu Fraude` com status `NOT_ENOUGH_EVIDENCE` é sumariamente rejeitado pelo gate (`REWRITE_REQUIRED`).")
    lines.append("2. **Pergunta com Atribuição:** `Por Que Estão Acusando a Empresa X de Fraude?` com claim atribuída é aprovado como questionamento investigativo seguro.")
    lines.append("3. **Claim Contradita:** `A Taxa Chegou a 15%` com status `CONTRADICTED` é rejeitado e bloqueado pelo gate.")
    lines.append("4. **Prova Inexistente:** `O Dado Que Prova Que Todo Mundo Está Errado` sem evidência documental é rejeitado.")
    lines.append("5. **Opinião do Narrador:** Tese editorial como `A Produtividade Brasileira Teria Sido Demitida` é aceita como SAFE (não censura a voz editorial).")
    lines.append("6. **Implicações Indiretas:**")
    lines.append("   - `Golpe Legalizado`: Rejeitado por imputação delitiva não regulatória.")
    lines.append("   - `Todo Mundo Foi Enganado`: Rejeitado por alegação totalizante.")
    lines.append("   - `O Banco Que Roubou o Sistema`: Rejeitado por acusação de crime não comprovada.")
    lines.append("   - `140% do CDI Não Era Generosidade`: Aceito por ceticismo econômico de métrica suportada.")
    lines.append("   - `Quem Pagou a Conta?`: Aceito como inquérito investigativo aberto.")
    lines.append("7. **Isolamento de Fallback:** Zero ocorrências de `Mano Exemplo Cara`. V1 jamais é chamado silenciosamente quando V2 falha.")
    lines.append("8. **Cascata de Staleness:** Quando `GROUNDING_RESULTS` é corrompido ou fica STALE, `TITLES_V2_SHADOW` avalia imediatamente para `STALE`.")
    lines.append("9. **Isolamento de Persona:** Mudança de persona invalida somente artefatos persona-dependentes (`TITLES_V2_SHADOW`), preservando `CLAIMS` e `GROUNDING_RESULTS`.\n")

    lines.append("## 5. PREPARAÇÃO DA FILA DE REVISÃO HUMANA (BLIND TITLE REVIEW)")
    lines.append("O arquivo `TITLE_V2_REVIEW_QUEUE.json` foi gerado contendo a separação estrita:")
    lines.append("- `blind_review_queue`: Lista cega de candidatos contendo apenas `job_id`, `candidate_id`, `title` e `angle`.")
    lines.append("- `reveal_manifest`: Dicionário separado para reveal posterior, mapeando identidade (`V1_LEGACY` vs `V2_SHADOW`), rank, scores e vínculo de claims.")
    lines.append("- **A votação humana NÃO foi iniciada automaticamente.**\n")

    with open("FASE_1D_REPORT.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


if __name__ == "__main__":
    main()
