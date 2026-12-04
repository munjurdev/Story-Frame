from django.urls import path

from workspace import views

app_name = "workspace"

urlpatterns = [
    path("overview/", views.overview, name="overview"),
    path("history/", views.history_page, name="history"),
    path("settings/", views.settings_page, name="settings"),
]
