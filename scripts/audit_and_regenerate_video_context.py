#!/usr/bin/env python3
"""
FASE 1D.1 — VIDEO_CONTEXT CANONICAL REGENERATION & PROVENANCE AUDIT
Regenerates canonical VIDEO_CONTEXT across all target jobs using VideoBrainExtractor.
Enforces zero manual context text and documents full chain of custody.
"""

import sys
import json
import shutil
from pathlib import Path
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from video_editor.brain.context_extractor import VideoBrainExtractor
from video_editor.brain.cache import compute_sha256
from video_editor.brain.schema import VideoContextDoc, validate_video_context_provenance
from video_editor.artifacts.registry import ArtifactRegistry
from video_editor.artifacts.schema import ArtifactEnvelope, ProvenanceMode
from video_editor.artifacts.dag import compute_file_sha256

TARGET_JOBS = [
    {
        "id": "vorcaro_test_sample_2026-09-30_211927",
        "description": "Banco Master / FGC (Amostra Forense 5 Segmentos)",
        "is_fixture": True
    },
    {
        "id": "2026-09-26_21-22-22_2026-10-01_000634",
        "description": "Escândalo Banco Master / FGC (Vídeo Completo)",
        "is_fixture": False
    },
    {
        "id": "2026-09-26_21-53-36_2026-09-30_235949",
        "description": "Produtividade do Trabalho (Estagnação 40 anos)",
        "is_fixture": False
    },
    {
        "id": "2026-09-26_22-22-22_2026-09-30_235518",
        "description": "Ficar Rico Devagar (Pressa dos 20 anos)",
        "is_fixture": False
    },
    {
        "id": "2026-09-26_22-44-37_2026-09-30_235230",
        "description": "Bets e Casas de Apostas Online",
        "is_fixture": False
    },
    {
        "id": "2026-09-26_23-02-28_2026-09-30_222427",
        "description": "Igreja Pentecostal e Marketing da Fé",
        "is_fixture": False
    }
]

def main():
    audit_results = []
    extractor = VideoBrainExtractor()
    now_iso = datetime.now(timezone.utc).isoformat()

    for job_info in TARGET_JOBS:
        jid = job_info["id"]
        job_dir = Path("jobs") / jid
        if not job_dir.exists():
            continue

        vc_path = job_dir / "analysis" / "video_context.json"
        quarantine_path = job_dir / "analysis" / "video_context_manual_1d_quarantine.json"
        tr_path = job_dir / "transcript" / "transcript.json"

        # 1. Audit pre-existing context
        pre_existing_audit = {
            "existed": vc_path.exists(),
            "quarantined": quarantine_path.exists()
        }
        if vc_path.exists():
            try:
                raw_bytes = vc_path.read_bytes()
                pre_existing_audit["sha256"] = compute_file_sha256(vc_path)
                data = json.loads(raw_bytes.decode("utf-8"))
                pre_existing_doc = VideoContextDoc.model_validate(data)
                is_valid, reason = validate_video_context_provenance(pre_existing_doc, tr_path)
                pre_existing_audit["context_quality"] = pre_existing_doc.context_quality
                pre_existing_audit["provenance_valid"] = is_valid
                pre_existing_audit["invalidation_reason"] = reason

                # Quarantine if not already quarantined
                if not quarantine_path.exists():
                    shutil.copy2(vc_path, quarantine_path)
                    pre_existing_audit["quarantined_now"] = True
            except Exception as e:
                pre_existing_audit["error"] = str(e)

        # 2. Canonical Regeneration
        if tr_path.exists():
            segments = json.loads(tr_path.read_text(encoding="utf-8"))
        else:
            segments = []

        source_info_path = job_dir / "source_info.json"
        source_name = "input_original.mp4"
        if source_info_path.exists():
            try:
                s_data = json.loads(source_info_path.read_text(encoding="utf-8"))
                source_name = s_data.get("original_filename", source_name)
            except Exception:
                pass

        canonical_doc = extractor.extract_context(
            segments=segments,
            source_filename=source_name,
            job_dir=job_dir,
            force_refresh=True
        )

        # 3. Verify newly generated canonical doc
        is_canonical_valid, can_reason = validate_video_context_provenance(canonical_doc, tr_path)
        new_sha256 = compute_file_sha256(vc_path)

        # 4. Update ArtifactRegistry
        reg = ArtifactRegistry(job_dir)
        env = ArtifactEnvelope(
            artifact_id="video_context",
            artifact_type="VIDEO_CONTEXT",
            schema_version="1.0.0",
            engine_name="VideoBrain",
            engine_version="1.0.0",
            generated_at=canonical_doc.provenance.generated_at if canonical_doc.provenance else now_iso,
            content_hash=new_sha256,
            relative_path="analysis/video_context.json",
            provenance_mode=ProvenanceMode.UNKNOWN if canonical_doc.context_quality == "FALLBACK" else ProvenanceMode.REAL,
            provider="fallback" if canonical_doc.context_quality == "FALLBACK" else getattr(extractor.provider, "provider", "local"),
            model=extractor.provider.model_name
        )
        reg.register_artifact(env, relative_path="analysis/video_context.json")

        audit_results.append({
            "job_id": jid,
            "description": job_info["description"],
            "is_fixture": job_info["is_fixture"],
            "pre_existing_audit": pre_existing_audit,
            "canonical_regeneration": {
                "generated_at": now_iso,
                "context_quality": canonical_doc.context_quality,
                "generation_mode": canonical_doc.generation_record.generation_mode.value if canonical_doc.generation_record else "UNKNOWN",
                "provider_available": extractor.provider.is_available(),
                "transcript_hash": canonical_doc.provenance.transcript_hash if canonical_doc.provenance else "",
                "sha256": new_sha256,
                "provenance_valid": is_canonical_valid,
                "validation_status": can_reason or "VALID_CANONICAL_FALLBACK"
            }
        })

    report = {
        "report_type": "VIDEO_CONTEXT_PROVENANCE_AUDIT",
        "phase": "FASE_1D.1",
        "generated_at": now_iso,
        "total_jobs_audited": len(audit_results),
        "zero_manual_text_enforced": True,
        "jobs": audit_results
    }

    with open("VIDEO_CONTEXT_PROVENANCE_AUDIT.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print("Saved VIDEO_CONTEXT_PROVENANCE_AUDIT.json")

if __name__ == "__main__":
    main()
