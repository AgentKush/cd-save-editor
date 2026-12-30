"""The texts: every one the code asks for is there, in every language, and
with the same fields to fill in."""
from __future__ import annotations

import json
import re
from pathlib import Path
from string import Formatter

import pytest

REPO = Path(__file__).resolve().parents[1]
TRANSLATIONS = REPO / "src" / "cdse" / "translations"

#: ``tr("a.key"``, and every other text that looks like a key: many reach
#: ``tr`` through a table, ``PageTexts`` or ``trn``, which adds _one or _many
_TR_RE = re.compile(r"""\btr\(\s*(["'])([^"'{}]+)\1""")
_NAMED_RE = re.compile(
    r"""["']((?:save|maker|settings|about|nav|main|setup|status|dialog|gamedata|update)\.\w+(?:\.\w+)*)["']""")
#: a part of a key, the name of a file, or the start of several keys
_NO_KEY = re.compile(r"save\.save|settings\.(json|invalid_dir|"
                     r"language_applied)|about\.json")


def _load(lang: str) -> dict:
    with open(TRANSLATIONS / f"{lang}.json", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def en() -> dict:
    return _load("en")


def _asked() -> dict[str, str]:
    """The keys in the code, and where one is."""
    out = {}
    for f in sorted((REPO / "src").rglob("*.py")):
        text = f.read_text(encoding="utf-8")
        for m in _TR_RE.finditer(text):
            out[m[2]] = f.name
        for m in _NAMED_RE.finditer(text):
            if not _NO_KEY.fullmatch(m[1]):
                out[m[1]] = f.name
    return out


def test_every_key_in_the_code_has_a_text(en):
    asked = _asked()
    assert len(asked) > 1000
    missing = {k: f for k, f in asked.items()
               if k not in en and not {f"{k}_one", f"{k}_many"} <= set(en)}
    assert not missing


def test_no_text_is_left_over(en):
    asked = set(_asked())
    kept = {k for k in en if k in asked or k == "_language_name"
            or re.sub(r"_(one|many)$", "", k) in asked
            or k.startswith(("settings.", "about."))}
    assert set(en) == kept


def test_only_what_is_about_the_mod_names_the_mod_manager(en):
    """The app has a name of its own; ``{app}`` stands for it."""
    named = {k for k, v in en.items() if "CDUMM" in v}
    for f in TRANSLATIONS.glob("*.json"):
        texts = json.loads(f.read_text(encoding="utf-8"))
        assert {k for k, v in texts.items() if "CDUMM" in v} == named, f.name
        assert not [k for k, v in texts.items()
                    if k not in named and "PAZ" in v], f.name
    assert named == {
        "save.page.bag_mod_how", "save.page.bag_mod_saved",
        "about.from_cdumm"}


def test_every_language_has_every_text(en):
    files = sorted(TRANSLATIONS.glob("*.json"))
    assert len(files) == 16
    for f in files:
        assert set(_load(f.stem)) == set(en), f.name


def _same_fields(key: str, en: list[str] | None, other: list[str] | None
                 ) -> bool:
    """Whether a translation is filled with what the English is. It may name
    something twice where English does once, and a text for exactly one may
    say so in words. Whether the app is named differs: ``{app}`` is always
    filled in."""
    if en is None or other is None:
        return en == other
    en, other = ([x for x in xs if x != "app"] for xs in (en, other))
    left_out = set(en) - set(other)
    return set(other) <= set(en) and (
        not left_out or key.endswith("_one") and left_out == {"n"})


def _fields(s: str) -> list[str] | None:
    """The fields ``str.format`` finds in ``s``, or None when its braces
    don't pair up and it can't be formatted at all."""
    try:
        return sorted(name for _text, name, _spec, _conv
                      in Formatter().parse(s) if name is not None)
    except ValueError:
        return None


@pytest.mark.parametrize("lang", sorted(
    f.stem for f in TRANSLATIONS.glob("*.json") if f.stem != "en"))
def test_every_language_keeps_the_placeholders(en, lang):
    texts = _load(lang)
    bad = [f"{key}: en={_fields(en[key])} {lang}={_fields(text)}"
           for key, text in texts.items()
           if key in en
           and not _same_fields(key, _fields(en[key]), _fields(text))]
    assert not bad, f"placeholder mismatches en<->{lang}:\n" + "\n".join(bad)


def test_what_counts_as_the_same_placeholders():
    assert _same_fields("a", ["x"], ["x", "x"])
    assert _same_fields("a_one", ["n", "x"], ["x"])
    assert not _same_fields("a_many", ["n", "x"], ["x"])
    assert not _same_fields("a_one", ["n", "x"], ["n"])
    assert not _same_fields("a", ["x"], ["x", "y"])
    assert not _same_fields("a", ["x"], None)


def test_translation_files_are_valid_json():
    for f in sorted(TRANSLATIONS.glob("*.json")):
        with open(f, encoding="utf-8") as fh:
            data = json.load(fh)
        assert isinstance(data, dict) and data, f"{f.name} empty/invalid"
        assert all(isinstance(v, str) for v in data.values()), (
            f"{f.name} has non-string values")


def test_no_key_is_written_twice():
    """JSON keeps the last of two equal keys, so the first text would lose
    its translation without a word. Two branches merged can do that."""
    from collections import Counter
    from pathlib import Path

    from cdse import i18n
    twice = {}
    for f in sorted(Path(i18n.TRANSLATIONS_DIR).glob("*.json")):
        def pairs(items, name=f.name):
            again = [k for k, n in Counter(k for k, _v in items).items()
                     if n > 1]
            if again:
                twice[name] = again
            return dict(items)
        json.loads(f.read_text(encoding="utf-8-sig"),
                   object_pairs_hook=pairs)
    assert twice == {}


def test_nothing_says_that_nobody_has_tried_it(en):
    assert not [k for k, v in en.items() if "nobody has tried" in v.lower()]
