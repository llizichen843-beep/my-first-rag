"""Knowledge-base backup and restore (v1 feature, ROADMAP stage 5).

A backup is a directory containing ``zhisuo.db`` (copied with the
SQLite online-backup API, so it is consistent even if the source is
open) plus ``manifest.json`` recording the SHA-256 of the database
file, document/chunk counts, the Zhisuo version and the creation
time.  Restore verifies the manifest checksum before touching the
target and refuses to overwrite an existing database unless
``force=True`` -- a backup tool must never silently destroy the
only copy it is meant to protect.

The same rule applies in the other direction: creating a backup
refuses a directory that already holds a ``zhisuo.db`` (manifest or
not), and neither backup nor restore may copy a database onto
itself (SQLite's online backup deadlocks on a same-file copy).
A manifest's ``db_file`` must stay inside the backup directory, so
a crafted manifest cannot point verification/restore at an
unrelated database elsewhere on disk.
"""

from __future__ import annotations

import hashlib
import json
import os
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


def _connect_ro(path: Path) -> sqlite3.Connection:
    # as_uri() percent-encodes "?" / "#" in the path; interpolating the
    # raw path into a file: URI would let such names truncate the path
    # or smuggle extra URI parameters.
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _same_file(a: Path, b: Path) -> bool:
    """True if both paths name the same file (symlink/hardlink aware)."""
    if a.resolve() == b.resolve():
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _counts(db_path: Path) -> tuple[int, int]:
    try:
        conn = _connect_ro(db_path)
        try:
            docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise ValueError(f"备份数据库无法读取: {db_path}: {exc}") from None
    return int(docs), int(chunks)


def _manifest_db_path(directory: Path, manifest: dict) -> Path:
    """Resolve the manifest's ``db_file`` inside the backup directory.

    Absolute paths, ``..`` escapes and symlinks pointing outside the
    directory are rejected: verification must only ever read the
    database that actually lives in the backup.
    """
    db_file = manifest.get("db_file", DB_NAME)
    if not isinstance(db_file, str) or not db_file.strip():
        raise ValueError(f"备份清单 db_file 无效: {db_file!r}")
    if Path(db_file).is_absolute():
        raise ValueError(f"备份清单 db_file 不得为绝对路径: {db_file!r}")
    base = directory.resolve()
    db_path = (base / db_file).resolve()
    if db_path == base or base not in db_path.parents:
        raise ValueError(f"备份清单 db_file 逃出备份目录: {db_file!r}")
    return db_path


def create_backup(db_path: str | Path, out_dir: str | Path) -> dict:
    """Back up ``db_path`` into ``out_dir``; return the manifest."""
    source = Path(db_path)
    if not source.is_file():
        raise FileNotFoundError(f"数据库不存在: {source}")
    target_dir = Path(out_dir)
    if target_dir.exists() and not target_dir.is_dir():
        raise ValueError(f"备份目标不是目录: {target_dir}")
    target_db = target_dir / DB_NAME
    if _same_file(source, target_db):
        raise ValueError(f"拒绝把数据库备份到它自身: {source}")
    if os.path.lexists(target_dir / MANIFEST_NAME):
        raise ValueError(f"备份目录已存在清单，拒绝覆盖: {target_dir}")
    if os.path.lexists(target_db):
        # No manifest does not mean "empty": an existing zhisuo.db may
        # be the only copy of some knowledge base (or a half-finished
        # earlier backup).  Never silently overwrite it.
        raise ValueError(
            f"备份目录已存在 {DB_NAME}，拒绝覆盖: {target_db}"
        )
    target_dir.mkdir(parents=True, exist_ok=True)
    src = _connect_ro(source)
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
    if not isinstance(manifest, dict):
        raise ValueError("备份清单必须是 JSON 对象")
    if manifest.get("format") != FORMAT:
        raise ValueError(f"未知备份格式: {manifest.get('format')!r}")
    for key in ("documents", "chunks"):
        value = manifest.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"备份清单 {key} 无效: {value!r}")
    if not isinstance(manifest.get("sha256"), str):
        raise ValueError("备份清单 sha256 无效")
    db_path = _manifest_db_path(directory, manifest)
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
    source_db = _manifest_db_path(Path(backup_dir), manifest)
    target = Path(db_path)
    if _same_file(target, source_db):
        # Even with force: copying a database onto itself deadlocks
        # SQLite's online backup and would destroy the backup.
        raise ValueError(f"拒绝把备份恢复到它自身: {target}")
    if _same_file(target, Path(backup_dir) / MANIFEST_NAME):
        raise ValueError(f"拒绝覆盖备份清单: {target}")
    if target.exists() and not target.is_file():
        raise ValueError(f"恢复目标不是文件: {target}")
    if target.exists() and not force:
        raise ValueError(
            f"目标数据库已存在，拒绝覆盖（确认后加 --force）: {target}"
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    src = _connect_ro(source_db)
    try:
        dst = sqlite3.connect(str(target))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return manifest
