import uuid

from django.db import models


class Script(models.Model):
    id = models.CharField(max_length=36, primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        db_column="project_id",
        related_name="scripts",
    )
    kind = models.CharField(max_length=16)
    original_text = models.TextField(default="")
    edited_text = models.TextField(default="")
    approved = models.BooleanField(default=False)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        db_table = "scripts"
        constraints = [
            models.UniqueConstraint(fields=("project", "kind"), name="uniq_script_project_kind"),
            models.CheckConstraint(
                condition=models.Q(kind__in=("long", "short")),
                name="script_kind_is_valid",
            ),
        ]
