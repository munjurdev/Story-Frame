"""
Print the final still prompt for every scene, without generating an image.

This is the offline check for the comfy backend: it shows the shared style
(prompt and LoRA) and the exact text each scene would send, so prompt problems
are found before a build spends minutes on a GPU.

Run::

    venv/Scripts/python tools/preview_prompts.py --beats-file beats.json
    venv/Scripts/python tools/preview_prompts.py            # built-in demo beats

Nothing is contacted, downloaded or written; a missing ComfyUI server does not
matter here.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import generate_stills, image_backends  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Print each scene's final image prompt and shared style."
    )
    parser.add_argument(
        "--beats-file",
        type=Path,
        default=None,
        help="Beats JSON (plain list, or {style, beats}); default: built-in demo beats",
    )
    parser.add_argument(
        "--backend",
        default=None,
        choices=list(image_backends.BACKENDS),
        help="Which backend's prompts to describe (default: IMAGE_BACKEND or pillow)",
    )
    args = parser.parse_args()

    if args.beats_file:
        try:
            beats, style = image_backends.load_beats_file(args.beats_file)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    else:
        beats = generate_stills.BEATS
        style = image_backends.style_from_env()
        print(f"Using the built-in demo beat list ({len(beats)} beats).\n")

    try:
        lines = image_backends.format_preview(beats, style=style, backend=args.backend)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    for line in lines:
        print(line)
    print(f"\n{len(beats)} scene prompt(s); nothing was generated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
