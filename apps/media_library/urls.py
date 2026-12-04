from django.urls import path

from apps.media_library import views

app_name = "media_library"

urlpatterns = [path("", views.index, name="index")]
