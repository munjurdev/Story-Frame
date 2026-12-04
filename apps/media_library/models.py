import uuid

from django.db import models


class MediaAsset(models.Model):
    id = models.CharField(max_length=36, primary_key=True, default=uuid.uuid4, editable=False)
    file_name = models.TextField()
    file_path = models.CharField(max_length=2048, unique=True)
    asset_type = models.CharField(max_length=32)
    source_provider = models.TextField(default="Unknown")
    source_url = models.TextField(default="")
    creator_name = models.TextField(default="")
    license_category = models.TextField(default="License Unknown")
    imported_at = models.DateTimeField()
    downloaded_at = models.TextField(default="")
    file_size_bytes = models.BigIntegerField(default=0)

    class Meta:
        db_table = "media_assets"

    def __str__(self):
        return self.file_name


class AssetLicense(models.Model):
    id = models.CharField(max_length=36, primary_key=True, default=uuid.uuid4, editable=False)
    asset = models.OneToOneField(
        MediaAsset,
        on_delete=models.CASCADE,
        db_column="asset_id",
        related_name="license_record",
    )
    license_name = models.TextField(default="")
    license_url = models.TextField(default="")
    attribution_required = models.BooleanField(default=False)
    commercial_use_allowed = models.BooleanField(default=False)
    modification_allowed = models.BooleanField(default=False)
    restrictions = models.TextField(default="")
    reviewed = models.BooleanField(default=False)
    reviewed_at = models.TextField(default="")
    review_notes = models.TextField(default="")

    class Meta:
        db_table = "asset_licenses"


class ProjectAsset(models.Model):
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        related_name="asset_links",
    )
    asset = models.ForeignKey(
        MediaAsset,
        on_delete=models.CASCADE,
        db_column="asset_id",
        related_name="project_links",
    )
    added_at = models.DateTimeField()

    class Meta:
        db_table = "project_assets"
        constraints = [
            models.UniqueConstraint(fields=("project", "asset"), name="uniq_project_asset_link"),
        ]
