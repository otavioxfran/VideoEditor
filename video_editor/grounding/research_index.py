import re
import json
import hashlib
import logging
import shutil
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from video_editor.grounding.schema import (
    ResearchSource, EvidenceChunk, SourceKind, SourceState, SourceType,
    ResearchSourcesDoc
)
from video_editor.grounding.research_provider import (
    ResearchProvider, HttpResearchProvider, parse_fetch_result_to_chunks, FetchResult
)

logger = logging.getLogger(__name__)

AUTHORITY_HIERARCHY: Dict[SourceKind, int] = {
    SourceKind.OFFICIAL: 1,
    SourceKind.PRIMARY_DOCUMENT: 2,
    SourceKind.REGULATOR: 1,
    SourceKind.COURT: 1,
    SourceKind.COMPANY: 3,
    SourceKind.ACADEMIC: 3,
    SourceKind.PRESS: 4,
    SourceKind.SECONDARY: 5,
    SourceKind.OTHER: 6,
}


def compute_sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ResearchIndex:
    """
    Manages external research evidence sources (official documents, regulatory statutes,
    court records, primary data, journalism, academic) and provides semantic chunk retrieval
    for factual claim grounding.
    Maintains:
      research/sources.json
      research/documents/<sha256>.<ext> (immutable snapshots)
      research/index/chunks.json
    """

    def __init__(
        self,
        research_dir: Optional[Path] = None,
        provider: Optional[ResearchProvider] = None
    ):
        self.research_dir = research_dir
        self.provider = provider or HttpResearchProvider()
        self.sources: Dict[str, ResearchSource] = {}
        self.chunks: List[EvidenceChunk] = []
        if self.research_dir and self.research_dir.exists():
            self.load_from_directory(self.research_dir)

    def add_source(self, source: ResearchSource) -> None:
        """Adds a source and registers its chunks into the retrieval index."""
        self.sources[source.source_id] = source
        for ch in source.chunks:
            self.chunks.append(ch)

    def add_document(
        self,
        source_id: str,
        publisher: str,
        title: str,
        text: str,
        source_type: Optional[SourceKind] = None,
        authority_level: Optional[int] = None,
        url_or_path: str = "",
        date: Optional[str] = None,
        chunk_size: int = 500
    ) -> ResearchSource:
        """Alias for ingest_manual_text for test and backward compatibility."""
        return self.ingest_manual_text(
            source_id=source_id,
            publisher=publisher,
            title=title,
            text=text,
            source_type=source_type,
            authority_level=authority_level,
            url_or_path=url_or_path,
            date=date,
            chunk_size=chunk_size
        )

    def ingest_manual_text(
        self,
        source_id: str,
        publisher: str,
        title: str,
        text: str,
        source_type: Optional[SourceKind] = None,
        authority_level: Optional[int] = None,
        url_or_path: str = "",
        date: Optional[str] = None,
        chunk_size: int = 500
    ) -> ResearchSource:
        """
        Ingests raw text with SHA256 snapshotting and offset-preserving chunking.
        """
        stype = source_type or SourceKind.PRESS
        auth = authority_level or AUTHORITY_HIERARCHY.get(stype, 4)
        c_hash = compute_sha256_text(text)
        now_iso = datetime.now(timezone.utc).isoformat()

        snapshot_path = None
        if self.research_dir:
            docs_dir = self.research_dir / "documents"
            docs_dir.mkdir(parents=True, exist_ok=True)
            doc_file = docs_dir / f"{c_hash}.txt"
            doc_file.write_text(text, encoding="utf-8")
            snapshot_path = str(doc_file)

        # Chunk paragraphs preserving exact offsets
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        chunks: List[EvidenceChunk] = []
        c_idx = 1
        cur_offset = 0

        for p in paragraphs:
            p_start = text.find(p, cur_offset)
            if p_start < 0:
                p_start = cur_offset
            p_end = p_start + len(p)
            cur_offset = p_end

            if len(p) > chunk_size * 2:
                sentences = re.split(r"(?<=[.!?])\s+", p)
                sub_cur = ""
                sub_start = p_start
                for s in sentences:
                    if len(sub_cur) + len(s) > chunk_size:
                        if sub_cur.strip():
                            chunks.append(EvidenceChunk(
                                chunk_id=f"{source_id}_ch_{c_idx}",
                                source_id=source_id,
                                snapshot_sha256=c_hash,
                                text=sub_cur.strip(),
                                start_offset=sub_start,
                                end_offset=sub_start + len(sub_cur.strip()),
                                page_number=None,
                                section_heading=None
                            ))
                            c_idx += 1
                            sub_start += len(sub_cur)
                        sub_cur = s + " "
                    else:
                        sub_cur += s + " "
                if sub_cur.strip():
                    chunks.append(EvidenceChunk(
                        chunk_id=f"{source_id}_ch_{c_idx}",
                        source_id=source_id,
                        snapshot_sha256=c_hash,
                        text=sub_cur.strip(),
                        start_offset=sub_start,
                        end_offset=sub_start + len(sub_cur.strip()),
                        page_number=None,
                        section_heading=None
                    ))
                    c_idx += 1
            else:
                chunks.append(EvidenceChunk(
                    chunk_id=f"{source_id}_ch_{c_idx}",
                    source_id=source_id,
                    snapshot_sha256=c_hash,
                    text=p,
                    start_offset=p_start,
                    end_offset=p_end,
                    page_number=None,
                    section_heading=None
                ))
                c_idx += 1

        source = ResearchSource(
            source_id=source_id,
            publisher=publisher,
            title=title,
            date=date,
            url_or_path=url_or_path or source_id,
            requested_url=url_or_path,
            final_url=url_or_path,
            http_status=200 if url_or_path.startswith("http") else None,
            fetched_at=now_iso,
            content_type="text/plain",
            raw_size=len(text.encode("utf-8")),
            sha256=c_hash,
            raw_sha256=c_hash,
            raw_snapshot_sha256=c_hash,
            parsed_text_sha256=c_hash,
            snapshot_path=snapshot_path,
            retrieval_provider="manual",
            state=SourceState.SOURCE_SNAPSHOTTED if snapshot_path else SourceState.SOURCE_DECLARED,
            source_kind=stype,
            source_type=stype,
            authority_level=auth,
            content_hash=c_hash,
            ingested_at=now_iso,
            chunks=chunks,
            is_fixture=True,
            provenance_mode="MANUAL_FIXTURE"
        )
        self.add_source(source)

        if self.research_dir:
            self.save_to_directory(self.research_dir)

        return source

    def ingest_url(
        self,
        url: str,
        title: Optional[str] = None,
        publisher: Optional[str] = None,
        source_kind: Optional[SourceKind] = None,
        authority_level: Optional[int] = None,
        date: Optional[str] = None,
        timeout: float = 10.0,
        search_id: Optional[str] = None,
        search_query: Optional[str] = None,
        selected_result_rank: Optional[int] = None,
        allow_local: bool = False
    ) -> ResearchSource:
        """
        Executes real document fetch via ResearchProvider, persists immutable snapshot,
        records search provenance, and extracts EvidenceChunks with provenance.
        """
        stype = source_kind or SourceKind.PRESS
        auth = authority_level or AUTHORITY_HIERARCHY.get(stype, 4)
        now_iso = datetime.now(timezone.utc).isoformat()
        resolved_title = title or "Web Document"
        resolved_publisher = publisher or "Web Source"

        slug = re.sub(r"[^a-zA-Z0-9_]+", "_", resolved_title.lower())[:30].strip("_")
        url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:8]
        sid = f"url_{slug}_{url_hash}" if slug else f"url_{url_hash}"

        docs_dir = (self.research_dir / "documents") if self.research_dir else None
        fetch_res: FetchResult = self.provider.fetch(
            url, timeout=timeout, snapshot_dir=docs_dir, allow_local=allow_local
        )

        if fetch_res.is_success and fetch_res.raw_bytes:
            chunks = parse_fetch_result_to_chunks(sid, fetch_res)
            source = ResearchSource(
                source_id=sid,
                publisher=resolved_publisher,
                title=resolved_title,
                date=date,
                url_or_path=url,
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
                state=SourceState.SOURCE_SNAPSHOTTED if fetch_res.snapshot_path else SourceState.SOURCE_FETCHED,
                source_kind=stype,
                source_type=stype,
                authority_level=auth,
                content_hash=fetch_res.sha256,
                ingested_at=now_iso,
                search_id=search_id,
                search_query=search_query,
                selected_result_rank=selected_result_rank,
                chunks=chunks,
                is_fixture=False,
                provenance_mode="REAL" if fetch_res.snapshot_path else "SOURCE_DECLARED_ONLY"
            )
        else:
            source = ResearchSource(
                source_id=sid,
                publisher=publisher or "Web Source",
                title=title or "Web Document",
                date=date,
                url_or_path=url,
                requested_url=url,
                final_url=fetch_res.final_url or url,
                http_status=fetch_res.http_status,
                fetched_at=fetch_res.fetched_at or now_iso,
                content_type=fetch_res.content_type or "unknown",
                raw_size=0,
                sha256="",
                raw_sha256="",
                snapshot_path=None,
                retrieval_provider=fetch_res.retrieval_provider,
                state=SourceState.SOURCE_PARSE_FAILED,
                source_kind=stype,
                source_type=stype,
                authority_level=auth,
                content_hash="",
                ingested_at=now_iso,
                search_id=search_id,
                search_query=search_query,
                selected_result_rank=selected_result_rank,
                chunks=[],
                is_fixture=False,
                provenance_mode="SOURCE_DECLARED_ONLY"
            )

        self.add_source(source)
        if self.research_dir:
            self.save_to_directory(self.research_dir)
        return source

    def ingest_file(
        self,
        file_path: Path,
        publisher: str = "Local Archive",
        title: Optional[str] = None,
        source_type: Optional[SourceKind] = None,
        authority_level: Optional[int] = None,
        date: Optional[str] = None
    ) -> Optional[ResearchSource]:
        """
        Ingests a local file (TXT, MD, PDF) into the research index.
        """
        if not file_path.exists():
            logger.warning(f"File not found: {file_path}")
            return None

        ext = file_path.suffix.lower()
        content = ""

        if ext in [".txt", ".md", ".json"]:
            try:
                content = file_path.read_text(encoding="utf-8")
            except Exception as e:
                logger.error(f"Failed to read text file {file_path}: {e}")
                return None
        elif ext == ".pdf":
            try:
                from pypdf import PdfReader
                reader = PdfReader(str(file_path))
                pages = [page.extract_text() or "" for page in reader.pages]
                content = "\n\n".join(p.strip() for p in pages if p.strip())
            except Exception as e:
                logger.error(f"Failed to parse PDF {file_path}: {e}")
                return None
        else:
            logger.warning(f"Unsupported document format: {ext}")
            return None

        if not content.strip():
            logger.warning(f"Document {file_path} is empty.")
            return None

        sid = file_path.stem
        doc_title = title or sid.replace("_", " ").title()
        stype = source_type or SourceKind.SECONDARY

        # Auto-infer source type if filename has regulatory indicators
        if any(w in sid.lower() for w in ["bacen", "resolucao", "estatuto", "cmn", "cvm"]):
            stype = SourceKind.OFFICIAL

        source = self.ingest_manual_text(
            source_id=sid,
            publisher=publisher,
            title=doc_title,
            text=content,
            source_type=stype,
            authority_level=authority_level,
            url_or_path=str(file_path),
            date=date
        )

        # Copy original file to research/documents if directory is set
        if self.research_dir:
            docs_dir = self.research_dir / "documents"
            docs_dir.mkdir(parents=True, exist_ok=True)
            target = docs_dir / file_path.name
            if target != file_path and not target.exists():
                try:
                    shutil.copy2(file_path, target)
                except Exception:
                    pass

        return source

    def load_from_directory(self, directory: Path) -> None:
        """Loads sources and raw files from a directory."""
        sources_json = directory / "sources.json"
        if sources_json.exists():
            try:
                with open(sources_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    items = data.get("sources", data) if isinstance(data, dict) else data
                    for item in items:
                        src = ResearchSource.model_validate(item)
                        self.add_source(src)
                logger.info(f"Loaded {len(self.sources)} sources from {sources_json}")
            except Exception as e:
                logger.warning(f"Failed to load {sources_json}: {e}")

        # Ingest unindexed documents from research/documents/
        docs_dir = directory / "documents"
        if docs_dir.exists():
            for doc_file in docs_dir.glob("*.*"):
                if doc_file.suffix.lower() in [".txt", ".md", ".pdf"]:
                    sid = doc_file.stem
                    if sid not in self.sources:
                        self.ingest_file(doc_file)

    def save_to_directory(self, directory: Path) -> Path:
        """
        Saves current sources into:
          research/sources.json
          research/index/chunks.json
        """
        directory.mkdir(parents=True, exist_ok=True)
        out_file = directory / "sources.json"
        doc = ResearchSourcesDoc(
            version="2.0.0",
            job_id=directory.parent.name,
            sources=list(self.sources.values()),
            generated_at=datetime.now(timezone.utc).isoformat()
        )
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(doc.model_dump(), f, indent=2, ensure_ascii=False)

        # Index directory
        index_dir = directory / "index"
        index_dir.mkdir(parents=True, exist_ok=True)
        chunks_file = index_dir / "chunks.json"
        chunks_payload = [ch.model_dump() for ch in self.chunks]
        with open(chunks_file, "w", encoding="utf-8") as f:
            json.dump(chunks_payload, f, indent=2, ensure_ascii=False)

        return out_file

    def save_to_directory_with_envelope(
        self,
        job_dir: Path,
        claims_envelope_id: Optional[str] = "claims",
        provenance_mode: Optional[Any] = None
    ) -> Path:
        """Saves research sources and registers ArtifactEnvelope in ArtifactRegistry."""
        from video_editor.artifacts.registry import (
            ArtifactRegistry, compute_file_sha256, get_current_git_commit
        )
        from video_editor.artifacts.schema import (
            ArtifactEnvelope, ArtifactType, ProvenanceMode, InputRef
        )

        research_dir = job_dir / "research"
        out_file = self.save_to_directory(research_dir)

        reg = ArtifactRegistry(job_dir)
        content_hash = compute_file_sha256(out_file)

        inputs = []
        prov_mode = provenance_mode or ProvenanceMode.REAL
        if claims_envelope_id:
            parent_env = reg.get_envelope(claims_envelope_id)
            if parent_env:
                inputs.append(InputRef(
                    artifact_id=parent_env.artifact_id,
                    artifact_type=parent_env.artifact_type,
                    content_hash=parent_env.content_hash
                ))
                if provenance_mode is None and parent_env.provenance_mode == ProvenanceMode.SYNTHETIC:
                    prov_mode = ProvenanceMode.SYNTHETIC

        env = ArtifactEnvelope(
            artifact_id="research_sources",
            artifact_type=ArtifactType.RESEARCH_SOURCES,
            schema_version="2.0.0",
            engine_name="ResearchIndex",
            engine_version="2.0.0",
            generated_at=datetime.now(timezone.utc).isoformat(),
            git_commit=get_current_git_commit(),
            content_hash=content_hash,
            relative_path="research/sources.json",
            inputs=inputs,
            provenance_mode=prov_mode
        )
        reg.register_artifact(env)
        reg.save()
        return out_file

    def retrieve_relevant_chunks(
        self,
        query: str,
        entities: Optional[List[str]] = None,
        top_k: int = 5
    ) -> List[EvidenceChunk]:
        """
        Retrieves top_k candidate evidence chunks relevant to query and entities.
        Applies Source Hierarchy authority multipliers.
        """
        if not self.chunks:
            return []

        query_tokens = set(re.findall(r"\b\w{3,}\b", query.lower()))
        entity_tokens = set()
        if entities:
            for ent in entities:
                entity_tokens.update(re.findall(r"\b\w{3,}\b", ent.lower()))

        scored_chunks = []
        for ch in self.chunks:
            ch_lower = ch.text.lower()
            ch_tokens = set(re.findall(r"\b\w{3,}\b", ch_lower))

            # Query overlap
            overlap = len(query_tokens.intersection(ch_tokens))
            ent_overlap = len(entity_tokens.intersection(ch_tokens))

            if overlap == 0 and ent_overlap == 0:
                continue

            base_score = (overlap * 1.0) + (ent_overlap * 2.5)

            # Authority Multiplier
            src = self.sources.get(ch.source_id)
            auth_level = src.authority_level if src else 4
            multipliers = {1: 2.0, 2: 1.6, 3: 1.3, 4: 1.1, 5: 0.9, 6: 0.6}
            mult = multipliers.get(auth_level, 1.0)

            final_score = base_score * mult
            scored_chunks.append((final_score, ch))

        scored_chunks.sort(key=lambda x: x[0], reverse=True)
        return [ch for _, ch in scored_chunks[:top_k]]
