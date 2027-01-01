"""SQLite-backed, incremental document store.

Only the standard library is used, so a knowledge base is a single portable
``.db`` file.  Re-indexing a directory hashes each file first: unchanged
files are skipped, changed files are re-chunked (a file cleared to empty
overwrites its old chunks with none), and files deleted from that
directory are removed from the index.  Documents are keyed by
``(root, source)``, so indexing several directories into one knowledge
base keeps same-named files from different roots side by side instead
of letting them silently overwrite each other.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from .chunking import Chunk, chunk_document, chunk_pdf_document
from .pdf import PdfError, extract_pdf

SUPPORTED_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".rst", ".csv", ".json", ".html", ".htm",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".c", ".h",
    ".cpp", ".hpp", ".sh", ".yaml", ".yml", ".toml", ".ini", ".log", ".pdf",
}
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".zhisuo"}
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_PDF_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class IndexReport:
    indexed: int = 0
    skipped: int = 0
    removed: int = 0
    chunks: int = 0
    errors: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "indexed": self.indexed,
            "skipped": self.skipped,
            "removed": self.removed,
            "chunks": self.chunks,
            "errors": list(self.errors),
        }


class _TextExtractor(HTMLParser):
    """Extract readable text blocks from HTML.

    Only block-level elements separate text.  Inline markup (``<b>``,
    ``<em>``, ``<a>`` ...) must not: joining every data node with a
    newline split ``know<b>ledge</b>`` into the tokens ``know`` /
    ``ledge`` (a query for "knowledge" then missed the page) and broke
    Chinese bigrams spanning the tag, e.g. ``检索<b>系统</b>`` lost
    ``索系``.  Source-formatting whitespace inside a block collapses to
    single spaces, while ``<pre>`` keeps its lines verbatim.
    """

    _IGNORED = {"script", "style", "noscript"}
    _BLOCK = {
        "address", "article", "aside", "blockquote", "dd", "div", "dl",
        "dt", "fieldset", "figcaption", "figure", "footer", "form",
        "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li",
        "main", "nav", "ol", "p", "section", "summary", "table",
        "td", "th", "tr", "ul",
    }
    # Placeholder for a <br> line break, restored after whitespace
    # collapsing so source-formatting newlines still become spaces.
    _BR = "\x00"

    def __init__(self) -> None:
        super().__init__()
        self._blocks: list[str] = []
        self._current: list[str] = []
        self._current_is_pre = False
        self._ignored = 0
        self._pre = 0

    def _flush(self) -> None:
        text = "".join(self._current)
        self._current = []
        if self._current_is_pre:
            text = text.strip("\n")
        else:
            text = re.sub(r"\s+", " ", text).strip()
            text = text.replace(f" {self._BR} ", "\n").replace(self._BR, "\n")
        self._current_is_pre = False
        if text.strip():
            self._blocks.append(text)

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self._IGNORED:
            self._ignored += 1
        elif tag == "pre":
            self._flush()
            self._pre += 1
            self._current_is_pre = True
        elif tag == "br":
            if not self._ignored:
                self._current.append("\n" if self._pre else self._BR)
        elif tag in self._BLOCK:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in self._IGNORED:
            if self._ignored:
                self._ignored -= 1
        elif tag == "pre":
            self._flush()
            if self._pre:
                self._pre -= 1
        elif tag in self._BLOCK:
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self._ignored:
            self._current.append(data)

    def blocks(self) -> list[str]:
        self._flush()
        return self._blocks


def decode_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def extract_text(path: Path, raw: bytes) -> str:
    text = decode_bytes(raw)
    if path.suffix.lower() in {".html", ".htm"}:
        parser = _TextExtractor()
        parser.feed(text)
        parser.close()
        # HTMLParser already decodes character references once
        # (convert_charrefs defaults to True), so do not unescape again:
        # a page about HTML writes &amp;lt; for the literal text "&lt;",
        # and a second decode would corrupt it into "<".
        text = "\n\n".join(parser.blocks())
    return text


class KnowledgeStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        if str(db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._create_schema()

    _DOCUMENTS_DDL = """
        CREATE TABLE documents (
            root TEXT NOT NULL,
            source TEXT NOT NULL,
            title TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            size INTEGER NOT NULL,
            indexed_at REAL NOT NULL,
            PRIMARY KEY (root, source)
        )
    """
    _CHUNKS_DDL = """
        CREATE TABLE chunks (
            id TEXT PRIMARY KEY,
            root TEXT NOT NULL,
            source TEXT NOT NULL,
            title TEXT NOT NULL,
            heading TEXT NOT NULL,
            text TEXT NOT NULL,
            start_line INTEGER NOT NULL,
            end_line INTEGER NOT NULL,
            ordinal INTEGER NOT NULL,
            page INTEGER NOT NULL DEFAULT 0
        )
    """

    def _create_schema(self) -> None:
        with self._lock, self._conn:
            tables = {
                row[0]
                for row in self._conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if "documents" not in tables:
                self._conn.execute(self._DOCUMENTS_DDL)
                self._conn.execute(self._CHUNKS_DDL)
            else:
                doc_pk = [
                    row[1]
                    for row in sorted(
                        self._conn.execute("PRAGMA table_info(documents)"),
                        key=lambda row: row[5],
                    )
                    if row[5]
                ]
                chunk_columns = {
                    row[1] for row in self._conn.execute("PRAGMA table_info(chunks)")
                }
                if doc_pk != ["root", "source"] or "root" not in chunk_columns:
                    self._migrate_legacy_schema(chunk_columns)
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chunks_root_source "
                "ON chunks(root, source)"
            )

    def _migrate_legacy_schema(self, chunk_columns: set[str]) -> None:
        """Rebuild pre-multi-root tables, preserving every document/chunk.

        Legacy databases keyed documents by ``source`` alone, so a
        same-named file from a second root overwrote the first.  Chunk
        rows gain their root from the (then unique) document row; orphan
        chunks with no document keep an empty root rather than being
        dropped.  Very old databases may also lack the ``page`` column.
        """
        page_expr = "c.page" if "page" in chunk_columns else "0"
        self._conn.execute(
            self._DOCUMENTS_DDL.replace("CREATE TABLE documents",
                                        "CREATE TABLE documents_new")
        )
        self._conn.execute(
            "INSERT INTO documents_new(root, source, title, sha256, size, indexed_at) "
            "SELECT root, source, title, sha256, size, indexed_at FROM documents"
        )
        self._conn.execute(
            self._CHUNKS_DDL.replace("CREATE TABLE chunks",
                                     "CREATE TABLE chunks_new")
        )
        self._conn.execute(
            f"""
            INSERT INTO chunks_new
                (id, root, source, title, heading, text,
                 start_line, end_line, ordinal, page)
            SELECT c.id, COALESCE(d.root, ''), c.source, c.title, c.heading,
                   c.text, c.start_line, c.end_line, c.ordinal, {page_expr}
            FROM chunks AS c
            LEFT JOIN documents AS d ON d.source = c.source
            """
        )
        self._conn.execute("DROP TABLE chunks")
        self._conn.execute("DROP TABLE documents")
        self._conn.execute("ALTER TABLE documents_new RENAME TO documents")
        self._conn.execute("ALTER TABLE chunks_new RENAME TO chunks")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _stored_chunk_id(root: str, chunk_id: str) -> str:
        # Chunk ids are derived from (source, lines, text) only, so the
        # same file content under two roots would collide on the chunks
        # primary key; scope the stored id by root.
        return hashlib.sha256(f"{root}\0{chunk_id}".encode("utf-8")).hexdigest()[:20]

    def _upsert_document(self, source: str, root: str, title: str, digest: str, size: int, chunks: list[Chunk]) -> None:
        with self._conn:
            self._conn.execute(
                "DELETE FROM chunks WHERE root = ? AND source = ?", (root, source)
            )
            self._conn.execute(
                """
                INSERT INTO documents(root, source, title, sha256, size, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(root, source) DO UPDATE SET
                    title=excluded.title, sha256=excluded.sha256,
                    size=excluded.size, indexed_at=excluded.indexed_at
                """,
                (root, source, title, digest, size, time.time()),
            )
            self._conn.executemany(
                """
                INSERT OR REPLACE INTO chunks
                    (id, root, source, title, heading, text, start_line, end_line, ordinal, page)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        self._stored_chunk_id(root, c.id), root, c.source, c.title,
                        c.heading, c.text, c.start_line, c.end_line, c.ordinal, c.page,
                    )
                    for c in chunks
                ],
            )

    def index_path(self, path: str | Path, *, max_chars: int = 900) -> IndexReport:
        # Validate up front: chunk_document only sees max_chars for files
        # that are actually (re)chunked, so an empty directory or a run
        # where every file is unchanged (hash-skipped) silently accepted
        # values like 50, True, 2.5 or "900".  The overlap is fixed at
        # chunk_document's 120-char default here, so max_chars must
        # exceed it, matching what chunking would have enforced.
        if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars <= 120:
            raise ValueError(
                "max_chars must be an integer greater than the fixed "
                f"120-char chunk overlap: {max_chars!r}"
            )
        root_path = Path(path).expanduser().resolve()
        if not root_path.exists():
            raise FileNotFoundError(f"path does not exist: {root_path}")
        files: list[Path] = []
        if root_path.is_file():
            files = [root_path]
            root_key = str(root_path.parent)
        else:
            root_key = str(root_path)
            for dirpath, dirnames, filenames in os.walk(root_path):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
                for filename in sorted(filenames):
                    candidate = Path(dirpath) / filename
                    if candidate.suffix.lower() in SUPPORTED_EXTENSIONS:
                        files.append(candidate)

        indexed = skipped = chunk_count = 0
        errors: list[str] = []
        seen: set[str] = set()
        with self._lock:
            existing = {
                row["source"]: row["sha256"]
                for row in self._conn.execute(
                    "SELECT source, sha256 FROM documents WHERE root = ?", (root_key,)
                )
            }
            for file_path in files:
                source = (
                    str(file_path.relative_to(root_path))
                    if root_path.is_dir()
                    else file_path.name
                )
                seen.add(source)
                try:
                    limit = MAX_PDF_BYTES if file_path.suffix.lower() == ".pdf" else MAX_FILE_BYTES
                    if file_path.stat().st_size > limit:
                        errors.append(f"{source}: skipped, larger than {limit} bytes")
                        continue
                    raw = file_path.read_bytes()
                except OSError as exc:
                    errors.append(f"{source}: {exc}")
                    continue
                digest = hashlib.sha256(raw).hexdigest()
                if existing.get(source) == digest:
                    skipped += 1
                    continue
                if file_path.suffix.lower() == ".pdf":
                    try:
                        document = extract_pdf(raw)
                    except PdfError as exc:
                        errors.append(f"{source}: {exc}")
                        continue
                    title, chunks = chunk_pdf_document(
                        source,
                        document.pages,
                        title=document.title,
                        fallback_title=file_path.stem,
                        max_chars=max_chars,
                    )
                else:
                    text = extract_text(file_path, raw)
                    # Empty/whitespace-only text (including HTML that
                    # extracts to nothing) still goes through the upsert
                    # below: chunk_document yields no chunks, so clearing
                    # a file removes its old chunks and records the new
                    # hash instead of leaving stale content searchable.
                    title, chunks = chunk_document(
                        source, text, fallback_title=file_path.stem, max_chars=max_chars
                    )
                self._upsert_document(source, root_key, title, digest, len(raw), chunks)
                indexed += 1
                chunk_count += len(chunks)

            removed = 0
            if root_path.is_dir():
                for source in sorted(set(existing) - seen):
                    with self._conn:
                        self._conn.execute(
                            "DELETE FROM chunks WHERE root = ? AND source = ?",
                            (root_key, source),
                        )
                        self._conn.execute(
                            "DELETE FROM documents WHERE root = ? AND source = ?",
                            (root_key, source),
                        )
                    removed += 1
        return IndexReport(indexed, skipped, removed, chunk_count, tuple(errors))

    def add_note(self, title: str, content: str) -> str:
        title = title.strip() or "未命名笔记"
        content = content.strip()
        if not content:
            raise ValueError("note content must not be empty")
        if len(content.encode("utf-8")) > 200_000:
            raise ValueError("note is too large (200 KB limit)")
        digest = hashlib.sha256(f"{title}\0{content}".encode("utf-8")).hexdigest()
        slug = re.sub(r"[^\w\u3400-\u9fff-]+", "-", title, flags=re.UNICODE).strip("-")[:40] or "note"
        source = f"notes/{slug}-{digest[:8]}.md"
        markdown = content if content.lstrip().startswith("#") else f"# {title}\n\n{content}"
        parsed_title, chunks = chunk_document(source, markdown, fallback_title=title)
        with self._lock:
            self._upsert_document(
                source, "notes://", parsed_title, digest, len(content.encode("utf-8")), chunks
            )
        return source

    def chunks(self) -> list[Chunk]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM chunks ORDER BY root, source, ordinal"
            ).fetchall()
        return [
            Chunk(
                id=row["id"], source=row["source"], title=row["title"],
                heading=row["heading"], text=row["text"],
                start_line=row["start_line"], end_line=row["end_line"],
                ordinal=row["ordinal"], page=row["page"],
            )
            for row in rows
        ]

    def stats(self) -> dict:
        with self._lock:
            documents = self._conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            chunks = self._conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            chars = self._conn.execute(
                "SELECT COALESCE(SUM(LENGTH(text)), 0) FROM chunks"
            ).fetchone()[0]
            sources = [
                dict(row)
                for row in self._conn.execute(
                    "SELECT root, source, title, size FROM documents "
                    "ORDER BY source, root LIMIT 100"
                )
            ]
        return {"documents": documents, "chunks": chunks, "characters": chars, "sources": sources}
