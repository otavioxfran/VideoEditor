"""Create local evaluation edits and verify sources/baselines; never approve human quality."""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import requests
from video_editor import storage
from video_editor.jobs import file_digest
from video_editor.safety import source_identity


def request(path, body=None):
    if body is None:
        for attempt in range(20):
            try:
                response = requests.get("http://127.0.0.1:8765/api" + path, timeout=30)
                break
            except requests.ConnectionError:
                if attempt == 19:
                    raise
                time.sleep(0.5)
    else:
        response = requests.post(
            "http://127.0.0.1:8765/api" + path, json=body, timeout=60
        )
    response.raise_for_status()
    return response.json()


def run(parents, output, send_text=False, identity_only=False):
    results = []
    for parent in parents:
        info = request("/jobs/" + parent)
        edit = request("/jobs/" + parent + "/edit")
        original = Path(info["source"]["path"])
        before = source_identity(original) if identity_only else file_digest(original)
        baseline = {
            name: file_digest(ROOT / "jobs" / parent / name)
            for name in ("job.json", "transcript.json", "edit.json", "suggestions.json")
        }
        child = request(
            "/jobs/" + parent + "/automatic/evaluation",
            dict(expected_revision=edit["edit"]["revision"],send_text=send_text),
        )
        jid = child["job_id"]
        print("Edição experimental: " + jid + " · " + child["name"], flush=True)
        previous = None
        while True:
            state = request("/jobs/" + jid + "/automatic")
            if state["state"] != previous:
                print(jid[:8] + ": " + state["state"], flush=True)
                previous = state["state"]
            if state["state"] in ("complete", "failed"):
                break
            time.sleep(2)
        report = state.get("report", {})
        intact = baseline == {
            name: file_digest(ROOT / "jobs" / parent / name) for name in baseline
        }
        raw_intact = before == (source_identity(original) if identity_only else file_digest(original))
        result = dict(
            parent_job_id=parent,
            evaluation_job_id=jid,
            state=state["state"],
            error=state.get("error"),
            original_unchanged=raw_intact,
            original_verification='size_mtime_inode' if identity_only else 'sha256',
            baseline_unchanged=intact,
            mode=state["options"]["mode"],
            cuts=report.get("applied"),
            removed_seconds=report.get("removed_seconds"),
            result=report.get("result"),
            contextual_cuts=report.get('contextual_applied',0),
            editorial_delivery=report.get('editorial_delivery'),
            provider=report.get('provider'),
            contextual_state=report.get('contextual',{}).get('state'),
            coherence_state=report.get('sequence_audit',{}).get('state'),
            timings=state.get("timings"),
            human_acceptance="pending",
            editor_url="http://127.0.0.1:8765/editor.html?job_id=" + jid,
            mp4=None,
            srt=None,
            report=str(ROOT / "jobs" / jid / "automatic_report.json"),
        )
        if state.get("render_id"):
            render_id = state["render_id"]
            metadata = request("/jobs/" + jid + "/exports/" + render_id)
            result["export_status"] = metadata["status"]
            result["export_media"] = metadata.get("media")
            result["mp4"] = str(
                ROOT / "jobs" / jid / "exports" / render_id / "video.mp4"
            )
            result["srt"] = str(
                ROOT / "jobs" / jid / "exports" / render_id / "subtitles.srt"
            )
        results.append(result)
        storage.write(
            output,
            dict(
                runs=results, created_at=storage.now(), automatic_human_approvals=False
            ),
        )
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if state["state"] != "complete" or not intact or not raw_intact:
            return False
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", action="append", required=True)
    parser.add_argument(
        "--output", default=str(ROOT / "scratch/evaluation-renders.json")
    )
    parser.add_argument("--send-text", action="store_true", help="Autoriza a análise textual Gemini nestes jobs de avaliação.")
    parser.add_argument('--identity-only', action='store_true', help='Verifica a identidade registrada da fonte em vez de reler o vídeo inteiro para SHA-256; mantém hashes dos JSONs anteriores.')
    args = parser.parse_args()
    raise SystemExit(0 if run(args.parent, args.output, args.send_text,args.identity_only) else 1)
