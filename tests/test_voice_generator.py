import os
from pathlib import Path
import wave

import pytest

from apps.projects.services import create_project
from apps.scripts.services import approve_script, save_script
from apps.narration.services import (
    generate_narration,
    resolve_piper_executable,
    save_voice_settings,
)


def _create_test_wav(path: Path) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(22050)
        audio.writeframes(b"\x00\x00" * 2205)


def test_resolve_piper_from_active_python_environment(tmp_path: Path, monkeypatch):
    scripts = tmp_path / ("Scripts" if os.name == "nt" else "bin")
    scripts.mkdir()
    executable = scripts / ("piper.exe" if os.name == "nt" else "piper")
    executable.write_bytes(b"test executable")
    monkeypatch.setenv("PIPER_EXECUTABLE", "")
    monkeypatch.setattr("apps.narration.services.sys.prefix", str(tmp_path))
    monkeypatch.setattr("apps.narration.services.shutil.which", lambda name: None)

    assert resolve_piper_executable() == str(executable.resolve())


def test_generate_approved_script_to_project_audio(tmp_path: Path, monkeypatch):
    projects_dir = tmp_path / "projects"
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    model_path = models_dir / "voice.onnx"
    model_path.write_bytes(b"test model")
    model_path.with_suffix(".onnx.json").write_text("{}", encoding="utf-8")
    project = create_project(
        "Voice Case",
        "Unsolved Mysteries",
        "Test local audio generation",
        projects_dir=projects_dir,
    )
    script_text = " ".join(["mystery"] * 110)
    save_script(project["id"], "short", script_text)
    approve_script(project["id"], "short")
    save_voice_settings(project["id"], model_path)

    def fake_run(command, **kwargs):
        assert kwargs["input"] == script_text
        assert kwargs["env"]["PYTHONUTF8"] == "1"
        assert kwargs["env"]["PYTHONIOENCODING"] == "utf-8"
        output_path = Path(command[command.index("--output_file") + 1])
        _create_test_wav(output_path)
        return type("Result", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr("apps.narration.services.subprocess.run", fake_run)
    output = generate_narration(
        project["id"],
        "short",
        projects_dir=projects_dir,
        executable="piper",
    )

    assert output == projects_dir / Path(project["project_dir"]).name / "audio" / "short_narration.wav"
    with wave.open(str(output), "rb") as audio:
        assert audio.getnframes() == 2205


def test_generation_requires_approved_script(tmp_path: Path):
    projects_dir = tmp_path / "projects"
    model_path = tmp_path / "voice.onnx"
    model_path.write_bytes(b"test")
    model_path.with_suffix(".onnx.json").write_text("{}", encoding="utf-8")
    project = create_project(
        "Unapproved",
        "Unsolved Mysteries",
        "Approval check",
        projects_dir=projects_dir,
    )
    save_script(
        project["id"],
        "short",
        "A script not approved yet",
    )
    save_voice_settings(project["id"], model_path)

    with pytest.raises(ValueError, match="Approve"):
        generate_narration(
            project["id"],
            "short",
            projects_dir=projects_dir,
            executable="piper",
        )


def test_existing_audio_requires_explicit_replacement(tmp_path: Path, monkeypatch):
    projects_dir = tmp_path / "projects"
    model_path = tmp_path / "voice.onnx"
    model_path.write_bytes(b"test")
    model_path.with_suffix(".onnx.json").write_text("{}", encoding="utf-8")
    project = create_project(
        "No Overwrite",
        "Unsolved Mysteries",
        "Preserve generated audio",
        projects_dir=projects_dir,
    )
    save_script(
        project["id"],
        "short",
        " ".join(["approved"] * 110),
    )
    approve_script(project["id"], "short")
    save_voice_settings(project["id"], model_path)
    existing = Path(project["project_dir"]) / "audio" / "short_narration.wav"
    existing.parent.mkdir()
    existing.write_bytes(b"keep this")

    with pytest.raises(FileExistsError, match="Confirm replacement"):
        generate_narration(
            project["id"],
            "short",
            projects_dir=projects_dir,
            executable="piper",
        )
    assert existing.read_bytes() == b"keep this"
