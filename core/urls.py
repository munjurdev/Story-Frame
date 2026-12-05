from django.urls import include, path

from workspace import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("build-status/", views.build_poll, name="build-status"),
    path("workspace/", include("workspace.urls")),
    path("workspace/projects/", include("apps.projects.urls")),
    path("workspace/scripts/", include("apps.scripts.urls")),
    path("workspace/narration/", include("apps.narration.urls")),
    path("workspace/media/", include("apps.media_library.urls")),
    path("workspace/scenes/", include("apps.scenes.urls")),
    path("workspace/rendering/", include("apps.rendering.urls")),
    path("workspace/publishing/", include("apps.publishing.urls")),
    path("media/asset/<uuid:asset_id>/", views.asset_preview, name="asset-preview"),
    path(
        "media/narration/<uuid:project_id>/<slug:kind>/",
        views.narration_preview,
        name="narration-preview",
    ),
    path("media/output/<uuid:output_id>/", views.output_preview, name="output-preview"),
    path(
        "media/thumbnail/<uuid:project_id>/<str:filename>/",
        views.thumbnail_preview,
        name="thumbnail-preview",
    ),
    path(
        "download/manifest/<uuid:project_id>/<slug:format>/",
        views.download_manifest,
        name="download-manifest",
    ),
    path(
        "download/subtitles/<uuid:project_id>/<slug:kind>/",
        views.download_subtitles,
        name="download-subtitles",
    ),
]
