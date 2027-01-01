"""Iteration mark and supplementary-plane Han must be searchable.

``人々`` used to tokenise to just ``人`` (the iteration mark ``々``
fell outside the token pattern, taking the ``人々`` bigram with it),
and ``𠮷野家`` dropped its first character because CJK extension B
and beyond were not covered either.
"""

import unittest

from zhisuo.chunking import Chunk
from zhisuo.retrieval import HybridRetriever
from zhisuo.tokenizer import tokenize


def _chunk(text: str, source: str) -> Chunk:
    return Chunk(
        id=source,
        source=source,
        title="",
        heading="",
        text=text,
        start_line=1,
        end_line=1,
    )


class IterationMarkTokenizeTests(unittest.TestCase):
    def test_iteration_mark_keeps_bigram(self):
        self.assertIn("人々", tokenize("人々"))
        self.assertIn("時々", tokenize("時々"))

    def test_extension_b_han_tokenises(self):
        tokens = tokenize("𠮷野家")
        self.assertIn("𠮷", tokens)
        self.assertIn("𠮷野", tokens)

    def test_iteration_query_finds_document(self):
        retriever = HybridRetriever(
            [
                _chunk("人々が集まって祭りを開きました。", "matsuri.md"),
                _chunk("知識庫の検索について説明します。", "search.md"),
            ]
        )
        results = retriever.search("人々")
        self.assertTrue(results)
        self.assertEqual(results[0].chunk.source, "matsuri.md")


if __name__ == "__main__":
    unittest.main()
