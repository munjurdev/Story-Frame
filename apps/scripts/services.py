"""Import, validate, edit, and approve long- and short-form scripts."""

from __future__ import annotations

from typing import Any

from django.db import transaction

from apps.projects.models import Project
from apps.scripts.models import Script
from workspace.orm_utils import model_record, utc_now
from apps.projects.services import get_project, update_project


SCRIPT_KINDS = ("long", "short")
MAX_SCRIPT_CHARACTERS = 100_000
TARGET_WORDS = {"long": (650, 1_200), "short": (100, 160)}
WORDS_PER_MINUTE = {"long": 145, "short": 155}


def validate_script(text: str, *, kind: str, title: str) -> dict[str, Any]:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Script type must be 'long' or 'short'.")

    content = text.strip()
    errors: list[str] = []
    warnings: list[str] = []
    if not title.strip():
        errors.append("Project title is missing.")
    if not content:
        errors.append("Script is empty.")
    if len(content) > MAX_SCRIPT_CHARACTERS:
        errors.append("Script exceeds the 100,000 character limit.")
    if any(ord(character) < 32 and character not in "\n\r\t" for character in content):
        errors.append("Script contains unsupported control characters.")

    word_count = sum(
        any(character.isalnum() for character in word)
        for word in content.split()
    )
    minimum, maximum = TARGET_WORDS[kind]
    if content and word_count < minimum:
        warnings.append(
            f"Script is shorter than the suggested {minimum}-word target for this format."
        )
    if word_count > maximum:
        warnings.append(
            f"Script is longer than the suggested {maximum}-word target for this format."
        )
    estimated_seconds = round(word_count / WORDS_PER_MINUTE[kind] * 60)

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "word_count": word_count,
        "estimated_seconds": estimated_seconds,
    }


def get_script(project_id: str, kind: str) -> dict[str, Any] | None:
    if kind not in SCRIPT_KINDS:
        raise ValueError("Script type must be 'long' or 'short'.")
    script = Script.objects.filter(project_id=project_id, kind=kind).first()
    return model_record(script) if script else None


def save_script(
    project_id: str,
    kind: str,
    text: str,
    *,
    replace_original: bool = False,
) -> dict[str, Any]:
    """Save a manual edit while retaining the imported original by default."""
    if kind not in SCRIPT_KINDS:
        raise ValueError("Script type must be 'long' or 'short'.")
    if len(text) > MAX_SCRIPT_CHARACTERS:
        raise ValueError("Script exceeds the 100,000 character limit.")
    if not Project.objects.filter(pk=project_id).exists():
        raise LookupError("Project not found.")

    timestamp = utc_now()
    with transaction.atomic():
        script, created = Script.objects.get_or_create(
            project_id=project_id,
            kind=kind,
            defaults={
                "original_text": text,
                "edited_text": text,
                "approved": False,
                "created_at": timestamp,
                "updated_at": timestamp,
            },
        )
        if not created:
            if replace_original:
                script.original_text = text
            script.edited_text = text
            script.approved = False
            script.updated_at = timestamp
            script.save(
                update_fields=("original_text", "edited_text", "approved", "updated_at")
            )
    saved = get_script(project_id, kind)
    if saved is None:
        raise RuntimeError("Saved script could not be retrieved.")
    return saved


def approve_script(project_id: str, kind: str) -> dict[str, Any]:
    script = get_script(project_id, kind)
    if script is None:
        raise LookupError("Save the script before approving it.")
    project = get_project(project_id)
    if project is None:
        raise LookupError("Project not found.")
    result = validate_script(script["edited_text"], kind=kind, title=project["title"])
    if not result["valid"]:
        raise ValueError("Cannot approve script: " + " ".join(result["errors"]))

    with transaction.atomic():
        Script.objects.filter(project_id=project_id, kind=kind).update(
            approved=True,
            updated_at=utc_now(),
        )
        scripts = list(Script.objects.filter(project_id=project_id))
        if len(scripts) == len(SCRIPT_KINDS) and all(item.approved for item in scripts):
            update_project(
                project_id,
                title=project["title"],
                category=project["category"],
                topic=project["topic"],
                status="Script Approved",
            )
    approved = get_script(project_id, kind)
    if approved is None:
        raise RuntimeError("Approved script could not be retrieved.")
    return approved
