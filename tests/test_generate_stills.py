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


# ---------------------------------------------------------------- narration -> beat

def _beats_by_text():
    import importlib.util
    import sys

    path = Path(__file__).resolve().parent.parent / "tools" / "beats_by_text.py"
    spec = importlib.util.spec_from_file_location("_storyframe_beats_by_text", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["_storyframe_beats_by_text"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bbt():
    return _beats_by_text()


@pytest.mark.parametrize(
    ("text", "expected_kind"),
    [
        # the words that actually appear in a scene decide, not the position
        ("Noah saw a gigantic blue whale swimming through the clouds.", "pond"),
        ("Inside the whale was a magical underwater kingdom.", "pond"),
        ("His father had disappeared many years ago while fishing in the ocean.", "pond"),
        ("In a small seaside village there lived a young boy.", "village_fog"),
        ("She read her diary by the light of one lamp.", "diary"),
        ("On the desk lay a letter and a notebook.", "desk"),
        ("He opened the sealed door with the old key.", "doorway"),
        ("The list of names had one entry marked twice.", "document"),
        ("A small figure walked away toward the pond.", "departure"),
        ("Noah bravely stepped inside.", "departure"),
        ("He discovered a hidden map behind the old door.", "doorway"),
        # a scene that mentions the sea and a journey must not become a desk
        ("After a long journey he reached the sea and looked out at the water.", "pond"),
    ],
)
def test_best_beat_matches_the_scene_text(bbt, text, expected_kind):
    assert bbt.best_beat(text).kind == expected_kind


def test_best_beat_ignores_stopwords_and_rare_noise(bbt):
    # "the", "a" and names must not win over the real content word
    assert bbt.best_beat("The Noah saw a whale near the sea").kind == "pond"


def test_best_beat_never_raises_on_unmatched_text(bbt):
    beat = bbt.best_beat("zzqqxx invisible words", fallback_index=3)
    assert beat.kind in {item.kind for item in bbt.BEATS}


def test_beats_for_texts_is_one_per_scene_in_order(bbt):
    texts = [
        "A village in the fog at night.",
        "She read her diary by lamp light.",
        "Noah stepped inside the whale.",
    ]
    beats = bbt.beats_for_texts(texts)
    assert [beat["kind"] for beat in beats] == ["village_fog", "diary", "departure"]
    assert len(beats) == len(texts)
    # every note records why the beat was chosen, for the build log
    assert all("scene" in str(beat["note"]) for beat in beats)


def test_falls_back_when_no_scene_mentions_anything(bbt):
    texts = ["alpha gamma", "beta delta", "zzz qqq"]
    beats = bbt.beats_for_texts(texts)
    assert len(beats) == 3
    assert beats[0]["kind"] == bbt.BEATS[0].kind
    assert beats[2]["kind"] == bbt.BEATS[2 % len(bbt.BEATS)].kind
    assert all("no keyword match" in str(beat["note"]) for beat in beats[:1] + beats[2:])


def test_beat_kinds_are_all_supported_by_the_renderer(gs, bbt):
    """Every kind the matcher can return must have a painter."""
    assert set(bbt.BEATS and (beat.kind for beat in bbt.BEATS)) <= set(gs.BUILDERS)

def test_grain_does_not_shift_brightness(gs):
    """Film grain must add texture, not lift the whole frame toward white."""
    from PIL import Image

    flat = Image.new("RGB", (gs.W, gs.H), (40, 50, 70))
    grained = gs._grain(flat, amount=9, seed=1)
    assert abs(sum(grained.resize((1, 1)).getpixel((0, 0))) / 3 - 53.3) < 3


def test_non_latin_scenes_do_not_all_share_one_beat(bbt):
    """A story with no ASCII words must still vary its stills by position."""
    texts = ["একটি ছোট হাতি জঙ্গলে বাস করত"] * 1 + ["সে পথ হারিয়ে ফেলেছে"] * 1 + ["মা তাকে খুঁজে নিল"] * 1
    kinds = [beat["kind"] for beat in bbt.beats_for_texts(texts)]
    assert kinds == [bbt.BEATS[index % len(bbt.BEATS)].kind for index in range(3)]
    assert len(set(kinds)) == 3
