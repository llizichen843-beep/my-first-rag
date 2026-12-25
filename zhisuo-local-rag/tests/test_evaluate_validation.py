"""zhisuo.evaluate 运行时校验测试（只用合成数据）。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from zhisuo.evaluate import evaluate, load_cases


def write(directory: str, lines) -> Path:
    path = Path(directory) / "cases.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class LoadCasesValidationTests(unittest.TestCase):
    def test_non_object_line_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                load_cases(write(tmp, ['["not", "a", "dict"]']))

    def test_non_string_question_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                load_cases(write(tmp, [json.dumps({"question": 123})]))

    def test_string_expected_sources_rejected(self):
        # 字符串会被逐字符迭代，必须显式拒绝而不是静默误判。
        with tempfile.TemporaryDirectory() as tmp:
            row = {"question": "问题？", "expected_sources": "a.md"}
            with self.assertRaises(ValueError):
                load_cases(write(tmp, [json.dumps(row, ensure_ascii=False)]))

    def test_non_utf8_rejected_as_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cases.jsonl"
            path.write_bytes(b"\xff\xfe\x00bad")
            with self.assertRaises(ValueError):
                load_cases(path)

    def test_valid_case_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            row = {"question": "问题？", "expected_sources": ["a.md"]}
            cases = load_cases(write(tmp, [json.dumps(row, ensure_ascii=False)]))
            self.assertEqual(len(cases), 1)


class EvaluateValidationTests(unittest.TestCase):
    def test_top_k_must_be_positive(self):
        for bad in (0, -1, True, 2.5):
            with self.assertRaises(ValueError):
                evaluate(None, [], top_k=bad)


if __name__ == "__main__":
    unittest.main()
