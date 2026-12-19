#!/usr/bin/env python3
"""仓库本地检查：一条命令跑完所有不需要 Ollama / 网络的验证。

1. 教程代码语法检查（workflow.py / rag_tfidf.py / run_rag.py 只编译不运行，
   因为它们依赖本地 Ollama 与 LlamaIndex 环境）。
2. 知索单元测试（zhisuo-local-rag/tests，零第三方依赖）。
3. 知索示例评估（Recall@k / MRR / 关键词命中率）。
4. eval 问题集脚手架校验（合成示例 + 模板 + 旧格式示例）。

用法：python scripts/check.py
全部通过退出码 0，任一失败退出码 1。
"""
import json
import py_compile
import subprocess
import tempfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZHISUO = ROOT / "zhisuo-local-rag"
TUTORIAL_FILES = ["workflow.py", "rag_tfidf.py", "run_rag.py"]


def check_tutorial_syntax() -> bool:
    print("== 教程代码语法检查 ==")
    ok = True
    for name in TUTORIAL_FILES:
        path = ROOT / name
        try:
            py_compile.compile(str(path), doraise=True)
            print(f"  OK  {name}")
        except py_compile.PyCompileError as exc:
            ok = False
            print(f"  FAIL  {name}: {exc.msg}")
    return ok


def run(cmd, cwd) -> bool:
    print(f"$ {' '.join(cmd)}  (cwd={cwd.name})")
    result = subprocess.run(cmd, cwd=cwd)
    return result.returncode == 0


def check_zhisuo_eval() -> bool:
    """先把示例知识库索引到临时数据库，再评估并校验指标下限。

    示例集是内置基线（8 题），指标应保持满分；任何检索回归都会让
    Recall@5 / MRR / 关键词命中率跌破下限，从而使检查失败。
    """
    print("== 知索示例评估 ==")
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "zhisuo-check.db")
        if not run([sys.executable, "-m", "zhisuo", "index",
                    "examples/knowledge", "--db", db], ZHISUO):
            return False
        result = subprocess.run(
            [sys.executable, "-m", "zhisuo", "eval", "examples/eval.jsonl",
             "--db", db, "--json"],
            cwd=ZHISUO, capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(result.stdout)
            print(result.stderr, file=sys.stderr)
            return False
        report = json.loads(result.stdout)
    print(f"  问题数 {report['cases']}  Recall@5 {report['recall_at_k']:.3f}  "
          f"MRR {report['mrr']:.3f}  关键词命中 {report['keyword_hit_rate']:.3f}")
    return (report["recall_at_k"] >= 0.99 and report["mrr"] >= 0.99
            and report["keyword_hit_rate"] >= 0.99)


def check_eval_questions() -> bool:
    """校验 eval 脚手架的合成示例、模板与旧格式示例问题集。

    真实语料的问题集在 eval/local/（不进仓库），不在此校验范围内。
    """
    print("== eval 问题集校验 ==")
    validator = ZHISUO / "eval" / "validate_questions.py"
    ok = run([sys.executable, str(validator),
              "eval/examples/synthetic-questions.jsonl",
              "eval/questions.template.jsonl"], ZHISUO)
    ok = run([sys.executable, str(validator), "--allow-missing-id",
              "examples/eval.jsonl"], ZHISUO) and ok
    return ok


def main() -> int:
    results = {
        "教程语法": check_tutorial_syntax(),
        "知索测试": run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
            ZHISUO,
        ),
        "知索评估": check_zhisuo_eval(),
        "eval问题集": check_eval_questions(),
    }
    print("\n== 检查汇总 ==")
    for name, ok in results.items():
        print(f"  {'通过' if ok else '失败'}  {name}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
