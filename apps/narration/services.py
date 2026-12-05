"""Offline narration generation through an installed Piper CLI."""

from __future__ import annotations

import shutil
import subprocess
import uuid
import wave
import os
import sys
from pathlib import Path
from typing import Any

from apps.narration.models import VoiceSettings
from apps.projects.models import Project
from core.runtime_config import BASE_DIR, load_config
from apps.projects.services import PROJECTS_DIR, get_project
from apps.scripts.services import get_script
from workspace.orm_utils import model_record, utc_now


MODELS_DIR = BASE_DIR / "models" / "piper"
MIN_LENGTH_SCALE = 0.5
MAX_LENGTH_SCALE = 2.0
MAX_AUDIO_SECONDS = 60 * 60


def list_voice_models(models_dir: Path | str = MODELS_DIR) -> list[Path]:
    """Return local Piper model files with adjacent configuration JSON files."""
    root = Path(models_dir)
    if not root.exists():
        return []
    return sorted(
        (path for path in root.rglob("*.onnx") if path.with_suffix(".onnx.json").is_file()),
        key=lambda path: path.name.casefold(),
    )


def model_stem(model: Path) -> str:
    """Model name without the .onnx suffix, for display and matching."""
    return model.stem


def resolve_piper_executable() -> str | None:
    configured = load_config().piper_executable
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        raise FileNotFoundError("PIPER_EXECUTABLE does not point to an existing file.")
    scripts_dir = Path(sys.prefix) / ("Scripts" if os.name == "nt" else "bin")
    executable_name = "piper.exe" if os.name == "nt" else "piper"
    environment_executable = scripts_dir / executable_name
    if environment_executable.is_file():
        return str(environment_executable.resolve())
    return shutil.which("piper")


def save_voice_settings(
    project_id: str,
    model_path: Path | str,
    *,
    length_scale: float = 1.0,
    speaker_id: int | None = None,
) -> None:
    if not MIN_LENGTH_SCALE <= length_scale <= MAX_LENGTH_SCALE:
        raise ValueError("Speech speed must be between 0.5 and 2.0.")
    if speaker_id is not None and speaker_id < 0:
        raise ValueError("Speaker ID cannot be negative.")
    model = Path(model_path).resolve()
    if not model.is_file() or model.suffix.casefold() != ".onnx":
        raise FileNotFoundError("Select an installed Piper .onnx model.")
    if not Project.objects.filter(pk=project_id).exists():
        raise LookupError("Project not found.")
    VoiceSettings.objects.update_or_create(
        project_id=project_id,
        defaults={
            "model_path": str(model),
            "speaker_id": speaker_id,
            "length_scale": length_scale,
            "updated_at": utc_now(),
        },
    )


def get_voice_settings(
    project_id: str,
) -> dict[str, Any] | None:
    settings = VoiceSettings.objects.filter(project_id=project_id).first()
    return model_record(settings) if settings else None


def generate_narration(
    project_id: str,
    kind: str,
    *,
    replace_existing: bool = False,
    projects_dir: Path | str = PROJECTS_DIR,
    executable: str | None = None,
) -> Path:
    project = get_project(project_id)
    if project is None:
        raise LookupError("Project not found.")
    script = get_script(project_id, kind)
    if script is None or not script["approved"]:
        raise ValueError("Approve this script before generating narration.")
    if not script["edited_text"].strip():
        raise ValueError("Script is empty.")

    settings = get_voice_settings(project_id)
    if settings is None:
        raise ValueError("Choose and save a Piper voice model first.")
    model = Path(settings["model_path"])
    if not model.is_file() or not model.with_suffix(".onnx.json").is_file():
        raise FileNotFoundError("The configured Piper model or its JSON config is missing.")
    piper = executable or resolve_piper_executable()
    if not piper:
        raise FileNotFoundError(
            "Piper was not found. Install Piper TTS and configure PIPER_EXECUTABLE."
        )

    project_dir = Path(project["project_dir"]).resolve()
    try:
        project_dir.relative_to(Path(projects_dir).resolve())
    except ValueError as exc:
        raise ValueError("Project audio path is invalid.") from exc
    audio_dir = project_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    output_path = audio_dir / f"{kind}_narration.wav"
    if output_path.exists() and not replace_existing:
        raise FileExistsError(
            f"Narration already exists at {output_path}. Confirm replacement to regenerate."
        )
    temporary_path = audio_dir / f".{kind}_{uuid.uuid4().hex}.tmp.wav"
    command = [
        piper,
        "--model",
        str(model),
        "--output_file",
        str(temporary_path),
        "--length_scale",
        str(settings["length_scale"]),
    ]
    if settings["speaker_id"] is not None:
        command.extend(["--speaker", str(settings["speaker_id"])])

    piper_environment = os.environ.copy()
    piper_environment["PYTHONUTF8"] = "1"
    piper_environment["PYTHONIOENCODING"] = "utf-8"
    try:
        result = subprocess.run(
            command,
            input=script["edited_text"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=piper_environment,
            timeout=MAX_AUDIO_SECONDS,
            check=False,
        )
        if result.returncode != 0:
            detail = result.stderr.strip() or "Piper returned a non-zero exit code."
            raise RuntimeError(f"Narration generation failed: {detail}")
        _validate_wav(temporary_path)
        os.replace(temporary_path, output_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    return output_path


def _validate_wav(path: Path) -> None:
    if not path.is_file() or path.stat().st_size <= 44:
        raise RuntimeError("Piper did not produce a valid WAV audio file.")
    try:
        with wave.open(str(path), "rb") as audio:
            if audio.getnchannels() < 1 or audio.getframerate() < 1 or audio.getnframes() < 1:
                raise RuntimeError("Generated WAV audio has invalid stream properties.")
    except wave.Error as exc:
        raise RuntimeError("Generated narration is not a readable WAV file.") from exc
