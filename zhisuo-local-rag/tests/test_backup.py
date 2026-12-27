import json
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
