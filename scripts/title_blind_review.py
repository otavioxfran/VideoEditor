"""
CLI Interactive Tool for Phase 1E Blind Title Review.
Allows the human reviewer (Otávio) to review blind title candidates directly from the terminal
or batch import decisions.
All votes are validated against the round manifest and recorded append-only to:
editor_memory/title_review_feedback.jsonl
"""
import sys
import json
from pathlib import Path
from typing import List, Dict, Any, Optional

sys.path.insert(0, str(Path(".").resolve()))

from video_editor.title.feedback_store import TitleFeedbackStore
from video_editor.title.review_validator import validate_title_review_round
from video_editor.artifacts.registry import compute_file_sha256

ROUND_ID = "round_2_clean_shadow_fase_1d2"


def get_blind_queue(only_v2: bool = True, include_control: bool = True) -> List[Dict[str, Any]]:
    blind_path = Path("TITLE_V2_REVIEW_BLIND.json")
    reveal_path = Path("TITLE_V2_REVIEW_REVEAL.json")
    with open(blind_path, "r", encoding="utf-8") as f:
        b_data = json.load(f)
    with open(reveal_path, "r", encoding="utf-8") as f:
        r_data = json.load(f)

    rev_manifest = r_data.get("reveal_manifest", {})
    queue = []
    for item in b_data.get("blind_review_queue", []):
        cid = item.get("candidate_id")
        jid = item.get("job_id")
        meta = rev_manifest.get(cid, {})

        if only_v2 and meta.get("identity") != "V2_SHADOW":
            continue

        is_control = (jid == "vorcaro_test_sample_2026-09-30_211927")
        if not include_control and is_control:
            continue

        queue.append({
            "job_id": jid,
            "candidate_id": cid,
            "title": item.get("title"),
            "angle": item.get("angle"),
            "is_control": is_control,
            "review_round_id": ROUND_ID
        })
    return queue


def run_interactive_cli():
    queue = get_blind_queue(only_v2=True, include_control=True)
    store = TitleFeedbackStore()

    print("\n" + "=" * 60)
    print("CALIBRAÇÃO CEGA DE TÍTULOS — FASE 1E (HUMAN REVIEW)")
    print(f"Rodada: {ROUND_ID} (Coorte: DETERMINISTIC_CONTEXT)")
    print(f"Total de candidatos V2 na fila: {len(queue)}")
    print("=" * 60 + "\n")

    for i, item in enumerate(queue, 1):
        print(f"[{i}/{len(queue)}] Candidato {item['candidate_id']} | Ângulo: {item['angle']}")
        if item["is_control"]:
            print("  ⚠️ [CONTROLE / FIXTURE: Excluído das métricas reais]")
        print(f'  Título: "{item["title"]}"')
        print("  Opções de voto:")
        print("    1) LOVE  2) GOOD  3) MEH  4) BAD  5) REJECT  (S para pular)")

        choice = input("  Seu voto [1-5/S]: ").strip().upper()
        if choice in ("S", ""):
            print("  -> Pulado.\n")
            continue

        label_map = {"1": "LOVE", "2": "GOOD", "3": "MEH", "4": "BAD", "5": "REJECT"}
        label = label_map.get(choice, choice)

        wc_choice = input("  Clicaria no YouTube? (Y: Sim / M: Talvez / N: Não / Enter: Pular): ").strip().upper()
        wc_map = {"Y": "YES", "M": "MAYBE", "N": "NO"}
        wc = wc_map.get(wc_choice, None)

        tags_input = input("  Tags opcionais (separadas por vírgula, ex: GOOD_CURIOSITY, TOO_GENERIC): ").strip()
        tags = [t.strip().upper() for t in tags_input.split(",") if t.strip()] if tags_input else []

        comment = input("  Comentário opcional: ").strip()

        # Validate against round
        jdir = Path("jobs") / item["job_id"]
        is_valid, reason, details = validate_title_review_round(
            job_dir=jdir,
            review_round_id=ROUND_ID,
            candidate_id=item["candidate_id"]
        )
        if not is_valid:
            print(f"  ❌ Erro de validação da rodada: {reason}\n")
            continue

        # Upstream hashes
        upstream_hashes = {}
        for aid in ["video_context", "claims", "grounding_results", "titles_v2_shadow"]:
            ap = jdir / "analysis" / f"{aid}.json"
            if ap.exists():
                upstream_hashes[aid] = compute_file_sha256(ap)

        store.record_vote(
            review_round_id=ROUND_ID,
            job_id=item["job_id"],
            candidate_id=item["candidate_id"],
            human_label=label,
            would_click=wc,
            tags=tags,
            comment=comment,
            upstream_hashes=upstream_hashes
        )
        print(f"  ✓ Voto gravado com sucesso!\n")

    print("\n✓ Sessão de revisão concluída.")


if __name__ == "__main__":
    run_interactive_cli()
