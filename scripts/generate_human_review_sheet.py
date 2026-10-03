"""
Interactive Human Review Sheet Generator for RiskEngine V2.1.
Compiles key segments from holdout videos into an editable review sheet
where a human editor can assign official HUMAN_REVIEW labels:
- CORRECT_FLAG
- WRONG_FLAG
- MISSED_FLAG
- CORRECT_NO_FLAG
- UNSURE
"""

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import json
from video_editor.evaluation.risk_holdout_dataset import get_risk_holdout_dataset

def generate_human_review_sheet():
    items = get_risk_holdout_dataset()

    sheet = {
        "instructions": (
            "Preencha o campo 'human_label' com uma das opções:\n"
            "  - CORRECT_FLAG: O modelo gerou flag e a decisão está correta.\n"
            "  - WRONG_FLAG: O modelo gerou flag mas é falso positivo.\n"
            "  - MISSED_FLAG: O modelo NÃO gerou flag mas deveria ter gerado (falso negativo).\n"
            "  - CORRECT_NO_FLAG: O modelo NÃO gerou flag e o segmento está limpo.\n"
            "  - UNSURE: Caso ambíguo que depende de contexto externo.\n"
            "Preencha 'human_expected_categories' com a lista desejada (ex: ['FACT_CHECK'] ou [])."
        ),
        "total_items": len(items),
        "items": []
    }

    for item in items:
        sheet["items"].append({
            "segment_id": item.segment_id,
            "video_id": item.video_id,
            "transcript": item.transcript,
            "agent_curated_categories": item.expected_risk_categories,
            "agent_curated_severity": item.expected_severity,
            "agent_curated_notes": item.human_notes,
            # Human fields to be filled / confirmed:
            "human_label": "PENDING_REVIEW",  # Set to CORRECT_FLAG, WRONG_FLAG, MISSED_FLAG, CORRECT_NO_FLAG, or UNSURE
            "human_expected_categories": item.expected_risk_categories,
            "human_notes": ""
        })

    out_json = os.path.join("analysis", "human_review_sheet.json")
    os.makedirs("analysis", exist_ok=True)
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(sheet, f, indent=2, ensure_ascii=False)

    # Also generate markdown table
    out_md = os.path.join("analysis", "human_review_sheet.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("# Planilha de Revisão Humana — RiskEngine V2.1\n\n")
        f.write("Instruções: Para cada item abaixo, confirme ou altere o status (`CORRECT_FLAG`, `WRONG_FLAG`, `MISSED_FLAG`, `CORRECT_NO_FLAG`, `UNSURE`).\n\n")
        f.write("| ID | Vídeo | Texto do Segmento | Flag do Motor | Sugestão Curada | Decisão Humana (`human_label`) |\n")
        f.write("| :---: | :--- | :--- | :---: | :---: | :---: |\n")
        for item in sheet["items"]:
            vid_short = item["video_id"].split("_")[1]
            txt = item["transcript"].replace("\n", " ")[:70]
            cats = ", ".join(item["agent_curated_categories"]) if item["agent_curated_categories"] else "LIMPO"
            f.write(f"| #{item['segment_id']} | `{vid_short}` | \"{txt}...\" | `{cats}` | `{cats}` | `PENDING_REVIEW` |\n")

    print(f"[OK] Planilhas geradas em:")
    print(f"     JSON: {out_json}")
    print(f"     Markdown: {out_md}")

if __name__ == "__main__":
    generate_human_review_sheet()
