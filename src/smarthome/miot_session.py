"""OAuth files, uuid, and access-token refresh.

The cloud logger is silenced before any SDK object is constructed. Token
values stay in the state files and in the client; they are not logged.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from pathlib import Path

from smarthome.config import ALLOWED_REDIRECT_URIS, Settings

CLOUD_SERVER = "cn"
REFRESH_MARGIN_SECONDS = 300
OAUTH_NAME = "oauth.json"
UUID_NAME = "uuid"


def silence_miot_cloud() -> None:
    """Stop miot.cloud records from reaching stderr or journald."""
    logger = logging.getLogger("miot.cloud")
    logger.disabled = True
    logger.propagate = False
    access = logging.getLogger("aiohttp.access")
    access.disabled = True
    access.propagate = False


def app_log(operation: str, code: str) -> None:
    logging.getLogger("smarthome").info("op=%s code=%s", operation, code)


def _oauth_path(state_dir: str) -> Path:
    return Path(state_dir) / OAUTH_NAME


def _uuid_path(state_dir: str) -> Path:
    return Path(state_dir) / UUID_NAME


def ensure_state_dir(state_dir: str) -> None:
    os.makedirs(state_dir, mode=0o700, exist_ok=True)
    os.chmod(state_dir, 0o700)


def _write_private(path: Path, text: str) -> None:
    ensure_state_dir(str(path.parent))
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, text.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)
    os.chmod(path, 0o600)


def _tighten(path: Path) -> None:
    try:
        if path.is_file():
            os.chmod(path, 0o600)
    except OSError:
        return


def read_oauth(state_dir: str) -> dict | None:
    """Return the three stored fields, or None when the file is absent or unusable."""
    path = _oauth_path(state_dir)
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError, UnicodeError):
        return None
    if not isinstance(data, dict):
        return None
    access = data.get("access_token")
    refresh = data.get("refresh_token")
    expires = data.get("expires_ts")
    if not isinstance(access, str) or access == "":
        return None
    if not isinstance(refresh, str) or refresh == "":
        return None
    if isinstance(expires, bool) or not isinstance(expires, int):
        return None
    _tighten(path)
    return {
        "access_token": access,
        "refresh_token": refresh,
        "expires_ts": expires,
    }


def write_home_id(state_dir: str, home_id: str) -> None:
    _write_private(Path(state_dir) / "home-id", home_id.strip() + "\n")


def save_oauth(
    state_dir: str, access_token: str, refresh_token: str, expires_ts: int
) -> None:
    payload = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_ts": int(expires_ts),
    }
    _write_private(
        _oauth_path(state_dir),
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
    )


def logged_in(state_dir: str) -> bool:
    return read_oauth(state_dir) is not None


def initial_refresh_ok(state_dir: str) -> bool:
    """True only when a stored token exists and is outside the refresh window."""
    oauth = read_oauth(state_dir)
    if oauth is None:
        return False
    return not _token_needs_refresh(oauth["expires_ts"])


def read_uuid(state_dir: str) -> str | None:
    path = _uuid_path(state_dir)
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    if text == "":
        return None
    _tighten(path)
    return text


def load_or_create_uuid(state_dir: str) -> str:
    existing = read_uuid(state_dir)
    if existing is not None:
        return existing
    created = str(uuid.uuid4())
    _write_private(_uuid_path(state_dir), created + "\n")
    return created


def _is_real_http_client(client: object) -> bool:
    kind = type(client)
    return kind.__module__ == "miot.cloud" and kind.__name__ == "MIoTHttpClient"


def _token_needs_refresh(expires_ts: int) -> bool:
    # The SDK already applied its own expires_in ratio. Do not scale again.
    return expires_ts - time.time() < REFRESH_MARGIN_SECONDS


async def refresh_if_needed(settings: Settings, client: object) -> bool | None:
    """Refresh a real client when the stored access token is inside 300 seconds.

    None: there is no oauth file, so nothing was refreshed.
    True: the stored token is still usable, or a refresh was saved.
    False: a refresh was required and did not succeed. No exception text escapes.
    """
    oauth = read_oauth(settings.state_dir)
    if oauth is None:
        return None
    if not _token_needs_refresh(oauth["expires_ts"]):
        return True
    if not _is_real_http_client(client):
        return False
    if settings.redirect_uri not in ALLOWED_REDIRECT_URIS:
        return False
    device_uuid = read_uuid(settings.state_dir)
    if device_uuid is None:
        return False
    silence_miot_cloud()
    from miot.cloud import MIoTOAuth2Client

    oauth_client = MIoTOAuth2Client(settings.redirect_uri, CLOUD_SERVER, device_uuid)
    try:
        info = await oauth_client.refresh_access_token_async(oauth["refresh_token"])
        access_token = info.access_token
        refresh_token = info.refresh_token
        expires_ts = int(info.expires_ts)
    except Exception:
        return False
    finally:
        try:
            await oauth_client.deinit_async()
        except Exception:
            pass
    try:
        client.update_http_header(access_token=access_token)  # type: ignore[attr-defined]
        save_oauth(settings.state_dir, access_token, refresh_token, expires_ts)
    except Exception:
        return False
    return True


def open_http_client(access_token: str):
    """Construct the cloud client. Call only from a running event loop."""
    silence_miot_cloud()
    from miot.cloud import MIoTHttpClient

    return MIoTHttpClient(CLOUD_SERVER, access_token)


def open_oauth_client(redirect_uri: str, device_uuid: str):
    """Construct the OAuth client. Call only from a running event loop."""
    silence_miot_cloud()
    from miot.cloud import MIoTOAuth2Client

    return MIoTOAuth2Client(redirect_uri, CLOUD_SERVER, device_uuid)
