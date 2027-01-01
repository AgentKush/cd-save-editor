"""A camp as it stands in the game, with its own models, pictures and land,
and what is around it. Qt-free; ``gui.pages.camp_3d`` draws it.

Everything comes out of the player's own game and nothing is kept or shipped.
What is where is in ``camp_plan.SPOTS``; see ``scene_file`` for the formats.
The models are in the groups ``0000`` (and ``0001``, the trees), the places in
``0015``: a building of the camp is a place of its own, and the land around is
cut in squares of 256 m with several places each.
"""
from __future__ import annotations

import io
import logging
import math
import re
import struct
from array import array
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cdse.engine import scene_file as SF
from cdse.engine.camp_plan import _LAND, SPOTS, TRAINING, around
from cdse.engine.game_data import (
    Catalog,
    LoadCancelled,
    _pamt_entries,
    go_on,
    stoppable,
)
from cdse.engine.save_file import Obj

logger = logging.getLogger(__name__)

__all__ = ["GRASS", "SOIL", "Picture", "Scene", "load_scene"]

_GROUPS = "0000", "0015", "0001"
_ROOT = "leveldata/bin__/rootlevel/"
#: pictures of the ground that its colour is laid over
GRASS = "object/texture/cd_bg_ground_grass_02.dds"
SOIL = "object/texture/cd_cave_ground_01.dds"
#: how wide the land is, in metres and in points
WIDE, POINTS = 1024, 512
_SQUARE = 256
#: how far around what is at the camp there is more, in metres, and how near
#: something small has to be
_FAR, _NEAR, _SMALL = 75, 10, 1.6
#: how far away from the camp a model is shown in a simpler form, and how many
#: triangles one has to have for it
_SIMPLER, _MANY_SIDES = (20, 40, 60), 200
#: what only the game's makers see, and what moves
_UNSEEN = re.compile(r"/system/|captureonly|^effect/|housing_shield")

Vec = tuple[float, ...]
#: how big, which way (x y z w) and where
Place = tuple[Vec, Vec, Vec]
#: the three rows of four numbers that put a corner where it belongs
Rows = tuple[float, ...]
#: where a part has the rocks that were put down as one
_MANY = "_meshGroupInfo"
#: far more than there is in any place of the game
_MOST_THINGS = 300_000
_HERE: Place = ((1., 1., 1.), (0., 0., 0., 1.), (0., 0., 0.))


@dataclass(frozen=True)
class Picture:
    """A picture as the graphics card takes it: its levels, each half as wide
    as the one before."""

    #: bc1, bc3, bc4, bc5 or bc7
    form: str
    levels: tuple[tuple[int, int, bytes], ...] = field(repr=False)
    _head: bytes = field(default=b"", repr=False)

    def plain(self, most: int = 256) -> tuple[int, int, bytes]:
        """As four bytes for each pixel, for cards that can't take it."""
        from PIL import Image
        w, h, data = next((x for x in self.levels if max(x[:2]) <= most),
                          self.levels[-1])
        head = bytearray(self._head)
        struct.pack_into("<2I", head, 12, h, w)
        struct.pack_into("<I", head, 20, len(data))
        struct.pack_into("<I", head, 28, 1)
        with Image.open(io.BytesIO(bytes(head) + data)) as im:
            out = im.convert("RGBA")
        return out.width, out.height, out.tobytes()


@dataclass(frozen=True)
class Scene:
    """Everything that is drawn of a camp. The middle is at ``middle``; x is
    to the east, y up, and z here to the south."""

    name: str
    middle: Vec
    #: a float for each point of the land, in metres over the middle
    heights: array = field(repr=False)
    #: its colour, three bytes each
    colour: bytes = field(repr=False)
    models: Mapping[str, SF.Model] = field(repr=False)
    pictures: Mapping[str, Picture] = field(repr=False)
    #: spot -> for each of its models in ``SPOTS``: model -> where it stands
    spots: Mapping[str, tuple[Mapping[str, tuple[Rows, ...]], ...]] = field(
        repr=False)
    around: Mapping[str, tuple[Rows, ...]] = field(repr=False)
    #: spot -> the lowest and highest corner around it
    boxes: Mapping[str, tuple[Vec, Vec]] = field(default_factory=dict)

    def height(self, x: float, z: float) -> float:
        """The land there, in the scene's own metres."""
        return land_height(self.heights, x, z)


def land_height(heights: array, x: float, z: float) -> float:
    u, v = ((min(max(k + WIDE / 2, 0), WIDE - 3) / (WIDE / POINTS))
            for k in (x, z))
    i, j = int(u), int(v)
    u, v = u - i, v - j
    a, b, c, d = (heights[(j + q) * POINTS + i + p]
                  for q in (0, 1) for p in (0, 1))
    return (a * (1 - u) + b * u) * (1 - v) + (c * (1 - u) + d * u) * v


# -- the files ----------------------------------------------------------------


class _Files:
    def __init__(self, catalog: Catalog):
        self._at: dict[str, Any] = {}
        there: dict[str, bool] = {}         # a backup may be without some
        for root in catalog._roots:
            for group in _GROUPS:
                go_on()
                for e in _pamt_entries(root, group):
                    paz = str(e.paz_file)
                    if paz not in there:
                        there[paz] = Path(paz).is_file()
                    if there[paz]:
                        self._at.setdefault(e.path.lower(), e)
        if not any(p.startswith(_ROOT) for p in self._at):
            raise ValueError("no places")

    def get(self, path: str) -> bytes | None:
        from cdse.archive.paz_crypto import decrypt
        from cdse.archive.paz_read import _extract_from_paz
        go_on()
        e = self._at.get(path.lower())
        if e is None:
            return None
        data = bytes(_extract_from_paz(e))
        if path.lower().endswith(".pami") and b"<StaticMesh" not in data[:99]:
            # some small ones are locked, and too short to be seen as that
            data = decrypt(data, path.lower().rpartition("/")[2])
        return data

    def squares(self, at: Iterable[tuple[int, int]]) -> list[str]:
        """The places of these squares of the land, but for what is inside of
        houses."""
        start = tuple(f"{_ROOT}sectorlevel/sector_{x}_{z}{c}"
                      for x, z in at for c in "_.")
        return [p for p in self._at if p.startswith(start)
                and p.endswith(".palevel") and "_indoor_" not in p]


# -- what stands where --------------------------------------------------------


def _turn(q: Vec, v: Vec) -> Vec:
    x, y, z, w = q
    a, b, c = v
    s, t, u = 2 * (y * c - z * b), 2 * (z * a - x * c), 2 * (x * b - y * a)
    return (a + w * s + y * u - z * t, b + w * t + z * s - x * u,
            c + w * u + x * t - y * s)


def _after(p: Place, c: Place) -> Place:
    """``c`` in ``p``."""
    (size, (x, y, z, w), at), (size2, (a, b, c_, d), at2) = p, c
    moved = _turn((x, y, z, w), tuple(
        i * j for i, j in zip(size, at2, strict=True)))
    return (tuple(i * j for i, j in zip(size, size2, strict=True)),
            (w * a + x * d + y * c_ - z * b, w * b - x * c_ + y * d + z * a,
             w * c_ + x * b - y * a + z * d, w * d - x * a - y * b - z * c_),
            tuple(i + j for i, j in zip(at, moved, strict=True)))


def _place(raw: bytes | None) -> Place | None:
    if raw is None:
        return None
    f = struct.unpack("<10f", raw)
    return f[:3], f[3:7], f[7:]


def _of(o: Obj, name: str) -> Any:
    i = o.type.index.get(name)
    return None if i is None else o.values[i]


def _model_of(part: Mapping[str, Any]) -> str:
    """The model that is shown there, or ""."""
    file = part.get("_staticMeshInstanceFileName")
    path = _of(file, "_path") if file is not None else None
    if isinstance(path, bytes):
        path = path.decode("utf-8", "replace")
    path = (path or "").lower()
    return "" if _UNSEEN.search(path) else path


class _Thing:
    """An object with what other lists changed of it."""

    __slots__ = ("at", "inside", "parts")

    def __init__(self) -> None:
        self.at: Place | None = None
        self.inside: dict[bytes, _Thing] = {}
        self.parts: dict[bytes, dict[str, Any]] = {}


class _World:
    def __init__(self, files: _Files):
        self.files = files
        self._prefabs: dict[str, Obj | None] = {}
        self.unread = 0
        #: what is being put together, from the outside in
        self._within: list[str] = []
        self._things = 0

    def prefab(self, name: str) -> Obj | None:
        key = name.lower().lstrip("/")
        if key not in self._prefabs:
            self._prefabs[key] = None
            try:
                data = self.files.get(
                    key.replace("object/", "object/bin__/", 1))
                if data is not None:
                    self._prefabs[key] = SF.read_lists(data)[0]
            except LoadCancelled:
                raise
            except Exception:  # noqa: BLE001 - some lamps and ropes
                self.unread += 1
        return self._prefabs[key]

    def _over(self, t: _Thing, o: Obj) -> None:
        """Change what ``o`` says."""
        if (at := _place(_of(o, "_worldTransform"))) is not None:
            t.at = at
        for name, have in (("_components", t.parts),
                           ("_childSceneObjects", t.inside)):
            new = _of(o, name)
            if new is None:
                continue
            gone = getattr(new, "gone", ())
            if gone is None:
                have.clear()
            for i in gone or ():
                have.pop(i, None)
            for c in new.items:
                if have is t.parts:
                    self._part(have.setdefault(c.id, {}), c)
                elif c.id in have:
                    self._over(have[c.id], c)
                else:
                    have[c.id] = self._thing(c)

    @staticmethod
    def _part(have: dict[str, Any], c: Obj) -> None:
        """Change what ``c`` says of a part. Many rocks that were put down as
        one are a list in it, of which it may say only what is different."""
        for f, v in zip(c.type.fields, c.values, strict=True):
            if v is None:
                continue
            if f.name != _MANY:
                have[f.name] = v
                continue
            many = have.setdefault(_MANY, {})
            gone = getattr(v, "gone", ())
            if gone is None:
                many.clear()
            for i in gone or ():
                many.pop(i, None)
            for g in v.items:
                many.setdefault(g.id, {}).update(
                    (k.name, x) for k, x in zip(
                        g.type.fields, g.values, strict=True)
                    if x is not None)

    def _thing(self, o: Obj) -> _Thing:
        go_on()
        self._things += 1
        if self._things > _MOST_THINGS:
            raise ValueError("more than a place has")
        t, name = _Thing(), o.type.name.lower()
        if name.endswith(".prefab") and name not in self._within \
                and (like := self.prefab(name)) is not None:
            self._within.append(name)
            try:
                base = self._thing(like)
            finally:
                self._within.pop()
            t.inside, t.parts = base.inside, base.parts
        self._over(t, o)
        return t

    def _models(self, t: _Thing, at: Place) -> Iterator[tuple[str, Place]]:
        at = _after(at, t.at) if t.at else at
        for part in t.parts.values():
            if path := _model_of(part):
                more = _place(part.get("_offsetTransform"))
                yield path, _after(at, more) if more else at
            for one in part.get(_MANY, {}).values():
                if path := _model_of(one):
                    raw = one.get("_transforms") or b""
                    for i in range(0, len(raw) - 39, 40):
                        yield path, _after(at, _place(raw[i:i + 40]))
        for c in t.inside.values():
            yield from self._models(c, at)

    def level(self, path: str) -> list[tuple[str, Place]]:
        """All models of a place."""
        data = self.files.get(path)
        if data is None:
            raise ValueError("no such place")
        self._things = 0
        return [m for o in SF.read_lists(data)
                if o.type.name != "SceneLevelDataReflect"
                for m in self._models(self._thing(o), _HERE)]


# -- pictures --------------------------------------------------------------------

_FORMS = {b"DXT1": "bc1", b"DXT5": "bc3", b"ATI1": "bc4", b"BC4U": "bc4",
          b"ATI2": "bc5", b"BC5U": "bc5"}
_DX10 = {71: "bc1", 72: "bc1", 77: "bc3", 78: "bc3", 80: "bc4", 83: "bc5",
         98: "bc7", 99: "bc7"}


def read_picture(data: bytes, most: int) -> Picture | None:
    """A DDS file without the levels that are wider than ``most``, or None
    for one of another kind."""
    if data[:4] != b"DDS " or len(data) < 148:
        return None
    h, w = struct.unpack_from("<2I", data, 12)
    many, = struct.unpack_from("<I", data, 28)
    at, form = 128, _FORMS.get(data[84:88])
    if data[84:88] == b"DX10":
        at, form = 148, _DX10.get(struct.unpack_from("<I", data, 128)[0])
    if form is None or not w or not h:
        return None
    head, levels = data[:at], []
    block = 8 if form in ("bc1", "bc4") else 16
    for i in range(max(1, many)):
        size = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block
        if at + size > len(data):
            break
        if max(w, h) <= most or i == many - 1:
            levels.append((w, h, data[at:at + size]))
        at += size
        if w == h == 1:
            break
        w, h = max(1, w // 2), max(1, h // 2)
    return Picture(form, tuple(levels), head) if levels else None


# -- the land -------------------------------------------------------------------


def _land(files: _Files, x: float, z: float) -> tuple[Vec, array, bytes]:
    """The land around there: its middle, heights and colours. Each of the
    game's squares has as many points as this."""
    from PIL import Image
    step, many = WIDE // POINTS, POINTS
    i0, j0 = round(x / step) - many // 2, round(-z / step) - many // 2
    colour = Image.new("RGB", (many, many), (70, 74, 50))
    heights = array("f", bytes(4 * many * many))
    found = 0
    for ti in range(i0 // many, (i0 + many - 1) // many + 1):
        for tj in range(j0 // many, (j0 + many - 1) // many + 1):
            square = f"{ti}_{-tj - 1}"
            c, h, t = (files.get(_LAND + p) for p in (
                f"color/terrain_{square}_color_c.dds",
                f"height16f/terrain_{square}_height_h.dds",
                f"heighttable/sector_{square}.xml"))
            if c is None or h is None or t is None \
                    or struct.unpack_from("<2I", h, 12) != (many, many) \
                    or len(h) < 128 + 2 * many * many:
                continue
            high, low = (re.search(rb'_height%s="([-\d.]+)"' % w, t)
                         for w in (b"Range", b"Offset"))
            if high is None or low is None:
                continue
            k, o = float(high[1]) / 65535, float(low[1])
            found += 1
            u, v = ti * many - i0, tj * many - j0
            with Image.open(io.BytesIO(c)) as im:
                colour.paste(im.convert("RGB").resize((many, many)), (u, v))
            raw = array("H", h[128:128 + 2 * many * many])
            a, b = max(0, u), min(many, u + many)
            for row in range(max(0, v), min(many, v + many)):
                from_ = (row - v) * many - u
                heights[row * many + a:row * many + b] = array("f", [
                    o + k * q for q in raw[from_ + a:from_ + b]])
    if not found:
        raise ValueError("no land")
    at = (i0 + many // 2) * step, -(j0 + many // 2) * step
    middle = heights[many * many // 2 + many // 2]
    return ((float(at[0]), middle, float(at[1])),
            array("f", [q - middle for q in heights]), colour.tobytes())


# -- all of it -------------------------------------------------------------------


def _rows(at: Place, middle: Vec) -> Rows:
    (a, b, c), q, p = at
    x, y, z = (_turn(q, v) for v in ((a, 0, 0), (0, b, 0), (0, 0, c)))
    return (x[0], y[0], z[0], p[0] - middle[0],
            x[1], y[1], z[1], p[1] - middle[1],
            -x[2], -y[2], -z[2], middle[2] - p[2])


def _corners(m: SF.Model, r: Rows) -> Iterator[Vec]:
    for i in range(8):
        v = [m.low[k] + m.size[k] * (i >> k & 1) for k in range(3)]
        yield tuple(sum(r[4 * n + k] * v[k] for k in range(3)) + r[4 * n + 3]
                    for n in range(3))


def _away(x: float, z: float, boxes: Iterable[Vec]) -> float:
    """How far it is to the nearest of these."""
    return min(math.hypot(max(w - x, 0, x - e), max(s - z, 0, z - n))
               for w, s, e, n in boxes)


def _build(files: _Files, name: str) -> Scene:
    world, spots = _World(files), SPOTS[name]
    levels: dict[str, tuple[list[tuple[str, Place]], ...]] = {}
    for what, spot in spots.items():
        got = []
        for model in spot.models:
            try:
                got.append(world.level(f"{_ROOT}{model}.palevel"))
            except LoadCancelled:
                raise
            except Exception as e:  # noqa: BLE001 - the others are shown
                logger.info("camp: %s not read: %s", model, type(e).__name__)
                got.append([])
        levels[what] = tuple(got)
    if not any(any(x) for x in levels.values()):
        raise ValueError("no camp")
    w, s, e, n = around(name, TRAINING)
    middle, heights, colour = _land(files, (w + e) / 2, (s + n) / 2)
    boxes = [x.box for x in spots.values()]
    squares = {(int((x + i) // _SQUARE), int((z + j) // _SQUARE))
               for w, s, e, n in boxes for x in (w, e) for z in (s, n)
               for i in (-_FAR, 0, _FAR) for j in (-_FAR, 0, _FAR)}
    rest: list[tuple[str, Place]] = []
    for path in files.squares(squares):
        try:
            rest += [m for m in world.level(path) if _away(
                m[1][2][0], m[1][2][2], boxes) < _FAR]
        except LoadCancelled:
            raise
        except Exception as e_:  # noqa: BLE001 - the others are shown
            logger.info("camp: %s not read: %s", path.rpartition("/")[2],
                        type(e_).__name__)

    models: dict[str, SF.Model | None] = {}

    def body(path: str, text: str) -> str:
        """The file with the corners that ``path`` is about."""
        at = re.search(r'<StaticMesh Path="([^"]+)"', text)
        return at[1] if at else path[:-1]

    def model(path: str) -> SF.Model | None:
        if path not in models:
            models[path] = None
            try:
                if path.endswith(".pat"):
                    if (data := files.get(path)) is not None:
                        models[path] = SF.read_tree(data)
                elif (told := files.get(path)) is not None:
                    text = told.decode("utf-8", "replace")
                    data = files.get(body(path, text))
                    if data is not None:
                        models[path] = SF.read_model(data, text)
            except LoadCancelled:
                raise
            except Exception as e:  # noqa: BLE001 - the others are shown
                logger.info("camp: a model not read: %s", type(e).__name__)
        return models[path]

    simpler: dict[str, list[SF.Model]] = {}

    def from_afar(path: str, m: SF.Model, far: float, big: float) -> str:
        """That model in the form for so far away, as one of ``models``."""
        nth = sum(far > x for x in _SIMPLER) + (big < 2 * _SMALL)
        if not nth or sum(x.count for x in m.parts) < 3 * _MANY_SIDES:
            return path
        if path not in simpler:
            simpler[path] = []
            try:
                told = files.get(path) or b""
                text = told.decode("utf-8", "replace")
                if path.endswith(".pat"):
                    small = SF.read_tree(told, 1500)
                    simpler[path] = [m, small, small]
                elif (data := files.get((at := body(path, text)) + "lod")
                      ) is not None:
                    simpler[path] = SF.read_simpler(
                        data, files.get(at) or b"", text)
            except LoadCancelled:
                raise
            except Exception as e:  # noqa: BLE001 - as it is, then
                logger.info("camp: no simpler form: %s", type(e).__name__)
        forms = simpler[path]
        if not forms:
            return path
        nth = min(nth, len(forms)) - 1
        if forms[nth] is m:
            return path
        models[f"{path}#{nth}"] = forms[nth]
        return f"{path}#{nth}"

    def put(many: Iterable[tuple[str, Place]], near: bool
            ) -> dict[str, tuple[Rows, ...]]:
        out: dict[str, list[Rows]] = {}
        for path, at in many:
            if (m := model(path)) is None or not m.parts:
                continue
            if not near:
                big = max(a * abs(b) for a, b in zip(
                    m.size, at[0], strict=True))
                far = _away(at[2][0], at[2][2], boxes)
                if big < _SMALL and far > _NEAR:
                    continue
                path = from_afar(path, m, far, big)
            out.setdefault(path, []).append(_rows(at, middle))
        return {p: tuple(x) for p, x in out.items()}

    placed = {what: tuple(put(x, True) for x in of)
              for what, of in levels.items()}
    if not any(any(x) for x in placed.values()):
        raise ValueError("no models")       # the flat plan may have them
    beside = put(rest, False)
    pictures: dict[str, Picture] = {}
    bad: set[str] = set()

    def picture(path: str, most: int) -> None:
        if not path or path in pictures or path in bad:
            return
        try:
            data = files.get(path)
            pic = None if data is None else read_picture(data, most)
        except LoadCancelled:
            raise
        except Exception as e:  # noqa: BLE001 - it is shown without
            logger.info("camp: a picture not read: %s", type(e).__name__)
            pic = None
        if pic is None:
            bad.add(path)
        else:
            pictures[path] = pic
    for path in (GRASS, SOIL):
        picture(path, 512)
    own = {p for of in placed.values() for x in of for p in x}
    for group, most in ((own, 512), (set(beside) - own, 256)):
        for path in sorted(group):
            for part in models[path].parts:
                # the rocks are big, and there are few pictures of them
                picture(part.picture, 1024 if part.kind == "TerrainMesh"
                        else most)
                picture(part.bumps, 256)
    bounds = {}
    for what, of in placed.items():
        w, s, e, n = spots[what].box
        pts = [c for x in of[:1] for p, rows in x.items() for r in rows
               for c in _corners(models[p], r)]
        # only how high it is: some have posts all over the city
        inside = [c[1] for c in pts
                  if w - 2 <= c[0] + middle[0] <= e + 2
                  and s - 2 <= middle[2] - c[2] <= n + 2]
        x, z = (w + e) / 2 - middle[0], middle[2] - (s + n) / 2
        ground = land_height(heights, x, z)
        # some stand on rocks, high over the land
        feet = sorted(r[7] for x in of[:1] for rows in x.values()
                      for r in rows if w <= r[3] + middle[0] <= e
                      and s <= middle[2] - r[11] <= n)
        if feet and abs(feet[len(feet) // 2] - ground) > 1.5:
            ground = feet[len(feet) // 2]
        high = max(inside, default=ground + 3)
        bounds[what] = (
            (w - middle[0], min(ground, high - 1), middle[2] - n),
            (e - middle[0], min(high, ground + 14), middle[2] - s))
    logger.info("camp: %d models, %d pictures, %d things not read",
                len(models), len(pictures), world.unread)
    return Scene(name, middle, heights, colour,
                 {p: m for p, m in models.items() if m is not None and (
                     p in own or p in beside)},
                 pictures, placed, beside, bounds)


def load_scene(catalog: Catalog | None, name: str,
               cancelled: Callable[[], bool] = lambda: False) -> Scene | None:
    """A camp, or None when the game's files don't give one. Takes some
    seconds: call it from a worker. Raises :class:`LoadCancelled` soon after
    ``cancelled`` says so."""
    if catalog is None:
        return None
    try:
        with stoppable(cancelled):
            return _build(_Files(catalog), name)
    except LoadCancelled:
        raise
    except Exception as e:  # noqa: BLE001 - there is a plan without it
        logger.warning("camp: not read: %s", type(e).__name__)
        return None


