import json

with open('jobs/2026-09-26_21-22-22_2026-10-01_000634/analysis/editor_units.json', 'r', encoding='utf-8') as f:
    u_data = json.load(f)
with open('jobs/2026-09-26_21-22-22_2026-10-01_000634/analysis/decisions.json', 'r', encoding='utf-8') as f:
    dec_data = json.load(f)
seg_map = {s['id']: s for s in dec_data['segments']}

for u in u_data['units']:
    if u['unit_id'] in ['unit_035', 'unit_045']:
        uid = u['unit_id']
        st = u['start_time']
        en = u['end_time']
        dur = u['duration']
        print(f"=== {uid} ===")
        print(f"Unit times: {st} -> {en} (dur: {dur})")
        print("Segment IDs:", u['segment_ids'])
        for sid in u['segment_ids']:
            s = seg_map.get(sid, {})
            s_st = s.get('start_time', s.get('start'))
            s_en = s.get('end_time', s.get('end'))
            txt = s.get('transcript', s.get('text'))
            print(f"  Seg {sid}: [{s_st:.2f} -> {s_en:.2f}] {txt}")
        print("Core spans:", [(cs['start_time'], cs['end_time'], cs['duration'], cs.get('span_type')) for cs in u.get('core_spans', [])])
        print("Optional spans:", [(os['start_time'], os['end_time'], os['duration'], os.get('span_type')) for os in u.get('optional_spans', [])])
        print()
