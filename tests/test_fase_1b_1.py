import json
import pytest
from pathlib import Path
from video_editor.grounding.schema import (
    ClaimItem, ClaimType, VerificationStatus, RiskLevel,
    ResearchSource, EvidenceChunk, GroundingVerdict, GroundingEvaluation, SupportSpan
)
from video_editor.grounding.claim_ledger import ClaimLedgerManager
from video_editor.grounding.research_provider import (
    HttpResearchProvider, validate_destination_url
)
from video_editor.grounding.research_index import ResearchIndex
from video_editor.grounding.judge import GroundingJudge
from video_editor.core.llm.provider import LLMProvider, LLMResponse


class MockLLMProvider(LLMProvider):
    def __init__(self):
        super().__init__(model_name="mock-fase1b1")

    def generate_text(self, prompt: str, system_prompt=None, temperature=0.2) -> LLMResponse:
        return LLMResponse(raw_text="mock", provider="mock", model="mock")

    def generate_structured(self, prompt: str, schema, system_prompt=None, temperature=0.1):
        return schema()


# ==============================================================================
# 1. SEMANTIC SUPPORT SPAN TESTS (CASES A, B, C, D, E)
# ==============================================================================

def test_support_span_case_a_mention_does_not_support_crime_allegation():
    """
    Case A:
    Transcript/Span: "Banco Master apareceu na reportagem"
    Fabricated Claim: "Banco Master cometeu fraude"
    Mention span does NOT support fraud proposition.
    System must REJECT or mark INVALID_EXTRACTION.
    """
    segments = [
        {"id": 1, "start_time": 0.0, "end_time": 5.0, "transcript": "Banco Master apareceu na reportagem ontem à noite."}
    ]
    mgr = ClaimLedgerManager(provider=MockLLMProvider())
    full_transcript = "banco master apareceu na reportagem ontem à noite."

    # Fabricated claim with crime predicate
    c_fabricated = ClaimItem(
        id="claim_fab_001",
        text="Banco Master apareceu na reportagem ontem à noite.",
        claim_text_original="Banco Master apareceu na reportagem ontem à noite.",
        normalized_claim="Banco Master cometeu fraude financeira",
        claim_type=ClaimType.ALLEGATION,
        segment_ids=[1],
        support_spans=[SupportSpan(segment_id=1, exact_text="Banco Master apareceu na reportagem ontem à noite.", start_time=0.0, end_time=5.0)],
        support_span_text="Banco Master apareceu na reportagem ontem à noite."
    )

    validated = mgr._validate_support_span(c_fabricated, segments, full_transcript)
    assert validated.verification_status == VerificationStatus.INVALID_EXTRACTION
    assert validated.confidence == 0.0
    assert "predicado de ilícito" in validated.grounding_notes.lower() or "invalid_extraction" in validated.grounding_notes.lower()


def test_support_span_case_b_speech_verb_attribution():
    """
    Case B:
    "João disse que a empresa fraudou clientes"
    Atomic claim must carry:
    - claim_type == ATTRIBUTED
    - attribution == "João"
    """
    segments = [
        {"id": 1, "start_time": 10.0, "end_time": 15.0, "transcript": "João disse que a empresa fraudou clientes no ano passado."}
    ]
    mgr = ClaimLedgerManager(provider=MockLLMProvider())
    claims = mgr.extract_claims(segments)

    assert len(claims) >= 1
    c = claims[0]
    assert c.claim_type == ClaimType.ATTRIBUTED
    assert c.attribution is not None
    assert "joão" in c.attribution.lower() or "joao" in c.attribution.lower()
    assert c.source_required is True


def test_support_span_case_c_negated_accusation_not_affirmative():
    """
    Case C:
    "Eu não estou dizendo que X roubou dinheiro"
    Must NOT become an affirmative theft claim.
    Must be tagged NOT_CHECKABLE, source_required=False.
    """
    segments = [
        {"id": 1, "start_time": 20.0, "end_time": 25.0, "transcript": "Eu não estou dizendo que o diretor roubou dinheiro da empresa."}
    ]
    mgr = ClaimLedgerManager(provider=MockLLMProvider())
    claims = mgr.extract_claims(segments)

    for c in claims:
        assert c.claim_type == ClaimType.NOT_CHECKABLE
        assert c.source_required is False
        assert "negação" in c.normalized_claim.lower() or "ressalva" in c.normalized_claim.lower()


def test_support_span_case_d_hypothetical_conditional_not_factual():
    """
    Case D:
    "Se isso fosse fraude, seria um absurdo completo"
    Hypothetical/conditional statement must NOT convert into a factual assertion.
    Must be tagged NOT_CHECKABLE.
    """
    segments = [
        {"id": 1, "start_time": 30.0, "end_time": 35.0, "transcript": "Se isso fosse fraude, seria um absurdo completo."}
    ]
    mgr = ClaimLedgerManager(provider=MockLLMProvider())
    claims = mgr.extract_claims(segments)

    for c in claims:
        assert c.claim_type == ClaimType.NOT_CHECKABLE
        assert c.source_required is False
        assert "hipotético" in c.normalized_claim.lower()


def test_support_span_case_e_explicit_negation_preserved():
    """
    Case E:
    "Isso não foi fraude segundo a investigação inicial"
    Factual assertion of absence/negation of fraud is checkable with NEGATED polarity,
    NOT lumped into NOT_CHECKABLE!
    """
    from video_editor.grounding.schema import ClaimPolarity

    segments = [
        {"id": 1, "start_time": 40.0, "end_time": 45.0, "transcript": "Isso não foi fraude segundo a investigação inicial."}
    ]
    mgr = ClaimLedgerManager(provider=MockLLMProvider())
    claims = mgr.extract_claims(segments)

    assert len(claims) >= 1
    for c in claims:
        assert c.polarity == ClaimPolarity.NEGATED
        assert c.claim_type in (ClaimType.ATTRIBUTED, ClaimType.LEGAL_STATUS)
        assert c.source_required is True
        assert "negação" in c.normalized_claim.lower() or "ausência" in c.normalized_claim.lower()


# ==============================================================================
# 2. EVIDENCE CHUNK PROVENANCE & PARSED TEXT HASH TESTS
# ==============================================================================

def test_evidence_chunk_provenance_and_hash():
    """
    Ensures EvidenceChunk has:
    - parser_name
    - parser_version
    - parsed_text_sha256
    - start_offset and end_offset matching the parsed text
    """
    from video_editor.grounding.research_provider import (
        parse_fetch_result_to_chunks, FetchResult, SSRFBlockedError
    )
    import hashlib
    from datetime import datetime, timezone

    html_content = "<html><body><h1>Relatório Econômico</h1><p>A taxa de juros do país é de 10%.</p></body></html>"
    raw_b = html_content.encode("utf-8")
    fetch_res = FetchResult(
        requested_url="https://exemplo.org/relatorio",
        final_url="https://exemplo.org/relatorio",
        http_status=200,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        content_type="text/html",
        raw_bytes=raw_b,
        raw_size=len(raw_b),
        sha256=hashlib.sha256(raw_b).hexdigest()
    )

    chunks = parse_fetch_result_to_chunks(source_id="src_001", fetch_result=fetch_res)
    assert len(chunks) >= 1
    chunk = chunks[0]

    assert chunk.parser_name == "BeautifulSoup4/html.parser"
    assert "bs4-" in chunk.parser_version or "4." in chunk.parser_version
    assert chunk.parsed_text_sha256 is not None
    assert len(chunk.parsed_text_sha256) == 64
    assert chunk.start_offset >= 0
    assert chunk.end_offset > chunk.start_offset
    assert "taxa de juros" in chunk.text.lower()


# ==============================================================================
# 3. SSRF GUARDRAILS & RESOURCE LIMITS AUDIT TESTS
# ==============================================================================

def test_ssrf_guardrails_audit():
    """
    Validates destination URL security:
    - Rejects private IP addresses
    - Rejects cloud metadata (169.254.169.254)
    - Rejects localhost / 127.0.0.1
    - Rejects invalid schemes (ftp://, file://)
    - Rejects user credentials embedded in URL
    """
    from video_editor.grounding.research_provider import SSRFBlockedError

    # Scheme
    with pytest.raises(SSRFBlockedError, match="not permitted"):
        validate_destination_url("ftp://example.com/test", allow_local=False)
    with pytest.raises(SSRFBlockedError, match="not permitted"):
        validate_destination_url("file:///etc/passwd", allow_local=False)

    # Credentials
    with pytest.raises(SSRFBlockedError, match="credentials"):
        validate_destination_url("http://admin:secret@example.com/", allow_local=False)

    # Cloud metadata
    with pytest.raises(SSRFBlockedError, match="SSRF_BLOCKED"):
        validate_destination_url("http://169.254.169.254/latest/meta-data/", allow_local=False)

    # Localhost / Private
    with pytest.raises(SSRFBlockedError, match="loopback"):
        validate_destination_url("http://127.0.0.1:8000/api", allow_local=False)
    with pytest.raises(SSRFBlockedError, match="Resolved private IP"):
        validate_destination_url("http://10.0.0.1/admin", allow_local=False)
    with pytest.raises(SSRFBlockedError, match="Resolved private IP"):
        validate_destination_url("http://192.168.1.1/router", allow_local=False)


# ==============================================================================
# 4. REAL LIVE SEARCH E2E (DUCKDUCKGO + WIKIPEDIA OPEN SEARCH)
# ==============================================================================

def test_real_live_search_e2e(tmp_path):
    """
    Executes a real live search using HttpResearchProvider without pre-supplying the URL.
    Proves:
    - query sent
    - search results with rank, title, url
    - top result fetched
    - snapshot created
    - evidence chunks parsed with SHA256
    """
    provider = HttpResearchProvider()
    batch = provider.search("produtividade do trabalhador economia", limit=3)

    assert batch is not None
    assert batch.query == "produtividade do trabalhador economia"
    assert len(batch.results) > 0

    top_result = batch.results[0]
    assert top_result.rank == 1
    assert top_result.title != ""
    assert top_result.url.startswith("http")

    # Ingest into ResearchIndex
    index = ResearchIndex(provider=provider)
    src = index.ingest_url(
        url=top_result.url,
        search_id=batch.search_id,
        search_query=batch.query,
        selected_result_rank=top_result.rank
    )

    assert src is not None
    assert src.url == top_result.url
    assert src.search_id == batch.search_id
    assert src.search_query == batch.query
    assert src.selected_result_rank == 1
    assert src.snapshot_sha256 != ""
    assert len(src.chunks) > 0

    c0 = src.chunks[0]
    assert c0.parser_name != ""
    assert c0.parsed_text_sha256 != ""
