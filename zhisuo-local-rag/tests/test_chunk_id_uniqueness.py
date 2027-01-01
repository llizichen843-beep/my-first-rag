"""Chunk ids must be unique within a document.

Regression coverage: the id digest covered only
``(source, start_line, end_line, text)``.  Pieces split from one long
unit share that unit's line provenance, so when a paragraph repeats
the same sentence (boilerplate, log lines, a repeated disclaimer)
several pieces have identical text *and* identical provenance, hence
identical ids.  The store keys chunks by id with
``INSERT OR REPLACE``, so those pieces silently overwrote each other:
``index_path`` reported N chunks while fewer were actually stored.
"""

import tempfile
import unittest
from pathlib import Path

from zhisuo.chunking import chunk_document, chunk_pdf_document
from zhisuo.store import KnowledgeStore

# A 60-char sentence repeated in one paragraph collides even with the
# default 900/120 chunking: 4 chunks, only 3 unique ids before the fix.
REPEATED = "# 标题\n\n" + ("甲" * 59 + "。") * 40 + "\n"


class ChunkIdUniquenessTests(unittest.TestCase):
    def test_repeated_sentence_pieces_have_unique_ids(self):
        _, chunks = chunk_document("a.md", REPEATED)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(len({chunk.id for chunk in chunks}), len(chunks))

    def test_zero_overlap_repeated_pieces_have_unique_ids(self):
        text = "# 标题\n\n" + ("甲" * 150 + "。") * 10
        _, chunks = chunk_document(
            "a.md", text, max_chars=200, overlap_chars=0
        )
        self.assertEqual(len(chunks), 10)
        self.assertEqual(len({chunk.id for chunk in chunks}), len(chunks))

    def test_pdf_repeated_pieces_have_unique_ids(self):
        _, chunks = chunk_pdf_document(
            "a.pdf", [("甲" * 59 + "。") * 40]
        )
        self.assertGreater(len(chunks), 1)
        self.assertEqual(len({chunk.id for chunk in chunks}), len(chunks))

    def test_ids_are_deterministic(self):
        _, first = chunk_document("a.md", REPEATED)
        _, second = chunk_document("a.md", REPEATED)
        self.assertEqual(
            [chunk.id for chunk in first], [chunk.id for chunk in second]
        )

    def test_store_keeps_every_reported_chunk(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.md"
            path.write_text(REPEATED, encoding="utf-8")
            store = KnowledgeStore(":memory:")
            try:
                report = store.index_path(path)
                self.assertEqual(len(store.chunks()), report.chunks)
                self.assertEqual(store.stats()["chunks"], report.chunks)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
