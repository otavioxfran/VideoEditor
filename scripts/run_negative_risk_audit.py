import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import random
import logging
from typing import List, Dict, Any

from video_editor.risk.engine import RiskEngineV2
from video_editor.risk.candidate_filter import RiskCandidateFilter
from video_editor.brain.schema import VideoContextDoc
from video_editor.grounding.schema import ClaimItem, VerificationStatus
from video_editor.analyzer.base import SegmentCategory, RiskLevel, Flag
from video_editor.evaluation.risk_gold_dataset import get_risk_gold_dataset
from video_editor.evaluation.metrics import compute_risk_metrics

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("NegativeRiskAudit")

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    job_id = "2026-09-26_21-22-22_2026-10-01_000634"
    job_dir = Path("jobs") / job_id

    # 1. Load decisions
    decisions_path = job_dir / "analysis" / "decisions.json"
    with open(decisions_path, "r", encoding="utf-8") as f:
        ddata = json.load(f)
    segments = ddata.get("segments", [])

    # 2. Load VideoBrain context
    context_path = job_dir / "analysis" / "video_context.json"
    vcontext = None
    if context_path.exists():
        with open(context_path, "r", encoding="utf-8") as f:
            vcontext = VideoContextDoc.model_validate_json(f.read())

    # 3. Load Audited Claims Ledger
    claims_path = job_dir / "analysis" / "claims.json"
    claims = []
    if claims_path.exists():
        with open(claims_path, "r", encoding="utf-8") as f:
            cdata = json.load(f)
            claims = [ClaimItem.model_validate(c) for c in cdata.get("claims", [])]

    engine = RiskEngineV2()
    filter_mod = RiskCandidateFilter()

    # Run V2 across all segments
    raw_segs = [
        {"id": s["id"], "start_time": s["start_time"], "end_time": s["end_time"], "transcript": s["transcript"]}
        for s in segments
    ]
    all_flags = engine.analyze_all_segments(raw_segs, video_context=vcontext, claims=claims)
    flags_by_seg: Dict[int, List[Flag]] = {}
    for f in all_flags:
        flags_by_seg.setdefault(f.segment_id, []).append(f)

    print("\n" + "=" * 115)
    print(f"🔍 AUDITORIA NEGATIVA & VALIDACÃO DE FALSOS NEGATIVOS - RISK ENGINE V2")
    print(f"Job: {job_id} | Total Segmentos: {len(segments)}")
    print("=" * 115)

    # -------------------------------------------------------------------------
    # PARTE A: LISTAR TODOS OS FLAGS V2
    # -------------------------------------------------------------------------
    print(f"\n[PARTE A] LISTA COMPLETA DE FLAGS PRODUZIDOS PELO RISK ENGINE V2 ({len(all_flags)} flags em {len(flags_by_seg)} segmentos):")
    print("-" * 115)
    for sid, flist in sorted(flags_by_seg.items()):
        s_obj = next(s for s in segments if s["id"] == sid)
        t_preview = s_obj["transcript"][:70] + ("..." if len(s_obj["transcript"]) > 70 else "")
        print(f"• Seg #{sid:<3} [{s_obj['start_time']:>6.2f}s - {s_obj['end_time']:>6.2f}s]: \"{t_preview}\"")
        for f in flist:
            amb = f" [AMBIGUIDADE: {f.ambiguity_status}]" if f.ambiguity_status and f.ambiguity_status != "CLEAR" else ""
            print(f"    ↳ {f.category.value}:{f.risk_level.value}{amb} -> {f.reason}")

    # -------------------------------------------------------------------------
    # PARTE B: AMOSTRAR ALEATORIAMENTE 20 SEGMENTOS SEM FLAG
    # -------------------------------------------------------------------------
    segs_without_flags = [s for s in segments if s["id"] not in flags_by_seg]
    random.seed(42)  # Deterministic seed for audit reproducibility
    sampled_clean = random.sample(segs_without_flags, min(20, len(segs_without_flags)))

    print(f"\n[PARTE B] AMOSTRAGEM ALEATÓRIA DE 20 SEGMENTOS NÃO FLAGRADOS (Total não flagrados: {len(segs_without_flags)}):")
    print("-" * 115)
    clean_false_negatives = []
    for s in sampled_clean:
        txt = s["transcript"]
        # Audit criteria for suspicious missed risk
        suspicious = any(w in txt.lower() for w in ["golpe", "crime", "fraude", "ponzi", "roubo", "esquema", "desvio", "corrupção"])
        status_note = "⚠️ SUSPEITO (Possível Falso Negativo)" if suspicious else "✅ CORRETO (Sem Risco)"
        if suspicious:
            clean_false_negatives.append(s)
        print(f"• Seg #{s['id']:<3} [{s['start_time']:>6.2f}s - {s['end_time']:>6.2f}s] {status_note}")
        print(f"    Texto: \"{txt}\"")

    # -------------------------------------------------------------------------
    # PARTE C: REVISAR SEGMENTOS COM ENTIDADE REAL + LINGUAGEM PREJUDICIAL
    # -------------------------------------------------------------------------
    print(f"\n[PARTE C] AUDITORIA DE COBERTURA: ENTIDADE REAL + LINGUAGEM SENSÍVEL/PREJUDICIAL:")
    print("-" * 115)
    entity_keywords = ["vorcaro", "vor caro", "master", "fgc", "brb", "folha", "banco central"]
    prejudicial_keywords = ["quebrou", "golpe", "crime", "criminoso", "esquema", "ponzi", "merda", "laranja", "gastou", "desviou", "fraude", "perdeu"]

    entity_prejudicial_segs = []
    for s in segments:
        txt_l = s["transcript"].lower()
        has_ent = any(e in txt_l for e in entity_keywords)
        has_prej = any(p in txt_l for p in prejudicial_keywords)
        if has_ent and has_prej:
            entity_prejudicial_segs.append(s)

    missed_prejudicial = []
    for s in entity_prejudicial_segs:
        fls = flags_by_seg.get(s["id"], [])
        fl_desc = ", ".join(f"{f.category.value}:{f.risk_level.value}" for f in fls) if fls else "NENHUM FLAG"
        is_missed = len(fls) == 0
        if is_missed:
            missed_prejudicial.append(s)
        icon = "🚨 FALSO NEGATIVO?" if is_missed else "✅ COBERTO"
        print(f"• Seg #{s['id']:<3} [{s['start_time']:>6.2f}s - {s['end_time']:>6.2f}s] {icon} | Flags: {fl_desc}")
        print(f"    Texto: \"{s['transcript']}\"")

    # -------------------------------------------------------------------------
    # PARTE D: REVISAR CLAIMLEDGER ITEMS COM SOURCE_REQUIRED=TRUE E NÃO SUPORTADOS
    # -------------------------------------------------------------------------
    print(f"\n[PARTE D] AUDITORIA DE CLAIMS REQUERENDO FONTE COM STATUS NÃO SUPORTADO ({len(claims)} claims auditados):")
    print("-" * 115)
    unsupported_claims = [
        c for c in claims
        if c.source_required and c.verification_status in [
            VerificationStatus.UNVERIFIED,
            VerificationStatus.NOT_ENOUGH_EVIDENCE,
            VerificationStatus.CONTRADICTED,
            VerificationStatus.DISPUTED
        ]
    ]

    for c in unsupported_claims:
        # Check which segments were mapped or flagged for this claim
        mapped_segs = [
            sid for sid, flist in flags_by_seg.items()
            if any(f.claim_id == c.id or f.category in [SegmentCategory.FACT_CHECK, SegmentCategory.LEGAL_REVIEW] for f in flist)
            and any(abs(f.start_time - c.start_time) <= 15.0 or (f.start_time <= c.end_time + 4.0 and f.end_time >= c.start_time - 4.0) for f in flist)
        ]
        status_icon = "✅ PROTEGIDO POR FLAG" if mapped_segs else "⚠️ NÃO VINCULADO"
        print(f"• Claim '{c.id}' [{c.verification_status.value}] ({c.start_time:.2f}s - {c.end_time:.2f}s): {status_icon}")
        print(f"    Texto: \"{c.text}\"")
        print(f"    Segmentos Flagrados Vinculados: {mapped_segs if mapped_segs else 'Nenhum'}")

    # -------------------------------------------------------------------------
    # PARTE E: REVISAR 10 CANDIDATOS REJEITADOS PELO CANDIDATE FILTER
    # -------------------------------------------------------------------------
    print(f"\n[PARTE E] AUDITORIA DE CANDIDATOS REJEITADOS PELO CANDIDATE_FILTER (Amostra de 10):")
    print("-" * 115)
    rejected_by_filter = [
        s for s in segments
        if not filter_mod.is_candidate(s, claims=claims, video_context=vcontext)
    ]
    random.seed(99)
    sampled_rejected = random.sample(rejected_by_filter, min(10, len(rejected_by_filter)))
    for s in sampled_rejected:
        print(f"• Seg #{s['id']:<3} [{s['start_time']:>6.2f}s - {s['end_time']:>6.2f}s] REJEITADO NO PRÉ-FILTRO")
        print(f"    Texto: \"{s['transcript']}\"")

    # -------------------------------------------------------------------------
    # PARTE F: MÉTRICAS HUMANAS (PRECISION / RECALL NO GOLD DATASET)
    # -------------------------------------------------------------------------
    print(f"\n[PARTE F] MÉTRICAS HUMANAS RIGOROSAS NO DATASET DE GROUND TRUTH:")
    print("-" * 115)
    gold_items = get_risk_gold_dataset()
    report = compute_risk_metrics(gold_items, flags_by_seg)

    print(f"  • Total de Casos Auditados no Gold Dataset: {report.total_segments}")
    print(f"  • LEGAL_REVIEW Precision:                   {report.legal_precision * 100:>6.2f}%")
    print(f"  • LEGAL_REVIEW Recall:                      {report.legal_recall * 100:>6.2f}%")
    print(f"  • FACT_CHECK Precision:                     {report.fact_check_precision * 100:>6.2f}%")
    print(f"  • FACT_CHECK Recall:                        {report.fact_check_recall * 100:>6.2f}%")
    print(f"  • MONETIZATION_REVIEW Precision:            {report.monetization_precision * 100:>6.2f}%")
    print(f"  • MONETIZATION_REVIEW Recall:               {report.monetization_recall * 100:>6.2f}%")
    print(f"  • Segmentos com Ambiguidade Explícita:       {report.ambiguous_count}")
    print("=" * 115 + "\n")

if __name__ == "__main__":
    main()
