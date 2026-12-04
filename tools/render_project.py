"""
Start the 1080p cinematic render and wait for it in THIS process so the
renderer's background thread is never killed by an early exit.

Run with: PYTHONPATH=. venv/Scripts/python tools/render_project.py
"""
from __future__ import annotations

import os
import sys
import time

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")

import django  # noqa: E402

django.setup()

from apps.rendering.models import RenderJob  # noqa: E402
from apps.rendering.renderer import start_render  # noqa: E402

PROJECT_ID = "af392807-98f4-4785-857b-e135916a4d8f"
KIND = "long"
RESOLUTION = "1080p"
PRESET = "High Quality"


def main() -> int:
    print("starting render...")
    job_id = start_render(
        PROJECT_ID,
        KIND,
        resolution=RESOLUTION,
        preset=PRESET,
        burn_subtitles=True,
        require_visuals=True,
    )
    print("job:", job_id)
    while True:
        job = RenderJob.objects.filter(pk=job_id).first()
        if job is None:
            print("job disappeared")
            return 1
        print(
            f"  {job.status:<10} progress={job.progress:>5.1f}% "
            f"scene={job.current_scene} eta={job.eta_seconds}s"
        )
        if job.status in ("Completed", "Failed", "Cancelled"):
            break
        time.sleep(5)
    print("final:", job.status, "progress", job.progress)
    if job.error_message:
        print("error:", job.error_message[:2000])
    return 0 if job.status == "Completed" else 2


if __name__ == "__main__":
    sys.exit(main())
