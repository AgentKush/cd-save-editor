"""The app's texts: one JSON file for each language, looked up by key."""
import json
import logging
import sys
from pathlib import Path

from cdse import SHORT_NAME

logger = logging.getLogger(__name__)

_strings: dict[str, str] = {}
_fallback: dict[str, str] = {}
_current_lang: str = "en"

if getattr(sys, "frozen", False):
    TRANSLATIONS_DIR = Path(sys._MEIPASS) / "cdse" / "translations"
else:
    TRANSLATIONS_DIR = Path(__file__).parent / "translations"


def load(lang: str = "en") -> None:
    """Load a language file. Always loads English as fallback first."""
    global _strings, _fallback, _current_lang
    _current_lang = lang
    _fallback = _load_file("en")
    if lang == "en":
        _strings = _fallback
    else:
        _strings = _load_file(lang)


def _load_file(lang: str) -> dict[str, str]:
    path = TRANSLATIONS_DIR / f"{lang}.json"
    if not path.exists():
        logger.warning("Translation file not found: %s", path)
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return {k: v.replace("{app}", SHORT_NAME)
                    for k, v in json.load(f).items()}
    except (OSError, ValueError) as e:
        logger.error("Failed to load translations from %s: %s", path, e)
        return {}


def tr(key: str, **kwargs) -> str:
    """Look up a translated string by key, with optional format substitution.

    Falls back to English, then to the key itself. English is read the
    first time a text is asked for when nothing was loaded before.
    """
    if not _fallback:
        load(_current_lang)
    text = _strings.get(key) or _fallback.get(key) or key
    if kwargs:
        try:
            text = text.format(**kwargs)
        except (KeyError, IndexError):
            logger.debug("Format substitution failed for key '%s'", key)
    return text


def trn(key: str, n: int, **kwargs) -> str:
    """:func:`tr` for a text with a count: ``<key>_one`` for 1, else
    ``<key>_many``, with the number as ``{n}``."""
    return tr(f"{key}_one" if n == 1 else f"{key}_many", n=f"{n:,}", **kwargs)


_RTL_LANGUAGES = {"ar", "he", "fa", "ur"}


def current_language() -> str:
    return _current_lang


def is_rtl() -> bool:
    """Check if the current language is right-to-left."""
    return _current_lang in _RTL_LANGUAGES


def available_languages() -> list[tuple[str, str]]:
    """Return list of (code, display_name) for all available translations."""
    langs = []
    if not TRANSLATIONS_DIR.exists():
        return [("en", "English")]
    for f in sorted(TRANSLATIONS_DIR.glob("*.json")):
        code = f.stem
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
            name = data.get("_language_name", code)
        except (OSError, ValueError):
            name = code
        langs.append((code, name))
    return langs or [("en", "English")]
