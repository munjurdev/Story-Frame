from pathlib import Path
import sqlite3

import pytest

from workspace.backups import backup_database, restore_database
from apps.projects.services import create_project, get_project, update_project


def test_backup_restore_preserves_previous_database_and_records(tmp_path: Path):
    backup_dir = tmp_path / "backups"
    project = create_project(
        "Before backup",
        "Unsolved Mysteries",
        "Persistent record",
        projects_dir=tmp_path / "projects",
    )
    backup = backup_database(backup_dir=backup_dir)
    update_project(
        project["id"],
        title="After backup",
        category="Unsolved Mysteries",
        topic="Changed after backup",
        status="Draft",
    )

    with pytest.raises(ValueError, match="Confirm"):
        restore_database(
            backup,
            backup_dir=backup_dir,
            confirmed=False,
        )

    preserved = restore_database(
        backup,
        backup_dir=backup_dir,
        confirmed=True,
    )
    assert get_project(project["id"])["title"] == "Before backup"
    assert preserved is not None and preserved.is_file()
    with sqlite3.connect(preserved) as previous_database:
        title = previous_database.execute(
            "SELECT title FROM projects WHERE id = ?", (project["id"],)
        ).fetchone()[0]
    assert title == "After backup"


def test_restore_rejects_non_database_file(tmp_path: Path):
    invalid = tmp_path / "not-a-database.sqlite3"
    invalid.write_text("invalid", encoding="utf-8")
    with pytest.raises(sqlite3.DatabaseError):
        restore_database(
            invalid,
            backup_dir=tmp_path / "backups",
            confirmed=True,
        )
