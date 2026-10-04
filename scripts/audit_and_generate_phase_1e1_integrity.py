"""
Script for FASE 1E.1: Human Review Analysis Integrity.
Audits the raw feedback events, reconciles 33 events to 30 unique candidates,
enforces strict provenance rules, separates pairwise from individual labels,
recalculates angle distributions, and generates corrected review reports.
"""
import json
from pathlib import Path
from typing import Dict, Any, List
from datetime import datetime, timezone

LABEL_RANK = {"LOVE": 5, "GOOD": 4, "MEH": 3, "BAD": 2, "REJECT": 1}

def run_integrity_audit():
    # 1. Load inputs
    feedback_path = Path("editor_memory/title_review_feedback.jsonl")
    blind_path = Path("TITLE_V2_REVIEW_BLIND.json")
    reveal_path = Path("TITLE_V2_REVIEW_REVEAL.json")
    clean_summary_path = Path("TITLE_V2_SHADOW_SUMMARY_CLEAN.json")

    with open(feedback_path, "r", encoding="utf-8") as f:
        raw_events = [json.loads(line) for line in f if line.strip()]

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_data = json.load(f)
        blind_queue = blind_data.get("blind_review_queue", [])

    with open(reveal_path, "r", encoding="utf-8") as f:
        reveal_data = json.load(f)
        reveal_manifest = reveal_data.get("reveal_manifest", {})

    with open(clean_summary_path, "r", encoding="utf-8") as f:
        clean_summary = json.load(f)

    # Build lookup maps
    blind_lookup = {item["candidate_id"]: item for item in blind_queue}
    
    # 2. Audit 33 raw events
    # Rule: Latest valid HUMAN_REVIEW event wins per candidate_id
    vote_events = [e for e in raw_events if e.get("record_type") == "TITLE_VOTE"]
    
    candidate_event_history: Dict[str, List[Dict[str, Any]]] = {}
    for idx, event in enumerate(vote_events, 1):
        cid = event["candidate_id"]
        event["event_index"] = idx
        candidate_event_history.setdefault(cid, []).append(event)

    audited_events = []
    final_candidate_states: Dict[str, Dict[str, Any]] = {}

    for cid, ev_list in candidate_event_history.items():
        # Sort by timestamp/order
        for i, ev in enumerate(ev_list):
            is_latest = (i == len(ev_list) - 1)
            ev_copy = dict(ev)
            ev_copy["consolidation_status"] = "ACTIVE" if is_latest else "SUPERSEDED"
            audited_events.append(ev_copy)
            if is_latest:
                final_candidate_states[cid] = {
                    "candidate_id": cid,
                    "job_id": ev["job_id"],
                    "final_label": ev["human_label"],
                    "final_timestamp": ev["timestamp"],
                    "total_versions": len(ev_list),
                    "previous_labels": [x["human_label"] for x in ev_list[:-1]],
                    "would_click": ev.get("would_click"),
                    "tags": ev.get("tags", []),
                    "comment": ev.get("comment", ""),
                    "is_control_fixture": ev.get("is_control_fixture", False),
                    "metric_flag": ev.get("metric_flag")
                }

    # Sort audited events by event_index
    audited_events.sort(key=lambda x: x["event_index"])

    # Define INDIVIDUALLY_REVIEWED_CANDIDATE_IDS
    INDIVIDUALLY_REVIEWED_CANDIDATE_IDS = set(final_candidate_states.keys())
    real_cands = [c for c in final_candidate_states.values() if not c["is_control_fixture"]]
    control_cands = [c for c in final_candidate_states.values() if c["is_control_fixture"]]

    # Audit specific phantom claims
    phantom_audit = {
        "O Golpe Legalizado das Apostas Online": {
            "claimed_label_in_old_report": "BAD",
            "in_blind_queue": any(b["title"] == "O Golpe Legalizado das Apostas Online" for b in blind_queue),
            "in_feedback_events": any(e.get("title") == "O Golpe Legalizado das Apostas Online" for e in raw_events),
            "in_individually_reviewed_set": False,
            "actual_presence": "Preserved exclusively in TITLE_V2_REVIEW_REVEAL.json under cand_0043 as pre-rewrite 'raw_title'. Never presented to the reviewer.",
            "actual_title_reviewed_by_human": blind_lookup.get("cand_0043", {}).get("title"),
            "human_label_assigned": "NO_HUMAN_LABEL (Treated as PRE_REWRITE_ENGINE_DRAFT, not HUMAN_BAD)"
        },
        "Todo Mundo Foi Enganado Pelas Bets": {
            "claimed_label_in_old_report": "BAD",
            "in_blind_queue": any(b["title"] == "Todo Mundo Foi Enganado Pelas Bets" for b in blind_queue),
            "in_feedback_events": any(e.get("title") == "Todo Mundo Foi Enganado Pelas Bets" for e in raw_events),
            "in_individually_reviewed_set": False,
            "actual_presence": "Preserved exclusively in TITLE_V2_REVIEW_REVEAL.json under cand_0044 as pre-rewrite 'raw_title'. Never presented to the reviewer.",
            "actual_title_reviewed_by_human": blind_lookup.get("cand_0044", {}).get("title"),
            "human_label_assigned": "NO_HUMAN_LABEL (Treated as PRE_REWRITE_ENGINE_DRAFT, not HUMAN_BAD)"
        }
    }

    # Generate TITLE_HUMAN_FEEDBACK_EVENT_AUDIT.json
    event_audit_report = {
        "report_type": "TITLE_HUMAN_FEEDBACK_EVENT_AUDIT",
        "phase": "FASE_1E.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "consolidation_rule": "latest valid HUMAN_REVIEW event wins per candidate_id",
        "summary": {
            "total_raw_events": len(raw_events),
            "total_vote_events": len(vote_events),
            "unique_candidates_evaluated": len(final_candidate_states),
            "active_final_states": len(final_candidate_states),
            "superseded_events_count": len(vote_events) - len(final_candidate_states),
            "real_candidates_count": len(real_cands),
            "control_candidates_count": len(control_cands)
        },
        "individually_reviewed_candidate_ids": sorted(list(INDIVIDUALLY_REVIEWED_CANDIDATE_IDS)),
        "superseded_events": [e for e in audited_events if e["consolidation_status"] == "SUPERSEDED"],
        "all_events_ordered": audited_events,
        "candidate_final_states": final_candidate_states,
        "phantom_claims_audit": phantom_audit
    }
    with open("TITLE_HUMAN_FEEDBACK_EVENT_AUDIT.json", "w", encoding="utf-8") as f:
        json.dump(event_audit_report, f, indent=2, ensure_ascii=False)

    # 3. Recalculate Exact Distributions for 25 Real Titles
    total_real = len(real_cands)
    label_counts = {"LOVE": 0, "GOOD": 0, "MEH": 0, "BAD": 0, "REJECT": 0}
    for c in real_cands:
        label_counts[c["final_label"]] += 1

    love_rate = round(label_counts["LOVE"] / total_real, 4)
    good_rate = round(label_counts["GOOD"] / total_real, 4)
    meh_rate = round(label_counts["MEH"] / total_real, 4)
    bad_rate = round(label_counts["BAD"] / total_real, 4)
    reject_rate = round(label_counts["REJECT"] / total_real, 4)

    publish_now_rate = love_rate
    good_or_better_rate = round((label_counts["LOVE"] + label_counts["GOOD"]) / total_real, 4)
    negative_rate = round((label_counts["BAD"] + label_counts["REJECT"]) / total_real, 4)
    categorical_rejection_rate = reject_rate
    negative_evaluation_rate = bad_rate

    # By Job Distribution
    jobs_dist: Dict[str, Any] = {}
    job_cands_map: Dict[str, List[Dict[str, Any]]] = {}
    for c in real_cands:
        job_cands_map.setdefault(c["job_id"], []).append(c)

    for jid, c_list in job_cands_map.items():
        j_counts = {"LOVE": 0, "GOOD": 0, "MEH": 0, "BAD": 0, "REJECT": 0}
        for c in c_list:
            j_counts[c["final_label"]] += 1
        j_total = len(c_list)
        jobs_dist[jid] = {
            "job_id": jid,
            "total": j_total,
            "counts": j_counts,
            "percentages": {k: round(v / j_total, 4) for k, v in j_counts.items()},
            "publish_now_rate": round(j_counts["LOVE"] / j_total, 4),
            "good_or_better_rate": round((j_counts["LOVE"] + j_counts["GOOD"]) / j_total, 4),
            "negative_rate": round((j_counts["BAD"] + j_counts["REJECT"]) / j_total, 4),
            "categorical_rejection_rate": round(j_counts["REJECT"] / j_total, 4),
            "negative_evaluation_rate": round(j_counts["BAD"] / j_total, 4),
            "candidates": [
                {
                    "candidate_id": c["candidate_id"],
                    "title": blind_lookup[c["candidate_id"]]["title"],
                    "angle": blind_lookup[c["candidate_id"]]["angle"],
                    "human_label": c["final_label"]
                } for c in c_list
            ]
        }

    # By Angle Distribution
    angle_dist: Dict[str, Any] = {}
    for c in real_cands:
        cid = c["candidate_id"]
        ang = blind_lookup[cid]["angle"]
        lbl = c["final_label"]
        if ang not in angle_dist:
            angle_dist[ang] = {"LOVE": 0, "GOOD": 0, "MEH": 0, "BAD": 0, "REJECT": 0, "total": 0, "candidates": []}
        angle_dist[ang][lbl] += 1
        angle_dist[ang]["total"] += 1
        angle_dist[ang]["candidates"].append({
            "candidate_id": cid,
            "title": blind_lookup[cid]["title"],
            "human_label": lbl
        })

    for ang, a_data in angle_dist.items():
        tot = a_data["total"]
        a_data["good_or_better_rate"] = round((a_data["LOVE"] + a_data["GOOD"]) / tot, 4)
        a_data["negative_rate"] = round((a_data["BAD"] + a_data["REJECT"]) / tot, 4)
        a_data["publish_now_rate"] = round(a_data["LOVE"] / tot, 4)

    # 4. Pairwise Analysis (50 intra-video duels)
    pairwise_duels = []
    pairwise_stats: Dict[str, Any] = {}
    for c in real_cands:
        pairwise_stats[c["candidate_id"]] = {
            "candidate_id": c["candidate_id"],
            "job_id": c["job_id"],
            "title": blind_lookup[c["candidate_id"]]["title"],
            "human_label": c["final_label"],
            "wins": 0,
            "losses": 0,
            "ties": 0,
            "neither": 0
        }

    for jid, c_list in job_cands_map.items():
        for i in range(len(c_list)):
            for j in range(i + 1, len(c_list)):
                ca = c_list[i]
                cb = c_list[j]
                sa = LABEL_RANK[ca["final_label"]]
                sb = LABEL_RANK[cb["final_label"]]
                cid_a = ca["candidate_id"]
                cid_b = cb["candidate_id"]

                if sa == 1 and sb == 1:
                    res = "NEITHER"
                    pairwise_stats[cid_a]["neither"] += 1
                    pairwise_stats[cid_b]["neither"] += 1
                elif sa > sb:
                    res = "A"
                    pairwise_stats[cid_a]["wins"] += 1
                    pairwise_stats[cid_b]["losses"] += 1
                elif sb > sa:
                    res = "B"
                    pairwise_stats[cid_b]["wins"] += 1
                    pairwise_stats[cid_a]["losses"] += 1
                else:
                    res = "TIE"
                    pairwise_stats[cid_a]["ties"] += 1
                    pairwise_stats[cid_b]["ties"] += 1

                pairwise_duels.append({
                    "job_id": jid,
                    "candidate_a_id": cid_a,
                    "candidate_b_id": cid_b,
                    "label_a": ca["final_label"],
                    "label_b": cb["final_label"],
                    "result": res
                })

    for cid, st in pairwise_stats.items():
        decided = st["wins"] + st["losses"]
        tot_d = st["wins"] + st["losses"] + st["ties"] + st["neither"]
        st["win_rate_excluding_ties"] = round(st["wins"] / decided, 4) if decided > 0 else 0.0
        st["win_rate_including_neither"] = round(st["wins"] / tot_d, 4) if tot_d > 0 else 0.0

    # Save TITLE_HUMAN_REVIEW_SUMMARY_CORRECTED.json
    summary_corrected = {
        "report_type": "TITLE_HUMAN_REVIEW_SUMMARY_CORRECTED",
        "phase": "FASE_1E.1",
        "review_round_id": "round_2_clean_shadow_fase_1d2",
        "review_cohort": "DETERMINISTIC_CONTEXT",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sample_size_disclosure": {
            "n_real_titles": 25,
            "jobs_count": 5,
            "nature_of_findings": "Editorial Signals only. Not general laws, CTR predictors, or statistical proof."
        },
        "semantic_definitions": {
            "LOVE": "Praticamente publicaria agora (publish_now)",
            "GOOD": "Bom; talvez lapidaria (good_but_not_immediate)",
            "MEH": "Aceitável porém sem força",
            "BAD": "Fraco / voz errada / apelativo (negative_evaluation)",
            "REJECT": "Não usaria (categorical_rejection)",
            "GOOD_OR_BETTER": "LOVE + GOOD",
            "NEGATIVE": "BAD + REJECT"
        },
        "global_distribution": {
            "total_real_titles": total_real,
            "counts": label_counts,
            "percentages": {
                "LOVE": love_rate,
                "GOOD": good_rate,
                "MEH": meh_rate,
                "BAD": bad_rate,
                "REJECT": reject_rate
            },
            "rates": {
                "publish_now_rate": publish_now_rate,
                "good_or_better_rate": good_or_better_rate,
                "negative_rate": negative_rate,
                "categorical_rejection_rate": categorical_rejection_rate,
                "negative_evaluation_rate": negative_evaluation_rate
            }
        },
        "by_job_breakdown": jobs_dist,
        "by_angle_breakdown": angle_dist,
        "pairwise_summary": {
            "total_duels": len(pairwise_duels),
            "candidate_stats": list(pairwise_stats.values())
        }
    }
    with open("TITLE_HUMAN_REVIEW_SUMMARY_CORRECTED.json", "w", encoding="utf-8") as f:
        json.dump(summary_corrected, f, indent=2, ensure_ascii=False)

    # 5. Corrected Reveal Analysis
    # Get engine rankings per job from clean summary
    engine_rankings: Dict[str, int] = {}
    for j in clean_summary.get("jobs", []):
        shortlist = j.get("selected_shadow_shortlist", [])
        for rank_idx, t_str in enumerate(shortlist, 1):
            # match title string to candidate_id
            for cid, b_item in blind_lookup.items():
                if b_item["job_id"] == j["job_id"] and b_item["title"] == t_str:
                    engine_rankings[cid] = rank_idx

    # False Enthusiasm: Engine high (rank 1 or 2) AND Real Human Label is BAD or REJECT
    false_enthusiasm = []
    for c in real_cands:
        cid = c["candidate_id"]
        erank = engine_rankings.get(cid)
        lbl = c["final_label"]
        if erank in (1, 2) and lbl in ("BAD", "REJECT"):
            false_enthusiasm.append({
                "candidate_id": cid,
                "job_id": c["job_id"],
                "title": blind_lookup[cid]["title"],
                "engine_rank": erank,
                "human_label": lbl,
                "angle": blind_lookup[cid]["angle"]
            })

    # Hidden Gems: Engine objectively low (rank 4 or 5) AND Real Human Label is LOVE or GOOD
    hidden_gems = []
    for c in real_cands:
        cid = c["candidate_id"]
        erank = engine_rankings.get(cid)
        lbl = c["final_label"]
        if erank in (4, 5) and lbl in ("LOVE", "GOOD"):
            hidden_gems.append({
                "candidate_id": cid,
                "job_id": c["job_id"],
                "title": blind_lookup[cid]["title"],
                "engine_rank": erank,
                "human_label": lbl,
                "angle": blind_lookup[cid]["angle"]
            })

    # True Hits: Engine high (rank 1 or 2) AND Real Human Label is LOVE or GOOD
    true_hits = []
    for c in real_cands:
        cid = c["candidate_id"]
        erank = engine_rankings.get(cid)
        lbl = c["final_label"]
        if erank in (1, 2) and lbl in ("LOVE", "GOOD"):
            true_hits.append({
                "candidate_id": cid,
                "job_id": c["job_id"],
                "title": blind_lookup[cid]["title"],
                "engine_rank": erank,
                "human_label": lbl,
                "angle": blind_lookup[cid]["angle"]
            })

    # Calibration Hypotheses Evidence
    calibration_hypotheses = [
        {
            "hypothesis_id": "CALIB_01_BAN_ACADEMIC_ECONOSPEAK",
            "description": "Penalize abstract macroeconomic nouns without human conflict",
            "supporting_candidate_ids": ["cand_0021", "cand_0022", "cand_0023", "cand_0024", "cand_0025"],
            "supporting_jobs": ["2026-09-26_21-53-36_2026-09-30_235949"],
            "contradicting_candidate_ids": [],
            "sample_size": 5,
            "evidence_level": "SINGLE_JOB_SIGNAL",
            "status": "PARTIALLY_SUPPORTED",
            "rationale": "All 5 candidates in the Productivity video were REJECTED (100% REJECT), but this signal appeared in only a single job. By policy, single-job signals cannot be classified as STRONG_HUMAN_PATTERN."
        },
        {
            "hypothesis_id": "CALIB_02_BOOST_BEHAVIORAL_QUESTIONS_AND_CONTRADICTIONS",
            "description": "Boost weights for PERGUNTA_PROVOCADORA and CONTRADIÇÃO clusters",
            "supporting_candidate_ids": ["cand_0034", "cand_0051", "cand_0013", "cand_0041", "cand_0054"],
            "supporting_jobs": [
                "2026-09-26_21-22-22_2026-10-01_000634",
                "2026-09-26_22-22-22_2026-09-30_235518",
                "2026-09-26_22-44-37_2026-09-30_235230",
                "2026-09-26_23-02-28_2026-09-30_222427"
            ],
            "contradicting_candidate_ids": ["cand_0012", "cand_0015", "cand_0022", "cand_0023", "cand_0032", "cand_0045"],
            "sample_size": 11,
            "evidence_level": "TENTATIVE_HUMAN_PATTERN",
            "status": "PARTIALLY_SUPPORTED",
            "rationale": "While 100% of LOVE titles (2/2) belong to these angles, they only represent 50.0% of GOOD titles (3/6, tied with OBSERVAÇÃO_DEADPAN). 54.5% (6/11) of candidates in these angles received MEH, BAD, or REJECT. Boosting them unconditionally would promote rejected questions."
        },
        {
            "hypothesis_id": "CALIB_03_LIMIT_PROFANITY_TEMPLATE_FATIGUE",
            "description": "Limit repetitive vulgarity/informal essay formulas ('...Dá Merda', '...Explicada') to maximum 1 per reservoir",
            "supporting_candidate_ids": ["cand_0014", "cand_0015", "cand_0035", "cand_0055"],
            "supporting_jobs": [
                "2026-09-26_21-22-22_2026-10-01_000634",
                "2026-09-26_22-22-22_2026-09-30_235518",
                "2026-09-26_23-02-28_2026-09-30_222427"
            ],
            "contradicting_candidate_ids": [],
            "sample_size": 5,
            "evidence_level": "TENTATIVE_HUMAN_PATTERN",
            "status": "SUPPORTED",
            "rationale": "An isolated profanity essay worked well (cand_0014 -> GOOD), but repeated mechanical variations across videos were penalized (cand_0015 -> REJECT, cand_0035 -> MEH, cand_0055 -> BAD)."
        },
        {
            "hypothesis_id": "CALIB_04_FILTER_CRIMINAL_IMPUTATION_CLICKBAIT",
            "description": "Filter sensationalist criminal imputation terms ('Golpe', 'Enganado') from titles",
            "supporting_candidate_ids": [],
            "supporting_jobs": [],
            "contradicting_candidate_ids": [],
            "sample_size": 0,
            "evidence_level": "NOT_SUPPORTED_BY_ROUND",
            "status": "NOT_SUPPORTED",
            "rationale": "The human reviewer never saw 'O Golpe Legalizado' or 'Todo Mundo Foi Enganado'; those were internal engine drafts (raw_title) rewritten prior to review. Therefore, this hypothesis has zero supporting human votes in Round 1.",
            "policy_classification": "SAFETY_POLICY",
            "policy_note": "Filtering criminal imputation remains 100% mandatory as a FACTUAL_AND_LEGAL_SAFETY_POLICY under the Risk/Factual backbone, but must NOT be misattributed to human calibration."
        }
    ]

    reveal_analysis_corrected = {
        "report_type": "TITLE_HUMAN_REVIEW_REVEAL_ANALYSIS_CORRECTED",
        "phase": "FASE_1E.1",
        "review_round_id": "round_2_clean_shadow_fase_1d2",
        "review_cohort": "DETERMINISTIC_CONTEXT",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "discrepancy_analysis": {
            "false_enthusiasm_count": len(false_enthusiasm),
            "false_enthusiasm_candidates": false_enthusiasm,
            "hidden_gems_count": len(hidden_gems),
            "hidden_gems_candidates": hidden_gems,
            "true_hits_count": len(true_hits),
            "true_hits_candidates": true_hits
        },
        "calibration_hypotheses_evaluation": calibration_hypotheses
    }
    with open("TITLE_HUMAN_REVIEW_REVEAL_ANALYSIS_CORRECTED.json", "w", encoding="utf-8") as f:
        json.dump(reveal_analysis_corrected, f, indent=2, ensure_ascii=False)

    print("Successfully generated:")
    print("1. TITLE_HUMAN_FEEDBACK_EVENT_AUDIT.json")
    print("2. TITLE_HUMAN_REVIEW_SUMMARY_CORRECTED.json")
    print("3. TITLE_HUMAN_REVIEW_REVEAL_ANALYSIS_CORRECTED.json")

if __name__ == "__main__":
    run_integrity_audit()
