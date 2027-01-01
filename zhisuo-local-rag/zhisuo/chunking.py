"""Heading-aware document chunking with source line provenance."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_SENTENCE_RE = re.compile(r"(?<=[。！？!?；;])\s*")
# A fenced code block opener/closer: 3+ backticks or tildes, indented by
# at most three spaces (four would be an indented code block instead).
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


@dataclass(frozen=True)
class Chunk:
    id: str
    source: str
    title: str
    heading: str
    text: str
    start_line: int
    end_line: int
    ordinal: int = 0
    page: int = 0  # 1-based PDF page; 0 for non-PDF sources

    def citation(self) -> str:
        if self.page:
            location = f"{self.source} p.{self.page}:{self.start_line}-{self.end_line}"
        else:
            location = f"{self.source}:{self.start_line}-{self.end_line}"
        return f"{location} · {self.heading}" if self.heading else location


@dataclass
class _Unit:
    heading: str
    text: str
    start_line: int
    end_line: int


def _units(text: str) -> tuple[str, list[_Unit]]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    title = ""
    heading_stack: list[tuple[int, str]] = []
    units: list[_Unit] = []
    buf: list[str] = []
    buf_start = 1

    def current_heading() -> str:
        return " / ".join(name for _, name in heading_stack)

    def flush(end_line: int) -> None:
        nonlocal buf
        body = "\n".join(buf).strip()
        if body:
            units.append(_Unit(current_heading(), body, buf_start, max(buf_start, end_line)))
        buf = []

    # Inside a fenced code block nothing is a heading and blank lines do
    # not split the unit: a ``# comment`` in a Python/sh snippet used to
    # replace the chunk heading (and could become the document title).
    fence_char = ""
    fence_len = 0
    for index, line in enumerate(lines, start=1):
        fence = _FENCE_RE.match(line)
        if fence_char:
            if not buf:
                buf_start = index
            buf.append(line.rstrip())
            if (
                fence
                and fence.group(1)[0] == fence_char
                and len(fence.group(1)) >= fence_len
                and not fence.group(2).strip()
            ):
                fence_char = ""
                fence_len = 0
            continue
        if fence and not (fence.group(1)[0] == "`" and "`" in fence.group(2)):
            # Backtick fences may not carry backticks in the info string;
            # such a line is ordinary paragraph text, not an opener.
            if not buf:
                buf_start = index
            buf.append(line.rstrip())
            fence_char = fence.group(1)[0]
            fence_len = len(fence.group(1))
            continue
        heading = _HEADING_RE.match(line.strip())
        if heading:
            flush(index - 1)
            level = len(heading.group(1))
            name = heading.group(2).strip()
            if level == 1 and not title:
                title = name
            heading_stack = [(lv, n) for lv, n in heading_stack if lv < level]
            heading_stack.append((level, name))
            buf_start = index + 1
            continue
        if not line.strip():
            flush(index - 1)
            buf_start = index + 1
            continue
        if not buf:
            buf_start = index
        buf.append(line.rstrip())
    flush(len(lines))
    return title, units


def _split_long(unit: _Unit, max_chars: int, overlap_chars: int) -> list[_Unit]:
    if len(unit.text) <= max_chars:
        return [unit]
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_RE.split(unit.text):
        sentence = sentence.strip()
        if not sentence:
            continue
        if current and len(current) + len(sentence) + 1 > max_chars:
            pieces.append(current)
            tail = current[-overlap_chars:] if overlap_chars else ""
            current = f"{tail}{sentence}" if tail else sentence
        else:
            current = f"{current} {sentence}".strip()
        while len(current) > max_chars:  # a single very long sentence
            pieces.append(current[:max_chars])
            current = current[max_chars - overlap_chars :] if overlap_chars else current[max_chars:]
    if current.strip():
        pieces.append(current.strip())
    # Exact line provenance is retained at unit level; sub-pieces share it.
    return [_Unit(unit.heading, piece, unit.start_line, unit.end_line) for piece in pieces]


def _validate_chunk_params(max_chars: int, overlap_chars: int) -> None:
    """Reject chunk sizes that cannot make progress or respect the cap.

    ``overlap_chars >= max_chars`` makes the long-sentence splitter re-slice
    the same text forever, and a negative overlap turns ``text[-overlap:]``
    into almost the whole previous chunk.  Non-integer sizes (including
    ``bool``) are rejected up front instead of failing later inside a slice.
    """
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 100:
        raise ValueError(f"max_chars must be an integer of at least 100: {max_chars!r}")
    if (
        isinstance(overlap_chars, bool)
        or not isinstance(overlap_chars, int)
        or not 0 <= overlap_chars < max_chars
    ):
        raise ValueError(
            f"overlap_chars must satisfy 0 <= overlap_chars < max_chars: {overlap_chars!r}"
        )


def chunk_document(
    source: str,
    text: str,
    *,
    fallback_title: str = "",
    max_chars: int = 900,
    overlap_chars: int = 120,
) -> tuple[str, list[Chunk]]:
    _validate_chunk_params(max_chars, overlap_chars)
    title, raw_units = _units(text)
    title = title or fallback_title or source
    units: list[_Unit] = []
    for unit in raw_units:
        units.extend(_split_long(unit, max_chars, overlap_chars))

    packed: list[_Unit] = []
    current: _Unit | None = None
    for unit in units:
        if current is None:
            current = _Unit(unit.heading, unit.text, unit.start_line, unit.end_line)
            continue
        same_heading = unit.heading == current.heading
        if same_heading and len(current.text) + len(unit.text) + 2 <= max_chars:
            current.text = f"{current.text}\n\n{unit.text}"
            current.end_line = unit.end_line
        else:
            packed.append(current)
            overlap = ""
            if overlap_chars and same_heading:
                # Cap the carried-over tail so overlap + separator + unit
                # still respects max_chars instead of exceeding it.
                room = max_chars - len(unit.text) - 2
                if room > 0:
                    overlap = current.text[-min(overlap_chars, room) :].strip()
            body = f"{overlap}\n\n{unit.text}" if overlap else unit.text
            current = _Unit(unit.heading, body, unit.start_line, unit.end_line)
    if current is not None:
        packed.append(current)

    chunks: list[Chunk] = []
    for ordinal, unit in enumerate(packed):
        # The ordinal is part of the id: pieces split from one long unit
        # share its line provenance, so repeated identical text (a
        # boilerplate sentence repeated in one paragraph) would otherwise
        # produce identical ids and the store's INSERT OR REPLACE would
        # silently drop all but one of those chunks.
        digest = hashlib.sha256(
            f"{source}\0{ordinal}\0{unit.start_line}\0{unit.end_line}\0{unit.text}".encode(
                "utf-8"
            )
        ).hexdigest()[:20]
        chunks.append(
            Chunk(
                id=digest,
                source=source,
                title=title,
                heading=unit.heading,
                text=unit.text,
                start_line=unit.start_line,
                end_line=unit.end_line,
                ordinal=ordinal,
            )
        )
    return title, chunks


def chunk_pdf_document(
    source: str,
    pages: tuple[str, ...] | list[str],
    *,
    title: str = "",
    fallback_title: str = "",
    max_chars: int = 900,
    overlap_chars: int = 120,
) -> tuple[str, list[Chunk]]:
    """Chunk extracted PDF page texts, keeping the 1-based page on each chunk.

    Line numbers are within the page.  Empty pages (e.g. a scanned page in
    an otherwise text-based PDF) produce no chunks but keep later page
    numbers accurate.
    """
    # Validate even when every page is empty and chunk_document never runs.
    _validate_chunk_params(max_chars, overlap_chars)
    doc_title = title or fallback_title or source
    chunks: list[Chunk] = []
    for page_number, page_text in enumerate(pages, start=1):
        if not page_text.strip():
            continue
        _, page_chunks = chunk_document(
            source,
            page_text,
            fallback_title=doc_title,
            max_chars=max_chars,
            overlap_chars=overlap_chars,
        )
        for chunk in page_chunks:
            # Include the document-wide ordinal for the same reason as in
            # chunk_document: identical repeated pieces on one page share
            # page, lines and text, so only the ordinal tells them apart.
            digest = hashlib.sha256(
                f"{source}\0{len(chunks)}\0p{page_number}\0{chunk.start_line}\0{chunk.end_line}\0{chunk.text}".encode(
                    "utf-8"
                )
            ).hexdigest()[:20]
            chunks.append(
                Chunk(
                    id=digest,
                    source=source,
                    title=doc_title,
                    heading=chunk.heading,
                    text=chunk.text,
                    start_line=chunk.start_line,
                    end_line=chunk.end_line,
                    ordinal=len(chunks),
                    page=page_number,
                )
            )
    return doc_title, chunks
