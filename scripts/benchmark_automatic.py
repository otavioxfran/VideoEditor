"""Measure real files in a separate workspace; never generate human approval labels."""

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from video_editor import storage, media, transcription
from video_editor.automatic import Automatic
from video_editor.export.service import Exports
from video_editor.jobs import Jobs, file_digest
from video_editor.models import PrepareConfig
from video_editor.performance import Monitor, selected_batch
from video_editor.pipeline import Pipeline
from video_editor.worker import Worker


def run(videos, output, export=True, workspace=None):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    jobs = Jobs(
        Path(workspace).resolve() if workspace else output / "jobs",
        Path(videos[0]).resolve().parent,
    )
    worker = Worker()
    pipeline = Pipeline(jobs)
    exports = Exports(jobs, worker)
    automatic = Automatic(
        jobs, worker, pipeline, exports, ROOT / "config/editorial_provider.local.json"
    )
    results = []
    with jobs.runtime_lock():
        try:
            for video in videos:
                source = Path(video).resolve()
                before = file_digest(source)
                info = media.probe(source)
                print(f"Iniciando {source.name} ({info['duration']:.2f} s)", flush=True)
                config = PrepareConfig(
                    batch_size=selected_batch(
                        ROOT / "config/asr_calibration.local.json"
                    ),
                    refine_uncertain=True,
                )
                job = jobs.create(source, config.model_dump())
                with Monitor() as monitor:
                    automatic.request(
                        job["job_id"], dict(send_text=False, export=export)
                    )
                    last = None
                    while True:
                        state = automatic.status(job["job_id"])
                        stage = (
                            jobs.info(job["job_id"])["stage"]
                            if state["state"] == "preparing"
                            else state["state"]
                        )
                        if stage != last:
                            print(f"{job['job_id'][:8]}: {stage}", flush=True)
                            last = stage
                        if state["state"] in ("complete", "failed"):
                            break
                        time.sleep(1)
                    worker.queue.join()
                state = automatic.status(job["job_id"])
                prepared = jobs.info(job["job_id"])
                value = dict(
                    source=str(source),
                    duration_seconds=info["duration"],
                    resolution=[info["width"], info["height"]],
                    job_id=job["job_id"],
                    state=state["state"],
                    error=state.get("error"),
                    timings=prepared.get("timings"),
                    automatic_timings=state.get("timings"),
                    measurement=monitor.result,
                    source_unchanged=before == file_digest(source),
                    human_acceptance="not_evaluated",
                )
                if jobs.path(job["job_id"], "transcript.json").exists():
                    value["asr"] = jobs.read(job["job_id"], "transcript.json").get(
                        "actual_config"
                    )
                results.append(value)
                storage.write(
                    output / "report.json",
                    dict(
                        runs=results,
                        requested_targets_minutes=[10, 30, 60],
                        observed_minutes=[
                            round(r["duration_seconds"] / 60, 2) for r in results
                        ],
                        quality="engineering_only_human_review_pending",
                        cohort="existing_sources_not_holdout",
                        workspace=str(jobs.root),
                        created_at=storage.now(),
                    ),
                )
                print(json.dumps(value, ensure_ascii=False), flush=True)
        finally:
            worker.close()
            transcription.release_model()
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", action="append", required=True)
    parser.add_argument("--output", default=str(ROOT / "scratch/automatic-benchmark"))
    parser.add_argument("--no-export", action="store_true")
    parser.add_argument(
        "--workspace",
        help="Workspace explicitamente escolhido; padrão é isolado dentro do relatório",
    )
    args = parser.parse_args()
    result = run(args.video, args.output, not args.no_export, args.workspace)
    raise SystemExit(
        0
        if all(r["state"] == "complete" and r["source_unchanged"] for r in result)
        else 1
    )
