"""Read the game's texts."""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any


@dataclass
class _Table:
    entry: Any                 # PazEntry
    name: str                  # item.paloc
    pf: Any                    # PalocFile
    encrypted: bool
    tags: frozenset[int]
    numeric: bool              # every key decimal and ascending
    changed: bool = False
    keys: list[int] = field(default_factory=list)   # when numeric
    mods: set[int] = field(default_factory=set)     # mods that changed it


def load_group(root: Path, group: str) -> list[_Table]:
    """Every string table of one language group, decrypted and parsed.
    Raises ``PalocError``/``OSError`` when one can't be read."""
    from cdse.archive.paz_parse import parse_pamt
    from cdse.archive.paz_read import decompress_entry
    from cdse.engine.paloc_handler import (
        PalocError,
        decode_paloc_entry,
        parse_paloc_file,
    )
    pamt = Path(root) / group / "0.pamt"
    out: list[_Table] = []
    for entry in parse_pamt(str(pamt), paz_dir=str(pamt.parent)):
        if not entry.path.lower().endswith(".paloc"):
            continue
        with open(entry.paz_file, "rb") as f:
            f.seek(entry.offset)
            raw = f.read(entry.comp_size)
        if entry.comp_size != entry.orig_size or entry.compression_type:
            raw = decompress_entry(raw, entry)
        plain, enc = decode_paloc_entry(raw, entry.path)
        pf = parse_paloc_file(plain)
        out.append(_table(entry, pf, enc))
    if not out:
        raise PalocError(f"{group}/0.pamt holds no .paloc string table")
    return out


def _table(entry, pf, enc: bool) -> _Table:
    keys = [r.key for r in pf.entries]
    numeric = all(k.isdigit() for k in keys)
    ints: list[int] = []
    if numeric:
        ints = [int(k) for k in keys]
        numeric = all(a < b for a, b in pairwise(ints))
    return _Table(entry, entry.path.replace("\\", "/").rsplit("/", 1)[-1],
                  pf, enc, frozenset(r.tag for r in pf.entries), numeric,
                  keys=ints if numeric else [])
