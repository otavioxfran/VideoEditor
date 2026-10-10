"""Verify actual MP4/SRT artifacts and retained transcript words, without human ratings."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from video_editor import media, storage
from video_editor.acceptance import policy_hash
from video_editor.export.subtitles import srt
from video_editor.timeline import digest


def verify(inputs, output):
    results = []
    for filename in inputs:
        for run in storage.read(filename)["runs"]:
            root = ROOT / "jobs" / run["evaluation_job_id"]
            report = storage.read(root / "automatic_report.json")
            state = storage.read(root / "automatic.json")
            assert (
                state["state"] == "complete" and report["policy_hash"] == policy_hash()
            )
            prefix = root / "exports" / state["render_id"]
            snapshot = storage.read(prefix / "snapshot.json")
            metadata = storage.read(prefix / "export.json")
            assert metadata["state"] == "complete" and metadata[
                "snapshot_digest"
            ] == digest(snapshot)
            assert snapshot["mode"] == "evaluation" and report["mode"] == "evaluation"
            intrusions = []
            for cut in report["applied_cuts"]:
                candidate = next(
                    s for s in report["suggestions"] if s["id"] == cut["id"]
                )
                allowed = set(candidate.get("removed_word_ids", []))
                for segment in snapshot["transcript"]["segments"]:
                    if (
                        segment["id"] in candidate.get("evidence", [])
                        and candidate["kind"] != "adaptive_silence"
                    ):
                        allowed.update(
                            w["id"]
                            for w in segment["words"]
                            if cut["start"] <= w["start"] and w["end"] <= cut["end"]
                        )
                    for word in segment["words"]:
                        if (
                            word["id"] not in allowed
                            and cut["start"] < word["end"]
                            and cut["end"] > word["start"]
                        ):
                            intrusions.append(word["id"])
            assert not intrusions, intrusions
            assert (prefix / "subtitles.srt").read_text(encoding="utf-8") == srt(
                snapshot["transcript"], snapshot["timeline"]
            )
            info = media.probe(prefix / "video.mp4")
            assert abs(info["duration"] - snapshot["timeline"]["duration"]) <= max(
                0.1, 2 / info["fps"]
            )
            assert (
                max(abs(info["video_start"]), abs(info["audio_start"]))
                <= 1 / info["fps"]
            )
            assert [info["width"], info["height"]] == [
                snapshot["media"]["width"],
                snapshot["media"]["height"],
            ]
            result = subprocess.run(
                [
                    media.binary("ffmpeg"),
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(prefix / "video.mp4"),
                    "-vn",
                    "-f",
                    "null",
                    "-",
                ],
                capture_output=True,
                timeout=120,
            )
            assert result.returncode == 0, result.stderr[-2000:]
            value = dict(
                job_id=root.name,
                cuts=len(report["applied_cuts"]),
                removed_seconds=report["removed_seconds"],
                word_intrusions=intrusions,
                srt_matches_backend=True,
                full_audio_decoded=True,
                policy_current=True,
                media=info,
                human_naturalness="not_rated",
                source_unchanged=run["original_unchanged"],
                baseline_unchanged=run["baseline_unchanged"],
                source_verification=run.get('original_verification','sha256'),
            )
            results.append(value)
            print(json.dumps(value, ensure_ascii=False), flush=True)
    storage.write(
        output,
        dict(checks=results, created_at=storage.now(), human_reviews_written=False),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True)
    parser.add_argument(
        "--output", default=str(ROOT / "scratch/evaluation-final-checks.json")
    )
    args = parser.parse_args()
    verify(args.input, args.output)
