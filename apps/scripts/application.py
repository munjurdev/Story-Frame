from apps.scripts.services import (
    MAX_SCRIPT_CHARACTERS,
    approve_script,
    get_script,
    save_script,
    validate_script,
)


def handle_post(request, project_id, kind):
    action = request.POST.get("action", "")
    if action == "save_script":
        save_script(project_id, kind, request.POST.get("script_text", ""))
        return "Script draft saved."
    if action == "import_script":
        upload = request.FILES.get("script_file")
        if upload is None:
            raise ValueError("Choose a UTF-8 TXT file to import.")
        if upload.size > MAX_SCRIPT_CHARACTERS:
            raise ValueError("TXT file exceeds the 100,000 character limit.")
        try:
            text = upload.read().decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("TXT file must be encoded as UTF-8.") from exc
        save_script(
            project_id,
            kind,
            text,
            replace_original=request.POST.get("replace_original") == "on",
        )
        return "Imported script saved as a draft."
    if action == "approve_script":
        approve_script(project_id, kind)
        return "Script approved."
    return None


def build_context(request, selected_project, kind, page):
    if not selected_project:
        return {}
    script = get_script(selected_project["id"], kind)
    return {
        "script": script,
        "validation": validate_script(
            script["edited_text"] if script else "",
            kind=kind,
            title=selected_project["title"],
        ),
        "max_script_characters": MAX_SCRIPT_CHARACTERS,
    }
