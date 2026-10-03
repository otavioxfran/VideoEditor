import json
from pathlib import Path

def inspect_targets(job_id, targets):
    p = Path('jobs') / job_id / 'analysis' / 'editorial_trim.json'
    with open(p, 'r', encoding='utf-8') as f:
        data = json.load(f)
    u_map = {a['unit_id']: a for a in data['assessments']}
    print(f"=== JOB {job_id} TARGETS ===")
    for target in targets:
        if target in u_map:
            a = u_map[target]
            print(f"--- {target} ({a['duration']:.1f}s) ---")
            print(f"Text: {a['text'][:70]}...")
            print(f"Rec: {a['recommendation']}, Damage: {a['removal_damage']}, Score: {a['removability_score']:.3f}")
            print(f"Semantic Role: {a['semantic_role']}, Annotations: {a.get('semantic_annotations', [])}")
            print(f"Why Remove: {a['why_remove']}")
            print(f"Why Keep: {a['why_keep']}")
            print(f"Conflict: {a['editorial_conflict']}")
            out_edges = [f"{e['target_unit_id']}:{e['relation']}" for e in a.get('dependencies_outgoing', [])]
            in_edges = [f"{e['source_unit_id']}:{e['relation']}" for e in a.get('dependencies_incoming', [])]
            print(f"Out Edges: {out_edges}")
            print(f"In Edges: {in_edges}")
            if a.get('core_spans'):
                print(f"Core spans ({len(a['core_spans'])}): {[(s['duration'], s['text'][:30]) for s in a['core_spans']]}")
            if a.get('optional_spans'):
                print(f"Optional spans ({len(a['optional_spans'])}): {[(s['duration'], s.get('reason'), s['text'][:30]) for s in a['optional_spans']]}")
            print()

inspect_targets('2026-09-26_21-22-22_2026-10-01_000634', [
    'unit_009', 'unit_026', 'unit_035', 'unit_037', 'unit_039', 'unit_045', 'unit_046', 'unit_049', 'unit_050', 'unit_051'
])
