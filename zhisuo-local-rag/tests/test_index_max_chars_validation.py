"""index_path must validate max_chars even when nothing gets chunked.

Regression: chunk_document only saw max_chars for files actually
(re)chunked, so an empty directory or a run where every file was
unchanged (hash-skipped) silently accepted 50, True, 2.5 or "900".
"""

import tempfile
import unittest
from pathlib import Path

from zhisuo.store import KnowledgeStore

BAD = [50, 120, True, 2.5, "900", None, float("nan")]


class IndexMaxCharsValidationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "a.md").write_text("# T\nhello world content", encoding="utf-8")
        self.store = KnowledgeStore(self.root / "db.sqlite")

    def tearDown(self):
        self.store.close()
        self._tmp.cleanup()

    def test_rejected_when_all_files_unchanged(self):
        self.store.index_path(self.root)
        for bad in BAD:
            with self.subTest(max_chars=bad):
                with self.assertRaises(ValueError):
                    self.store.index_path(self.root, max_chars=bad)

    def test_rejected_for_empty_directory(self):
        empty = self.root / "empty"
        empty.mkdir()
        for bad in BAD:
            with self.subTest(max_chars=bad):
                with self.assertRaises(ValueError):
                    self.store.index_path(empty, max_chars=bad)

    def test_valid_values_still_index(self):
        report = self.store.index_path(self.root, max_chars=121)
        self.assertEqual(report.indexed, 1)
        report = self.store.index_path(self.root, max_chars=900)
        self.assertEqual(report.skipped, 1)


if __name__ == "__main__":
    unittest.main()
