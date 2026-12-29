"""The language the game is played in."""
from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)
from cdse.storage.game_finder import STEAM_APP_ID

# Steam language → Crimson Desert group directory.
STEAM_LANG_TO_GROUP: dict[str, str] = {
    "korean":    "0019",
    "english":   "0020",
    "japanese":  "0021",
    "russian":   "0022",
    "turkish":   "0023",
    "spanish":   "0024",
    "latam":     "0025",
    "french":    "0026",
    "german":    "0027",
    "italian":   "0028",
    "polish":    "0029",
    "brazilian": "0030",
    "tchinese":  "0031",
    "schinese":  "0032",
    "arabic":    "0033",   # in the PAMTs since at least game 2.06
}
# Group → .paloc suffix embedded in the PAMT.
GROUP_TO_PALOC_SUFFIX: dict[str, str] = {
    "0019": "kor",
    "0020": "eng",
    "0021": "jpn",
    "0022": "rus",
    "0023": "tur",
    "0024": "spa-es",
    "0025": "spa-mx",
    "0026": "fre",
    "0027": "ger",
    "0028": "ita",
    "0029": "pol",
    "0030": "por-br",
    "0031": "zho-tw",
    "0032": "zho-cn",
    "0033": "ara",
}


def detect_steam_language(game_dir: Path) -> str | None:
    """Read the Crimson Desert appmanifest for the active Steam language.

    Mirrors JMM ``DetectSteamLanguage`` — looks at
    ``<steamapps>/appmanifest_3321460.acf``. Steam keeps these in the
    library's ``steamapps`` folder: two levels above the game install on
    Windows/Linux (JMM's ``<game_dir>/../..``), further up on native macOS
    (see ``steamapps_dir_for``). Returns the language token (e.g.
    ``"english"``, ``"korean"``) or ``None`` if the manifest can't be
    parsed.
    """
    from cdse.storage.game_finder import steamapps_dir_for
    manifest = steamapps_dir_for(game_dir) / f"appmanifest_{STEAM_APP_ID}.acf"
    if not manifest.exists():
        return None
    try:
        for raw in manifest.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line.lower().startswith('"language"'):
                continue
            parts = [p for p in line.split('"') if p]
            if len(parts) >= 2:
                return parts[-1]
    except OSError as e:
        logger.debug("Steam language detection failed: %s", e)
    return None


def lang_to_group(language: str | None) -> str | None:
    """Resolve ``detect_steam_language`` output to a group dir (or None)."""
    if not language:
        return None
    return STEAM_LANG_TO_GROUP.get(language.lower())
