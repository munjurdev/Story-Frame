"""Prompt and backend configuration for scene stills.

This is the shared, dependency-light half of the image pipeline: the text a
scene turns into, the style applied to every still, and the environment settings
that choose a backend. ``tools/image_backends.py`` builds on it to talk to
ComfyUI, and the Scene Editor uses it to preview prompts in the browser.

Keeping it here (instead of in ``tools``) means the Django app can show the same
prompts the build sends without importing the renderer.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_PILLOW = "pillow"
BACKEND_COMFY = "comfy"
BACKENDS = (BACKEND_PILLOW, BACKEND_COMFY)

DEFAULT_COMFY_URL = "http://127.0.0.1:8188"

#: Appended to every prompt so one film keeps one look. The Pillow painter uses
#: the same visual bible (cold base, one warm key light from the left).
STYLE_SUFFIX = (
    "cinematic film still, wide establishing composition, cold desaturated palette, "
    "one warm key light from the left, layered depth, thin ground fog, fine film "
    "grain, no text, no watermark"
)

NEGATIVE_PROMPT = (
    "text, watermark, logo, signature, frame, border, low quality, blurry, "
    "oversaturated, cartoon, extra limbs, deformed hands, duplicate, collage"
)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class Style:
    """Look settings shared by every still in one film.

    A LoRA (with strength) plus a few style words keeps separate prompts from
    drifting apart, which is the main weakness of rendering scene by scene.
    """

    prompt: str = ""
    lora: str | None = None
    lora_strength: float = 1.0

    @classmethod
    def from_mapping(cls, data: dict | None, fallback: "Style | None" = None) -> "Style":
        """Read a style block, filling anything it leaves out from `fallback`."""
        fallback = fallback or cls()
        if not data:
            return fallback
        if not isinstance(data, dict):
            raise ValueError("The shared 'style' block must be an object.")
        raw_strength = data.get("lora_strength", fallback.lora_strength)
        try:
            strength = float(raw_strength)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid style lora_strength: {raw_strength!r}") from None
        return cls(
            prompt=str(data.get("prompt") or "").strip() or fallback.prompt,
            lora=str(data.get("lora") or "").strip() or fallback.lora,
            lora_strength=strength,
        )


def style_from_env() -> Style:
    """The shared style configured with COMFY_* environment variables."""
    return Style(
        prompt=(os.getenv("COMFY_STYLE_PROMPT") or "").strip(),
        lora=(os.getenv("COMFY_LORA") or "").strip() or None,
        lora_strength=_env_float("COMFY_LORA_STRENGTH", 1.0),
    )


def configured_backend() -> str:
    """The backend named by ``IMAGE_BACKEND`` (Pillow when unset)."""
    return (os.getenv("IMAGE_BACKEND") or BACKEND_PILLOW).strip().lower()


def resolve_backend(name: str | None = None) -> str:
    """Validate a backend name, falling back to the configured one."""
    value = (name or configured_backend()).strip().lower()
    if value not in BACKENDS:
        raise ValueError(
            f"Unknown image backend '{value}'. Use one of: {', '.join(BACKENDS)}."
        )
    return value


def comfy_url(url: str | None = None) -> str:
    """The ComfyUI base URL, without a trailing slash."""
    return (url or os.getenv("COMFY_URL") or DEFAULT_COMFY_URL).strip().rstrip("/")


def describe(backend: str | None = None) -> str:
    """A short label for build logs and pages, e.g. ``comfy (http://127.0.0.1:8188)``."""
    name = resolve_backend(backend)
    if name == BACKEND_COMFY:
        return f"{name} ({comfy_url()})"
    return name


def prompt_from_beat(beat: dict, style: Style | None = None) -> str:
    """Build one image prompt from a beat dict and the film's shared style.

    The beat ``note`` written by ``tools/beats_by_text.py`` carries a
    ``| scene N: matched words: ...`` suffix for the build log; drop it, it is
    not part of the picture. A beat may also set ``prompt`` to override the note.
    """
    style = style or Style()
    subject = str(beat.get("prompt") or "").strip()
    if not subject:
        note = str(beat.get("note") or "")
        subject = note.split("| scene ", 1)[0].strip()
    if not subject:
        subject = "a quiet night landscape with fog and a single warm light"
    parts = [subject]
    if style.prompt:
        parts.append(style.prompt)
    parts.append(STYLE_SUFFIX)
    return ", ".join(parts)


def load_beats_file(path: Path) -> tuple[list[dict], Style]:
    """Read a beats file: a plain list, or {"style": {...}, "beats": [...]}.

    Raises ValueError with a readable message so both the build and the preview
    command can report the same problem.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read beats file {path}: {exc}") from exc
    if isinstance(data, dict):
        raw_beats = data.get("beats")
        raw_style = data.get("style")
    elif isinstance(data, list):
        raw_beats, raw_style = data, None
    else:
        raise ValueError("A beats file must be a JSON list, or an object with 'beats'.")
    if not isinstance(raw_beats, list) or not raw_beats:
        raise ValueError("The beats file has no beats.")
    for beat in raw_beats:
        if not isinstance(beat, dict) or "kind" not in beat:
            raise ValueError("Every beat needs a 'kind'.")
    return raw_beats, Style.from_mapping(raw_style, style_from_env())


def format_preview(
    beats: list[dict],
    *,
    style: Style | None = None,
    backend: str | None = None,
) -> list[str]:
    """The exact prompts and shared style the build would send, one per scene."""
    name = resolve_backend(backend)
    style = style if style is not None else style_from_env()
    lines = [f"backend: {describe(name)}"]
    lines.append(f"style prompt: {style.prompt or '(none)'}")
    if style.lora:
        lines.append(f"style LoRA: {style.lora} (strength {style.lora_strength:g})")
    else:
        lines.append("style LoRA: (none)")
    if name != BACKEND_COMFY:
        lines.append(
            "note: the pillow backend ignores these text prompts; they apply to comfy."
        )
    lines.append("")
    for index, beat in enumerate(beats, start=1):
        lines.append(f"[{index:02d}] {beat.get('kind', '?')}")
        lines.append(f"     {prompt_from_beat(beat, style)}")
    return lines
