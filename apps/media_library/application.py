from pathlib import Path

from workspace.uploads import temporary_upload
from apps.media_library.services import (
    LICENSE_CATEGORIES,
    assign_asset_to_project,
    delete_unused_asset,
    download_pexels_video,
    import_media_file,
    list_assets,
    list_project_assets,
    project_asset_report,
    search_pexels_videos,
    update_asset_license,
)
from core.runtime_config import load_config


def handle_post(request, project_id, kind):
    action = request.POST.get("action", "")
    if action == "import_media":
        upload = request.FILES.get("media_file")
        if upload is None:
            raise ValueError("Choose a media file to import.")
        if upload.size > 200 * 1024 * 1024:
            raise ValueError("Media file exceeds the 200 MB web upload limit.")
        temporary_path = temporary_upload(upload, Path(upload.name).suffix)
        try:
            asset = import_media_file(
                temporary_path,
                original_filename=upload.name,
                source_provider=request.POST.get("source_provider", "User supplied"),
                source_url=request.POST.get("source_url", ""),
                creator_name=request.POST.get("creator_name", ""),
                license_category=request.POST.get("license_category", "License Unknown"),
                license_name=request.POST.get("license_name", ""),
                license_url=request.POST.get("license_url", ""),
                attribution_required=request.POST.get("attribution_required") == "on",
                commercial_use_allowed=request.POST.get("commercial_use_allowed") == "on",
                modification_allowed=request.POST.get("modification_allowed") == "on",
                restrictions=request.POST.get("restrictions", ""),
            )
        finally:
            temporary_path.unlink(missing_ok=True)
        if project_id:
            assign_asset_to_project(asset["id"], project_id)
        return f"Imported {asset['file_name']}; license review is still required."
    if action == "assign_asset":
        assign_asset_to_project(request.POST.get("asset_id", ""), project_id)
        return "Asset assigned to the selected project."
    if action == "review_license":
        update_asset_license(
            request.POST.get("asset_id", ""),
            license_category=request.POST.get("license_category", ""),
            license_name=request.POST.get("license_name", ""),
            license_url=request.POST.get("license_url", ""),
            attribution_required=request.POST.get("attribution_required") == "on",
            commercial_use_allowed=request.POST.get("commercial_use_allowed") == "on",
            modification_allowed=request.POST.get("modification_allowed") == "on",
            restrictions=request.POST.get("restrictions", ""),
            reviewed=request.POST.get("reviewed") == "on",
            source_provider=request.POST.get("source_provider", ""),
            source_url=request.POST.get("source_url", ""),
            creator_name=request.POST.get("creator_name", ""),
            review_notes=request.POST.get("review_notes", ""),
        )
        return "License review saved."
    if action == "delete_asset":
        if request.POST.get("confirmed") != "on":
            raise ValueError("Confirm deletion of this unused media asset.")
        delete_unused_asset(request.POST.get("asset_id", ""))
        return "Unused asset deleted."
    if action == "search_pexels":
        videos = search_pexels_videos(
            request.POST.get("query", ""),
            per_page=int(request.POST.get("per_page", "5")),
        )
        request.session["pexels_results"] = videos
        return f"Found {len(videos)} Pexels videos."
    if action == "download_pexels":
        video_id = request.POST.get("video_id", "")
        video = next(
            (
                item
                for item in request.session.get("pexels_results", [])
                if str(item.get("id")) == video_id
            ),
            None,
        )
        if video is None:
            raise LookupError("Search for this Pexels video again before downloading.")
        asset = download_pexels_video(video)
        assign_asset_to_project(asset["id"], project_id)
        return f"Downloaded {asset['file_name']}; review its license before rendering."
    return None


def build_context(request, selected_project, kind, page):
    assets = list_assets()
    project_id = selected_project["id"] if selected_project else ""
    config = load_config()
    return {
        "assets": assets,
        "license_categories": LICENSE_CATEGORIES,
        "asset_report": project_asset_report(project_id) if selected_project else None,
        "pexels_enabled": config.pexels_enabled,
        "pexels_key_configured": bool(config.pexels_api_key),
        "pexels_results": request.session.get("pexels_results", []),
        "project_assets": list_project_assets(project_id) if selected_project else [],
    }
