import uuid

from django.db import models


class Scene(models.Model):
    id = models.CharField(max_length=36, primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        related_name="scenes",
    )
    kind = models.CharField(max_length=16)
    scene_number = models.PositiveIntegerField()
    narration_text = models.TextField(default="")
    duration_seconds = models.FloatField(default=0)
    transition = models.CharField(max_length=32, default="cut")
    subtitle_text = models.TextField(default="")
    media_asset = models.ForeignKey(
        "media_library.MediaAsset",
        on_delete=models.SET_NULL,
        db_column="media_asset_id",
        related_name="visual_scenes",
        null=True,
        blank=True,
    )
    music_asset = models.ForeignKey(
        "media_library.MediaAsset",
        on_delete=models.SET_NULL,
        db_column="music_asset_id",
        related_name="music_scenes",
        null=True,
        blank=True,
    )
    music_volume = models.FloatField(default=0.12)
    reviewed = models.BooleanField(default=False)
    animation_plan = models.JSONField(blank=True, default=dict)
    created_at = models.DateTimeField()

    class Meta:
        db_table = "scenes"
        ordering = ("scene_number",)
        constraints = [
            models.UniqueConstraint(
                fields=("project", "kind", "scene_number"),
                name="uniq_scene_project_kind_number",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=("long", "short")),
                name="scene_kind_is_valid",
            ),
        ]
