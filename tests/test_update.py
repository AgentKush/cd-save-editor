"""A newer version: finding it, getting it and putting it in place, with a
server on this computer in place of GitHub's."""
from __future__ import annotations

import hashlib
import http.server
import io
import json
import os
import subprocess
import sys
import tarfile
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget

from cdse import i18n, settings, update
from cdse.gui import updates as U

NEW = b"MZ the new program" * 5000
FILE = update._ENDS


def packed(data: bytes) -> bytes:
    """What a release has for this system."""
    if not FILE.endswith(".tar.gz"):
        return data
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, body in (("./README.md", b"hello"),
                           ("./crimson-desert-save-editor", data)):
            member = tarfile.TarInfo(name)
            member.size = len(body)
            tar.addfile(member, io.BytesIO(body))
    return out.getvalue()


@pytest.fixture
def github(monkeypatch):
    """What the server says: the release, and the bytes of its file."""
    body = packed(NEW)
    says = {"file": body, "release": {}}

    class Server(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/away":
                self.send_response(302)
                self.send_header("Location", "http://example.com/x")
                self.end_headers()
                return
            data = says["file"] if self.path == "/file" else \
                json.dumps(says["release"]).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    url = f"http://127.0.0.1:{server.server_port}/"
    says["release"] = {"tag_name": "v9.1.10", "assets": [
        {"name": "picture.png"}, {
            "name": "Crimson-Desert-Save-Editor-9.1.10" + FILE,
            "size": len(body), "browser_download_url": url + "file",
            "digest": "sha256:" + hashlib.sha256(body).hexdigest()}]}
    monkeypatch.setenv("CDSE_UPDATE_URL", url)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield says
    server.shutdown()
    server.server_close()


@pytest.fixture
def built(tmp_path, monkeypatch):
    """The program that runs, under a name the player gave it."""
    at = tmp_path / "my editor.exe"
    at.write_bytes(b"MZ the old one")
    monkeypatch.setattr(update, "program", lambda: at)
    monkeypatch.setattr(update, "_begun", threading.Event())
    return at


@pytest.fixture
def started(monkeypatch):
    """Stands in for the new program, and says that it is there."""
    done = []

    def start(*words):
        done.append(words)
        update.app_data_dir().mkdir(parents=True, exist_ok=True)
        update.say_up()
    monkeypatch.setattr(update, "start", start)
    return done


def fetch(got, stop=lambda: False):
    seen = []
    update.get(got, seen.append, stop)
    return seen


# ── finding it ─────────────────────────────────────────────────────────


def test_only_a_newer_one_is_told_of(github):
    got = update.look("9.1.9")               # 10 is more than 9
    assert got.version == "9.1.10" and got.page.endswith("/tag/v9.1.10")
    assert update.look("9.1.10") is None and update.look("10.0.0") is None


@pytest.mark.parametrize("change", [
    {"tag_name": "newest"}, {"assets": []}, {"assets": None}, {}])
def test_a_release_that_cant_be_used(github, change):
    if change:
        github["release"].update(change)
    else:
        github["release"]["assets"][1]["digest"] = None
    if change == {"tag_name": "newest"}:     # not a version
        assert update.look("0.1.0") is None
        return
    with pytest.raises(update.UpdateError) as e:
        update.look("0.1.0")
    assert e.value.key == ("update.none_here" if change == {"assets": []}
                           else "update.not_told")


def test_only_github_is_asked(github, monkeypatch):
    here = os.environ["CDSE_UPDATE_URL"]
    with pytest.raises(OSError):             # sent on to somewhere else
        update._open(here + "away")
    github["release"]["assets"][1]["browser_download_url"] = \
        "https://example.com/a.exe"
    with pytest.raises(update.UpdateError):
        update.look("0.1.0")
    monkeypatch.setenv("CDSE_UPDATE_URL", "http://example.com/")
    assert not update.trial()
    for bad in ("http://github.com/x", "https://github.com.evil.com/x",
                "https://evilgithubusercontent.com/x", here):
        assert not update._allowed(bad)
    assert update._allowed("https://release-assets.githubusercontent.com/x")


def test_a_connection_that_breaks_off(github, built, monkeypatch):
    got = update.look("0.1.0")

    def cut(_url):
        raise update.http.client.IncompleteRead(b"")
    monkeypatch.setattr(update, "_open", cut)
    with pytest.raises(update.UpdateError):
        update.look("0.1.0")
    with pytest.raises(update.UpdateError):
        fetch(got)


def test_no_connection(monkeypatch):
    monkeypatch.setenv("CDSE_UPDATE_URL", "http://127.0.0.1:9/")
    with pytest.raises(update.UpdateError) as e:
        update.look()
    assert e.value.key == "update.not_told"


# ── getting it ─────────────────────────────────────────────────────────

here = pytest.mark.skipif(update.IS_MACOS, reason="a Mac has a disk image")


@here
def test_it_is_got_and_put_in_place(github, built, started):
    seen = fetch(update.look("0.1.0"))
    assert seen[-1] == 100 and seen == sorted(seen)
    assert built.read_bytes() == b"MZ the old one"   # not touched yet
    update.put_in_place()
    assert built.read_bytes() == NEW and started == [("--again", "--updated")]
    if os.name != "nt":
        assert os.access(built, os.X_OK)
    built.with_name(built.name + update._GETS).touch()
    update.tidy(0)                           # not what is being got now
    assert len(list(built.parent.iterdir())) == 2
    update._begun.clear()
    update.tidy(0)
    assert [p.name for p in built.parent.iterdir()] == [built.name]


@here
@pytest.mark.parametrize("what", ["other", "short", "long"])
def test_a_damaged_file_is_never_used(github, built, what):
    got, file = update.look("0.1.0"), github["file"]
    github["file"] = {"other": file[:-1] + b"?", "short": file[:-1],
                      "long": file + b"?"}[what]
    with pytest.raises(update.UpdateError) as e:
        fetch(got)
    assert e.value.key == "update.why_download"
    assert [p.name for p in built.parent.iterdir()] == [built.name]


@here
def test_it_can_be_stopped(github, built):
    with pytest.raises(update.Cancelled):
        fetch(update.look("0.1.0"), lambda: True)
    assert [p.name for p in built.parent.iterdir()] == [built.name]
    seen = []                                # also once all of it is here
    with pytest.raises(update.Cancelled):
        update.get(update.look("0.1.0"), seen.append,
                   lambda: seen[-1:] == [100])
    assert [p.name for p in built.parent.iterdir()] == [built.name]


def test_why_it_cant_be_got(github, built, monkeypatch):
    got = update.look("0.1.0")
    monkeypatch.setattr(update.shutil, "disk_usage",
                        lambda _p: type("U", (), {"free": 1000}))
    with pytest.raises(update.UpdateError) as e:
        fetch(got)
    assert e.value.key == "update.why_space"
    assert [p.name for p in built.parent.iterdir()] == [built.name]
    monkeypatch.setattr(update, "program",
                        lambda: built.parent / "gone" / "a.exe")
    with pytest.raises(update.UpdateError) as e:
        fetch(got)
    assert e.value.key == "update.why_access"
    monkeypatch.setattr(update, "program", lambda: None)
    with pytest.raises(update.UpdateError) as e:
        fetch(got)
    assert e.value.key == "update.why_source"


@pytest.mark.parametrize("how", ["start", "rename"])
def test_the_old_one_comes_back(built, monkeypatch, how):
    new = built.with_name(built.name + update._NEW)
    new.write_bytes(NEW)
    if how == "start":
        def start(*_a):
            raise OSError("blocked")
        monkeypatch.setattr(update, "start", start)
    else:
        real = update._rename

        def rename(a, b):
            if b == built and a.name.endswith(update._NEXT):
                raise PermissionError
            real(a, b)
        monkeypatch.setattr(update, "_rename", rename)
    with pytest.raises(update.UpdateError) as e:
        update.put_in_place()
    assert e.value.key == "update.why_place"
    assert built.read_bytes() == b"MZ the old one"
    assert not list(built.parent.glob("*.cdse-old"))


@pytest.mark.parametrize("code", ["raise SystemExit(0)",
                                  "import time; time.sleep(60)"])
def test_one_that_never_shows_its_window(built, monkeypatch, code):
    """It ends, or hangs behind a message of its own."""
    built.with_name(built.name + update._NEW).write_bytes(NEW)
    monkeypatch.setattr(update, "_PATIENCE", 1.5)
    going = []

    def start(*_a):
        going.append(subprocess.Popen([sys.executable, "-c", code]))
        return going[0]
    monkeypatch.setattr(update, "start", start)
    with pytest.raises(update.UpdateError):
        update.put_in_place()
    going[0].wait(10)
    assert built.read_bytes() == b"MZ the old one"


def test_where_the_old_one_is_when_it_cant_come_back(built, monkeypatch):
    built.with_name(built.name + update._NEW).write_bytes(NEW)
    real = update._rename

    def rename(a, b):
        if b == built or b.name.endswith(update._BAD):
            raise PermissionError
        real(a, b)
    monkeypatch.setattr(update, "_rename", rename)
    with pytest.raises(update.UpdateError) as e:
        update.put_in_place()
    assert e.value.key == "update.lost"
    old = update.Path(e.value.fields["file"])
    assert old.read_bytes() == b"MZ the old one"
    text = U.Updates._why(e.value)
    assert built.name in text and "as it was" not in text


def test_the_new_one_stays_when_the_old_one_is_gone(built):
    assert update._back(built, built.with_name("gone"))
    assert built.exists()


def test_a_folder_that_cant_be_written_to_stops_it_early(built, started,
                                                         monkeypatch):
    """The new one couldn't say that it runs, and would be ended."""
    built.with_name(built.name + update._NEW).write_bytes(NEW)
    monkeypatch.setattr(update, "_up", lambda: built / "no folder")
    with pytest.raises(update.UpdateError):
        update.put_in_place()
    assert not started and built.read_bytes() == b"MZ the old one"


def test_without_a_new_one_nothing_is_touched(built):
    with pytest.raises(update.UpdateError):
        update.put_in_place()
    assert built.read_bytes() == b"MZ the old one"


@pytest.mark.skipif(update.IS_MACOS, reason="a Mac has an app folder")
def test_it_starts_what_is_there(monkeypatch):
    python = update.Path(sys.executable)
    monkeypatch.setattr(update, "program", lambda: python)
    assert update.start("-c", "raise SystemExit(3)").wait(20) == 3


def test_from_its_source_there_is_nothing_to_replace():
    assert update.program() is None
    update.tidy()


@pytest.mark.skipif(sys.platform != "win32" or "CDSE_GAME_DIR" not in
                    os.environ, reason="needs the game, on Windows")
def test_the_games_icon_is_kept(tmp_path):
    import shutil

    from cdse.archive import exe_icon
    game = update.Path(os.environ["CDSE_GAME_DIR"])
    icon = exe_icon.read(game / "bin64" / "CrimsonDesert.exe")
    old, new = tmp_path / "old.exe", tmp_path / "new.exe"
    for exe in (old, new):
        shutil.copy(sys.executable, exe)
    was = new.read_bytes()
    update._keep_icon(old, new, game)        # it doesn't have the game's
    assert new.read_bytes() == was
    exe_icon.write(old, icon)
    new.write_bytes(was + b"what comes after")
    update._keep_icon(old, new, game)
    assert exe_icon.read(new) == icon
    assert new.read_bytes().endswith(b"what comes after")


# ── the window ─────────────────────────────────────────────────────────


@pytest.fixture
def ui(qapp, github, built, started, monkeypatch):
    monkeypatch.setattr(U.QMessageBox, "warning",
                        lambda *a: started.append(a))
    i18n.load("en")
    window = QWidget()
    window.resize(1200, 800)
    window.show()
    of = U.Updates(window, lambda: None)
    yield of, window, started
    of.cancel()
    window.close()
    window.deleteLater()


def until(what) -> None:
    end = time.monotonic() + 10
    while not what():
        QApplication.processEvents()
        time.sleep(.01)
        assert time.monotonic() < end


def buttons(of) -> dict:
    return {b.text(): b for b in of._bar.findChildren(U.PushButton)}


@here
def test_from_the_bar_to_the_new_one(ui, built):
    of, window, done = ui
    of.look(asked=False)
    until(lambda: of.state == U.OUT)
    assert of.text() == "Version 9.1.10 is out."
    assert set(buttons(of)) == {"Update now", "What's new"}
    buttons(of)["Update now"].click()
    until(lambda: of.state == U.READY)
    assert not window.isVisible() and not done
    of.finish()
    assert done and built.read_bytes() == NEW


@here
def test_cancel_is_at_once_and_for_good(ui, built, monkeypatch):
    of, window, _done = ui
    of.look()
    until(lambda: of.state == U.OUT)
    go_on = threading.Event()
    real = update.get
    monkeypatch.setattr(update, "get", lambda *a: go_on.wait(10))
    of.get()
    buttons(of)["Cancel"].click()
    assert of.state == U.OUT and "Update now" in buttons(of)
    monkeypatch.setattr(update, "get", real)
    of.get()                                 # waits for the first one's end
    go_on.set()
    until(lambda: of.state == U.READY)
    assert not window.isVisible()


@here
def test_an_answer_of_go_back_is_kept(ui):
    """The download ends while closing asks about unsaved changes."""
    of, window, done = ui
    of.look()
    until(lambda: of.state == U.OUT)

    class Asks(U.QObject):
        def eventFilter(self, _o, e):
            if e.type() != e.Type.Close or not window.isVisible():
                return False
            until(lambda: of.state == U.READY)
            e.ignore()
            return True
    asks = Asks()
    window.installEventFilter(asks)
    of.get()
    assert not window.close()
    window.removeEventFilter(asks)
    window.close()
    of.finish()
    assert not done


def test_anything_unforeseen_ends_too(ui, monkeypatch):
    of, _window, _done = ui

    def bad(*_a):
        raise ZeroDivisionError
    monkeypatch.setattr(update, "look", bad)
    of.look()
    until(lambda: of.state == U.FAILED)
    of._update = update.Update("9.9.9", "", 1, "")
    monkeypatch.setattr(update, "get", bad)
    of.get()
    until(lambda: of.state == U.FAILED)


def test_the_bar_fits_and_keeps_its_number(ui):
    of, window, _done = ui
    of._update = update.Update("9.9.9", "", 1, "")
    of._set(U.GETS)
    of._on_part(of._stop, 100)
    window.resize(1000, 700)
    QApplication.processEvents()
    assert "100%" in of._bar.contentLabel.text()
    for code in ("ru", "uk", "fr"):
        i18n.load(code)
        for key in ("why_move", "why_access", "why_source"):
            of._error = update.UpdateError(
                f"update.{key}", folder="C:/Program Files/The Save Editor")
            of._set(U.FAILED)
            QApplication.processEvents()
            assert of._bar.width() <= 1000 and window.rect().contains(
                of._bar.geometry())
    i18n.load("en")


@here
def test_unsaved_changes_hold_it(ui, built, monkeypatch):
    of, window, done = ui
    of.look()
    until(lambda: of.state == U.OUT)
    monkeypatch.setattr(window, "close", lambda: False)
    of.get()
    until(lambda: of.state == U.READY)
    assert list(buttons(of)) == ["Install and restart"]
    of.finish()                              # closed later without it
    assert not done and built.read_bytes() == b"MZ the old one"


def test_nothing_is_said_unasked_without_a_connection(ui, monkeypatch):
    of, _window, _done = ui
    monkeypatch.setenv("CDSE_UPDATE_URL", "http://127.0.0.1:9/")
    of.look(asked=False)
    until(lambda: not of.busy)
    assert of.state == U.IDLE and of._bar is None
    of.look()
    until(lambda: not of.busy)
    assert "GitHub didn't answer" in of.text()


@here
def test_what_went_wrong_is_said(ui, github, built):
    of, window, _done = ui
    of.look()
    until(lambda: of.state == U.OUT)
    github["file"] = b"something else"
    of.get()
    until(lambda: of.state == U.FAILED)
    assert "the app is as it was" in of.text() and window.isVisible()
    assert list(buttons(of)) == ["Open the download page"]
    assert built.read_bytes() == b"MZ the old one"


def test_it_can_be_turned_off():
    assert U.at_start()
    settings.put("updates", "off")
    assert not U.at_start()


# ── the one for Nexus Mods ─────────────────────────────────────────────

PAGE = "https://www.nexusmods.com/crimsondesert/mods/1"


@pytest.fixture
def for_nexus(monkeypatch, tmp_path):
    parts = tmp_path / "parts"
    parts.mkdir()
    monkeypatch.setattr(sys, "_MEIPASS", str(parts), raising=False)
    assert not update.nexus()                # the one from GitHub
    (parts / "nexus.txt").write_text(PAGE + "\n", encoding="utf-8")
    assert update.nexus() == PAGE


@here
def test_the_one_for_nexus_only_says_so(ui, for_nexus, built, monkeypatch):
    of, window, done = ui
    opened = []
    monkeypatch.setattr(U.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toString()))
    of.look(asked=False)
    until(lambda: of.state == U.OUT)
    assert of.text() == "Version 9.1.10 is out."
    assert list(buttons(of)) == ["Open the Nexus page"]
    buttons(of)["Open the Nexus page"].click()
    assert opened == [PAGE]
    of.get()                                 # whoever asks for it
    assert of.state == U.OUT and window.isVisible()
    of.finish()
    assert not done and built.read_bytes() == b"MZ the old one"


def test_the_one_for_nexus_gets_no_file(github, for_nexus, built, started):
    got = update.look()
    assert (got.version, got.page, got.url) == ("9.1.10", PAGE, "")
    assert update._allowed(update._API)
    url = github["release"]["assets"][1]["browser_download_url"]
    for there in (url, "https://github.com/a/b/releases/download/v1/x.exe"):
        with pytest.raises(update.urllib.error.URLError):
            update._open(there)
    with pytest.raises(RuntimeError):
        fetch(got)
    with pytest.raises(RuntimeError):
        update.put_in_place()
    assert not started and built.read_bytes() == b"MZ the old one"


@here
def test_the_settings_open_the_nexus_page_too(ui, for_nexus, monkeypatch):
    from cdse.gui.pages.settings_page import SettingsPage
    of, window, _done = ui
    opened = []
    monkeypatch.setattr(U.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toString()))
    page = SettingsPage(None, window, of)
    assert page.update_button.text() == "Check now"
    page.update_button.click()
    until(lambda: of.state == U.OUT)
    assert page.update_button.text() == "Open the Nexus page"
    page.update_button.click()
    assert opened == [PAGE]
