"""Build jobs: a long auto-build that runs after its web request returns.

The web request only starts the build and records a job row. A detached child
process runs tools/make_project.py; it writes one ``SF: stage <key> <status>``
line per step, and a reader thread mirrors those lines into the job row so the
Projects page can show a live stage list instead of a silent spinner.

The full build log stays under logs/builds/ so a failed build can be inspected
after the request that started it has gone.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.db import OperationalError, close_old_connections
from django.utils import timezone

from apps.projects.models import BuildJob
from workspace.orm_utils import model_record

ROOT = Path(__file__).resolve().parent.parent.parent
TOOL = ROOT / "tools" / "make_project.py"
BUILD_DIR = ROOT / "logs" / "builds"

STATUS_RUNNING = "Running"
STATUS_FINISHED = "Finished"
STATUS_FAILED = "Failed"

STAGE_LABELS = {
    "script": "Writing and approving the script",
    "narration": "Generating narration",
    "scenes": "Splitting narration into scenes",
    "visuals": "Generating scene illustrations",
    "assets": "Importing and reviewing visuals",
    "render": "Rendering the video",
    "verify": "Checking the finished video",
}

LOG_TAIL_LINES = 12
WRITE_ATTEMPTS = 5

# A build that has not advanced for this long is treated as dead (the web
# server restarted, the child was killed, or the reader thread died) so it
# never shows as a stuck "Running" forever.
STALE_AFTER_SECONDS = int(os.getenv("BUILD_STALE_AFTER_SECONDS", "900"))

# The Projects page opened without a build_job parameter shows the newest job
# that is still running; once nothing is running it shows the newest finished
# job, so a page reload keeps the last result on screen instead of an empty
# panel.
DEFAULT_BUILD_VIEW = "active_first"


@dataclass(frozen=True)
class BuildOptions:
    title: str
    category: str
    topic: str
    kind: str
    voice: str
    resolution: str
    preset: str
    script: str


@dataclass(frozen=True)
class BuildHandle:
    job_id: str
    log_path: Path


def build_log_dir() -> Path:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    return BUILD_DIR


def is_running(status: str) -> bool:
    return status in {"Starting", "Running"}


def _stage_index(key: str) -> int:
    order = list(STAGE_LABELS)
    return order.index(key) + 1 if key in order else 0


def _stage_total() -> int:
    return len(STAGE_LABELS)


def _update(**fields: Any) -> None:
    """Write the job row, retrying briefly if SQLite is briefly locked.

    The build process and the web request can touch the same SQLite file at the
    same moment. A short retry keeps a normal background build from failing
    because the page happened to be open.
    """
    close_old_connections()
    for attempt in range(WRITE_ATTEMPTS):
        try:
            BuildJob.objects.filter(pk=fields.pop("pk")).update(**fields)
            return
        except OperationalError:
            if attempt == WRITE_ATTEMPTS - 1:
                raise
            time.sleep(0.25)


def start_build(options: BuildOptions) -> BuildHandle:
    """Create the job row and launch the build in a detached child process."""
    # Clean up any job left stuck by a previous server restart before starting.
    reap_stale_jobs()
    job_id = uuid.uuid4().hex
    log_path = build_log_dir() / f"{job_id}.log"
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

    command = [
        sys.executable,
        str(TOOL),
        "--title",
        options.title,
        "--category",
        options.category,
        "--topic",
        options.topic,
        "--kind",
        options.kind,
        "--resolution",
        options.resolution,
        "--preset",
        options.preset,
    ]
    if options.voice:
        command.extend(["--voice", options.voice])
    if options.script:
        script_path = build_log_dir() / f"{job_id}.script.txt"
        script_path.write_text(options.script, encoding="utf-8")
        command.extend(["--script-file", str(script_path)])

    with log_path.open("w", encoding="utf-8") as log:
        log.write(f"Command: {json.dumps(command)}\n")
        log.write(
            f"Format: {options.kind}  Resolution: {options.resolution}  "
            f"Preset: {options.preset}\n\n"
        )

    process = subprocess.Popen(
        command,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        # Detached: the web request must not wait for a render.
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
    )
    threading.Thread(
        target=_read_output_loop,
        args=(log_path, process, job_id),
        name=f"build-reader-{job_id[:8]}",
        daemon=True,
    ).start()
    return BuildHandle(job_id=job_id, log_path=log_path)


def _read_output_loop(log_path: Path, process: subprocess.Popen, job_id: str) -> None:
    """Mirror the child output into the log and the job row, then finalize."""
    while True:
        line = process.stdout.readline() if process.stdout else ""
        if line:
            text = line.rstrip("\n")
            with log_path.open("a", encoding="utf-8") as log:
                log.write(text + "\n")
            _record_line(job_id, text)
            continue
        if process.poll() is not None:
            break
        time.sleep(0.4)
    _finalize(job_id, process.returncode)


def _record_line(job_id: str, line: str) -> None:
    parsed = _parse_stage(line)
    if parsed is None:
        append_build_detail(job_id, line)
        return
    key, status, details = parsed
    now = timezone.now()
    if status == "start":
        index = _stage_index(key) or 1
        _update(
            pk=job_id,
            status=STATUS_RUNNING,
            stage_index=index,
            stage_key=key,
            stage_label=STAGE_LABELS.get(key, key),
            progress=round((index - 1) / max(1, _stage_total()) * 100, 1),
            detail=details or f"Working: {STAGE_LABELS.get(key, key)}",
            updated_at=now,
        )
        return
    if status == "ok":
        index = _stage_index(key) or 1
        _update(
            pk=job_id,
            stage_key=key,
            stage_label=STAGE_LABELS.get(key, key),
            detail=details or f"stage complete: {key}",
            progress=round(min(99.0, index / max(1, _stage_total()) * 100), 1),
            updated_at=now,
        )
        if key == "verify":
            _finalize_success(job_id, details, now)


def _finalize_success(job_id: str, details: str, now) -> None:
    """Mark a build fully finished with one consistent row.

    The verify stage is the last one, so this also corrects the counters the
    previous stage left behind (they can lag the bar) and leaves a readable
    summary instead of an empty one.
    """
    _update(
        pk=job_id,
        status=STATUS_FINISHED,
        progress=100,
        stage_index=_stage_total(),
        stage_key="verify",
        stage_label=STAGE_LABELS["verify"],
        detail=details or "stage complete: verify",
        summary=_finish_summary(details),
        updated_at=now,
    )


def _finish_summary(details: str) -> str:
    """Build the one-line finish message from the verify stage output."""
    output = details.strip()
    if not output:
        return "Build finished."
    return f"Build finished — {output}"


def _parse_stage(line: str) -> tuple[str, str, str] | None:
    match = re.match(r"^SF: stage (\S+) (start|ok)(?: (.*))?$", line)
    if match is None:
        return None
    return match.group(1), match.group(2), (match.group(3) or "")


def _finalize(job_id: str, returncode: int | None) -> None:
    """Close out a build that ran to a clean exit without a verify line.

    The tool prints ``SF: stage verify ok`` as its last line, so a clean exit
    that reaches here skipped verify (an interrupted verify, or a build that
    was stopped right after the render). Mark it finished and show the last
    log lines instead of claiming which stage finished.
    """
    now = timezone.now()
    if returncode == 0:
        _update(
            pk=job_id,
            status=STATUS_FINISHED,
            progress=100,
            stage_index=_stage_total(),
            stage_key="verify",
            stage_label=STAGE_LABELS["verify"],
            detail=_tail_for(job_id) or "Build finished.",
            summary="Build finished: the last reported stage is verify.",
            updated_at=now,
        )
        return
    _update(pk=job_id, status=STATUS_FAILED, detail=_tail_for(job_id), updated_at=now)


def _tail_for(job_id: str) -> str:
    try:
        lines = (build_log_dir() / f"{job_id}.log").read_text(
            encoding="utf-8", errors="replace"
        ).splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-LOG_TAIL_LINES:])


def append_build_detail(job_id: str, line: str) -> None:
    """Keep the most recent log lines so the panel can show where it stopped."""
    from apps.projects.services import build_detail_tail

    build_detail_tail(job_id, line)


def get_job(job_id: str) -> dict | None:
    close_old_connections()
    job = BuildJob.objects.filter(pk=job_id).first()
    return model_record(job) if job else None


def default_job() -> dict | None:
    """Return the newest build job, preferring one that is still running."""
    close_old_connections()
    job = BuildJob.objects.filter(status__in={"Starting", STATUS_RUNNING}).order_by("-updated_at").first()
    if job is not None:
        return model_record(job)
    job = BuildJob.objects.order_by("-updated_at").first()
    return model_record(job) if job else None


def _log_age_seconds(log_path: Path) -> float | None:
    """Seconds since the build log last changed, or None if it does not exist."""
    try:
        return max(0.0, time.time() - log_path.stat().st_mtime)
    except OSError:
        return None


def finalize_stale_job(job_id: str, max_age_seconds: int | None = None) -> bool:
    """Mark one active job failed if it has been stuck too long.

    Unlike :func:`reap_stale_jobs` this is for a job that was asked for by id:
    it is finalized when it is stale or when its log has been quiet for longer
    than a third of the limit. Returns True when the job was finalized.
    """
    job = get_job(job_id)
    if job is None or job["status"] not in {"Starting", STATUS_RUNNING}:
        return False
    limit = STALE_AFTER_SECONDS if max_age_seconds is None else max(60, max_age_seconds)
    updated = __import__("datetime").datetime.fromisoformat(job["updated_at"])
    cutoff = __import__("datetime").datetime.now(updated.tzinfo) - __import__("datetime").timedelta(seconds=limit)
    age = _log_age_seconds(build_log_dir() / f"{job_id}.log")
    if updated > cutoff and (age is None or age < max(60.0, limit / 3)):
        return False
    _update(
        pk=job_id,
        status=STATUS_FAILED,
        stage_key=job["stage_key"],
        stage_label=job["stage_label"],
        detail=_tail_for(job_id) or "Build stopped (no progress).",
        updated_at=timezone.now(),
    )
    return True


def reap_stale_jobs(max_age_seconds: int | None = None) -> int:
    """Finalize jobs that can no longer be progressing.

    The reader lives in the web process; if it restarts or the child is killed,
    a job can stay "Running" forever with no way to tell. Finalize any active
    job that has not advanced within ``max_age_seconds`` as failed, keeping the
    log tail so the user can see why. Returns the number finalized.
    """
    limit = STALE_AFTER_SECONDS if max_age_seconds is None else max(60, max_age_seconds)
    cutoff = timezone.now() - __import__("datetime").timedelta(seconds=limit)
    finalized = 0
    for job in BuildJob.objects.filter(status__in={"Starting", STATUS_RUNNING}):
        if job.updated_at and job.updated_at > cutoff:
            continue
        age = _log_age_seconds(build_log_dir() / f"{job.id}.log")
        if age is not None and age < max(60.0, limit / 3):
            continue
        _update(
            pk=job.id,
            status=STATUS_FAILED,
            stage_key=job.stage_key or "",
            stage_label=job.stage_label or "",
            detail=_tail_for(job.id) or "Build stopped (no progress).",
            updated_at=timezone.now(),
        )
        finalized += 1
    return finalized


def active_job() -> dict | None:
    close_old_connections()
    reap_stale_jobs()
    job = (
        BuildJob.objects.filter(status__in={"Starting", STATUS_RUNNING})
        .order_by("-updated_at")
        .first()
    )
    return model_record(job) if job else None


def _done_stages(job: dict | None) -> list[str]:
    """Return the stages the pipeline has confirmed as completed.

    A stage counts as done only once the build reports the next one, or once
    the build has finished — never for the stage that is still running.
    """
    if not job:
        return []
    keys = list(STAGE_LABELS)
    try:
        current = keys.index(job.get("stage_key", ""))
    except ValueError:
        current = -1
    status = job.get("status", "Starting")
    done = keys[: max(0, current)]
    if status in {STATUS_FINISHED, STATUS_FAILED}:
        done = keys
    return done


def summary_for_template(job: dict | None) -> dict[str, Any]:
    """Flatten a job into the small context the Projects panel needs."""
    if not job:
        return {}
    total = max(1, int(job.get("stage_total") or 0))
    index = max(0, int(job.get("stage_index") or 0))
    status = job.get("status", "Starting")
    return {
        "job_id": job["id"],
        "status": status,
        "running": is_running(status),
        "finished": status in {STATUS_FINISHED, STATUS_FAILED},
        "stage_index": index,
        "stage_total": total,
        "stage_label": job.get("stage_label", ""),
        "stage_key": job.get("stage_key", ""),
        "done_stages": _done_stages(job),
        "progress": float(job.get("progress") or 0),
        "summary": job.get("summary") or "",
        "detail": job.get("detail") or "",
    }
