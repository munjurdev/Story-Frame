import uuid

from django.db import models


class Project(models.Model):
    id = models.CharField(
        default=uuid.uuid4,
        editable=False,
        max_length=36,
        primary_key=True,
        serialize=False,
    )
    title = models.CharField(max_length=255)
    category = models.TextField()
    topic = models.TextField()
    status = models.CharField(default="Draft", max_length=64)
    project_dir = models.CharField(max_length=2048, unique=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        db_table = "projects"
        ordering = ("-updated_at", "title")


class BuildJob(models.Model):
    """A one-command auto build that keeps running after the web request returns.

    The web request only starts the build; this row stores the ordered stage list,
    the live current stage, the latest parsed log line, and the final summary so
    the Projects page can show progress instead of a silent spinner.
    """

    id = models.CharField(max_length=36, primary_key=True)
    status = models.CharField(max_length=32, default="Starting")  # Starting/Build/Running/Finished/Failed
    stage_index = models.IntegerField(default=0)
    stage_total = models.IntegerField(default=0)
    stage_key = models.CharField(max_length=32, default="")
    stage_label = models.CharField(max_length=128, default="Starting")
    progress = models.FloatField(default=0)
    summary = models.TextField(default="")
    detail = models.TextField(default="")
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        db_table = "build_jobs"
        ordering = ("-updated_at",)
