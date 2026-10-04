import io
import re
import json
import time
import socket
import ipaddress
import hashlib
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from urllib.parse import urlparse, parse_qs, unquote

import httpx
import bs4
from bs4 import BeautifulSoup
import pypdf

from video_editor.grounding.schema import (
    EvidenceChunk, SourceState, SourceKind, ResearchSource,
    SearchResultItem, SearchResultBatch
)

logger = logging.getLogger(__name__)


class SSRFBlockedError(Exception):
    """Raised when a request target violates SSRF guardrails."""
    pass


class OversizedResponseError(Exception):
    """Raised when a response exceeds the maximum permitted byte size."""
    pass


@dataclass
class FetchResult:
    requested_url: str
    final_url: str
    http_status: int
    fetched_at: str
    content_type: str
    raw_bytes: bytes
    raw_size: int
    sha256: str
    snapshot_path: Optional[str] = None
    retrieval_provider: str = "direct_http"
    error_message: Optional[str] = None
    is_success: bool = True
    parser_name: Optional[str] = None
    parser_version: Optional[str] = None
    parsed_text_sha256: Optional[str] = None


class ResearchProvider(ABC):
    """Abstract interface for external research retrieval providers."""

    @abstractmethod
    def search(self, query: str, limit: int = 5) -> SearchResultBatch:
        """Searches for external documents matching the query with search provenance."""
        pass

    @abstractmethod
    def fetch(
        self,
        url: str,
        timeout: float = 10.0,
        snapshot_dir: Optional[Path] = None,
        allow_local: bool = False
    ) -> FetchResult:
        """Fetches a document from a URL with SSRF security and persists an immutable snapshot."""
        pass


def validate_destination_url(url: str, allow_local: bool = False) -> str:
    """
    Validates URL scheme, credentials, and resolved IP against SSRF attacks.
    Blocks: file://, ftp://, private IPv4, loopback, link-local, cloud metadata (169.254.169.254),
    IPv6 link-local, userinfo credentials.
    """
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise SSRFBlockedError(f"SSRF_BLOCKED: Protocol '{scheme}' not permitted. Only HTTP/HTTPS allowed.")

    if parsed.username or parsed.password:
        raise SSRFBlockedError("SSRF_BLOCKED: URLs containing user credentials are not permitted.")

    hostname = parsed.hostname
    if not hostname:
        raise SSRFBlockedError("SSRF_BLOCKED: URL has no valid hostname.")

    port = parsed.port or (443 if scheme == "https" else 80)

    # If allow_local is enabled (strictly for test fixture isolation), allow loopback
    clean_hostname = hostname.rstrip(".").lower()
    if allow_local and (clean_hostname in ("localhost", "127.0.0.1", "::1")):
        return hostname

    # Block explicit dangerous hostnames
    if clean_hostname in ("localhost", "0.0.0.0", "metadata.google.internal", "instance-data"):
        raise SSRFBlockedError(f"SSRF_BLOCKED: Hostname '{hostname}' is blocked.")

    # Resolve hostname to IP addresses
    try:
        addr_info = socket.getaddrinfo(hostname, port, socket.AF_UNSPEC, socket.SOCK_STREAM)
    except Exception as e:
        raise SSRFBlockedError(f"SSRF_BLOCKED: DNS resolution failed for '{hostname}': {e}")

    for family, socktype, proto, canonname, sockaddr in addr_info:
        ip_str = sockaddr[0]
        ip = ipaddress.ip_address(ip_str)

        if not allow_local:
            # Check IPv4-mapped IPv6 (e.g. ::ffff:127.0.0.1)
            if getattr(ip, "ipv4_mapped", None):
                mapped_ip = ip.ipv4_mapped
                if mapped_ip.is_loopback or mapped_ip.is_private or mapped_ip.is_link_local:
                    raise SSRFBlockedError(f"SSRF_BLOCKED: IPv4-mapped IPv6 {ip} resolves to forbidden {mapped_ip}.")

            if ip.is_loopback:
                raise SSRFBlockedError(f"SSRF_BLOCKED: Resolved loopback IP {ip}.")
            if ip.is_private:
                raise SSRFBlockedError(f"SSRF_BLOCKED: Resolved private IP {ip}.")
            if ip.is_link_local:
                raise SSRFBlockedError(f"SSRF_BLOCKED: Resolved link-local IP {ip}.")
            if ip.is_multicast or ip.is_reserved or ip.is_unspecified:
                raise SSRFBlockedError(f"SSRF_BLOCKED: Resolved reserved/unspecified IP {ip}.")

            # Explicit check for AWS/GCP/Azure link-local metadata service (169.254.169.254)
            if str(ip) == "169.254.169.254":
                raise SSRFBlockedError(f"SSRF_BLOCKED: Cloud metadata endpoint {ip} is strictly forbidden.")

    return hostname


class HttpResearchProvider(ResearchProvider):
    """
    Production HTTP research provider with SSRF containment, DNS validation,
    redirect hop checking, resource limits, search provenance, and immutable snapshotting.
    """

    def __init__(
        self,
        user_agent: str = "VideoEditorGrounding/2.0 (Investigative Editorial Engine; mailto:security@videoeditor.local)",
        max_redirects: int = 3,
        max_response_bytes: int = 10 * 1024 * 1024,  # 10 MB
        allow_local: bool = False
    ):
        self.user_agent = user_agent
        self.max_redirects = max_redirects
        self.max_response_bytes = max_response_bytes
        self.allow_local = allow_local
        self.headers = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf;q=0.8,*/*;q=0.7",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7"
        }

    def search(self, query: str, limit: int = 5) -> SearchResultBatch:
        """
        Executes real web search via DuckDuckGo HTML parser with fallback to Wikipedia OpenSearch.
        Records search_id, provider, timestamp, and rank.
        """
        query_hash = hashlib.sha256(query.encode("utf-8")).hexdigest()[:8]
        search_id = f"search_{int(time.time())}_{query_hash}"
        now_iso = datetime.now(timezone.utc).isoformat()

        if not query.strip():
            return SearchResultBatch(
                search_id=search_id,
                query=query,
                provider="none",
                searched_at=now_iso,
                results=[]
            )

        results: List[SearchResultItem] = []
        provider_used = "duckduckgo_html"

        # 1. Try DuckDuckGo HTML Search
        try:
            ddg_headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            }
            with httpx.Client(headers=ddg_headers, timeout=8.0, follow_redirects=True) as client:
                resp = client.post(
                    "https://html.duckduckgo.com/html/",
                    data={"q": query}
                )
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "html.parser")
                    rank = 1
                    for r in soup.select(".result"):
                        title_elem = r.select_one(".result__title a")
                        snippet_elem = r.select_one(".result__snippet")
                        if title_elem:
                            raw_url = title_elem.get("href", "")
                            # Unquote DuckDuckGo redirect wrapper if present
                            clean_url = raw_url
                            if "uddg=" in raw_url:
                                parsed = urlparse(raw_url)
                                qs = parse_qs(parsed.query)
                                clean_url = qs.get("uddg", [raw_url])[0]
                            elif raw_url.startswith("//"):
                                clean_url = f"https:{raw_url}"

                            if clean_url.startswith("http"):
                                results.append(SearchResultItem(
                                    rank=rank,
                                    title=title_elem.get_text().strip(),
                                    url=clean_url,
                                    snippet=snippet_elem.get_text().strip() if snippet_elem else ""
                                ))
                                rank += 1
                                if len(results) >= limit:
                                    break
        except Exception as e:
            logger.debug(f"DuckDuckGo HTML search failed for '{query}': {e}")

        # 2. Fallback to Wikipedia OpenSearch API
        if len(results) < limit:
            try:
                wiki_headers = {
                    "User-Agent": "VideoEditorBot/2.0 (mailto:editorial@videoeditor.local)"
                }
                with httpx.Client(headers=wiki_headers, timeout=6.0, follow_redirects=True) as client:
                    w_resp = client.get(
                        "https://pt.wikipedia.org/w/api.php",
                        params={
                            "action": "opensearch",
                            "search": query,
                            "limit": str(limit),
                            "namespace": "0",
                            "format": "json"
                        }
                    )
                    if w_resp.status_code == 200:
                        w_data = w_resp.json()
                        if len(w_data) >= 4:
                            titles = w_data[1]
                            snippets = w_data[2]
                            urls = w_data[3]
                            rank = len(results) + 1
                            for t, s, u in zip(titles, snippets, urls):
                                if not any(existing.url == u for existing in results):
                                    results.append(SearchResultItem(
                                        rank=rank,
                                        title=t,
                                        url=u,
                                        snippet=s or t
                                    ))
                                    rank += 1
                                    if len(results) >= limit:
                                        break
                            if not results or len(results) == len(titles):
                                provider_used = "wikipedia_opensearch"
            except Exception as e:
                logger.debug(f"Wikipedia opensearch failed for '{query}': {e}")

        # 3. Shorter keyword fallback on Wikipedia OpenSearch if 0 results
        if not results:
            words = [w for w in query.split() if len(w) > 3 and w.lower() not in ("brasil", "sobre", "como", "para", "onde", "quando")]
            candidate_queries = []
            if len(words) >= 2:
                candidate_queries.append(" ".join(words[:2]))
            for w in words:
                if w not in candidate_queries:
                    candidate_queries.append(w)

            wiki_headers = {
                "User-Agent": "VideoEditorBot/2.0 (mailto:editorial@videoeditor.local)"
            }
            for cand in candidate_queries:
                if results:
                    break
                try:
                    with httpx.Client(headers=wiki_headers, timeout=6.0, follow_redirects=True) as client:
                        w_resp = client.get(
                            "https://pt.wikipedia.org/w/api.php",
                            params={
                                "action": "opensearch",
                                "search": cand,
                                "limit": str(limit),
                                "namespace": "0",
                                "format": "json"
                            }
                        )
                        if w_resp.status_code == 200:
                            w_data = w_resp.json()
                            if len(w_data) >= 4 and w_data[3]:
                                for t, s, u in zip(w_data[1], w_data[2], w_data[3]):
                                    results.append(SearchResultItem(
                                        rank=len(results) + 1,
                                        title=t,
                                        url=u,
                                        snippet=s or t
                                    ))
                                    if len(results) >= limit:
                                        break
                                provider_used = "wikipedia_opensearch"
                except Exception:
                    pass

        batch_status = "SUCCESS" if results else "SEARCH_UNAVAILABLE"
        batch_err = None if results else "Nenhum resultado retornado pelos provedores de busca disponíveis."
        return SearchResultBatch(
            search_id=search_id,
            query=query,
            provider=provider_used,
            searched_at=now_iso,
            status=batch_status,
            error_message=batch_err,
            results=results[:limit]
        )

    def fetch(
        self,
        url: str,
        timeout: float = 10.0,
        snapshot_dir: Optional[Path] = None,
        allow_local: Optional[bool] = None
    ) -> FetchResult:
        """
        Fetches document bytes with SSRF security verification on every hop,
        max byte limits, immutable SHA256 snapshotting, and document safety checks.
        """
        effective_allow_local = self.allow_local if allow_local is None else allow_local
        now_iso = datetime.now(timezone.utc).isoformat()

        # Initial URL SSRF validation
        try:
            validate_destination_url(url, allow_local=effective_allow_local)
        except SSRFBlockedError as e:
            logger.warning(f"Fetch blocked by SSRF guard: {e}")
            return FetchResult(
                requested_url=url,
                final_url=url,
                http_status=0,
                fetched_at=now_iso,
                content_type="unknown",
                raw_bytes=b"",
                raw_size=0,
                sha256="",
                snapshot_path=None,
                retrieval_provider="httpx",
                error_message=str(e),
                is_success=False
            )

        current_url = url
        redirect_count = 0
        final_response = None
        raw_bytes = b""

        # Manual redirect loop to validate SSRF on each hop
        try:
            with httpx.Client(
                headers=self.headers,
                timeout=httpx.Timeout(timeout, connect=5.0),
                follow_redirects=False
            ) as client:
                while True:
                    resp = client.get(current_url)

                    # Check for redirects
                    if resp.is_redirect:
                        redirect_count += 1
                        if redirect_count > self.max_redirects:
                            return FetchResult(
                                requested_url=url,
                                final_url=current_url,
                                http_status=resp.status_code,
                                fetched_at=now_iso,
                                content_type="unknown",
                                raw_bytes=b"",
                                raw_size=0,
                                sha256="",
                                snapshot_path=None,
                                retrieval_provider="httpx",
                                error_message=f"MAX_REDIRECTS_EXCEEDED: Exceeded {self.max_redirects} redirects.",
                                is_success=False
                            )

                        location = resp.headers.get("Location")
                        if not location:
                            break

                        next_url = str(httpx.URL(current_url).join(location))
                        # Validate next URL against SSRF
                        validate_destination_url(next_url, allow_local=effective_allow_local)
                        current_url = next_url
                        continue
                    else:
                        final_response = resp
                        break

            if final_response is None:
                raise Exception("No response received.")

            http_status = final_response.status_code
            content_type = final_response.headers.get("content-type", "application/octet-stream").split(";")[0].strip().lower()

            # Check declared content-length limit
            cl_header = final_response.headers.get("content-length")
            if cl_header:
                try:
                    if int(cl_header) > self.max_response_bytes:
                        raise OversizedResponseError(f"Response size ({cl_header} bytes) exceeds limit ({self.max_response_bytes} bytes).")
                except ValueError:
                    pass

            raw_bytes = final_response.content
            raw_size = len(raw_bytes)
            if raw_size > self.max_response_bytes:
                raise OversizedResponseError(f"Downloaded bytes ({raw_size}) exceeds limit ({self.max_response_bytes}).")

            sha256 = hashlib.sha256(raw_bytes).hexdigest()

            # Document safety validation: check supported formats
            is_supported = (
                "html" in content_type or
                "pdf" in content_type or
                "json" in content_type or
                "text" in content_type or
                current_url.lower().endswith((".html", ".htm", ".pdf", ".txt", ".json"))
            )
            if not is_supported and http_status == 200:
                return FetchResult(
                    requested_url=url,
                    final_url=current_url,
                    http_status=http_status,
                    fetched_at=now_iso,
                    content_type=content_type,
                    raw_bytes=raw_bytes,
                    raw_size=raw_size,
                    sha256=sha256,
                    snapshot_path=None,
                    retrieval_provider="httpx",
                    error_message=f"UNSUPPORTED_DOCUMENT_TYPE: Content-Type '{content_type}' is binary or unsupported.",
                    is_success=False
                )

            snapshot_path = None
            if snapshot_dir and (200 <= http_status < 300):
                snapshot_dir.mkdir(parents=True, exist_ok=True)
                ext = self._infer_extension(content_type, current_url)
                snap_file = snapshot_dir / f"{sha256}{ext}"
                snap_file.write_bytes(raw_bytes)
                snapshot_path = str(snap_file)

            is_success = (200 <= http_status < 300)
            err_msg = None if is_success else f"HTTP {http_status} {final_response.reason_phrase}"

            return FetchResult(
                requested_url=url,
                final_url=current_url,
                http_status=http_status,
                fetched_at=now_iso,
                content_type=content_type,
                raw_bytes=raw_bytes,
                raw_size=raw_size,
                sha256=sha256,
                snapshot_path=snapshot_path,
                retrieval_provider="httpx",
                error_message=err_msg,
                is_success=is_success
            )

        except SSRFBlockedError as e:
            return FetchResult(
                requested_url=url,
                final_url=current_url,
                http_status=0,
                fetched_at=now_iso,
                content_type="unknown",
                raw_bytes=b"",
                raw_size=0,
                sha256="",
                snapshot_path=None,
                retrieval_provider="httpx",
                error_message=str(e),
                is_success=False
            )
        except OversizedResponseError as e:
            return FetchResult(
                requested_url=url,
                final_url=current_url,
                http_status=0,
                fetched_at=now_iso,
                content_type="unknown",
                raw_bytes=b"",
                raw_size=0,
                sha256="",
                snapshot_path=None,
                retrieval_provider="httpx",
                error_message=f"OVERSIZED_RESPONSE: {e}",
                is_success=False
            )
        except Exception as e:
            logger.warning(f"Fetch failed for {url}: {e}")
            return FetchResult(
                requested_url=url,
                final_url=current_url,
                http_status=0,
                fetched_at=now_iso,
                content_type="unknown",
                raw_bytes=b"",
                raw_size=0,
                sha256="",
                snapshot_path=None,
                retrieval_provider="httpx",
                error_message=str(e),
                is_success=False
            )

    def _infer_extension(self, content_type: str, url: str) -> str:
        if "pdf" in content_type or url.lower().endswith(".pdf"):
            return ".pdf"
        elif "html" in content_type or url.lower().endswith((".html", ".htm")):
            return ".html"
        elif "json" in content_type or url.lower().endswith(".json"):
            return ".json"
        elif "text" in content_type:
            return ".txt"
        return ".bin"


def parse_fetch_result_to_chunks(
    source_id: str,
    fetch_result: FetchResult,
    chunk_size: int = 500
) -> List[EvidenceChunk]:
    """
    Parses snapshot bytes (HTML, PDF, TXT) into immutable EvidenceChunks with
    exact character start/end offsets, parser name/version, and parsed_text_sha256.
    """
    chunks: List[EvidenceChunk] = []
    if not fetch_result.raw_bytes:
        return chunks

    sha256 = fetch_result.sha256
    ct = fetch_result.content_type.lower()
    is_pdf = "pdf" in ct or fetch_result.final_url.lower().endswith(".pdf")

    # 1. PDF Parsing with Page Numbers & Parsed Text Hash
    if is_pdf:
        try:
            reader = pypdf.PdfReader(io.BytesIO(fetch_result.raw_bytes))
            pname = "pypdf/PdfReader"
            pver = f"pypdf-{pypdf.__version__}"

            full_pages_text = []
            page_spans = []  # (page_num, page_text, page_start_offset)
            total_offset = 0

            for page_num, page in enumerate(reader.pages, 1):
                p_text = (page.extract_text() or "").strip()
                if p_text:
                    full_pages_text.append(p_text)
                    page_spans.append((page_num, p_text, total_offset))
                    total_offset += len(p_text) + 2

            normalized_pdf_text = "\n\n".join(full_pages_text)
            parsed_text_sha = hashlib.sha256(normalized_pdf_text.encode("utf-8")).hexdigest()

            fetch_result.parser_name = pname
            fetch_result.parser_version = pver
            fetch_result.parsed_text_sha256 = parsed_text_sha

            c_idx = 1
            for page_num, page_text, page_base_offset in page_spans:
                paras = [p.strip() for p in page_text.split("\n\n") if p.strip()]
                for p in paras:
                    p_offset = page_text.find(p)
                    abs_start = page_base_offset + (p_offset if p_offset >= 0 else 0)
                    abs_end = abs_start + len(p)

                    chunks.append(EvidenceChunk(
                        chunk_id=f"{source_id}_ch_{c_idx}",
                        source_id=source_id,
                        snapshot_sha256=sha256,
                        text=p,
                        start_offset=abs_start,
                        end_offset=abs_end,
                        page_number=page_num,
                        section_heading=f"Página {page_num}",
                        parser_name=pname,
                        parser_version=pver,
                        parsed_text_sha256=parsed_text_sha
                    ))
                    c_idx += 1

            if chunks:
                return chunks
        except Exception as e:
            logger.warning(f"PDF parsing error for {source_id}: {e}. Falling back to plain text decode.")

    # 2. HTML Parsing with BeautifulSoup4, Section Headings, and Parsed Text Hash
    is_html = "html" in ct or fetch_result.final_url.lower().endswith((".html", ".htm"))
    if is_html:
        try:
            pname = "BeautifulSoup4/html.parser"
            pver = f"bs4-{bs4.__version__}"
            soup = BeautifulSoup(fetch_result.raw_bytes, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
                tag.decompose()

            body = soup.body or soup
            paragraphs = []
            current_heading = None

            for elem in body.descendants:
                if elem.name in ["h1", "h2", "h3", "h4"]:
                    h_text = elem.get_text().strip()
                    if h_text:
                        current_heading = h_text
                elif elem.name in ["p", "li", "blockquote"]:
                    p_text = elem.get_text().strip()
                    if len(p_text) > 20:
                        paragraphs.append((p_text, current_heading))

            if paragraphs:
                normalized_html_text = "\n\n".join(p[0] for p in paragraphs)
                parsed_text_sha = hashlib.sha256(normalized_html_text.encode("utf-8")).hexdigest()

                fetch_result.parser_name = pname
                fetch_result.parser_version = pver
                fetch_result.parsed_text_sha256 = parsed_text_sha

                c_idx = 1
                total_pos = 0
                for p_text, heading in paragraphs:
                    chunks.append(EvidenceChunk(
                        chunk_id=f"{source_id}_ch_{c_idx}",
                        source_id=source_id,
                        snapshot_sha256=sha256,
                        text=p_text,
                        start_offset=total_pos,
                        end_offset=total_pos + len(p_text),
                        page_number=None,
                        section_heading=heading,
                        parser_name=pname,
                        parser_version=pver,
                        parsed_text_sha256=parsed_text_sha
                    ))
                    c_idx += 1
                    total_pos += len(p_text) + 2

                return chunks
        except Exception as e:
            logger.warning(f"HTML parsing failed for {source_id}: {e}")

    # 3. Plain Text fallback
    try:
        clean_text = fetch_result.raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        clean_text = fetch_result.raw_bytes.decode("latin-1", errors="replace")

    pname = "built-in/str.decode"
    pver = "python-3.11"
    parsed_text_sha = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()

    fetch_result.parser_name = pname
    fetch_result.parser_version = pver
    fetch_result.parsed_text_sha256 = parsed_text_sha

    paras = [p.strip() for p in clean_text.split("\n\n") if len(p.strip()) > 15]
    c_idx = 1
    total_pos = 0
    for p in paras:
        chunks.append(EvidenceChunk(
            chunk_id=f"{source_id}_ch_{c_idx}",
            source_id=source_id,
            snapshot_sha256=sha256,
            text=p,
            start_offset=total_pos,
            end_offset=total_pos + len(p),
            page_number=None,
            section_heading=None,
            parser_name=pname,
            parser_version=pver,
            parsed_text_sha256=parsed_text_sha
        ))
        c_idx += 1
        total_pos += len(p) + 2

    return chunks
