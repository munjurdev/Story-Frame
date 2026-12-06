"""Tests for the pluggable still backend (tools/image_backends.py).

The ComfyUI tests run against a tiny in-process HTTP server that speaks the
same three endpoints the build uses (/object_info, /prompt, /history, /view),
so they need no GPU, model or network.
"""
from __future__ import annotations

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image

from tools import image_backends


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), (10, 20, 30)).save(buffer, "PNG")
    return buffer.getvalue()


class FakeComfy:
    """A stand-in ComfyUI: records prompts and serves one PNG per job."""

    def __init__(self) -> None:
        self.prompts: list[dict] = []
        self.fail = False
        self.checkpoints = ["turbo.safetensors"]
        self.png = _png_bytes()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> "FakeComfy":
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:  # keep test output clean
                pass

            def _send(self, code: int, payload: bytes, content_type: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def _json(self, code: int, payload: dict) -> None:
                self._send(code, json.dumps(payload).encode(), "application/json")

            def do_POST(self) -> None:
                if fake.fail:
                    self._json(500, {"error": "sampler exploded"})
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                fake.prompts.append(body)
                self._json(200, {"prompt_id": f"p{len(fake.prompts)}"})

            def do_GET(self) -> None:
                if self.path.startswith("/object_info/"):
                    self._json(200, {
                        "CheckpointLoaderSimple": {
                            "input": {"required": {"ckpt_name": [fake.checkpoints]}}
                        }
                    })
                elif self.path.startswith("/history/"):
                    prompt_id = self.path.rsplit("/", 1)[-1]
                    self._json(200, {
                        prompt_id: {
                            "status": {"status_str": "success"},
                            "outputs": {"9": {"images": [{
                                "filename": "storyframe_0001.png",
                                "subfolder": "",
                                "type": "output",
                            }]}},
                        }
                    })
                elif self.path.startswith("/view"):
                    self._send(200, fake.png, "image/png")
                else:
                    self._json(404, {"error": "not found"})

        return Handler


@pytest.fixture
def comfy(monkeypatch):
    with FakeComfy() as server:
        monkeypatch.setenv("IMAGE_BACKEND", "comfy")
        monkeypatch.setenv("COMFY_URL", server.url)
        monkeypatch.setenv("COMFY_POLL_SECONDS", "0.01")
        monkeypatch.delenv("COMFY_CHECKPOINT", raising=False)
        yield server


BEATS = [
    {"kind": "road", "note": "small figure on a mud road into fog | scene 1: matched words: road"},
    {"kind": "pond", "note": "water edge, a reflection that is not his"},
]


def test_pillow_is_the_default(tmp_path, monkeypatch):
    monkeypatch.delenv("IMAGE_BACKEND", raising=False)
    result = image_backends.generate(BEATS, tmp_path, resolution=(1920, 1080))
    assert result.backend == "pillow"
    assert [p.name for p in result.paths] == ["scene_01.png", "scene_02.png"]
    for path in result.paths:
        assert path.is_file() and path.stat().st_size > 5_000


def test_comfy_backend_downloads_one_still_per_beat(tmp_path, comfy):
    result = image_backends.generate(BEATS, tmp_path, resolution=(1920, 1080))

    assert result.backend == "comfy"
    assert [p.name for p in result.paths] == ["scene_01.png", "scene_02.png"]
    assert all(p.read_bytes() == comfy.png for p in result.paths)
    assert len(comfy.prompts) == 2

    first = comfy.prompts[0]["prompt"]
    positive = first["6"]["inputs"]["text"]
    # The log-only "| scene N:" suffix must not leak into the image prompt.
    assert "small figure on a mud road into fog" in positive
    assert "scene 1" not in positive
    assert "cinematic film still" in positive
    assert first["4"]["inputs"]["ckpt_name"] == "turbo.safetensors"
    # ~1 MP at the film's aspect ratio, not 1920x1080.
    assert (first["5"]["inputs"]["width"], first["5"]["inputs"]["height"]) == (1024, 576)
    # Different scenes get different seeds.
    assert first["3"]["inputs"]["seed"] != comfy.prompts[1]["prompt"]["3"]["inputs"]["seed"]


def test_comfy_checkpoint_can_be_pinned_by_env(tmp_path, comfy, monkeypatch):
    monkeypatch.setenv("COMFY_CHECKPOINT", "dreamshaper.safetensors")
    image_backends.generate(BEATS[:1], tmp_path, resolution=(1080, 1920))
    workflow = comfy.prompts[0]["prompt"]
    assert workflow["4"]["inputs"]["ckpt_name"] == "dreamshaper.safetensors"
    assert (workflow["5"]["inputs"]["width"], workflow["5"]["inputs"]["height"]) == (576, 1024)


def test_shared_style_prompt_is_added_to_every_scene(tmp_path, comfy, monkeypatch):
    monkeypatch.setenv("COMFY_STYLE_PROMPT", "hand-painted, muted teal shadows")
    image_backends.generate(BEATS[:2], tmp_path, resolution=(1920, 1080))

    for posted in comfy.prompts:
        positive = posted["prompt"]["6"]["inputs"]["text"]
        assert "hand-painted, muted teal shadows" in positive
        assert positive.count("cinematic film still") == 1
    # The shared style sits before the fixed visual-bible suffix.
    assert positive.index("muted teal shadows") < positive.index("cinematic film still")


def test_explicit_style_wins_over_env(tmp_path, comfy, monkeypatch):
    monkeypatch.setenv("COMFY_STYLE_PROMPT", "from the environment")
    style = image_backends.Style(prompt="from the beats file")
    image_backends.generate(BEATS[:1], tmp_path, resolution=(1920, 1080), style=style)
    positive = comfy.prompts[0]["prompt"]["6"]["inputs"]["text"]
    assert "from the beats file" in positive
    assert "from the environment" not in positive


def test_shared_lora_is_wired_into_the_workflow(tmp_path, comfy):
    style = image_backends.Style(lora="cozy_anime.safetensors", lora_strength=0.7)
    image_backends.generate(BEATS[:1], tmp_path, resolution=(1920, 1080), style=style)

    workflow = comfy.prompts[0]["prompt"]
    loader = workflow["10"]
    assert loader["class_type"] == "LoraLoader"
    assert loader["inputs"]["lora_name"] == "cozy_anime.safetensors"
    assert loader["inputs"]["strength_model"] == 0.7
    assert loader["inputs"]["strength_clip"] == 0.7
    # Both the sampler and the text encoders must run through the LoRA.
    assert workflow["3"]["inputs"]["model"] == ["10", 0]
    assert workflow["6"]["inputs"]["clip"] == ["10", 1]
    assert workflow["7"]["inputs"]["clip"] == ["10", 1]


def test_no_lora_keeps_the_plain_checkpoint_path(tmp_path, comfy):
    image_backends.generate(BEATS[:1], tmp_path, resolution=(1920, 1080))
    workflow = comfy.prompts[0]["prompt"]
    assert "10" not in workflow
    assert workflow["3"]["inputs"]["model"] == ["4", 0]


def test_style_from_mapping_fills_blanks_from_fallback():
    fallback = image_backends.Style(prompt="env prompt", lora="env.safetensors", lora_strength=0.5)
    style = image_backends.Style.from_mapping({"lora_strength": 1.4}, fallback)
    assert style.prompt == "env prompt"
    assert style.lora == "env.safetensors"
    assert style.lora_strength == 1.4
    with pytest.raises(ValueError, match="lora_strength"):
        image_backends.Style.from_mapping({"lora_strength": "heavy"})


def test_beats_file_accepts_a_shared_style_block(tmp_path, monkeypatch):
    from tools.make_project import read_beats_file

    monkeypatch.delenv("COMFY_STYLE_PROMPT", raising=False)
    monkeypatch.delenv("COMFY_LORA", raising=False)

    plain = tmp_path / "plain.json"
    plain.write_text(json.dumps(BEATS), encoding="utf-8")
    beats, style = read_beats_file(plain)
    assert len(beats) == 2 and style.prompt == ""

    styled = tmp_path / "styled.json"
    styled.write_text(json.dumps({
        "style": {"prompt": "ink wash", "lora": "ink.safetensors", "lora_strength": 0.8},
        "beats": BEATS,
    }), encoding="utf-8")
    beats, style = read_beats_file(styled)
    assert len(beats) == 2
    assert style == image_backends.Style(prompt="ink wash", lora="ink.safetensors", lora_strength=0.8)

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"style": "ink wash", "beats": BEATS}), encoding="utf-8")
    with pytest.raises(SystemExit, match="style"):
        read_beats_file(bad)


def test_comfy_failure_falls_back_to_pillow(tmp_path, comfy):
    comfy.fail = True
    lines: list[str] = []
    result = image_backends.generate(BEATS, tmp_path, resolution=(1920, 1080), log=lines.append)

    assert result.backend == "pillow"
    assert [p.name for p in result.paths] == ["scene_01.png", "scene_02.png"]
    assert all(p.stat().st_size > 5_000 for p in result.paths)
    assert any("ComfyUI backend failed" in line for line in lines)
    assert any("falling back to the built-in Pillow" in line for line in lines)


def test_unknown_backend_is_rejected(monkeypatch):
    monkeypatch.setenv("IMAGE_BACKEND", "dalle")
    with pytest.raises(ValueError, match="Unknown image backend"):
        image_backends.resolve_backend()
    with pytest.raises(ValueError, match="Unknown image backend"):
        image_backends.generate(BEATS, Path("unused"), resolution=(1920, 1080))


def test_comfy_size_keeps_aspect_ratio():
    assert image_backends.comfy_size((1920, 1080)) == (1024, 576)
    assert image_backends.comfy_size((1280, 720)) == (1024, 576)
    assert image_backends.comfy_size((1080, 1920)) == (576, 1024)
