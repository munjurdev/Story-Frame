"""Local media import, optional Pexels access, and license records."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower
import requests
from PIL import Image, UnidentifiedImageError

from apps.media_library.models import AssetLicense, MediaAsset, ProjectAsset
from apps.projects.models import Project
from apps.rendering.models import AudioSettings
from apps.scenes.models import Scene
from core.runtime_config import BASE_DIR, load_config
from workspace.orm_utils import model_record, normalize_record, utc_now
from apps.projects.services import get_project


MEDIA_DIR = BASE_DIR / "assets" / "imported"
MAX_MEDIA_BYTES = 1_000_000_000
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
LICENSE_CATEGORIES = (
    "Verified Public Domain",
    "Verified Creative Commons",
    "Pexels Licensed",
    "User-Owned Original",
    "Permission Granted",
    "License Unknown",
    "Restricted",
)
PEXELS_LICENSE_URL = "https://www.pexels.com/license/"


def _safe_filename(filename: str) -> str:
    basename = Path(filename.replace("\\", "/")).name
    suffix = Path(basename).suffix.lower()
    stem = Path(basename).stem
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return f"{(safe_stem or 'media')[:80]}{suffix}"


def _validate_media(data: bytes, filename: str) -> str:
    if not data:
        raise ValueError("The uploaded media file is empty.")
    if len(data) > MAX_MEDIA_BYTES:
        raise ValueError("Media file exceeds the 1 GB limit.")
    extension = Path(filename).suffix.lower()
    if extension in IMAGE_EXTENSIONS:
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError("The uploaded image file is invalid.") from exc
        return "image"
    if extension in VIDEO_EXTENSIONS:
        return "video"
    if extension in AUDIO_EXTENSIONS:
        return "audio"
    raise ValueError(
        "Supported types are JPG, PNG, WEBP, MP4, MOV, MKV, WEBM, AVI, MP3, WAV, M4A, AAC, FLAC, and OGG."
    )


def _record_asset(
    *,
    asset_id: str,
    target: Path,
    safe_name: str,
    asset_type: str,
    file_size: int,
    source_provider: str,
    source_url: str,
    creator_name: str,
    license_category: str,
    license_name: str,
    license_url: str,
    attribution_required: bool,
    commercial_use_allowed: bool,
    modification_allowed: bool,
    restrictions: str,
) -> dict[str, Any]:
    timestamp = utc_now()
    with transaction.atomic():
        MediaAsset.objects.create(
            id=asset_id,
            file_name=safe_name,
            file_path=str(target),
            asset_type=asset_type,
            source_provider=source_provider.strip()[:200] or "Unknown",
            source_url=source_url.strip(),
            creator_name=creator_name.strip()[:300],
            license_category=license_category,
            imported_at=timestamp,
            downloaded_at=timestamp.isoformat(timespec="seconds")
            if source_provider == "Pexels"
            else "",
            file_size_bytes=file_size,
        )
        AssetLicense.objects.create(
            asset_id=asset_id,
            license_name=license_name.strip()[:300],
            license_url=license_url.strip()[:2_000],
            attribution_required=attribution_required,
            commercial_use_allowed=commercial_use_allowed,
            modification_allowed=modification_allowed,
            restrictions=restrictions.strip()[:10_000],
        )
    asset = get_asset(asset_id)
    if asset is None:
        raise RuntimeError("Imported asset could not be retrieved.")
    return asset


def import_media_bytes(
    data: bytes,
    filename: str,
    *,
    source_provider: str = "User supplied",
    source_url: str = "",
    creator_name: str = "",
    license_category: str = "License Unknown",
    license_name: str = "",
    license_url: str = "",
    attribution_required: bool = False,
    commercial_use_allowed: bool = False,
    modification_allowed: bool = False,
    restrictions: str = "",
    media_dir: Path | str = MEDIA_DIR,
) -> dict[str, Any]:
    if license_category not in LICENSE_CATEGORIES:
        raise ValueError("Unknown license category.")
    if len(source_url) > 2_000 or len(restrictions) > 10_000:
        raise ValueError("License details exceed the allowed length.")
    asset_type = _validate_media(data, filename)
    safe_name = _safe_filename(filename)
    root = Path(media_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    asset_id = str(uuid.uuid4())
    target = root / f"{asset_id}_{safe_name}"

    try:
        target.write_bytes(data)
        return _record_asset(
            asset_id=asset_id,
            target=target,
            safe_name=safe_name,
            asset_type=asset_type,
            file_size=len(data),
            source_provider=source_provider,
            source_url=source_url,
            creator_name=creator_name,
            license_category=license_category,
            license_name=license_name,
            license_url=license_url,
            attribution_required=attribution_required,
            commercial_use_allowed=commercial_use_allowed,
            modification_allowed=modification_allowed,
            restrictions=restrictions,
        )
    except Exception:
        target.unlink(missing_ok=True)
        raise


def import_media_file(
    source_path: Path | str,
    **license_details: Any,
) -> dict[str, Any]:
    """Import a local file using bounded-memory copying."""
    source = Path(source_path)
    if not source.is_file():
        raise FileNotFoundError("Selected media file does not exist.")
    file_size = source.stat().st_size
    if file_size <= 0 or file_size > MAX_MEDIA_BYTES:
        raise ValueError("Media file must be non-empty and no larger than 1 GB.")
    extension = source.suffix.lower()
    if extension in IMAGE_EXTENSIONS:
        asset_type = "image"
    elif extension in VIDEO_EXTENSIONS:
        asset_type = "video"
    elif extension in AUDIO_EXTENSIONS:
        asset_type = "audio"
    else:
        raise ValueError(
            "Supported types are JPG, PNG, WEBP, MP4, MOV, MKV, WEBM, AVI, MP3, WAV, M4A, AAC, FLAC, and OGG."
        )
    if asset_type == "image":
        try:
            with Image.open(source) as image:
                image.verify()
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError("The uploaded image file is invalid.") from exc

    license_category = license_details.pop("license_category", "License Unknown")
    if license_category not in LICENSE_CATEGORIES:
        raise ValueError("Unknown license category.")
    media_dir = license_details.pop("media_dir", MEDIA_DIR)
    original_filename = license_details.pop("original_filename", source.name)
    if not isinstance(original_filename, str) or not original_filename.strip():
        raise ValueError("Original media filename is required.")
    root = Path(media_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    asset_id = str(uuid.uuid4())
    safe_name = _safe_filename(original_filename)
    target = root / f"{asset_id}_{safe_name}"
    try:
        with source.open("rb") as input_file, target.open("xb") as output_file:
            copied = 0
            while True:
                chunk = input_file.read(1024 * 1024)
                if not chunk:
                    break
                copied += len(chunk)
                if copied > MAX_MEDIA_BYTES:
                    raise ValueError("Media file exceeds the 1 GB limit.")
                output_file.write(chunk)
        return _record_asset(
            asset_id=asset_id,
            target=target,
            safe_name=safe_name,
            asset_type=asset_type,
            file_size=file_size,
            source_provider=license_details.pop("source_provider", "User supplied"),
            source_url=license_details.pop("source_url", ""),
            creator_name=license_details.pop("creator_name", ""),
            license_category=license_category,
            license_name=license_details.pop("license_name", ""),
            license_url=license_details.pop("license_url", ""),
            attribution_required=license_details.pop("attribution_required", False),
            commercial_use_allowed=license_details.pop("commercial_use_allowed", False),
            modification_allowed=license_details.pop("modification_allowed", False),
            restrictions=license_details.pop("restrictions", ""),
        )
    except Exception:
        target.unlink(missing_ok=True)
        raise


_LICENSE_FIELDS = (
    "license_name",
    "license_url",
    "attribution_required",
    "commercial_use_allowed",
    "modification_allowed",
    "restrictions",
    "reviewed",
    "reviewed_at",
    "review_notes",
)


def _asset_record(asset: MediaAsset) -> dict[str, Any]:
    record = model_record(asset)
    try:
        license_record = asset.license_record
    except AssetLicense.DoesNotExist:
        record.update({field: None for field in _LICENSE_FIELDS})
    else:
        record.update(
            {
                field: getattr(license_record, field)
                for field in _LICENSE_FIELDS
            }
        )
        record = normalize_record(record)
    return record


def asset_block_reasons(asset: dict[str, Any]) -> list[str]:
    """Return why an asset cannot clear a scene or a published render.

    The scene editor and the project report share this so they always name the
    same missing evidence and never disagree about what is allowed.
    """
    reasons: list[str] = []
    category = asset["license_category"] or "License Unknown"
    if not (asset["creator_name"] or "").strip():
        reasons.append("Creator is not recorded.")
    if not (asset["license_name"] or "").strip():
        reasons.append("License is not recorded.")
    if not (asset["source_url"] or "").strip() and not (
        asset["review_notes"] or ""
    ).strip():
        reasons.append("Source URL or source review details are missing.")
    if category in {"License Unknown", "Restricted"}:
        reasons.append(f"License category is {category.lower()}.")
    if not asset["reviewed"]:
        reasons.append("License has not been reviewed.")
    if not asset["commercial_use_allowed"]:
        reasons.append("Commercial-use permission is not confirmed.")
    if not asset["modification_allowed"]:
        reasons.append("Modification permission is not confirmed.")
    if category in {
        "Verified Public Domain",
        "Verified Creative Commons",
        "Pexels Licensed",
    } and (
        not asset["license_name"] or not asset["license_url"] or not asset["source_url"]
    ):
        reasons.append("License name, evidence URL, or original source URL is missing.")
    if category == "Permission Granted" and not (
        asset["license_name"] and (asset["license_url"] or asset["review_notes"])
    ):
        reasons.append("Permission evidence details are missing.")
    return reasons


def get_asset(asset_id: str) -> dict[str, Any] | None:
    asset = (
        MediaAsset.objects.select_related("license_record")
        .filter(pk=asset_id)
        .first()
    )
    return _asset_record(asset) if asset else None


def list_assets() -> list[dict[str, Any]]:
    assets = MediaAsset.objects.select_related("license_record").order_by("-imported_at")
    return [_asset_record(asset) for asset in assets]


def list_project_assets(project_id: str) -> list[dict[str, Any]]:
    if get_project(project_id) is None:
        raise LookupError("Project not found.")
    project_assets = (
        ProjectAsset.objects.filter(project_id=project_id)
        .select_related("asset__license_record")
        .order_by(Lower("asset__file_name"))
    )
    return [_asset_record(project_asset.asset) for project_asset in project_assets]


def update_asset_license(
    asset_id: str,
    *,
    license_category: str,
    license_name: str,
    license_url: str,
    attribution_required: bool,
    commercial_use_allowed: bool,
    modification_allowed: bool,
    restrictions: str,
    reviewed: bool,
    source_provider: str | None = None,
    source_url: str | None = None,
    creator_name: str | None = None,
    review_notes: str = "",
) -> dict[str, Any]:
    if license_category not in LICENSE_CATEGORIES:
        raise ValueError("Unknown license category.")
    if source_provider is not None and len(source_provider) > 200:
        raise ValueError("Source details exceed the allowed length.")
    if source_url is not None and len(source_url) > 2_000:
        raise ValueError("Source details exceed the allowed length.")
    if creator_name is not None and len(creator_name) > 300:
        raise ValueError("Creator name exceeds the allowed length.")
    timestamp = utc_now().isoformat(timespec="seconds") if reviewed else ""
    with transaction.atomic():
        asset = MediaAsset.objects.filter(pk=asset_id).first()
        if asset is None:
            raise LookupError("Media asset not found.")
        asset.license_category = license_category
        if source_provider is not None:
            asset.source_provider = source_provider.strip()[:200]
        if source_url is not None:
            asset.source_url = source_url.strip()[:2_000]
        if creator_name is not None:
            asset.creator_name = creator_name.strip()[:300]
        asset.save(
            update_fields=(
                "license_category",
                "source_provider",
                "source_url",
                "creator_name",
            )
        )
        AssetLicense.objects.update_or_create(
            asset=asset,
            defaults={
                "license_name": license_name.strip()[:300],
                "license_url": license_url.strip()[:2_000],
                "attribution_required": attribution_required,
                "commercial_use_allowed": commercial_use_allowed,
                "modification_allowed": modification_allowed,
                "restrictions": restrictions.strip()[:10_000],
                "reviewed": reviewed,
                "reviewed_at": timestamp,
                "review_notes": review_notes.strip()[:10_000],
            },
        )
    asset = get_asset(asset_id)
    if asset is None:
        raise RuntimeError("Updated asset could not be retrieved.")
    return asset


def assign_asset_to_project(
    asset_id: str,
    project_id: str,
) -> None:
    if not MediaAsset.objects.filter(pk=asset_id).exists():
        raise LookupError("Media asset not found.")
    if not Project.objects.filter(pk=project_id).exists():
        raise LookupError("Project not found.")
    ProjectAsset.objects.get_or_create(
        project_id=project_id,
        asset_id=asset_id,
        defaults={"added_at": utc_now()},
    )


def delete_unused_asset(
    asset_id: str,
    *,
    media_dir: Path | str = MEDIA_DIR,
) -> None:
    """Delete an asset only when no project, scene, or music setting references it."""
    asset = get_asset(asset_id)
    if asset is None:
        raise LookupError("Media asset not found.")
    file_path = Path(asset["file_path"]).resolve()
    try:
        file_path.relative_to(Path(media_dir).resolve())
    except ValueError as exc:
        raise ValueError("Asset file path is outside the managed media folder.") from exc

    tombstone = file_path.with_name(f".{file_path.name}.{uuid.uuid4().hex}.deleting")
    try:
        with transaction.atomic():
            used = (
                ProjectAsset.objects.filter(asset_id=asset_id).exists()
                or Scene.objects.filter(
                    Q(media_asset_id=asset_id) | Q(music_asset_id=asset_id)
                ).exists()
                or AudioSettings.objects.filter(music_asset_id=asset_id).exists()
            )
            if used:
                raise ValueError(
                    "Asset is assigned to a project or scene and cannot be deleted."
                )
            if not file_path.is_file():
                raise FileNotFoundError("Managed asset file is missing.")
            os.replace(file_path, tombstone)
            MediaAsset.objects.filter(pk=asset_id).delete()
    except Exception:
        if tombstone.is_file() and not file_path.exists():
            os.replace(tombstone, file_path)
        raise
    tombstone.unlink()


def project_asset_report(
    project_id: str,
) -> dict[str, Any]:
    if get_project(project_id) is None:
        raise LookupError("Project not found.")
    assets = list_project_assets(project_id)
    blocked_reasons: dict[str, list[str]] = {}
    for asset in assets:
        reasons = asset_block_reasons(asset)
        if reasons:
            blocked_reasons[asset["id"]] = reasons
    missing_attribution = [
        asset["id"]
        for asset in assets
        if asset["attribution_required"]
        and (not asset["creator_name"] or not asset["source_url"])
    ]
    return {
        "project_id": project_id,
        "assets": assets,
        "blocked_asset_ids": list(blocked_reasons),
        "blocked_reasons": blocked_reasons,
        "missing_attribution_asset_ids": missing_attribution,
        "approved_render_allowed": not blocked_reasons and not missing_attribution,
    }


def scene_visual_block_reasons(project_id: str) -> dict[str, dict[str, list[str]]]:
    """Map each scene id to why its assigned visual cannot clear a render.

    Scenes without a usable visual are included with their reasons so the editor
    can name the problem per scene. Library assets that no scene uses never
    appear here, so one stale review cannot block the whole film.
    """
    from apps.scenes.services import SCRIPT_KINDS, list_scenes

    reasons_by_scene: dict[str, dict[str, list[str]]] = {}
    scenes = [
        scene
        for scene_kind in SCRIPT_KINDS
        for scene in list_scenes(project_id, scene_kind)
    ]
    for scene in scenes:
        if not scene.get("media_asset_id"):
            reasons_by_scene[scene["id"]] = {"reasons": ["No visual assigned."]}
            continue
        asset = get_asset(scene["media_asset_id"])
        if asset is None:
            reasons_by_scene[scene["id"]] = {
                "reasons": ["Assigned media asset no longer exists."]
            }
            continue
        reasons = asset_block_reasons(asset)
        if not Path(asset["file_path"]).is_file():
            reasons.append("Managed media file is missing.")
        reasons_by_scene[scene["id"]] = {"reasons": reasons}
    return reasons_by_scene


def export_asset_manifest(
    project_id: str,
    *,
    format: str = "json",
) -> str:
    report = project_asset_report(project_id)
    rows = report["assets"]
    if format == "json":
        return json.dumps(report, indent=2, ensure_ascii=False)
    if format == "csv":
        if not rows:
            return ""
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        return output.getvalue()
    raise ValueError("Manifest format must be 'json' or 'csv'.")


def search_pexels_videos(query: str, *, per_page: int = 10) -> list[dict[str, Any]]:
    config = load_config()
    if not config.pexels_enabled:
        raise RuntimeError(
            "Pexels integration is disabled. Enable it explicitly in .env to use it."
        )
    api_key = config.pexels_api_key
    if not api_key:
        raise RuntimeError("Configure PEXELS_API_KEY in .env to search Pexels.")
    clean_query = query.strip()
    if not clean_query:
        raise ValueError("Enter search keywords.")
    if not 1 <= per_page <= 15:
        raise ValueError("Pexels search page size must be between 1 and 15.")
    response = requests.get(
        "https://api.pexels.com/videos/search",
        headers={"Authorization": api_key},
        params={"query": clean_query[:200], "per_page": per_page},
        timeout=(5, 30),
    )
    response.raise_for_status()
    payload = response.json()
    videos = payload.get("videos")
    if not isinstance(videos, list):
        raise RuntimeError("Pexels returned an unexpected video search response.")
    return videos


def download_pexels_video(
    video: dict[str, Any],
    *,
    media_dir: Path | str = MEDIA_DIR,
) -> dict[str, Any]:
    if not load_config().pexels_enabled:
        raise RuntimeError(
            "Pexels integration is disabled. Enable it explicitly in .env to use it."
        )
    video_id = video.get("id")
    page_url = video.get("url")
    creator = video.get("user", {}).get("name", "")
    files = video.get("video_files", [])
    if not isinstance(video_id, int) or not isinstance(page_url, str) or not page_url.startswith(
        "https://www.pexels.com/video/"
    ):
        raise ValueError("Pexels video record is invalid.")
    candidates = [
        entry
        for entry in files
        if isinstance(entry, dict)
        and isinstance(entry.get("link"), str)
        and entry["link"].startswith("https://videos.pexels.com/")
        and entry.get("file_type") == "video/mp4"
    ]
    if not candidates:
        raise ValueError("Pexels did not provide an MP4 download for this video.")
    chosen = sorted(candidates, key=lambda item: (item.get("width", 0), item.get("height", 0)))[0]
    response = requests.get(chosen["link"], stream=True, timeout=(5, 60))
    response.raise_for_status()
    filename = f"pexels_{video_id}.mp4"
    media_dir_path = Path(media_dir).resolve()
    media_dir_path.mkdir(parents=True, exist_ok=True)
    asset_id = str(uuid.uuid4())
    safe_name = _safe_filename(filename)
    target = media_dir_path / f"{asset_id}_{safe_name}"
    file_size = 0
    try:
        with target.open("xb") as output_file:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    file_size += len(chunk)
                    if file_size > MAX_MEDIA_BYTES:
                        raise ValueError("Pexels video exceeds the 1 GB download limit.")
                    output_file.write(chunk)
        if file_size == 0:
            raise ValueError("Pexels returned an empty video.")
        return _record_asset(
            asset_id=asset_id,
            target=target,
            safe_name=safe_name,
            asset_type="video",
            file_size=file_size,
            source_provider="Pexels",
            source_url=page_url,
            creator_name=str(creator)[:300],
            license_category="Pexels Licensed",
            license_name="Pexels License",
            license_url=PEXELS_LICENSE_URL,
            attribution_required=False,
            commercial_use_allowed=False,
            modification_allowed=False,
            restrictions="Review current Pexels license and asset-specific restrictions before use.",
        )
    except Exception:
        target.unlink(missing_ok=True)
        raise
