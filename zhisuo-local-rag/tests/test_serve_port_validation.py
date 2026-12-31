"""serve() must reject invalid ports with ValueError, not bind errors.

Regression tests for: out-of-range ports raising OverflowError from
bind(), non-integer ports raising TypeError, and bool ports being
silently treated as 0/1.  The CLI already turns ValueError into a
friendly error message with exit code 2.
"""

import tempfile
import unittest
from pathlib import Path

from zhisuo.cli import main
from zhisuo.engine import ZhisuoEngine
from zhisuo.web import serve


class ServePortValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = ZhisuoEngine(Path(self.tmp.name) / "kb.db")

    def tearDown(self):
        self.engine.close()
        self.tmp.cleanup()

    def test_invalid_ports_raise_value_error(self):
        for port in (70000, 65536, -1, "8765", 8765.5, None, True, False):
            with self.subTest(port=port):
                with self.assertRaisesRegex(ValueError, "port must be"):
                    serve(self.engine, port=port)

    def test_cli_out_of_range_port_returns_2(self):
        db = str(Path(self.tmp.name) / "cli.db")
        self.assertEqual(main(["serve", "--db", db, "--port", "70000"]), 2)


if __name__ == "__main__":
    unittest.main()
