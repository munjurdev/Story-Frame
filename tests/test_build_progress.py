"""Tests for background build progress."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from apps.projects import builds
from apps.projects.builds import (
    STAGE_LABELS,
    BuildOptions,
    _parse_stage,
    _record_line,
    _stage_index,
    _stage_total,
    get_job,
    start_build,
    summary_for_template,
)


def test_stage_labels_cover_every_pipeline_step():
    assert set(STAGE_LABELS) == {
        "script",
        "narration",
        "scenes",
        "visuals",
        "assets",
        "render",
        "verify",
    }
    assert _stage_total() == 7


def test_stage_index_uses_the_pipeline_order():
    assert _stage_index("script") == 1
    assert _stage_index("verify") == 7
    assert _stage_index("unknown") == 0


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("SF: stage script ok words=100", ("script", "ok", "words=100")),
        ("SF: stage narration start", ("narration", "start", "")),
        ("SF: stage visuals ok", ("visuals", "ok", "")),
        ("  generating 3 stills", None),
        ("SF: stage render ok", ("render", "ok", "")),
    ],
)
def test_parse_stage_accepts_only_real_stage_lines(line, expected):
    parsed = _parse_stage(line)
    if expected is None:
        assert parsed is None
    else:
        assert parsed == expected


def test_render_stage_line_is_recognized():
    # The render stage is announced by the pipeline's "starting render..." line
    # and by the render job polling; the parser must not mistake ordinary output
    # for a stage, but it must handle a "render ok" if emitted.
    assert _parse_stage("SF: stage render start") == ("render", "start", "")


def test_summary_for_template_without_a_job_is_empty():
    assert summary_for_template(None) == {}


def test_summary_for_template_flattening():
    summary = summary_for_template(
        {
            "id": "abc",
            "status": "Running",
            "stage_index": 3,
            "stage_total": 7,
            "stage_label": "Splitting narration into scenes",
            "stage_key": "scenes",
            "progress": 40.0,
            "summary": "",
            "detail": "count=8",
        }
    )
    assert summary["job_id"] == "abc"
    assert summary["running"] is True
    assert summary["finished"] is False
    assert summary["stage_index"] == 3
    assert summary["progress"] == 40.0


@pytest.mark.django_db
def test_record_line_updates_stage_and_finishes_on_verify():
    from apps.projects.models import BuildJob

    job = BuildJob.objects.create(
        id="job-1",
        status="Starting",
        stage_total=_stage_total(),
        created_at=_now(),
        updated_at=_now(),
    )
    assert job.pk == "job-1"

    _record_line("job-1", "SF: stage narration start")
    running = get_job("job-1")
    assert running["status"] == "Running"
    assert running["stage_key"] == "narration"
    assert running["stage_index"] == 2

    _record_line("job-1", "SF: stage narration ok voice=en_US-joe-medium")
    after_ok = get_job("job-1")
    assert after_ok["detail"] == "voice=en_US-joe-medium"
    assert after_ok["progress"] == 28.6

    _record_line("job-1", "SF: stage verify ok output=out.mp4")
    finished = get_job("job-1")
    assert finished["status"] == "Finished"
    assert float(finished["progress"]) == 100.0
    assert "out.mp4" in finished["detail"]


def _now():
    from django.utils import timezone

    return timezone.now()


@pytest.mark.django_db
def test_failed_build_is_marked_failed_with_log_tail(tmp_path, monkeypatch):
    stub = tmp_path / "failing.py"
    stub.write_text(
        "print('SF: stage script ok', flush=True)\n"
        "import sys\n"
        "sys.exit(3)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(builds, "TOOL", stub)
    handle = start_build(
        BuildOptions(
            title="Fail Test",
            category="Unsolved Mysteries",
            topic="A test",
            kind="short",
            voice="",
            resolution="720p",
            preset="Fast",
            script="",
        )
    )
    deadline = time.time() + 20
    final = get_job(handle.job_id)
    while final["status"] not in {"Finished", "Failed"} and time.time() < deadline:
        time.sleep(0.2)
        final = get_job(handle.job_id)
    assert final["status"] == "Failed"
    assert final["progress"] < 100


@pytest.mark.django_db
def test_successful_build_finishes_with_progress_100(tmp_path, monkeypatch):
    stub = tmp_path / "passing.py"
    stub.write_text(
        "print('SF: stage script ok', flush=True)\n"
        "print('SF: stage narration ok', flush=True)\n"
        "print('SF: stage scenes ok', flush=True)\n"
        "print('SF: stage visuals ok', flush=True)\n"
        "print('SF: stage assets ok', flush=True)\n"
        "print('SF: stage render ok', flush=True)\n"
        "print('SF: stage verify ok', flush=True)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(builds, "TOOL", stub)
    handle = start_build(
        BuildOptions(
            title="Pass Test",
            category="Unsolved Mysteries",
            topic="A test",
            kind="short",
            voice="",
            resolution="720p",
            preset="Fast",
            script="",
        )
    )
    deadline = time.time() + 20
    final = get_job(handle.job_id)
    while final["status"] not in {"Finished", "Failed"} and time.time() < deadline:
        time.sleep(0.2)
        final = get_job(handle.job_id)
    assert final["status"] == "Finished"
    assert float(final["progress"]) == 100.0