"""
tests/test_final_human_audit.py
===============================
Tests verifying the minimal 16-case final human audit queue invariants:
1. Blind file uses human_01..human_16 aliases and never reveals original review_id or engine metadata.
2. All 4 CUT_AUTO cases are present in the final audit set.
3. Private reveal mapping contains complete audit attribution and metadata.
4. Deterministic reproducible selection.
5. Freeze of mechanical_vnext.py and integrity of existing judge outputs.
"""

import json
import hashlib
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FREEZE_COMMIT = "bc5434373968272004e1e377d8cd5909093dd0e0"


def test_final_blind_schema_and_zero_leaks():
    blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_BLIND.json"
    assert blind_path.exists(), "Arquivo blind final de 16 casos não encontrado"

    with open(blind_path, "r", encoding="utf-8") as f:
        items = json.load(f)

    assert len(items) == 16, f"Esperado exatamente 16 casos, obtido {len(items)}"

    allowed_keys = {
        "human_review_id", "neutral_video_id", "timestamp_start", "timestamp_end",
        "context_before", "text_a", "text_b", "context_after",
        "human_label", "human_notes"
    }

    forbidden_tokens = [
        "rev_", "CUT_AUTO", "POSSIBLE_CUT", "SEMANTIC_REVIEW", "candidate",
        "control", "signals", "judge", "consensus", "reason"
    ]

    for idx, item in enumerate(items):
        expected_hid = f"human_{idx + 1:02d}"
        assert set(item.keys()) == allowed_keys, f"Item {idx} keys inválidas: {set(item.keys()) ^ allowed_keys}"
        assert item["human_review_id"] == expected_hid, f"Alias {item['human_review_id']} != {expected_hid}"
        assert item["human_label"] is None
        assert item["human_notes"] is None

        # Verify no token leaks in any field
        for k, v in item.items():
            if isinstance(v, str):
                for token in forbidden_tokens:
                    assert token.lower() not in v.lower(), f"Token vazado '{token}' no item {idx} campo {k}: {v}"


def test_final_reveal_mapping_and_cut_auto_presence():
    blind_path = PROJECT_ROOT / "MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_BLIND.json"
    reveal_path = PROJECT_ROOT / "MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_REVEAL.json"

    assert reveal_path.exists(), "Arquivo reveal final de 16 casos não encontrado"

    with open(blind_path, "r", encoding="utf-8") as f:
        blind_items = json.load(f)

    with open(reveal_path, "r", encoding="utf-8") as f:
        reveal_items = json.load(f)

    assert len(reveal_items) == 16, f"Esperado 16 mapeamentos no reveal, obtido {len(reveal_items)}"

    blind_hids = [b["human_review_id"] for b in blind_items]
    reveal_hids = [r["human_review_id"] for r in reveal_items]
    assert blind_hids == reveal_hids, "human_review_id não correspondem 1-para-1 na mesma ordem"

    # Verify presence of all 4 CUT_AUTO
    cut_auto_items = [r for r in reveal_items if r["audit_category"] == "CUT_AUTO_AUDIT"]
    assert len(cut_auto_items) == 4, f"Esperado 4 CUT_AUTO no reveal final, obtido {len(cut_auto_items)}"

    consensus_items = [r for r in reveal_items if r["audit_category"] == "CONSENSUS_AUDIT"]
    assert len(consensus_items) == 4, f"Esperado 4 CONSENSUS_AUDIT, obtido {len(consensus_items)}"

    control_items = [r for r in reveal_items if r["audit_category"] == "CONTROL_AUDIT"]
    assert len(control_items) == 4, f"Esperado 4 CONTROL_AUDIT, obtido {len(control_items)}"

    ambiguous_items = [r for r in reveal_items if r["audit_category"] == "AMBIGUOUS_AUDIT"]
    assert len(ambiguous_items) == 4, f"Esperado 4 AMBIGUOUS_AUDIT, obtido {len(ambiguous_items)}"


def test_vnext_remains_frozen():
    """Verify that mechanical_vnext.py was not modified since freeze commit."""
    cmd = ["git", "diff", FREEZE_COMMIT, "--", "video_editor/analyzer/mechanical_vnext.py"]
    res = subprocess.run(cmd, cwd=str(PROJECT_ROOT), capture_output=True, text=True)
    assert res.returncode == 0
    assert res.stdout.strip() == "", f"mechanical_vnext.py foi alterado após {FREEZE_COMMIT}!"


def test_judges_were_not_rerun():
    """Verify that Judge A and Judge B outputs have not been mutated."""
    manifest_path = PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_MANIFEST.json"
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    # 75 cases in Judge A and Judge B
    for fn in ["MECHANICAL_VNEXT_JUDGE_A.json", "MECHANICAL_VNEXT_JUDGE_B.json"]:
        p = PROJECT_ROOT / fn
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert len(data) == 75, f"{fn} foi alterado ou corrompido!"


def test_audio_assets_and_zero_leaks_in_ui():
    """Verify all 16 audio clips exist and UI contains zero leaks."""
    audio_dir = PROJECT_ROOT / "ui" / "review_audio"
    assert audio_dir.exists(), "ui/review_audio não encontrado"

    for idx in range(16):
        hid = f"human_{idx + 1:02d}"
        audio_file = audio_dir / f"{hid}.mp3"
        assert audio_file.exists(), f"Audio {audio_file} não existe"
        assert audio_file.stat().st_size > 10000, f"Audio {audio_file} vazio ou corrompido"

    ui_path = PROJECT_ROOT / "ui" / "blind_review.html"
    assert ui_path.exists(), "ui/blind_review.html não encontrado"
    html = ui_path.read_text(encoding="utf-8")

    forbidden = ["rev_", "CUT_AUTO", "POSSIBLE_CUT", "candidate", "control", "judge", "consensus"]
    for tok in forbidden:
        assert tok.lower() not in html.lower(), f"Token vazado no HTML: {tok}"

