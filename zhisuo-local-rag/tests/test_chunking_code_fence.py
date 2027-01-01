"""Fenced code blocks must not leak headings into chunk provenance.

``_units`` treated every line starting with ``#`` as a Markdown heading,
including ``# comment`` lines inside ``` / ~~~ fences.  That split the
code block, replaced the chunk heading (which retrieval weights heavily)
with a code comment, and could even promote a comment to document title.
"""

import unittest

from zhisuo.chunking import chunk_document


class CodeFenceChunkingTests(unittest.TestCase):
    def test_hash_comment_inside_backtick_fence_is_not_a_heading(self):
        title, chunks = chunk_document(
            "guide.md",
            "# Guide\n\nIntro text.\n\n```python\n"
            "# configure the retriever\nprint('hello')\n```\n\nClosing text.",
        )
        self.assertEqual(title, "Guide")
        self.assertTrue(chunks)
        for chunk in chunks:
            self.assertEqual(chunk.heading, "Guide")
        joined = "\n".join(chunk.text for chunk in chunks)
        self.assertIn("# configure the retriever", joined)
        self.assertIn("Closing text.", joined)

    def test_fence_comment_does_not_become_title(self):
        title, chunks = chunk_document(
            "snippet.md",
            "```python\n# just a comment\nx = 1\n```\n",
            fallback_title="snippet",
        )
        self.assertEqual(title, "snippet")
        self.assertEqual(chunks[0].heading, "")

    def test_tilde_fence_and_heading_after_close(self):
        _, chunks = chunk_document(
            "guide.md",
            "# Guide\n\n~~~sh\n# shell comment\necho hi\n~~~\n\n"
            "## Next Section\n\nBody text here.",
        )
        headings = [chunk.heading for chunk in chunks]
        self.assertNotIn("shell comment", " ".join(headings))
        self.assertIn("Guide / Next Section", headings)

    def test_shorter_fence_does_not_close_longer_fence(self):
        _, chunks = chunk_document(
            "guide.md",
            "# Guide\n\n````markdown\n```\n# still code\n````\n\n"
            "## Real Heading\n\nBody text here.",
        )
        headings = [chunk.heading for chunk in chunks]
        self.assertNotIn("still code", " ".join(headings))
        self.assertIn("Guide / Real Heading", headings)

    def test_unclosed_fence_keeps_rest_as_code(self):
        _, chunks = chunk_document(
            "guide.md",
            "# Guide\n\n```python\n# trailing comment\nprint(1)\n",
        )
        self.assertTrue(chunks)
        for chunk in chunks:
            self.assertEqual(chunk.heading, "Guide")

    def test_blank_line_inside_fence_stays_in_one_unit(self):
        _, chunks = chunk_document(
            "guide.md",
            "# Guide\n\n```python\nfirst = 1\n\nsecond = 2\n```\n",
        )
        self.assertEqual(len(chunks), 1)
        self.assertIn("first = 1\n\nsecond = 2", chunks[0].text)


if __name__ == "__main__":
    unittest.main()
