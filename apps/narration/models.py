from django.db import models


class VoiceSettings(models.Model):
    project = models.OneToOneField(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        primary_key=True,
        related_name="voice_settings",
    )
    model_path = models.TextField(default="")
    speaker_id = models.IntegerField(null=True, blank=True)
    length_scale = models.FloatField(default=1.0)
    updated_at = models.DateTimeField()

    class Meta:
        db_table = "voice_settings"
