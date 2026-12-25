"""Chunk-size parameter validation and the max_chars cap.

Regression coverage for three related defects in ``chunk_document``:

- ``overlap_chars >= max_chars`` made the long-sentence splitter re-slice
  the same text forever (a hang, not an error).
- A negative ``overlap_chars`` turned ``text[-overlap:]`` into almost the
  whole previous chunk, silently duplicating it.
- Packing prepended the full overlap tail to the next unit, so a packed
  chunk could exceed ``max_chars`` (800 + 120 overlap + 2 separator = 922
  against a 900 cap).
"""

import unittest

from zhisuo.chunking import chunk_document, chunk_pdf_document

LONG_SENTENCE = "# 标题\n\n" + "甲" * 2000


class ChunkParamValidationTests(unittest.TestCase):
    def test_invalid_max_chars_rejected(self):
        for bad in (99, 0, -100, True, 900.0, "900", None):
            with self.subTest(max_chars=bad):
                with self.assertRaises(ValueError):
                    chunk_document("a.md", LONG_SENTENCE, max_chars=bad)

    def test_invalid_overlap_chars_rejected(self):
        for bad in (-1, -120, 900, 901, True, 1.5, "120", None):
            with self.subTest(overlap_chars=bad):
                with self.assertRaises(ValueError):
                    chunk_document("a.md", LONG_SENTENCE, overlap_chars=bad)

    def test_overlap_equal_to_max_chars_rejected_instead_of_hanging(self):
        with self.assertRaises(ValueError):
            chunk_document("a.md", LONG_SENTENCE, max_chars=100, overlap_chars=100)

    def test_pdf_params_validated_even_when_all_pages_empty(self):
        with self.assertRaises(ValueError):
            chunk_pdf_document("a.pdf", ["", "  "], max_chars=100, overlap_chars=100)
        with self.assertRaises(ValueError):
            chunk_pdf_document("a.pdf", [], max_chars=50)

    def test_boundary_params_accepted_and_respect_cap(self):
        for overlap in (0, 1, 99):
            with self.subTest(overlap_chars=overlap):
                _, chunks = chunk_document(
                    "a.md", LONG_SENTENCE, max_chars=100, overlap_chars=overlap
                )
                self.assertTrue(chunks)
                self.assertTrue(all(len(chunk.text) <= 100 for chunk in chunks))


class ChunkCapTests(unittest.TestCase):
    def test_packed_overlap_does_not_exceed_max_chars(self):
        text = "# 标题\n\n" + "甲" * 800 + "\n\n" + "乙" * 800
        _, chunks = chunk_document("a.md", text)  # defaults: 900 / 120
        self.assertEqual(len(chunks), 2)
        self.assertTrue(all(len(chunk.text) <= 900 for chunk in chunks))
        # The second chunk keeps its full unit plus a capped overlap tail
        # (900 - 800 - 2 separator = 98 chars of the previous chunk).
        self.assertIn("乙" * 800, chunks[1].text)
        self.assertIn("甲" * 98, chunks[1].text)

    def test_unit_at_cap_gets_no_overlap(self):
        text = "# 标题\n\n" + "甲" * 500 + "\n\n" + "乙" * 900
        _, chunks = chunk_document("a.md", text)
        self.assertTrue(all(len(chunk.text) <= 900 for chunk in chunks))
        self.assertNotIn("甲", chunks[-1].text)

    def test_long_sentence_pieces_respect_cap_with_overlap(self):
        _, chunks = chunk_document("a.md", LONG_SENTENCE)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk.text) <= 900 for chunk in chunks))


if __name__ == "__main__":
    unittest.main()
