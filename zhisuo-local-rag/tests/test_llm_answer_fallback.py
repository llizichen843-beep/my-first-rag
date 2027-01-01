"""llm_answer must fall back to the extractive answer on any failure.

Regression: a 200 response whose ``content`` was null / a list of parts /
a number, or whose ``choices``/``message`` shape was wrong, raised
AttributeError/TypeError instead of falling back, contradicting the
docstring's "Any failure falls back to the extractive answer".
"""

import json
import os
import unittest
from unittest.mock import patch

from zhisuo.answer import llm_answer
from zhisuo.chunking import Chunk
from zhisuo.retrieval import SearchResult


def _results():
    chunk = Chunk(
        id="1",
        source="a.md",
        title="t",
        heading="h",
        text="知识库检索使用引用。知识库检索需要证据支撑。",
        start_line=1,
        end_line=2,
    )
    return [
        SearchResult(
            chunk=chunk,
            score=1.0,
            bm25=2.0,
            tfidf=0.5,
            matched_terms=("知识库",),
            coverage=0.9,
        )
    ]


class _Response:
    def __init__(self, payload):
        self._body = (
            payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self._body


class LlmAnswerFallbackTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(
            os.environ,
            {"ZHISUO_LLM_API_KEY": "test-key", "ZHISUO_LLM_MODEL": "test-model"},
        )
        env.start()
        self.addCleanup(env.stop)

    def _ask(self, payload):
        with patch(
            "zhisuo.answer.urllib.request.urlopen", return_value=_Response(payload)
        ):
            return llm_answer("知识库检索", _results())

    def test_malformed_payloads_fall_back(self):
        payloads = [
            {"choices": [{"message": {"content": None}}]},
            {"choices": [{"message": {"content": [{"type": "text", "text": "hi"}]}}]},
            {"choices": [{"message": {"content": 123}}]},
            {"choices": [{"message": {"content": "   "}}]},
            {"choices": [{"message": "nope"}]},
            {"choices": "nope"},
            {"choices": []},
            {"error": {"message": "boom"}},
            ["not", "a", "dict"],
            b"not json at all",
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                answer = self._ask(payload)
                self.assertEqual(answer.mode, "extractive")
                self.assertIn("知识库", answer.text)

    def test_well_formed_payload_still_used(self):
        answer = self._ask(
            {"choices": [{"message": {"content": "  改写后的回答 [1]  "}}]}
        )
        self.assertEqual(answer.mode, "llm")
        self.assertEqual(answer.text, "改写后的回答 [1]")


if __name__ == "__main__":
    unittest.main()
