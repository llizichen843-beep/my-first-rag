"""Inline HTML markup must not split words or phrases (synthetic data)."""

from __future__ import annotations

import unittest
from pathlib import Path

from zhisuo.store import extract_text
from zhisuo.tokenizer import tokenize


class HtmlInlineTextTests(unittest.TestCase):
    def extract(self, markup: str) -> str:
        return extract_text(Path("page.html"), markup.encode("utf-8"))

    def test_inline_tag_does_not_split_a_word(self):
        text = self.extract(
            "<p>The know<b>ledge</b> base uses <em>retrieval</em> "
            "augmented generation.</p>"
        )
        self.assertEqual(
            text,
            "The knowledge base uses retrieval augmented generation.",
        )
        self.assertIn("knowledge", tokenize(text))

    def test_inline_tag_does_not_split_a_chinese_phrase(self):
        text = self.extract("<p>检索<b>系统</b>的设计要点</p>")
        self.assertEqual(text, "检索系统的设计要点")
        tokens = tokenize(text)
        # Bigrams spanning the inline tag boundary must survive.
        self.assertIn("索系", tokens)
        self.assertIn("统的", tokens)

    def test_real_spaces_around_inline_tags_are_kept(self):
        text = self.extract("<p>hello <b>world</b> again</p>")
        self.assertEqual(text, "hello world again")

    def test_block_elements_stay_separate(self):
        text = self.extract(
            "<h1>海洋</h1><p>潮汐由月球引力引起。</p>"
            "<ul><li>第一项</li><li>第二项</li></ul>"
            "<table><tr><td>甲</td><td>乙</td></tr></table>"
        )
        self.assertEqual(
            text.split("\n\n"),
            ["海洋", "潮汐由月球引力引起。", "第一项", "第二项", "甲", "乙"],
        )

    def test_pre_block_keeps_its_lines(self):
        text = self.extract(
            "<p>示例：</p><pre>def f(x):\n    return x + 1</pre><p>结束。</p>"
        )
        self.assertIn("def f(x):\n    return x + 1", text)

    def test_source_formatting_whitespace_collapses(self):
        text = self.extract(
            "<p>\n  hello\n   <b>world</b>\n</p>"
        )
        self.assertEqual(text, "hello world")


if __name__ == "__main__":
    unittest.main()
