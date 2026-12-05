"""Tests for the build-job reaper (recovers stuck/orphaned builds)."""
from __future__ import annotations

import time
from datetime import timedelta

import pytest

from apps.projects import builds
from apps.projects.builds import (
    STATUS_FAILED,
    STATUS_RUNNING,
    _finalize,
    _log_age_seconds,
    reap_stale_jobs,
)
from apps.projects.models import BuildJob
from django.utils import timezone


def _make_job(job_id, status="Running", minutes_ago=0, log_age_seconds=0.0):
    job = BuildJob.objects.create(
        id=job_id,
        status=status,
        stage_total=7,
        stage_index=4,
        stage_key="visuals",
        stage_label="Generating scene illustrations",
        progress=42.9,
        detail="",
        created_at=timezone.now() - timedelta(minutes=minutes_ago + 1),
        updated_at=timezone.now() - timedelta(minutes=minutes_ago),
    )
    log = builds.build_log_dir() / f"{job_id}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("recent log line\n", encoding="utf-8")
    # Backdate the log so it looks stale too.
    old = time.time() - log_age_seconds
    import os

    os.utime(log, (old, old))
    return job


@pytest.mark.django_db
def test_reap_finalizes_stale_running_job():
    job = _make_job("stale-1", minutes_ago=60, log_age_seconds=600)
    finalized = reap_stale_jobs()
    assert finalized == 1
    job.refresh_from_db()
    assert job.status == STATUS_FAILED
    assert "recent log line" in job.detail  # log tail kept for diagnosis


@pytest.mark.django_db
def test_reap_does_not_touch_a_fresh_job():
    _make_job("fresh-1", minutes_ago=0, log_age_seconds=0)
    assert reap_stale_jobs() == 0
    job = BuildJob.objects.get(pk="fresh-1")
    assert job.status == STATUS_RUNNING


@pytest.mark.django_db
def test_reap_leaves_finished_jobs_alone():
    _make_job("done-1", status="Finished", minutes_ago=120, log_age_seconds=9999)
    assert reap_stale_jobs() == 0
    job = BuildJob.objects.get(pk="done-1")
    assert job.status == "Finished"


@pytest.mark.django_db
def test_reap_ignores_active_job_with_fresh_log():
    # Row is old but the log was just written -> something is still running.
    job = _make_job("active-1", minutes_ago=120, log_age_seconds=5)
    assert reap_stale_jobs() == 0
    assert BuildJob.objects.get(pk="active-1").status == STATUS_RUNNING


def test_log_age_seconds():
    import os

    log = builds.build_log_dir() / "_age_probe.log"
    log.write_text("x", encoding="utf-8")
    os.utime(log, (0, 0))
    assert _log_age_seconds(log) is not None
    assert _log_age_seconds(builds.build_log_dir() / "_missing.log") is None