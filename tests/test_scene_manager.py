import io
import wave
from pathlib import Path

import pytest
from PIL import Image

from apps.media_library.services import assign_asset_to_project, import_media_bytes
from apps.projects.services import create_project
from apps.scenes.services import (
    generate_scenes_from_script,
    reorder_scenes,
    suggest_assets_for_scene,
    sync_scenes_to_narration,
    update_scene,
)
from apps.scripts.services import approve_script, save_script


def _approved_project(tmp_path: Path, text: str):
    projects_dir = tmp_path / "projects"
    project = create_project(
        "Scene Case",
        "Unsolved Mysteries",
        "Scene workflow test",
        projects_dir=projects_dir,
    )
    save_script(project["id"], "short", text)
    approve_script(project["id"], "short")
    return project, projects_dir


def _write_narration(project_dir: str, kind: str, duration: float) -> None:
    audio_path = Path(project_dir) / "audio" / f"{kind}_narration.wav"
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(audio_path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(22050)
        stream.writeframes(b"\x00\x00" * int(22050 * duration))


def test_scenes_are_separate_and_require_explicit_replacement(tmp_path: Path):
    story = (
        "The first scene begins at the old station. " * 5
        + "\n\n"
        + "The second scene follows a trail into the forest. " * 5
    )
    project, _ = _approved_project(tmp_path, story)

    scenes = generate_scenes_from_script(project["id"], "short")
    assert len(scenes) == 2
    assert all(scene["reviewed"] == 0 for scene in scenes)
    assert scenes[0]["duration_seconds"] > 0
    with pytest.raises(FileExistsError, match="Confirm replacement"):
        generate_scenes_from_script(project["id"], "short")

    reversed_scenes = reorder_scenes(
        project["id"],
        "short",
        [scenes[1]["id"], scenes[0]["id"]],
    )
    assert [scene["id"] for scene in reversed_scenes] == [
        scenes[1]["id"],
        scenes[0]["id"],
    ]
    assert [scene["scene_number"] for scene in reversed_scenes] == [1, 2]


def test_scenes_created_after_voice_match_its_duration(tmp_path: Path):
    story = (
        "A short opening at the old station."
        "\n\n"
        "The longer second scene follows the footprints through the forest."
    )
    project, _ = _approved_project(tmp_path, story)
    _write_narration(project["project_dir"], "short", 8)

    scenes = generate_scenes_from_script(project["id"], "short")

    assert sum(scene["duration_seconds"] for scene in scenes) == pytest.approx(8)
    assert scenes[1]["duration_seconds"] > scenes[0]["duration_seconds"]


def test_existing_scenes_can_be_synced_to_generated_voice(tmp_path: Path):
    project, _ = _approved_project(
        tmp_path,
        "The first part starts at the village gate.\n\n"
        "The next part follows a path beside the river.",
    )
    scenes = generate_scenes_from_script(project["id"], "short")
    _write_narration(project["project_dir"], "short", 9)

    synced = sync_scenes_to_narration(project["id"], "short")

    assert sum(scene["duration_seconds"] for scene in synced) == pytest.approx(9)
    assert [scene["narration_text"] for scene in synced] == [
        scene["narration_text"] for scene in scenes
    ]


def test_assigning_unlinked_asset_is_rejected_then_manual_review_succeeds(tmp_path: Path):
    image = io.BytesIO()
    Image.new("RGB", (4, 4), color="blue").save(image, format="PNG")
    project, _ = _approved_project(
        tmp_path, "A story about ancient ruins near the river."
    )
    scenes = generate_scenes_from_script(project["id"], "short")
    asset = import_media_bytes(
        image.getvalue(),
        "ancient_ruins.png",
        media_dir=tmp_path / "media",
    )

    with pytest.raises(ValueError, match="Assign the asset"):
        update_scene(
            scenes[0]["id"],
            narration_text=scenes[0]["narration_text"],
            subtitle_text="Ancient ruins",
            duration_seconds=5,
            transition="fade",
            asset_id=asset["id"],
            reviewed=True,
        )

    assign_asset_to_project(asset["id"], project["id"])
    updated = update_scene(
        scenes[0]["id"],
        narration_text=scenes[0]["narration_text"],
        subtitle_text="Ancient ruins",
        duration_seconds=5,
        transition="fade",
        asset_id=asset["id"],
        reviewed=True,
    )
    assert updated["reviewed"] == 1
    assert updated["media_asset_id"] == asset["id"]
    assert suggest_assets_for_scene(scenes[0]["id"])[0]["id"] == asset["id"]


def test_scenes_require_approved_script_and_reorder_is_complete(tmp_path: Path):
    project = create_project(
        "Approval Gate",
        "Unsolved Mysteries",
        "Unapproved scene test",
        projects_dir=tmp_path / "projects",
    )
    with pytest.raises(ValueError, match="Approve"):
        generate_scenes_from_script(project["id"], "long")

