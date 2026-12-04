from django.urls import path

from apps.publishing import views

app_name = "publishing"

urlpatterns = [
    path("thumbnails/", views.thumbnails, name="thumbnails"),
    path("metadata/", views.metadata, name="metadata"),
    path("youtube/", views.youtube, name="youtube"),
]
