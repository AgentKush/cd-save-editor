"""The two camps from above, drawn from the player's own game.

Qt-free. For what is far away the game has a simple model of each piece of
the land, coloured by one or a few pictures, with every corner where it is in
the world. Those of the camps are drawn here as they are seen from straight
above, on the ground of the same place. Nothing of it is kept or shipped.

THE FILES (game 2.07.03), all in group ``0015``
------------------------------------------------
``leveldata/rootlevel/proxylod/<name>.pam``: a header with the corners of the
box around it (at 20 and 32) and where its geometry is (60), a row of 536 bytes
for each part from 1040 on (how many corners and indices, the first of each,
and the name of its picture), then 20 bytes for each corner (three numbers from
0 to 65535 between the sides of the box, two more bytes, and the point in the
picture as two half floats) and 2 for each index.

``leveldata/rootlevel/terrain/``: squares of 1024 m, 512 pixels wide, with the
north on top: the colour, and the height as 16 bits.
"""
from __future__ import annotations

import io
import logging
import struct
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cdse.engine import save_place as L
from cdse.engine.game_data import (
    Catalog,
    LoadCancelled,
    _pamt_entries,
    go_on,
    stoppable,
)

logger = logging.getLogger(__name__)

__all__ = ["CAMP", "HOUSE", "NAMES", "PLANS", "SPOTS", "TRAINING", "Layer", "Plan",
           "load_plans"]

#: what is at a camp besides ``save_buildings.BUILDINGS``
CAMP, HOUSE, TRAINING = "camp", "house", "training"

#: what the camps, what is there and the buildings are called
NAMES = {
    L.HILL.name: "save.plan.hill", L.CITY.name: "save.plan.city",
    CAMP: "save.plan.camp", HOUSE: "save.plan.house",
    TRAINING: "save.plan.training", "farm": "save.plan.farm",
    "farm2": "save.plan.farm2", "ranch": "save.plan.ranch",
    "pond": "save.plan.pond", "insects": "save.plan.insects"}

#: a box in the world: the west, south, east and north side, in metres
Box = tuple[float, float, float, float]

_GROUP = "0015"
_MODELS, _LAND = ("leveldata/rootlevel/proxylod/",
                  "leveldata/rootlevel/terrain/")
#: pixels for a metre: of what is built, and of the ground
_FINE, _COARSE = 6, 2
#: how much ground there is around, in metres
_AROUND = 100
_SQUARE = 1024


@dataclass(frozen=True)
class Spot:
    """Something at a camp."""

    #: where it is, also without the game's models
    box: Box
    models: tuple[str, ...]


#: camp -> what is there. The first of the models of a camp is all of it, the
#: others are what its first levels add, one each.
SPOTS: Mapping[str, Mapping[str, Spot]] = {
    L.HILL.name: {
        CAMP: Spot((-10587, -4440, -10474, -4343), (
            "graymane_camp_lv05_after", "graymane_camp_lv01_after",
            "graymane_camp_lv02_after", "graymane_camp_lv03_after",
            "graymane_camp_lv04_after")),
        "farm": Spot((-10578, -4363, -10547, -4337),
                     ("graymanefarm_0001_phase02_00",)),
        "ranch": Spot((-10622, -4414, -10565, -4368),
                      ("graymaneranch_0001_phase02_00",)),
        "pond": Spot((-10402, -4463, -10363, -4430),
                     ("graymanepond_0001_phase02_00",)),
        "insects": Spot((-10391, -4423, -10378, -4409),
                        ("graymaneinsectstorage_0001_phase02_00",)),
        TRAINING: Spot((-10649, -4447, -10582, -4414),
                       ("graymanetrainingground_0001_phase00_00",)),
        HOUSE: Spot((-10422, -4438, -10389, -4405),
                    ("kliffhouse_hernand_0001_phase00_00",))},
    L.CITY.name: {
        CAMP: Spot((-9984, 224, -9955, 258),
                   ("pailoongraymanecamp_0001_phase00_00",)),
        "farm2": Spot((-9983, 211, -9965, 225),
                      ("pailoongraymanecamp_addfarm_0001_phase00_00",)),
        "pond": Spot((-9976, 192, -9943, 213),
                     ("graymanepond_pailune_0001_phase02_00",)),
        "insects": Spot((-9944, 196, -9933, 209),
                        ("graymaneinsectstorage_pailune_0001_phase02_00",)),
        TRAINING: Spot((-9962, 307, -9928, 363),
                       ("pailoongraymanetrainingground_0001_phase00_00",)),
        HOUSE: Spot((-9965, 208, -9932, 241),
                    ("kliffhouse_pailoon_0001_phase02_00",))}}


@dataclass(frozen=True)
class Layer:
    """A picture and where it belongs."""

    box: Box
    width: int
    height: int
    #: four bytes for each pixel: red, green, blue, and how solid it is
    rgba: bytes = field(repr=False)


@dataclass(frozen=True)
class Plan:
    """A camp from above."""

    name: str
    #: around all that is there
    box: Box
    ground: Layer | None
    #: name of a spot -> its pictures, those of its models that could be read
    layers: Mapping[str, tuple[Layer | None, ...]]


def around(name: str, without: str = "") -> Box:
    """The box around all of a camp, or all but one spot."""
    w, s, e, n = zip(*(x.box for what, x in SPOTS[name].items()
                       if what != without), strict=True)
    return min(w), min(s), max(e), max(n)


# -- the files --------------------------------------------------------------


class _Files:
    """Those that are asked for, out of the player's own game."""

    def __init__(self, catalog: Catalog, names: Iterable[str]):
        want = set(names)
        self._at: dict[str, Any] = {}
        for root in catalog._roots:
            go_on()
            for e in _pamt_entries(root, _GROUP):
                p = e.path.lower()
                if p in want and p not in self._at \
                        and Path(e.paz_file).is_file():
                    self._at[p] = e

    def read(self, path: str) -> bytes:
        from cdse.archive.paz_read import _extract_from_paz
        go_on()
        return bytes(_extract_from_paz(self._at[path]))


def _wanted() -> set[str]:
    out = set()
    for name, spots in SPOTS.items():
        for spot in spots.values():
            for m in spot.models:
                out.add(f"{_MODELS}{m}.pam")
                out |= {f"{_MODELS}{m}_{i}.dds" for i in range(16)}
        out |= set(_ground_files(name))
    return out


def _square_of(name: str) -> tuple[int, int]:
    """Which square of the land a camp is in."""
    w, s, _e, _n = around(name)
    return int(w // _SQUARE), int(s // _SQUARE)


def _ground_files(name: str) -> tuple[str, str]:
    x, z = _square_of(name)
    return (f"{_LAND}color/terrain_{x}_{z}_color_c.dds",
            f"{_LAND}height16f/terrain_{x}_{z}_height_h.dds")


# -- the models ---------------------------------------------------------------

#: a part without a picture of its own, which is the water of a pond
_WATER = 74, 112, 118, 255

_FACE = tuple[tuple[tuple[float, float, float], ...], tuple[int, ...]]


def read_model(data: bytes, picture: Callable[[str], Any]) -> list[_FACE]:
    """The triangles of a model with their colours. ``picture`` gives the
    picture of that name, or None. Raises ``ValueError`` or ``struct.error``
    for what isn't one."""
    if data[:4] != b"PAR ":
        raise ValueError("not a model")
    lo, hi = (struct.unpack_from("<3f", data, at) for at in (20, 32))
    start, size = struct.unpack_from("<2I", data, 60)
    parts, at = [], 1040
    while at + 536 <= start and data[at + 16:at + 17] not in (b"", b"\0"):
        end = data.index(b"\0", at + 16)
        parts.append((struct.unpack_from("<4I", data, at),
                      data[at + 16:end].decode("ascii").rpartition("/")[2]))
        at += 536
    many, indices = (sum(p[i] for p, _n in parts) for i in (0, 1))
    if not many or size != 20 * many + 2 * indices \
            or start + size > len(data):
        raise ValueError("not a model as they are known")
    points, colours = [], []
    for x, y, z, _w, u, v, *_ in struct.iter_unpack(
            "<4H2e4H", data[start:start + 20 * many]):
        points.append(tuple(a + p / 65535 * (b - a) for a, b, p in
                            zip(lo, hi, (x, y, z), strict=True)))
        colours.append((u, v))
    index = struct.unpack_from(f"<{indices}H", data, start + 20 * many)
    out = []
    for (corners, n, first, from_), name in parts:
        go_on()
        pic = picture(name)
        if from_ + n > indices or first + corners > many:
            raise ValueError("a part is outside")
        px, (w, h) = (pic.load(), pic.size) if pic is not None else (
            None, (1, 1))
        for i in range(from_, from_ + n - 2, 3):
            tri = [first + j for j in index[i:i + 3]]
            if max(tri) >= many:
                raise ValueError("a corner is outside")
            colour = _WATER
            if px is not None:
                u, v = (sum(colours[j][k] for j in tri) / 3 for k in (0, 1))
                colour = px[int(u % 1 * w) % w, int(v % 1 * h) % h]
            if colour[3] > 60:
                out.append((tuple(points[j] for j in tri), colour[:3]))
    return out


def _lit(face: _FACE) -> tuple[int, ...]:
    """The colour in the light, which is from the north-west."""
    (a, b, c), colour = face
    u, v = ([q - p for p, q in zip(a, to, strict=True)] for to in (b, c))
    n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
         u[0] * v[1] - u[1] * v[0])
    size = sum(x * x for x in n) ** .5 or 1
    up = -1 if n[1] < 0 else 1
    light = .55 + .85 * max(0, up * (-.4 * n[0] + .8 * n[1] + .4 * n[2])
                            / size)
    if colour[1] > max(colour[0], 1.5 * colour[2]):
        light *= .62                        # grass, much brighter than around
    return *(min(255, int(x * light)) for x in colour), 255


def draw(faces: list[_FACE], fine: int = _FINE) -> Layer | None:
    """These from above, on nothing."""
    from PIL import Image, ImageDraw
    if not faces:
        return None
    xs, zs = ([p[k] for f, _c in faces for p in f] for k in (0, 2))
    w, s, e, n = min(xs) - 1, min(zs) - 1, max(xs) + 1, max(zs) + 1
    # twice as big, so the edges get smooth
    size = max(1, round((e - w) * fine)), max(1, round((n - s) * fine))
    k = 2 * fine
    pic = Image.new("RGBA", (2 * size[0], 2 * size[1]))
    pen = ImageDraw.Draw(pic)
    for face in sorted(faces, key=lambda f: sum(p[1] for p in f[0])):
        pen.polygon([((x - w) * k, (n - z) * k) for x, _y, z in face[0]],
                    fill=_lit(face))
    small = pic.resize(size, Image.Resampling.BOX)
    return Layer((w, s, e, n), *size, small.tobytes())


# -- the ground -----------------------------------------------------------------


def _ground(files: _Files, name: str) -> Layer:
    from PIL import Image, ImageChops, ImageFilter
    colour, height = map(files.read, _ground_files(name))
    x, z = _square_of(name)
    w, s, e, n = around(name)
    w, s, e, n = (int(w) - _AROUND, int(s) - _AROUND,
                  int(e) + _AROUND, int(n) + _AROUND)
    many = 512
    step = _SQUARE // many
    a, b = (max(0, min(many, (v - x * _SQUARE) // step)) for v in (w, e))
    c, d = (max(0, min(many, many - (v - z * _SQUARE) // step))
            for v in (n, s))
    if struct.unpack_from("<2I", height, 12) != (many, many) \
            or len(height) < 128 + 2 * many * many or b - a < 2 or d - c < 2:
        raise ValueError("not the ground as it is known")
    with Image.open(io.BytesIO(colour)) as im:
        land = im.convert("RGB").resize((many, many)).crop((a, c, b, d))
    high = struct.unpack_from(f"<{many * many}H", height, 128)

    def light(col: int, row: int) -> int:
        here = high[row * many + col]
        slope = here - high[row * many + max(0, col - 1)] \
            + here - high[max(0, row - 1) * many + col]
        return max(105, min(255, 185 + slope // 14))
    size = (b - a) * step * _COARSE, (d - c) * step * _COARSE
    shade = Image.new("L", land.size)
    shade.putdata([light(i, j) for j in range(c, d) for i in range(a, b)])
    smooth, soft = Image.Resampling.BICUBIC, ImageFilter.GaussianBlur(3)
    out = ImageChops.multiply(
        land.resize(size, smooth).filter(soft), Image.merge(
            "RGB", [shade.resize(size, smooth).filter(soft)] * 3))
    # it ends softly
    rim = Image.new("L", size)
    k = 20 * _COARSE
    rim.paste(255, (k, k, size[0] - k, size[1] - k))
    out.putalpha(rim.filter(ImageFilter.BoxBlur(k)))
    return Layer((x * _SQUARE + a * step, (z + 1) * _SQUARE - d * step,
                  x * _SQUARE + b * step, (z + 1) * _SQUARE - c * step),
                 *size, out.tobytes())


# -- both camps -----------------------------------------------------------------


def _read(catalog: Catalog) -> dict[str, Plan]:
    from PIL import Image
    files = _Files(catalog, _wanted())

    def picture(name: str) -> Any:
        try:
            with Image.open(io.BytesIO(files.read(_MODELS + name.lower()))
                            ) as im:
                out = im.convert("RGBA")
            out.thumbnail((256, 256))
            return out
        except LoadCancelled:
            raise
        except Exception:  # noqa: BLE001 - some have none
            return None

    def layer(name: str, model: str) -> Layer | None:
        try:
            faces = read_model(files.read(f"{_MODELS}{model}.pam"), picture)
            if model.startswith("pailoongraymanecamp_0001"):
                # with fence posts all over the city
                w, s, e, n = SPOTS[name][CAMP].box
                faces = [f for f in faces if all(
                    w <= x <= e and s <= z <= n for x, _y, z in f[0])]
            return draw(faces)
        except LoadCancelled:
            raise
        except Exception as e:  # noqa: BLE001 - its place is still known
            logger.info("camp plan: %s not drawn: %s", model,
                        type(e).__name__)
            return None

    out = {}
    for name, spots in SPOTS.items():
        try:
            ground = _ground(files, name)
        except LoadCancelled:
            raise
        except Exception as e:  # noqa: BLE001 - decoration
            logger.info("camp plan: no ground: %s", type(e).__name__)
            ground = None
        out[name] = Plan(name, around(name), ground, {
            what: tuple(layer(name, m) for m in spot.models)
            for what, spot in spots.items()})
    return out


def load_plans(catalog: Catalog | None,
               cancelled: Callable[[], bool] = lambda: False
               ) -> Mapping[str, Plan]:
    """The plans of both camps; without pictures for what the game's files
    don't have. Takes some seconds the first time: call it from a worker.
    Raises :class:`LoadCancelled` soon after ``cancelled`` says so."""
    if (got := getattr(catalog, "_camp_plans", None)) is not None:
        return got
    try:
        if catalog is None:
            raise ValueError("no game")
        with stoppable(cancelled):
            got = _read(catalog)
    except LoadCancelled:
        raise
    except Exception as e:  # noqa: BLE001 - the places are still known
        logger.warning("camp plan: not drawn: %s", type(e).__name__)
        got = {name: Plan(name, around(name), None, {}) for name in SPOTS}
    if catalog is not None:
        catalog._camp_plans = got
    return got


PLANS = tuple(SPOTS)
