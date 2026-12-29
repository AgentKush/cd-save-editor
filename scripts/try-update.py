"""Tries whether a built program updates itself:
  python scripts/try-update.py <the program, or the Mac app> <the file of a release>
It works on a copy in a folder of its own, asks a server on this computer in
place of GitHub's, and has settings of its own. The program must have been put
where the old one was, have been started from there, and have tidied up. Then it gets
one that can't start, and the old one must be back."""
import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

ENDS = {"win32": "-Windows.exe", "darwin": "-Mac.dmg"}.get(
    sys.platform, "-Linux-SteamOS.tar.gz")


def broken() -> bytes:
    """A release whose program can't start."""
    if ENDS.endswith(".exe"):
        return b"MZ" + bytes(5000)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        member = tarfile.TarInfo("./crimson-desert-save-editor")
        member.size = 5000
        tar.addfile(member, io.BytesIO(bytes(5000)))
    return out.getvalue()


def main(program: Path, data: bytes, works: bool) -> int:
    room = Path(tempfile.mkdtemp(prefix="try update ")).resolve()
    here = room / ("My editor" + program.suffix)
    copy = shutil.copytree if program.is_dir() else shutil.copy2
    copy(program, here, **({"symlinks": True} if program.is_dir() else {}))

    class Server(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            body = data if self.path == "/file" else json.dumps({
                "tag_name": "v99.0.0", "assets": [{
                    "name": "App-99.0.0" + ENDS, "size": len(data),
                    "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                    "browser_download_url": url + "file"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a) -> None:
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    url = f"http://127.0.0.1:{server.server_port}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()

    home = room / "home"
    home.mkdir()
    env = {**os.environ, "CDSE_UPDATE_URL": url, **dict.fromkeys(
        ("LOCALAPPDATA", "XDG_DATA_HOME", "HOME"), str(home))}
    run = here if here.is_file() else next((here / "Contents/MacOS").iterdir())
    was = here.stat().st_ino
    first = subprocess.run([str(run), "--check"], env=env, timeout=180,
                           check=False).returncode

    def log() -> str:
        return "".join(p.read_text("utf-8") for p in home.rglob("log.txt"))
    left, end = ["?"], time.monotonic() + 60
    while time.monotonic() < end:
        left = [p.name for p in room.iterdir() if ".cdse-" in p.name]
        if not works or not left and log().count("Editor 0.") >= 2 \
                and "update: ended" in log():
            break
        time.sleep(1)
    text = log()
    print(text)
    good = {
        "the first one ended well": first == 0,
        "it was put in place": "update: in place" in text,
        "another file is there": here.stat().st_ino != was,
        "the new one started and ended well": "update: ended well" in text,
        "nothing is left over": not left}
    if not works:
        good = {
            "the first one ended well": first == 0,
            "it was tried": "update: not in place" in text,
            "the old one is back": here.stat().st_ino == was,
            "nothing is left over": not left}
    for what, so in good.items():
        print("ok  " if so else "NOT ", what)
    server.shutdown()
    shutil.rmtree(room, ignore_errors=True)
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    app = Path(sys.argv[1]).resolve()
    bad = main(app, Path(sys.argv[2]).read_bytes(), True)
    if sys.platform != "darwin":             # it would take an image of a disk
        bad += main(app, broken(), False)
    sys.exit(bad)
