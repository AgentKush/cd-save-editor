"""What the user chose: one small file in the app's own folder."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from cdse.platform import app_data_dir

logger = logging.getLogger(__name__)

THEMES = ("light", "dark", "auto")
#: as Qt wants them in QT_SCALE_FACTOR
SCALES = ("1.0", "1.1", "1.25", "1.5", "1.75", "2.0")


def _file() -> Path:
    return app_data_dir() / "settings.json"


def _all() -> dict[str, str]:
    try:
        got = json.loads(_file().read_text("utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as e:
        logger.warning("settings: not read: %s", type(e).__name__)
        return {}
    return {k: v for k, v in got.items() if isinstance(v, str)} \
        if isinstance(got, dict) else {}


def get(name: str, default: str = "", among: tuple[str, ...] = ()) -> str:
    """A setting; ``default`` when it isn't there or isn't ``among`` those
    it can be."""
    value = _all().get(name, default)
    return default if among and value not in among else value


def put(name: str, value: str) -> bool:
    """Keep a setting; whether that worked. The file is replaced as a whole,
    so it is never half written."""
    path = _file()
    new = path.with_suffix(".new")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new.write_text(json.dumps({**_all(), name: value}, indent=2,
                                  ensure_ascii=False), "utf-8")
        os.replace(new, path)
    except OSError as e:
        logger.warning("settings: not saved: %s", type(e).__name__)
        return False
    return True
