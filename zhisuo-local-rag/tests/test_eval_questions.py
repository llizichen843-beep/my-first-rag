"""eval 问题集校验器与本地运行脚本的测试（只用合成数据）。"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"


def _load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, EVAL_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


validate = _load_module("validate_questions")
run_local = _load_module("run_local_eval")

VALID = {
    "id": "syn-001",
    "question": "合成问题一？",
    "expected_sources": ["a.md"],
    "expected_keywords": ["关键词"],
    "category": "合成",
    "difficulty": "easy",
}


def write_jsonl(directory: str, rows) -> Path:
    path = Path(directory) / "questions.jsonl"
    lines = [row if isinstance(row, str) else json.dumps(row, ensure_ascii=False) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


class ValidateCaseTests(unittest.TestCase):
    def test_valid_case_passes(self):
        self.assertEqual(validate.validate_case(VALID), [])

    def test_missing_required_fields(self):
        errors = validate.validate_case({"question": "只有问题？"})
        self.assertTrue(any("'id'" in e for e in errors))
        self.assertTrue(any("expected_sources" in e for e in errors))

    def test_unknown_field_rejected(self):
        errors = validate.validate_case({**VALID, "expected_source": ["a.md"]})
        self.assertTrue(any("未知字段" in e for e in errors))

    def test_bad_id_and_difficulty(self):
        errors = validate.validate_case({**VALID, "id": "有 空格", "difficulty": "impossible"})
        self.assertTrue(any("id" in e for e in errors))
        self.assertTrue(any("difficulty" in e for e in errors))

    def test_absolute_source_rejected(self):
        errors = validate.validate_case({**VALID, "expected_sources": ["/home/user/secret.md"]})
        self.assertTrue(any("绝对路径" in e for e in errors))

    def test_empty_lists_rejected(self):
        errors = validate.validate_case({**VALID, "expected_sources": [], "expected_keywords": []})
        self.assertEqual(len(errors), 2)

    def test_non_object_rejected(self):
        self.assertTrue(validate.validate_case(["not", "a", "dict"]))


class ValidateFileTests(unittest.TestCase):
    def test_synthetic_example_and_template_pass(self):
        self.assertEqual(
            validate.validate_file(EVAL_DIR / "examples" / "synthetic-questions.jsonl"), []
        )
        self.assertEqual(validate.validate_file(EVAL_DIR / "questions.template.jsonl"), [])

    def test_comments_and_blank_lines_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_jsonl(tmp, ["# 注释", "", VALID])
            self.assertEqual(validate.validate_file(path), [])

    def test_invalid_json_reports_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_jsonl(tmp, [VALID, "{不是 JSON"])
            errors = validate.validate_file(path)
            self.assertTrue(any(":2:" in e and "JSON" in e for e in errors))

    def test_duplicate_id_and_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_jsonl(tmp, [VALID, dict(VALID)])
            errors = validate.validate_file(path)
            self.assertTrue(any("id" in e and "重复" in e for e in errors))
            self.assertTrue(any("question" in e and "重复" in e for e in errors))

    def test_min_cases_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_jsonl(tmp, [VALID])
            self.assertTrue(validate.validate_file(path, min_cases=20))

    def test_missing_file(self):
        self.assertTrue(validate.validate_file(EVAL_DIR / "不存在.jsonl"))

    def test_legacy_missing_id(self):
        legacy = {"question": "旧格式问题？", "expected_sources": ["a.md"]}
        with tempfile.TemporaryDirectory() as tmp:
            path = write_jsonl(tmp, [legacy])
            self.assertTrue(validate.validate_file(path))
            self.assertEqual(validate.validate_file(path, allow_missing_id=True), [])

    def test_suspected_personal_data_blocked(self):
        # 合成假数据，仅验证拦截逻辑。
        case = {**VALID, "question": "联系 fake.user@example.com 或 13800000000？"}
        with tempfile.TemporaryDirectory() as tmp:
            path = write_jsonl(tmp, [case])
            errors = validate.validate_file(path)
            self.assertTrue(any("邮箱" in e for e in errors))
            self.assertTrue(any("手机号" in e for e in errors))
            self.assertEqual(
                validate.validate_file(path, allow_suspected_personal_data=True), []
            )


class RunLocalEvalTests(unittest.TestCase):
    def test_private_path_detection(self):
        self.assertTrue(run_local.is_private_path(EVAL_DIR / "local" / "questions.jsonl"))
        self.assertTrue(run_local.is_private_path(Path(tempfile.gettempdir()) / "q.jsonl"))
        self.assertFalse(run_local.is_private_path(EVAL_DIR / "questions.jsonl"))


if __name__ == "__main__":
    unittest.main()


class RuntimeValidationTests(unittest.TestCase):
    def test_unhashable_difficulty_rejected_not_crash(self):
        errors = validate.validate_case({**VALID, "difficulty": ["easy"]})
        self.assertTrue(any("difficulty" in e for e in errors))

    def test_string_expected_sources_not_iterated_per_char(self):
        errors = validate.validate_case({**VALID, "expected_sources": "a.md"})
        self.assertEqual(len(errors), 1)
        self.assertIn("expected_sources", errors[0])

    def test_non_utf8_file_reported_not_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "q.jsonl"
            path.write_bytes(b"\xff\xfe\x00bad")
            errors = validate.validate_file(path)
            self.assertTrue(any("UTF-8" in e for e in errors))

    def test_bom_file_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "q.jsonl"
            path.write_text(json.dumps(VALID, ensure_ascii=False) + "\n", encoding="utf-8-sig")
            self.assertEqual(validate.validate_file(path), [])

    def test_min_cases_must_be_positive(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_jsonl(tmp, [VALID])
            self.assertTrue(validate.validate_file(path, min_cases=0))
            self.assertTrue(validate.validate_file(path, min_cases=-3))

    def test_run_local_rejects_nonpositive_args(self):
        for argv in (
            ["--corpus", "x", "--questions", "y", "--top-k", "0"],
            ["--corpus", "x", "--questions", "y", "--min-cases", "0"],
            ["--corpus", "x", "--questions", "y", "--db", "same", "--report", "same"],
        ):
            with self.assertRaises(SystemExit):
                run_local.main(argv)
