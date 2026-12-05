import io
import json
import os
import subprocess
import wave
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from apps.media_library.services import (
    assign_asset_to_project,
    import_media_bytes,
    update_asset_license,
)
from apps.projects.services import create_project
from apps.scenes.services import create_scene, update_scene
from apps.scripts.services import approve_script, save_script
from apps.rendering.renderer import (
    OUTPUT_PROFILES,
    _build_command,
    _fallback_visual,
    _preflight,
    narration_duration,
    validate_output,
)


def _approved_render_project(tmp_path: Path):
    project = create_project(
        "Render Case",
        "Unsolved Mysteries",
        "FFmpeg preflight test",
        projects_dir=tmp_path / "projects",
    )
    text = "A mysterious signal appeared above the empty station."
    save_script(project["id"], "short", text)
    approve_script(project["id"], "short")
    scene = create_scene(
        project["id"],
        "short",
        text,
        duration_seconds=5,
    )
    # Give the scene a reviewed, commercially usable visual so this test
    # covers the script/audio gates, not the per-scene visual license gate.
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), color=(30, 60, 120)).save(buffer, format="PNG")
    asset = import_media_bytes(
        buffer.getvalue(), "test_visual.png", media_dir=tmp_path / "media"
    )
    assign_asset_to_project(asset["id"], project["id"])
    update_asset_license(
        asset["id"],
        license_category="User-Owned Original",
        license_name="Test visual",
        license_url="",
        attribution_required=False,
        commercial_use_allowed=True,
        modification_allowed=True,
        restrictions="",
        reviewed=True,
        source_provider="Test fixture",
        source_url="https://example.test/original",
        creator_name="Test Fixture",
        review_notes="Created for the test.",
    )
    update_scene(
        scene["id"],
        narration_text=text,
        subtitle_text="A mysterious signal appeared.",
        duration_seconds=5,
        transition="cut",
        asset_id=asset["id"],
        reviewed=True,
    )
    audio = Path(project["project_dir"]) / "audio" / "short_narration.wav"
    audio.parent.mkdir(parents=True)
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(22050)
        stream.writeframes(b"\x00\x00" * 22050)
    return project


def test_render_preflight_requires_approved_reviewed_scenes_and_audio(tmp_path: Path):
    project = _approved_render_project(tmp_path)
    loaded, scenes, audio, duration = _preflight(project["id"], "short")
    assert loaded["id"] == project["id"]
    assert scenes[0]["reviewed"] == 1
    assert audio.is_file()
    assert duration == 5


def test_cinematic_preflight_requires_a_visual_for_every_scene(tmp_path: Path):
    # A project whose single scene has no visual at all.
    project = create_project(
        "Visual Case",
        "Unsolved Mysteries",
        "Visual preflight test",
        projects_dir=tmp_path / "projects",
    )
    text = "A scene with no assigned visual at all."
    save_script(project["id"], "short", text)
    approve_script(project["id"], "short")
    scene = create_scene(project["id"], "short", text, duration_seconds=5)
    update_scene(
        scene["id"],
        narration_text=text,
        subtitle_text=text,
        duration_seconds=5,
        transition="cut",
        asset_id=None,
        reviewed=True,
    )
    audio = Path(project["project_dir"]) / "audio" / "short_narration.wav"
    audio.parent.mkdir(parents=True)
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(22050)
        stream.writeframes(bytes([0, 0]) * 22050)

    with pytest.raises(ValueError, match="Scene 1: No visual assigned."):
        _preflight(
            project["id"],
            "short",
            require_visuals=True,
        )


def test_build_command_uses_portrait_cpu_profile_and_subtitles(tmp_path: Path):
    work_dir = tmp_path / "project" / "render_work" / "job"
    work_dir.mkdir(parents=True)
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"test")
    scene = {
        "duration_seconds": 4,
        "narration_text": "A story without licensed visuals.",
        "subtitle_text": "A story without licensed visuals.",
        "transition": "cut",
        "media_file_path": None,
    }
    command, expected_duration = _build_command(
        ffmpeg="ffmpeg",
        scenes=[scene],
        audio_path=audio,
        work_dir=work_dir,
        output_path=work_dir / "output.pending.mp4",
        kind="short",
        preset="Balanced",
        burn_subtitles=True,
        subtitle_settings={"font_name": "Nirmala UI"},
    )

    filtergraph = command[command.index("-filter_complex") + 1]
    assert expected_duration == 4
    assert "scale=720:1280" in filtergraph
    assert "subtitles=filename=render_work/job/captions.srt" in filtergraph
    assert "FontSize=8" in filtergraph
    assert "FontName=Nirmala UI" in filtergraph
    assert "zoompan=" in filtergraph
    assert "libx264" in command
    assert "veryfast" in command
    assert (work_dir / "fallback_0000.png").is_file()
    assert OUTPUT_PROFILES["long"] == {"width": 1280, "height": 720}


def test_build_command_does_not_add_camera_motion_to_video_assets(tmp_path: Path):
    work_dir = tmp_path / "project" / "render_work" / "job"
    work_dir.mkdir(parents=True)
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"test")
    video = tmp_path / "scene.mp4"
    video.write_bytes(b"video")

    command, _ = _build_command(
        ffmpeg="ffmpeg",
        scenes=[
            {
                "duration_seconds": 4,
                "narration_text": "A story scene.",
                "subtitle_text": "A story scene.",
                "transition": "cut",
                "media_file_path": str(video),
            }
        ],
        audio_path=audio,
        work_dir=work_dir,
        output_path=work_dir / "output.pending.mp4",
        kind="short",
        preset="Balanced",
        burn_subtitles=False,
    )

    filtergraph = command[command.index("-filter_complex") + 1]
    assert "zoompan=" not in filtergraph


def test_build_command_applies_dissolve_and_preserves_total_scene_duration(tmp_path: Path):
    work_dir = tmp_path / "project" / "render_work" / "job"
    work_dir.mkdir(parents=True)
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"test")
    scenes = [
        {
            "duration_seconds": 5,
            "narration_text": "The lighthouse was dark.",
            "subtitle_text": "",
            "transition": "cut",
            "media_file_path": None,
        },
        {
            "duration_seconds": 6,
            "narration_text": "A light appeared across the bay.",
            "subtitle_text": "",
            "transition": "dissolve",
            "media_file_path": None,
        },
        {
            "duration_seconds": 4,
            "narration_text": "The map revealed the way.",
            "subtitle_text": "",
            "transition": "fade",
            "media_file_path": None,
        },
    ]

    command, expected_duration = _build_command(
        ffmpeg="ffmpeg",
        scenes=scenes,
        audio_path=audio,
        work_dir=work_dir,
        output_path=work_dir / "output.pending.mp4",
        kind="long",
        preset="Balanced",
        burn_subtitles=False,
    )

    graph = command[command.index("-filter_complex") + 1]
    assert expected_duration == 15
    assert "xfade=transition=fade:duration=0.800000:offset=4.200000" in graph
    assert "xfade=transition=fadeblack:duration=0.800000:offset=10.200000" in graph
    assert "concat=n=" not in graph
    assert "min(zoom+" in graph
    assert "1.075" in graph


def test_fallback_visuals_reflect_story_scene_cues(tmp_path: Path):
    map_scene = tmp_path / "map.png"
    house_scene = tmp_path / "house.png"
    _fallback_visual(map_scene, "পুরোনো মানচিত্রে নদী ও কম্পাস", width=360, height=640)
    _fallback_visual(house_scene, "পথের শেষে তালাবদ্ধ বাড়ি ও দরজা", width=360, height=640)

    with Image.open(map_scene) as map_image, Image.open(house_scene) as house_image:
        assert ImageChops.difference(map_image, house_image).getbbox() is not None


def test_build_command_mixes_faded_background_music(tmp_path: Path):
    work_dir = tmp_path / "project" / "render_work" / "job"
    work_dir.mkdir(parents=True)
    voice = tmp_path / "voice.wav"
    music = tmp_path / "music.mp3"
    voice.write_bytes(b"voice")
    music.write_bytes(b"music")
    command, _ = _build_command(
        ffmpeg="ffmpeg",
        scenes=[
            {
                "duration_seconds": 10,
                "narration_text": "Narration",
                "subtitle_text": "Narration",
                "transition": "cut",
                "media_file_path": None,
            }
        ],
        audio_path=voice,
        work_dir=work_dir,
        output_path=work_dir / "output.pending.mp4",
        kind="long",
        preset="Balanced",
        burn_subtitles=False,
        audio_settings={
            "narration_volume": 1.1,
            "music_volume": 0.1,
            "fade_in_seconds": 2,
            "fade_out_seconds": 3,
        },
        music_path=music,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert "afade=t=in:st=0:d=2" in graph
    assert "afade=t=out:st=7.0:d=3" in graph
    assert "amix=inputs=2" in graph
    assert "dynaudnorm=" in graph
    assert str(music) in command


def test_ffprobe_output_validation_requires_audio_video_and_expected_profile(
    tmp_path: Path, monkeypatch
):
    video = tmp_path / "output.mp4"
    video.write_bytes(b"valid output placeholder")
    response = {
        "format": {"duration": "30.0"},
        "streams": [
            {"codec_type": "video", "width": 1280, "height": 720, "duration": "30.0"},
            {"codec_type": "audio", "duration": "30.0"},
        ],
    }
    monkeypatch.setattr(
        "apps.rendering.renderer.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0, stdout=json.dumps(response), stderr=""
        ),
    )
    result = validate_output(
        video,
        expected_width=1280,
        expected_height=720,
        expected_duration=30,
        ffprobe="ffprobe",
    )
    assert result["width"] == 1280
    assert result["duration_seconds"] == 30

    response["streams"] = [
        {"codec_type": "video", "width": 1280, "height": 720, "duration": "30.0"}
    ]
    with pytest.raises(RuntimeError, match="no audio"):
        validate_output(
            video,
            expected_width=1280,
            expected_height=720,
            expected_duration=30,
            ffprobe="ffprobe",
        )

    response["streams"] = [
        {"codec_type": "video", "width": 1280, "height": 720, "duration": "30.0"},
        {"codec_type": "audio", "duration": "20.0"},
    ]
    with pytest.raises(RuntimeError, match="synchronized"):
        validate_output(
            video,
            expected_width=1280,
            expected_height=720,
            expected_duration=30,
            ffprobe="ffprobe",
        )


def test_narration_duration_reads_wav_metadata(tmp_path: Path):
    audio = tmp_path / "voice.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(1000)
        stream.writeframes(b"\x00\x00" * 2500)
    assert narration_duration(audio) == 2.5

def test_build_script_falls_back_to_template_when_no_script_given():
    from tools.make_project import build_script

    text = build_script("The Bell Tower", "a missing lighthouse")
    assert "The Bell Tower" in text
    assert "lighthouse" in text
    assert "This is a story of what vanished" in text


def test_pasted_script_is_used_verbatim(tmp_path):
    """A supplied script file replaces the template and gets approved.

    Runs the real pipeline as a subprocess but fully isolated: a throw-away
    database and project folder. Without isolation this test wrote a real
    "Paste Test" project into the app's own database and projects folder on
    every test run.
    """
    import subprocess
    import sys

    script_path = tmp_path / "my_script.txt"
    script_path.write_text(
        "Line one of my own story.\nLine two of my own story.\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "isolated.sqlite3"
    projects_dir = tmp_path / "projects"

    # The subprocess uses a throw-away database, so create its schema first.
    # (The app's real database is already migrated; a brand-new file is not.)
    subprocess.run(
        [
            sys.executable,
            "manage.py",
            "migrate",
            "--noinput",
        ],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=os.getcwd(),
        env={**os.environ, "PYTHONPATH": os.getcwd(), "DJANGO_DB_PATH": str(db_path)},
    )

    result = subprocess.run(
        [
            sys.executable,
            "tools/make_project.py",
            "--title",
            "Paste Test",
            "--topic",
            "unused",
            "--kind",
            "short",
            "--no-render",
            "--script-file",
            str(script_path),
            "--projects-dir",
            str(projects_dir),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=os.getcwd(),
        env={**os.environ, "PYTHONPATH": os.getcwd(), "DJANGO_DB_PATH": str(db_path)},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "from file" in result.stdout
    # The script line reports the word count of *our* file (6 words),
    # which is far from the ~200-word template. This proves the paste
    # replaced the template rather than being ignored.
    assert "12 words" in result.stdout
    assert "from file" in result.stdout

    # Isolation proof: the run created its own folder and its own database.
    assert any(projects_dir.iterdir()), "expected an isolated project folder"
    assert db_path.exists(), "expected the subprocess to create the isolated database"
