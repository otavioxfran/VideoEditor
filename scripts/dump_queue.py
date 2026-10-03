import json
from pathlib import Path

p = Path('jobs/2026-09-26_21-53-36_2026-09-30_235949/analysis/human_review_queue.json')
with open(p, 'r', encoding='utf-8') as f:
    q = json.load(f)

print(f"=== HUMAN EDITORIAL REVIEW QUEUE ({q['total_items']} ITEMS) ===")
for i, item in enumerate(q['items']):
    uid = item['unit_id']
    st, en, dur = item['start_time'], item['end_time'], item['duration']
    cat = item['review_category']
    rec = item['recommendation']
    flags = item.get('review_flags', [])
    note = item.get('review_note')
    txt = item['text']
    w_rem = item['why_remove']
    w_kp = item['why_keep']
    dam = item['removal_damage']
    c_spans = [(s['start_time'], s['end_time'], s['duration']) for s in item.get('core_spans', [])]
    o_spans = [(s['start_time'], s['end_time'], s['duration'], s.get('reason')) for s in item.get('optional_spans', [])]
    out_deps = [f"{e['target_unit_id']}:{e['relation']}" for e in item.get('dependencies_outgoing', [])]
    in_deps = [f"{e['source_unit_id']}:{e['relation']}" for e in item.get('dependencies_incoming', [])]
    
    print(f"ITEM #{i+1}: {uid} [{st:.2f}s - {en:.2f}s | {dur:.1f}s]")
    print(f"  Categoria: {cat} | Recomendação: {rec} | Dano: {dam}")
    if flags:
        print(f"  Flags: {flags}")
    if note:
        print(f"  Nota: {note}")
    print(f"  Texto: \"{txt}\"")
    print(f"  WHY_REMOVE: {w_rem}")
    print(f"  WHY_KEEP: {w_kp}")
    if out_deps:
        print(f"  Dependencies Outgoing: {out_deps}")
    if in_deps:
        print(f"  Dependencies Incoming: {in_deps}")
    print(f"  Core spans ({len(c_spans)}): {c_spans}")
    if o_spans:
        print(f"  Optional spans ({len(o_spans)}): {o_spans}")
    print("-" * 60)
