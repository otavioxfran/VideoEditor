"""
scripts/extract_review_audio.py
===============================
Extracts short audio clips for the 16 final human audit cases.
Uses FFmpeg strictly for READ of the raw video in D:\\Videos.
Saves audio clips in ui/review_audio/human_01.mp3 ... human_16.mp3.
Filenames strictly contain ONLY human_review_id.
"""

import sys
import json
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from video_editor.core.job_manager import JobManager

AUDIO_DIR = PROJECT_ROOT / "ui" / "review_audio"


def main():
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)

    with open(PROJECT_ROOT / "MECHANICAL_VNEXT_FINAL_HUMAN_AUDIT_REVEAL.json", "r", encoding="utf-8") as f:
        final_reveal = json.load(f)

    with open(PROJECT_ROOT / "MECHANICAL_VNEXT_REVIEW_REVEAL.json", "r", encoding="utf-8") as f:
        orig_reveal = {r["review_id"]: r for r in json.load(f)}

    jm = JobManager()

    print(f"Extracting {len(final_reveal)} audio clips to {AUDIO_DIR}...")

    extracted_count = 0
    for item in final_reveal:
        hid = item["human_review_id"]
        orig_rid = item["original_review_id"]
        orig = orig_reveal[orig_rid]
        jid = orig["job_id"]
        ctx = jm.get_job_context(jid)

        raw_video = ctx.input_video
        if not raw_video.exists():
            raise FileNotFoundError(f"Raw video não encontrado: {raw_video}")

        with open(ctx.decisions_json_path, "r", encoding="utf-8") as f:
            dec = json.load(f)
        segs = {s["id"]: s for s in dec["segments"]}

        seg_a = segs[orig["segment_pair"]["previous_segment_id"]]
        seg_b = segs[orig["segment_pair"]["current_segment_id"]]

        # ~2s before start of A to ~2s after end of B
        t_start = max(0.0, float(seg_a["start_time"]) - 2.0)
        t_end = float(seg_b["end_time"]) + 2.0

        out_mp3 = AUDIO_DIR / f"{hid}.mp3"

        # FFmpeg command: strictly read raw_video, output to project directory
        cmd = [
            "ffmpeg",
            "-y",
            "-ss", f"{t_start:.3f}",
            "-to", f"{t_end:.3f}",
            "-i", str(raw_video),
            "-vn",
            "-c:a", "libmp3lame",
            "-q:a", "2",
            str(out_mp3)
        ]

        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"Erro no FFmpeg para {hid}:\n{res.stderr}")

        if not out_mp3.exists() or out_mp3.stat().st_size == 0:
            raise RuntimeError(f"Arquivo gerado inválido: {out_mp3}")

        extracted_count += 1
        print(f"[{extracted_count:02d}/16] {hid}.mp3 gerado ({t_start:.1f}s - {t_end:.1f}s, {out_mp3.stat().st_size // 1024} KB)")

    print("==================================================")
    print("ALL 16 AUDIO CLIPS EXTRACTED SUCCESSFULLY")
    print(f"Target Directory: {AUDIO_DIR}")
    print("==================================================")


if __name__ == "__main__":
    main()
