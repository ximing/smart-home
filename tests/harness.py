"""Fixtures for loopback HTTP tests and serve/script subprocesses.

The cloud client is a fake. SDK parameter classes are stubbed so a request
never imports miloco or opens a socket to the network.
"""

from __future__ import annotations

import builtins
import json
import logging
import os
import socket
import subprocess
import sys
import traceback
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SCRIPT = ROOT / "skills" / "mijia" / "scripts" / "mijia.py"
BINDHOOK = Path(__file__).resolve().parent / "support" / "bindhook"

HOME_ID = "home-1001"
EXPIRES_OK = 4_102_444_800
EXPIRES_STALE = 1

SERVICE_TOKEN = "S9v6Gn1B-service-token"
WRONG_TOKEN = "WrongBearer-ZX81-token"
QUERY_SECRET = "QuerySecret-PL09-token"
DEVICE_TOKEN = "Q7m2Kp9X-device-token"
CHILD_TOKEN = "B2c8Nd5L-child-token"
MALFORMED_TOKEN = "H3p6Vw2N-malformed-token"
RAW_TOKEN = "F1s4Qy8M-rawdict-token"
OAUTH_ACCESS = "R4n8Lw3Y-oauth-access"
OAUTH_REFRESH = "T5b1Cx7Z-oauth-refresh"
ERROR_TOKEN = "M8k4Jd2W-error-token"
LEAKY_IP = "10.44.55.66"
LEAKY_SSID = "leaky-ssid-value"
LEAKY_BSSID = "de:ad:be:ef:00:11"

CLOUD_METHODS = (
    "get_homes_async",
    "get_devices_async",
    "get_props_async",
    "set_prop_async",
    "action_async",
    "get_manual_scenes_async",
    "run_manual_scene_async",
    "refresh_access_token_async",
    "parse_lite_async",
)

ALLOWED_STDERR_NAMES = {
    "SMART_HOME_TOKEN",
    "SMART_HOME_HOME_ID",
    "SMART_HOME_BIND",
    "SMART_HOME_PORT",
}

CLI_SNIPPET = "import sys\nfrom smarthome.cli import main\nmain(sys.argv[1:])\n"

_GUARD_READY = False


class Record:
    """Attribute bag whose repr includes token, so logging the object leaks."""

    def __init__(self, **fields):
        for key, value in fields.items():
            setattr(self, key, value)

    def __repr__(self) -> str:
        token = getattr(self, "token", None)
        return f"Record(did={getattr(self, 'did', None)!r}, token={token!r})"


class FakeCloud:
    def __init__(self) -> None:
        self.calls = {name: 0 for name in CLOUD_METHODS}
        self.header_updates = 0
        self.deinit_calls = 0
        self.invocations: list[dict] = []
        self.homes: dict = {}
        self.devices: dict = {}
        self.scenes: dict = {}
        self.props_result: list = []
        self.set_prop_result: dict = {"code": 0}
        self.action_result: dict = {"code": 0, "out": []}
        self.scene_result: bool = True
        self.spec: dict = {}
        self.refresh_result = None
        self.refresh_error: BaseException | None = None
        self.devices_error: BaseException | None = None
        self.set_prop_error: BaseException | None = None
        self.props_error: BaseException | None = None

    def _tick(self, name: str, args: tuple, kwargs: dict) -> None:
        self.calls[name] += 1
        self.invocations.append({"method": name, "args": args, "kwargs": kwargs})

    def total(self) -> int:
        return sum(self.calls.values()) + self.header_updates

    async def get_homes_async(self, *args, **kwargs):
        self._tick("get_homes_async", args, kwargs)
        return self.homes

    async def get_devices_async(self, *args, **kwargs):
        self._tick("get_devices_async", args, kwargs)
        if self.devices_error is not None:
            raise self.devices_error
        return self.devices

    async def get_props_async(self, *args, **kwargs):
        self._tick("get_props_async", args, kwargs)
        if self.props_error is not None:
            raise self.props_error
        return self.props_result

    async def set_prop_async(self, *args, **kwargs):
        self._tick("set_prop_async", args, kwargs)
        if self.set_prop_error is not None:
            raise self.set_prop_error
        result = dict(self.set_prop_result)
        if args:
            result.setdefault("did", getattr(args[0], "did", None))
            result.setdefault("siid", getattr(args[0], "siid", None))
            result.setdefault("piid", getattr(args[0], "piid", None))
        return result

    async def action_async(self, *args, **kwargs):
        self._tick("action_async", args, kwargs)
        return self.action_result

    async def get_manual_scenes_async(self, *args, **kwargs):
        self._tick("get_manual_scenes_async", args, kwargs)
        return self.scenes

    async def run_manual_scene_async(self, *args, **kwargs):
        self._tick("run_manual_scene_async", args, kwargs)
        return self.scene_result

    async def refresh_access_token_async(self, *args, **kwargs):
        self._tick("refresh_access_token_async", args, kwargs)
        if self.refresh_error is not None:
            raise self.refresh_error
        return self.refresh_result

    async def parse_lite_async(self, *args, **kwargs):
        self._tick("parse_lite_async", args, kwargs)
        return self.spec

    def update_http_header(self, *args, **kwargs):
        self.header_updates += 1
        self.invocations.append(
            {"method": "update_http_header", "args": args, "kwargs": kwargs}
        )

    async def deinit_async(self, *args, **kwargs):
        self.deinit_calls += 1


def install_type_stubs() -> None:
    """Provide miot.types parameter objects without importing the SDK."""
    import types

    if "miot.types" in sys.modules and hasattr(
        sys.modules["miot.types"], "MIoTSetPropertyParam"
    ):
        existing = sys.modules["miot.types"].MIoTSetPropertyParam
        if getattr(existing, "__module__", "") != "miot.types":
            return

    class Param:
        def __init__(self, *args, **kwargs):
            self.args = args
            for key, value in kwargs.items():
                setattr(self, key, value)

    parent = sys.modules.get("miot")
    if parent is None:
        parent = types.ModuleType("miot")
        parent.__path__ = []  # type: ignore[attr-defined]
        parent.__package__ = "miot"
        sys.modules["miot"] = parent
    module = types.ModuleType("miot.types")
    module.__package__ = "miot"
    module.MIoTGetPropertyParam = Param
    module.MIoTSetPropertyParam = Param
    module.MIoTActionParam = Param
    sys.modules["miot.types"] = module
    parent.types = module  # type: ignore[attr-defined]


def device(**overrides) -> Record:
    fields = {
        "did": "did-1",
        "name": "客厅灯",
        "room_name": "客厅",
        "model": "light.demo.v1",
        "online": True,
        "lan_online": False,
        "home_id": HOME_ID,
        "urn": "urn:miot-spec-v2:device:light:0000",
        "token": DEVICE_TOKEN,
        "local_ip": LEAKY_IP,
        "ssid": LEAKY_SSID,
        "bssid": LEAKY_BSSID,
        "sub_devices": {},
    }
    fields.update(overrides)
    return Record(**fields)


def home(**overrides) -> Record:
    fields = {
        "home_id": HOME_ID,
        "home_name": "我的家",
        "room_list": {},
    }
    fields.update(overrides)
    return Record(**fields)


def write_oauth(
    state_dir: Path,
    *,
    access: str = OAUTH_ACCESS,
    refresh: str = OAUTH_REFRESH,
    expires_ts: int = EXPIRES_OK,
) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "access_token": access,
        "refresh_token": refresh,
        "expires_ts": expires_ts,
    }
    (state_dir / "oauth.json").write_text(
        json.dumps(payload, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def configure_env(monkeypatch, state_dir: Path, **overrides: str | None) -> None:
    names = [
        "SMART_HOME_TOKEN",
        "SMART_HOME_HOME_ID",
        "SMART_HOME_STATE_DIR",
        "SMART_HOME_BIND",
        "SMART_HOME_PORT",
        "SMART_HOME_DENY_MODELS",
        "SMART_HOME_REDIRECT_URI",
        "SMART_HOME_BASE_URL",
    ]
    for name in names:
        monkeypatch.delenv(name, raising=False)
    values: dict[str, str] = {
        "SMART_HOME_TOKEN": SERVICE_TOKEN,
        "SMART_HOME_HOME_ID": HOME_ID,
        "SMART_HOME_STATE_DIR": str(state_dir),
        "SMART_HOME_BIND": "127.0.0.1",
        "SMART_HOME_PORT": "8300",
    }
    for key, value in overrides.items():
        if value is None:
            values.pop(key, None)
        else:
            values[key] = value
    for key, value in values.items():
        monkeypatch.setenv(key, value)


def load_settings():
    from smarthome.config import load_settings as _load

    return _load()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def assert_no_secrets(blob: str, secrets: list[str]) -> None:
    for secret in secrets:
        assert secret not in blob
        assert secret[:8] not in blob


def invocations(fake: FakeCloud, method: str) -> list[dict]:
    return [item for item in fake.invocations if item["method"] == method]


def param_attr(invocation: dict, key: str):
    args = invocation["args"]
    kwargs = invocation["kwargs"]
    if args:
        obj = args[0]
        if isinstance(obj, dict):
            return obj.get(key)
        return getattr(obj, key, None)
    return kwargs.get(key)


@contextmanager
def capture_logs():
    lines: list[str] = []
    original = logging.Logger.handle
    saved_levels: dict[str, int] = {}
    for name in ("smarthome", "smarthome.access"):
        logger = logging.getLogger(name)
        saved_levels[name] = logger.level
        logger.setLevel(logging.DEBUG)

    def handle(self, record):  # type: ignore[no-untyped-def]
        name = self.name
        interesting = (
            name == ""
            or name.startswith("smarthome")
            or name.startswith("miot")
        )
        if interesting and not self.disabled:
            try:
                lines.append(f"{name} {record.getMessage()}")
            except Exception:
                lines.append(f"{name} {record.msg!r}")
            if record.exc_info and record.exc_info[1] is not None:
                lines.append("".join(traceback.format_exception(*record.exc_info)))
        return original(self, record)

    logging.Logger.handle = handle  # type: ignore[method-assign]
    try:
        yield lines
    finally:
        logging.Logger.handle = original  # type: ignore[method-assign]
        for name, level in saved_levels.items():
            logging.getLogger(name).setLevel(level)


@contextmanager
def guard_local_only(state_dir: Path):
    """Refuse external connects and oauth reads outside the test state dir."""
    orig_connect = socket.socket.connect
    orig_getaddrinfo = socket.getaddrinfo
    orig_open = builtins.open

    def connect(self, address):  # type: ignore[no-untyped-def]
        host = address[0] if isinstance(address, tuple) and address else None
        if isinstance(host, str) and host not in {"127.0.0.1", "::1", "localhost"}:
            raise AssertionError(f"test blocked external connect to {address!r}")
        return orig_connect(self, address)

    def getaddrinfo(host, *args, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(host, str) and host not in {"127.0.0.1", "::1", "localhost"}:
            raise AssertionError(f"test blocked name lookup for {host!r}")
        return orig_getaddrinfo(host, *args, **kwargs)

    allowed = (state_dir / "oauth.json").resolve()

    def _open(file, *args, **kwargs):  # type: ignore[no-untyped-def]
        try:
            name = os.fspath(file)
        except TypeError:
            name = ""
        if isinstance(name, str) and os.path.basename(name) == "oauth.json":
            target = Path(name).resolve()
            if target != allowed:
                raise PermissionError("test blocked oauth read outside the test state dir")
        if isinstance(name, str):
            path = os.path.abspath(name)
            for root in ("/var/lib/smart-home", "/private/var/lib/smart-home"):
                if path == root or path.startswith(root + os.sep):
                    raise PermissionError("test blocked real state dir")
        return orig_open(file, *args, **kwargs)

    socket.socket.connect = connect  # type: ignore[method-assign]
    socket.getaddrinfo = getaddrinfo  # type: ignore[assignment]
    builtins.open = _open
    try:
        yield
    finally:
        socket.socket.connect = orig_connect  # type: ignore[method-assign]
        socket.getaddrinfo = orig_getaddrinfo  # type: ignore[assignment]
        builtins.open = orig_open


class AppHandle:
    def __init__(self, base: str, session, host: str, port: int) -> None:
        self.base = base
        self.session = session
        self.host = host
        self.port = port

    async def request(self, method: str, path: str, **kwargs):
        async with self.session.request(method, self.base + path, **kwargs) as resp:
            raw = await resp.text()
            headers = {key: value for key, value in resp.headers.items()}
            return resp.status, raw, headers


@asynccontextmanager
async def running_app(settings, fake: FakeCloud):
    """Bind create_app on 127.0.0.1 and an ephemeral port. Does not call serve."""
    install_type_stubs()
    from aiohttp import ClientSession, ClientTimeout, web

    from smarthome.http_api import create_app

    state_dir = Path(settings.state_dir)
    with guard_local_only(state_dir):
        app = create_app(settings, fake)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        sock = site._server.sockets[0]
        host, port = sock.getsockname()[:2]
        if host != "127.0.0.1" or not isinstance(port, int) or port <= 0:
            await runner.cleanup()
            raise AssertionError(f"test server bound {host}:{port}")
        session = ClientSession(timeout=ClientTimeout(total=5))
        handle = AppHandle(f"http://127.0.0.1:{port}", session, host, port)
        try:
            yield handle
        finally:
            await session.close()
            await runner.cleanup()


def _log_text(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def _subprocess_env(tmp_path: Path, *, block_connect: bool, extra: dict[str, str | None]):
    state = tmp_path / "state"
    home = tmp_path / "home"
    scratch = tmp_path / "tmp"
    state.mkdir(parents=True, exist_ok=True)
    home.mkdir(parents=True, exist_ok=True)
    scratch.mkdir(parents=True, exist_ok=True)
    bind_log = tmp_path / "bind.log"
    connect_log = tmp_path / "connect.log"
    oauth_log = tmp_path / "oauth.log"
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "TMPDIR": str(scratch),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": os.pathsep.join((str(BINDHOOK), str(SRC))),
        "SMART_HOME_STATE_DIR": str(state),
        "SMART_HOME_BIND_LOG": str(bind_log),
        "SMART_HOME_CONNECT_LOG": str(connect_log),
        "SMART_HOME_OAUTH_LOG": str(oauth_log),
        "SMART_HOME_OAUTH_ROOT": str(state),
        "SMART_HOME_BLOCK_BIND": "1",
        "SMART_HOME_BLOCK_CONNECT": "1" if block_connect else "0",
    }
    for key, value in extra.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    return env, state, bind_log, connect_log, oauth_log


def ensure_socket_guard() -> None:
    global _GUARD_READY
    if _GUARD_READY:
        return
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        env, _state, bind_log, connect_log, _oauth_log = _subprocess_env(
            Path(directory), block_connect=True, extra={}
        )
        probe = (
            "import socket, sys\n"
            "sock = socket.socket()\n"
            "try:\n"
            "    sock.bind(('0.0.0.0', 0))\n"
            "except OSError as exc:\n"
            "    if str(exc) != 'test blocked bind':\n"
            "        sys.stderr.write(str(exc))\n"
            "        raise SystemExit(2)\n"
            "else:\n"
            "    raise SystemExit(3)\n"
            "try:\n"
            "    sock.connect(('127.0.0.1', 9))\n"
            "except OSError as exc:\n"
            "    if str(exc) != 'test blocked connect':\n"
            "        sys.stderr.write(str(exc))\n"
            "        raise SystemExit(4)\n"
            "else:\n"
            "    raise SystemExit(5)\n"
        )
        completed = subprocess.run(
            [sys.executable, "-c", probe],
            env=env,
            cwd=directory,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            stdin=subprocess.DEVNULL,
        )
        bind_text = _log_text(bind_log)
        connect_text = _log_text(connect_log)
    if completed.returncode != 0 or not bind_text.strip() or not connect_text.strip():
        raise RuntimeError(
            "socket guard did not load; refusing to start serve or script tests\n"
            f"code={completed.returncode}\n{completed.stderr}"
        )
    _GUARD_READY = True


class ServeResult:
    def __init__(self, code: int, stdout: str, stderr: str, binds: str, connects: str, oauth_hits: str):
        self.returncode = code
        self.stdout = stdout
        self.stderr = stderr
        self.binds = binds
        self.connects = connects
        self.oauth_hits = oauth_hits


def run_serve(tmp_path: Path, args: list[str], **env_vars: str | None) -> ServeResult:
    ensure_socket_guard()
    env, _state, bind_log, connect_log, oauth_log = _subprocess_env(
        tmp_path, block_connect=True, extra=env_vars
    )
    completed = subprocess.run(
        [sys.executable, "-c", CLI_SNIPPET, *args],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    return ServeResult(
        completed.returncode,
        completed.stdout,
        completed.stderr,
        _log_text(bind_log),
        _log_text(connect_log),
        _log_text(oauth_log),
    )


def assert_serve_rejected(result: ServeResult, required: set[str]) -> None:
    assert result.returncode == 1
    assert result.stdout.strip() == ""
    parts = result.stderr.split()
    assert parts
    assert set(parts) <= ALLOWED_STDERR_NAMES
    assert required <= set(parts)
    assert result.binds.strip() == ""
    assert result.connects.strip() == ""
    assert result.oauth_hits.strip() == ""


class ScriptResult:
    def __init__(self, code: int, stdout: str, stderr: str, connects: str, requests: list):
        self.returncode = code
        self.stdout = stdout
        self.stderr = stderr
        self.connects = connects
        self.requests = requests


def run_script(
    tmp_path: Path,
    args: list[str],
    *,
    base_url: str | None,
    token: str | None,
    block_connect: bool,
) -> ScriptResult:
    ensure_socket_guard()
    extra: dict[str, str | None] = {}
    if base_url is not None:
        extra["SMART_HOME_BASE_URL"] = base_url
    if token is not None:
        extra["SMART_HOME_TOKEN"] = token
    env, _state, _bind_log, connect_log, _oauth_log = _subprocess_env(
        tmp_path, block_connect=block_connect, extra=extra
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    return ScriptResult(
        completed.returncode,
        completed.stdout,
        completed.stderr,
        _log_text(connect_log),
        [],
    )
