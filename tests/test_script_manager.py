from pathlib import Path

import pytest

from apps.projects.services import create_project, get_project
from apps.scripts.services import (
    approve_script,
    get_script,
    save_script,
    validate_script,
)


def test_validation_reports_errors_and_estimated_duration():
    empty = validate_script("", kind="long", title="")
    assert not empty["valid"]
    assert "Script is empty." in empty["errors"]
    assert "Project title is missing." in empty["errors"]

    enough_text = " ".join(["mystery"] * 725)
    valid = validate_script(enough_text, kind="long", title="A mystery")
    assert valid["valid"]
    assert valid["word_count"] == 725
    assert valid["estimated_seconds"] > 0


def test_validation_counts_bengali_words_by_whitespace():
    text = " ".join(["রহস্যের"] * 110)

    valid = validate_script(text, kind="short", title="একটি রহস্য")

    assert valid["word_count"] == 110
    assert valid["estimated_seconds"] == 43
    assert not valid["warnings"]


def test_imported_original_is_preserved_and_edits_reset_approval(tmp_path: Path):
    projects_dir = tmp_path / "projects"
    project = create_project(
        "Case File",
        "Unsolved Mysteries",
        "A fictional test topic",
        projects_dir=projects_dir,
    )
    original = " ".join(["original"] * 110)
    edited = " ".join(["edited"] * 120)
    save_script(project["id"], "short", original)
    approve_script(project["id"], "short")

    updated = save_script(project["id"], "short", edited)
    assert updated["original_text"] == original
    assert updated["edited_text"] == edited
    assert updated["approved"] == 0

    replaced = save_script(
        project["id"],
        "short",
        edited,
        replace_original=True,
    )
    assert replaced["original_text"] == edited


def test_both_scripts_are_required_for_project_approved_status(tmp_path: Path):
    project = create_project(
        "The Archive",
        "Historical Mysteries",
        "A separate long and short script",
        projects_dir=tmp_path / "projects",
    )
    short_text = " ".join(["short"] * 110)
    long_text = " ".join(["long"] * 700)
    save_script(project["id"], "short", short_text)
    approve_script(project["id"], "short")
    assert get_project(project["id"])["status"] == "Draft"

    save_script(project["id"], "long", long_text)
    approve_script(project["id"], "long")
    assert get_project(project["id"])["status"] == "Script Approved"
    assert get_script(project["id"], "long")["approved"] == 1


def test_invalid_script_kind_is_rejected():
    with pytest.raises(ValueError, match="Script type"):
        validate_script("Narration", kind="medium", title="Title")
