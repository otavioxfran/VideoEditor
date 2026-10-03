import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import logging
from video_editor.brain.schema import VideoContextDoc
from video_editor.grounding.schema import ClaimItem
from video_editor.title.creative_generator import CreativeGenerator
from video_editor.title.evaluator import TitleEvaluator
from video_editor.title.pairwise_ranker import PairwiseCreativeRanker
from video_editor.title.cluster import SemanticClusterer, compute_persona_priority_score
from video_editor.title.schema import FactualSafetyStatus, TitleCandidate, PairwiseWinner

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("CreativeTitlePipeline")

def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    job_id = "2026-09-26_21-22-22_2026-10-01_000634"
    job_dir = Path("jobs") / job_id
    if not job_dir.exists():
        raise FileNotFoundError(f"Job {job_dir} not found!")

    # 1. Load VideoBrain Context
    context_path = job_dir / "analysis" / "video_context.json"
    with open(context_path, "r", encoding="utf-8") as f:
        vcontext = VideoContextDoc.model_validate_json(f.read())
    logger.info(f"Loaded VideoBrain context: '{vcontext.actual_topic}'")

    # 2. Load Audited Claims Ledger
    claims_path = job_dir / "analysis" / "claims.json"
    with open(claims_path, "r", encoding="utf-8") as f:
        cdata = json.load(f)
        claims = [ClaimItem.model_validate(c) for c in cdata.get("claims", [])]
    logger.info(f"Loaded {len(claims)} audited claims from claims ledger.")

    # 3. Generate 30 Raw Titles in Otávio Persona
    generator = CreativeGenerator()
    display_title, raw_candidates = generator.generate_raw_titles(
        video_context=vcontext,
        target_count=30
    )
    logger.info(f"Generated {len(raw_candidates)} raw creative titles.")

    # 4. HARD GATES: Evaluate, Check Cliches, Filename Leaks, Implication & Safety Gate
    evaluator = TitleEvaluator()
    evaluated_raw: list[TitleCandidate] = []
    for cand in raw_candidates:
        ev = evaluator.evaluate_candidate(
            cand,
            source_filename="2026-09-26 21-22-22.mp4",
            claims=claims
        )
        evaluated_raw.append(ev)

    # Filter & Rescue Unsafe into Safe Rewrites
    accepted_pool = evaluator.filter_batch(
        raw_candidates,
        source_filename="2026-09-26 21-22-22.mp4",
        claims=claims
    )
    logger.info(f"{len(accepted_pool)} candidates survived Hard Gates.")

    # 5. RELATIVE PAIRWISE RANKING
    ranker = PairwiseCreativeRanker()
    ranked_top_10, all_pre_ranked, comparisons = ranker.rank_candidates(
        accepted_pool,
        video_context=vcontext,
        top_pool_size=10
    )
    logger.info(f"Tournament completed: {len(comparisons)} pairwise duels among Top 10.")

    # 6. DIVERSE SELECTION
    clusterer = SemanticClusterer()
    selected_5 = clusterer.select_diverse_top_n(ranked_top_10, n=5)

    # Update job_metadata.json
    metadata_path = job_dir / "job_metadata.json"
    meta = json.loads(metadata_path.read_text(encoding="utf-8"))
    meta["display_title"] = "Escândalo do Banco Master"
    meta["youtube_titles"] = [{"style": s.angle, "title": s.title} for s in selected_5]
    metadata_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(f"Updated job_metadata.json with {len(selected_5)} titles.")

    # ======================================================================
    # OUTPUT AUDIT REPORT
    # ======================================================================
    print("\n" + "=" * 90)
    print("🎬 RELATÓRIO DO NOVO SISTEMA DE RANKING CRIATIVO PAIRWISE (HARD GATES + TORNEIO)")
    print(f"Job: {job_id}")
    print("=" * 90)

    # 1. TOP 10 ANTES DO PAIRWISE (PRE-RANKING HEURÍSTICO)
    print("\n📊 1. TOP 10 ANTES DO PAIRWISE (PRE-RANKING HEURÍSTICO INICIAL DOS SOBREVIVENTES):")
    print("-" * 90)
    for idx, c in enumerate(all_pre_ranked[:10], 1):
        h_score = ranker.compute_composite_creative_score(c)
        print(f"  #{idx:02d} [{c.angle}] \"{c.title}\"")
        print(f"       Heuristic Score: {h_score:.3f} | Espec.: {c.specificity_score:.2f} | Genérico: {c.genericness_score:.2f} | Barreira: {c.knowledge_barrier.value}")

    # 2. COMPARAÇÕES PAIRWISE CHAVE COM JUSTIFICATIVA
    print("\n" + "=" * 90)
    print(f"⚔️ 2. COMPARAÇÕES PAIRWISE CHAVE DO TORNEIO ({len(comparisons)} DUELOS TOTAIS):")
    print("-" * 90)

    # Print sample of most illustrative duels (e.g. specific data vs generic template, high vs low barrier, close matches)
    shown_duels = 0
    for comp in comparisons:
        # Highlight interesting duels
        is_highlight = (
            "0,6%" in comp.title_a or "0,6%" in comp.title_b or
            "Que Porra" in comp.title_a or "Que Porra" in comp.title_b or
            "140%" in comp.title_a or "140%" in comp.title_b or
            "FGC" in comp.title_a or "FGC" in comp.title_b or
            shown_duels < 6
        )
        if is_highlight and shown_duels < 8:
            shown_duels += 1
            w_symbol = "🏆 [A VENCEU]" if comp.winner == PairwiseWinner.A_BETTER else ("🏆 [B VENCEU]" if comp.winner == PairwiseWinner.B_BETTER else "🤝 [EMPATE]")
            print(f"\n  [DUELO #{shown_duels}] {w_symbol}")
            print(f"    (A) \"{comp.title_a}\" (Score: {comp.score_a:.3f})")
            print(f"    (B) \"{comp.title_b}\" (Score: {comp.score_b:.3f})")
            print(f"    -> Justificativa: {comp.reason}")

    # 3. OS 5 TÍTULOS FINAIS SELECIONADOS COM JUSTIFICATIVA DE CADA POSIÇÃO
    print("\n" + "=" * 90)
    print("🏆 3. OS 5 TÍTULOS FINAIS SELECIONADOS COM JUSTIFICATIVA DE POSIÇÃO:")
    print("=" * 90)
    for idx, s in enumerate(selected_5, 1):
        p_score = compute_persona_priority_score(s)
        print(f"\n  #{idx}. [{s.angle}] \"{s.title}\"")
        if s.raw_title and s.raw_title != s.title:
            print(f"      (Origem: Reescrita segura do RAW \"{s.raw_title}\")")
        print(f"      • Score Final Normalizado: {s.relative_rank_score:.3f} (Estritamente <= 1.00)")
        print(f"      • Desempenho no Torneio:  {s.pairwise_wins}V / {s.pairwise_ties}E / {s.pairwise_losses}D ({s.tournament_points} pts)")
        print(f"      • Especificidade:        {s.specificity_score:.2f} | Genericidade: {s.genericness_score:.2f} (Penalidade: -{s.genericness_score * 0.20:.2f})")
        print(f"      • Barreira Conhecimento: {s.knowledge_barrier.value} | Contradição: {s.contradiction_score:.2f} | Curiosidade: {s.curiosity_score:.2f}")
        print(f"      • Justificativa Posição: {s.selection_rationale}")

    print("\n" + "=" * 90 + "\n")

if __name__ == "__main__":
    main()
