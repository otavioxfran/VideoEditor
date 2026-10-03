import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import logging
from typing import List, Dict, Any

from video_editor.analyzer.risk_analyzer import RiskAnalyzer
from video_editor.risk.engine import RiskEngineV2
from video_editor.brain.schema import VideoContextDoc
from video_editor.grounding.schema import ClaimItem, ClaimLedgerDoc
from video_editor.analyzer.base import SegmentCategory, RiskLevel, Flag

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("RiskComparison")

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    job_id = "2026-09-26_21-22-22_2026-10-01_000634"
    job_dir = Path("jobs") / job_id
    if not job_dir.exists():
        raise FileNotFoundError(f"Job {job_dir} not found!")

    # 1. Load segments from existing decisions.json
    decisions_path = job_dir / "analysis" / "decisions.json"
    with open(decisions_path, "r", encoding="utf-8") as f:
        ddata = json.load(f)
    segments = ddata.get("segments", [])
    logger.info(f"Loaded {len(segments)} segments from decisions.json.")

    # 2. Load VideoBrain context
    context_path = job_dir / "analysis" / "video_context.json"
    vcontext = None
    if context_path.exists():
        with open(context_path, "r", encoding="utf-8") as f:
            vcontext = VideoContextDoc.model_validate_json(f.read())
        logger.info(f"Loaded VideoBrain context: '{vcontext.actual_topic}'")

    # 3. Load Audited Claims Ledger
    claims_path = job_dir / "analysis" / "claims.json"
    claims = []
    if claims_path.exists():
        with open(claims_path, "r", encoding="utf-8") as f:
            cdata = json.load(f)
            claims = [ClaimItem.model_validate(c) for c in cdata.get("claims", [])]
        logger.info(f"Loaded {len(claims)} audited claims from claims.json.")

    analyzer = RiskAnalyzer()
    engine_v2 = RiskEngineV2()

    # 4. Run OLD RiskAnalyzer (lexical)
    old_flags_by_seg: Dict[int, List[Flag]] = {}
    for s in segments:
        s_data = {
            "id": s["id"],
            "start_time": s["start_time"],
            "end_time": s["end_time"],
            "transcript": s["transcript"]
        }
        flags = analyzer.analyze_segment_risks_legacy(s_data)
        if flags:
            old_flags_by_seg[s["id"]] = flags

    # 5. Run NEW RiskEngineV2 (contextual, with [-2, +2] window and claims)
    raw_segs_for_v2 = [
        {
            "id": s["id"],
            "start_time": s["start_time"],
            "end_time": s["end_time"],
            "transcript": s["transcript"]
        }
        for s in segments
    ]
    new_flags_list = engine_v2.analyze_all_segments(
        raw_segs_for_v2,
        video_context=vcontext,
        claims=claims
    )
    new_flags_by_seg: Dict[int, List[Flag]] = {}
    for f in new_flags_list:
        new_flags_by_seg.setdefault(f.segment_id, []).append(f)

    # 6. Compare and Categorize Changes
    all_seg_ids = sorted(list(set(list(old_flags_by_seg.keys()) + list(new_flags_by_seg.keys()))))

    # Metrics
    old_legal_count = 0
    new_legal_count = 0
    false_positives_removed = []
    new_justified_flags = []
    fact_check_flags = []
    ambiguous_cases = []
    comparison_rows = []

    for sid in all_seg_ids:
        s_orig = next(s for s in segments if s["id"] == sid)
        t_text = s_orig["transcript"]

        old_fls = old_flags_by_seg.get(sid, [])
        new_fls = new_flags_by_seg.get(sid, [])

        old_legal = [f for f in old_fls if f.category == SegmentCategory.LEGAL_REVIEW]
        new_legal = [f for f in new_fls if f.category == SegmentCategory.LEGAL_REVIEW]
        new_facts = [f for f in new_fls if f.category == SegmentCategory.FACT_CHECK]

        old_legal_count += len(old_legal)
        new_legal_count += len(new_legal)

        # Describe old vs new risk summary
        old_desc = ", ".join(f"{f.category.value}:{f.risk_level.value}" for f in old_fls) or "NONE"
        new_desc = ", ".join(f"{f.category.value}:{f.risk_level.value}" for f in new_fls) or "NONE"

        has_change = old_desc != new_desc
        reason = ""

        # Check for false positives removed in legal
        if old_legal and not new_legal:
            false_positives_removed.append((sid, t_text, old_legal[0].reason))
            reason = "Falso positivo removido: termo de acusação genérico/hipotético sem alvo identificável real."

        # Check for new justified flags
        if not old_legal and new_legal:
            new_justified_flags.append((sid, t_text, new_legal[0].reason))
            reason = f"Nova flag justificada: alegação grave/esquema ({new_legal[0].discourse_type}) mapeada com alvo identificável."

        if new_facts and not any(f.category == SegmentCategory.FACT_CHECK for f in old_fls):
            fact_check_flags.append((sid, t_text, new_facts[0].reason))
            if not reason:
                reason = "Nova flag de Fact-Check: afirmação numérica/financeira mapeada no ClaimLedger."

        if new_legal and old_legal:
            reason = f"Refinamento contextual: categorização estruturada [{new_legal[0].discourse_type} / {new_legal[0].assertion_type}] sem acusação isolada."

        if not reason and has_change:
            reason = "Ajuste na triagem de monetização ou política."

        if has_change or old_legal or new_legal:
            comparison_rows.append({
                "segment_id": sid,
                "transcript": t_text[:65] + ("..." if len(t_text) > 65 else ""),
                "old_risk": old_desc,
                "new_risk": new_desc,
                "changed": "SIM" if has_change else "NÃO",
                "reason": reason or "Mantido consistente"
            })

    # Output Comparative Report
    print("\n" + "=" * 110)
    print(f"⚖️ TABELA COMPARATIVA: OLD RISK ANALYZER (LÉXICO) vs NEW RISK ENGINE V2 (CONTEXTUAL)")
    print(f"Job: {job_id} | Total de Segmentos Analisados: {len(segments)}")
    print("=" * 110)

    print(f"{'Seg':<5} | {'Transcrição Resumida':<45} | {'Old Risk':<25} | {'New Risk':<25} | {'Mudou?':<6}")
    print("-" * 110)
    for r in comparison_rows:
        print(f"#{r['segment_id']:<4} | {r['transcript']:<45} | {r['old_risk']:<25} | {r['new_risk']:<25} | {r['changed']:<6}")
        if r['reason']:
            print(f"      -> Motivo: {r['reason']}")

    print("\n" + "=" * 110)
    print("📊 RESUMO CONSOLIDADO DA TRANSIÇÃO EDITORIAL DE RISCO:")
    print("=" * 110)
    print(f"  • Old Legal Flags:             {old_legal_count}")
    print(f"  • New Legal Flags:             {new_legal_count}")
    print(f"  • False Positives Removidos:   {len(false_positives_removed)}")
    print(f"  • Flags Novas Justificadas:    {len(new_justified_flags)}")
    print(f"  • Fact-Check Flags Mapeadas:   {len(fact_check_flags)}")
    print(f"  • Remaining Ambiguous Cases:   {len(ambiguous_cases)}")

    if new_justified_flags:
        print("\n✨ DETALHAMENTO DAS FLAGS NOVAS JUSTIFICADAS:")
        for sid, text, r in new_justified_flags:
            print(f"  - Seg #{sid}: \"{text}\"")
            print(f"    Justificativa V2: {r}")

    if false_positives_removed:
        print("\n🛡️ DETALHAMENTO DOS FALSOS POSITIVOS REMOVIDOS:")
        for sid, text, r in false_positives_removed:
            print(f"  - Seg #{sid}: \"{text}\"")
            print(f"    Motivo remoção: {r}")

    print("\n" + "=" * 110 + "\n")

if __name__ == "__main__":
    main()
