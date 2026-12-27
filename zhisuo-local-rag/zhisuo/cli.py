"""Command-line interface: ``zhisuo index|ask|search|eval|serve|demo|backup|restore``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .backup import create_backup, restore_backup
from .embedding import HashingFeatureEmbedder
from .engine import ZhisuoEngine
from .evaluate import evaluate, load_cases
from .web import serve

DEFAULT_DB = ".zhisuo/zhisuo.db"


def _add_db(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--db", default=DEFAULT_DB, help=f"SQLite database path (default: {DEFAULT_DB})")


def _add_embedding(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--embedding",
        choices=["none", "hashing"],
        default="none",
        help="第三路检索信号（默认 none，行为与原版一致）；hashing 为离线字符 "
        "n-gram 哈希特征向量（词面重叠，非语义模型），与 BM25+TF-IDF 做 RRF 融合",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zhisuo",
        description="知索：本地优先、带引用的中文知识库问答引擎（零第三方依赖）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    index = sub.add_parser("index", help="索引一个文件或目录（增量更新）")
    index.add_argument("path")
    _add_db(index)

    ask = sub.add_parser("ask", help="向知识库提问，回答带引用")
    ask.add_argument("question")
    ask.add_argument("--top-k", type=int, default=5)
    ask.add_argument("--llm", action="store_true", help="用 ZHISUO_LLM_* 环境变量配置的模型改写证据")
    ask.add_argument("--json", action="store_true")
    _add_db(ask)
    _add_embedding(ask)

    search = sub.add_parser("search", help="只检索，不生成回答")
    search.add_argument("query")
    search.add_argument("--top-k", type=int, default=5)
    search.add_argument("--json", action="store_true")
    _add_db(search)
    _add_embedding(search)

    stats = sub.add_parser("stats", help="查看知识库统计")
    _add_db(stats)

    evaluation = sub.add_parser("eval", help="用 JSONL 问题集评估检索质量")
    evaluation.add_argument("file")
    evaluation.add_argument("--top-k", type=int, default=5)
    evaluation.add_argument("--json", action="store_true")
    _add_db(evaluation)
    _add_embedding(evaluation)

    web = sub.add_parser("serve", help="启动本地 Web 界面")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=8765)
    web.add_argument("--root", help="启动前先索引该目录，并允许在界面中重新索引")
    _add_db(web)
    _add_embedding(web)

    backup = sub.add_parser("backup", help="备份知识库（一致性副本 + 校验清单）")
    backup.add_argument("out_dir", help="备份目录（不存在则创建，已有清单则拒绝覆盖）")
    _add_db(backup)

    restore = sub.add_parser("restore", help="从备份恢复知识库（先校验清单与 sha256）")
    restore.add_argument("backup_dir", help="备份目录")
    restore.add_argument("--force", action="store_true", help="目标数据库已存在时仍覆盖")
    _add_db(restore)

    demo = sub.add_parser("demo", help="索引内置示例并回答一个问题")
    demo.add_argument("--question", default="什么是 RAG？它为什么能减少幻觉？")
    _add_db(demo)
    _add_embedding(demo)
    return parser


def _print_answer(answer) -> None:
    print(answer.text)
    if answer.citations:
        print("\n引用来源：")
        for citation in answer.citations:
            print(f"  [{citation['index']}] {citation['citation']}")
    print(f"\n置信度：{answer.confidence} · 模式：{answer.mode}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    provider = (
        HashingFeatureEmbedder()
        if getattr(args, "embedding", "none") == "hashing"
        else None
    )
    if args.command in ("backup", "restore"):
        try:
            if args.command == "backup":
                manifest = create_backup(args.db, args.out_dir)
                print(f"备份完成：{manifest['documents']} 个文档，{manifest['chunks']} 个片段，"
                      f"sha256={manifest['sha256'][:16]}… -> {args.out_dir}")
            else:
                manifest = restore_backup(args.backup_dir, args.db, force=args.force)
                print(f"恢复完成：{manifest['documents']} 个文档，{manifest['chunks']} 个片段 -> {args.db}")
            return 0
        except (FileNotFoundError, ValueError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2
    engine = ZhisuoEngine(args.db, embedding_provider=provider)
    try:
        if args.command == "index":
            report = engine.index_path(args.path)
            print(
                f"索引完成：新增/更新 {report.indexed} 个文件，跳过未变化 {report.skipped} 个，"
                f"移除 {report.removed} 个，本次生成 {report.chunks} 个知识片段。"
            )
            for error in report.errors:
                print(f"  警告：{error}", file=sys.stderr)
            stats = engine.stats()
            print(f"知识库现状：{stats['documents']} 个文档，{stats['chunks']} 个片段。")
        elif args.command == "ask":
            answer = engine.ask(args.question, top_k=args.top_k, use_llm=args.llm)
            print(json.dumps(answer.as_dict(), ensure_ascii=False, indent=2) if args.json else "", end="")
            if not args.json:
                _print_answer(answer)
            else:
                print()
        elif args.command == "search":
            results = engine.search(args.query, top_k=args.top_k)
            if args.json:
                print(json.dumps([r.as_dict() for r in results], ensure_ascii=False, indent=2))
            elif not results:
                print("没有找到相关内容。")
            else:
                for i, result in enumerate(results, 1):
                    emb = (
                        f", Emb={result.embedding:.3f}"
                        if result.embedding is not None
                        else ""
                    )
                    print(f"[{i}] {result.chunk.citation()}  (BM25={result.bm25:.2f}, TF-IDF={result.tfidf:.3f}{emb})")
                    print("    " + result.chunk.text.replace("\n", "\n    ")[:500])
        elif args.command == "stats":
            print(json.dumps(engine.stats(), ensure_ascii=False, indent=2))
        elif args.command == "eval":
            report = evaluate(engine, load_cases(args.file), top_k=args.top_k)
            if args.json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                print(f"问题数：{report['cases']}  Recall@{args.top_k}：{report['recall_at_k']:.1%}  "
                      f"MRR：{report['mrr']:.3f}  关键词命中：{report['keyword_hit_rate']}")
                for detail in report["details"]:
                    mark = "✓" if detail["rank"] else "✗"
                    print(f"  {mark} {detail['question']}  (rank={detail['rank']})")
        elif args.command == "serve":
            if args.root:
                report = engine.index_path(args.root)
                print(f"已索引 {args.root}：更新 {report.indexed}，跳过 {report.skipped}，移除 {report.removed}。")
            serve(engine, host=args.host, port=args.port, root=args.root)
        elif args.command == "demo":
            examples = Path(__file__).resolve().parent.parent / "examples" / "knowledge"
            report = engine.index_path(examples)
            print(f"示例知识库已就绪（更新 {report.indexed}，跳过 {report.skipped}）。\n")
            _print_answer(engine.ask(args.question))
            print("\n下一步：运行 `python -m zhisuo serve --root examples/knowledge` 打开 Web 界面。")
        return 0
    except (FileNotFoundError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    finally:
        engine.close()


if __name__ == "__main__":
    raise SystemExit(main())
