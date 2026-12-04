"""Safe SQLite backup and confirmed restore operations."""

from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from core.runtime_config import BASE_DIR
from django.db import connections


BACKUP_DIR = BASE_DIR / "backups"


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _integrity_check(path: Path) -> None:
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()
        if not result or result[0] != "ok":
            raise ValueError("Database integrity check failed.")
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if "projects" not in tables or "media_assets" not in tables:
            raise ValueError("Selected database is not a StoryFrame Studio database.")


def backup_database(
    *,
    backup_dir: Path | str = BACKUP_DIR,
) -> Path:
    database = connections["default"]
    if "sqlite3" not in database.settings_dict["ENGINE"]:
        raise RuntimeError("StoryFrame backups currently require SQLite.")
    destination_dir = Path(backup_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / f"storyframe_{_timestamp()}_{uuid.uuid4().hex[:6]}.sqlite3"
    database.ensure_connection()
    with closing(sqlite3.connect(destination)) as target:
        database.connection.backup(target)
    _integrity_check(destination)
    return destination


def restore_database(
    source_path: Path | str,
    *,
    backup_dir: Path | str = BACKUP_DIR,
    confirmed: bool,
) -> Path | None:
    """Restore a validated database after preserving the current database."""
    source = Path(source_path).resolve()
    database = connections["default"]
    if "sqlite3" not in database.settings_dict["ENGINE"]:
        raise RuntimeError("StoryFrame restore currently requires SQLite.")
    target = Path(database.settings_dict["NAME"]).resolve()
    if not confirmed:
        raise ValueError("Confirm the restore operation before replacing the database.")
    if not source.is_file():
        raise FileNotFoundError("Selected backup file does not exist.")
    if source == target:
        raise ValueError("Choose a backup file different from the active database.")
    _integrity_check(source)

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f".{target.name}.{uuid.uuid4().hex}.restore"
    preserved_backup = None
    try:
        with closing(
            sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        ) as source_db:
            with closing(sqlite3.connect(temporary)) as restored_db:
                source_db.backup(restored_db)
        _integrity_check(temporary)

        if target.exists():
            preserved_backup = backup_database(backup_dir=backup_dir)
            database.close()
            target.unlink()
        try:
            os.replace(temporary, target)
        except Exception:
            if preserved_backup and preserved_backup.is_file() and not target.exists():
                database.close()
                os.replace(preserved_backup, target)
                preserved_backup = None
            raise
    finally:
        temporary.unlink(missing_ok=True)
    return preserved_backup
