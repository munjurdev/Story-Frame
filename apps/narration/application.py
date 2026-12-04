from pathlib import Path

from django.urls import reverse

from apps.narration.services import (
    MODELS_DIR,
    generate_narration,
    get_voice_settings,
    list_voice_models,
    save_voice_settings,
)


def handle_post(request, project_id, kind):
    action = request.POST.get("action", "")
    if action == "save_voice_settings":
        speaker_value = request.POST.get("speaker_id", "").strip()
        save_voice_settings(
            project_id,
            request.POST.get("model_path", ""),
            length_scale=float(request.POST.get("length_scale", "1")),
            speaker_id=int(speaker_value) if speaker_value else None,
        )
        return "Voice settings saved."
    if action == "generate_narration":
        output = generate_narration(
            project_id,
            kind,
            replace_existing=request.POST.get("confirm_replace") == "on",
        )
        return f"Narration generated: {output.name}."
    return None


def build_context(request, selected_project, kind, page):
    if not selected_project:
        return {}
    project_id = selected_project["id"]
    voice_settings = get_voice_settings(project_id)
    narration_path = Path(selected_project["project_dir"]) / "audio" / f"{kind}_narration.wav"
    return {
        "voice_models": [
            {"path": str(model.resolve()), "name": model.name}
            for model in list_voice_models()
        ],
        "models_dir": MODELS_DIR,
        "voice_settings": voice_settings,
        "narration_exists": narration_path.is_file(),
        "narration_url": reverse(
            "narration-preview", kwargs={"project_id": project_id, "kind": kind}
        ),
    }
