#!/usr/bin/env python3
"""在本地真实语料上跑知索检索验证（语料与问题集都不进仓库）。

流程：先校验问题集 -> 索引本地语料目录到本地数据库 -> 跑 eval ->
把 JSON 报告写到本地路径。真实语料、真实问题、数据库与报告默认都应
放在 ``eval/local/``（已被 .gitignore 忽略）或仓库外目录。

用法（在 zhisuo-local-rag/ 目录下）：
    python eval/run_local_eval.py \
        --corpus eval/local/corpus \
        --questions eval/local/questions.jsonl \
        --db eval/local/zhisuo.db \
        --report eval/local/report.json

合成示例冒烟（仓库自带示例知识库）：
    python eval/run_local_eval.py \
        --corpus examples/knowledge \
        --questions eval/examples/synthetic-questions.jsonl \
        --db /tmp/zhisuo-smoke.db --report /tmp/zhisuo-smoke-report.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_questions import validate_file  # noqa: E402

ZHISUO_ROOT = Path(__file__).resolve().parent.parent


def is_private_path(path: Path) -> bool:
    """路径是否位于 eval/local/ 之下或仓库之外（即不会被误提交）。"""
    resolved = path.resolve()
    local_dir = (ZHISUO_ROOT / "eval" / "local").resolve()
    if resolved == local_dir or local_dir in resolved.parents:
        return True
    return ZHISUO_ROOT.resolve() not in resolved.parents and resolved != ZHISUO_ROOT.resolve()


def warn_if_committable(label: str, path: Path) -> None:
    if not is_private_path(path):
        print(
            f"警告：{label} 位于仓库内且不在 eval/local/ 下（{path}），"
            "有被误提交的风险；真实语料/问题/报告请移到 eval/local/ 或仓库外。",
            file=sys.stderr,
        )


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    print(f"$ {' '.join(cmd)}")
    return subprocess.run(cmd, cwd=ZHISUO_ROOT, capture_output=True, text=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="本地真实语料检索验证（不上传任何数据）")
    parser.add_argument("--corpus", required=True, help="本地语料目录（真实资料放 eval/local/ 或仓库外）")
    parser.add_argument("--questions", required=True, help="JSONL 问题集（格式见 eval/README.md）")
    parser.add_argument("--db", default="eval/local/zhisuo.db", help="本地数据库路径")
    parser.add_argument("--report", default="eval/local/report.json", help="JSON 报告输出路径")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--min-cases", type=int, default=1, help="问题集最少题数")
    parser.add_argument(
        "--allow-suspected-personal-data",
        action="store_true",
        help="问题集含疑似个人敏感信息时仍继续（仅本地自用）",
    )
    args = parser.parse_args(argv)
    if args.top_k < 1:
        parser.error("--top-k 必须是正整数")
    if args.min_cases < 1:
        parser.error("--min-cases 必须是正整数")
    if Path(args.db).resolve() == Path(args.report).resolve():
        parser.error("--db 与 --report 不能指向同一文件")

    corpus = Path(args.corpus)
    questions = Path(args.questions)
    if not corpus.is_dir():
        print(f"语料目录不存在: {corpus}", file=sys.stderr)
        return 1
    for label, path in [("语料", corpus), ("问题集", questions),
                        ("数据库", Path(args.db)), ("报告", Path(args.report))]:
        # 仓库自带的合成示例语料/问题集是公开的，不必警告。
        if "examples" not in path.parts:
            warn_if_committable(label, path)

    errors = validate_file(
        questions,
        min_cases=args.min_cases,
        allow_suspected_personal_data=args.allow_suspected_personal_data,
    )
    if errors:
        for error in errors:
            print(f"  FAIL  {error}", file=sys.stderr)
        print("问题集校验未通过，已中止（未索引、未评估）。", file=sys.stderr)
        return 1
    print(f"  OK  问题集校验通过: {questions}")

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = ZHISUO_ROOT / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)

    index = run([sys.executable, "-m", "zhisuo", "index", str(corpus.resolve()),
                 "--db", str(db_path)])
    print(index.stdout, end="")
    if index.returncode != 0:
        print(index.stderr, file=sys.stderr)
        return index.returncode

    questions_arg = str(questions.resolve())
    evaluation = run([sys.executable, "-m", "zhisuo", "eval", questions_arg,
                      "--db", str(db_path), "--top-k", str(args.top_k), "--json"])
    if evaluation.returncode != 0:
        print(evaluation.stdout)
        print(evaluation.stderr, file=sys.stderr)
        return evaluation.returncode

    try:
        report = json.loads(evaluation.stdout)
    except json.JSONDecodeError as exc:
        print(f"评估输出不是有效 JSON: {exc}", file=sys.stderr)
        print(evaluation.stdout, file=sys.stderr)
        return 1
    required = {"cases", "recall_at_k", "mrr"}
    if not isinstance(report, dict) or not required.issubset(report):
        print(f"评估报告缺少必要字段 {sorted(required)}: {report!r}", file=sys.stderr)
        return 1
    report_path = Path(args.report)
    if not report_path.is_absolute():
        report_path = ZHISUO_ROOT / report_path
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    keyword = report.get("keyword_hit_rate")
    keyword_text = f"{keyword:.3f}" if isinstance(keyword, (int, float)) else "n/a"
    print(
        f"问题数 {report['cases']}  Recall@{args.top_k} {report['recall_at_k']:.3f}  "
        f"MRR {report['mrr']:.3f}  关键词命中 {keyword_text}"
    )
    missed = [d for d in report.get("details", []) if not d.get("rank")]
    for detail in missed:
        print(f"  未命中  {detail['question']}  期望 {detail['expected_sources']}"
              f"  实际 {detail['retrieved_sources']}")
    print(f"报告已写入 {report_path}（本地文件，不要提交真实语料的报告）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
