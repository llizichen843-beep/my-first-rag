"""Same-named files from different roots must not overwrite each other.

Documents used to be keyed by relative ``source`` alone, so indexing a
second directory containing e.g. ``note.md`` silently replaced the
first directory's ``note.md`` (and re-indexing either root flip-flopped
the content, never reporting the file as skipped).
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from zhisuo.engine import ZhisuoEngine
from zhisuo.store import KnowledgeStore

ALPHA_TEXT = "# 甲\n\n海洋潮汐与月球引力密切相关，涨潮退潮每日两次。\n"
BETA_TEXT = "# 乙\n\n桥梁工程需要考虑风荷载与地震作用的设计规范。\n"


class MultiRootIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.alpha = base / "alpha"
        self.beta = base / "beta"
        self.alpha.mkdir()
        self.beta.mkdir()
        (self.alpha / "note.md").write_text(ALPHA_TEXT, encoding="utf-8")
        (self.beta / "note.md").write_text(BETA_TEXT, encoding="utf-8")
        self.engine = ZhisuoEngine(base / "kb.db")

    def tearDown(self) -> None:
        self.engine.close()
        self.tmp.cleanup()

    def texts_for(self, query: str) -> list[str]:
        return [r.chunk.text for r in self.engine.search(query)]

    def test_same_named_files_from_two_roots_coexist(self) -> None:
        self.engine.index_path(self.alpha)
        self.engine.index_path(self.beta)
        stats = self.engine.stats()
        self.assertEqual(stats["documents"], 2)
        self.assertEqual(stats["chunks"], 2)
        self.assertTrue(any("海洋潮汐" in t for t in self.texts_for("海洋潮汐月球引力")))
        self.assertTrue(any("桥梁工程" in t for t in self.texts_for("桥梁工程风荷载")))

    def test_reindexing_either_root_skips_unchanged_files(self) -> None:
        self.engine.index_path(self.alpha)
        self.engine.index_path(self.beta)
        for root in (self.alpha, self.beta):
            report = self.engine.index_path(root)
            self.assertEqual(report.indexed, 0)
            self.assertEqual(report.skipped, 1)
            self.assertEqual(report.removed, 0)

    def test_identical_content_under_two_roots_keeps_both_copies(self) -> None:
        (self.beta / "note.md").write_text(ALPHA_TEXT, encoding="utf-8")
        self.engine.index_path(self.alpha)
        self.engine.index_path(self.beta)
        stats = self.engine.stats()
        self.assertEqual(stats["documents"], 2)
        self.assertEqual(stats["chunks"], 2)

    def test_deleting_from_one_root_keeps_the_other(self) -> None:
        self.engine.index_path(self.alpha)
        self.engine.index_path(self.beta)
        (self.alpha / "note.md").unlink()
        report = self.engine.index_path(self.alpha)
        self.assertEqual(report.removed, 1)
        self.assertEqual(self.engine.stats()["documents"], 1)
        self.assertTrue(any("桥梁工程" in t for t in self.texts_for("桥梁工程风荷载")))
        self.assertFalse(any("海洋潮汐" in t for t in self.texts_for("海洋潮汐月球引力")))

    def test_clearing_one_root_file_keeps_the_other(self) -> None:
        self.engine.index_path(self.alpha)
        self.engine.index_path(self.beta)
        (self.alpha / "note.md").write_text("", encoding="utf-8")
        self.engine.index_path(self.alpha)
        self.assertTrue(any("桥梁工程" in t for t in self.texts_for("桥梁工程风荷载")))
        self.assertFalse(any("海洋潮汐" in t for t in self.texts_for("海洋潮汐月球引力")))


class LegacyMigrationTests(unittest.TestCase):
    def test_legacy_database_migrates_and_then_coexists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db = base / "old.db"
            conn = sqlite3.connect(db)
            conn.executescript(
                """
                CREATE TABLE documents (source TEXT PRIMARY KEY, root TEXT NOT NULL,
                    title TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
                    indexed_at REAL NOT NULL);
                CREATE TABLE chunks (id TEXT PRIMARY KEY, source TEXT NOT NULL,
                    title TEXT NOT NULL, heading TEXT NOT NULL, text TEXT NOT NULL,
                    start_line INTEGER NOT NULL, end_line INTEGER NOT NULL,
                    ordinal INTEGER NOT NULL, page INTEGER NOT NULL DEFAULT 0);
                INSERT INTO documents VALUES ('note.md', '/old/root', '甲', 'x', 1, 0);
                INSERT INTO chunks VALUES ('c1', 'note.md', '甲', '',
                    '海洋潮汐与月球引力密切相关。', 1, 1, 0, 0);
                """
            )
            conn.commit()
            conn.close()

            store = KnowledgeStore(db)
            self.assertEqual(len(store.chunks()), 1)
            self.assertEqual(store.stats()["documents"], 1)

            beta = base / "beta"
            beta.mkdir()
            (beta / "note.md").write_text(BETA_TEXT, encoding="utf-8")
            store.index_path(beta)
            self.assertEqual(store.stats()["documents"], 2)
            texts = [c.text for c in store.chunks()]
            self.assertTrue(any("海洋潮汐" in t for t in texts))
            self.assertTrue(any("桥梁工程" in t for t in texts))
            store.close()

            # Reopening the migrated database is a no-op, not a re-migration.
            store = KnowledgeStore(db)
            self.assertEqual(store.stats()["documents"], 2)
            self.assertEqual(len(store.chunks()), 2)
            store.close()


if __name__ == "__main__":
    unittest.main()
