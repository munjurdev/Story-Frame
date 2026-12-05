"""Project page actions, including the one-command auto-build pipeline.

A build is started as a background job: the web request returns immediately
with the job id, and the Projects page polls the job to show each stage as it
completes (script -> narration -> scenes -> visuals -> assets -> render ->
verify). Nothing blocks the request, so the UI can name the current stage and
the latest build step instead of a bare "started" message.
"""
from __future__ import annotations

import os
from typing import Any

from django.conf import settings

from apps.narration.services import list_voice_models, model_stem
from apps.projects.builds import BuildOptions, start_build, summary_for_template
from apps.projects.builds import default_job
from apps.projects.services import (
    build_detail_tail,
    create_project,
    delete_project,
    duplicate_project,
    update_project,
)


def _project_create_kwargs(request: Any) -> dict[str, Any]:
    return {
        "title": request.POST.get("title", ""),
        "category": request.POST.get("category", ""),
        "topic": request.POST.get("topic", ""),
    }


def auto_build(request) -> str:
    """Start the full film pipeline in the background and return a job id.

    The build keeps running after this request returns; the caller renders a
    live stage panel for ``job_id`` so the user can see what the system is doing
    right now (which stage, and the last output line).
    """
    options = BuildOptions(
        title=(request.POST.get("title") or "").strip(),
        category=(request.POST.get("category") or "").strip(),
        topic=(request.POST.get("topic") or "").strip(),
        kind=request.POST.get("kind") or "long",
        voice=(request.POST.get("voice") or "").strip(),
        resolution=request.POST.get("resolution") or "1080p",
        preset=request.POST.get("preset") or "High Quality",
        script=(request.POST.get("script") or "").strip(),
    )
    if not options.title:
        raise ValueError("Project title is required.")
    if not options.category:
        options = BuildOptions(
            **{
                **options.__dict__,
                "category": "Unsolved Mysteries",
            }
        )
    handle = start_build(options)
    # If a build is somehow already running, the new one would collide on the
    # project folder; the pipeline itself reports the error in its log.
    build_detail_tail(handle.job_id, f"Build started for {options.title!r}.")
    return handle.job_id


def job_status(request) -> dict[str, Any]:
    """Return the build job the Projects page should show.

    With no build_job parameter it returns the newest job: an active build if
    one is running (so a page refresh shows live progress), otherwise the
    newest finished build (so a page reload keeps the last result). With a
    build_job parameter it returns that specific job, finalizing it as failed
    when its reader has gone.
    """
    job_id = request.GET.get("build_job", "").strip()
    if not job_id:
        return summary_for_template(default_job())
    from apps.projects.builds import finalize_stale_job, get_job

    job = get_job(job_id)
    if job is None:
        return {}
    if job["status"] in {"Starting", "Running"}:
        finalize_stale_job(job_id)
        job = get_job(job_id) or job
    return summary_for_template(job)


def handle_post(request, project_id, kind):
    action = request.POST.get("action", "")
    if action == "create_project":
        if request.POST.get("auto_build") == "on":
            return auto_build(request)
        project = create_project(**_project_create_kwargs(request))
        return f"Created {project['title']}."
    target_id = request.POST.get("target_project_id", "")
    if action == "update_project":
        update_project(
            target_id,
            title=request.POST.get("title", ""),
            category=request.POST.get("category", ""),
            topic=request.POST.get("topic", ""),
            status=request.POST.get("status", ""),
        )
        return "Project updated."
    if action == "duplicate_project":
        project = duplicate_project(target_id)
        return f"Duplicated project as {project['title']}."
    if action == "delete_project":
        if request.POST.get("confirmed") != "on":
            raise ValueError("Confirm that you want to delete the project record.")
        delete_project(target_id)
        return "Project record deleted; project files were preserved."
    return None


def build_context(request, selected_project, kind, page):
    # The web form sends the stem (without ".onnx") so it matches the
    # pipeline's voice lookup, which accepts the stem or the full file name.
    return {
        "voice_models": [model_stem(m) for m in list_voice_models()],
        "build_job": job_status(request),
    }
