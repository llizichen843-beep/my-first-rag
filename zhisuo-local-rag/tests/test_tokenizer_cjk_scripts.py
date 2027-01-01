"""Kana/Hangul text must be searchable, not silently dropped.

The token pattern used to cover only Han characters, so a purely kana
query such as ``さくら`` tokenised to an empty list and ``search``
returned no results even for a document containing the word.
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


class CjkScriptTokenizeTests(unittest.TestCase):
    def test_pure_hiragana_query_tokenises(self):
        tokens = tokenize("さくら")
        self.assertIn("さく", tokens)
        self.assertIn("くら", tokens)

    def test_katakana_tokenises(self):
        self.assertIn("カタ", tokenize("カタカナ"))

    def test_hangul_tokenises(self):
        tokens = tokenize("한국어 검색")
        self.assertIn("한국", tokens)
        self.assertIn("검색", tokens)

    def test_mixed_japanese_keeps_kana_bigrams(self):
        tokens = tokenize("東京の天気")
        self.assertIn("東京", tokens)
        self.assertIn("の天", tokens)

    def test_japanese_particles_dropped_as_unigrams_only(self):
        tokens = tokenize("東京の天気")
        self.assertNotIn("の", tokens)
        self.assertIn("の", tokenize("東京の天気", keep_stopwords=True))


class CjkScriptSearchTests(unittest.TestCase):
    def test_pure_kana_query_finds_document(self):
        retriever = HybridRetriever(
            [
                _chunk("さくらが咲きました。春の花です。", "sakura.md"),
                _chunk("知識庫の検索について説明します。", "search.md"),
            ]
        )
        results = retriever.search("さくら")
        self.assertTrue(results)
        self.assertEqual(results[0].chunk.source, "sakura.md")

    def test_hangul_query_finds_document(self):
        retriever = HybridRetriever(
            [
                _chunk("한국어 검색 기능을 설명합니다.", "ko.md"),
                _chunk("中文检索功能说明。", "zh.md"),
            ]
        )
        results = retriever.search("한국어 검색")
        self.assertTrue(results)
        self.assertEqual(results[0].chunk.source, "ko.md")


if __name__ == "__main__":
    unittest.main()
