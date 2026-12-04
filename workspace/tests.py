from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.test import Client
from django.urls import reverse

from workspace.views import PAGE_ROUTE_NAMES


class DomainPageTests(TestCase):
    @patch("workspace.views.list_projects", return_value=[])
    @patch("workspace.views.list_render_jobs", return_value=[])
    @patch("workspace.views.list_upload_history", return_value=[])
    @patch("workspace.views.list_assets", return_value=[])
    @patch("apps.media_library.application.list_assets", return_value=[])
    def test_domain_pages_render_without_projects(
        self, _media_assets, _assets, _uploads, _jobs, _projects
    ):
        for route_name in PAGE_ROUTE_NAMES.values():
            with self.subTest(route=route_name):
                response = self.client.get(reverse(route_name))
                self.assertEqual(response.status_code, 200)

    def test_media_preview_rejects_files_outside_managed_folder(self):
        with TemporaryDirectory() as temporary_directory:
            outside_file = Path(temporary_directory) / "not-managed.png"
            outside_file.write_bytes(b"not an image")
            with patch(
                "workspace.views.get_asset",
                return_value={"file_path": str(outside_file)},
            ):
                response = self.client.get(
                    reverse("asset-preview", kwargs={"asset_id": uuid4()})
                )
        self.assertEqual(response.status_code, 404)

    @patch("workspace.views.list_projects", return_value=[])
    @patch("apps.projects.application.create_project", return_value={"title": "Test Project"})
    def test_project_creation_form_dispatches_to_project_service(
        self, create_project_mock, _projects
    ):
        response = self.client.post(
            reverse("projects:index"),
            {
                "action": "create_project",
                "title": "Test Project",
                "category": "Unsolved Mysteries",
                "topic": "Test topic",
            },
        )
        self.assertEqual(response.status_code, 302)
        create_project_mock.assert_called_once()
        self.assertEqual(create_project_mock.call_args.kwargs["title"], "Test Project")
        self.assertEqual(create_project_mock.call_args.kwargs["topic"], "Test topic")



class CreateProjectPageTests(TestCase):
    """The create form collects only what the film needs and auto-builds the rest."""

    @patch("workspace.views.list_projects", return_value=[])
    @patch("apps.projects.application.auto_build", return_value="Auto-build finished.")
    def test_create_form_passes_title_category_topic_format_and_voice(
        self, build_mock, _projects
    ):
        response = self.client.post(
            reverse("projects:index"),
            {
                "action": "create_project",
                "auto_build": "on",
                "title": "Test Project",
                "category": "Unsolved Mysteries",
                "topic": "A topic",
                "kind": "short",
                "voice": "en_US-joe-medium",
                "resolution": "720p",
                "preset": "Balanced",
            },
        )
        self.assertEqual(response.status_code, 302)
        build_mock.assert_called_once()
        post = build_mock.call_args[0][0]
        self.assertEqual(post.POST["title"], "Test Project")
        self.assertEqual(post.POST["category"], "Unsolved Mysteries")
        self.assertEqual(post.POST["topic"], "A topic")
        self.assertEqual(post.POST["kind"], "short")
        self.assertEqual(post.POST["voice"], "en_US-joe-medium")
        self.assertEqual(post.POST["resolution"], "720p")
        self.assertEqual(post.POST["preset"], "Balanced")

    @patch("workspace.views.list_projects", return_value=[])
    @patch("apps.projects.application.create_project", return_value={"title": "Test Project"})
    def test_plain_create_still_creates_an_empty_project(self, create_mock, _projects):
        response = self.client.post(
            reverse("projects:index"),
            {
                "action": "create_project",
                "title": "Test Project",
                "category": "Unsolved Mysteries",
                "topic": "A topic",
                "kind": "long",
            },
        )
        self.assertEqual(response.status_code, 302)
        create_mock.assert_called_once()
        self.assertEqual(create_mock.call_args.kwargs["title"], "Test Project")
        self.assertEqual(create_mock.call_args.kwargs["topic"], "A topic")

    @patch("workspace.views.list_projects", return_value=[])
    @patch(
        "apps.projects.application.auto_build",
        side_effect=RuntimeError("boom"),
    )
    def test_auto_build_failure_is_reported_without_crashing(
        self, _build_mock, _projects
    ):
        response = self.client.post(
            reverse("projects:index"),
            {
                "action": "create_project",
                "auto_build": "on",
                "title": "Test Project",
                "category": "Unsolved Mysteries",
                "topic": "A topic",
                "kind": "long",
            },
        )
        self.assertEqual(response.status_code, 302)

    @patch("workspace.views.list_projects", return_value=[])
    def test_create_form_renders_voice_choices(self, _projects):
        response = self.client.get(reverse("projects:index"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Create and build")
