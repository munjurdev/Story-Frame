import sqlite3
from datetime import datetime, timezone as datetime_timezone
from pathlib import Path

from django.conf import settings
from django.db import migrations


TABLE_MODELS = (
    ("projects", "projects", "Project", ("created_at", "updated_at")),
    ("media_assets", "media_library", "MediaAsset", ("imported_at",)),
    ("asset_licenses", "media_library", "AssetLicense", ()),
    ("project_assets", "media_library", "ProjectAsset", ("added_at",)),
    ("scripts", "scripts", "Script", ("created_at", "updated_at")),
    ("voice_settings", "narration", "VoiceSettings", ("updated_at",)),
    ("scenes", "scenes", "Scene", ("created_at",)),
    ("audio_settings", "rendering", "AudioSettings", ("updated_at",)),
    (
        "render_jobs",
        "rendering",
        "RenderJob",
        ("created_at", "completed_at"),
    ),
    ("video_outputs", "rendering", "VideoOutput", ("created_at",)),
    (
        "video_metadata",
        "publishing",
        "VideoMetadata",
        ("updated_at",),
    ),
    (
        "subtitle_settings",
        "rendering",
        "SubtitleSettings",
        ("updated_at",),
    ),
    (
        "upload_history",
        "publishing",
        "UploadHistory",
        ("created_at", "completed_at"),
    ),
)


def _parse_datetime(value):
    if value is None or isinstance(value, datetime):
        return value
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime_timezone.utc)
    return parsed


def _copy_table(source, apps, database_alias, table, app_label, model_name, datetime_fields):
    tables = {
        row[0]
        for row in source.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    if table not in tables:
        return

    model = apps.get_model(app_label, model_name)
    rows = source.execute(f'SELECT * FROM "{table}"').fetchall()
    objects = []
    for row in rows:
        values = dict(row)
        for field in datetime_fields:
            if field in values:
                values[field] = _parse_datetime(values[field])
        objects.append(model(**values))
    if objects:
        model.objects.using(database_alias).bulk_create(objects, batch_size=500)


def import_legacy_data(apps, schema_editor):
    configured_target = Path(settings.DATABASES["default"]["NAME"]).resolve()
    actual_target = Path(schema_editor.connection.settings_dict["NAME"]).resolve()
    if actual_target != configured_target:
        return

    source_path = Path(settings.BASE_DIR) / "mystery_studio.db"
    if not source_path.is_file():
        return

    source = sqlite3.connect(
        f"file:{source_path.as_posix()}?mode=ro",
        uri=True,
    )
    source.row_factory = sqlite3.Row
    database_alias = schema_editor.connection.alias
    try:
        for table, app_label, model_name, datetime_fields in TABLE_MODELS:
            _copy_table(
                source,
                apps,
                database_alias,
                table,
                app_label,
                model_name,
                datetime_fields,
            )

        source_tables = {
            row[0]
            for row in source.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if "metadata" in source_tables:
            legacy_metadata = source.execute("SELECT * FROM metadata").fetchall()
            video_metadata = apps.get_model("publishing", "VideoMetadata")
            alias = database_alias
            existing_long_metadata = set(
                video_metadata.objects.using(alias)
                .filter(kind="long")
                .values_list("project_id", flat=True)
            )
            fallback_rows = []
            for row in legacy_metadata:
                if row["project_id"] in existing_long_metadata:
                    continue
                values = dict(row)
                values["kind"] = "long"
                values["thumbnail_path"] = ""
                values["updated_at"] = _parse_datetime(values["updated_at"])
                fallback_rows.append(video_metadata(**values))
            if fallback_rows:
                video_metadata.objects.using(alias).bulk_create(fallback_rows)
    finally:
        source.close()


class Migration(migrations.Migration):
    dependencies = [
        ("media_library", "0001_initial"),
        ("narration", "0001_initial"),
        ("projects", "0001_initial"),
        ("publishing", "0001_initial"),
        ("rendering", "0001_initial"),
        ("scenes", "0001_initial"),
        ("scripts", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(import_legacy_data, migrations.RunPython.noop),
    ]
