"""Malformed POST requests must get JSON errors, not a dropped connection.

Regression tests for: non-numeric / negative Content-Length (handler crash
or a blocking read(-1)), non-object JSON bodies (AttributeError), and
non-string title/content being silently coerced via str().
"""

import json
import socket
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from zhisuo.engine import ZhisuoEngine
from zhisuo.web import make_handler


class WebValidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = ZhisuoEngine(Path(self.tmp.name) / "kb.db")
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler(self.engine)
        )
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.engine.close()
        self.tmp.cleanup()

    def raw_post(self, body: bytes, content_length: str | None = None) -> tuple[int, dict]:
        length = str(len(body)) if content_length is None else content_length
        request = (
            b"POST /api/notes HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Content-Type: application/json\r\n"
            + f"Content-Length: {length}\r\n".encode()
            + b"Connection: close\r\n\r\n"
            + body
        )
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(request)
            chunks = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
        response = b"".join(chunks).decode("utf-8")
        self.assertTrue(response, "server closed the connection without replying")
        status = int(response.split(" ", 2)[1])
        payload = json.loads(response.split("\r\n\r\n", 1)[1])
        return status, payload

    def test_non_numeric_content_length(self):
        status, payload = self.raw_post(b"{}", content_length="abc")
        self.assertEqual(status, 400)
        self.assertIn("Content-Length", payload["error"])

    def test_negative_content_length(self):
        status, payload = self.raw_post(b"", content_length="-1")
        self.assertEqual(status, 400)
        self.assertIn("Content-Length", payload["error"])

    def test_non_object_json_body(self):
        for body in (b"[1,2,3]", b'"hello"', b"42"):
            status, payload = self.raw_post(body)
            self.assertEqual(status, 400, body)
            self.assertIn("JSON object", payload["error"])

    def test_non_string_title_or_content(self):
        for body in (
            b'{"title": 123, "content": "hello"}',
            b'{"title": "t", "content": ["a"]}',
            b'{"title": null, "content": "hello"}',
        ):
            status, payload = self.raw_post(body)
            self.assertEqual(status, 400, body)
            self.assertIn("must be strings", payload["error"])

    def test_valid_note_still_accepted(self):
        body = json.dumps(
            {"title": "校验笔记", "content": "合法请求照常入库。"}
        ).encode("utf-8")
        status, payload = self.raw_post(body)
        self.assertEqual(status, 201)
        self.assertIn("source", payload)
        self.assertTrue(self.engine.search("合法请求照常入库"))


if __name__ == "__main__":
    unittest.main()
