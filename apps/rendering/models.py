from django.db import models


class AudioSettings(models.Model):
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        related_name="audio_settings",
    )
    kind = models.CharField(max_length=16)
    music_asset = models.ForeignKey(
        "media_library.MediaAsset",
        on_delete=models.SET_NULL,
        db_column="music_asset_id",
        related_name="audio_settings",
        null=True,
        blank=True,
    )
    narration_volume = models.FloatField(default=1.0)
    music_volume = models.FloatField(default=0.12)
    fade_in_seconds = models.FloatField(default=1.0)
    fade_out_seconds = models.FloatField(default=2.0)
    updated_at = models.DateTimeField()

    class Meta:
        db_table = "audio_settings"
        constraints = [
            models.UniqueConstraint(fields=("project", "kind"), name="uniq_audio_project_kind"),
            models.CheckConstraint(
                condition=models.Q(kind__in=("long", "short")),
                name="audio_kind_is_valid",
            ),
        ]


class RenderJob(models.Model):
    id = models.CharField(max_length=36, primary_key=True)
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        related_name="render_jobs",
    )
    kind = models.CharField(max_length=16)
    status = models.CharField(max_length=64, default="Pending")
    progress = models.FloatField(default=0)
    current_scene = models.IntegerField(default=0)
    eta_seconds = models.IntegerField(null=True, blank=True)
    log_path = models.TextField(default="")
    error_message = models.TextField(default="")
    created_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "render_jobs"
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=("long", "short")),
                name="render_job_kind_is_valid",
            ),
        ]


class VideoOutput(models.Model):
    id = models.CharField(max_length=36, primary_key=True)
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        related_name="video_outputs",
    )
    render_job = models.ForeignKey(
        RenderJob,
        on_delete=models.CASCADE,
        db_column="render_job_id",
        related_name="outputs",
    )
    kind = models.CharField(max_length=16)
    file_path = models.CharField(max_length=2048, unique=True)
    duration_seconds = models.FloatField(default=0)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField()

    class Meta:
        db_table = "video_outputs"
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=("long", "short")),
                name="video_output_kind_is_valid",
            ),
        ]


class SubtitleSettings(models.Model):
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        related_name="subtitle_settings",
    )
    kind = models.CharField(max_length=16)
    edited_srt = models.TextField(default="")
    font_name = models.CharField(max_length=64, default="Arial")
    font_size = models.PositiveIntegerField(default=24)
    font_color = models.CharField(max_length=32, default="White")
    background_enabled = models.BooleanField(default=False)
    position = models.CharField(max_length=32, default="Bottom")
    updated_at = models.DateTimeField()

    class Meta:
        db_table = "subtitle_settings"
        constraints = [
            models.UniqueConstraint(
                fields=("project", "kind"),
                name="uniq_subtitle_project_kind",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=("long", "short")),
                name="subtitle_kind_is_valid",
            ),
        ]
