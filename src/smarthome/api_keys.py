"""Named caller tokens. The file stores hashes, never the token."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from smarthome.miot_session import ensure_state_dir

MAX_KEYS = 20
_FILE = "api_keys.json"
_HEX = frozenset("0123456789abcdef")


class KeyStoreError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code


def _path(state_dir: str) -> Path:
    return Path(state_dir) / _FILE


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _hex_text(value: object, size: int) -> str | None:
    if not isinstance(value, str) or len(value) != size:
        return None
    if any(char not in _HEX for char in value):
        return None
    return value


def _wellformed(row: object) -> dict | None:
    if not isinstance(row, dict):
        return None
    key_id = _hex_text(row.get("id"), 16)
    name = row.get("name")
    hint = row.get("hint")
    digest = _hex_text(row.get("sha256"), 64)
    created = row.get("created")
    if key_id is None or digest is None:
        return None
    if not isinstance(name, str) or name == "" or len(name) > 32:
        return None
    if not isinstance(hint, str) or len(hint) != 4:
        return None
    if isinstance(created, bool) or not isinstance(created, int):
        return None
    return {
        "id": key_id,
        "name": name,
        "hint": hint,
        "sha256": digest,
        "created": created,
    }


def read_keys(state_dir: str) -> list[dict] | None:
    """Stored keys. None means the file exists but cannot be trusted."""
    path = _path(state_dir)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    rows = data.get("keys")
    if not isinstance(rows, list):
        return None
    keys: list[dict] = []
    for row in rows:
        clean = _wellformed(row)
        if clean is None:
            return None
        keys.append(clean)
    return keys


def token_accepted(state_dir: str, provided: str) -> bool:
    if provided == "":
        return False
    keys = read_keys(state_dir)
    if not keys:
        return False
    digest = _digest(provided)
    accepted = False
    for key in keys:
        if hmac.compare_digest(digest, key["sha256"]):
            accepted = True
    return accepted


def _write(state_dir: str, keys: list[dict]) -> None:
    ensure_state_dir(state_dir)
    path = _path(state_dir)
    tmp = path.with_name(path.name + ".tmp")
    payload = json.dumps({"keys": keys}, ensure_ascii=False, separators=(",", ":"))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(payload + "\n")
    os.replace(tmp, path)


def create_key(state_dir: str, name: str) -> dict:
    """Return the new record, including the token this one time."""
    keys = read_keys(state_dir)
    if keys is None:
        raise KeyStoreError("unreadable")
    if len(keys) >= MAX_KEYS:
        raise KeyStoreError("too_many")
    token = "shk_" + secrets.token_urlsafe(32)
    row = {
        "id": secrets.token_hex(8),
        "name": name,
        "hint": token[-4:],
        "sha256": _digest(token),
        "created": int(time.time()),
    }
    try:
        _write(state_dir, keys + [row])
    except OSError as exc:
        raise KeyStoreError("failed") from exc
    return {
        "id": row["id"],
        "name": name,
        "hint": row["hint"],
        "created": row["created"],
        "token": token,
    }


def delete_key(state_dir: str, key_id: str) -> bool:
    """True when a key was removed. False when that id is not stored."""
    keys = read_keys(state_dir)
    if keys is None:
        raise KeyStoreError("unreadable")
    kept = [key for key in keys if key["id"] != key_id]
    if len(kept) == len(keys):
        return False
    try:
        _write(state_dir, kept)
    except OSError as exc:
        raise KeyStoreError("failed") from exc
    return True
