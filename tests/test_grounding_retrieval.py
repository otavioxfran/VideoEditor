import io
import time
import socket
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import pytest

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, DictionaryObject

from video_editor.grounding.research_provider import (
    HttpResearchProvider, FetchResult, parse_fetch_result_to_chunks
)
from video_editor.grounding.research_index import ResearchIndex
from video_editor.grounding.schema import SourceState, SourceKind


def generate_minimal_pdf_bytes(text: str) -> bytes:
    """Generates a real minimal PDF file with extractable text for testing."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 50 250 Td ({text}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)

    font_dict = DictionaryObject()
    f1 = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica")
    })
    font_dict[NameObject("/F1")] = writer._add_object(f1)
    resources = DictionaryObject({NameObject("/Font"): font_dict})
    page[NameObject("/Resources")] = writer._add_object(resources)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class MockRetrievalHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/article.html":
            content = (
                "<!DOCTYPE html><html><head><title>Relatório Econômico</title></head><body>"
                "<h1>Produtividade no Brasil</h1>"
                "<p>A produtividade do trabalhador brasileiro permaneceu estagnada nas últimas quatro décadas.</p>"
                "<h2>Comparação Internacional</h2>"
                "<p>Enquanto um trabalhador nos Estados Unidos produz cerca de quatro vezes mais por hora trabalhada, "
                "a média do Brasil equivale a um quarto da produtividade americana segundo dados consolidados.</p>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/article.html")
            self.end_headers()

        elif self.path == "/document.pdf":
            pdf_bytes = generate_minimal_pdf_bytes("Relatorio Oficial CVM")
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(pdf_bytes)))
            self.end_headers()
            self.wfile.write(pdf_bytes)

        elif self.path == "/corrupt.pdf":
            corrupt_bytes = b"%PDF-1.4 corrupt invalid stream bytes without eof"
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(corrupt_bytes)))
            self.end_headers()
            self.wfile.write(corrupt_bytes)

        elif self.path == "/duplicate_content":
            # Exact same content as article.html
            content = (
                "<!DOCTYPE html><html><head><title>Relatório Econômico</title></head><body>"
                "<h1>Produtividade no Brasil</h1>"
                "<p>A produtividade do trabalhador brasileiro permaneceu estagnada nas últimas quatro décadas.</p>"
                "<h2>Comparação Internacional</h2>"
                "<p>Enquanto um trabalhador nos Estados Unidos produz cerca de quatro vezes mais por hora trabalhada, "
                "a média do Brasil equivale a um quarto da produtividade americana segundo dados consolidados.</p>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        else:
            self.send_response(404)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"404 Not Found")

    def log_message(self, format, *args):
        # Silence standard HTTP logging during test runs
        pass


@pytest.fixture(scope="module")
def local_http_server():
    """Starts a local HTTPServer on an ephemeral port in a daemon thread."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    server = HTTPServer(("127.0.0.1", port), MockRetrievalHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    base_url = f"http://127.0.0.1:{port}"

    yield base_url

    server.shutdown()
    server.server_close()


def test_retrieval_200_html_with_snapshot_and_evidence_chunks(local_http_server, tmp_path):
    """Tests HTTP 200 retrieval of HTML, immutable SHA256 snapshot, and EvidenceChunk parsing."""
    docs_dir = tmp_path / "research" / "documents"
    provider = HttpResearchProvider(allow_local=True)

    url = f"{local_http_server}/article.html"
    res: FetchResult = provider.fetch(url, snapshot_dir=docs_dir)

    assert res.is_success is True
    assert res.http_status == 200
    assert "html" in res.content_type
    assert res.raw_size > 0
    assert len(res.sha256) == 64
    assert res.snapshot_path is not None

    # Check snapshot on disk
    snap_file = Path(res.snapshot_path)
    assert snap_file.exists()
    assert snap_file.name == f"{res.sha256}.html"
    assert snap_file.read_bytes() == res.raw_bytes

    # Parse to evidence chunks
    chunks = parse_fetch_result_to_chunks("source_produtividade", res)
    assert len(chunks) >= 2
    assert any("produtividade do trabalhador" in ch.text.lower() for ch in chunks)
    assert any("estados unidos" in ch.text.lower() for ch in chunks)

    for ch in chunks:
        assert ch.snapshot_sha256 == res.sha256
        assert ch.source_id == "source_produtividade"
        assert ch.end_offset > ch.start_offset
        assert ch.parser_name == "BeautifulSoup4/html.parser"
        assert ch.parsed_text_sha256 is not None


def test_retrieval_redirect_following(local_http_server, tmp_path):
    """Tests redirect following (302 -> 200) and final_url preservation."""
    docs_dir = tmp_path / "research" / "documents"
    provider = HttpResearchProvider(allow_local=True)

    url = f"{local_http_server}/redirect"
    res: FetchResult = provider.fetch(url, snapshot_dir=docs_dir)

    assert res.is_success is True
    assert res.http_status == 200
    assert res.requested_url == url
    assert res.final_url == f"{local_http_server}/article.html"
    assert res.raw_size > 0


def test_retrieval_404_not_found(local_http_server, tmp_path):
    """Tests HTTP 404 handling without crashing and proper error state."""
    docs_dir = tmp_path / "research" / "documents"
    provider = HttpResearchProvider(allow_local=True)

    url = f"{local_http_server}/nao_existe.html"
    res: FetchResult = provider.fetch(url, snapshot_dir=docs_dir)

    assert res.is_success is False
    assert res.http_status == 404
    assert res.snapshot_path is None
    assert "404" in (res.error_message or "")


def test_retrieval_200_pdf_and_page_number_tracking(local_http_server, tmp_path):
    """Tests PDF fetch, snapshotting as .pdf, and page_number preservation in EvidenceChunk."""
    docs_dir = tmp_path / "research" / "documents"
    provider = HttpResearchProvider(allow_local=True)

    url = f"{local_http_server}/document.pdf"
    res: FetchResult = provider.fetch(url, snapshot_dir=docs_dir)

    assert res.is_success is True
    assert res.http_status == 200
    assert "pdf" in res.content_type
    assert res.snapshot_path.endswith(".pdf")

    # Chunks from PDF must have page_number set
    chunks = parse_fetch_result_to_chunks("source_pdf_test", res)
    assert len(chunks) >= 1
    for ch in chunks:
        assert ch.page_number is not None
        assert ch.snapshot_sha256 == res.sha256
        assert ch.parser_name == "pypdf/PdfReader"


def test_retrieval_corrupt_document_fallback(local_http_server, tmp_path):
    """Tests corrupted document handling without crashing."""
    docs_dir = tmp_path / "research" / "documents"
    provider = HttpResearchProvider(allow_local=True)

    url = f"{local_http_server}/corrupt.pdf"
    res: FetchResult = provider.fetch(url, snapshot_dir=docs_dir)

    assert res.is_success is True
    chunks = parse_fetch_result_to_chunks("source_corrupt", res)
    assert isinstance(chunks, list)


def test_duplicate_content_hash_deduplication(local_http_server, tmp_path):
    """Tests that identical content from different URLs yields identical snapshot SHA256."""
    docs_dir = tmp_path / "research" / "documents"
    provider = HttpResearchProvider(allow_local=True)

    res1 = provider.fetch(f"{local_http_server}/article.html", snapshot_dir=docs_dir)
    res2 = provider.fetch(f"{local_http_server}/duplicate_content", snapshot_dir=docs_dir)

    assert res1.sha256 == res2.sha256
    matching_files = list(docs_dir.glob(f"{res1.sha256}.*"))
    assert len(matching_files) == 1


def test_research_index_ingest_url_integration(local_http_server, tmp_path):
    """Tests full ResearchIndex integration: fetch, snapshot, index chunks, and save sources.json."""
    r_dir = tmp_path / "research"
    index = ResearchIndex(research_dir=r_dir, provider=HttpResearchProvider(allow_local=True))

    url = f"{local_http_server}/article.html"
    source = index.ingest_url(
        url=url,
        title="Produtividade Brasil e EUA",
        publisher="Observatório da Produtividade",
        source_kind=SourceKind.ACADEMIC,
        authority_level=3,
        search_id="search_test_123",
        search_query="produtividade brasil eua",
        selected_result_rank=1,
        allow_local=True
    )

    assert source.state == SourceState.SOURCE_SNAPSHOTTED
    assert source.raw_size > 0
    assert len(source.chunks) >= 2
    assert source.source_kind == SourceKind.ACADEMIC
    assert source.authority_level == 3
    assert source.search_id == "search_test_123"
    assert source.selected_result_rank == 1
    assert Path(source.snapshot_path).exists()

    relevant = index.retrieve_relevant_chunks("produtividade trabalhador americano", top_k=2)
    assert len(relevant) >= 1
    assert "produtividade" in relevant[0].text.lower()


# ==============================================================================
# SSRF & DOCUMENT SECURITY TESTS
# ==============================================================================

def test_ssrf_blocks_localhost_in_production_mode():
    """In production mode (allow_local=False), localhost must be blocked."""
    provider = HttpResearchProvider(allow_local=False)
    res = provider.fetch("http://localhost:8080/test")
    assert res.is_success is False
    assert "SSRF_BLOCKED" in (res.error_message or "")


def test_ssrf_blocks_private_ip_in_production_mode():
    """In production mode, loopback/private IPs like 127.0.0.1 must be blocked."""
    provider = HttpResearchProvider(allow_local=False)
    res = provider.fetch("http://127.0.0.1:8080/test")
    assert res.is_success is False
    assert "SSRF_BLOCKED" in (res.error_message or "")


def test_ssrf_blocks_cloud_metadata_ip():
    """AWS/GCP/Azure link-local metadata IP 169.254.169.254 must be blocked."""
    provider = HttpResearchProvider(allow_local=False)
    res = provider.fetch("http://169.254.169.254/latest/meta-data/")
    assert res.is_success is False
    assert "SSRF_BLOCKED" in (res.error_message or "")


def test_ssrf_blocks_disallowed_schemes():
    """file://, ftp:// must be rejected immediately."""
    provider = HttpResearchProvider()
    res = provider.fetch("file:///etc/passwd")
    assert res.is_success is False
    assert "SSRF_BLOCKED" in (res.error_message or "")


def test_ssrf_blocks_urls_with_credentials():
    """URLs with user credentials (user:pass@host) must be rejected."""
    provider = HttpResearchProvider()
    res = provider.fetch("http://admin:secret@example.com")
    assert res.is_success is False
    assert "SSRF_BLOCKED" in (res.error_message or "")


def test_oversized_response_protection(local_http_server):
    """Responses exceeding max_response_bytes must be aborted."""
    provider = HttpResearchProvider(allow_local=True, max_response_bytes=50)
    res = provider.fetch(f"{local_http_server}/article.html")
    assert res.is_success is False
    assert "OVERSIZED_RESPONSE" in (res.error_message or "")


def test_live_search_batch_duckduckgo_or_wikipedia():
    """Tests that search() returns a real SearchResultBatch with search_id and results."""
    provider = HttpResearchProvider()
    batch = provider.search("Fundo Garantidor de Creditos", limit=3)
    assert batch.search_id.startswith("search_")
    assert batch.query == "Fundo Garantidor de Creditos"
    assert len(batch.results) >= 1
    top = batch.results[0]
    assert top.rank == 1
    assert len(top.title) > 0
    assert top.url.startswith("http")
