#!/usr/bin/env python3
"""校验知索 eval 问题集（JSONL），零第三方依赖。

格式规范见同目录 README.md。要点：
- 每行一个 JSON 对象；空行与以 ``#`` 开头的注释行跳过（与
  ``zhisuo.evaluate.load_cases`` 的行为一致）。
- 必填：``id``（唯一）、``question``、``expected_sources``（非空列表）。
- 可选：``expected_keywords``、``category``、``difficulty``、``tags``、``notes``。
- 未知字段报错，避免拼写错误被静默忽略。
- 默认拦截疑似个人敏感信息（邮箱、手机号、身份证号、API 密钥样式），
  防止真实个人资料被误提交进仓库；本地自用确需保留时加
  ``--allow-suspected-personal-data``。

用法：
    python eval/validate_questions.py eval/examples/synthetic-questions.jsonl
    python eval/validate_questions.py <file> --min-cases 20
    python eval/validate_questions.py examples/eval.jsonl --allow-missing-id

全部通过退出码 0；任一问题退出码 1 并逐行报告。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ALLOWED_FIELDS = {
    "id",
    "question",
    "expected_sources",
    "expected_keywords",
    "category",
    "difficulty",
    "tags",
    "notes",
}
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DIFFICULTIES = {"easy", "medium", "hard"}

# 疑似个人敏感信息：只做误提交拦截，不做身份判定。
SUSPECT_PATTERNS = [
    ("邮箱地址", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("手机号样式", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    ("身份证号样式", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    ("API 密钥样式", re.compile(r"\b(?:sk|ghp|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{10,}\b")),
    ("长数字串(疑似账号)", re.compile(r"(?<!\d)\d{16,}(?!\d)")),
]


def _is_nonempty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_str_list(case: dict, field: str, *, required: bool) -> list[str]:
    errors: list[str] = []
    if field not in case:
        if required:
            errors.append(f"缺少必填字段 {field!r}")
        return errors
    value = case[field]
    if not isinstance(value, list) or not value:
        errors.append(f"{field} 必须是非空字符串列表")
        return errors
    for item in value:
        if not _is_nonempty_str(item):
            errors.append(f"{field} 含空值或非字符串项: {item!r}")
    if len(set(map(str, value))) != len(value):
        errors.append(f"{field} 含重复项")
    return errors


def validate_case(case, *, allow_missing_id: bool = False) -> list[str]:
    """校验单条问题，返回错误信息列表（空列表表示通过）。"""
    if not isinstance(case, dict):
        return ["每行必须是 JSON 对象"]
    errors: list[str] = []

    unknown = sorted(set(case) - ALLOWED_FIELDS)
    if unknown:
        errors.append(f"未知字段 {unknown}（允许: {sorted(ALLOWED_FIELDS)}）")

    if "id" not in case:
        if not allow_missing_id:
            errors.append("缺少必填字段 'id'（旧格式可用 --allow-missing-id）")
    elif not _is_nonempty_str(case["id"]) or not ID_PATTERN.match(case["id"].strip()):
        errors.append(f"id 须匹配 {ID_PATTERN.pattern}: {case['id']!r}")

    if not _is_nonempty_str(case.get("question")):
        errors.append("question 必须是非空字符串")

    errors += _check_str_list(case, "expected_sources", required=True)
    sources = case.get("expected_sources")
    for source in sources if isinstance(sources, list) else []:
        if isinstance(source, str):
            path = Path(source)
            if path.is_absolute() or ".." in path.parts:
                errors.append(
                    f"expected_sources 应为相对文件名/相对路径，不得含绝对路径或 '..': {source!r}"
                )
    errors += _check_str_list(case, "expected_keywords", required=False)
    errors += _check_str_list(case, "tags", required=False)

    if "category" in case and not _is_nonempty_str(case["category"]):
        errors.append("category 必须是非空字符串")
    if "notes" in case and not isinstance(case["notes"], str):
        errors.append("notes 必须是字符串")
    if "difficulty" in case and (
        not isinstance(case["difficulty"], str) or case["difficulty"] not in DIFFICULTIES
    ):
        errors.append(f"difficulty 须为 {sorted(DIFFICULTIES)} 之一: {case['difficulty']!r}")
    return errors


def find_suspected_personal_data(case: dict) -> list[str]:
    """扫描整条记录文本，返回命中的疑似个人敏感信息类别。"""
    text = json.dumps(case, ensure_ascii=False)
    return [name for name, pattern in SUSPECT_PATTERNS if pattern.search(text)]


def validate_file(
    path: str | Path,
    *,
    min_cases: int = 1,
    allow_missing_id: bool = False,
    allow_suspected_personal_data: bool = False,
) -> list[str]:
    """校验整个 JSONL 文件，返回带行号的错误列表（空列表表示通过）。"""
    path = Path(path)
    if not isinstance(min_cases, int) or isinstance(min_cases, bool) or min_cases < 1:
        return [f"min_cases 必须是正整数: {min_cases!r}"]
    if not path.is_file():
        return [f"{path}: 文件不存在"]
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{path}: 无法以 UTF-8 读取: {exc}"]
    errors: list[str] = []
    seen_ids: dict[str, int] = {}
    seen_questions: dict[str, int] = {}
    cases = 0
    for line_number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        cases += 1
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"{path}:{line_number}: JSON 解析失败: {exc}")
            continue
        for message in validate_case(case, allow_missing_id=allow_missing_id):
            errors.append(f"{path}:{line_number}: {message}")
        if not isinstance(case, dict):
            continue
        case_id = case.get("id")
        if _is_nonempty_str(case_id):
            if case_id in seen_ids:
                errors.append(
                    f"{path}:{line_number}: id {case_id!r} 与第 {seen_ids[case_id]} 行重复"
                )
            seen_ids.setdefault(case_id, line_number)
        question = case.get("question")
        if _is_nonempty_str(question):
            key = question.strip()
            if key in seen_questions:
                errors.append(
                    f"{path}:{line_number}: question 与第 {seen_questions[key]} 行重复"
                )
            seen_questions.setdefault(key, line_number)
        if not allow_suspected_personal_data:
            for name in find_suspected_personal_data(case):
                errors.append(
                    f"{path}:{line_number}: 疑似{name}，拒绝通过"
                    "（真实个人资料不要进仓库；本地自用加 --allow-suspected-personal-data）"
                )
    if cases < min_cases:
        errors.append(f"{path}: 问题数 {cases} 少于要求的最少 {min_cases} 题")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验知索 eval 问题集（JSONL）")
    parser.add_argument("files", nargs="+", help="待校验的 .jsonl 文件")
    parser.add_argument("--min-cases", type=int, default=1, help="每个文件最少题数（默认 1）")
    parser.add_argument(
        "--allow-missing-id", action="store_true", help="允许旧格式缺少 id（如 examples/eval.jsonl）"
    )
    parser.add_argument(
        "--allow-suspected-personal-data",
        action="store_true",
        help="本地自用时放行疑似个人敏感信息（不要用在将提交的文件上）",
    )
    args = parser.parse_args(argv)
    if args.min_cases < 1:
        parser.error("--min-cases 必须是正整数")

    all_errors: list[str] = []
    for file in args.files:
        errors = validate_file(
            file,
            min_cases=args.min_cases,
            allow_missing_id=args.allow_missing_id,
            allow_suspected_personal_data=args.allow_suspected_personal_data,
        )
        if errors:
            all_errors += errors
        else:
            print(f"  OK  {file}")
    for error in all_errors:
        print(f"  FAIL  {error}", file=sys.stderr)
    if all_errors:
        print(f"校验失败：{len(all_errors)} 个问题", file=sys.stderr)
        return 1
    print("问题集校验全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
