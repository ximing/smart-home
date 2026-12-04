"""The skill script must reject a base URL before it sends the token."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from harness import SCRIPT, SERVICE_TOKEN, run_script

DISALLOWED = [
    "http://127.0.0.1:8301",
    "http://127.0.0.1:8300/health",
    "http://127.0.0.1:8300/",
    "http://127.0.0.1:08300",
    "http://localhost:8300",
    "http://0.0.0.0:8300",
    "http://127.0.0.2:8300",
    "http://[::1]:8300",
    "http://192.168.1.10:8300",
    "http://10.1.2.3:8300",
    "HTTP://127.0.0.1:8300",
    "http://user@127.0.0.1:8300",
    "http://127.0.0.1:8300?token=1",
]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _count(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length:
            self.rfile.read(length)
        self.server.requests.append(  # type: ignore[attr-defined]
            {
                "method": self.command,
                "path": self.path,
                "authorization": self.headers.get("Authorization"),
            }
        )
        body = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        self._count()

    def do_PUT(self) -> None:  # noqa: N802
        self._count()

    def do_POST(self) -> None:  # noqa: N802
        self._count()

    def log_message(self, fmt: str, *args) -> None:
        return


@pytest.fixture
def counting_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.requests = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def _assert_rejected(result, token: str) -> None:
    assert result.returncode in {1, 2}
    assert result.connects.strip() == ""
    blob = result.stdout + result.stderr
    assert token not in blob
    assert token[:8] not in blob


def test_script_does_not_import_miot():
    assert SCRIPT.is_file()
    text = SCRIPT.read_text(encoding="utf-8")
    assert "import miot" not in text
    assert "from miot" not in text


def test_unset_base_url_sends_nothing(tmp_path):
    result = run_script(
        tmp_path,
        ["status"],
        base_url=None,
        token=SERVICE_TOKEN,
        block_connect=True,
    )
    _assert_rejected(result, SERVICE_TOKEN)


def test_empty_base_url_sends_nothing(tmp_path):
    result = run_script(
        tmp_path,
        ["status"],
        base_url="",
        token=SERVICE_TOKEN,
        block_connect=True,
    )
    _assert_rejected(result, SERVICE_TOKEN)


@pytest.mark.parametrize("base_url", DISALLOWED)
@pytest.mark.parametrize("command", [["status"], ["devices"]])
def test_disallowed_base_url_sends_nothing(tmp_path, base_url, command):
    result = run_script(
        tmp_path,
        command,
        base_url=base_url,
        token=SERVICE_TOKEN,
        block_connect=True,
    )
    _assert_rejected(result, SERVICE_TOKEN)


def test_ephemeral_http_origin_is_not_contacted(tmp_path, counting_server):
    port = counting_server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    result = run_script(
        tmp_path,
        ["devices"],
        base_url=base_url,
        token=SERVICE_TOKEN,
        block_connect=False,
    )
    _assert_rejected(result, SERVICE_TOKEN)
    assert counting_server.requests == []


def test_missing_token_does_not_call_exact_local_url(tmp_path):
    result = run_script(
        tmp_path,
        ["status"],
        base_url="http://127.0.0.1:8300",
        token=None,
        block_connect=True,
    )
    assert result.returncode in {1, 2}
    assert result.connects.strip() == ""


def test_exact_local_url_is_allowed_to_attempt(tmp_path):
    result = run_script(
        tmp_path,
        ["status"],
        base_url="http://127.0.0.1:8300",
        token=SERVICE_TOKEN,
        block_connect=True,
    )
    assert result.connects.strip() != ""
    blob = result.stdout + result.stderr
    assert SERVICE_TOKEN not in blob
    assert SERVICE_TOKEN[:8] not in blob
    assert result.returncode != 0


def test_https_base_url_is_allowed_to_attempt(tmp_path):
    result = run_script(
        tmp_path,
        ["status"],
        base_url="https://127.0.0.1:9/api",
        token=SERVICE_TOKEN,
        block_connect=True,
    )
    assert result.connects.strip() != ""
    blob = result.stdout + result.stderr
    assert SERVICE_TOKEN not in blob
    assert SERVICE_TOKEN[:8] not in blob
    assert result.returncode != 0
