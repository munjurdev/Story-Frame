import uuid

from django.db import models


class Project(models.Model):
    id = models.CharField(max_length=36, primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255)
    category = models.TextField()
    topic = models.TextField()
    status = models.CharField(max_length=64, default="Draft")
    project_dir = models.CharField(max_length=2048, unique=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        db_table = "projects"
        ordering = ("-updated_at", "title")

    def __str__(self):
        return self.title
