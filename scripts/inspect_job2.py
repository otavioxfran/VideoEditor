import json
from pathlib import Path

def inspect_job2():
    job_id = '2026-09-26_21-53-36_2026-09-30_235949'
    p = Path('jobs') / job_id / 'analysis' / 'editorial_trim.json'
    with open(p, 'r', encoding='utf-8') as f:
        data = json.load(f)
        
    meta_p = Path('jobs') / job_id / 'job_metadata.json'
    if meta_p.exists():
        with open(meta_p, 'r', encoding='utf-8') as f:
            meta = json.load(f)
            print("Metadata:", meta)

    print(f"\n=== JOB 2: {job_id} ===")
    print("Total units:", data['total_units'])
    print("Summary counts:", data['summary_counts'])
    print("Dependencies count:", len(data.get('dependency_graph', [])))
    
    print("\nDEPENDENCY GRAPH EDGES:")
    for edge in data.get('dependency_graph', []):
        print(f"  {edge['source_unit_id']} --[{edge['relation']}]--> {edge['target_unit_id']} (weight: {edge.get('weight', 1.0)}, desc: {edge.get('description', '')})")

    print("\nNON-KEEP_STRONG UNITS:")
    for a in data['assessments']:
        if a['recommendation'] != 'KEEP_STRONG':
            print(f"--- {a['unit_id']} ({a['duration']:.1f}s) -> {a['recommendation']} ---")
            print(f"Role: {a['semantic_role']}, Annotations: {a.get('semantic_annotations', [])}")
            print(f"Text: {a['text']}")
            print(f"Why remove: {a['why_remove']}")
            print(f"Why keep: {a['why_keep']}")
            print(f"Conflict: {a['editorial_conflict']}")
            if a.get('core_spans'):
                print(f"Core spans: {[(s['duration'], s['text'][:40]) for s in a['core_spans']]}")
            if a.get('optional_spans'):
                print(f"Optional spans: {[(s['duration'], s.get('reason'), s['text'][:40]) for s in a['optional_spans']]}")
            print()

inspect_job2()
