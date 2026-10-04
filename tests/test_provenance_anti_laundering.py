import ast
import hashlib
from pathlib import Path
import pytest

from video_editor.grounding.schema import (
    ResearchSource, EvidenceChunk, SourceKind, SourceState
)
from video_editor.grounding.research_index import ResearchIndex
from video_editor.grounding.research_provider import FetchResult, parse_fetch_result_to_chunks


def test_anti_laundering_a_manual_text_plus_official_url_is_never_real(tmp_path):
    """
    Test A: manual text + official URL => NEVER REAL.
    Even if an official URL is provided, authoring text in Python must be tagged
    as MANUAL_FIXTURE, never REAL.
    """
    index = ResearchIndex(tmp_path)
    source = index.ingest_manual_text(
        source_id="bacen_statute_manual",
        publisher="Banco Central do Brasil",
        title="Estatuto do FGC",
        text="Texto inventado ou copiado manualmente em Python",
        url_or_path="https://www.bcb.gov.br/estatuto"
    )

    is_real, reason = source.is_real_external_source(base_dir=tmp_path)
    assert not is_real, f"Manual text was accepted as REAL: {reason}"
    assert source.provenance_mode in ("MANUAL_FIXTURE", "SYNTHETIC")
    assert source.validate_provenance_mode(base_dir=tmp_path) != "REAL"


def test_anti_laundering_b_manual_text_plus_valid_sha256_is_never_real(tmp_path):
    """
    Test B: manual text + valid SHA256 => NEVER REAL.
    Computing a real SHA256 of synthetic/manual text does not grant external provenance.
    """
    manual_content = "Texto local redigido por script de teste"
    computed_hash = hashlib.sha256(manual_content.encode("utf-8")).hexdigest()

    source = ResearchSource(
        source_id="src_synthetic_hash",
        title="Documento Forjado",
        publisher="Órgão Regulador",
        url_or_path="https://governo.gov.br/dados",
        requested_url="https://governo.gov.br/dados",
        final_url="https://governo.gov.br/dados",
        http_status=200,
        fetched_at="2026-10-03T12:00:00Z",
        sha256=computed_hash,
        raw_sha256=computed_hash,
        retrieval_provider="manual",
        is_fixture=True
    )

    is_real, reason = source.is_real_external_source(base_dir=tmp_path)
    assert not is_real, f"Source with retrieval_provider='manual' accepted as REAL: {reason}"
    assert source.validate_provenance_mode(base_dir=tmp_path) == "MANUAL_FIXTURE"


def test_anti_laundering_c_existing_chunks_concatenated_never_raw_source_snapshot(tmp_path):
    """
    Test C: existing chunks concatenated into file => NEVER RAW_SOURCE_SNAPSHOT.
    A file constructed from chunks lacks external network fetch provenance.
    """
    chunk1 = "Primeiro parágrafo de resumo editorial."
    chunk2 = "Segundo parágrafo com dados econômicos."
    concatenated = f"{chunk1}\n\n{chunk2}"

    fake_doc_path = tmp_path / "concatenated_snapshot.txt"
    fake_doc_path.write_text(concatenated, encoding="utf-8")
    doc_hash = hashlib.sha256(concatenated.encode("utf-8")).hexdigest()

    source = ResearchSource(
        source_id="src_concatenated",
        title="Documento Sintetizado",
        publisher="Fonte Externa Fictícia",
        url_or_path="https://noticias.com/artigo",
        requested_url="https://noticias.com/artigo",
        http_status=200,
        fetched_at="2026-10-03T12:00:00Z",
        snapshot_path=str(fake_doc_path),
        sha256=doc_hash,
        raw_sha256=doc_hash,
        retrieval_provider="manual",
        is_fixture=True
    )

    is_real, reason = source.is_real_external_source(base_dir=tmp_path)
    assert not is_real
    assert "manual" in reason.lower() or "fixture" in reason.lower()
    assert source.validate_provenance_mode(base_dir=tmp_path) != "REAL"


def test_anti_laundering_d_publisher_without_fetch_record_is_never_real(tmp_path):
    """
    Test D: ResearchSource with publisher="Banco Central" without fetch record => NEVER REAL.
    Declared metadata without fetch proof evaluates strictly to SOURCE_DECLARED_ONLY.
    """
    source = ResearchSource(
        source_id="src_bacen_declared",
        title="Norma CMN",
        publisher="Banco Central",
        url_or_path="https://www.bcb.gov.br/estatuto",
        requested_url="https://www.bcb.gov.br/estatuto",
        state=SourceState.SOURCE_DECLARED,
        fetched_at=None,
        http_status=None,
        snapshot_path=None
    )

    is_real, reason = source.is_real_external_source(base_dir=tmp_path)
    assert not is_real
    assert source.validate_provenance_mode(base_dir=tmp_path) == "SOURCE_DECLARED_ONLY"


def test_anti_laundering_e_real_source_snapshot_bytes_modified_invalidates_provenance(tmp_path):
    """
    Test E: REAL source snapshot bytes modified on disk => provenance invalid.
    Cryptographic verification ensures tampered bytes cannot masquerade as the authentic snapshot.
    """
    snap_file = tmp_path / "authentic_snapshot.html"
    authentic_bytes = b"<html><head><title>Dados Oficiais</title></head><body>Taxa Selic 10.5%</body></html>"
    snap_file.write_bytes(authentic_bytes)
    authentic_hash = hashlib.sha256(authentic_bytes).hexdigest()

    source = ResearchSource(
        source_id="src_authentic",
        title="Dados Oficiais",
        publisher="Diário Oficial da União",
        url_or_path="https://in.gov.br/materia/123",
        requested_url="https://in.gov.br/materia/123",
        final_url="https://in.gov.br/materia/123",
        http_status=200,
        fetched_at="2026-10-03T12:00:00Z",
        snapshot_path=str(snap_file),
        sha256=authentic_hash,
        raw_sha256=authentic_hash,
        retrieval_provider="httpx",
        is_fixture=False
    )

    # 1. Before tampering: should be verified REAL
    is_real, reason = source.is_real_external_source(base_dir=tmp_path)
    assert is_real, f"Authentic source failed initial validation: {reason}"
    assert source.validate_provenance_mode(base_dir=tmp_path) == "REAL"

    # 2. Tamper with bytes on disk
    snap_file.write_bytes(b"<html><body>Taxa Selic ALTERADA para 99%</body></html>")

    # 3. After tampering: must fail validation
    is_real_after, reason_after = source.is_real_external_source(base_dir=tmp_path)
    assert not is_real_after
    assert "mismatch" in reason_after.lower()
    assert source.validate_provenance_mode(base_dir=tmp_path) != "REAL"


def test_anti_laundering_f_fetch_real_snapshot_parser_chain_is_real(tmp_path):
    """
    Test F: fetch real -> snapshot exact bytes -> parser => REAL.
    Validates the end-to-end chain of authentic retrieval, byte snapshotting, and chunk derivation.
    """
    raw_html = b"<!DOCTYPE html><html><body><p>Artigo 1. O FGC garante creditos de ate 250 mil reais.</p></body></html>"
    raw_hash = hashlib.sha256(raw_html).hexdigest()

    snap_file = tmp_path / f"{raw_hash}.html"
    snap_file.write_bytes(raw_html)

    fetch_res = FetchResult(
        requested_url="https://www.fgc.org.br/garantia",
        final_url="https://www.fgc.org.br/garantia",
        http_status=200,
        fetched_at="2026-10-03T12:30:00Z",
        content_type="text/html",
        raw_bytes=raw_html,
        raw_size=len(raw_html),
        sha256=raw_hash,
        snapshot_path=str(snap_file),
        retrieval_provider="httpx",
        is_success=True
    )

    chunks = parse_fetch_result_to_chunks("src_fgc_live", fetch_res)
    assert len(chunks) > 0
    assert chunks[0].snapshot_sha256 == raw_hash
    assert chunks[0].parsed_text_sha256 is not None
    assert chunks[0].parser_name is not None

    source = ResearchSource(
        source_id="src_fgc_live",
        title="Garantia FGC",
        publisher="FGC Oficial",
        url_or_path="https://www.fgc.org.br/garantia",
        requested_url=fetch_res.requested_url,
        final_url=fetch_res.final_url,
        http_status=fetch_res.http_status,
        fetched_at=fetch_res.fetched_at,
        content_type=fetch_res.content_type,
        raw_size=fetch_res.raw_size,
        sha256=fetch_res.sha256,
        raw_sha256=fetch_res.sha256,
        raw_snapshot_sha256=fetch_res.sha256,
        parser_name=fetch_res.parser_name,
        parser_version=fetch_res.parser_version,
        parsed_text_sha256=fetch_res.parsed_text_sha256,
        snapshot_path=fetch_res.snapshot_path,
        retrieval_provider=fetch_res.retrieval_provider,
        state=SourceState.SOURCE_SNAPSHOTTED,
        chunks=chunks,
        is_fixture=False,
        provenance_mode="REAL"
    )

    is_real, reason = source.is_real_external_source(base_dir=tmp_path)
    assert is_real, f"Authentic fetched source failed validation: {reason}"
    assert source.validate_provenance_mode(base_dir=tmp_path) == "REAL"


def test_anti_laundering_g_runner_real_never_imports_tests():
    """
    Test G: runner real importing tests.* => fail architecture test/lint assertion.
    Guarantees production runner scripts/run_risk_1c_real_shadow.py does not import mocks or tests.*.
    """
    runner_path = Path("scripts/run_risk_1c_real_shadow.py")
    assert runner_path.exists(), "scripts/run_risk_1c_real_shadow.py must exist"

    code = runner_path.read_text(encoding="utf-8")
    tree = ast.parse(code, filename=str(runner_path))

    forbidden_imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("tests") or alias.name.startswith("test_"):
                    forbidden_imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module and (node.module.startswith("tests") or node.module.startswith("test_")):
                forbidden_imports.append(node.module)

    assert not forbidden_imports, (
        f"Architecture Violation: scripts/run_risk_1c_real_shadow.py imports forbidden test modules: {forbidden_imports}"
    )
