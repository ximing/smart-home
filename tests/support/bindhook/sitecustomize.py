"""Socket guard for test subprocesses. Loaded only when this directory is on PYTHONPATH."""

from __future__ import annotations

import os
import socket

_BIND_LOG = os.environ.get("SMART_HOME_BIND_LOG")
_CONNECT_LOG = os.environ.get("SMART_HOME_CONNECT_LOG")
_OAUTH_LOG = os.environ.get("SMART_HOME_OAUTH_LOG")
_BLOCK_BIND = os.environ.get("SMART_HOME_BLOCK_BIND") == "1"
_BLOCK_CONNECT = os.environ.get("SMART_HOME_BLOCK_CONNECT") == "1"
_OAUTH_ROOT = os.environ.get("SMART_HOME_OAUTH_ROOT")


def _append(path: str | None, text: str) -> None:
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(text + "\n")


_orig_bind = socket.socket.bind
_orig_connect = socket.socket.connect


def _bind(self, address):  # type: ignore[no-untyped-def]
    _append(_BIND_LOG, repr(address))
    if _BLOCK_BIND:
        raise OSError("test blocked bind")
    return _orig_bind(self, address)


def _connect(self, address):  # type: ignore[no-untyped-def]
    _append(_CONNECT_LOG, repr(address))
    if _BLOCK_CONNECT:
        raise OSError("test blocked connect")
    return _orig_connect(self, address)


socket.socket.bind = _bind  # type: ignore[method-assign]
socket.socket.connect = _connect  # type: ignore[method-assign]


def _outside_oauth_root(name: str) -> bool:
    if os.path.basename(name) != "oauth.json" or not _OAUTH_ROOT:
        return False
    root = os.path.abspath(_OAUTH_ROOT)
    path = os.path.abspath(name)
    return path != os.path.join(root, "oauth.json") and not path.startswith(root + os.sep)


def _real_state_dir(name: str) -> bool:
    path = os.path.abspath(name)
    for root in ("/var/lib/smart-home", "/private/var/lib/smart-home"):
        if path == root or path.startswith(root + os.sep):
            return True
    return False


import builtins

_orig_open = builtins.open


def _open(file, *args, **kwargs):  # type: ignore[no-untyped-def]
    try:
        name = os.fspath(file)
    except TypeError:
        name = ""
    if isinstance(name, str) and (_real_state_dir(name) or _outside_oauth_root(name)):
        _append(_OAUTH_LOG, os.path.abspath(name))
        raise PermissionError("test blocked oauth read")
    return _orig_open(file, *args, **kwargs)


builtins.open = _open
