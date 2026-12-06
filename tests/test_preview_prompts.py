"""Tests for the offline prompt preview (tools/preview_prompts.py)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tools import image_backends

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "preview_prompts.py"

BEATS = [
    {"kind": "road", "note": "small figure on a mud road into fog | scene 1: matched words: road"},
    {"kind": "pond", "note": "water edge, a reflection that is not his"},
]


def test_format_preview_shows_style_and_every_scene():
    style = image_backends.Style(prompt="ink wash", lora="ink.safetensors", lora_strength=0.8)
    lines = image_backends.format_preview(BEATS, style=style, backend="comfy")
    text = "\n".join(lines)

    assert "style prompt: ink wash" in text
    assert "style LoRA: ink.safetensors (strength 0.8)" in text
    assert "[01] road" in text and "[02] pond" in text
    assert "small figure on a mud road into fog" in text
    assert "scene 1" not in text
    # Each scene gets the shared style words.
    assert text.count("ink wash") == 3  # header + two prompts


def test_format_preview_notes_that_pillow_ignores_prompts():
    lines = image_backends.format_preview(BEATS[:1], backend="pillow")
    assert lines[0] == "backend: pillow"
    assert any("pillow backend ignores these text prompts" in line for line in lines)


def test_format_preview_rejects_unknown_backend():
    import pytest

    with pytest.raises(ValueError, match="Unknown image backend"):
        image_backends.format_preview(BEATS, backend="nope")


def _run(*args: str, env: dict | None = None):
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT), **(env or {})},
    )


def test_cli_prints_a_styled_prompt_per_scene(tmp_path, monkeypatch):
    monkeypatch.delenv("COMFY_STYLE_PROMPT", raising=False)
    monkeypatch.delenv("COMFY_LORA", raising=False)
    beats_file = tmp_path / "beats.json"
    beats_file.write_text(
        json.dumps({"style": {"prompt": "muted teal shadows"}, "beats": BEATS}),
        encoding="utf-8",
    )

    result = _run("--beats-file", str(beats_file), "--backend", "comfy",
                  env={"COMFY_STYLE_PROMPT": "", "COMFY_LORA": ""})

    assert result.returncode == 0, result.stdout + result.stderr
    assert "backend: comfy" in result.stdout
    assert "style prompt: muted teal shadows" in result.stdout
    assert "[01] road" in result.stdout and "[02] pond" in result.stdout
    assert "2 scene prompt(s); nothing was generated." in result.stdout


def test_cli_reports_a_bad_beats_file(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"style": "ink wash", "beats": BEATS}), encoding="utf-8")

    result = _run("--beats-file", str(bad))

    assert result.returncode == 2
    assert "error:" in result.stderr
    assert "style" in result.stderr
