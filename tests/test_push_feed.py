"""scripts/push_feed.sh against a local mock endpoint, with a throwaway token in a temp dir."""

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from bk_lab.config import ROOT

SCRIPT = ROOT / "scripts" / "push_feed.sh"
TOKEN = "f" * 64  # fake, test-only


class _Handler(BaseHTTPRequestHandler):
    reply = (200, b"{}")
    seen: ClassVar[list] = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        _Handler.seen.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body,
                              "ctype": self.headers.get("Content-Type")})
        self.send_response(self.reply[0])
        self.end_headers()
        self.wfile.write(self.reply[1])

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _Handler.seen = []
    yield srv
    srv.shutdown()


def _run(tmp_path, server, token_mode=0o600, token=True, dry=True, token_file=None):
    feed = tmp_path / "lab.json"
    feed.write_text(json.dumps({"schemaVersion": 1, "generatedAt": "2026-12-02T20:00:00Z"}))
    tok = tmp_path / "lab-token.txt"
    if token:
        tok.write_text(TOKEN + "\n")
        tok.chmod(token_mode)
    cfg = tmp_path / "lab.toml"
    tf = str(tok) if token_file is None else token_file
    cfg.write_text(f'[feed]\nendpoint = "http://127.0.0.1:{server.server_port}/api/lab"\n'
                   f'token_file = "{tf}"\ndry_run = {"true" if dry else "false"}\n')
    env = os.environ | {"BK_CONFIG": str(cfg), "BK_FEED": str(feed), "BK_PUSH_STATUS": str(tmp_path / "status.json")}
    return subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=env, check=False)


def test_dry_run_ok(tmp_path, server):
    _Handler.reply = (200, b"{}")
    r = _run(tmp_path, server)
    assert r.returncode == 0 and "dry run" in r.stdout
    req = _Handler.seen[0]
    assert req["path"] == "/api/lab?dry=1" and req["auth"] == f"Bearer {TOKEN}"
    assert req["ctype"] == "application/json" and json.loads(req["body"])["schemaVersion"] == 1
    assert TOKEN not in r.stdout + r.stderr


def test_live_mode_has_no_dry_param(tmp_path, server):
    _Handler.reply = (200, b"{}")
    assert _run(tmp_path, server, dry=False).returncode == 0
    assert _Handler.seen[0]["path"] == "/api/lab"
    st = json.loads((tmp_path / "status.json").read_text())
    assert st["ok"] is True and st["code"] == "200"


def test_any_non_200_is_a_loud_failure(tmp_path, server):
    _Handler.reply = (204, b"")
    r = _run(tmp_path, server, dry=False)
    assert r.returncode == 6 and "!!! LAB FEED PUSH FAILED (204)" in r.stdout
    st = json.loads((tmp_path / "status.json").read_text())
    assert st["ok"] is False and st["code"] == "204"


def test_off_schema_feed_is_never_sent(tmp_path, server):
    _Handler.reply = (200, b"{}")
    feed = tmp_path / "lab.json"
    r = _run(tmp_path, server, dry=False)  # writes a valid feed first
    assert r.returncode == 0
    feed.write_text(json.dumps({"schemaVersion": 1, "generatedAt": "2026-12-02T20:00:00Z", "unknownField": 1}))
    env = os.environ | {"BK_CONFIG": str(tmp_path / "lab.toml"), "BK_FEED": str(feed),
                        "BK_PUSH_STATUS": str(tmp_path / "status.json")}
    r2 = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, env=env, check=False)
    assert r2.returncode == 2 and "!!! LAB FEED PUSH FAILED (schema)" in r2.stdout
    assert len(_Handler.seen) == 1  # only the first (valid) push reached the server


def test_401_and_422(tmp_path, server):
    _Handler.reply = (401, b"")
    r = _run(tmp_path, server)
    assert r.returncode == 4 and "!!! LAB FEED PUSH FAILED (401)" in r.stdout
    _Handler.reply = (422, b'{"errors":["suggestions/0/bookPrice: bad"]}')
    r = _run(tmp_path, server)
    assert r.returncode == 5 and "bookPrice" in r.stdout


def test_missing_or_unsafe_token_never_created(tmp_path, server):
    r = _run(tmp_path, server, token=False)
    assert r.returncode == 3 and "missing" in r.stdout and not (tmp_path / "lab-token.txt").exists()
    r = _run(tmp_path, server, token_mode=0o644)
    assert r.returncode == 3 and "600" in r.stdout
    assert _run(tmp_path, server, token_file="").returncode == 3
    assert _Handler.seen == []
