from django.urls import path

from apps.scripts import views

app_name = "scripts"

urlpatterns = [path("", views.index, name="index")]
