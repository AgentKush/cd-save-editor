"""A newer version of the app: whether there is one, getting it, and putting
it where the app is.

It comes from the releases on GitHub. GitHub gives the SHA-256 of every file,
and a file that doesn't have it is never used. The new program is written next
to the one that runs, so a folder that can't be written to is noticed before
anything is changed. The old one is only renamed, and waits until the new one
says that its window is there. If it doesn't, the old one comes back. Later the
new one deletes it.

WHEN IT IS PUT IN PLACE: after the window is closed, as the last thing the app
does. A built program reads its own parts from its file whenever it needs one,
and from then on another file has that name. So everything that is needed for
it is loaded here at the top.

ON NEXUS MODS no program may update itself. The one made for it carries the
address of its page there, see ``save-editor.spec``. It asks GitHub for the
newest version too, but it only says so and opens that page: it can't get a
file, and never puts anything in place.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import certifi
import psutil

from cdse import __version__
from cdse.archive import exe_icon
from cdse.platform import IS_MACOS, IS_WINDOWS, app_data_dir, system_env

logger = logging.getLogger(__name__)

REPO = "AgentKush/cd-save-editor"
PAGE = f"https://github.com/{REPO}/releases/latest"
#: every version, with what each has changed
ALL = f"https://github.com/{REPO}/releases"
_API = f"https://api.github.com/repos/{REPO}/releases/latest"
#: how the file for each system ends, see the releases
_ENDS = "-Windows.exe" if IS_WINDOWS else "-Mac.dmg" if IS_MACOS \
    else "-Linux-SteamOS.tar.gz"
#: the program in the archive for Linux
_IN_ARCHIVE = "crimson-desert-save-editor"
#: next to the program, with its name before them
_NEW, _GETS, _OLD = ".cdse-new", ".cdse-part", ".cdse-old"
_NEXT, _BAD = ".cdse-next", ".cdse-bad"
_ALL = (_NEW, _GETS, _GETS + exe_icon.PART, _NEXT, _BAD, _OLD)
#: how long the new program has for its window: it unpacks itself first, and a
#: virus scanner looks at all of it
_PATIENCE = 120
_MOST = 1 << 30
#: what may go wrong with a connection
_NET = (OSError, http.client.HTTPException)
#: where Linux and macOS keep whom they trust: the Python inside the built app
#: only knows the place of the computer it was built on
_TRUSTED = ("/etc/ssl/certs/ca-certificates.crt",
            "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem",
            "/etc/ssl/cert.pem")


class UpdateError(Exception):
    """Why it didn't work, as the key of a text and what goes in it."""

    def __init__(self, key: str, **fields: str) -> None:
        super().__init__(key)
        self.key, self.fields = key, fields


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Update:
    version: str
    url: str
    size: int
    sha256: str

    @property
    def page(self) -> str:
        return nexus() or f"https://github.com/{REPO}/releases/tag/v{self.version}"


# ── what there is ──────────────────────────────────────────────────────


def trial() -> str:
    """The address a test of the built app uses in place of GitHub's, or "".
    It can only be on this computer."""
    at = os.environ.get("CDSE_UPDATE_URL", "")
    return at if re.match(r"http://127\.0\.0\.1:\d+/", at) else ""


def nexus() -> str:
    """The page on Nexus Mods this program was made for, or ""."""
    try:
        return (Path(getattr(sys, "_MEIPASS", "")) / "nexus.txt").read_text(
            encoding="utf-8").strip() if hasattr(sys, "_MEIPASS") else ""
    except FileNotFoundError:
        return ""


def _allowed(url: str) -> bool:
    if nexus() and url not in (_API, trial()):
        return False                         # it asks, and gets nothing
    if (at := trial()) and urlsplit(url)[:2] == urlsplit(at)[:2]:
        return True
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (
        host in ("github.com", "api.github.com")
        or host.endswith(".githubusercontent.com"))


class _OnlyThere(urllib.request.HTTPRedirectHandler):
    """GitHub sends on to where its files are, and to nowhere else."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed(newurl):
            raise urllib.error.URLError("sent elsewhere")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str):
    if not _allowed(url):
        raise urllib.error.URLError("not from GitHub")
    trust = ssl.create_default_context()
    # Windows only gets a certificate that it lacks for its own programs. And
    # those of some virus scanners aren't made by the letter.
    trust.load_verify_locations(certifi.where())
    trust.verify_flags &= ~ssl.VERIFY_X509_STRICT
    if not IS_WINDOWS:
        for file in _TRUSTED:
            if os.path.isfile(file):
                trust.load_verify_locations(file)
                break
    door = urllib.request.build_opener(
        _OnlyThere, urllib.request.HTTPSHandler(context=trust))
    return door.open(urllib.request.Request(url, headers={
        "User-Agent": "cd-save-editor",
        "Accept": "application/vnd.github+json" if url == _API else "*/*",
    }), timeout=20)


def _number(version: str) -> tuple[int, ...]:
    """What a version is compared by; none for one that isn't like 1.2.3."""
    return tuple(map(int, version.split("."))) \
        if re.fullmatch(r"\d{1,6}(\.\d{1,6}){1,3}", version) else ()


def look(now: str = __version__) -> Update | None:
    """The newest version when it is newer than ``now``. An
    :class:`UpdateError` when that can't be told."""
    try:
        with _open(trial() or _API) as f:
            got = json.loads(f.read(4 << 20))
        version = got["tag_name"].removeprefix("v")
        logger.info("update: the newest is %s", version)
        if _number(version) <= _number(now):
            return None
        if nexus():                          # which file there is, it says
            return Update(version, "", 0, "")
        file = next((a for a in got["assets"] if a["name"].endswith(_ENDS)),
                    None)
        if file is None:
            raise UpdateError("update.none_here", version=version)
        sha = file["digest"].removeprefix("sha256:")
        if not re.fullmatch("[0-9a-f]{64}", sha):
            raise ValueError("no checksum")
        if not 0 < file["size"] <= _MOST or not _allowed(
                file["browser_download_url"]):
            raise ValueError("not a file of a release")
        return Update(version, file["browser_download_url"], file["size"],
                      sha)
    except (*_NET, ValueError, KeyError, TypeError, AttributeError) as e:
        logger.info("update: not told: %s: %s", type(e).__name__, e)
        raise UpdateError("update.not_told") from e


# ── the program that runs ──────────────────────────────────────────────


def program() -> Path | None:
    """What a new version takes the place of: the program's file, or on a Mac
    the app. None when it runs from its source."""
    if not getattr(sys, "frozen", False):
        return None
    file = Path(sys.executable).resolve()
    if not IS_MACOS:
        return file
    return next((p for p in file.parents if p.suffix == ".app"), None)


def _beside(end: str) -> Path:
    at = program()
    return at.with_name(at.name + end)


def _away(path: Path) -> None:
    """Delete one of the files next to the program, if it is there."""
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


#: once an update is being got, its files are no leftovers
_begun = threading.Event()
_tidies = threading.Lock()


def tidy(most: float = 60) -> None:
    """Delete what an update left behind. The old program may still be ending,
    so it is tried for ``most`` seconds."""
    if program() is None:
        return
    with _tidies:
        if IS_MACOS and not _begun.is_set():
            _close_image()
    end = time.monotonic() + most
    for name in _ALL:
        while True:
            try:
                with _tidies:
                    if name == _OLD or not _begun.is_set():
                        _away(_beside(name))
                break
            except OSError as e:
                if time.monotonic() > end:
                    logger.info("update: %s stays: %s", name,
                                type(e).__name__)
                    break
            time.sleep(1)


# ── getting it ─────────────────────────────────────────────────────────


def get(update: Update, told: Callable[[int], None],
        stop: Callable[[], bool], game: Path | None = None) -> None:
    """Have the new program next to the one that runs, ready to take its
    place. ``told`` gets the percentage, and ``stop`` says whether to end."""
    if nexus():
        raise RuntimeError("the one for Nexus Mods gets no updates")
    at = program()
    if at is None:
        raise UpdateError("update.why_source")
    if "/AppTranslocation/" in str(at) or str(at).startswith("/Volumes/"):
        raise UpdateError("update.why_move")    # macOS runs a copy of it
    with _tidies:
        _begun.set()
    part, new = _beside(_GETS), _beside(_NEW)
    try:
        try:
            _away(part)
            _away(new)
            part.touch()
            room = shutil.disk_usage(at.parent).free
        except OSError as e:
            logger.info("update: no access: %s", type(e).__name__)
            raise UpdateError("update.why_access",
                              folder=str(at.parent)) from e
        # the file, what comes out of it, and some room for the player
        if room < 5 * update.size:
            raise UpdateError("update.why_space")
        _load(update, part, told, stop)
        if stop():
            raise Cancelled
        if IS_WINDOWS:
            _keep_icon(at, part, game)
            os.replace(part, new)
        elif IS_MACOS:
            _from_image(part, new, stop)
        else:
            _from_archive(part, new)
        if stop():
            raise Cancelled
        logger.info("update: %s is here", update.version)
    except (*_NET, ValueError, KeyError, StopIteration, EOFError, zlib.error,
            tarfile.TarError, subprocess.SubprocessError) as e:
        if stop():
            _drop(new)
            raise Cancelled from e
        logger.warning("update: not here: %s: %s", type(e).__name__, e)
        _drop(new)
        raise UpdateError("update.why_download") from e
    except BaseException:
        _drop(new)
        raise
    finally:
        _drop(part)


def _drop(path: Path) -> None:
    try:
        _away(path)
    except OSError as e:
        logger.info("update: %s stays: %s", path.suffix, type(e).__name__)


def _load(update: Update, to: Path, told, stop) -> None:
    seen, sha, last = 0, hashlib.sha256(), -1
    with _open(update.url) as f, open(to, "wb") as out:
        while data := f.read1(1 << 18):
            if stop():
                raise Cancelled
            seen += len(data)
            if seen > update.size:
                raise ValueError("too long")
            sha.update(data)
            out.write(data)
            if (now := 100 * seen // update.size) != last:
                told(last := now)
    if seen != update.size or sha.hexdigest() != update.sha256:
        raise ValueError("not the file that GitHub lists")


def _from_archive(archive: Path, new: Path) -> None:
    with tarfile.open(archive, "r:gz") as tar:
        inside = next(m for m in tar if m.isfile() and
                      m.name.removeprefix("./") == _IN_ARCHIVE)
        with tar.extractfile(inside) as f, open(new, "wb") as out:
            shutil.copyfileobj(f, out, 1 << 20)
    new.chmod(0o755)


def _image_at() -> Path:
    return app_data_dir() / "update"


def _close_image() -> None:
    """Also one that is still open because the app was ended meanwhile."""
    at = _image_at()
    if at.is_mount():
        subprocess.run(["/usr/bin/hdiutil", "detach", "-force", str(at)],
                       capture_output=True, timeout=60, check=False)


def _from_image(image: Path, new: Path, stop: Callable[[], bool]) -> None:
    """Copy the app out of the disk image, which macOS opens for it."""
    def run(*words: str) -> None:
        if stop():
            raise Cancelled
        subprocess.run(words, check=True, capture_output=True, timeout=300)
    seen = _image_at()
    seen.mkdir(parents=True, exist_ok=True)
    _close_image()
    run("/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen",
        "-mountpoint", str(seen), str(image))
    try:
        app = next(iter(seen.glob("*.app")), None)
        if app is None:
            raise ValueError("no app in the image")
        run("/usr/bin/ditto", str(app), str(new))
    finally:
        _close_image()
    run("/usr/bin/codesign", "--verify", "--deep", str(new))


def _keep_icon(now: Path, new: Path, game: Path | None) -> None:
    """A program that was built with the game's icon keeps it: the ones on
    GitHub have the app's own drawing, as nothing of the game is in them."""
    try:
        if game is None:
            return
        icon = exe_icon.read(game / "bin64" / "CrimsonDesert.exe")
        if exe_icon.read(now) == icon:
            exe_icon.write(new, icon)
    except (OSError, ValueError) as e:
        logger.info("update: another icon: %s: %s", type(e).__name__, e)


# ── putting it in place ────────────────────────────────────────────────


def _rename(a: Path, b: Path) -> None:
    """A virus scanner may hold a new file for a moment."""
    for again in range(20):
        try:
            os.replace(a, b)
            return
        except PermissionError:
            if again == 19:
                raise
            time.sleep(.5)


def start(*words: str) -> subprocess.Popen:
    """Start the program that is there now, on its own."""
    at = program()
    env = system_env()
    env.pop("QT_SCALE_FACTOR", None)
    # what this one unpacked goes away with it
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    run = at / "Contents" / "MacOS" / at.stem if IS_MACOS else at
    if IS_MACOS and not run.exists():        # the player gave the app a name
        run = next(run.parent.iterdir())
    kw = {"creationflags": subprocess.DETACHED_PROCESS
          | subprocess.CREATE_NEW_PROCESS_GROUP} if IS_WINDOWS \
        else {"start_new_session": True}
    return subprocess.Popen(
        [str(run), *words], env=env, cwd=at.parent, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)


def _up() -> Path:
    return app_data_dir() / "new-one-runs"


def say_up() -> None:
    """The new program: its window is there."""
    try:
        _up().touch()
    except OSError as e:
        logger.warning("update: not said: %s", type(e).__name__)


def _runs(going: subprocess.Popen) -> None:
    """Wait until the new program says so. An OSError when it ended or never
    does; it is ended then."""
    end = time.monotonic() + _PATIENCE
    while not _up().exists():
        code = going.poll()
        if code is not None:
            raise OSError(f"it ended with {code}")
        if time.monotonic() > end:
            _end(going.pid)
            raise OSError("its window never came")
        time.sleep(.2)


def _end(pid: int) -> None:
    """A built program is two processes: one unpacks, the other is the app."""
    try:
        first = psutil.Process(pid)
        them = [*first.children(recursive=True), first]
        for p in them:
            p.kill()
        psutil.wait_procs(them, 10)
    except psutil.Error as e:
        logger.info("update: not ended: %s", type(e).__name__)


def put_in_place(*words: str) -> None:
    """Have the new program where the old one is, start it, and wait until it
    is there. After an :class:`UpdateError` the old one is in its place
    again, or the error says where it is."""
    if nexus():
        raise RuntimeError("the one for Nexus Mods gets no updates")
    at, new, old = program(), _beside(_NEW), _beside(_OLD)
    following, moved = _beside(_NEXT), False
    try:
        # it has to work later: the new one is ended if it can't say so
        _up().parent.mkdir(parents=True, exist_ok=True)
        _up().touch()
        _up().unlink()
        _away(old)
        _away(following)
        # whoever holds the new one lets go of it first, so that nearly no
        # time passes without a program of this name
        _rename(new, following)
        _rename(at, old)
        moved = True
        _rename(following, at)
        _runs(start("--again", "--updated", *words))
        logger.info("update: in place")
    except OSError as e:
        logger.warning("update: not in place: %s: %s", type(e).__name__, e)
        if moved and not _back(at, old):
            raise UpdateError("update.lost", file=str(old),
                              name=at.name) from e
        raise UpdateError("update.why_mac" if IS_MACOS and not moved and
                          isinstance(e, PermissionError)
                          else "update.why_place") from e


def _back(at: Path, old: Path) -> bool:
    """Put the old program in its place again. The other one is only moved
    aside, and nothing happens to it when the old one is gone."""
    bad = _beside(_BAD)
    try:
        if not old.exists():
            return at.exists()
        if at.exists():
            _drop(bad)
            _rename(at, bad)
        _rename(old, at)
    except OSError:
        logger.exception("update: the old one is in %s", old.name)
        return False
    _drop(bad)
    return True
