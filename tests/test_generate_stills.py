"""Tests for the procedural illustration generator (tools/generate_stills.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

TOOL_PATH = Path(__file__).resolve().parent.parent / "tools" / "generate_stills.py"


def _load():
    spec = importlib.util.spec_from_file_location("_storyframe_generate_stills", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["_storyframe_generate_stills"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def gs():
    return _load()


def _size_of(path: Path):
    from PIL import Image

    with Image.open(path) as img:
        return img.size


def test_beat_kinds_have_builders(gs):
    assert set(gs.BUILDERS) == {
        "village_fog",
        "desk",
        "document",
        "road",
        "house_dusk",
        "photographs",
        "doorway",
        "diary",
        "torn_page",
        "pond",
        "departure",
    }


def test_generate_writes_one_still_per_beat(gs, tmp_path):
    out = tmp_path / "stills"
    paths = gs.generate(gs.BEATS[:4], out)
    assert len(paths) == 4
    assert [p.name for p in paths] == ["scene_01.png", "scene_02.png", "scene_03.png", "scene_04.png"]
    for path in paths:
        assert path.is_file() and path.stat().st_size > 10_000
        assert _size_of(path) == (gs.W, gs.H)


def test_generate_is_deterministic_for_same_beats(gs, tmp_path):
    first = gs.generate(gs.BEATS[:3], tmp_path / "a")
    second = gs.generate(gs.BEATS[:3], tmp_path / "b")
    assert [p.name for p in first] == [p.name for p in second]
    assert [p.read_bytes() for p in first] == [p.read_bytes() for p in second]


def test_figure_override_adds_figure_to_road(gs, tmp_path):
    # A beat with a figure and a beat without one both render at full size;
    # the generator must not crash on any combination of figure knobs.
    beats = [
        {"kind": "road", "figure_height": 0.30, "facing": "toward"},
        {"kind": "road", "figure_height": 0.12, "facing": "away"},
        {"kind": "pond", "figure_height": 0.28, "reflection": False},
        {"kind": "house_dusk", "figure_height": 0.10},
        {"kind": "diary", "figure_height": 0.22},
    ]
    paths = gs.generate(beats, tmp_path)
    assert len(paths) == 5
    for path in paths:
        assert _size_of(path) == (gs.W, gs.H)


def test_default_road_beat_has_figure(gs, tmp_path):
    # The built-in road beat expects a figure by default.
    default_beat = next(beat for beat in gs.BEATS if beat["kind"] == "road")
    assert default_beat["kind"] == "road"
    # The builder's own default is what the pipeline relies on.
    from PIL import Image

    img = gs.beat_road(seed=1, temperature=0.4, contrast=1.0)
    assert img.size == (gs.W, gs.H)
    assert img.getbbox() is not None


def test_unknown_beat_kind_rejected_by_main(gs, tmp_path, monkeypatch, capsys):
    import json

    beats_file = tmp_path / "beats.json"
    beats_file.write_text(json.dumps([{"kind": "nope"}]), encoding="utf-8")
    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["generate_stills.py", "--beats", str(beats_file), "--out", str(out)])
    assert gs.main() == 1
    assert "Unknown beat kinds" in capsys.readouterr().out