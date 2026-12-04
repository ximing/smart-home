"""Exchange a Xiaomi redirect URL. The redirect host is fixed by the SDK."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

from smarthome.config import Settings
from smarthome.miot_session import (
    load_or_create_uuid,
    open_http_client,
    open_oauth_client,
    save_oauth,
    write_home_id,
)


def parse_redirect(url: str) -> tuple[str, str] | None:
    parsed = urlsplit(url.strip())
    query = parse_qs(parsed.query, keep_blank_values=False)
    code_values = query.get("code") or []
    state_values = query.get("state") or []
    if len(code_values) != 1 or len(state_values) != 1:
        return None
    code = code_values[0]
    state = state_values[0]
    if not isinstance(code, str) or code == "" or not isinstance(state, str) or state == "":
        return None
    return code, state


async def _close(client) -> None:
    deinit = getattr(type(client), "deinit_async", None)
    if deinit is None:
        return
    try:
        await client.deinit_async()
    except Exception:
        return


async def accept_redirect(settings: Settings, pasted: str) -> tuple[list[dict], object]:
    """Save tokens and return (homes, http client). Caller closes nothing; client stays for the app."""
    extracted = parse_redirect(pasted)
    if extracted is None:
        raise ValueError("redirect")
    code, state = extracted
    device_uuid = load_or_create_uuid(settings.state_dir)
    oauth = open_oauth_client(settings.redirect_uri, device_uuid)
    http = None
    try:
        if await oauth.check_state_async(state) is not True:
            raise ValueError("state")
        info = await oauth.get_access_token_async(code)
        save_oauth(settings.state_dir, info.access_token, info.refresh_token, int(info.expires_ts))
        http = open_http_client(info.access_token)
    finally:
        await _close(oauth)
    from smarthome.http_api import _home_pair, iter_homes

    homes = await http.get_homes_async(fetch_share_home=False)
    listed: list[dict] = []
    for home in iter_homes(homes):
        pair = _home_pair(home)
        if pair is not None:
            listed.append({"home_id": pair[0], "home_name": pair[1]})
    return listed, http


def choose_home(settings: Settings, homes: list[dict], home_id: str | None) -> str | None:
    ids = [row["home_id"] for row in homes]
    if home_id:
        if home_id not in ids:
            return None
        write_home_id(settings.state_dir, home_id)
        return home_id
    if len(ids) == 1:
        write_home_id(settings.state_dir, ids[0])
        return ids[0]
    return None
