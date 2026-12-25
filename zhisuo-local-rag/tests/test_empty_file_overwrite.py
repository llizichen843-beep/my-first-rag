"""Regression tests: clearing a file must overwrite its old chunks.

Previously an empty/whitespace-only file was counted as ``skipped`` and
left untouched in the index, so its previous content stayed searchable
and every re-index reported it as skipped again (the stored hash was
never updated).  Empty content is a successful read of a changed file,
so it must replace the old chunks with none -- the same semantics a
heading-only document or an all-empty-pages PDF already had.
"""

import tempfile
import unittest
from pathlib import Path

from zhisuo.engine import ZhisuoEngine


class EmptyFileOverwriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "docs"
        self.root.mkdir()
        self.engine = ZhisuoEngine(Path(self.tmp.name) / "kb.db")

    def tearDown(self):
        self.engine.close()
        self.tmp.cleanup()

    def sources_for(self, query):
        return [r.chunk.source for r in self.engine.search(query)]

    def test_cleared_file_removes_old_chunks_and_updates_hash(self):
        note = self.root / "note.md"
        note.write_text("# 笔记\n\n独一无二的旧内容关键词甲乙丙。\n", encoding="utf-8")
        (self.root / "other.md").write_text(
            "# 其他\n\n另一篇文档讲的是桥梁工程。\n", encoding="utf-8"
        )
        first = self.engine.index_path(self.root)
        self.assertEqual(first.indexed, 2)
        self.assertIn("note.md", self.sources_for("旧内容关键词甲乙丙"))

        note.write_text("", encoding="utf-8")
        second = self.engine.index_path(self.root)
        # The cleared file is processed as a change, not skipped; the
        # untouched file is still skipped by hash.
        self.assertEqual((second.indexed, second.skipped, second.chunks), (1, 1, 0))
        self.assertNotIn("note.md", self.sources_for("旧内容关键词甲乙丙"))
        stats = self.engine.stats()
        # The (now empty) document row stays tracked with zero chunks.
        self.assertEqual(stats["documents"], 2)
        self.assertEqual(stats["chunks"], 1)

        # Hash was updated, so re-indexing the still-empty file skips it.
        third = self.engine.index_path(self.root)
        self.assertEqual((third.indexed, third.skipped), (0, 2))

    def test_whitespace_and_script_only_html_also_overwrite(self):
        cases = [
            ("blank.txt", "桥梁工程的旧正文内容。", "  \n\t\n", "桥梁工程"),
            (
                "page.html",
                "<html><body><p>潮汐由月球引力引起。</p></body></html>",
                "<html><head><script>alert(1)</script></head>"
                "<body><style>.x{}</style></body></html>",
                "潮汐 月球引力",
            ),
        ]
        for name, before, after, query in cases:
            with self.subTest(name=name):
                path = self.root / name
                path.write_text(before, encoding="utf-8")
                self.engine.index_path(self.root)
                self.assertIn(name, self.sources_for(query))

                path.write_text(after, encoding="utf-8")
                report = self.engine.index_path(self.root)
                self.assertEqual(report.indexed, 1)
                self.assertEqual(report.chunks, 0)
                self.assertNotIn(name, self.sources_for(query))
                path.unlink()
                self.engine.index_path(self.root)

    def test_refill_after_clear_indexes_new_content_only(self):
        note = self.root / "note.md"
        note.write_text("# 笔记\n\n旧主题讲的是桥梁工程。\n", encoding="utf-8")
        self.engine.index_path(self.root)
        note.write_text("", encoding="utf-8")
        self.engine.index_path(self.root)

        note.write_text("# 笔记\n\n新主题讲的是海洋潮汐。\n", encoding="utf-8")
        report = self.engine.index_path(self.root)
        self.assertEqual(report.indexed, 1)
        self.assertIn("note.md", self.sources_for("海洋潮汐"))
        self.assertNotIn("note.md", self.sources_for("桥梁工程"))

    def test_initially_empty_file_is_tracked_then_skipped(self):
        (self.root / "empty.md").write_text("", encoding="utf-8")
        first = self.engine.index_path(self.root)
        self.assertEqual((first.indexed, first.skipped, first.chunks), (1, 0, 0))
        self.assertEqual(self.engine.stats()["documents"], 1)
        self.assertEqual(self.engine.stats()["chunks"], 0)
        second = self.engine.index_path(self.root)
        self.assertEqual((second.indexed, second.skipped), (0, 1))

    def test_single_file_index_clear_overwrites(self):
        note = self.root / "solo.md"
        note.write_text("# 独立文件\n\n单文件索引的旧内容关键词。\n", encoding="utf-8")
        self.engine.index_path(note)
        self.assertIn("solo.md", self.sources_for("单文件索引 旧内容"))

        note.write_text("   \n", encoding="utf-8")
        report = self.engine.index_path(note)
        self.assertEqual((report.indexed, report.skipped, report.chunks), (1, 0, 0))
        self.assertNotIn("solo.md", self.sources_for("单文件索引 旧内容"))
        self.assertEqual(self.engine.stats()["chunks"], 0)


if __name__ == "__main__":
    unittest.main()
