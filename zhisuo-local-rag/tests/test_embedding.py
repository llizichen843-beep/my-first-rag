"""Embedding fusion tests.

The fake providers below return hand-made vectors on purpose: they verify
the fusion mechanics (a third RRF signal that can retrieve chunks with no
lexical overlap), not semantic quality.  The hashing embedder is lexical
character-overlap, and its tests assert exactly that and no more.
"""

import math
import tempfile
import unittest
from pathlib import Path

from zhisuo.answer import extractive_answer
from zhisuo.chunking import Chunk
from zhisuo.cli import build_parser
from zhisuo.embedding import HashingFeatureEmbedder
from zhisuo.engine import ZhisuoEngine
from zhisuo.retrieval import HybridRetriever, SearchResult


def chunk(source, title, text):
    return Chunk(
        id=source, source=source, title=title, heading="",
        text=text, start_line=1, end_line=1,
    )


CHUNKS = [
    chunk("rag.md", "RAG", "检索增强生成先检索证据，再生成带引用的回答，因此能减少幻觉。"),
    chunk("food.md", "饮食", "燕麦、鸡蛋和水果可以组成均衡的早餐。"),
    chunk("car.md", "出行", "轿车在高速公路上行驶需要保持安全车距。"),
    chunk("retrieval.md", "检索", "BM25 擅长精确匹配关键词，向量检索衡量主题相似度。"),
]


class ConceptProvider:
    """Maps 汽车/automobile/轿车 to one concept vector; everything else apart."""

    name = "fake-concept-provider (test only)"

    def embed(self, texts):
        vectors = []
        for text in texts:
            if any(word in text for word in ("汽车", "automobile", "轿车")):
                vectors.append((1.0, 0.0))
            elif "早餐" in text or "燕麦" in text:
                vectors.append((0.0, 1.0))
            else:
                vectors.append((0.2, 0.2))
        return vectors


class NoEmbeddingRegressionTests(unittest.TestCase):
    """Without a provider, results must be bit-for-bit the original ones.

    The pinned scores were recorded from the pre-embedding retriever
    (main dfe34b7) on this exact fixture.
    """

    def test_pinned_scores_and_order(self):
        retriever = HybridRetriever(CHUNKS)
        self.assertFalse(retriever.has_embedding)

        results = retriever.search("RAG 为什么能减少幻觉？", top_k=3)
        self.assertEqual([r.chunk.source for r in results], ["rag.md"])
        self.assertEqual(results[0].score, 0.03278688524590164)
        self.assertEqual(results[0].bm25, 10.645086910100611)
        self.assertEqual(results[0].tfidf, 0.43911506459700467)
        self.assertIsNone(results[0].embedding)
        self.assertNotIn("embedding", results[0].as_dict())

        results = retriever.search("均衡早餐", top_k=3)
        self.assertEqual(
            [r.chunk.source for r in results], ["food.md", "retrieval.md"]
        )
        self.assertEqual(results[0].score, 0.03278688524590164)
        self.assertEqual(results[1].score, 0.03225806451612903)

    def test_no_lexical_overlap_still_returns_nothing(self):
        retriever = HybridRetriever(CHUNKS)
        self.assertEqual(retriever.search("automobile"), [])
        self.assertEqual(retriever.search(""), [])
        self.assertEqual(retriever.search("？？？"), [])


class EmbeddingFusionTests(unittest.TestCase):
    def test_embedding_retrieves_chunk_without_lexical_overlap(self):
        retriever = HybridRetriever(CHUNKS, embedding_provider=ConceptProvider())
        self.assertTrue(retriever.has_embedding)
        results = retriever.search("automobile", top_k=3)
        self.assertTrue(results)
        self.assertEqual(results[0].chunk.source, "car.md")
        self.assertEqual(results[0].bm25, 0.0)
        self.assertEqual(results[0].tfidf, 0.0)
        self.assertAlmostEqual(results[0].embedding, 1.0)
        self.assertEqual(results[0].as_dict()["embedding"], 1.0)

    def test_embedding_weight_can_flip_fused_order(self):
        # A wins both lexical signals, B wins the embedding signal.
        # At weight 1 the lexical winner stays first; at weight 3 the
        # embedding winner overtakes it.  Vocabularies are disjoint so
        # MMR redundancy does not interfere.
        chunks = [
            chunk("a.md", "甲", "苹果 香蕉 葡萄 西瓜 芒果"),
            chunk("b.md", "乙", "苹果 钢琴 小提琴 大提琴 长笛"),
            chunk("c.md", "丙", "海洋 潮汐 月球 引力 海岸"),
        ]

        class Provider:
            def embed(self, texts):
                out = []
                for text in texts:
                    if "钢琴" in text:
                        out.append((1.0, 0.0))
                    elif text == "苹果":  # the query itself
                        out.append((0.8, 0.6))
                    elif "香蕉" in text:  # chunk a.md
                        out.append((0.0, 1.0))
                    else:
                        out.append((0.0, 1.0))
                return out

        light = HybridRetriever(
            chunks, embedding_provider=Provider(), embedding_weight=1.0
        ).search("苹果", top_k=2)
        heavy = HybridRetriever(
            chunks, embedding_provider=Provider(), embedding_weight=3.0
        ).search("苹果", top_k=2)
        self.assertEqual(light[0].chunk.source, "a.md")
        self.assertEqual(heavy[0].chunk.source, "b.md")

    def test_min_score_filters_weak_embedding_matches(self):
        retriever = HybridRetriever(
            CHUNKS,
            embedding_provider=ConceptProvider(),
            embedding_min_score=0.9,
        )
        results = retriever.search("automobile", top_k=5)
        self.assertEqual([r.chunk.source for r in results], ["car.md"])

    def test_invalid_configuration_rejected(self):
        with self.assertRaises(ValueError):
            HybridRetriever(CHUNKS, embedding_weight=0)
        with self.assertRaises(ValueError):
            HybridRetriever(CHUNKS, embedding_weight=math.inf)
        with self.assertRaises(ValueError):
            HybridRetriever(CHUNKS, embedding_min_score=1.0)
        with self.assertRaises(ValueError):
            HybridRetriever(CHUNKS, embedding_min_score=-0.1)

    def test_invalid_provider_vectors_rejected(self):
        class WrongCount:
            def embed(self, texts):
                return [(1.0, 0.0)]

        class NanVector:
            def embed(self, texts):
                return [(math.nan, 0.0) for _ in texts]

        class Ragged:
            def embed(self, texts):
                return [(1.0, 0.0), (1.0,), (0.0, 1.0), (1.0, 1.0)][: len(texts)]

        class Exploding:
            def embed(self, texts):
                raise OSError("model file missing")

        for provider in (WrongCount(), NanVector(), Ragged()):
            with self.assertRaises(ValueError):
                HybridRetriever(CHUNKS, embedding_provider=provider)
        with self.assertRaises(RuntimeError):
            HybridRetriever(CHUNKS, embedding_provider=Exploding())

    def test_query_dimension_mismatch_rejected(self):
        class Shifting:
            def __init__(self):
                self.calls = 0

            def embed(self, texts):
                self.calls += 1
                if self.calls == 1:
                    return [(1.0, 0.0) for _ in texts]
                return [(1.0, 0.0, 0.0) for _ in texts]

        retriever = HybridRetriever(CHUNKS, embedding_provider=Shifting())
        with self.assertRaises(ValueError):
            retriever.search("汽车")


class HashingFeatureEmbedderTests(unittest.TestCase):
    def test_deterministic_unit_norm_and_dimension(self):
        embedder = HashingFeatureEmbedder(dimensions=128)
        first, second = embedder.embed(["知识库检索", "知识库检索"])
        self.assertEqual(first, second)
        self.assertEqual(len(first), 128)
        self.assertAlmostEqual(math.sqrt(sum(v * v for v in first)), 1.0)

    def test_character_overlap_scores_higher_than_unrelated(self):
        embedder = HashingFeatureEmbedder()

        def cosine(a, b):
            va, vb = embedder.embed([a, b])
            return sum(x * y for x, y in zip(va, vb))

        self.assertGreater(
            cosine("向量检索与主题相似度", "向量检索衡量主题相似度"),
            cosine("向量检索与主题相似度", "燕麦鸡蛋水果早餐"),
        )

    def test_empty_text_is_zero_vector(self):
        (vector,) = HashingFeatureEmbedder().embed(["  。！？ "])
        self.assertTrue(all(value == 0.0 for value in vector))

    def test_invalid_parameters_rejected(self):
        with self.assertRaises(ValueError):
            HashingFeatureEmbedder(dimensions=4)
        with self.assertRaises(ValueError):
            HashingFeatureEmbedder(ngram_min=3, ngram_max=2)


class EngineAndCliTests(unittest.TestCase):
    def test_engine_with_hashing_provider_and_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZhisuoEngine(
                Path(tmp) / "kb.db",
                embedding_provider=HashingFeatureEmbedder(),
            )
            try:
                engine.add_note("检索笔记", "向量检索衡量主题相似度，BM25 抓精确词面。")
                engine.add_note("早餐笔记", "燕麦、鸡蛋和水果组成均衡早餐。")
                results = engine.search("向量检索 主题相似度")
                self.assertTrue(results)
                self.assertIn("向量检索", results[0].chunk.text)
                self.assertIsNotNone(results[0].embedding)
                self.assertIn("embedding", engine.stats())
                self.assertIn("lexical", engine.stats()["embedding"]["provider"])
            finally:
                engine.close()

    def test_default_engine_stats_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZhisuoEngine(Path(tmp) / "kb.db")
            try:
                self.assertNotIn("embedding", engine.stats())
            finally:
                engine.close()

    def test_cli_embedding_option_defaults_to_none(self):
        parser = build_parser()
        self.assertEqual(parser.parse_args(["search", "预算"]).embedding, "none")
        self.assertEqual(
            parser.parse_args(["search", "预算", "--embedding", "hashing"]).embedding,
            "hashing",
        )
        self.assertEqual(
            parser.parse_args(["eval", "x.jsonl", "--embedding", "hashing"]).embedding,
            "hashing",
        )


class EmbeddingConfidenceTests(unittest.TestCase):
    def _result(self, embedding):
        return SearchResult(
            chunk=CHUNKS[2], score=0.01, bm25=0.0, tfidf=0.0,
            matched_terms=(), coverage=0.0, embedding=embedding,
        )

    def test_strong_embedding_only_hit_answers_with_low_confidence(self):
        answer = extractive_answer("automobile", [self._result(0.9)])
        self.assertEqual(answer.confidence, "low")
        self.assertIn("轿车", answer.text)

    def test_weak_embedding_only_hit_still_abstains(self):
        answer = extractive_answer("automobile", [self._result(0.3)])
        self.assertEqual(answer.confidence, "insufficient")

    def test_max_sentences_must_be_positive_int(self):
        # 0/-1 used to return one sentence anyway; bool/float
        # slipped through as 1/2.5.
        for bad in (0, -1, True, 2.5, "3"):
            with self.assertRaises(ValueError):
                extractive_answer("automobile", [self._result(0.9)], max_sentences=bad)

if __name__ == "__main__":
    unittest.main()
