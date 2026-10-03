import re
import json
import hashlib
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

from video_editor.grounding.schema import (
    ResearchSource, SourceChunk, SourceType
)

logger = logging.getLogger(__name__)

AUTHORITY_HIERARCHY: Dict[SourceType, int] = {
    SourceType.OFFICIAL_DOCUMENT: 1,
    SourceType.PRIMARY_DATA: 2,
    SourceType.ACADEMIC: 3,
    SourceType.REPUTABLE_JOURNALISM: 4,
    SourceType.SECONDARY_SOURCE: 5,
    SourceType.COMMENTARY: 6,
    SourceType.OFFICIAL_REGULATORY: 1,
    SourceType.TRUSTED_JOURNALISM: 4,
    SourceType.OPINION_COMMENTARY: 6
}

def compute_sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

class ResearchIndex:
    """
    Manages external research evidence sources (official documents, primary data, journalism, academic)
    and provides semantic chunk retrieval for factual claim grounding.
    Maintains:
      research/sources.json
      research/documents/
      research/index/chunks.json
    """

    def __init__(self, research_dir: Optional[Path] = None):
        self.research_dir = research_dir
        self.sources: Dict[str, ResearchSource] = {}
        self.chunks: List[SourceChunk] = []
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
        source_type: SourceType = SourceType.REPUTABLE_JOURNALISM,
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
        source_type: SourceType = SourceType.REPUTABLE_JOURNALISM,
        authority_level: Optional[int] = None,
        url_or_path: str = "",
        date: Optional[str] = None,
        chunk_size: int = 500
    ) -> ResearchSource:
        """
        Ingests raw text pasted manually into the research index.
        """
        auth = authority_level or AUTHORITY_HIERARCHY.get(source_type, 4)
        c_hash = compute_sha256_text(text)
        now_iso = datetime.now(timezone.utc).isoformat()

        # Chunk paragraphs
        paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
        chunks: List[SourceChunk] = []
        c_idx = 1
        for p in paragraphs:
            if len(p) > chunk_size * 2:
                sentences = re.split(r"(?<=[.!?])\s+", p)
                current = ""
                for s in sentences:
                    if len(current) + len(s) > chunk_size:
                        if current:
                            chunks.append(SourceChunk(
                                chunk_id=f"{source_id}_ch_{c_idx}",
                                source_id=source_id,
                                text=current.strip()
                            ))
                            c_idx += 1
                        current = s + " "
                    else:
                        current += s + " "
                if current.strip():
                    chunks.append(SourceChunk(
                        chunk_id=f"{source_id}_ch_{c_idx}",
                        source_id=source_id,
                        text=current.strip()
                    ))
                    c_idx += 1
            else:
                chunks.append(SourceChunk(
                    chunk_id=f"{source_id}_ch_{c_idx}",
                    source_id=source_id,
                    text=p
                ))
                c_idx += 1

        source = ResearchSource(
            source_id=source_id,
            publisher=publisher,
            title=title,
            date=date,
            url_or_path=url_or_path or source_id,
            source_type=source_type,
            authority_level=auth,
            content_hash=c_hash,
            ingested_at=now_iso,
            chunks=chunks
        )
        self.add_source(source)

        # If research_dir is configured, persist document copy
        if self.research_dir:
            docs_dir = self.research_dir / "documents"
            docs_dir.mkdir(parents=True, exist_ok=True)
            doc_file = docs_dir / f"{source_id}.txt"
            doc_file.write_text(text, encoding="utf-8")
            self.save_to_directory(self.research_dir)

        return source

    def ingest_file(
        self,
        file_path: Path,
        publisher: str = "Local Archive",
        title: Optional[str] = None,
        source_type: Optional[SourceType] = None,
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
        stype = source_type or SourceType.SECONDARY_SOURCE

        # Auto-infer source type if filename has regulatory indicators
        if any(w in sid.lower() for w in ["bacen", "resolucao", "estatuto", "cmn", "cvm"]):
            stype = SourceType.OFFICIAL_DOCUMENT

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
            if target != file_path:
                shutil_copy = True
                try:
                    import shutil
                    shutil.copy2(file_path, target)
                except Exception:
                    pass

        return source

    def ingest_url(
        self,
        url: str,
        title: str,
        publisher: str,
        text_content: str,
        source_type: SourceType = SourceType.REPUTABLE_JOURNALISM,
        authority_level: Optional[int] = None,
        date: Optional[str] = None
    ) -> ResearchSource:
        """
        Registers a URL source with manually provided or fetched text content.
        """
        slug = re.sub(r"[^a-zA-Z0-9_]+", "_", title.lower())[:40].strip("_")
        sid = f"url_{slug}" if slug else f"url_{compute_sha256_text(url)[:8]}"

        return self.ingest_manual_text(
            source_id=sid,
            publisher=publisher,
            title=title,
            text=text_content,
            source_type=source_type,
            authority_level=authority_level,
            url_or_path=url,
            date=date
        )

    def load_from_directory(self, directory: Path) -> None:
        """Loads sources and raw files from a directory."""
        sources_json = directory / "sources.json"
        if sources_json.exists():
            try:
                with open(sources_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for item in data:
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

    def save_to_directory(self, directory: Path) -> None:
        """
        Saves current sources into:
          research/sources.json
          research/index/chunks.json
        """
        directory.mkdir(parents=True, exist_ok=True)
        out_file = directory / "sources.json"
        payload = [s.model_dump() for s in self.sources.values()]
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)

        # Index directory
        index_dir = directory / "index"
        index_dir.mkdir(parents=True, exist_ok=True)
        chunks_file = index_dir / "chunks.json"
        chunks_payload = [ch.model_dump() for ch in self.chunks]
        with open(chunks_file, "w", encoding="utf-8") as f:
            json.dump(chunks_payload, f, indent=2, ensure_ascii=False)

    def retrieve_relevant_chunks(
        self,
        query: str,
        entities: Optional[List[str]] = None,
        top_k: int = 5
    ) -> List[SourceChunk]:
        """
        Retrieves top_k candidate evidence chunks relevant to query and entities.
        Applies Source Hierarchy authority multipliers:
        Level 1 (Official): 2.0x
        Level 2 (Primary Data): 1.6x
        Level 3 (Academic): 1.3x
        Level 4 (Reputable Journalism): 1.1x
        Level 5 (Secondary Source): 0.9x
        Level 6 (Commentary/Opinion): 0.6x
        """
        if not self.chunks:
            return []

        query_terms = set(re.findall(r"\b[a-zA-Z0-9áéíóúâêîôûãõçÁÉÍÓÚÂÊÎÔÛÃÕÇ]{3,}\b", query.lower()))
        entity_terms = {e.lower() for e in (entities or [])}

        scored: List[tuple] = []  # (score, chunk)

        # Multipliers by authority level
        multipliers = {
            1: 2.0,  # Official Document / Regulator
            2: 1.6,  # Primary Data
            3: 1.3,  # Academic
            4: 1.1,  # Reputable Journalism
            5: 0.9,  # Secondary Source
            6: 0.6   # Commentary
        }

        for ch in self.chunks:
            source = self.sources.get(ch.source_id)
            authority = source.authority_level if source else 4
            auth_multiplier = multipliers.get(authority, 1.0)

            ch_lower = ch.text.lower()
            ch_tokens = set(re.findall(r"\b[a-zA-Z0-9áéíóúâêîôûãõçÁÉÍÓÚÂÊÎÔÛÃÕÇ]{3,}\b", ch_lower))

            # Query term matches
            term_matches = len(query_terms.intersection(ch_tokens))

            # Entity matches (weighted heavily)
            ent_matches = 0
            for ent in entity_terms:
                if ent in ch_lower:
                    ent_matches += 2

            # Number matches (detect numbers e.g. 40, 4, 0,6%, etc.)
            query_numbers = re.findall(r"\b\d+(?:[.,]\d+)?%?\b", query)
            num_matches = 0
            for num in query_numbers:
                if num in ch.text:
                    num_matches += 3

            raw_score = (term_matches * 1.0) + (ent_matches * 2.5) + (num_matches * 3.0)
            final_score = raw_score * auth_multiplier

            if raw_score > 0:
                scored.append((final_score, ch))

        # Sort descending by final authority-weighted score
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item[1] for item in scored[:top_k]]
