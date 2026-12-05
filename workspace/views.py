from __future__ import annotations

import mimetypes
import shutil
from pathlib import Path
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib import messages
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse

from apps.media_library.application import build_context as media_context
from apps.media_library.application import handle_post as media_action
from apps.narration.application import build_context as narration_context
from apps.narration.application import handle_post as narration_action
from apps.projects.application import build_context as projects_context
from apps.projects.builds import STAGE_LABELS as BUILD_STAGE_LABELS
from apps.projects.application import handle_post as projects_action
from apps.publishing.application import build_context as publishing_context
from apps.publishing.application import handle_post as publishing_action
from apps.rendering.application import build_context as rendering_context
from apps.rendering.application import handle_post as rendering_action
from apps.scenes.application import build_context as scenes_context
from apps.scenes.application import handle_post as scenes_action
from apps.scripts.application import build_context as scripts_context
from apps.scripts.application import handle_post as scripts_action
from core.runtime_config import BASE_DIR, load_config
from workspace.uploads import temporary_upload
from workspace.backups import BACKUP_DIR, backup_database, restore_database
from apps.media_library.services import MEDIA_DIR, export_asset_manifest, get_asset, list_assets
from apps.projects.services import PROJECT_STATUSES, get_project, list_projects
from apps.scenes.services import list_scenes
from apps.scripts.services import SCRIPT_KINDS
from apps.rendering.subtitle_generator import generate_srt
from apps.rendering.subtitles import get_subtitle_settings
from apps.rendering.renderer import get_render_outputs, list_render_jobs, resolve_executable
from apps.narration.services import resolve_piper_executable
from apps.publishing.uploads import list_upload_history
from apps.rendering.models import VideoOutput

PAGE_TITLES = {
    "overview": "Studio overview",
    "projects": "Projects",
    "scripts": "Script studio",
    "voice": "Voice studio",
    "media": "Media & copyright",
    "scenes": "Scene editor",
    "renderer": "Video renderer",
    "subtitles": "Subtitle studio",
    "thumbnails": "Thumbnail studio",
    "metadata": "YouTube metadata",
    "youtube": "Upload preparation",
    "history": "Render history",
    "settings": "Settings & backups",
}

NAV_SECTIONS = (
    ("Workspace", ("overview", "projects")),
    ("Create", ("scripts", "voice", "scenes")),
    ("Production", ("media", "renderer", "subtitles")),
    ("Publish", ("thumbnails", "metadata", "youtube")),
    ("Manage", ("history", "settings")),
)

PAGE_ROUTE_NAMES = {
    "overview": "workspace:overview",
    "projects": "projects:index",
    "scripts": "scripts:index",
    "voice": "narration:index",
    "media": "media_library:index",
    "scenes": "scenes:index",
    "renderer": "rendering:renderer",
    "subtitles": "rendering:subtitles",
    "thumbnails": "publishing:thumbnails",
    "metadata": "publishing:metadata",
    "youtube": "publishing:youtube",
    "history": "workspace:history",
    "settings": "workspace:settings",
}

PAGE_TEMPLATES = {
    "overview": "workspace/overview.html",
    "projects": "projects/projects.html",
    "scripts": "scripts/scripts.html",
    "voice": "narration/voice.html",
    "media": "media_library/media.html",
    "scenes": "scenes/scenes.html",
    "renderer": "rendering/renderer.html",
    "subtitles": "rendering/subtitles.html",
    "thumbnails": "publishing/thumbnails.html",
    "metadata": "publishing/metadata.html",
    "youtube": "publishing/youtube.html",
    "history": "workspace/history.html",
    "settings": "workspace/settings.html",
}

PROJECT_CATEGORIES = (
    "Unsolved Mysteries",
    "Historical Mysteries",
    "Strange Disappearances",
    "Unexplained Events",
    "Interesting True Stories",
    "Historical Documentaries",
    "Mysterious Places and Civilizations",
)

DOMAIN_ACTIONS = {
    "projects": projects_action,
    "scripts": scripts_action,
    "voice": narration_action,
    "media": media_action,
    "scenes": scenes_action,
    "renderer": rendering_action,
    "subtitles": rendering_action,
    "thumbnails": publishing_action,
    "metadata": publishing_action,
    "youtube": publishing_action,
}

DOMAIN_CONTEXTS = {
    "projects": projects_context,
    "scripts": scripts_context,
    "voice": narration_context,
    "media": media_context,
    "scenes": scenes_context,
    "renderer": rendering_context,
    "subtitles": rendering_context,
    "thumbnails": publishing_context,
    "metadata": publishing_context,
    "youtube": publishing_context,
}


def dashboard(request):
    return redirect(PAGE_ROUTE_NAMES["overview"])


def overview(request):
    return workspace(request, "overview")


def history_page(request):
    return workspace(request, "history")


def settings_page(request):
    return workspace(request, "settings")


def _selected_project(request, projects):
    requested_id = request.POST.get("project_id") or request.GET.get("project_id")
    if requested_id:
        return next((item for item in projects if item["id"] == requested_id), None)
    return projects[0] if projects else None


def _selected_kind(request):
    requested = request.POST.get("kind") or request.GET.get("kind") or "long"
    return requested if requested in SCRIPT_KINDS else "long"


def build_poll(request):
    """Return the running/finished build job as JSON for the live stage panel."""
    from django.http import JsonResponse

    from apps.projects.builds import get_job, summary_for_template

    job_id = request.GET.get("build_job", "").strip()
    job = get_job(job_id) if job_id else None
    if job is None:
        return JsonResponse({"found": False})
    return JsonResponse({"found": True, "job": summary_for_template(job)})


def _handle_core_action(request):
    action = request.POST.get("action", "")
    if action == "create_backup":
        backup = backup_database()
        return f"Database backup created: {backup.name}."
    if action == "restore_database":
        upload = request.FILES.get("backup_file")
        if upload is None:
            raise ValueError("Choose a StoryFrame backup to restore.")
        if request.POST.get("confirmed") != "on":
            raise ValueError("Confirm the database restore operation.")
        temporary_path = temporary_upload(upload, ".sqlite3")
        try:
            preserved = restore_database(temporary_path, confirmed=True)
        finally:
            temporary_path.unlink(missing_ok=True)
        return (
            "Database restored. Restart the dashboard to reload records. "
            f"Previous database backup: {preserved.name if preserved else 'none existed'}."
        )
    raise ValueError("This action is not available on the selected page.")


def _handle_post(request, page, project_id, kind):
    if page == "settings":
        return _handle_core_action(request)
    handler = DOMAIN_ACTIONS.get(page)
    if handler:
        result = handler(request, project_id, kind)
        if result is not None:
            return result
    raise ValueError("This action is not available on the selected page.")


def _runtime_status(command, configured):
    try:
        return resolve_executable(command, configured)
    except FileNotFoundError:
        return "Not installed or configured path is invalid"


def _core_context(request, page, selected_project, projects):
    project_id = selected_project["id"] if selected_project else ""
    if page == "overview":
        return {
            "render_jobs": list_render_jobs()[:6],
            "uploads": list_upload_history()[:5],
            "projects_count": len(projects),
            "assets_count": len(list_assets()),
        }
    if page == "history":
        return {
            "render_jobs": list_render_jobs(),
            "upload_history": list_upload_history(),
        }
    if page == "settings":
        config = load_config()
        try:
            piper_status = resolve_piper_executable() or "Not installed"
        except FileNotFoundError:
            piper_status = "Configured path is invalid"
        return {
            "config": config,
            "ffmpeg_status": _runtime_status("ffmpeg", config.ffmpeg_executable),
            "ffprobe_status": _runtime_status("ffprobe", config.ffprobe_executable),
            "piper_status": piper_status,
            "free_space_gb": shutil.disk_usage(BASE_DIR).free / (1024**3),
            "database_path": settings.DATABASES["default"]["NAME"],
            "backup_dir": BACKUP_DIR,
            "backups": sorted(BACKUP_DIR.glob("*.sqlite3"), reverse=True)
            if BACKUP_DIR.is_dir()
            else [],
        }
    return {}


def _page_context(request, page, selected_project, kind, projects):
    project_id = selected_project["id"] if selected_project else ""
    nav_links = [
        {"page": "overview", "title": "Studio overview", "icon": "M3 12l9-9 9 9M5 10v10h14V10M9 20v-6h6v6", "url": reverse(PAGE_ROUTE_NAMES["overview"])},
        {"page": "projects", "title": "Projects", "icon": "M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V7z", "url": reverse(PAGE_ROUTE_NAMES["projects"])},
        {"page": "scripts", "title": "Script studio", "icon": "M4 5h16v14H8l-4 4V5z", "url": reverse(PAGE_ROUTE_NAMES["scripts"])},
        {"page": "voice", "title": "Voice studio", "icon": "M12 3a3 3 0 013 3v6a3 3 0 01-6 0V6a3 3 0 013-3zM5 11a7 7 0 0014 0M12 18v3", "url": reverse(PAGE_ROUTE_NAMES["voice"])},
        {"page": "media", "title": "Media & copyright", "icon": "M4 5h16v14H4zM4 15l4-4 3 3 3-4 4 4", "url": reverse(PAGE_ROUTE_NAMES["media"])},
        {"page": "scenes", "title": "Scene editor", "icon": "M4 4h16v16H4zM4 12h16M12 4v16", "url": reverse(PAGE_ROUTE_NAMES["scenes"])},
        {"page": "renderer", "title": "Video renderer", "icon": "M4 12a8 8 0 1016 0M12 8v4l3 2", "url": reverse(PAGE_ROUTE_NAMES["renderer"])},
        {"page": "subtitles", "title": "Subtitle studio", "icon": "M4 5h16v14H4zM8 12h8M8 16h5", "url": reverse(PAGE_ROUTE_NAMES["subtitles"])},
        {"page": "thumbnails", "title": "Thumbnail studio", "icon": "M4 4h16v16H4zM4 15l5-5 4 4 3-3 4 4", "url": reverse(PAGE_ROUTE_NAMES["thumbnails"])},
        {"page": "metadata", "title": "YouTube metadata", "icon": "M4 6h16M4 12h16M4 18h10", "url": reverse(PAGE_ROUTE_NAMES["metadata"])},
        {"page": "youtube", "title": "Upload preparation", "icon": "M3 6h18v12H3zM10 10l5 2-5 2v-4z", "url": reverse(PAGE_ROUTE_NAMES["youtube"])},
        {"page": "history", "title": "Render history", "icon": "M12 8v4l3 2M12 4a8 8 0 100 16 8 8 0 000-16z", "url": reverse(PAGE_ROUTE_NAMES["history"])},
        {"page": "settings", "title": "Settings & backups", "icon": "M12 15a3 3 0 100-6 3 3 0 000 6zM19 12a7 7 0 00-1.4-3.6l2-1.6-2-3.4-2.4 1a7 7 0 00-3.2-3.6L12 1h-2l-.4 2.4A7 7 0 007 3.4l-2.4-1-2 3.4 2 1.6A7 7 0 005 12a7 7 0 001.4 3.6l-2 1.6 2 3.4 2.4-1a7 7 0 003.2 3.6L12 23h2l.4-2.4a7 7 0 003.6-1.4l2.4 1 2-3.4-2-1.6A7 7 0 0019 12z", "url": reverse(PAGE_ROUTE_NAMES["settings"])},
    ]
    links_by_page = {link["page"]: link for link in nav_links}
    context = {
        "page": page,
        "page_title": PAGE_TITLES[page],
        "page_url": reverse(PAGE_ROUTE_NAMES[page]),
        "nav_sections": [
            {
                "title": section_title,
                "links": [links_by_page[nav_page] for nav_page in section_pages],
            }
            for section_title, section_pages in NAV_SECTIONS
        ],
        "projects": projects,
        "selected_project": selected_project,
        "project_id": project_id,
        "kind": kind,
        "kinds": SCRIPT_KINDS,
        "project_statuses": PROJECT_STATUSES,
        "project_categories": PROJECT_CATEGORIES,
        "build_stages": BUILD_STAGE_LABELS.items(),
    }
    if page in DOMAIN_CONTEXTS:
        context.update(DOMAIN_CONTEXTS[page](request, selected_project, kind, page))
    else:
        context.update(_core_context(request, page, selected_project, projects))
        if page == "history":
            context["render_outputs"] = (
                get_render_outputs(project_id)
                if selected_project
                else []
            )
    return context


def workspace(request, page):
    if page not in PAGE_TITLES:
        raise Http404("Unknown StoryFrame page.")
    projects = list_projects()
    selected_project = _selected_project(request, projects)
    kind = _selected_kind(request)
    project_id = selected_project["id"] if selected_project else ""
    if request.method == "POST":
        try:
            success_message = _handle_post(request, page, project_id, kind)
        except (
            FileNotFoundError,
            FileExistsError,
            LookupError,
            OSError,
            RuntimeError,
            ValueError,
            requests.RequestException,
        ) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, success_message)
        query = urlencode(
            {
                key: value
                for key, value in {"project_id": project_id, "kind": kind}.items()
                if value
            }
        )
        return redirect(f"{reverse(PAGE_ROUTE_NAMES[page])}?{query}")
    context = _page_context(request, page, selected_project, kind, projects)
    return render(request, PAGE_TEMPLATES[page], context)


def _file_response(path, *, attachment=False, filename=None):
    file_path = Path(path)
    content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    return FileResponse(
        file_path.open("rb"),
        content_type=content_type,
        as_attachment=attachment,
        filename=filename or file_path.name,
    )


def _within(path, root):
    resolved_path = Path(path).resolve()
    try:
        resolved_path.relative_to(Path(root).resolve())
    except ValueError as exc:
        raise Http404("Requested file is outside the managed StoryFrame folder.") from exc
    if not resolved_path.is_file():
        raise Http404("Requested file does not exist.")
    return resolved_path


def asset_preview(request, asset_id):
    asset = get_asset(str(asset_id))
    if asset is None:
        raise Http404("Media asset not found.")
    return _file_response(_within(asset["file_path"], MEDIA_DIR))


def narration_preview(request, project_id, kind):
    if kind not in SCRIPT_KINDS:
        raise Http404("Narration format not found.")
    project = get_project(str(project_id))
    if project is None:
        raise Http404("Project not found.")
    audio_root = Path(project["project_dir"]) / "audio"
    path = _within(audio_root / f"{kind}_narration.wav", audio_root)
    return _file_response(path)


def output_preview(request, output_id):
    row = (
        VideoOutput.objects.filter(pk=str(output_id))
        .values("project_id", "file_path")
        .first()
    )
    if row is None:
        raise Http404("Rendered output not found.")
    project = get_project(row["project_id"])
    if project is None:
        raise Http404("Project not found.")
    path = _within(row["file_path"], Path(project["project_dir"]) / "output")
    return _file_response(path)


def thumbnail_preview(request, project_id, filename):
    if Path(filename).name != filename:
        raise Http404("Thumbnail not found.")
    project = get_project(str(project_id))
    if project is None:
        raise Http404("Project not found.")
    thumbnail_root = Path(project["project_dir"]) / "thumbnails"
    path = _within(thumbnail_root / filename, thumbnail_root)
    if path.suffix.casefold() not in {".jpg", ".jpeg", ".png"}:
        raise Http404("Thumbnail not found.")
    return _file_response(path)


def download_manifest(request, project_id, format):
    if format not in {"json", "csv"}:
        raise Http404("Manifest format not found.")
    try:
        manifest = export_asset_manifest(str(project_id), format=format)
    except LookupError as exc:
        raise Http404("Project not found.") from exc
    content_type = "application/json" if format == "json" else "text/csv"
    response = HttpResponse(manifest, content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="storyframe-assets.{format}"'
    return response


def download_subtitles(request, project_id, kind):
    if kind not in SCRIPT_KINDS:
        raise Http404("Subtitle format not found.")
    scenes = list_scenes(str(project_id), kind)
    if not scenes:
        raise Http404("No scenes are available for this subtitle file.")
    saved = get_subtitle_settings(str(project_id), kind)
    subtitle_text = saved["edited_srt"] if saved else generate_srt(scenes)
    response = HttpResponse(subtitle_text, content_type="application/x-subrip; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{kind}_subtitles.srt"'
    return response
