import json
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from zhisuo.chunking import chunk_document
from zhisuo.engine import ZhisuoEngine
from zhisuo.evaluate import evaluate
from zhisuo.tokenizer import tokenize
from zhisuo.web import make_handler


class TokenizerTests(unittest.TestCase):
    def test_chinese_unigrams_and_bigrams(self):
        tokens = tokenize("知识库检索 RAG")
        self.assertIn("知识", tokens)
        self.assertIn("识库", tokens)
        self.assertIn("检索", tokens)
        self.assertIn("rag", tokens)

    def test_question_words_are_not_content(self):
        self.assertNotIn("什么", tokenize("什么是检索？"))


class ChunkingTests(unittest.TestCase):
    def test_heading_and_line_provenance(self):
        title, chunks = chunk_document(
            "notes.md",
            "# 总标题\n\n## 第一节\n\n第一段内容，足够长。\n\n## 第二节\n\n第二段内容，足够长。\n",
        )
        self.assertEqual(title, "总标题")
        self.assertEqual(len(chunks), 2)
        self.assertIn("第一节", chunks[0].heading)
        self.assertEqual(chunks[0].start_line, 5)
        self.assertIn("第二节", chunks[1].heading)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "docs"
        self.root.mkdir()
        (self.root / "rag.md").write_text(
            "# RAG\n\n## 原理\n\n检索增强生成先检索证据，再生成带引用的回答，因此能减少幻觉。\n",
            encoding="utf-8",
        )
        (self.root / "food.md").write_text(
            "# 饮食\n\n## 早餐\n\n燕麦、鸡蛋和水果可以组成均衡的早餐。\n",
            encoding="utf-8",
        )
        self.engine = ZhisuoEngine(Path(self.tmp.name) / "kb.db")

    def tearDown(self):
        self.engine.close()
        self.tmp.cleanup()

    def test_incremental_index_update_and_delete(self):
        first = self.engine.index_path(self.root)
        self.assertEqual(first.indexed, 2)
        second = self.engine.index_path(self.root)
        self.assertEqual((second.indexed, second.skipped), (0, 2))

        (self.root / "food.md").write_text(
            "# 饮食\n\n## 晚餐\n\n清淡的晚餐有助于睡眠。\n", encoding="utf-8"
        )
        third = self.engine.index_path(self.root)
        self.assertEqual((third.indexed, third.skipped), (1, 1))

        (self.root / "food.md").unlink()
        fourth = self.engine.index_path(self.root)
        self.assertEqual(fourth.removed, 1)
        self.assertEqual(self.engine.stats()["documents"], 1)

    def test_search_ranking_and_cited_answer(self):
        self.engine.index_path(self.root)
        results = self.engine.search("RAG 为什么能减少幻觉？")
        self.assertTrue(results)
        self.assertEqual(results[0].chunk.source, "rag.md")

        answer = self.engine.ask("RAG 为什么能减少幻觉？")
        self.assertNotEqual(answer.confidence, "insufficient")
        self.assertIn("[1]", answer.text)
        self.assertEqual(answer.citations[0]["source"], "rag.md")

    def test_abstains_without_evidence(self):
        self.engine.index_path(self.root)
        answer = self.engine.ask("火星殖民地的年度预算是多少？")
        self.assertEqual(answer.confidence, "insufficient")
        self.assertIn("没有找到足够证据", answer.text)

    def test_gb18030_and_html(self):
        (self.root / "legacy.txt").write_bytes("中文旧编码文档，讲的是桥梁工程。".encode("gb18030"))
        (self.root / "page.html").write_text(
            "<html><head><style>.x{}</style></head><body><h1>海洋</h1>"
            "<p>潮汐主要由月球引力引起。</p><script>alert(1)</script></body></html>",
            encoding="utf-8",
        )
        self.engine.index_path(self.root)
        self.assertEqual(self.engine.search("桥梁工程")[0].chunk.source, "legacy.txt")
        self.assertEqual(self.engine.search("潮汐 月球引力")[0].chunk.source, "page.html")

    def test_evaluation_metrics(self):
        self.engine.index_path(self.root)
        report = evaluate(
            self.engine,
            [
                {"question": "RAG 如何减少幻觉", "expected_sources": ["rag.md"],
                 "expected_keywords": ["引用"]},
                {"question": "均衡早餐吃什么", "expected_sources": ["food.md"],
                 "expected_keywords": ["燕麦"]},
            ],
            top_k=3,
        )
        self.assertEqual(report["recall_at_k"], 1.0)
        self.assertGreater(report["mrr"], 0.5)
        self.assertEqual(report["keyword_hit_rate"], 1.0)


class WebTests(unittest.TestCase):
    def test_ask_and_add_note_over_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZhisuoEngine(Path(tmp) / "kb.db")
            engine.add_note("初始笔记", "知索是一个本地知识库，回答会标注引用来源。")
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(engine))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            try:
                with urllib.request.urlopen(base + "/api/ask?q=" + urllib.parse.quote("知索是什么？")) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                self.assertIn("本地知识库", payload["answer"])

                request = urllib.request.Request(
                    base + "/api/notes",
                    data=json.dumps({"title": "新想法", "content": "把评估集当作产品的回归测试。"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(request) as resp:
                    self.assertEqual(resp.status, 201)
                results = engine.search("评估集 回归测试")
                self.assertTrue(results)
                self.assertIn("评估集", results[0].chunk.text)
            finally:
                server.shutdown()
                server.server_close()
                engine.close()


if __name__ == "__main__":
    unittest.main()
