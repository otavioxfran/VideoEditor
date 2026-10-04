import os
import sys
import json
import time
import shutil
import hashlib
from pathlib import Path
from typing import Dict, Any, List

# Ensure project root in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from starlette.testclient import TestClient
from video_editor.server.app import app
from video_editor.core.job_manager import JobManager

JOB_A_ID = "2026-09-26_22-22-22_2026-09-30_235518"
JOB_B_ID = "2026-09-26_22-44-37_2026-09-30_235230"


def compute_file_sha256(path: Path) -> str:
    if not path.exists():
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


class ProductSmokeHarness:
    def __init__(self, mode: str = "PRE"):
        self.mode = mode.upper()
        self.jm = JobManager()
        self.job_a = self.jm.get_job_context(JOB_A_ID)
        self.job_b = self.jm.get_job_context(JOB_B_ID)
        self.client = TestClient(app)
        self.backups = {}
        self.raw_baselines = {}
        self.created_render_files = []

    def _snapshot_file(self, path: Path) -> Dict[str, Any]:
        if not path.exists():
            return {"exists": False, "bytes": None, "sha256": ""}
        content = path.read_bytes()
        return {
            "exists": True,
            "bytes": content,
            "sha256": hashlib.sha256(content).hexdigest()
        }

    def _restore_file(self, path: Path, snapshot: Dict[str, Any]) -> bool:
        if not snapshot["exists"]:
            if path.exists():
                path.unlink()
            return True
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(snapshot["bytes"])
        cur_hash = compute_file_sha256(path)
        return cur_hash == snapshot["sha256"]

    def setup(self):
        # 1. Baseline raw videos in D:\Videos
        for job_ctx in [self.job_a, self.job_b]:
            raw_path = job_ctx.input_video
            stat = raw_path.stat()
            self.raw_baselines[job_ctx.job_id] = {
                "path": str(raw_path),
                "size_bytes": stat.st_size,
                "mtime": stat.st_mtime,
                "sha256": compute_file_sha256(raw_path)
            }

        # 2. Snapshot mutable artifacts for Job A and Job B
        for job_ctx in [self.job_a, self.job_b]:
            jid = job_ctx.job_id
            self.backups[jid] = {
                "decisions": self._snapshot_file(job_ctx.decisions_json_path),
                "markers": self._snapshot_file(job_ctx.analysis_dir / "markers.json"),
                "manifest": self._snapshot_file(job_ctx.job_dir / "job_manifest.json")
            }

    def teardown(self) -> Dict[str, Any]:
        restore_results = {}
        # 1. Clean any created renders
        for p in self.created_render_files:
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass

        # 2. Restore all backed-up files byte for byte
        for job_ctx in [self.job_a, self.job_b]:
            jid = job_ctx.job_id
            b = self.backups[jid]
            d_ok = self._restore_file(job_ctx.decisions_json_path, b["decisions"])
            m_ok = self._restore_file(job_ctx.analysis_dir / "markers.json", b["markers"])
            man_ok = self._restore_file(job_ctx.job_dir / "job_manifest.json", b["manifest"])
            restore_results[jid] = {
                "decisions_restored_clean": d_ok,
                "markers_restored_clean": m_ok,
                "manifest_restored_clean": man_ok
            }

        # 3. Check raw video invariance in D:\Videos
        raw_check = {}
        for job_ctx in [self.job_a, self.job_b]:
            jid = job_ctx.job_id
            raw_path = job_ctx.input_video
            cur_stat = raw_path.stat()
            base = self.raw_baselines[jid]
            cur_hash = compute_file_sha256(raw_path)

            raw_check[jid] = {
                "size_unchanged": cur_stat.st_size == base["size_bytes"],
                "mtime_unchanged": cur_stat.st_mtime == base["mtime"],
                "sha256_unchanged": cur_hash == base["sha256"],
                "raw_path": str(raw_path)
            }

        return {
            "restores": restore_results,
            "raw_video_invariance": raw_check
        }

    def run(self) -> Dict[str, Any]:
        results = {
            "mode": self.mode,
            "timestamp": time.time(),
            "job_a_id": JOB_A_ID,
            "job_b_id": JOB_B_ID,
            "steps": {}
        }

        try:
            self.setup()

            # --- STEP 1: LOAD PROJECT A & B ---
            if self.mode == "PRE":
                # In legacy mode, test select + get_project
                res_sel_a = self.client.post(f"/api/jobs/{JOB_A_ID}/select")
                res_proj_a = self.client.get(f"/api/project?job_id={JOB_A_ID}")
                if res_proj_a.status_code != 200:
                    res_proj_a = self.client.get("/api/project")

                res_sel_b = self.client.post(f"/api/jobs/{JOB_B_ID}/select")
                res_proj_b = self.client.get(f"/api/project?job_id={JOB_B_ID}")
                if res_proj_b.status_code != 200:
                    res_proj_b = self.client.get("/api/project")
                # Reselect A for subsequent legacy calls
                self.client.post(f"/api/jobs/{JOB_A_ID}/select")
            else:
                # In MINIMAL_V1 mode, explicit job_id without needing select
                res_proj_a = self.client.get(f"/api/project?job_id={JOB_A_ID}")
                res_proj_b = self.client.get(f"/api/project?job_id={JOB_B_ID}")

            results["steps"]["load_project"] = {
                "job_a_status": res_proj_a.status_code,
                "job_a_has_segments": len(res_proj_a.json().get("segments", [])) > 0,
                "job_b_status": res_proj_b.status_code,
                "job_b_has_segments": len(res_proj_b.json().get("segments", [])) > 0,
                "different_segments_count": (
                    len(res_proj_a.json().get("segments", [])) !=
                    len(res_proj_b.json().get("segments", []))
                )
            }

            # --- STEP 2: VIDEO STREAMING WITH RANGE ---
            if self.mode == "PRE":
                self.client.post(f"/api/jobs/{JOB_A_ID}/select")
                stream_a = self.client.get("/api/video/stream?view=source", headers={"Range": "bytes=0-1023"})
                self.client.post(f"/api/jobs/{JOB_B_ID}/select")
                stream_b = self.client.get("/api/video/stream?view=source", headers={"Range": "bytes=0-1023"})
                self.client.post(f"/api/jobs/{JOB_A_ID}/select")
            else:
                stream_a = self.client.get(f"/api/video/stream?job_id={JOB_A_ID}&view=source", headers={"Range": "bytes=0-1023"})
                stream_b = self.client.get(f"/api/video/stream?job_id={JOB_B_ID}&view=source", headers={"Range": "bytes=0-1023"})

            results["steps"]["video_stream"] = {
                "job_a_status": stream_a.status_code,
                "job_a_bytes_len": len(stream_a.content),
                "job_b_status": stream_b.status_code,
                "job_b_bytes_len": len(stream_b.content),
                "range_supported": stream_a.status_code == 206 and stream_b.status_code == 206
            }

            # --- STEP 3: VIRTUAL TIMELINE CALCULATION ---
            proj_a_data = res_proj_a.json()
            segs_a = proj_a_data.get("segments", [])
            cuts_a = [s for s in segs_a if s.get("status") in ("CUT_AUTO", "CUT")]
            keeps_a = [s for s in segs_a if s.get("status") not in ("CUT_AUTO", "CUT")]

            results["steps"]["virtual_timeline"] = {
                "total_segments": len(segs_a),
                "auto_cuts_count": len(cuts_a),
                "keep_segments_count": len(keeps_a),
                "silences_count": len(proj_a_data.get("silences", []))
            }

            # --- STEP 4: OVERRIDE & RELOAD PERSISTENCE (JOB A) ---
            target_seg = next((s for s in segs_a if s.get("status") == "CUT_AUTO"), segs_a[0])
            target_id = target_seg["id"]
            orig_status = target_seg.get("status")
            new_status = "KEEP" if orig_status != "KEEP" else "CUT"

            # Capture Job B hash before override on Job A
            job_b_hash_before = compute_file_sha256(self.job_b.decisions_json_path)

            if self.mode == "PRE":
                self.client.post(f"/api/jobs/{JOB_A_ID}/select")
                override_res = self.client.post("/api/project/override", json={
                    "job_id": JOB_A_ID,
                    "segment_id": target_id,
                    "action": new_status,
                    "notes": "Smoke test override"
                })
                # Reload project
                reload_res = self.client.get(f"/api/project?job_id={JOB_A_ID}")
                if reload_res.status_code != 200:
                    reload_res = self.client.get("/api/project")
            else:
                expected_rev = proj_a_data.get("decision_revision", 0)
                override_res = self.client.post("/api/project/override", json={
                    "job_id": JOB_A_ID,
                    "expected_revision": expected_rev,
                    "segment_id": target_id,
                    "action": new_status,
                    "notes": "Smoke test override"
                })
                reload_res = self.client.get(f"/api/project?job_id={JOB_A_ID}")

            reloaded_segs = reload_res.json().get("segments", [])
            reloaded_target = next((s for s in reloaded_segs if s["id"] == target_id), {})
            persisted_status = reloaded_target.get("status")

            # Check Job B hash after override on Job A
            job_b_hash_after = compute_file_sha256(self.job_b.decisions_json_path)

            results["steps"]["override_and_cross_job"] = {
                "override_status_code": override_res.status_code,
                "target_segment_id": target_id,
                "original_status": orig_status,
                "requested_status": new_status,
                "persisted_status": persisted_status,
                "override_persisted": persisted_status == new_status,
                "job_b_untouched": job_b_hash_before == job_b_hash_after
            }

            # --- STEP 5: MARKER M (JOB A) ---
            marker_ts = 15.5
            marker_res = self.client.post(f"/api/jobs/{JOB_A_ID}/markers", json={
                "markers": [{"id": "smk_01", "time": marker_ts, "label": "SMOKE_MARKER"}]
            })
            get_markers_res = self.client.get(f"/api/jobs/{JOB_A_ID}/markers")
            markers_raw = get_markers_res.json()
            if isinstance(markers_raw, list):
                markers_list = markers_raw
            elif isinstance(markers_raw, dict):
                markers_list = markers_raw.get("markers", [])
            else:
                markers_list = []
            marker_persisted = any(m.get("label") == "SMOKE_MARKER" for m in markers_list)

            results["steps"]["marker"] = {
                "save_status_code": marker_res.status_code,
                "get_status_code": get_markers_res.status_code,
                "marker_persisted": marker_persisted
            }

            # --- STEP 6: RENDER EXECUTION (JOB A) ---
            # Existing renders before test
            renders_before = set(self.job_a.output_dir.glob("output_roughcut_v*.mp4"))

            if self.mode == "PRE":
                render_res = self.client.post("/api/render", json={"job_id": JOB_A_ID})
            else:
                render_res = self.client.post("/api/render", json={"job_id": JOB_A_ID})

            renders_after = set(self.job_a.output_dir.glob("output_roughcut_v*.mp4"))
            new_renders = list(renders_after - renders_before)
            self.created_render_files.extend(new_renders)

            render_success = render_res.status_code == 200 and len(new_renders) > 0
            rendered_video_size = new_renders[0].stat().st_size if new_renders else 0

            results["steps"]["render"] = {
                "render_status_code": render_res.status_code,
                "render_success": render_success,
                "new_render_file": str(new_renders[0].name) if new_renders else None,
                "rendered_video_size_bytes": rendered_video_size,
                "valid_mp4": rendered_video_size > 1000
            }

        except Exception as ex:
            results["error"] = str(ex)
            import traceback
            results["traceback"] = traceback.format_exc()

        finally:
            teardown_meta = self.teardown()
            results["teardown"] = teardown_meta

        # Calculate overall verdict
        s = results.get("steps", {})
        all_passed = (
            s.get("load_project", {}).get("job_a_status") == 200 and
            s.get("load_project", {}).get("job_b_status") == 200 and
            s.get("video_stream", {}).get("range_supported") is True and
            s.get("override_and_cross_job", {}).get("override_persisted") is True and
            s.get("override_and_cross_job", {}).get("job_b_untouched") is True and
            s.get("marker", {}).get("marker_persisted") is True and
            s.get("render", {}).get("render_success") is True and
            all(r["size_unchanged"] and r["mtime_unchanged"] for r in results.get("teardown", {}).get("raw_video_invariance", {}).values()) and
            all(r["decisions_restored_clean"] and r["markers_restored_clean"] for r in results.get("teardown", {}).get("restores", {}).values())
        )
        results["overall_pass"] = all_passed
        return results


def main():
    mode = sys.argv[1].upper() if len(sys.argv) > 1 else "PRE"
    out_name = f"MINIMAL_V1_{mode}_RESET_SMOKE.json" if mode == "PRE" else f"MINIMAL_V1_POST_PHASE1_SMOKE.json"
    harness = ProductSmokeHarness(mode=mode)
    res = harness.run()
    out_path = PROJECT_ROOT / out_name
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)

    print(f"Product Smoke [{mode}] Completed! Overall Pass: {res.get('overall_pass')}")
    print(f"Results written to: {out_path}")
    if not res.get("overall_pass"):
        print("FAILURES:")
        print(json.dumps(res, indent=2))
        sys.exit(1)


if __name__ == "__main__":
    main()
