"""The parts a table's layout is made of, and the index of its records."""
from __future__ import annotations

import logging
import struct
from dataclasses import dataclass

from cdse.semantic.record_header import (
    looks_key_ordinal,
    parse_key_ordinal_index,
)

logger = logging.getLogger(__name__)
# Tables that use u32 count instead of u16 in pabgh header.
# From Potter's pycrimson: these specific tables have 4-byte count prefix.
#
# This list is now only a TIEBREAK, not the rule. It is hand-maintained,
# so it is wrong for any table nobody added -- `aimemoryinfo` needs a u32
# count, is absent here, and its index therefore did not parse at all,
# which makes the whole table unreachable to every writer. The width is
# now derived from the header (see `_pabgh_tilings`) and this list is
# consulted only when two tilings are both structurally valid, which
# happens only on tables with one or two entries.
UINT_COUNT_TABLES = frozenset({
    "characterappearanceindexinfo", "globalstagesequencerinfo",
    "sequencerspawninfo", "sheetmusicinfo", "spawningpoolautospawninfo",
    "itemuseinfo", "terrainregionautospawninfo", "textguideinfo",
    "validscheduleaction", "stageinfo", "questinfo", "gimmickeventtableinfo",
    "reviepointinfo", "aidialogstringinfo", "dialogsetinfo",
    "vibratepatterninfo", "platformachievementinfo",
    "levelgimmicksceneobjectinfo", "fieldlevelnametableinfo", "levelinfo",
    "board", "gameplaytrigger", "characterchange", "materialrelationinfo",
})
# Type → struct format + size mapping for the community schema types
_TYPE_MAP: dict[str, tuple[str, int]] = {
    "direct_u8": ("B", 1),
    "direct_u16": ("H", 2),
    "direct_u32": ("I", 4),
    "direct_u64": ("Q", 8),
    "direct_i8": ("b", 1),
    "direct_i16": ("h", 2),
    "direct_i32": ("i", 4),
    "direct_i64": ("q", 8),
    "direct_f32": ("f", 4),
    "direct_4B": ("I", 4),
    "direct_8B": ("Q", 8),
    "direct_12B": (None, 12),   # raw bytes, no struct format
    "direct_16B": (None, 16),
}


@dataclass(frozen=True)
class FieldSpec:
    """Schema definition for a single field in a PABGB record."""
    name: str
    stream_size: int         # bytes consumed from binary stream (0 if variable/walker-driven)
    field_type: str          # from schema: "direct_u32", "CString", etc.
    struct_fmt: str | None   # struct format char, None for complex types
    type_descriptor: str | None = None
    """Override type descriptor for the pabgb_types walker (e.g. ``"u32"``,
    ``"CArray<OccupiedEquipSlotData>"``, ``"COptional<DockingChildData>"``).
    Set when ``schemas/pabgb_type_overrides.json`` provides an entry for this
    field. Lets the format3 walker consume variable-length fields that the
    base schema marks as ``stream=?``. None = no override; use
    legacy field_type/stream_size logic."""


@dataclass
class TableSchema:
    """Schema for a PABGB table — field definitions in read order."""
    table_name: str
    fields: list[FieldSpec]
    no_null_skip: bool = False
    """Path B: when True, the apply pipeline must NOT use the app's
    `_payload_offset` null-terminator skip for this table. The byte
    after the entry name is the first real field (e.g. ItemInfo's
    ``_isBlocked``), not a null. Set via ``_no_null_skip: true`` in
    the type-override file. Empirically required for ItemInfo."""
    no_entry_header: bool = False
    """Path B: when True, ``_payload_offset`` returns the raw pabgh
    entry offset — there is no the app-style entry header (entry_id +
    name_len + name) to skip. The schema's first field is at byte 0
    of the entry. Set via ``_no_entry_header: true`` in the override
    file. Empirically required for RegionInfo (the upstream parser
    notes: 'There is NO per-entry name header in RegionInfo PABGB.
    The _key and _stringKey are regular fields read by the table
    reader')."""
    verified_fields: frozenset[str] | None = None
    """Verified-only display gate. ``None`` = table not yet hand-curated;
    show every schema field as decoded (legacy behavior). A set = only
    these fields have been validated against real record data; the GUI
    renders any other field as ``(unverified)`` instead of a possibly-
    wrong value. Set via ``_verified_fields: [...]`` in the override file.
    ``_key`` / ``_name`` are always trustworthy and never gated."""
    build: str | None = None
    """The game build of a per-build layout (``semantic.build_layouts``),
    e.g. ``"2.04.08"``; None for every schema ``get_schema`` returns. A
    schema with a build is for reading, with one exception: the 2.06
    value writer (``engine.format3_206``) walks it to place same-size
    writes, only in the tables and on the bytes its pinned list names.
    The Game Data grid offers no edits on it."""
    memory_order: bool = False
    """True when ``fields`` are still in the base schema's order: the
    order of the field descriptors in memory, which is not the order a
    record stores them, minus every field the base schema gives no stream
    size. ``_load_schemas`` sets it for each table whose override has no
    ``_ordered_fields``. No field position in such a schema is proven, so
    ``vouches_for`` refuses all of them unless ``verified_fields`` names
    them."""

    @property
    def fixed_record_size(self) -> int | None:
        """Total size if all fields are fixed-width, None if variable."""
        total = 0
        for f in self.fields:
            if f.field_type == "CString" or f.field_type.startswith("array"):
                return None  # variable-length
            total += f.stream_size
        return total
#: Count-prefix widths seen in the wild. A pabgh index is
#: ``[count][count x (key, u32 offset)]`` and the count is 1, 2 or 4
#: bytes depending on the table.
_PABGH_COUNT_WIDTHS = (1, 2, 4)
#: Largest plausible key width. Most tables use 2 or 4; one uses 8 and
#: one a 12-byte composite. The bound only exists to reject nonsense
#: tilings, so it is generous.
_PABGH_MAX_KEY = 32


def _pabgh_tilings(header_bytes: bytes) -> list[tuple[int, int, int]]:
    """Every ``(count_size, count, key_size)`` that tiles the header exactly.

    ``len(header) == count_size + count * (key_size + 4)`` has to hold
    with an integer key size, which on its own pins the layout for 130 of
    the 135 tables in a current install.
    """
    out = []
    for cs in _PABGH_COUNT_WIDTHS:
        if len(header_bytes) < cs:
            continue
        count = int.from_bytes(header_bytes[:cs], "little")
        if count <= 0:
            continue
        total_key_bytes = len(header_bytes) - cs - count * 4
        if total_key_bytes <= 0 or total_key_bytes % count:
            continue
        key_size = total_key_bytes // count
        if 1 <= key_size <= _PABGH_MAX_KEY:
            out.append((cs, count, key_size))
    return out


def _pabgh_offsets_well_formed(header_bytes: bytes, cs: int, count: int,
                               key_size: int) -> bool:
    """Do this tiling's offsets look like entry offsets?

    Entries tile the body in index order, so the offsets start at 0 and
    strictly increase. Verified to hold for all 130 tables whose tiling
    is unambiguous, which is what makes it usable as a tiebreak for the
    ones where it isn't.
    """
    pos = cs
    prev: int | None = None
    for _ in range(count):
        if pos + key_size + 4 > len(header_bytes):
            return False
        off = struct.unpack_from("<I", header_bytes, pos + key_size)[0]
        if prev is None:
            if off != 0:
                return False
        elif off <= prev:
            return False
        prev = off
        pos += key_size + 4
    return True


def parse_pabgh_index(header_bytes: bytes, table_name: str = "",
                      body: bytes | None = None
                      ) -> tuple[int, dict[int, int]]:
    """Parse PABGH index file.

    Returns (key_size, {key: offset_in_body}).

    The count prefix is 1, 2 or 4 bytes depending on the table, and it is
    DERIVED from the header rather than looked up by name: the name list
    was hand-maintained, so it was simply wrong for any table nobody had
    added, and a table whose index will not parse is invisible to every
    writer. Measured against a current install, deriving reproduces the
    old answer on 129 tables, fixes 2 the old code could not read at all,
    and disagrees on none.

    A game 2.06 header (``record_header.parse_key_ordinal_index``) is
    tried first, and comes back as a ``KeyOrdinalIndex``: the same
    ``{key: offset}``, carrying the names and sizes that header holds.
    0 of the 50 committed fixture headers (pre-2.04 and 2.04.08) read as
    one, so every older header still takes the path below. ``body`` is
    optional and only settles a 2.06 header that two framings read whole
    (three tiny tables on 2.06). Without it such a header is refused,
    as an ambiguous older one is.
    """
    name_lower = table_name.lower()
    if len(header_bytes) < 2:
        logger.warning("PABGH header too short: %d bytes", len(header_bytes))
        return 0, {}
    # An empty table is valid and silent, as before -- every count width
    # reads 0 for a 2-byte all-zero header.
    if not any(int.from_bytes(header_bytes[:cs], "little")
               for cs in _PABGH_COUNT_WIDTHS):
        return 0, {}

    if looks_key_ordinal(header_bytes):
        index = parse_key_ordinal_index(header_bytes, body)
        if index is None:
            logger.warning(
                "PABGH index for %s reads as a current-game header, but "
                "not under exactly one framing%s. Refusing rather than "
                "guessing one.", table_name,
                "" if body is None else " the body agrees with")
            return 0, {}
        return index.key_size, index

    cands = _pabgh_tilings(header_bytes)
    if len(cands) > 1:
        # Structural filter first, then the legacy name list. Ties only
        # arise on tables with one or two entries, where "offsets start
        # at 0 and increase" is trivially true either way.
        well = [c for c in cands
                if _pabgh_offsets_well_formed(header_bytes, *c)]
        if len(well) == 1:
            cands = well
        else:
            prefer = 4 if name_lower in UINT_COUNT_TABLES else 2
            cands = ([c for c in (well or cands) if c[0] == prefer]
                     or (well or cands))

    if not cands:
        logger.warning("PABGH key size calculation failed for %s: header=%d",
                       table_name, len(header_bytes))
        return 0, {}

    if len(cands) > 1:
        # Neither the structural invariant nor the name list could pick a
        # winner. Taking cands[0] here would silently choose the NARROWEST
        # count width and hand back a fabricated index -- a 19-byte header
        # of 03 00 00 00 + zeros returns (2, {0: 0}), which looks entirely
        # plausible to a caller. The old lookup-table code refused this
        # case, and refusing is right: an index nobody can pin down is not
        # something to guess at, because every writer downstream trusts
        # these offsets to place bytes.
        logger.warning(
            "PABGH index for %s is ambiguous: %d tilings survive both the "
            "well-formedness and name-preference filters (%s). Refusing "
            "rather than guessing a layout.",
            table_name, len(cands),
            ", ".join(f"count_size={c[0]},count={c[1]},key_size={c[2]}"
                      for c in cands))
        return 0, {}

    count_size, count, key_size = cands[0]

    offsets: dict[int, int] = {}
    pos = count_size
    for _ in range(count):
        if pos + key_size + 4 > len(header_bytes):
            break
        key = int.from_bytes(header_bytes[pos:pos + key_size], "little")
        offset = struct.unpack_from("<I", header_bytes, pos + key_size)[0]
        if key in offsets:
            logger.warning("Duplicate key %d in PABGH %s, overwriting", key, table_name)
        offsets[key] = offset
        pos += key_size + 4

    return key_size, offsets
