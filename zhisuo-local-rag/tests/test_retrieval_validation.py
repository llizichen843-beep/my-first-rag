"""HybridRetriever.search top_k validation tests (synthetic data only)."""

from __future__ import annotations

import math
import unittest

from zhisuo.chunking import Chunk
from zhisuo.retrieval import HybridRetriever


def make_retriever() -> HybridRetriever:
    chunks = [
        Chunk(
            id=str(i),
            source=f"{i}.md",
            title="RAG",
            heading="",
            text=f"RAG retrieval document number {i} about generation.",
            start_line=1,
            end_line=1,
        )
        for i in range(10)
    ]
    return HybridRetriever(chunks)


class SearchTopKValidationTests(unittest.TestCase):
    def test_top_k_must_be_positive_integer(self):
        retriever = make_retriever()
        # True used to act as 1, 2.5 returned 3 results, 5.5/nan/inf
        # crashed slicing the candidate pool, and str/None raised a
        # bare TypeError from the ``top_k < 1`` comparison.
        for bad in (0, -1, True, False, 2.5, 5.5, math.nan, math.inf, "3", None):
            with self.subTest(top_k=bad):
                with self.assertRaises(ValueError):
                    retriever.search("RAG retrieval", top_k=bad)

    def test_top_k_validated_even_when_index_empty(self):
        with self.assertRaises(ValueError):
            HybridRetriever([]).search("RAG", top_k=2.5)

    def test_valid_top_k_still_limits_results(self):
        retriever = make_retriever()
        self.assertEqual(len(retriever.search("RAG retrieval", top_k=1)), 1)
        self.assertEqual(len(retriever.search("RAG retrieval", top_k=3)), 3)


if __name__ == "__main__":
    unittest.main()
