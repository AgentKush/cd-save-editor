"""Draws a ``camp_scene.Scene`` with the graphics card (OpenGL 3.3).

It draws into a picture of its own and not into the window, so a window that
was made without OpenGL stays as it is. :func:`start` gives None on a computer
that can't; ``camp_3d`` has the widget that shows the pictures.
"""
from __future__ import annotations

import logging
import struct
from array import array
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace

from PySide6.QtCore import QSize
from PySide6.QtGui import (
    QImage,
    QMatrix4x4,
    QOffscreenSurface,
    QOpenGLContext,
    QSurfaceFormat,
    QVector3D,
    QVector4D,
)
from PySide6.QtOpenGL import (
    QOpenGLBuffer,
    QOpenGLFramebufferObject,
    QOpenGLFramebufferObjectFormat,
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLTexture,
    QOpenGLVertexArrayObject,
)
from shiboken6 import VoidPtr

from cdse.engine.camp_scene import GRASS, POINTS, SOIL, Picture, Scene
from cdse.engine.scene_file import Model, Part

logger = logging.getLogger(__name__)

__all__ = ["Look", "Painter3D", "start"]

_COMMON = """#version 330 core
"""
_VERTEX = _COMMON + """
layout(location=0) in vec4 pw; layout(location=1) in vec2 uv;
layout(location=2) in vec2 packed_; layout(location=6) in vec4 tree;
layout(location=3) in vec4 m0; layout(location=4) in vec4 m1;
layout(location=5) in vec4 m2;
uniform int form; uniform vec3 lo, size; uniform mat4 vp, sun;
uniform float lift;
out vec2 tc; out vec3 wp, nn, tt; out float hand; out vec4 sp;
vec3 un(float x, float y, float s) {
  vec2 v = vec2(x, y) / 1023. * 2. - 1.;
  return normalize(vec3(v, s * sqrt(max(0., 1. - dot(v, v)))));
}
void main() {
  vec4 p = vec4(lo + (form == 1 ? pw.xzy : pw.xyz) * size, 1);
  wp = vec3(dot(m0, p), dot(m1, p), dot(m2, p));
  float w = floor(pw.w * 65535. + .5), a = floor(packed_.x * 65535. + .5),
        b = floor(packed_.y * 65535. + .5);
  vec3 n = un(mod(w, 1024.), mod(a, 1024.), w >= 32768. ? 1. : -1.);
  float f = floor(b / 16384.);
  vec3 t = un(floor(a / 1024.) + mod(b, 16.) * 64.,
              mod(floor(b / 16.), 1024.), mod(f, 2.) > .5 ? 1. : -1.);
  if (form == 1) {
    n = normalize(tree.xzy * 2. - 1.);
    t = normalize(cross(n, vec3(.1, .9, .2)));
    f = 0.;
  }
  mat3 m = transpose(mat3(m0.xyz, m1.xyz, m2.xyz));
  nn = normalize(m * n);
  tt = m * t;
  hand = f >= 2. ? 1. : -1.;
  tc = uv;
  gl_Position = vp * vec4(wp, 1);
  gl_Position.z -= lift * gl_Position.w;
  sp = sun * vec4(wp + nn * .07, 1);
}
"""
_LAND = _COMMON + """
uniform sampler2D high; uniform mat4 vp, sun;
out vec2 tc; out vec3 wp, nn, tt; out float hand; out vec4 sp;
const int MANY = POINTS;
float h(ivec2 p) {
  return texelFetch(high, clamp(p, ivec2(0), ivec2(MANY - 1)), 0).r;
}
void main() {
  int q = gl_VertexID / 6, c = gl_VertexID % 6;
  ivec2 p = ivec2(q % (MANY - 1), q / (MANY - 1))
      + ivec2(c == 1 || c == 2 || c == 4, c == 2 || c == 4 || c == 5);
  float step = 1024. / float(MANY);
  wp = vec3(float(p.x) * step - 512., h(p) - .12, float(p.y) * step - 512.);
  nn = normalize(vec3(h(p - ivec2(1, 0)) - h(p + ivec2(1, 0)), 2. * step,
                      h(p - ivec2(0, 1)) - h(p + ivec2(0, 1))));
  tt = vec3(1, 0, 0);
  hand = 1.;
  tc = vec2(0);
  gl_Position = vp * vec4(wp, 1);
  sp = sun * vec4(wp + nn * .07, 1);
}
""".replace("POINTS", str(POINTS))
_PIXEL = _COMMON + """
in vec2 tc; in vec3 wp, nn, tt; in float hand; in vec4 sp;
out vec4 colour;
uniform sampler2D base, bumps, shade, area, grass, soil;
uniform vec3 tint, light, eye, middle, sky;
uniform float cut, bump, solid, fog;
uniform int kind;
// how a building is shown: what it is mixed with, and how much is there
uniform vec4 wash; uniform float there;
// whether the card mixes what is half there by itself
uniform int soft;
// the plots: west, north, east and south side, and their colours
uniform vec4 plots[8], inks[8]; uniform int many;
const vec3 W = vec3(.3, .59, .11);
vec3 lin(vec3 c) { return pow(c, vec3(2.2)); }
float noise() {
  return fract(52.9829189 * fract(dot(gl_FragCoord.xy,
                                      vec2(.06711056, .00583715))));
}
float lit() {
  vec3 s = sp.xyz / sp.w * .5 + .5;
  if (any(lessThan(s, vec3(0))) || any(greaterThan(s, vec3(1)))) return 1.;
  float r = 0.;
  vec2 d = 1.3 / vec2(textureSize(shade, 0));
  for (int i = -1; i <= 1; i++) for (int j = -1; j <= 1; j++)
    r += texture(shade, s.xy + d * vec2(i, j)).r + .0009 < s.z ? 0. : 1.;
  return r / 9.;
}
vec3 look(sampler2D t, vec2 u) {
  vec3 a = lin(texture(t, u).rgb), b = lin(texture(t, u / 5.3 + .37).rgb),
       m = lin(textureLod(t, vec2(.5), 20.).rgb);
  vec3 k = mix(a, b, .35) / max(dot(m, W), .01);
  return mix(vec3(dot(k, W)), k, .45);
}
vec3 around_(sampler2D t, vec3 p, vec3 w, float s) {
  return look(t, p.xz / s) * w.y + look(t, p.zy / s) * w.x
      + look(t, p.xy / s) * w.z;
}
vec3 land(vec3 p, vec3 n) {
  vec3 c = lin(texture(area, p.xz / 1024. + .5).rgb);
  float g = smoothstep(0., .03, c.g - c.r) * smoothstep(.55, .8, n.y);
  vec3 w = pow(abs(n), vec3(4.));
  w /= w.x + w.y + w.z;
  c = mix(vec3(dot(c, W)), c, .62);
  // the map has no colour for the rock that the game puts on a steep side
  c = mix(c, vec3(.15, .14, .12), (1. - smoothstep(.45, .75, n.y))
      * (1. - smoothstep(.01, .08, dot(c, W))));
  return c * mix(around_(soil, p, w, 2.6), around_(grass, p, w, 3.1), g)
      * .62;
}
vec3 grid(vec3 c) {
  for (int i = 0; i < many; i++) {
    vec2 a = wp.xz - plots[i].xy, b = plots[i].zw - wp.xz;
    float e = min(min(a.x, a.y), min(b.x, b.y));
    if (e < 0.) continue;
    float px = max(fwidth(wp.x), fwidth(wp.z));
    vec2 f = abs(fract(a - .5) - .5);
    float line = 1. - smoothstep(.02, .02 + 1.5 * px, min(f.x, f.y));
    line *= .30 * clamp(.25 / px - .5, 0., 1.);
    float rim = 1. - smoothstep(.10, .10 + 1.5 * px, e);
    c = mix(c, inks[i].rgb, inks[i].a * max(max(line, rim), .10));
  }
  return c;
}
void main() {
  vec4 c = texture(base, tc);
  float seen = there;
  if (cut > 0. && c.a < cut) discard;
  if (kind == 2) { colour = vec4(gl_FragCoord.z, 0, 0, 1); return; }
  c.rgb = lin(c.rgb) * mix(tint, vec3(dot(tint, W)), .3);
  vec3 n = normalize(nn), v = normalize(eye - wp);
  bool wet = kind == 3 || kind == 7 && abs(n.y) > .6;
  if (kind == 7)
    c = vec4(wet ? vec3(.035, .075, .07) : land(wp, n), 1);
  if (kind == 4 || kind == 5) c = vec4(land(wp, n), 1);
  if (kind == 6) {
    // what is between the eye and the camp must not hide it
    float d = length(eye - wp) / length(eye - middle);
    float k = smoothstep(.60, .76, d);
    seen = k + (noise() - .5) * .25 * step(.001, k) * step(k, .999);
    if (seen < .02 || soft == 0 && k <= noise()) discard;
    seen = there < 1. ? k * there : seen;
    c.rgb = max(mix(vec3(dot(c.rgb, W)), c.rgb, 1.2), vec3(0)) * .72;
  }
  if (bump > 0.) {
    vec2 b = texture(bumps, tc).rg * 2. - 1.;
    vec3 t = normalize(tt - n * dot(tt, n)), q = cross(n, t) * hand;
    n = normalize(n * sqrt(max(.05, 1. - dot(b, b))) + t * b.x + q * b.y);
  }
  // a leaf is lit as its tree is, on both sides
  if (dot(nn, v) < 0. && kind != 5 && kind != 6) n = -n;
  float l = dot(n, light);
  l = (kind == 6 ? l * .45 + .55 : max(l, 0.)) * lit();
  vec3 dim = mix(vec3(.20, .17, .13), vec3(.38, .44, .54), n.y * .5 + .5);
  vec3 h = normalize(light + v);
  float s = wet ? pow(max(dot(n, h), 0.), 90.) * .8
                      : pow(max(dot(n, h), 0.), 24.) * .04;
  vec3 r = c.rgb * (dim + l * vec3(1.75, 1.55, 1.25))
      + s * l * vec3(1, .95, .8);
  if (wet)
    r = mix(r, sky * vec3(.30, .42, .48),
            .22 + .6 * pow(1. - max(dot(n, v), 0.), 3.));
  r = mix(r, sky, clamp((length(eye - wp) - fog) / (fog * 1.7), 0., 1.) * .9);
  r = r * (1. + r / 5.) / (1. + r);
  r = pow(r * 1.3, vec3(1. / 2.2));
  r = mix(vec3(dot(r, W)), r, .97);
  r = mix(r, r * r * (3. - 2. * r), .35);
  if (kind == 5) r = grid(r);
  r = mix(r, wash.rgb, wash.a);
  colour = vec4(r, kind == 6 || there < 1. ? seen : c.a * solid);
}
"""
#: the game's forms of pictures, what OpenGL calls them, and what it has to
#: be able to for it
_FORMS = {
    "bc1": (QOpenGLTexture.TextureFormat.RGBA_DXT1, "s3tc"),
    "bc3": (QOpenGLTexture.TextureFormat.RGBA_DXT5, "s3tc"),
    "bc4": (QOpenGLTexture.TextureFormat.R_ATI1N_UNorm, ""),
    "bc5": (QOpenGLTexture.TextureFormat.RG_ATI2N_UNorm, ""),
    "bc7": (QOpenGLTexture.TextureFormat.RGB_BP_UNorm, "bptc")}
_OVER = "MeshDecal", "Translucent", "WaterPool", "Liquid"
_WATER = "WaterPool", "Liquid"
_SKY = QVector3D(.60, .69, .80)
_DEPTH, _BLEND, _COVER = 0x0B71, 0x0BE2, 0x809E
_SHADE = 4096


@dataclass
class _Shape:
    """A model on the card."""

    of: Model
    vao: QOpenGLVertexArrayObject
    keep: tuple[QOpenGLBuffer, QOpenGLBuffer]


@dataclass(frozen=True)
class Look:
    """How what is built on a spot is shown."""

    #: how much of it there is, from 0 to 1
    there: float = 1.
    #: red, green, blue, and how much of that
    wash: tuple[float, float, float, float] = (0., 0., 0., 0.)


@dataclass
class _Group:
    """Models that are shown in the same way."""

    spot: str
    nth: int
    rows: list[tuple[str, QOpenGLBuffer, int]] = field(default_factory=list)


def _vector(v) -> QVector3D:
    return QVector3D(*v)


def start() -> Painter3D | None:
    """One that draws, or None where that isn't possible."""
    try:
        form = QSurfaceFormat()
        form.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
        form.setVersion(3, 3)
        form.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        context = QOpenGLContext()
        context.setFormat(form)
        if not context.create() or context.isOpenGLES() \
                or context.format().version() < (3, 3):
            return None
        surface = QOffscreenSurface()
        surface.setFormat(context.format())
        surface.create()
        if not surface.isValid() or not context.makeCurrent(surface):
            return None
        try:
            return Painter3D(context, surface)
        finally:
            context.doneCurrent()
    except Exception as e:  # noqa: BLE001 - there is a flat plan too
        logger.warning("camp: no 3D: %s", type(e).__name__)
        return None


class Painter3D:
    """A camp on the graphics card. Only on the thread that made it."""

    def __init__(self, context: QOpenGLContext, surface: QOffscreenSurface):
        self._context, self._surface = context, surface
        self.gl = context.extraFunctions()
        self.gl.initializeOpenGLFunctions()
        # without a card of its own it would take seconds for a picture
        card = str(self.gl.glGetString(0x1F01) or "").lower()
        if any(x in card for x in ("llvmpipe", "softpipe", "swiftshader",
                                   "basic render")):
            raise RuntimeError("no graphics card")
        names = {bytes(x.data()).decode() for x in context.extensions()}
        have = {k for k in ("s3tc", "bptc") if any(k in n for n in names)}
        self._forms = {f: gl for f, (gl, needs) in _FORMS.items()
                       if not needs or needs in have}
        self._things = self._program(_VERTEX)
        self._ground = self._program(_LAND)
        self._places: dict[tuple[int, str], int] = {}
        self._bare = QOpenGLVertexArrayObject()
        self._bare.create()
        self.scene: Scene | None = None
        self._shade: QOpenGLFramebufferObject | None = None
        self._target: QOpenGLFramebufferObject | None = None
        self._forget()

    def _program(self, vertex: str) -> QOpenGLShaderProgram:
        p = QOpenGLShaderProgram()
        kinds = QOpenGLShader.ShaderTypeBit
        if not (p.addShaderFromSourceCode(kinds.Vertex, vertex)
                and p.addShaderFromSourceCode(kinds.Fragment, _PIXEL)
                and p.link()):
            logger.warning("camp: shader: %s", p.log()[:400])
            raise RuntimeError("shader")
        return p

    def _forget(self) -> None:
        self._shapes: dict[str, _Shape] = {}
        self._pictures: dict[str, QOpenGLTexture] = {}
        self._groups: list[_Group] = []
        self._land_pictures: dict[str, QOpenGLTexture] = {}
        self._sun = QMatrix4x4()
        self._light = QVector3D(.45, .75, .5).normalized()
        self._weak = False
        #: what the shadows were drawn for
        self._shaded: object = None

    def begin(self) -> bool:
        return self._context.makeCurrent(self._surface)

    def end(self) -> None:
        self._context.doneCurrent()

    def clear(self) -> None:
        """Give back what the camp takes on the card."""
        if not self.begin():
            return
        try:
            for t in (*self._pictures.values(),
                      *self._land_pictures.values()):
                t.destroy()
            for s in self._shapes.values():
                s.vao.destroy()
                for b in s.keep:
                    b.destroy()
            for g in self._groups:
                for _n, b, _c in g.rows:
                    b.destroy()
            self._shade = self._target = None
            self._forget()
            self.scene = None
        finally:
            self.end()

    # -- onto the card ----------------------------------------------------

    def load(self, scene: Scene) -> Iterator[float]:
        """Bring a camp onto the card, a little at a time; gives how much of
        it is there. :meth:`begin` has to be before each step."""
        self.scene = scene
        white = self._texture(1, 1, b"\xff" * 4)
        flat = self._texture(1, 1, b"\x80\x80\xff\xff")
        self._land_pictures = {"white": white, "flat": flat}
        rgba = bytearray(b"\xff" * (4 * POINTS * POINTS))
        for i in range(3):
            rgba[i::4] = scene.colour[i::3]
        self._land_pictures["area"] = self._texture(
            POINTS, POINTS, bytes(rgba), QOpenGLTexture.WrapMode.ClampToEdge)
        self._land_pictures["high"] = self._heights(scene.heights)
        yield 0.
        todo = [(name, k) for k, of in enumerate((scene.models,
                                                  scene.pictures))
                for name in of]
        for i, (name, k) in enumerate(todo):
            try:
                if k:
                    self._pictures[name] = self._picture(scene.pictures[name])
                else:
                    m = scene.models[name]
                    self._shapes[name] = self._shape(m)
                    self._shapes[name].of = replace(m, corners=b"", index=b"")
            except (ValueError, OSError, struct.error) as e:
                logger.info("camp: not shown: %s", type(e).__name__)
            yield i / len(todo)
        for spot, of in (("", (scene.around,)), *scene.spots.items()):
            for nth, models in enumerate(of):
                g = _Group(spot, nth)
                for name, rows in models.items():
                    b = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
                    b.create()
                    b.bind()
                    raw = array("f", [x for r in rows for x in r]).tobytes()
                    b.allocate(raw, len(raw))
                    g.rows.append((name, b, len(rows)))
                self._groups.append(g)
            yield 1.
        xs = [c[0] for box in scene.boxes.values() for c in box]
        zs = [c[2] for box in scene.boxes.values() for c in box]
        mid = QVector3D((min(xs) + max(xs)) / 2, 0, (min(zs) + max(zs)) / 2)
        r = max(max(xs) - min(xs), max(zs) - min(zs)) / 2 + 25
        self._sun = QMatrix4x4()
        self._sun.ortho(-r, r, -r, r, 1, 600)
        at = QMatrix4x4()
        at.lookAt(mid + self._light * 300, mid, QVector3D(0, 1, 0))
        self._sun *= at
        # it is all on the card now
        self.scene = replace(scene, models={}, pictures={})

    def _texture(self, w: int, h: int, rgba: bytes,
                 wrap=QOpenGLTexture.WrapMode.Repeat) -> QOpenGLTexture:
        t = self._new(w, h, QOpenGLTexture.TextureFormat.RGBA8_UNorm)
        t.setData(QOpenGLTexture.PixelFormat.RGBA,
                  QOpenGLTexture.PixelType.UInt8, rgba)
        t.generateMipMaps()
        t.setWrapMode(wrap)
        return t

    @staticmethod
    def _new(w: int, h: int, form, levels: int = 0) -> QOpenGLTexture:
        t = QOpenGLTexture(QOpenGLTexture.Target.Target2D)
        t.setFormat(form)
        t.setSize(w, h)
        t.setAutoMipMapGenerationEnabled(False)
        t.setMipLevels(levels or t.maximumMipLevels())
        t.allocateStorage()
        t.setMinMagFilters(QOpenGLTexture.Filter.LinearMipMapLinear,
                           QOpenGLTexture.Filter.Linear)
        t.setWrapMode(QOpenGLTexture.WrapMode.Repeat)
        t.setMaximumAnisotropy(4)
        return t

    def _picture(self, pic: Picture) -> QOpenGLTexture:
        form = self._forms.get(pic.form)
        if form is None:
            return self._texture(*pic.plain())
        w, h, _data = pic.levels[0]
        t = self._new(w, h, form, len(pic.levels))
        for i, (_w, _h, data) in enumerate(pic.levels):
            t.setCompressedData(i, len(data), data)
        return t

    def _heights(self, heights: array) -> QOpenGLTexture:
        t = self._new(POINTS, POINTS, QOpenGLTexture.TextureFormat.R32F, 1)
        t.setData(QOpenGLTexture.PixelFormat.Red,
                  QOpenGLTexture.PixelType.Float32, heights.tobytes())
        near = QOpenGLTexture.Filter.Nearest
        t.setMinMagFilters(near, near)
        return t

    def _shape(self, m: Model) -> _Shape:
        vao = QOpenGLVertexArrayObject()
        vao.create()
        vao.bind()
        kinds = QOpenGLBuffer.Type
        corners, index = (QOpenGLBuffer(k) for k in (
            kinds.VertexBuffer, kinds.IndexBuffer))
        for b, raw in ((corners, m.corners), (index, m.index)):
            b.create()
            b.bind()
            b.allocate(raw, len(raw))
        short, half, byte = 0x1403, 0x140B, 0x1401
        for at, n, kind, norm, begin in (
                ((0, 4, short, 1, 0), (1, 2, half, 0, 12),
                 (6, 4, byte, 1, 8)) if m.tree else
                ((0, 4, short, 1, 0), (1, 2, half, 0, 8),
                 (2, 2, short, 1, 12))):
            self.gl.glEnableVertexAttribArray(at)
            self.gl.glVertexAttribPointer(at, n, kind, norm, m.stride,
                                          VoidPtr(begin))
        vao.release()
        return _Shape(m, vao, (corners, index))

    # -- drawing ------------------------------------------------------------

    def _set(self, p: QOpenGLShaderProgram, name: str, value) -> None:
        key = p.programId(), name
        at = self._places.get(key)
        if at is None:
            at = self._places[key] = p.uniformLocation(name)
        if at < 0:
            return
        if isinstance(value, bool | int):
            p.setUniformValue1i(at, int(value))
        elif isinstance(value, float):
            p.setUniformValue1f(at, value)
        else:
            p.setUniformValue(at, value)

    def _common(self, p: QOpenGLShaderProgram, vp: QMatrix4x4,
                eye: QVector3D, middle: QVector3D, fog: float) -> None:
        p.bind()
        for i, name in enumerate(("base", "bumps", "shade", "area", "grass",
                                  "soil", "high")):
            self._set(p, name, i)
        for name, value in (("vp", vp), ("sun", self._sun), ("eye", eye),
                            ("light", self._light), ("middle", middle),
                            ("sky", _SKY), ("fog", fog), ("there", 1.),
                            ("wash", QVector4D()), ("many", 0)):
            self._set(p, name, value)

    def _draw_land(self, shadow: bool, plots) -> None:
        p = self._ground
        for name, value in (("kind", 2 if shadow else 5), ("cut", 0.),
                            ("bump", 0.), ("solid", 1.),
                            ("tint", QVector3D(1, 1, 1))):
            self._set(p, name, value)
        if not shadow:
            plots = plots[:8]
            self._set(p, "many", len(plots))
            for i, (box, ink) in enumerate(plots):
                self._set(p, f"plots[{i}]", QVector4D(*box))
                self._set(p, f"inks[{i}]", QVector4D(*ink))
        self._land_pictures["white"].bind(0)
        self._land_pictures["high"].bind(6)
        self._bare.bind()
        self.gl.glDrawArrays(4, 0, 6 * (POINTS - 1) ** 2)
        self._bare.release()

    def _draw_part(self, part: Part, many: int, shadow: bool, over: bool
                   ) -> None:
        p, own = self._things, self._land_pictures
        water = part.kind in _WATER
        (self._pictures.get(part.picture) or own["white"]).bind(0)
        kind = 2
        if not shadow:
            bumps = self._pictures.get(part.bumps)
            (bumps or own["flat"]).bind(1)
            self._set(p, "bump", 1. if bumps else 0.)
            self._set(p, "tint", _vector(part.tint))
            self._set(p, "solid", part.solid if over else 1.)
            kind = 3 if water else 4 if part.kind == "TerrainMesh" \
                else 6 if part.kind == "Tree" \
                else 7 if part.kind == "Pond" else 0
        self._set(p, "cut", .02 if over else .4 if part.holes else 0.)
        self._set(p, "kind", kind)
        # leaves go softly where they are faded out
        (self.gl.glEnable if kind == 6 and not self._weak
         else self.gl.glDisable)(_COVER)
        self.gl.glDrawElementsInstanced(4, part.count, 0x1405,
                                        VoidPtr(4 * part.first), many)

    def _draw_group(self, g: _Group, look: Look, shadow: bool, over: bool
                    ) -> None:
        gl, p = self.gl, self._things
        self._weak = look.there < 1
        self._set(p, "there", look.there)
        self._set(p, "wash", QVector4D(*look.wash))
        for name, rows, many in g.rows:
            shape = self._shapes.get(name)
            parts = [x for x in shape.of.parts
                     if (x.kind in _OVER) == over] if shape else ()
            if not parts:
                continue
            shape.vao.bind()
            rows.bind()
            for i in range(3):
                gl.glEnableVertexAttribArray(3 + i)
                gl.glVertexAttribPointer(3 + i, 4, 0x1406, 0, 48,
                                         VoidPtr(16 * i))
                gl.glVertexAttribDivisor(3 + i, 1)
            self._set(p, "form", int(shape.of.tree))
            self._set(p, "lo", _vector(shape.of.low))
            self._set(p, "size", _vector(shape.of.size))
            for part in parts:
                self._draw_part(part, many, shadow, over)
            shape.vao.release()

    def _draw(self, looks: Mapping[tuple[str, int], Look], shadow: bool
              ) -> None:
        gl, p = self.gl, self._things
        for over in (False,) if shadow else (False, True):
            if over:
                gl.glEnable(_BLEND)
                gl.glBlendFunc(0x0302, 0x0303)
                gl.glDepthMask(0)
            self._set(p, "lift", .00004 if over else 0.)
            for g in self._groups:
                look = looks.get((g.spot, g.nth)) if g.spot else Look()
                if look is None or look.there < 1:
                    continue
                self._draw_group(g, look, shadow, over)
        gl.glDepthMask(1)
        gl.glDisable(_BLEND)

    def _draw_weakly(self, looks: Mapping[tuple[str, int], Look]) -> None:
        """What isn't there: only its outside, and what is behind it too."""
        gl, p = self.gl, self._things
        weak = [(g, k) for g in self._groups
                if g.spot and (k := looks.get((g.spot, g.nth)))
                and k.there < 1]
        self._set(p, "lift", 0.)
        gl.glBlendFunc(0x0302, 0x0303)
        for g, look in weak:
            # first how far away it is, then its colours
            for colours in (0, 1):
                gl.glColorMask(colours, colours, colours, colours)
                (gl.glEnable if colours else gl.glDisable)(_BLEND)
                gl.glDepthFunc(0x0203)
                self._draw_group(g, look, False, False)
        gl.glColorMask(1, 1, 1, 1)
        gl.glDepthFunc(0x0201)
        gl.glDisable(_BLEND)

    @staticmethod
    def _canvas(size: QSize, samples: int, form: int
                ) -> QOpenGLFramebufferObject:
        f = QOpenGLFramebufferObjectFormat()
        f.setAttachment(QOpenGLFramebufferObject.Attachment.Depth)
        f.setSamples(samples)
        f.setInternalTextureFormat(form)
        return QOpenGLFramebufferObject(size, f)

    def paint(self, size: QSize, vp: QMatrix4x4, eye: QVector3D,
              middle: QVector3D, fog: float,
              looks: Mapping[tuple[str, int], Look],
              plots: list[tuple[tuple, tuple]], smooth: bool = True) -> QImage:
        """What is seen from ``eye``, or an empty picture when the card
        doesn't answer."""
        if self.scene is None or not self.begin():
            return QImage()
        gl = self.gl
        try:
            gl.glEnable(_DEPTH)
            gl.glDepthMask(1)
            gl.glDisable(_BLEND)
            own = self._land_pictures
            white = own["white"]
            solid = frozenset(k for k, x in looks.items() if x.there >= 1)
            if self._shade is None:
                self._shade = self._canvas(QSize(_SHADE, _SHADE), 0, 0x822E)
                self._shaded = None
            if self._shaded != solid:
                self._shaded = solid
                white.bind(2)
                self._shade.bind()
                gl.glViewport(0, 0, _SHADE, _SHADE)
                gl.glClearColor(1, 1, 1, 1)
                gl.glClear(0x4100)
                for p, draw in ((self._ground,
                                 lambda: self._draw_land(True, [])),
                                (self._things,
                                 lambda: self._draw(looks, True))):
                    self._common(p, self._sun, eye, middle, fog)
                    draw()
                self._shade.release()
            samples = 4 if smooth else 0
            if self._target is None or self._target.size() != size \
                    or bool(self._target.format().samples()) != smooth:
                self._target = self._canvas(size, samples, 0x8058)
            # not before: a new canvas takes the place of what was bound last
            for unit, t in ((3, own["area"]),
                            (4, self._pictures.get(GRASS, white)),
                            (5, self._pictures.get(SOIL, white))):
                t.bind(unit)
            self._target.bind()
            gl.glViewport(0, 0, size.width(), size.height())
            gl.glClearColor(_SKY.x() * 1.2, _SKY.y() * 1.15, _SKY.z() * 1.1,
                            1)
            gl.glClear(0x4100)
            gl.glActiveTexture(0x84C2)
            gl.glBindTexture(0x0DE1, self._shade.texture())
            gl.glActiveTexture(0x84C0)
            self._common(self._ground, vp, eye, middle, fog)
            self._draw_land(False, plots)
            self._common(self._things, vp, eye, middle, fog)
            self._set(self._things, "soft", int(smooth))
            self._draw(looks, False)
            self._draw_weakly(looks)
            gl.glDisable(_COVER)
            # Qt would take what is left in it for see-through
            gl.glColorMask(0, 0, 0, 1)
            gl.glClearColor(0, 0, 0, 1)
            gl.glClear(0x4000)
            gl.glColorMask(1, 1, 1, 1)
            self._target.release()
            return self._target.toImage().convertToFormat(
                QImage.Format.Format_RGB32)
        finally:
            self.end()
