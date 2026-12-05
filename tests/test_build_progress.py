"""Tests for background build progress."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import tools.make_project as tool
from django.db import OperationalError

import pytest

from apps.projects import builds
from apps.projects.models import BuildJob
from apps.projects.builds import (
    STAGE_LABELS,
    BuildOptions,
    _parse_stage,
    _finalize,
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

def _create_test_job(job_id: str) -> None:
    """Create the job row the way start_build does, so _record_line can write it."""
    from django.utils import timezone

    BuildJob.objects.create(
        id=job_id,
        status="Starting",
        stage_total=_stage_total(),
        stage_index=0,
        stage_key="",
        stage_label="Starting build",
        created_at=timezone.now(),
        updated_at=timezone.now(),
    )


def test_successful_build_final_row_is_consistent():
    """A finished build must report 7/7, verify, 100% and a summary."""
    job_id = "test-finish-consistent"
    _create_test_job(job_id)
    _record_line(job_id, "SF: stage script ok")
    _record_line(job_id, "SF: stage narration ok")
    _record_line(job_id, "SF: stage scenes ok")
    _record_line(job_id, "SF: stage visuals ok")
    _record_line(job_id, "SF: stage assets ok")
    _record_line(job_id, "SF: stage render ok")
    _record_line(
        job_id,
        "SF: stage verify ok job=abc123 output=/tmp/out.mp4",
    )

    job = get_job(job_id)
    assert job is not None
    assert job["status"] == "Finished"
    assert float(job["progress"]) == 100.0
    assert int(job["stage_total"]) == 7
    assert int(job["stage_index"]) == 7
    assert job["stage_key"] == "verify"
    assert "abc123" in job["summary"]
    assert "/tmp/out.mp4" in job["summary"]

    payload = summary_for_template(job)
    assert payload["finished"] is True
    assert payload["running"] is False
    assert payload["stage_index"] == 7
    assert payload["summary"].startswith("Build finished")

    BuildJob.objects.filter(pk=job_id).delete()


def test_exit_zero_without_verify_stage_still_finishes_consistently():
    """A clean exit that skipped the verify line must not leave a half row."""
    job_id = "test-finish-no-verify"
    _create_test_job(job_id)
    _record_line(job_id, "SF: stage script ok")
    _finalize(job_id, 0)

    job = get_job(job_id)
    assert job is not None
    assert job["status"] == "Finished"
    assert float(job["progress"]) == 100.0
    assert int(job["stage_index"]) == 7
    assert job["stage_key"] == "verify"
    assert "Build finished" in job["summary"]

    BuildJob.objects.filter(pk=job_id).delete()


def test_stage_lines_print_on_a_narrow_console(monkeypatch, capsys):
    """Non-ASCII output must not crash the build on a cp1252 pipe.

    The build is detached, so Windows may hand it a pipe using the console
    code page. Raising UnicodeEncodeError there used to abort before the
    first stage line; it must replace the character and keep printing.
    """
    class NarrowStream:
        encoding = "cp1252"
        errors = "strict"

        def __init__(self):
            self.data = []

        def write(self, value):
            self.data.append(value.encode("cp1252", errors="strict"))
            return len(value)

        def flush(self):
            pass

        def fileno(self):
            raise OSError(9, "Bad file descriptor")

        @property
        def name(self):
            return "pipe"

    stream = NarrowStream()
    real_stdout = sys.stdout
    sys.stdout = stream
    try:
        tool._safe_print("=== creating 'বিড়ালের গল্প — “The Cat”' ===")
        tool._safe_print("  job:", "render-job-123")
        tool.stage("script", "ok", words=12)
    finally:
        sys.stdout = real_stdout

    text = "".join(chunk.decode("cp1252", errors="replace") for chunk in stream.data)
    assert text.startswith("=== creating '")
    assert "UnicodeEncodeError" not in text
    assert "SF: stage script ok words=12" in text
    assert "  job: render-job-123" in text


def test_scene_creation_retries_when_database_is_locked(monkeypatch):
    """A locked database should be retried, not abort the build."""
    import tools.make_project as tool

    calls = {"n": 0}

    def flaky(project_id, kind, **kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            raise OperationalError("database is locked")
        return [{"id": "s1", "duration_seconds": 4.0}]

    monkeypatch.setattr("apps.scenes.services.generate_scenes_from_narration", flaky)

    scenes = tool._create_scenes_with_retry("project-1", "long", attempts=4, delay=0.01)
    assert len(scenes) == 1
    assert calls["n"] == 3


def test_scene_creation_does_not_swallow_other_errors(monkeypatch):
    """Non-lock database errors should surface immediately."""
    import tools.make_project as tool

    def broken(project_id, kind, **kwargs):
        raise OperationalError("no such table: scenes")

    monkeypatch.setattr("apps.scenes.services.generate_scenes_from_narration", broken)
    with pytest.raises(OperationalError):
        tool._create_scenes_with_retry("project-1", "long", attempts=3, delay=0.01)


def test_retries_past_busy_timeout(monkeypatch):
    calls = {"n": 0}

    def locked_then_ok(project_id, kind, **kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            raise OperationalError("database is locked (timeout expired)")
        return [{"id": "s1", "duration_seconds": 3.0}]

    monkeypatch.setattr("apps.scenes.services.generate_scenes_from_narration", locked_then_ok)
    scenes = tool._create_scenes_with_retry("pid", "long", attempts=5, delay=0.01)
    assert len(scenes) == 1
    assert calls["n"] == 3


def test_gives_up_after_attempts(monkeypatch):
    calls = {"n": 0}

    def always_locked(project_id, kind, **kwargs):
        calls["n"] += 1
        raise OperationalError("database is locked")

    monkeypatch.setattr("apps.scenes.services.generate_scenes_from_narration", always_locked)
    with pytest.raises(OperationalError):
        tool._create_scenes_with_retry("pid", "long", attempts=3, delay=0.01)
    assert calls["n"] == 3


def test_non_lock_error_is_not_retried(monkeypatch):
    calls = {"n": 0}

    def broken(project_id, kind, **kwargs):
        calls["n"] += 1
        raise OperationalError("no such table: scenes")

    monkeypatch.setattr("apps.scenes.services.generate_scenes_from_narration", broken)
    with pytest.raises(OperationalError):
        tool._create_scenes_with_retry("pid", "long", attempts=5, delay=0.01)
    assert calls["n"] == 1
