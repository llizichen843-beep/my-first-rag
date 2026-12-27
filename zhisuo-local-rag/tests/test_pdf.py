"""Synthetic-PDF tests: every fixture is generated here, nothing personal."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
import zlib
from pathlib import Path

from zhisuo.chunking import chunk_pdf_document
from zhisuo.pdf import PdfError, PdfNoTextError, extract_pdf
from zhisuo.store import KnowledgeStore


def build_pdf(objects: list[bytes], root: int = 1, info: int | None = None,
              extra_trailer: bytes = b"") -> bytes:
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    trailer = f"<< /Size {len(objects) + 1} /Root {root} 0 R".encode()
    if info:
        trailer += f" /Info {info} 0 R".encode()
    trailer += extra_trailer + b" >>"
    out += b"trailer\n" + trailer + f"\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def stream(data: bytes, extra: bytes = b"") -> bytes:
    return (b"<< /Length " + str(len(data)).encode() + extra + b" >>\nstream\n"
            + data + b"\nendstream")


def simple_pdf(pages_content: list[bytes], title: str | None = None) -> bytes:
    """Pages with a WinAnsi Helvetica font (/F1); content given per page."""
    page_refs = []
    objects: list[bytes] = [b"", b""]  # 1 catalog, 2 pages (filled below)
    font_ref = 3
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                   b"/Encoding /WinAnsiEncoding >>")
    for content in pages_content:
        content_ref = len(objects) + 2
        page_ref = len(objects) + 1
        page_refs.append(page_ref)
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 " + str(font_ref).encode() + b" 0 R >> >> "
            b"/Contents " + str(content_ref).encode() + b" 0 R >>")
        objects.append(stream(content))
    kids = b" ".join(f"{ref} 0 R".encode() for ref in page_refs)
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = (b"<< /Type /Pages /Kids [" + kids + b"] /Count "
                  + str(len(page_refs)).encode() + b" >>")
    info = None
    if title is not None:
        objects.append(b"<< /Title (" + title.encode() + b") >>")
        info = len(objects)
    return build_pdf(objects, info=info)


def chinese_pdf() -> bytes:
    """One page, CID font + ToUnicode CMap mapping codes to Chinese chars."""
    text = "知索支持中文检索"
    codes = {char: index + 1 for index, char in enumerate(text)}
    bfchar = b"\n".join(
        f"<{code:04X}> <{ord(char):04X}>".encode() for char, code in codes.items())
    cmap = (b"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
            b"1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
            + str(len(codes)).encode() + b" beginbfchar\n" + bfchar
            + b"\nendbfchar\nendcmap\nend\nend")
    shown = b"".join(f"{codes[char]:04X}".encode() for char in text)
    content = b"BT /F1 12 Tf 72 720 Td <" + shown + b"> Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /SyntheticCJK "
        b"/Encoding /Identity-H /DescendantFonts [6 0 R] /ToUnicode 7 0 R >>",
        stream(content),
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /SyntheticCJK "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>",
        stream(cmap),
    ]
    return build_pdf(objects)


class ExtractPdfTests(unittest.TestCase):
    def test_multi_page_text_and_title(self):
        pdf = simple_pdf([
            b"BT /F1 12 Tf 72 720 Td (First page about retrieval) Tj ET",
            b"BT /F1 12 Tf 72 720 Td (Second page) Tj 0 -20 Td (next line) Tj ET",
        ], title="Synthetic Doc")
        document = extract_pdf(pdf)
        self.assertEqual(document.title, "Synthetic Doc")
        self.assertEqual(len(document.pages), 2)
        self.assertIn("First page about retrieval", document.pages[0])
        self.assertIn("Second page\nnext line", document.pages[1])

    def test_flate_stream_and_tj_spacing(self):
        content = zlib.compress(
            b"BT /F1 12 Tf [(Hel) 20 (lo) -300 (world)] TJ ET")
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
            b"/Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            stream(content, b" /Filter /FlateDecode"),
        ]
        document = extract_pdf(build_pdf(objects))
        self.assertEqual(document.pages[0], "Hello world")

    def test_ascii85_flate_filter_chain(self):
        import base64
        content = base64.a85encode(
            zlib.compress(b"BT /F1 12 Tf (chained filters) Tj ET"), adobe=True)
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
            b"/Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            stream(content, b" /Filter [/ASCII85Decode /FlateDecode]"),
        ]
        document = extract_pdf(build_pdf(objects))
        self.assertEqual(document.pages[0], "chained filters")

    def test_chinese_via_tounicode(self):
        document = extract_pdf(chinese_pdf())
        self.assertEqual(document.pages[0], "知索支持中文检索")

    def test_empty_page_keeps_page_numbers(self):
        pdf = simple_pdf([
            b"BT /F1 12 Tf (page one) Tj ET",
            b"q Q",  # no text operators
            b"BT /F1 12 Tf (page three) Tj ET",
        ])
        document = extract_pdf(pdf)
        self.assertEqual(document.pages[1], "")
        _, chunks = chunk_pdf_document("doc.pdf", document.pages)
        self.assertEqual([c.page for c in chunks], [1, 3])
        self.assertTrue(chunks[1].citation().startswith("doc.pdf p.3:"))

    def test_scanned_pdf_reports_no_text(self):
        pdf = simple_pdf([b"q 612 0 0 792 0 0 cm /Im1 Do Q"])  # image only
        with self.assertRaises(PdfNoTextError):
            extract_pdf(pdf)

    def test_corrupt_and_non_pdf(self):
        with self.assertRaises(PdfError):
            extract_pdf(b"not a pdf at all")
        with self.assertRaises(PdfError):
            extract_pdf(b"%PDF-1.4\n%%EOF\n")

    def test_encrypted_rejected(self):
        pdf = simple_pdf([b"BT /F1 12 Tf (secret) Tj ET"])
        pdf = pdf.replace(b"/Root 1 0 R", b"/Root 1 0 R /Encrypt 99 0 R")
        with self.assertRaisesRegex(PdfError, "encrypted"):
            extract_pdf(pdf)

    def test_malformed_differences_glyph_names_do_not_crash(self):
        # /uFFFFFF is beyond the Unicode range and /uD800 is a lone
        # surrogate: neither may crash extraction (chr() ValueError, or a
        # surrogate that later fails UTF-8 encoding when chunking).  The
        # invalid entries are skipped, later codes keep their numbering,
        # and unmapped codes fall back to the single-byte decoding.
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
            b"/Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            b"/Encoding << /Type /Encoding /Differences [65 /uFFFFFF /uD800 /u0042] >> >>",
            stream(b"BT /F1 12 Tf (ABC) Tj ET"),
        ]
        document = extract_pdf(build_pdf(objects))
        self.assertEqual(document.pages[0], "ABB")
        document.pages[0].encode("utf-8")  # no lone surrogates

    def test_malformed_tounicode_entries_do_not_crash(self):
        # Odd-length hex, a bfrange whose end does not fit the code
        # width, a bfrange whose destination overflows, and an array
        # bfrange running past the code width must not raise
        # ValueError/OverflowError out of extract_pdf: the malformed
        # entries are skipped and the valid mappings still apply.
        cmap = (
            b"2 beginbfchar\n<0001> <0041>\n<2> <0042>\nendbfchar\n"
            b"2 beginbfrange\n<FF> <FFFF> <0043>\n<0003> <0004> <FFFF>\nendbfrange\n"
            b"1 beginbfrange\n<FF> <FF> [<0042> <0043>]\nendbfrange"
        )
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
            b"/Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type0 /BaseFont /SyntheticCJK "
            b"/Encoding /Identity-H /ToUnicode 6 0 R >>",
            stream(b"BT /F1 12 Tf <000100030004> Tj ET"),
            stream(cmap),
        ]
        document = extract_pdf(build_pdf(objects))
        self.assertEqual(document.pages[0], "A\uffff")

    def test_oversized_tounicode_range_is_skipped_not_expanded(self):
        # A bfrange spanning billions of codes must not be expanded
        # entry by entry (memory/time blow-up from a tiny file); it is
        # skipped while valid mappings in the same CMap still apply.
        cmap = (
            b"1 beginbfchar\n<0001> <0041>\nendbfchar\n"
            b"1 beginbfrange\n<00000000> <FFFFFFFF> <0042>\nendbfrange"
        )
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
            b"/Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type0 /BaseFont /SyntheticCJK "
            b"/Encoding /Identity-H /ToUnicode 6 0 R >>",
            stream(b"BT /F1 12 Tf <0001> Tj ET"),
            stream(cmap),
        ]
        document = extract_pdf(build_pdf(objects))
        self.assertEqual(document.pages[0], "A")


class StorePdfTests(unittest.TestCase):
    def test_index_pdf_with_page_citation_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.pdf").write_bytes(simple_pdf([
                b"BT /F1 12 Tf (Cats sleep all day) Tj ET",
                b"BT /F1 12 Tf (Dogs bark at night) Tj ET",
            ], title="Animals"))
            (root / "scan.pdf").write_bytes(simple_pdf([b"q Q"]))
            store = KnowledgeStore(root / "kb.db")
            report = store.index_path(root)
            self.assertEqual(report.indexed, 1)
            self.assertEqual(len(report.errors), 1)
            self.assertIn("scan.pdf", report.errors[0])
            self.assertIn("no extractable text", report.errors[0])
            chunks = store.chunks()
            self.assertEqual({c.page for c in chunks}, {1, 2})
            self.assertTrue(all(c.title == "Animals" for c in chunks))
            dog = [c for c in chunks if "Dogs" in c.text][0]
            self.assertTrue(dog.citation().startswith("notes.pdf p.2:"))
            # Re-index unchanged: skipped, not duplicated.
            again = store.index_path(root)
            self.assertEqual(again.indexed, 0)
            self.assertEqual(len(store.chunks()), len(chunks))
            store.close()

    def test_malformed_pdf_font_table_does_not_block_other_files(self):
        # One PDF with a malformed font table must not abort indexing
        # the whole directory: files after it still get indexed.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            objects = [
                b"<< /Type /Catalog /Pages 2 0 R >>",
                b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> "
                b"/Contents 5 0 R >>",
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                b"/Encoding << /Type /Encoding /Differences [65 /uFFFFFF] >> >>",
                stream(b"BT /F1 12 Tf (Alpha) Tj ET"),
            ]
            (root / "a-bad.pdf").write_bytes(build_pdf(objects))
            (root / "z-good.md").write_text("# Good\n\n searchable content\n",
                                             encoding="utf-8")
            store = KnowledgeStore(root / "kb.db")
            report = store.index_path(root)
            self.assertEqual(report.errors, ())
            self.assertEqual(report.indexed, 2)
            sources = {c.source for c in store.chunks()}
            self.assertEqual(sources, {"a-bad.pdf", "z-good.md"})
            store.close()

    def test_old_database_without_page_column_migrates(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "old.db"
            conn = sqlite3.connect(db)
            conn.executescript(
                """
                CREATE TABLE documents (source TEXT PRIMARY KEY, root TEXT NOT NULL,
                    title TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
                    indexed_at REAL NOT NULL);
                CREATE TABLE chunks (id TEXT PRIMARY KEY, source TEXT NOT NULL,
                    title TEXT NOT NULL, heading TEXT NOT NULL, text TEXT NOT NULL,
                    start_line INTEGER NOT NULL, end_line INTEGER NOT NULL,
                    ordinal INTEGER NOT NULL);
                INSERT INTO documents VALUES ('a.md', 'r', 'A', 'x', 1, 0);
                INSERT INTO chunks VALUES ('c1', 'a.md', 'A', '', 'hello', 1, 1, 0);
                """)
            conn.commit()
            conn.close()
            store = KnowledgeStore(db)
            chunks = store.chunks()
            self.assertEqual(len(chunks), 1)
            self.assertEqual(chunks[0].page, 0)
            store.close()


if __name__ == "__main__":
    unittest.main()
