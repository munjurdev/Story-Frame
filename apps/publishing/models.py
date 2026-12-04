import uuid

from django.db import models


class VideoMetadata(models.Model):
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        related_name="video_metadata",
    )
    kind = models.CharField(max_length=16)
    video_title = models.TextField(default="")
    description = models.TextField(default="")
    tags = models.TextField(default="")
    hashtags = models.TextField(default="")
    category = models.TextField(default="")
    source_references = models.TextField(default="")
    thumbnail_path = models.TextField(default="")
    updated_at = models.DateTimeField()

    class Meta:
        db_table = "video_metadata"
        constraints = [
            models.UniqueConstraint(
                fields=("project", "kind"),
                name="uniq_video_metadata_project_kind",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=("long", "short")),
                name="video_metadata_kind_is_valid",
            ),
        ]


class UploadHistory(models.Model):
    id = models.CharField(max_length=36, primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        related_name="upload_history",
    )
    video_output = models.ForeignKey(
        "rendering.VideoOutput",
        on_delete=models.SET_NULL,
        db_column="video_output_id",
        related_name="upload_history",
        null=True,
        blank=True,
    )
    privacy_status = models.CharField(max_length=32)
    status = models.CharField(max_length=64, default="Pending")
    youtube_video_id = models.TextField(default="")
    created_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "upload_history"
        ordering = ("-created_at",)
