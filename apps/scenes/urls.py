from django.urls import path

from apps.scenes import views

app_name = "scenes"

urlpatterns = [path("", views.index, name="index")]
