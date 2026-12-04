from django.urls import path

from apps.rendering import views

app_name = "rendering"

urlpatterns = [
    path("", views.renderer, name="renderer"),
    path("subtitles/", views.subtitles, name="subtitles"),
]
