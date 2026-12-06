"""The Scene Editor's "Preview image prompts" panel."""
from __future__ import annotations

from pathlib import Path

from apps.projects.services import create_project
from apps.scenes.services import create_scene

STYLE_PROMPT = "hand-painted, muted teal shadows"
NARRATION = "A lone journalist walks a road into the fog, past an empty village."


def _project(tmp_path: Path, *, scene: bool = True) -> dict:
    project = create_project(
        "Prompt Preview",
        "Unsolved Mysteries",
        "A preview test",
        projects_dir=tmp_path / "projects",
    )
    if scene:
        create_scene(project["id"], "long", NARRATION, duration_seconds=4)
    return project


def _page(project: dict) -> str:
    from django.test import Client

    client = Client(HTTP_HOST="localhost")
    response = client.get(f"/workspace/scenes/?project_id={project['id']}&kind=long")
    assert response.status_code == 200
    return response.content.decode("utf-8")


def test_panel_shows_the_prompts_the_comfy_build_would_send(tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGE_BACKEND", "comfy")
    monkeypatch.setenv("COMFY_URL", "http://127.0.0.1:9999")
    monkeypatch.setenv("COMFY_STYLE_PROMPT", STYLE_PROMPT)
    monkeypatch.delenv("COMFY_LORA", raising=False)

    body = _page(_project(tmp_path))

    assert 'id="image-prompt-preview"' in body
    assert "comfy (http://127.0.0.1:9999)" in body
    assert STYLE_PROMPT in body
    # The scene prompt joins the matched beat note ("village_fog" wins on
    # village/empty/fog) and the shared style.
    assert "far mist, silent rooftops, night, one warm window" in body
    assert "cinematic film still" in body
    assert "Shared style LoRA" in body and "(none" in body
    # The comfy backend does use these prompts, so no Pillow warning.
    assert "ignores these text prompts" not in body


def test_panel_warns_that_pillow_ignores_text_prompts(tmp_path, monkeypatch):
    monkeypatch.delenv("IMAGE_BACKEND", raising=False)
    monkeypatch.delenv("COMFY_STYLE_PROMPT", raising=False)
    monkeypatch.setenv("COMFY_LORA", "ink.safetensors")
    monkeypatch.setenv("COMFY_LORA_STRENGTH", "0.6")

    body = _page(_project(tmp_path))

    assert 'id="image-prompt-preview"' in body
    assert "ignores these text prompts" in body
    assert "ink.safetensors at strength 0.6" in body


def test_panel_is_absent_without_scenes(tmp_path):
    body = _page(_project(tmp_path, scene=False))
    assert 'id="image-prompt-preview"' not in body
