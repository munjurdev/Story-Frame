"""
Pluggable still-image backends for the film build.

Two backends exist, chosen with the ``IMAGE_BACKEND`` environment variable or
``--image-backend`` on the command line:

``pillow`` (default)
    ``tools/generate_stills.py`` paints every still offline. Deterministic,
    fast, no model, no network. This is what a normal build uses.

``comfy``
    A local `ComfyUI <https://github.com/comfyanonymous/ComfyUI>`_ server
    renders each still from a text prompt built from the scene's beat note.
    ComfyUI keeps its own Python environment (and its own torch install), so
    this project stays Pillow-only; nothing heavy is added to
    ``requirements.txt``. Any SD/SDXL/Flux checkpoint installed in ComfyUI can
    be used, but the defaults (8 steps, CFG 2.5, no fixed sampler tricks) are
    chosen for fast turbo/LCM checkpoints.

If the ComfyUI server is unreachable or returns an error, the build logs a
warning and falls back to the Pillow painter for the whole film, so a
misconfigured optional backend can never fail a build.

Environment variables::

    IMAGE_BACKEND=pillow|comfy      (default: pillow)
    COMFY_URL=http://127.0.0.1:8188
    COMFY_CHECKPOINT=model.safetensors   (default: first checkpoint the server lists)
    COMFY_STEPS=8
    COMFY_CFG=2.5
    COMFY_SEED=1000
    COMFY_TIMEOUT_SECONDS=600       per image, wall clock
    COMFY_STYLE_PROMPT=             extra style words added to every scene
    COMFY_LORA=                     LoRA filename installed in ComfyUI
    COMFY_LORA_STRENGTH=1.0

A beats file can carry the same shared style for the whole film, which beats
per-scene prompts for consistency. Both forms are accepted::

    [{"kind": "road", "note": "..."}]                 # plain list (old format)
    {"style": {...}, "beats": [{"kind": "road", ...}]}  # with shared style

The ``style`` block may set ``prompt``, ``lora`` and ``lora_strength``. Values
in the file win; anything the file leaves out still comes from the environment.
"""

from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

from core.image_prompts import (  # noqa: F401 - re-exported for callers
    BACKEND_COMFY,
    BACKEND_PILLOW,
    BACKENDS,
    DEFAULT_COMFY_URL,
    NEGATIVE_PROMPT,
    STYLE_SUFFIX,
    Style,
    comfy_url,
    configured_backend,
    describe,
    format_preview,
    load_beats_file,
    prompt_from_beat,
    resolve_backend,
    style_from_env,
)
from tools import generate_stills


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def comfy_size(resolution: tuple[int, int], long_side: int = 1024) -> tuple[int, int]:
    """A diffusion-friendly size for a target resolution.

    Diffusion models are trained near 1 MP, so generating 1920x1080 directly
    gives duplicated subjects. Generate the same aspect ratio at ~1 MP and let
    the build upscale with Lanczos. Both sides are multiples of 8.
    """
    width, height = resolution
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid resolution: {resolution!r}")
    scale = long_side / max(width, height)
    return (
        max(64, int(round(width * scale / 8)) * 8),
        max(64, int(round(height * scale / 8)) * 8),
    )


def build_workflow(
    prompt: str,
    *,
    checkpoint: str,
    width: int,
    height: int,
    seed: int,
    steps: int,
    cfg: float,
    negative: str = NEGATIVE_PROMPT,
    lora: str | None = None,
    lora_strength: float = 1.0,
) -> dict:
    """A minimal ComfyUI API workflow: checkpoint -> prompt -> sampler -> PNG.

    A shared style LoRA, when set, sits between the checkpoint and both the
    sampler and the text encoders so every scene is painted through it.
    """
    if lora:
        model_ref, clip_ref = ["10", 0], ["10", 1]
    else:
        model_ref, clip_ref = ["4", 0], ["4", 1]
    workflow = {
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": "euler",
                "scheduler": "normal",
                "denoise": 1.0,
                "model": model_ref,
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "4": {
            "class_type": "CheckpointLoaderSimple",
            "inputs": {"ckpt_name": checkpoint},
        },
        "5": {
            "class_type": "EmptyLatentImage",
            "inputs": {"width": width, "height": height, "batch_size": 1},
        },
        "6": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": prompt, "clip": clip_ref},
        },
        "7": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": negative, "clip": clip_ref},
        },
        "8": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["3", 0], "vae": ["4", 2]},
        },
        "9": {
            "class_type": "SaveImage",
            "inputs": {"filename_prefix": "storyframe", "images": ["8", 0]},
        },
    }
    if lora:
        workflow["10"] = {
            "class_type": "LoraLoader",
            "inputs": {
                "lora_name": lora,
                "strength_model": lora_strength,
                "strength_clip": lora_strength,
                "model": ["4", 0],
                "clip": ["4", 1],
            },
        }
    return workflow


class ComfyClient:
    """The small part of the ComfyUI HTTP API the build needs."""

    def __init__(
        self,
        url: str,
        *,
        timeout: float = 600.0,
        poll: float = 1.0,
        session: requests.Session | None = None,
    ) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.poll = poll
        self.session = session or requests.Session()
        self.client_id = str(uuid.uuid4())
        self._checkpoint: str | None = None

    def checkpoint(self) -> str:
        """The configured checkpoint, or the first one the server advertises."""
        if self._checkpoint is None:
            configured = (os.getenv("COMFY_CHECKPOINT") or "").strip()
            self._checkpoint = configured or self._first_checkpoint()
            if not self._checkpoint:
                raise RuntimeError(
                    "ComfyUI lists no checkpoints. Install one, or set COMFY_CHECKPOINT."
                )
        return self._checkpoint

    def _first_checkpoint(self) -> str:
        response = self.session.get(f"{self.url}/object_info/CheckpointLoaderSimple", timeout=30)
        response.raise_for_status()
        try:
            names = response.json()["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(
                "ComfyUI returned an unexpected /object_info response."
            ) from exc
        return str(names[0]) if names else ""

    def submit(self, workflow: dict) -> str:
        """Queue a workflow and return its prompt id."""
        response = self.session.post(
            f"{self.url}/prompt",
            json={"prompt": workflow, "client_id": self.client_id},
            timeout=30,
        )
        response.raise_for_status()
        prompt_id = response.json().get("prompt_id")
        if not prompt_id:
            raise RuntimeError("ComfyUI accepted the workflow but returned no prompt_id.")
        return str(prompt_id)

    def result_images(self, prompt_id: str) -> list[dict]:
        """Poll history until the prompt has output images, or the timeout hits."""
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            response = self.session.get(f"{self.url}/history/{prompt_id}", timeout=30)
            response.raise_for_status()
            entry = (response.json() or {}).get(prompt_id)
            if entry:
                status = entry.get("status") or {}
                if status.get("status_str") == "error":
                    detail = status.get("messages") or "no detail"
                    raise RuntimeError(f"ComfyUI failed this prompt: {detail}")
                images = [
                    image
                    for node in (entry.get("outputs") or {}).values()
                    for image in (node.get("images") or [])
                    if image.get("type", "output") == "output"
                ]
                if images:
                    return images
            time.sleep(max(0.01, self.poll))
        raise TimeoutError(
            f"ComfyUI did not finish a still within {self.timeout:.0f}s "
            f"(prompt {prompt_id}). Raise COMFY_TIMEOUT_SECONDS if the machine is slow."
        )

    def download(self, image: dict, dest: Path) -> Path:
        params = {
            "filename": image.get("filename", ""),
            "subfolder": image.get("subfolder", ""),
            "type": image.get("type", "output"),
        }
        response = self.session.get(f"{self.url}/view", params=params, timeout=60)
        response.raise_for_status()
        dest.write_bytes(response.content)
        return dest


def generate_with_comfy(
    beats: list[dict],
    out_dir: Path,
    resolution: tuple[int, int],
    *,
    url: str | None = None,
    style: Style | None = None,
    log: Callable[..., None] = print,
) -> list[Path]:
    """Render one still per beat through a local ComfyUI server."""
    out_dir.mkdir(parents=True, exist_ok=True)
    style = style if style is not None else style_from_env()
    client = ComfyClient(
        comfy_url(url),
        timeout=_env_float("COMFY_TIMEOUT_SECONDS", 600.0),
        poll=_env_float("COMFY_POLL_SECONDS", 1.0),
    )
    checkpoint = client.checkpoint()
    width, height = comfy_size(resolution)
    steps = _env_int("COMFY_STEPS", 8)
    cfg = _env_float("COMFY_CFG", 2.5)
    seed_base = _env_int("COMFY_SEED", 1000)

    log(
        f"  comfy backend: {client.url}  checkpoint {checkpoint}  "
        f"{width}x{height}  {steps} steps  cfg {cfg}"
    )
    if style.lora:
        log(f"  shared style LoRA: {style.lora} at strength {style.lora_strength:g}")
    if style.prompt:
        log(f"  shared style prompt: {style.prompt}")
    written: list[Path] = []
    for index, beat in enumerate(beats, start=1):
        workflow = build_workflow(
            prompt_from_beat(beat, style),
            checkpoint=checkpoint,
            width=width,
            height=height,
            seed=seed_base + index * 37,
            steps=steps,
            cfg=cfg,
            lora=style.lora,
            lora_strength=style.lora_strength,
        )
        images = client.result_images(client.submit(workflow))
        dest = out_dir / f"scene_{index:02d}.png"
        client.download(images[0], dest)
        written.append(dest)
        log(f"  scene {index:02d} <- comfy     {str(beat.get('kind', '')):<14} {width}x{height}")
    return written


@dataclass(frozen=True)
class GeneratedStills:
    """The files written, plus the backend that actually drew them.

    The two can differ: a ComfyUI failure falls back to Pillow for the whole
    film, and the caller needs the real backend to record the right license.
    """

    paths: list[Path]
    backend: str


def generate(
    beats: list[dict],
    out_dir: Path,
    *,
    resolution: tuple[int, int] | None = None,
    backend: str | None = None,
    url: str | None = None,
    style: Style | None = None,
    log: Callable[..., None] = print,
) -> GeneratedStills:
    """Write one still per beat, using the selected backend with Pillow fallback."""
    name = resolve_backend(backend)
    if name == BACKEND_COMFY:
        if resolution is None:
            raise ValueError("The comfy backend needs a target resolution.")
        try:
            return GeneratedStills(
                generate_with_comfy(beats, out_dir, resolution, url=url, style=style, log=log),
                BACKEND_COMFY,
            )
        except Exception as exc:  # noqa: BLE001 - any backend failure must not kill a build
            log(f"  WARNING: ComfyUI backend failed ({exc}).")
            log("  WARNING: falling back to the built-in Pillow stills. Check COMFY_URL and that ComfyUI is running.")
    return GeneratedStills(generate_stills.generate(beats, out_dir), BACKEND_PILLOW)
