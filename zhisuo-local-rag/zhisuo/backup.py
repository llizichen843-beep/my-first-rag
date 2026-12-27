"""Knowledge-base backup and restore (v1 feature, ROADMAP stage 5).

A backup is a directory containing ``zhisuo.db`` (copied with the
SQLite online-backup API, so it is consistent even if the source is
open) plus ``manifest.json`` recording the SHA-256 of the database
file, document/chunk counts, the Zhisuo version and the creation
time.  Restore verifies the manifest checksum before touching the
target and refuses to overwrite an existing database unless
``force=True`` -- a backup tool must never silently destroy the
only copy it is meant to protect.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

from . import __version__

MANIFEST_NAME = "manifest.json"
DB_NAME = "zhisuo.db"
FORMAT = "zhisuo-backup/1"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _counts(db_path: Path) -> tuple[int, int]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    finally:
        conn.close()
    return int(docs), int(chunks)


def create_backup(db_path: str | Path, out_dir: str | Path) -> dict:
    """Back up ``db_path`` into ``out_dir``; return the manifest."""
    source = Path(db_path)
    if not source.is_file():
        raise FileNotFoundError(f"数据库不存在: {source}")
    target_dir = Path(out_dir)
    if (target_dir / MANIFEST_NAME).exists():
        raise ValueError(f"备份目录已存在清单，拒绝覆盖: {target_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)
    target_db = target_dir / DB_NAME
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(str(target_db))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    documents, chunks = _counts(target_db)
    manifest = {
        "format": FORMAT,
        "zhisuo_version": __version__,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "db_file": DB_NAME,
        "sha256": _sha256(target_db),
        "documents": documents,
        "chunks": chunks,
    }
    (target_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest


def verify_backup(backup_dir: str | Path) -> dict:
    """Verify manifest + checksum + counts; return the manifest."""
    directory = Path(backup_dir)
    manifest_path = directory / MANIFEST_NAME
    if not manifest_path.is_file():
        raise FileNotFoundError(f"备份清单不存在: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"备份清单不是有效 JSON: {exc}") from None
    if manifest.get("format") != FORMAT:
        raise ValueError(f"未知备份格式: {manifest.get('format')!r}")
    db_path = directory / str(manifest.get("db_file", DB_NAME))
    if not db_path.is_file():
        raise FileNotFoundError(f"备份数据库不存在: {db_path}")
    actual = _sha256(db_path)
    if actual != manifest.get("sha256"):
        raise ValueError("备份校验失败: sha256 与清单不一致，文件可能已损坏")
    documents, chunks = _counts(db_path)
    if documents != manifest.get("documents") or chunks != manifest.get("chunks"):
        raise ValueError("备份校验失败: 文档/片段计数与清单不一致")
    return manifest


def restore_backup(
    backup_dir: str | Path, db_path: str | Path, *, force: bool = False
) -> dict:
    """Restore a verified backup to ``db_path``; return the manifest."""
    manifest = verify_backup(backup_dir)
    target = Path(db_path)
    if target.exists() and not force:
        raise ValueError(
            f"目标数据库已存在，拒绝覆盖（确认后加 --force）: {target}"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    source_db = Path(backup_dir) / str(manifest.get("db_file", DB_NAME))
    src = sqlite3.connect(f"file:{source_db}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return manifest
