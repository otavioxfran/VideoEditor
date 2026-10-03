import json
from pathlib import Path

def check_persona_job2():
    job_id = '2026-09-26_21-53-36_2026-09-30_235949'
    p = Path('jobs') / job_id / 'analysis' / 'editorial_trim.json'
    with open(p, 'r', encoding='utf-8') as f:
        data = json.load(f)
    print("--- UNITS WITH HIGH PERSONALITY OR HUMOR SCORES IN JOB 2 ---")
    for a in data['assessments']:
        dims = a['dimensions']
        if dims['personality_value'] > 0.3 or dims['humor_payoff'] > 0.3:
            print(f"{a['unit_id']} ({a['duration']:.1f}s) -> {a['recommendation']}, role={a['semantic_role']}")
            print(f"  pers={dims['personality_value']:.2f}, humor={dims['humor_payoff']:.2f}, thesis={dims['thesis_relevance']:.2f}, info={dims['information_gain']:.2f}")
            print(f"  text: {a['text'][:80]}...")
            print()

check_persona_job2()
