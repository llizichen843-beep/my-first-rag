"""SQLite-backed, incremental document store.

Only the standard library is used, so a knowledge base is a single portable
``.db`` file.  Re-indexing a directory hashes each file first: unchanged
files are skipped, changed files are re-chunked (a file cleared to empty
overwrites its old chunks with none), and files deleted from that
directory are removed from the index.
"""

from __future__ import annotations

import hashlib
import html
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
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._ignored = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style", "noscript"}:
            self._ignored += 1
        if tag in {"p", "div", "section", "article", "li", "br", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._ignored:
            self._ignored -= 1

    def handle_data(self, data: str) -> None:
        if not self._ignored and data.strip():
            self.parts.append(data.strip())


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
        text = html.unescape("\n".join(parser.parts))
        text = re.sub(r"\n{3,}", "\n\n", text)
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

    def _create_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    source TEXT PRIMARY KEY,
                    root TEXT NOT NULL,
                    title TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    indexed_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL REFERENCES documents(source) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    heading TEXT NOT NULL,
                    text TEXT NOT NULL,
                    start_line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL,
                    ordinal INTEGER NOT NULL,
                    page INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_chunks_source ON chunks(source);
                """
            )
            columns = {row[1] for row in self._conn.execute("PRAGMA table_info(chunks)")}
            if "page" not in columns:
                self._conn.execute(
                    "ALTER TABLE chunks ADD COLUMN page INTEGER NOT NULL DEFAULT 0"
                )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _upsert_document(self, source: str, root: str, title: str, digest: str, size: int, chunks: list[Chunk]) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM chunks WHERE source = ?", (source,))
            self._conn.execute(
                """
                INSERT INTO documents(source, root, title, sha256, size, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(source) DO UPDATE SET
                    root=excluded.root, title=excluded.title, sha256=excluded.sha256,
                    size=excluded.size, indexed_at=excluded.indexed_at
                """,
                (source, root, title, digest, size, time.time()),
            )
            self._conn.executemany(
                """
                INSERT OR REPLACE INTO chunks
                    (id, source, title, heading, text, start_line, end_line, ordinal, page)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (c.id, c.source, c.title, c.heading, c.text, c.start_line, c.end_line, c.ordinal, c.page)
                    for c in chunks
                ],
            )

    def index_path(self, path: str | Path, *, max_chars: int = 900) -> IndexReport:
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
                        self._conn.execute("DELETE FROM chunks WHERE source = ?", (source,))
                        self._conn.execute("DELETE FROM documents WHERE source = ?", (source,))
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
                "SELECT * FROM chunks ORDER BY source, ordinal"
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
                    "SELECT source, title, size FROM documents ORDER BY source LIMIT 100"
                )
            ]
        return {"documents": documents, "chunks": chunks, "characters": chars, "sources": sources}
