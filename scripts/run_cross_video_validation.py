"""
Cross-Video Shadow Validation Runner for RiskEngineV2.
Runs RiskEngineV2 strictly in SHADOW MODE across all holdout jobs:
- 2026-09-26_21-53-36_2026-09-30_235949 (Politics / PT / Bolsonaro / Lula / Extremism)
- 2026-09-26_22-22-22_2026-09-30_235518 (Finances / Ficar Rico Devagar / Youth)
- 2026-09-26_22-44-37_2026-09-30_235230 (Bets / Gambling / Regulation / Placebo)
- 2026-09-26_23-02-28_2026-09-30_222427 (Religion / Church Marketing / Brazil)
- 2026-09-26_23-13-07_2026-09-30_234813 (Society / Distrust / Roof / Services)

Generates:
1. <job_dir>/analysis/risk_v2_shadow.json
2. <job_dir>/analysis/risk_v2_review_sheet.json
Does NOT modify decisions.json or alter any RiskEngineV2 rules.
"""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import json
import random
from typing import Dict, Any, List
from video_editor.risk.engine import RiskEngineV2
from video_editor.risk.schema import AmbiguityStatus

HOLDOUT_JOBS = [
    {
        "id": "2026-09-26_21-53-36_2026-09-30_235949",
        "title": "Política, Polarização e Extremismo (PT, Direita, Fascismo)",
        "source": "2026-09-26 21-53-36.mp4"
    },
    {
        "id": "2026-09-26_22-22-22_2026-09-30_235518",
        "title": "Ficar Rico Devagar e Expectativas Financeiras de Jovens",
        "source": "2026-09-26 22-22-22.mp4"
    },
    {
        "id": "2026-09-26_22-44-37_2026-09-30_235230",
        "title": "Regulação de Bets, Apostas Online e Placebo",
        "source": "2026-09-26 22-44-37.mp4"
    },
    {
        "id": "2026-09-26_23-02-28_2026-09-30_222427",
        "title": "Igreja e Estratégia de Marketing Religioso no Brasil",
        "source": "2026-09-26 23-02-28.mp4"
    },
    {
        "id": "2026-09-26_23-13-07_2026-09-30_234813",
        "title": "Cultura de Desconfiança e Prestação de Serviços (Telhado)",
        "source": "2026-09-26 23-13-07.mp4"
    }
]

def run_shadow_validation():
    # Use deterministic random seed for repeatable sampling in review sheet
    random.seed(42)
    engine = RiskEngineV2()

    summary_results = []

    print("=" * 80)
    print("BLIND CROSS-VIDEO VALIDATION — SHADOW MODE (RISK ENGINE V2)")
    print("Zero alterations to rules, keywords, or thresholds.")
    print("=" * 80)

    for job_info in HOLDOUT_JOBS:
        job_id = job_info["id"]
        job_dir = os.path.join("jobs", job_id)
        decisions_path = os.path.join(job_dir, "analysis", "decisions.json")

        if not os.path.exists(decisions_path):
            print(f"[!] Erro: decisions.json não encontrado em {job_dir}")
            continue

        with open(decisions_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        segments = data.get("segments", [])
        total_segments = len(segments)
        n = total_segments

        # Track assessments and flags
        flags_by_category = {
            "LEGAL_REVIEW": 0,
            "FACT_CHECK": 0,
            "MONETIZATION_REVIEW": 0,
            "PRIVACY_REVIEW": 0,
            "COPYRIGHT_REVIEW": 0
        }
        ambiguity_counts = {
            "UNCERTAIN": 0,
            "NEEDS_CONTEXT": 0,
            "ENTITY_AMBIGUOUS": 0,
            "CLAIM_MAPPING_AMBIGUOUS": 0
        }

        all_shadow_flags = []
        flagged_segments_map = {}
        unflagged_segments = []
        rejected_candidates = []
        real_entity_with_sensitive_lang = []

        # Potentially damaging / sensitive cues for category F audit
        sensitive_cues = [
            "golpe", "fraude", "ladrão", "ladrao", "roubo", "corrupção", "corrupcao",
            "fascista", "comunista", "nazista", "comuna", "esquema", "safado", "crime",
            "criminoso", "picareta", "pilantra", "charlatão", "mentiroso"
        ]

        for i, seg in enumerate(segments):
            seg_text = seg.get("transcript", "")
            seg_id = seg.get("id", i + 1)
            lower_text = seg_text.lower()

            # 1. Candidate check
            is_cand = engine.candidate_filter.is_candidate(seg, claims=None, video_context=None)
            if not is_cand:
                rejected_candidates.append(seg)
                unflagged_segments.append(seg)

                # Check category F even if rejected
                if any(w in lower_text for w in sensitive_cues):
                    # Check if there is a known or identifiable entity mention
                    target_info = engine.resolve_coreference(
                        seg_text,
                        {"previous_1": segments[i-1]["transcript"] if i >= 1 else None, "current": seg_text}
                    )
                    if target_info.is_identifiable:
                        real_entity_with_sensitive_lang.append({
                            "segment_id": seg_id,
                            "transcript": seg_text,
                            "target": target_info.target_text,
                            "flagged": False,
                            "filter_status": "REJECTED_BY_FILTER"
                        })
                continue

            # 2. Build Context Window (previous 2, current, next 2)
            context_window = {
                "previous_2": segments[i - 2]["transcript"] if i >= 2 else None,
                "previous_1": segments[i - 1]["transcript"] if i >= 1 else None,
                "current": seg_text,
                "next_1": segments[i + 1]["transcript"] if i + 1 < n else None,
                "next_2": segments[i + 2]["transcript"] if i + 2 < n else None,
                "topic": None,
                "entities": []
            }

            # 3. Assess segment
            assessment = engine.assess_segment(
                seg,
                context_window=context_window,
                video_context=None,
                claims=None
            )

            # Record ambiguity status
            if assessment.ambiguity_status != AmbiguityStatus.CLEAR:
                status_name = assessment.ambiguity_status.value
                if status_name in ambiguity_counts:
                    ambiguity_counts[status_name] += 1

            if assessment.flags:
                flagged_segments_map[seg_id] = assessment
                for f in assessment.flags:
                    cat_val = f.category.value if hasattr(f.category, "value") else str(f.category)
                    if cat_val in flags_by_category:
                        flags_by_category[cat_val] += 1
                    all_shadow_flags.append({
                        "segment_id": seg_id,
                        "category": cat_val,
                        "risk_level": f.risk_level.value if hasattr(f.risk_level, "value") else str(f.risk_level),
                        "reason": f.reason,
                        "suggested_action": f.suggested_action,
                        "safer_alternative": getattr(f, "optional_safer_wording", None),
                        "ambiguity_status": f.ambiguity_status,
                        "classification_confidence": f.classification_confidence,
                        "entity_confidence": f.entity_confidence,
                        "claim_mapping_confidence": f.claim_mapping_confidence,
                        "grounding_confidence": f.grounding_confidence
                    })
            else:
                unflagged_segments.append(seg)

            # Category F check for candidate segments
            if any(w in lower_text for w in sensitive_cues):
                if assessment.target and assessment.target.is_identifiable:
                    real_entity_with_sensitive_lang.append({
                        "segment_id": seg_id,
                        "transcript": seg_text,
                        "target": assessment.target.target_text,
                        "flagged": len(assessment.flags) > 0,
                        "flags": [f.category.value for f in assessment.flags]
                    })

        total_flags = len(all_shadow_flags)

        # Build Shadow JSON output
        shadow_doc = {
            "job_id": job_id,
            "title": job_info["title"],
            "source": job_info["source"],
            "total_segments": total_segments,
            "total_flags": total_flags,
            "counts": {
                "LEGAL_REVIEW": flags_by_category["LEGAL_REVIEW"],
                "FACT_CHECK": flags_by_category["FACT_CHECK"],
                "MONETIZATION_REVIEW": flags_by_category["MONETIZATION_REVIEW"],
                "PRIVACY_REVIEW": flags_by_category["PRIVACY_REVIEW"],
                "COPYRIGHT_REVIEW": flags_by_category["COPYRIGHT_REVIEW"]
            },
            "ambiguity_counts": ambiguity_counts,
            "flags": all_shadow_flags
        }

        shadow_path = os.path.join(job_dir, "analysis", "risk_v2_shadow.json")
        with open(shadow_path, "w", encoding="utf-8") as f:
            json.dump(shadow_doc, f, indent=2, ensure_ascii=False)

        # Build Review Sheet
        # A. ALL LEGAL_REVIEW
        sheet_a = [
            f for f in all_shadow_flags if f["category"] == "LEGAL_REVIEW"
        ]
        # B. ALL FACT_CHECK HIGH/MEDIUM
        sheet_b = [
            f for f in all_shadow_flags
            if f["category"] == "FACT_CHECK" and f["risk_level"] in ["HIGH", "MEDIUM"]
        ]
        # C. ALL UNCERTAIN / AMBIGUOUS
        sheet_c = [
            {
                "segment_id": s_id,
                "transcript": segments[s_id - 1]["transcript"] if 1 <= s_id <= n else "",
                "ambiguity_status": ass.ambiguity_status.value,
                "target": ass.target.target_text if ass.target else None,
                "flags": [f.category.value for f in ass.flags]
            }
            for s_id, ass in flagged_segments_map.items()
            if ass.ambiguity_status != AmbiguityStatus.CLEAR
        ]
        # D. 10 random segments WITHOUT FLAG
        sheet_d = random.sample(unflagged_segments, min(10, len(unflagged_segments)))
        sheet_d_formatted = [
            {"segment_id": s.get("id"), "transcript": s.get("transcript")}
            for s in sheet_d
        ]
        # E. 10 rejected candidates from CandidateFilter
        sheet_e = random.sample(rejected_candidates, min(10, len(rejected_candidates)))
        sheet_e_formatted = [
            {"segment_id": s.get("id"), "transcript": s.get("transcript")}
            for s in sheet_e
        ]
        # F. Real entity + sensitive language
        sheet_f = real_entity_with_sensitive_lang

        review_sheet = {
            "job_id": job_id,
            "title": job_info["title"],
            "sheet_a_legal_review": sheet_a,
            "sheet_b_fact_check_high_med": sheet_b,
            "sheet_c_ambiguous": sheet_c,
            "sheet_d_unflagged_sample_10": sheet_d_formatted,
            "sheet_e_rejected_filter_sample_10": sheet_e_formatted,
            "sheet_f_entity_with_sensitive_language": sheet_f
        }

        sheet_path = os.path.join(job_dir, "analysis", "risk_v2_review_sheet.json")
        with open(sheet_path, "w", encoding="utf-8") as f:
            json.dump(review_sheet, f, indent=2, ensure_ascii=False)

        summary_results.append({
            "job_id": job_id,
            "title": job_info["title"],
            "total_segments": total_segments,
            "total_flags": total_flags,
            "counts": flags_by_category,
            "ambiguity": ambiguity_counts,
            "sheet_a_count": len(sheet_a),
            "sheet_b_count": len(sheet_b),
            "sheet_c_count": len(sheet_c),
            "sheet_f_count": len(sheet_f)
        })

        print(f"\n[OK] Job '{job_id}' ({job_info['title']}):")
        print(f"     Segmentos: {total_segments} | Flags: {total_flags}")
        print(f"     Legal: {flags_by_category['LEGAL_REVIEW']} | FactCheck: {flags_by_category['FACT_CHECK']} | Monet: {flags_by_category['MONETIZATION_REVIEW']}")
        print(f"     Ambiguidades: {ambiguity_counts}")
        print(f"     Arquivos gerados: risk_v2_shadow.json, risk_v2_review_sheet.json")

    print("\n" + "=" * 80)
    print("VALIDAÇÃO SHADOW CONCLUÍDA EM TODOS OS VÍDEOS DE HOLDOUT")
    print("=" * 80)
    return summary_results

if __name__ == "__main__":
    run_shadow_validation()
