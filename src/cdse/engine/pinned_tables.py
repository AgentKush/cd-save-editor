"""Which of the game's tables this app knows, byte for byte, and how each is laid out."""
from __future__ import annotations

import hashlib
import json
import logging
import struct
import sys
import threading
from dataclasses import dataclass
from dataclasses import field as dc_field
from pathlib import Path
from typing import Any

from cdse.semantic import pabgb_types
from cdse.semantic.build_layouts import builds, schema_for_bytes
from cdse.semantic.record_header import IndexEntry
from cdse.semantic.table_frame import (
    Frame206,
    ordinals_are_positions,
    parse_header_206,
    payload_start,
)

logger = logging.getLogger(__name__)
POLICY_FORMAT = "cdumm-write-policy/1"


@dataclass(frozen=True)
class PinnedTable:
    """One table of the write policy."""

    cls: str
    key_size: int
    records: int
    pabgb_size: int
    pabgh_size: int
    pabgb_sha256: str
    pabgh_sha256: str
    layout_fields_sha256: str
    #: The shipped layout build this table is walked with, when it isn't
    #: the policy's own ``layouts`` (``WritePolicy.layouts_for``).
    layouts: str | None = None


@dataclass(frozen=True)
class WritePolicy:
    """One ``schemas/layouts/writable/<build>.json``, loaded.

    ``dlc_tables`` maps a DLC folder name (``dlc_01``) to the DLC copies
    of listed tables the runtime plugin route may mirror a value write
    onto (``open_dlc_copy``), pinned like ``tables``.
    """

    game: str
    steam_build: int
    layouts: str
    tables: dict[str, PinnedTable]
    excluded: dict[str, str]
    dlc_tables: dict[str, dict[str, PinnedTable]] = dc_field(
        default_factory=dict)

    def layouts_for(self, pin: PinnedTable) -> str:
        """The layout build ``pin``'s table is walked with: its own
        ``layouts`` when the policy entry names one (game 2.07.02's
        factionnode and inventory, on ``schemas/layouts/2.07.02.json``),
        else the policy's."""
        return pin.layouts or self.layouts


def _policy_dirs() -> list[Path]:
    here = Path(__file__).resolve()
    dirs = [here.parents[2] / "schemas" / "layouts" / "writable",
            here.parents[3] / "schemas" / "layouts" / "writable"]
    if getattr(sys, "frozen", False):
        dirs.insert(0, Path(sys._MEIPASS) / "schemas" / "layouts"
                    / "writable")
    return dirs


def policy_from_dict(data: dict[str, Any]) -> WritePolicy:
    """A ``WritePolicy`` from the JSON document. Raises on a bad one."""
    if data.get("format") != POLICY_FORMAT:
        raise ValueError(f"write policy format {data.get('format')!r}, "
                         f"expected {POLICY_FORMAT!r}")
    def pinned(t: dict[str, Any]) -> PinnedTable:
        return PinnedTable(
            cls=t["class"], key_size=int(t["key_size"]),
            records=int(t["records"]), pabgb_size=int(t["pabgb_size"]),
            pabgh_size=int(t["pabgh_size"]),
            pabgb_sha256=t["pabgb_sha256"], pabgh_sha256=t["pabgh_sha256"],
            layout_fields_sha256=t["layout_fields_sha256"],
            layouts=str(t["layouts"]) if t.get("layouts") else None)

    tables = {stem: pinned(t) for stem, t in data["tables"].items()}
    dlc_tables = {
        str(dlc).lower(): {stem: pinned(t) for stem, t in pins.items()}
        for dlc, pins in (data.get("dlc_tables") or {}).items()}
    return WritePolicy(game=str(data["game"]),
                       steam_build=int(data["steam_build"]),
                       layouts=str(data["layouts"]), tables=tables,
                       excluded=dict(data.get("excluded", {})),
                       dlc_tables=dlc_tables)
_POLICIES: list[list[WritePolicy]] = []
_POLICY_LOCK = threading.Lock()


def _policy_sort_key(name: str) -> tuple[tuple[int, ...], str]:
    """Sort policy filenames newest build first (e.g. 2.06.1.json > 2.06.json)."""
    stem = name.removesuffix(".json")
    parts: list[int] = []
    for tok in stem.split("."):
        try:
            parts.append(int(tok))
        except ValueError:
            parts.append(-1)
    return tuple(parts), name


def load_policies() -> list[WritePolicy]:
    """All shipped write policies (newest build first), or ``[]`` when
    missing or none load (then every 2.06+ table is refused)."""
    if _POLICIES:
        return _POLICIES[0]
    with _POLICY_LOCK:
        if _POLICIES:
            return _POLICIES[0]
        found: dict[str, Path] = {}
        for d in _policy_dirs():
            if d.is_dir():
                for p in sorted(d.glob("*.json")):
                    found.setdefault(p.name, p)
        out: list[WritePolicy] = []
        for name in sorted(found, key=_policy_sort_key, reverse=True):
            p = found[name]
            try:
                out.append(policy_from_dict(
                    json.loads(p.read_text(encoding="utf-8-sig"))))
            except Exception:  # refusing every 2.06 table is the fallback
                logger.exception("write policy %s didn't load; skipped", p)
        _POLICIES.append(out)
        return out


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
_CLASS_SPECS: dict[str, dict[str, Any] | None] = {}


def _layout_fields_sha(build: str, cls: str) -> str | None:
    """sha256 of the shipped ``build`` layout's spec for ``cls``, the way
    the policy pinned it, or None when there is none."""
    with _POLICY_LOCK:
        cached = _CLASS_SPECS.get(build)
        have = build in _CLASS_SPECS
    if not have:
        loaded: dict[str, Any] | None = None
        for b in builds():
            if b.build == build and b.source is not None:
                try:
                    loaded = json.loads(b.source.read_text(
                        encoding="utf-8-sig"))["classes"]
                except Exception:  # None refuses the table
                    logger.exception("couldn't read %s", b.source)
                break
        with _POLICY_LOCK:
            cached = _CLASS_SPECS.setdefault(build, loaded)
    spec = (cached or {}).get(cls)
    if spec is None:
        return None
    return _sha(json.dumps(spec, separators=(",", ":")).encode())


@dataclass(frozen=True)
class _Table206:
    stem: str
    body: bytes
    sha256: str
    frame: Frame206
    schema: Any
    by_key: dict[int, IndexEntry]
    by_name: dict[str, list[int]]
    cls: str = ""
#: How this module's reasons name the game. ``format3_207`` puts the
#: detected version (``game_label``) in its place, so a reason names the
#: game only with these exact words.
THIS_GAME = "this game version"


def _refuse(stem: str, why: str) -> str:
    return f"{stem}.pabgb: {why}, so nothing was written"


def open_table(table: str, body: bytes, header: bytes,
               policy: WritePolicy | None = None
               ) -> tuple[_Table206 | None, str | None]:
    """``(table, None)`` when ``body``/``header`` may take value writes on
    2.06+, else ``(None, reason)``."""
    stem = table.lower()
    policies = [policy] if policy is not None else load_policies()
    if not policies:
        return None, _refuse(stem, f"the app's list of the tables it can "
                                   f"write on {THIS_GAME} is missing")
    candidates = [(p, p.tables[stem]) for p in policies if stem in p.tables]
    if not candidates:
        why = next((p.excluded[stem] for p in policies if stem in p.excluded),
                   None)
        return None, _refuse(
            stem, f"values can't be written into this table on {THIS_GAME} "
                  f"yet (it isn't on the app's list of tables whose layout is "
                  f"proven" + (f": {why}" if why else "") + ")")
    body_len, header_len = len(body), len(header)
    body_sha, header_sha = _sha(body), _sha(header)
    matched = next(
        ((p, pin) for p, pin in candidates
         if (body_len, header_len) == (pin.pabgb_size, pin.pabgh_size)
         and (body_sha, header_sha) == (pin.pabgb_sha256, pin.pabgh_sha256)),
        None,
    )
    if matched is None:
        if len(candidates) == 1:
            p0 = candidates[0][0]
            checked = (f"the game {p0.game} bytes (Steam build "
                       f"{p0.steam_build})")
        else:
            builds_str = ", ".join(
                f"game {p.game} (Steam build {p.steam_build})"
                for p, _ in candidates
            )
            checked = f"any of the checked game builds ({builds_str})"
        return None, _refuse(
            stem, f"these bytes aren't {checked} the table was checked on; "
                  f"the game has probably been updated, and the table has "
                  f"to be checked again before the app writes into it")
    policy, pin = matched
    layouts = policy.layouts_for(pin)
    if _layout_fields_sha(layouts, pin.cls) != pin.layout_fields_sha256:
        return None, _refuse(
            stem, f"the shipped {layouts} layout for {pin.cls} isn't "
                  f"the one the table was checked with")
    frame = parse_header_206(header, body, pin.key_size)
    if frame is None or not ordinals_are_positions(body, frame):
        return None, _refuse(stem, f"its .pabgh and .pabgb don't frame as a "
                                   f"table of {THIS_GAME}")
    # The policy's own layout only: a newer build that pins or tiles the
    # same bytes (2.07 and 2.06.1 share most tables) isn't the one the
    # policy was checked with.
    schema = schema_for_bytes(stem, body, header, layouts)
    if schema is None or getattr(schema, "build", None) != layouts:
        return None, _refuse(
            stem, f"the {layouts} layout doesn't tile every record")
    by_name: dict[str, list[int]] = {}
    for e in frame.entries:
        if e.name:
            try:
                by_name.setdefault(e.name.decode("utf-8"), []).append(e.key)
            except UnicodeDecodeError:
                pass
    return _Table206(stem, body, pin.pabgb_sha256, frame, schema,
                     frame.by_key(),
                     by_name, pin.cls), None


def policy_for(table: str, body: bytes, header: bytes
               ) -> WritePolicy | None:
    """The newest shipped write policy whose pins for ``table`` are
    exactly ``body``/``header``, or None."""
    stem = table.lower()
    sha = (_sha(body), _sha(header))
    for p in load_policies():
        pin = p.tables.get(stem)
        if pin is not None and (pin.pabgb_sha256, pin.pabgh_sha256) == sha \
                and (len(body), len(header)) == (pin.pabgb_size,
                                                 pin.pabgh_size):
            return p
    return None
#: Whether a layout tiles a pinned DLC copy: (layout build, class, the
#: copy's two sha256) -> the answer, which can't change.
_DLC_TILES: dict[tuple[str, str, str, str], bool] = {}


def open_dlc_copy(table: str, dlc: str, body: bytes, header: bytes,
                  base_body: bytes, base_header: bytes,
                  *, tile: bool = True,
                  ) -> tuple[_Table206 | None, str | None]:
    """``(table, None)`` when the DLC copy ``body``/``header`` of ``table``
    in folder ``dlc`` (``dlc_01``) may take a mirrored value write, else
    ``(None, reason)``.

    The copy must be pinned in the ``dlc_tables`` of a write policy
    whose ``tables`` pin also matches the base ``base_body`` /
    ``base_header`` (so a mirror never mixes game builds), with the same
    class and ``layout_fields_sha256`` as the base pin, and the policy's
    layout must tile every record of the copy under the 2.06 framing
    with the base pin's key width. A base table can be byte-identical in
    two builds while its DLC copy differs (conditioninfo and
    gameeventhandler between 2.06 and 2.06.1, and again between 2.07 and
    2.07.01; 11 copies, characterinfo and npcinfo among them, between
    2.07.01 and 2.07.02), so every policy whose
    base pin matches is tried, newest first, and the first whose DLC pin
    matches the DLC bytes is used. A DLC copy's u32 after the key is not
    the record's position (68 of the 71 measured copies), so that rule
    of ``open_table`` doesn't apply here.

    ``tile=False`` leaves every walk over the records out (seconds on a
    large table): for showing pinned bytes, never for writing them. The
    walk's answer for pinned bytes is kept.
    """
    stem, dlc = table.lower(), dlc.lower()
    where = f"{stem}.{dlc}"
    base_sha = (_sha(base_body), _sha(base_header))
    policies = [
        p for p in load_policies()
        if stem in p.tables
        and (p.tables[stem].pabgb_sha256,
             p.tables[stem].pabgh_sha256) == base_sha]
    if not policies:
        return None, (f"{where}: the base table isn't one the app's write "
                      f"policies pin, so its DLC copy isn't checked")
    pinned = [(p, p.dlc_tables.get(dlc, {}).get(stem)) for p in policies]
    pinned = [(p, pin) for p, pin in pinned if pin is not None]
    if not pinned:
        games = " or ".join(f"game {p.game}" for p in policies)
        return None, (f"{where}: this DLC copy isn't on the app's list of "
                      f"DLC tables checked for {games}")
    dlc_sha = (_sha(body), _sha(header))
    matched = next(
        ((p, pin) for p, pin in pinned
         if (len(body), len(header)) == (pin.pabgb_size, pin.pabgh_size)
         and dlc_sha == (pin.pabgb_sha256, pin.pabgh_sha256)),
        None)
    if matched is None:
        games = " or ".join(f"game {p.game} (Steam build {p.steam_build})"
                            for p, _pin in pinned)
        return None, (f"{where}: these DLC bytes aren't the {games} "
                      f"bytes the copy was checked on")
    policy, pin = matched
    base_pin = policy.tables[stem]
    layouts = policy.layouts_for(base_pin)
    if (pin.cls, pin.key_size, pin.layout_fields_sha256,
            policy.layouts_for(pin)) != (
            base_pin.cls, base_pin.key_size, base_pin.layout_fields_sha256,
            layouts) \
            or _layout_fields_sha(layouts, pin.cls) \
            != pin.layout_fields_sha256:
        return None, (f"{where}: the DLC pin doesn't match the base "
                      f"table's class or the shipped {layouts} "
                      f"layout")
    frame = parse_header_206(header, body, pin.key_size)
    if frame is None or len(frame.entries) != pin.records:
        return None, (f"{where}: its .pabgh and .pabgb don't frame as a "
                      f"table of {THIS_GAME}")
    schema = schema_for_bytes(stem, body, header, layouts) if tile else \
        next((b.schema(stem, pinned=False) for b in builds()
              if b.build == layouts), None)
    if schema is None or getattr(schema, "build", None) != layouts:
        return None, (f"{where}: the {layouts} layout doesn't "
                      f"tile every record")
    t = _Table206(where, body, pin.pabgb_sha256, frame, schema,
                  frame.by_key(), {}, pin.cls)
    if tile:
        ck = (layouts, pin.cls, *dlc_sha)
        if ck not in _DLC_TILES:
            _DLC_TILES[ck] = all(_tiles(t, body, e) for e in frame.entries)
        if not _DLC_TILES[ck]:
            return None, (f"{where}: the {layouts} layout doesn't "
                          f"tile every record")
    return t, None


def _tiles(t: _Table206, body: bytes, e: IndexEntry) -> bool:
    p = payload_start(t.frame, e)
    end = e.offset + e.size
    consume = pabgb_types.consume_bytes
    try:
        for f in t.schema.fields:
            n = consume(f.type_descriptor, body, p, end)
            if n is None:
                return False
            p += n
    except RecursionError:
        return False
    return p == end


def _looks_float(raw: bytes) -> bool:
    """True when ``raw`` (4 or 8 bytes) reads as an ordinary IEEE float and
    not as a small whole number: the value is at least 2**24 (2**53), its
    exponent is neither all zeros nor all ones, and its magnitude is
    between 1e-6 and 1e9. The largest finite float and its negative (the
    "no limit" sentinel) count too. 0 and all ones (-1) never look like
    floats.

    About 20% of random 32-bit hashes pass this, which is why
    ``_holds_floats`` asks for half of a field's values.
    """
    i = int.from_bytes(raw, "little")
    if len(raw) == 4:
        small, ebits, mbits, fmt = 1 << 24, 8, 23, "<f"
    elif len(raw) == 8:
        small, ebits, mbits, fmt = 1 << 53, 11, 52, "<d"
    else:
        return False
    top = ((1 << (ebits - 1 + mbits + 1)) - 1) ^ (1 << mbits)
    if i & ~(1 << (8 * len(raw) - 1)) == top:
        return True
    exp = (i >> mbits) & ((1 << ebits) - 1)
    if i < small or exp in (0, (1 << ebits) - 1):
        return False
    return 1e-6 <= abs(struct.unpack(fmt, raw)[0]) <= 1e9
_Z4, _F4 = b"\x00" * 4, b"\xff" * 4


def _value_looks_float(raw: bytes) -> bool:
    """``_looks_float``, and for 8 bytes also two float32s (a vec2: every
    half that isn't 0 or all ones passes ``_looks_float``).

    On 2.06 an 8-byte field can be a position or an area held as two
    float32s, which never reads as a double: fieldinfo's
    ``_boundaryPositionMin`` is ``000082c2000082c2``, (-65.0f, -65.0f).
    """
    if _looks_float(raw):
        return True
    if len(raw) != 8:
        return False
    halves = [h for h in (raw[:4], raw[4:]) if h != _Z4 and h != _F4]
    return bool(halves) and all(_looks_float(h) for h in halves)


def _kind(seen: int, look: int) -> str:
    if not seen:
        return "blind"
    return "float" if 2 * look >= seen else "int"
