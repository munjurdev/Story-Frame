from pathlib import Path

import pytest

from apps.scenes.models import Scene
from apps.scripts.models import Script
from apps.projects.services import (
    create_project,
    delete_project,
    duplicate_project,
    get_project,
    list_projects,
    update_project,
)
from apps.scenes.services import create_scene, update_scene
from apps.scripts.services import approve_script, save_script


@pytest.fixture
def project_storage(tmp_path: Path):
    return tmp_path / "projects"


def test_create_update_duplicate_and_delete_project(project_storage):
    projects_dir = project_storage
    project = create_project(
        "The Lost Colony",
        "Historical Mysteries",
        "A historical mystery",
        projects_dir,
    )

    assert Path(project["project_dir"]).is_dir()
    assert project["status"] == "Draft"
    edited = update_project(
        project["id"],
        title="Roanoke",
        category="Historical Mysteries",
        topic="Updated topic",
        status="Script Approved",
    )
    assert edited["title"] == "Roanoke"
    assert edited["status"] == "Script Approved"

    copy = duplicate_project(project["id"], projects_dir)
    assert copy["id"] != project["id"]
    assert copy["title"] == "Roanoke (Copy)"
    assert copy["project_dir"] != project["project_dir"]

    delete_project(project["id"])
    assert get_project(project["id"]) is None
    assert Path(project["project_dir"]).is_dir()
    assert len(list_projects()) == 1


def test_create_project_rejects_empty_title(project_storage):
    projects_dir = project_storage
    with pytest.raises(ValueError, match="title"):
        create_project("", "Category", "Topic", projects_dir)


def test_project_records_are_stored_through_the_orm(project_storage):
    projects_dir = project_storage
    project = create_project(
        "Persistent",
        "Unsolved Mysteries",
        "Persistence check",
        projects_dir,
    )
    assert get_project(project["id"])["title"] == "Persistent"


def test_duplicate_project_copies_drafts_but_requires_new_approval(project_storage):
    projects_dir = project_storage
    project = create_project(
        "Original project",
        "Unsolved Mysteries",
        "Clone test",
        projects_dir,
    )
    text = "A mysterious light appeared over the old station."
    save_script(project["id"], "short", text)
    approve_script(project["id"], "short")
    scene = create_scene(
        project["id"],
        "short",
        text,
        duration_seconds=5,
    )
    update_scene(
        scene["id"],
        narration_text=text,
        subtitle_text=text,
        duration_seconds=5,
        transition="cut",
        asset_id=None,
        reviewed=True,
    )

    copy = duplicate_project(project["id"], projects_dir)
    copied_script = Script.objects.get(project_id=copy["id"], kind="short")
    copied_scene = Scene.objects.get(project_id=copy["id"], kind="short")
    assert copied_script.edited_text == text
    assert copied_script.approved is False
    assert copied_scene.narration_text == text
    assert copied_scene.reviewed is False
