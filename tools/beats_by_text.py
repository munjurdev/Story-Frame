"""
Match a scene's narration text to an illustration beat.

The built-in beat table used to be applied positionally: scene 1 got the first
beat, scene 2 the second, and once the table ran out it cycled. That had nothing
to do with what the scene actually says.

This module replaces the positional lookup with keyword matching. Every beat
declares the English words that hint at it; a scene's narration is scored
against each beat and the best-scoring beat is used. It is deliberately plain
word matching, not language understanding: it is fast, offline, deterministic,
and easy to read. What it cannot do is understand a sentence, so the word lists
are the whole skill.

If nothing in a scene matches, the caller falls back to a beat chosen from the
scene's position in the old table, so a build can never fail because one word
was missing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: Words that are ignored when matching: they appear in nearly every scene and
#: would otherwise decide the result. Kept as a set of whole lowercased words.
_STOPWORDS = frozenset(
    """
    a an the and or but if then than that this these those of in on at to for from
    with without into onto over under by as is are was were be been being it its it's
    he she they them his her their we you i my me his not no do does did have has had
    had have having one two three first last new old some any all more most very just
    now then there here when while during after before until because so such can could
    would should will shall may might must about above below up down out off again once
    ever never always sometimes
    """.split()
)

_WORD_RE = re.compile(r"[a-z][a-z'\-]+")


def _words(text: str) -> set[str]:
    """Lowercase, split into words, drop stopwords and very short tokens."""
    return {
        word
        for word in _WORD_RE.findall(text.lower())
        if len(word) > 2 and word not in _STOPWORDS
    }


@dataclass(frozen=True)
class Beat:
    """A still type and the words that hint at it."""

    kind: str
    note: str
    #: Keywords are the only signal used to match. Lowercase, one per word;
    #: singular and plural forms should both be listed explicitly.
    words: tuple[str, ...]


#: One entry per still the generator can paint. `words` is chosen from the
#: vocabulary a story is likely to use, not from the built-in sample script.
BEATS: tuple[Beat, ...] = (
    Beat(
        "village_fog",
        "far mist, silent rooftops, night, one warm window",
        (
            "village", "villages", "town", "towns", "hamlet", "houses", "rooftop",
            "rooftops", "roof", "fog", "mist", "haze", "silence", "empty", "ruins",
            "window", "windows", "doorway", "doors", "street", "streets", "field",
            "fields", "well", "church", "cottage", "camp", "settlement",
        ),
    ),
    Beat(
        "desk",
        "journalist at worktable, cold window, lamp",
        (
            "desk", "table", "worktable", "notebook", "papers", "paper", "letter",
            "letters", "lamp", "typewriter", "computer",
            "laptop", "office", "study", "workspace", "records", "archive", "ledger",
        ),
    ),
    Beat(
        "document",
        "list of names, one marked twice",
        (
            "document", "documents", "list", "lists", "names", "record", "records",
            "file", "files", "page", "pages", "evidence", "ledger", "register",
            "signature", "signatures", "date", "dates", "certificate", "said", "certificate",
        ),
    ),
    Beat(
        "road",
        "small figure on a mud road into fog",
        (
            "road", "roads", "path", "paths", "trail", "trails", "walk", "walking",
            "journey", "route", "way", "gate", "bridge", "shore", "street",
            "streets", "track", "tracks", "dirt", "mud", "woods", "wilderness",
        ),
    ),
    Beat(
        "house_dusk",
        "old house, open door, warm light",
        (
            "house", "houses", "home", "homes", "cottage", "cottages", "mansion",
            "palace", "room", "rooms", "dusk", "evening", "sunset", "fireplace",
            "chimney", "chimneys", "attic", "basement", "cellar", "kitchen", "bedroom",
        ),
    ),
    Beat(
        "photographs",
        "shelf of old frames, one face-out and brightly lit, a figure partly in the foreground",
        (
            "photograph", "photographs", "photo", "photos", "picture", "pictures",
            "frame", "frames", "portrait", "portraits", "shelf", "shelves", "album",
            "polaroid", "polaroids", "snapshot", "snapshots", "gallery", "mirror",
        ),
    ),
    Beat(
        "doorway",
        "sealed door, wax seal, hidden map hint",
        (
            "door", "doors", "sealed", "seal", "wax", "locked", "lock", "key",
            "secret", "hidden", "hint", "trap", "vault", "cave", "cave", "tunnel",
            "cellar", "stairs", "staircase", "passage", "hiding", "hid",
        ),
    ),
    Beat(
        "diary",
        "reading by one lamp, dark room, bookshelves behind",
        (
            "diary", "book", "books", "bookshelf", "bookshelves", "shelf", "read",
            "reading", "write", "writing", "written", "page", "pages", "note",
            "notes", "story", "stories", "journal", "notebook", "legacy",
        ),
    ),
    Beat(
        "torn_page",
        "close-up of torn paper",
        (
            "torn", "tear", "torn", "rip", "ripped", "ripped", "page", "paper",
            "papers", "scrap", "scraps", "fragment", "fragments", "shred", "shreds",
        ),
    ),
    Beat(
        "pond",
        "water edge, a reflection that is not his",
        (
            "pond", "ponds", "lake", "lakes", "water", "river", "rivers", "stream",
            "streams", "sea", "ocean", "beach", "wade", "wading", "shore", "reflect",
            "reflection", "reflections", "ripple", "ripples", "dock", "boat", "boats",
            "swim", "swimming", "swam", "rain", "mist", "fog", "underwater",
        ),
    ),
    Beat(
        "departure",
        "figure walking away toward the pond",
        (
            "leave", "leaving", "depart", "departure", "departed", "walk", "walking",
            "walked", "step", "steps", "return", "returned", "home", "go", "goes",
            "going", "journey", "toward", "towards", "away", "farewell", "alone",
            "inside",
        ),
    ),
)

_BY_KIND = {beat.kind: beat for beat in BEATS}


def best_beat(
    text: str,
    *,
    fallback_index: int = 0,
) -> Beat:
    """Return the best matching beat for a scene's narration.

    Scores are counts of distinct matching keywords, so a scene that mentions
    "whale" and "sea" beats a scene that mentions only "sea". Ties go to the
    earliest beat in the table, which keeps the result stable across runs. When
    nothing matches at all, `fallback_index` picks a beat instead of failing.
    """
    scene_words = _words(text)
    if not scene_words:
        # Text with no ASCII words at all (a non-Latin script, for example)
        # still gets the positional beat, so a film's stills vary instead of
        # every scene collapsing onto one painting.
        return _BY_KIND[BEATS[fallback_index % len(BEATS)].kind]

    best: Beat | None = None
    best_score = 0
    for beat in BEATS:
        # Count every occurrence, not just distinct words: "walk" and "walking"
        # are separate entries, and a passage that walks twice is a walk.
        hits = {word for word in beat.words if word in scene_words}
        if len(hits) > best_score:
            best, best_score = beat, len(hits)

    if best is not None:
        return best
    return _BY_KIND[BEATS[fallback_index % len(BEATS)].kind]


def beats_for_texts(texts: list[str]) -> list[dict[str, object]]:
    """Turn per-scene narration into the still list the generator expects.

    Returns one beat dict per input, in the same order, each with a `note`
    explaining why it was chosen so the build log shows the mapping.
    """
    beats: list[dict[str, object]] = []
    for index, text in enumerate(texts):
        scene_words = _words(text)
        beat = best_beat(text, fallback_index=index)
        hits = sorted(scene_words.intersection(beat.words))
        if hits:
            why = f"matched words: {', '.join(hits[:4])}"
        else:
            why = "no keyword match; kept the table position"
        beats.append(
            {
                "kind": beat.kind,
                "note": f"{beat.note} | scene {index + 1}: {why}",
            }
        )
    return beats