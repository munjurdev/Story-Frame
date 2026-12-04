from pathlib import Path

from apps.media_library.services import list_project_assets
from apps.publishing.metadata import (
    YOUTUBE_CATEGORIES,
    get_metadata,
    save_metadata,
)
from apps.publishing.thumbnails import generate_thumbnail
from apps.rendering.renderer import get_render_outputs
from apps.publishing.uploads import PRIVACY_STATUSES, list_upload_history, prepare_manual_upload


def handle_post(request, project_id, kind):
    action = request.POST.get("action", "")
    if action == "generate_thumbnail":
        path = generate_thumbnail(
            project_id,
            request.POST.get("title", ""),
            background_asset_id=request.POST.get("background_asset_id") or None,
        )
        return f"Thumbnail generated: {path.name}."
    if action == "save_metadata":
        save_metadata(
            project_id,
            kind,
            video_title=request.POST.get("video_title", ""),
            description=request.POST.get("description", ""),
            tags=request.POST.get("tags", ""),
            hashtags=request.POST.get("hashtags", ""),
            category=request.POST.get("category", ""),
            source_references=request.POST.get("source_references", ""),
            thumbnail_path=request.POST.get("thumbnail_path", ""),
        )
        return "Video metadata saved."
    if action == "prepare_upload":
        result = prepare_manual_upload(
            project_id,
            request.POST.get("video_output_id", ""),
            request.POST.get("privacy_status", "private"),
            confirmed=request.POST.get("confirmed") == "on",
        )
        return f"Manual upload checklist prepared for {result['video_title']}."
    return None


def build_context(request, selected_project, kind, page):
    if not selected_project:
        return {}
    project_id = selected_project["id"]
    if page == "thumbnails":
        thumbnail_dir = Path(selected_project["project_dir"]) / "thumbnails"
        thumbnails = (
            sorted(thumbnail_dir.glob("*.jpg"), reverse=True)
            if thumbnail_dir.is_dir()
            else []
        )
        return {
            "metadata": get_metadata(project_id, kind),
            "image_assets": [
                item
                for item in list_project_assets(project_id)
                if item["asset_type"] == "image"
            ],
            "thumbnails": thumbnails,
        }
    if page == "metadata":
        metadata = get_metadata(project_id, kind)
        thumbnail_dir = Path(selected_project["project_dir"]) / "thumbnails"
        thumbnails = (
            sorted(thumbnail_dir.glob("*.jpg"), reverse=True)
            if thumbnail_dir.is_dir()
            else []
        )
        thumbnail_filename = ""
        if metadata and metadata["thumbnail_path"]:
            saved_thumbnail = Path(metadata["thumbnail_path"]).resolve()
            try:
                thumbnail_filename = saved_thumbnail.relative_to(
                    thumbnail_dir.resolve()
                ).name
            except ValueError:
                thumbnail_filename = ""
        return {
            "metadata": metadata,
            "youtube_categories": YOUTUBE_CATEGORIES,
            "thumbnails": thumbnails,
            "thumbnail_filename": thumbnail_filename,
        }
    if page == "youtube":
        return {
            "render_outputs": get_render_outputs(project_id),
            "upload_history": list_upload_history(project_id),
            "privacy_statuses": PRIVACY_STATUSES,
        }
    return {}
