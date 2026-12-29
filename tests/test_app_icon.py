"""The app has the game's icon."""
import os
import struct
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QIcon, QImage, QPainter
from PySide6.QtWidgets import QApplication

from cdse.archive import exe_icon
from cdse.gui import app_icon
from cdse.gui.look import art


def picture(px: int) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray
    im = QImage(px, px, QImage.Format.Format_ARGB32)
    im.fill(QColor("#aabb11"))
    out = QByteArray()
    buf = QBuffer(out)
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    im.save(buf, "PNG")
    return bytes(out)


def program(pictures: list[tuple[int, bytes]]) -> bytes:
    """The least of a Windows program that has an icon."""
    base, start = 0x1000, 0x200

    def folder(rows):
        return bytes(12) + struct.pack("<2H", 0, len(rows)) + b"".join(
            struct.pack("<2I", a, b) for a, b in rows)
    res, late = bytearray(0x400), bytearray()

    def data(at, content):
        struct.pack_into("<2I", res, at, base + 0x400 + len(late),
                         len(content))
        late.extend(content)
    deep = 0x80000000
    group = struct.pack("<3H", 0, 1, len(pictures))
    kinds = folder([(3, deep | 0x40), (14, deep | 0x100)])
    res[:len(kinds)] = kinds
    listed = folder([(n, deep | 0x200 + 0x20 * n)
                     for n in range(1, len(pictures) + 1)])
    res[0x40:0x40 + len(listed)] = listed
    for n, (px, content) in enumerate(pictures, 1):
        at = 0x200 + 0x20 * n
        res[at:at + 24] = folder([(1033, 0x300 + 16 * n)])
        data(0x300 + 16 * n, content)
        group += struct.pack("<4B2HIH", px, px, 0, 0, 1, 32, len(content), n)
    res[0x100:0x118] = folder([(1, deep | 0x120)])
    res[0x120:0x138] = folder([(1033, 0x140)])
    data(0x140, group)
    out = bytearray(start)
    out[:2] = b"MZ"
    struct.pack_into("<I", out, 0x3C, 0x40)
    out[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<H", out, 0x46, 1)
    struct.pack_into("<H", out, 0x54, 0xF0)
    struct.pack_into("<H", out, 0x58, 0x20B)
    struct.pack_into("<I", out, 0x58 + 112 + 16, base)
    size = len(res) + len(late)
    struct.pack_into("<4I", out, 0x58 + 0xF0 + 8, size, base, size, start)
    return bytes(out + res + late)


def test_every_size_of_it_is_read(tmp_path, qapp):
    exe, ico = tmp_path / "a.exe", tmp_path / "a.ico"
    exe.write_bytes(program([(16, picture(16)), (32, picture(32))]))
    ico.write_bytes(exe_icon.read(exe))
    icon = QIcon(str(ico))
    assert sorted(s.width() for s in icon.availableSizes()) == [16, 32]
    assert icon.pixmap(32).toImage().pixelColor(9, 9).name() == "#aabb11"


def test_what_has_none_is_refused(tmp_path):
    exe = tmp_path / "a.exe"
    whole = program([(16, picture(16))])
    for data in (b"", b"MZ", b"text" * 99, whole[:0x300], whole[:-20],
                 program([])):
        exe.write_bytes(data)
        with pytest.raises(ValueError):
            exe_icon.read(exe)


@pytest.fixture
def place(tmp_path, monkeypatch):
    monkeypatch.setattr(app_icon, "app_data_dir", lambda: tmp_path / "app")
    monkeypatch.setattr(app_icon, "IS_MACOS", False)
    monkeypatch.setattr(app_icon, "BUILT_IN", tmp_path / "game.ico")
    game = tmp_path / "game"
    (game / "bin64").mkdir(parents=True)
    yield game
    art.use_icon(None)


def seal() -> str:
    """The middle of what the sidebar and the About page show."""
    im = QImage(40, 40, QImage.Format.Format_ARGB32)
    im.fill(0)
    p = QPainter(im)
    art.emblem(p, QRectF(0, 0, 40, 40), rim=True)
    p.end()
    return im.pixelColor(9, 20).name()


def colour(app) -> str:
    return app.windowIcon().pixmap(16).toImage().pixelColor(8, 8).name()


def test_the_window_gets_it_and_it_is_kept(place, qapp):
    app = QApplication.instance()
    app_icon.put_on(app)
    assert colour(app) != "#aabb11" != seal()
    exe = place / "bin64" / "CrimsonDesert.exe"
    exe.write_bytes(program([(16, picture(16))]))
    app_icon.use_game(app, place).join(10)
    qapp.processEvents()
    assert colour(app) == "#aabb11" == seal()
    app.setWindowIcon(QIcon())
    exe.unlink()
    app_icon.put_on(app)                    # the next start
    assert colour(app) == "#aabb11" == seal()
    assert app_icon.use_game(app, place) is None


def test_without_it_the_apps_own_stays(place, qapp):
    app = QApplication.instance()
    app_icon.put_on(app)
    before, sealed = colour(app), seal()
    assert app_icon.use_game(app, None) is None
    app_icon.use_game(app, place).join(10)
    qapp.processEvents()
    assert colour(app) == before
    (place.parent / "app").mkdir(exist_ok=True)
    (place.parent / "app" / "game.ico").write_bytes(b"broken")
    app_icon.put_on(app)
    assert (colour(app), seal()) == (before, sealed)


@pytest.mark.skipif("CDSE_GAME_DIR" not in os.environ, reason="needs the game")
def test_the_real_one(tmp_path, qapp):
    exe = Path(os.environ["CDSE_GAME_DIR"]) / "bin64" / "CrimsonDesert.exe"
    if not exe.is_file():
        pytest.skip("not the Windows version")
    (tmp_path / "a.ico").write_bytes(exe_icon.read(exe))
    sizes = {s.width() for s in QIcon(str(tmp_path / "a.ico")).availableSizes()}
    assert {16, 32, 256} <= sizes
