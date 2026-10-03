import json
from pathlib import Path

def inspect_job(job_id):
    p = Path('jobs') / job_id / 'analysis' / 'editorial_trim.json'
    with open(p, 'r', encoding='utf-8') as f:
        data = json.load(f)
    print(f"=== JOB: {job_id} ===")
    print("Total units:", data['total_units'])
    print("Summary counts:", data['summary_counts'])
    print("Dependencies count:", len(data.get('dependency_graph', [])))
    
    # Sort by removability_score descending
    assessments = sorted(data['assessments'], key=lambda x: x['removability_score'], reverse=True)
    print("\nTOP 10 MOST REMOVABLE:")
    for i, a in enumerate(assessments[:10]):
        uid = a['unit_id']
        dur = a['duration']
        rec = a['recommendation']
        score = a['removability_score']
        damage = a['removal_damage']
        txt = a['text'][:80].replace('\n', ' ')
        print(f"{i+1}. {uid} ({dur:.1f}s) -> {rec} (score: {score:.3f}, damage: {damage})")
        print(f"   Text: {txt}...")
        print(f"   Why remove: {a['why_remove']}")
        print(f"   Why keep: {a['why_keep']}")
        print(f"   Conflict: {a['editorial_conflict']}")
        if a.get('optional_spans'):
            spans_info = [(s.get('reason', 'N/A'), f"{s['duration']:.1f}s") for s in a['optional_spans']]
            print(f"   Optional spans: {spans_info}")
        print()

print("--- BANCO MASTER ---")
inspect_job('2026-09-26_21-22-22_2026-10-01_000634')
