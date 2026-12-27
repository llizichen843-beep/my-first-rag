import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from zhisuo.backup import create_backup, restore_backup, verify_backup
from zhisuo.cli import main
from zhisuo.engine import ZhisuoEngine


class BackupRestoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = self.root / "kb.db"
        engine = ZhisuoEngine(self.db)
        engine.add_note("光合作用", "光合作用是植物利用光能合成有机物的过程。")
        engine.add_note("长江", "长江是中国最长的河流。")
        engine.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_trip_restores_searchable_kb(self):
        out = self.root / "backup1"
        manifest = create_backup(self.db, out)
        self.assertEqual(manifest["documents"], 2)
        self.assertGreater(manifest["chunks"], 0)
        restored = self.root / "restored.db"
        restore_backup(out, restored)
        engine = ZhisuoEngine(restored)
        try:
            results = engine.search("光合作用", top_k=3)
            self.assertTrue(results)
            self.assertIn("光合作用", results[0].chunk.text)
        finally:
            engine.close()

    def test_backup_refuses_overwrite_existing_manifest(self):
        out = self.root / "backup1"
        create_backup(self.db, out)
        with self.assertRaises(ValueError):
            create_backup(self.db, out)

    def test_restore_refuses_overwrite_without_force(self):
        out = self.root / "backup1"
        create_backup(self.db, out)
        with self.assertRaises(ValueError):
            restore_backup(out, self.db)
        manifest = restore_backup(out, self.db, force=True)
        self.assertEqual(manifest["documents"], 2)

    def test_tampered_backup_fails_verification(self):
        out = self.root / "backup1"
        create_backup(self.db, out)
        db_file = out / "zhisuo.db"
        data = bytearray(db_file.read_bytes())
        data[-1] ^= 0xFF
        db_file.write_bytes(bytes(data))
        with self.assertRaises(ValueError):
            verify_backup(out)
        with self.assertRaises(ValueError):
            restore_backup(out, self.root / "x.db")

    def test_missing_db_and_manifest_errors(self):
        with self.assertRaises(FileNotFoundError):
            create_backup(self.root / "nope.db", self.root / "b")
        with self.assertRaises(FileNotFoundError):
            verify_backup(self.root / "nothing")

    def test_backup_refuses_existing_db_without_manifest(self):
        # A directory holding a zhisuo.db but no manifest may contain
        # the only copy of a knowledge base; backing up into it used
        # to silently overwrite that database.
        out = self.root / "occupied"
        out.mkdir()
        engine = ZhisuoEngine(out / "zhisuo.db")
        engine.add_note("珍贵", "这是唯一一份知识库。")
        engine.close()
        before = (out / "zhisuo.db").read_bytes()
        with self.assertRaises(ValueError):
            create_backup(self.db, out)
        self.assertEqual((out / "zhisuo.db").read_bytes(), before)
        self.assertFalse((out / "manifest.json").exists())

    def test_backup_onto_itself_refused(self):
        # SQLite's online backup deadlocks copying a file onto itself.
        out = self.root / "self"
        out.mkdir()
        engine = ZhisuoEngine(out / "zhisuo.db")
        engine.add_note("自备份", "不能备份到自身。")
        engine.close()
        with self.assertRaises(ValueError):
            create_backup(out / "zhisuo.db", out)

    def test_restore_onto_backup_itself_refused_even_with_force(self):
        out = self.root / "backup1"
        create_backup(self.db, out)
        before = (out / "zhisuo.db").read_bytes()
        with self.assertRaises(ValueError):
            restore_backup(out, out / "zhisuo.db", force=True)
        with self.assertRaises(ValueError):
            restore_backup(out, out / "manifest.json", force=True)
        self.assertEqual((out / "zhisuo.db").read_bytes(), before)
        verify_backup(out)  # backup still intact

    def test_manifest_db_file_cannot_escape_backup_dir(self):
        out = self.root / "backup1"
        create_backup(self.db, out)
        outside = self.root / "outside.db"
        engine = ZhisuoEngine(outside)
        engine.add_note("外部", "备份目录之外的数据库。")
        engine.close()
        manifest = json.loads((out / "manifest.json").read_text("utf-8"))
        digest = hashlib.sha256(outside.read_bytes()).hexdigest()
        for db_file in ("../outside.db", str(outside)):
            manifest["db_file"] = db_file
            manifest["sha256"] = digest
            (out / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            with self.assertRaises(ValueError, msg=db_file):
                verify_backup(out)
            with self.assertRaises(ValueError, msg=db_file):
                restore_backup(out, self.root / "x.db")

    def test_manifest_must_be_object_with_typed_counts(self):
        out = self.root / "backup1"
        create_backup(self.db, out)
        (out / "manifest.json").write_text("[]", encoding="utf-8")
        with self.assertRaises(ValueError):
            verify_backup(out)
        create_backup(self.db, self.root / "backup2")
        manifest_path = self.root / "backup2" / "manifest.json"
        manifest = json.loads(manifest_path.read_text("utf-8"))
        manifest["documents"] = True  # bool == 1 must not pass as a count
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaises(ValueError):
            verify_backup(self.root / "backup2")

    @unittest.skipUnless(hasattr(os, "symlink"), "needs symlinks")
    def test_restore_through_symlink_to_backup_refused(self):
        out = self.root / "backup1"
        create_backup(self.db, out)
        link = self.root / "link.db"
        os.symlink(out / "zhisuo.db", link)
        with self.assertRaises(ValueError):
            restore_backup(out, link, force=True)

    def test_backup_path_with_uri_metacharacters(self):
        weird = self.root / "a?b#c"
        weird.mkdir()
        engine = ZhisuoEngine(weird / "kb.db")
        engine.add_note("路径", "含问号和井号的目录。")
        engine.close()
        out = weird / "backup"
        manifest = create_backup(weird / "kb.db", out)
        self.assertEqual(manifest["documents"], 1)
        restored = weird / "restored.db"
        restore_backup(out, restored)
        self.assertTrue(restored.is_file())

    def test_cli_backup_restore(self):
        out = self.root / "cli-backup"
        self.assertEqual(
            main(["backup", str(out), "--db", str(self.db)]), 0
        )
        manifest = json.loads((out / "manifest.json").read_text("utf-8"))
        self.assertEqual(manifest["format"], "zhisuo-backup/1")
        restored = self.root / "cli-restored.db"
        self.assertEqual(
            main(["restore", str(out), "--db", str(restored)]), 0
        )
        # second restore without --force fails cleanly with exit 2
        self.assertEqual(
            main(["restore", str(out), "--db", str(restored)]), 2
        )


if __name__ == "__main__":
    unittest.main()
