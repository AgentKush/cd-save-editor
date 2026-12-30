"""Tries a built app that is made for Nexus Mods: it asks for the newest version,
gets no file even though a newer one is there, and stays as it is.

    python scripts/try-nexus.py <the program>
"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
from pathlib import Path


def main(program: Path) -> None:
    asked = []

    class Server(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({
                "tag_name": "v9.9.9", "assets": [{
                    "name": f"x-9.9.9{end}", "size": 5,
                    "digest": "sha256:" + hashlib.sha256(b"hello").hexdigest(),
                    "browser_download_url": url + "file"}
                    for end in ("-Windows.exe", "-Mac.dmg",
                                "-Linux-SteamOS.tar.gz")]}).encode())

        def log_message(self, *_a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    url = f"http://127.0.0.1:{server.server_port}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    files = sorted(p.name for p in program.parent.iterdir())
    was = hashlib.sha256(program.read_bytes()).hexdigest()
    done = subprocess.run([program.resolve(), "--check"], check=False, timeout=240,
                          env={**os.environ, "CDSE_UPDATE_URL": url})
    server.shutdown()
    assert done.returncode == 0, f"it ended with {done.returncode}"
    assert asked == ["/"], f"it asked for {asked}"
    assert hashlib.sha256(program.read_bytes()).hexdigest() == was
    assert sorted(p.name for p in program.parent.iterdir()) == files
    print("It asked once, got nothing, and is as it was.")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
