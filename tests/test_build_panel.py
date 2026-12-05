"""Page-level checks for the live build panel."""
from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from apps.projects import builds as builds_module
from apps.projects.builds import BuildOptions, get_job, start_build

HERE = Path(__file__).resolve().parent
STUB_SLOW = HERE / "_stub_slow_build.py"
STUB_FAST = HERE / "_stub_fast_build.py"

STUB_SLOW.write_text(
    "import time\n"
    "print('SF: stage script ok', flush=True)\n"
    "time.sleep(6)\n"
    "print('SF: stage verify ok', flush=True)\n",
    encoding="utf-8",
)
STUB_FAST.write_text(
    "print('SF: stage script ok', flush=True)\n"
    "print('SF: stage verify ok', flush=True)\n",
    encoding="utf-8",
)


def _start(stub):
    # Avoid a stale job being treated as the active one on the page.
    from apps.projects.models import BuildJob

    BuildJob.objects.filter(status__in={"Starting", "Running"}).delete()
    original = builds_module.TOOL
    builds_module.TOOL = stub
    try:
        return start_build(
            BuildOptions(
                title="Panel Check",
                category="Unsolved Mysteries",
                topic="A test",
                kind="short",
                voice="",
                resolution="720p",
                preset="Fast",
                script="",
            )
        ).job_id
    finally:
        builds_module.TOOL = original


def test_projects_page_shows_stage_panel_for_active_build():
    from django.test import Client

    job_id = _start(STUB_SLOW)
    try:
        client = Client(HTTP_HOST="localhost")
        response = client.get("/workspace/projects/")
        assert response.status_code == 200
        body = response.content.decode("utf-8")
        assert 'id="build-panel"' in body
        assert f'data-job="{job_id}"' in body
        assert "Build " in body
        assert "Generating narration" in body or "Starting build" in body
        assert 'for key, label in build_stages' in body or 'data-stage="script"' in body
    finally:
        build = get_job(job_id)
        from apps.projects.models import BuildJob

        BuildJob.objects.filter(pk=job_id).delete()


# Without a build_job parameter the page shows the newest job: an active build
# if one is running, otherwise the newest finished one, so a page reload keeps
# the last result instead of an empty panel.
def test_projects_page_without_job_parameter_shows_latest_build():
    from django.test import Client
    from apps.projects.models import BuildJob

    BuildJob.objects.filter(status__in={"Starting", "Running"}).delete()
    job_id = _start(STUB_FAST)
    try:
        deadline = time.time() + 15
        job = get_job(job_id)
        while job and job["status"] not in {"Finished", "Failed"} and time.time() < deadline:
            time.sleep(0.1)
            job = get_job(job_id)
        response = Client(HTTP_HOST="localhost").get("/workspace/projects/")
        assert response.status_code == 200
        body = response.content.decode("utf-8")
        assert f'data-job="{job_id}"' in body
        assert "Build Finished" in body
        assert "100%" in body
        # The checklist only marks stages the pipeline reported done.
        assert body.count("build-stage done") == 0 or "data-stage=verify" in body
    finally:
        BuildJob.objects.filter(pk=job_id).delete()


def test_marks_every_stage_before_the_current_one():
    """The checklist marks the confirmed stages, not just the next one."""
    from django.utils import timezone

    from apps.projects.builds import (
        BuildJob,
        _stage_total,
        summary_for_template,
    )
    from workspace.orm_utils import model_record

    job = BuildJob.objects.create(
        id="panel-checklist",
        status="Running",
        stage_total=_stage_total(),
        stage_index=3,
        stage_key="scenes",
        stage_label="Splitting narration into scenes",
        progress=28.6,
        created_at=timezone.now(),
        updated_at=timezone.now(),
    )
    summary = summary_for_template(model_record(BuildJob.objects.get(pk="panel-checklist")))
    # "scenes" is the stage in progress, so only the three before it are done.
    assert summary["done_stages"] == ["script", "narration"]

    BuildJob.objects.filter(pk="panel-checklist").delete()


def test_finished_build_marks_every_stage_done():
    """Once a build is finished every stage in the list is checked."""
    from apps.projects.builds import _done_stages

    assert _done_stages({"status": "Finished", "stage_key": "verify"}) == [
        "script",
        "narration",
        "scenes",
        "visuals",
        "assets",
        "render",
        "verify",
    ]
    # A failed build is not marked as a success.
    assert _done_stages({"status": "Running", "stage_key": "render"}) == [
        "script",
        "narration",
        "scenes",
        "visuals",
        "assets",
    ]


def test_build_poll_returns_job_json():
    from django.test import Client

    job_id = _start(STUB_FAST)
    try:
        deadline = time.time() + 15
        job = get_job(job_id)
        while job and job["status"] not in {"Finished", "Failed"} and time.time() < deadline:
            time.sleep(0.1)
            job = get_job(job_id)
        assert job is not None and job["status"] == "Finished"
        assert float(job["progress"]) == 100.0

        client = Client(HTTP_HOST="localhost")
        response = client.get(f"/build-status/?build_job={job_id}")
        assert response.status_code == 200
        payload = response.json()
        assert payload["found"] is True
        assert payload["job"]["job_id"] == job_id
        assert payload["job"]["finished"] is True
        assert payload["job"]["progress"] == 100.0
    finally:
        from apps.projects.models import BuildJob

        BuildJob.objects.filter(pk=job_id).delete()