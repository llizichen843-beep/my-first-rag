"""HTML entity decoding must happen exactly once (synthetic data only)."""

from __future__ import annotations

import unittest
from pathlib import Path

from zhisuo.store import extract_text


class HtmlEntityDecodeTests(unittest.TestCase):
    def extract(self, markup: str) -> str:
        return extract_text(Path("page.html"), markup.encode("utf-8"))

    def test_entities_decoded_once(self):
        text = self.extract(
            "<p>fish &amp; chips &lt;tag&gt; &#x4e2d;&#25991; &quot;q&quot;</p>"
        )
        self.assertIn('fish & chips <tag> 中文 "q"', text)

    def test_escaped_entities_stay_literal(self):
        # A page *about* HTML writes &amp;lt; to show the literal text
        # "&lt;".  HTMLParser already decodes character references once;
        # decoding again would corrupt that into "<" / "&".
        text = self.extract(
            "<p>Use &amp;lt;tag&amp;gt; and &amp;amp; literally</p>"
        )
        self.assertIn("Use &lt;tag&gt; and &amp; literally", text)
        self.assertNotIn("<tag>", text)

    def test_script_and_style_still_ignored(self):
        text = self.extract(
            "<script>var x = '&amp;lt;';</script>"
            "<style>.a{content:'&amp;'}</style>"
            "<p>body &amp; soul</p>"
        )
        self.assertIn("body & soul", text)
        self.assertNotIn("var x", text)


if __name__ == "__main__":
    unittest.main()
