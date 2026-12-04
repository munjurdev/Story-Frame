from django.urls import path

from apps.narration import views

app_name = "narration"

urlpatterns = [path("", views.index, name="index")]
