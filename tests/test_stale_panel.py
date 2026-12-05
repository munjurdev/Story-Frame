"""A build that died with an old reader must not stay a permanent spinner."""
from __future__ import annotations

import datetime
import os
import time

import pytest
from django.test import Client

from apps.projects import builds
from apps.projects.builds import STATUS_FAILED
from apps.projects.models import BuildJob


def _make_stuck_job(job_id: str) -> None:
    from django.utils import timezone

    BuildJob.objects.create(
        id=job_id,
        status="Running",
        stage_total=7,
        stage_index=4,
        stage_key="visuals",
        stage_label="Generating scene illustrations",
        progress=57.1,
        created_at=timezone.now() - datetime.timedelta(minutes=40),
        updated_at=timezone.now() - datetime.timedelta(minutes=40),
    )
    builds.build_log_dir().mkdir(parents=True, exist_ok=True)
    log = builds.build_log_dir() / f"{job_id}.log"
    log.write_text("log line\n", encoding="utf-8")
    old = time.time() - 1000
    os.utime(log, (old, old))


@pytest.mark.django_db
def test_opening_a_stuck_build_shows_it_failed():
    _make_stuck_job("stale-panel")
    stale = builds.STALE_AFTER_SECONDS
    builds.STALE_AFTER_SECONDS = 0
    try:
        response = Client(HTTP_HOST="localhost").get(
            "/workspace/projects/?build_job=stale-panel"
        )
    finally:
        builds.STALE_AFTER_SECONDS = stale
    assert response.status_code == 200
    body = response.content.decode("utf-8")
    assert "<strong>Build Failed</strong>" in body
    assert "Generating scene illustrations" in body
    assert "log line" in body
    assert BuildJob.objects.get(pk="stale-panel").status == STATUS_FAILED


@pytest.mark.django_db
def test_finalize_marks_a_real_failure():
    """A child that exits non-zero is failed with its stage and log tail."""
    stub = builds.build_log_dir() / "_stale_probe_failing.py"
    stub.write_text(
        "print('SF: stage script ok', flush=True)\nimport sys\nsys.exit(2)\n",
        encoding="utf-8",
    )
    original = builds.TOOL
    builds.TOOL = stub
    try:
        job_id = builds.start_build(
            builds.BuildOptions(
                title="Fail",
                category="C",
                topic="T",
                kind="short",
                voice="",
                resolution="720p",
                preset="Fast",
                script="",
            )
        ).job_id
    finally:
        builds.TOOL = original
    deadline = time.time() + 20
    job = builds.get_job(job_id)
    while job["status"] not in {"Finished", "Failed"} and time.time() < deadline:
        time.sleep(0.1)
        job = builds.get_job(job_id)
    assert job["status"] == "Failed"
    assert job["stage_index"] < 7
    BuildJob.objects.filter(pk=job_id).delete()
    stub.unlink(missing_ok=True)