"""Project page actions, including the one-command auto-build pipeline."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.narration.services import list_voice_models, model_stem
from apps.projects.services import (
    create_project,
    delete_project,
    duplicate_project,
    update_project,
)

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TOOL = ROOT / "tools" / "make_project.py"
LOG_PATH = ROOT / "logs" / "auto-build.log"


def _project_create_kwargs(request: Any) -> dict[str, Any]:
    return {
        "title": request.POST.get("title", ""),
        "category": request.POST.get("category", ""),
        "topic": request.POST.get("topic", ""),
    }


def auto_build(request) -> str:
    """Run the full film pipeline for the values in the create form.

    The pipeline runs as its own process (tools/make_project.py) because it owns
    its Django setup and otherwise would block this worker through a render.
    """
    command = [
        sys.executable,
        str(TOOL),
        "--title",
        request.POST.get("title", ""),
        "--category",
        request.POST.get("category", ""),
        "--topic",
        request.POST.get("topic", ""),
        "--kind",
        request.POST.get("kind", "long"),
        "--resolution",
        request.POST.get("resolution", "1080p"),
        "--preset",
        request.POST.get("preset", "High Quality"),
    ]
    voice = (request.POST.get("voice") or "").strip()
    if voice:
        command.extend(["--voice", voice])

    # An optional pasted script overrides the built-in template story.
    # It is passed through a temp file rather than argv so that very long
    # scripts and any special characters survive the round trip intact.
    pasted_script = (request.POST.get("script") or "").strip()
    if pasted_script:
        script_path = LOG_PATH.with_suffix(".script.txt")
        script_path.parent.mkdir(parents=True, exist_ok=True)
        script_path.write_text(pasted_script, encoding="utf-8")
        command.extend(["--script-file", str(script_path)])

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=int(settings.AUTO_BUILD_TIMEOUT_SECONDS),
            check=False,
            env=os.environ.copy(),
        )
    except subprocess.TimeoutExpired:
        return (
            "Auto-build timed out after "
            f"{settings.AUTO_BUILD_TIMEOUT_SECONDS}s. See {LOG_PATH.name}."
        )

    with LOG_PATH.open("w", encoding="utf-8") as log:
        log.write(result.stdout)
        if result.stderr:
            log.write("\n--- stderr ---\n" + result.stderr)

    if result.returncode != 0:
        tail = (result.stdout + result.stderr).strip().splitlines()[-6:]
        return (
            "Auto-build failed. See logs/auto-build.log for the full output.\n"
            + " | ".join(tail)
        )

    # The pasted script is a build input, not a file the user needs to keep.
    LOG_PATH.with_suffix(".script.txt").unlink(missing_ok=True)

    summary = [line.strip() for line in result.stdout.splitlines() if line.startswith("  ")]
    return "Auto-build finished.\n" + "\n".join(summary[-12:])


def handle_post(request, project_id, kind):
    action = request.POST.get("action", "")
    if action == "create_project":
        if request.POST.get("auto_build") == "on":
            return auto_build(request)
        project = create_project(**_project_create_kwargs(request))
        return f"Created {project['title']}."
    target_id = request.POST.get("target_project_id", "")
    if action == "update_project":
        update_project(
            target_id,
            title=request.POST.get("title", ""),
            category=request.POST.get("category", ""),
            topic=request.POST.get("topic", ""),
            status=request.POST.get("status", ""),
        )
        return "Project updated."
    if action == "duplicate_project":
        project = duplicate_project(target_id)
        return f"Duplicated project as {project['title']}."
    if action == "delete_project":
        if request.POST.get("confirmed") != "on":
            raise ValueError("Confirm that you want to delete the project record.")
        delete_project(target_id)
        return "Project record deleted; project files were preserved."
    return None


def build_context(request, selected_project, kind, page):
    # The web form sends the stem (without ".onnx") so it matches the
    # pipeline's voice lookup, which accepts the stem or the full file name.
    return {"voice_models": [model_stem(m) for m in list_voice_models()]}
