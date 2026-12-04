"""aiohttp routes. Every response is built field by field."""

from __future__ import annotations

import asyncio
import json
import logging

from aiohttp import web

from smarthome.config import Settings
from smarthome.http_auth import WWW_AUTHENTICATE, is_authorized
from smarthome.miot_session import (
    app_log,
    initial_refresh_ok,
    logged_in,
    refresh_if_needed,
    silence_miot_cloud,
)
from smarthome.names import match_candidates, text_contains

_ACCESS = logging.getLogger("smarthome.access")


def _dumps(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def json_ok(data: dict, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, dumps=_dumps)


def json_error(
    status: int,
    code: str,
    message: str,
    candidates: list | None = None,
    headers: dict | None = None,
) -> web.Response:
    error: dict = {"code": code, "message": message}
    if code == "ambiguous":
        error["candidates"] = candidates or []
    return web.json_response(
        {"error": error}, status=status, headers=headers, dumps=_dumps
    )


def _field(obj: object, name: str):
    if isinstance(obj, dict):
        return obj.get(name)
    try:
        return getattr(obj, name)
    except Exception:
        return None


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    return ""


def _identifier(value: object) -> str | None:
    if isinstance(value, str) and value != "":
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _query_int(value: str | None) -> int | None:
    if value is None or not value.isdigit():
        return None
    return int(value)


def safe_device(device: object) -> dict | None:
    """Whitelist did, name, room, model, online. Never copy the source object."""
    did = _identifier(_field(device, "did"))
    if did is None:
        return None
    online = _field(device, "online")
    return {
        "did": did,
        "name": _text(_field(device, "name")),
        "room": _text(_field(device, "room_name")),
        "model": _text(_field(device, "model")),
        "online": online if isinstance(online, bool) else False,
    }


def flatten_devices(devices: object) -> list[dict]:
    rows: list[dict] = []
    if isinstance(devices, dict):
        values = list(devices.values())
    elif isinstance(devices, list):
        values = list(devices)
    else:
        return rows
    for device in values:
        parent = safe_device(device)
        if parent is not None:
            rows.append(parent)
        subs = _field(device, "sub_devices") or {}
        if not isinstance(subs, dict):
            continue
        for sub in subs.values():
            child = safe_device(sub)
            if child is not None:
                rows.append(child)
    return rows


def _home_pair(home: object) -> tuple[str, str] | None:
    home_id = _identifier(_field(home, "home_id"))
    if home_id is None:
        return None
    return home_id, _text(_field(home, "home_name"))


def iter_homes(homes: object) -> list:
    if isinstance(homes, dict):
        return list(homes.values())
    if isinstance(homes, list):
        return list(homes)
    return []


def find_home(homes: object, home_id: str):
    want = str(home_id)
    for home in iter_homes(homes):
        pair = _home_pair(home)
        if pair is not None and pair[0] == want:
            return home
    if isinstance(homes, dict):
        for key, home in homes.items():
            if str(key) == want:
                return home
    return None


def _room_name(home: object, room_id: str | None) -> str:
    if not room_id:
        return ""
    rooms = _field(home, "room_list") or {}
    if not isinstance(rooms, dict) or room_id not in rooms:
        return ""
    return _text(_field(rooms[room_id], "room_name"))


def safe_scene(scene: object, home: object) -> dict | None:
    scene_id = _identifier(_field(scene, "scene_id"))
    if scene_id is None:
        return None
    room_id = _identifier(_field(scene, "room_id"))
    room = _room_name(home, room_id)
    if room == "" and room_id is not None:
        room = room_id
    return {
        "scene_id": scene_id,
        "scene_name": _text(_field(scene, "scene_name")),
        "room_id": room_id,
        "name": _text(_field(scene, "scene_name")),
        "room": room,
    }


def _public_scene(scene: dict) -> dict:
    return {
        "scene_id": scene["scene_id"],
        "scene_name": scene["scene_name"],
        "room_id": scene["room_id"],
    }


def _device_candidate(device: dict) -> dict:
    return {"did": device["did"], "name": device["name"], "room": device["room"]}


def _scene_candidate(scene: dict) -> dict:
    return {
        "scene_id": scene["scene_id"],
        "name": scene["name"],
        "room": scene["room"],
    }


def _denied(model: str, prefixes: tuple[str, ...]) -> bool:
    if model == "":
        return False
    return any(prefix != "" and model.startswith(prefix) for prefix in prefixes)


def _filter_devices(rows: list[dict], name: str | None, room: str | None) -> list[dict]:
    selected = rows
    if name is not None and name.strip() != "":
        selected = match_candidates(name, selected)
    if room is not None and room.strip() != "":
        selected = [row for row in selected if text_contains(room, row.get("room"))]
    return selected


def _public_device(device: dict) -> dict:
    return {
        "did": device["did"],
        "name": device["name"],
        "room": device["room"],
        "model": device["model"],
        "online": device["online"],
    }


def _code_ok(value: object) -> bool:
    return type(value) is int and value == 0


def _result_mapping(result: object) -> dict | None:
    if isinstance(result, dict):
        return result
    return None


def _ids_agree(result: dict, expected: dict, *, required: bool) -> bool:
    for key, want in expected.items():
        if key not in result:
            if required:
                return False
            continue
        got = result[key]
        if key == "did":
            if _identifier(got) != str(want):
                return False
            continue
        if _as_int(got) != want:
            return False
    return True


def _action_out(raw: object) -> list[dict] | None:
    if raw is None:
        return []
    if not isinstance(raw, list):
        return None
    items: list[dict] = []
    for item in raw:
        if isinstance(item, dict) and "value" in item:
            piid = item.get("piid")
            if type(piid) is not int:
                piid = None
            items.append({"piid": piid, "value": item.get("value")})
        else:
            items.append({"piid": None, "value": item})
    return items


def _spec_number(value: object) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _spec_range(value: object) -> dict | None:
    if value is None:
        return None
    if isinstance(value, dict):
        low = value.get("min", value.get("min_"))
        high = value.get("max", value.get("max_"))
        step = value.get("step")
    else:
        low = _field(value, "min_")
        if low is None:
            low = _field(value, "min")
        high = _field(value, "max_")
        if high is None:
            high = _field(value, "max")
        step = _field(value, "step")
    low_n = _spec_number(low)
    high_n = _spec_number(high)
    step_n = _spec_number(step)
    if low_n is None or high_n is None or step_n is None:
        return None
    return {"min": low_n, "max": high_n, "step": step_n}


def _spec_value_list(value: object) -> list | None:
    if not value:
        return None
    if not isinstance(value, list):
        return None
    items = []
    for entry in value:
        if isinstance(entry, dict):
            items.append(
                {
                    "name": entry.get("name"),
                    "value": entry.get("value"),
                    "description": entry.get("description"),
                }
            )
            continue
        items.append(
            {
                "name": _field(entry, "name"),
                "value": _field(entry, "value"),
                "description": _field(entry, "description"),
            }
        )
    return items


def _spec_in_params(value: object) -> list | None:
    if not value:
        return []
    if not isinstance(value, list):
        return []
    params = []
    for entry in value:
        if isinstance(entry, dict):
            params.append({"name": entry.get("name"), "format": entry.get("format")})
        else:
            params.append(
                {"name": _field(entry, "name"), "format": _field(entry, "format")}
            )
    return params


def _spec_bool(item: object, *names: str) -> bool:
    for name in names:
        value = _field(item, name)
        if isinstance(value, bool):
            return value
    return False


def spec_items(parsed: object) -> list[dict]:
    if isinstance(parsed, dict):
        entries = list(parsed.items())
    else:
        return []
    rows: list[dict] = []
    for iid, item in entries:
        if not isinstance(iid, str):
            iid = _text(_field(item, "iid"))
        parts = iid.split(".")
        if len(parts) != 4 or parts[0] not in {"prop", "action"}:
            continue
        if not parts[2].isdigit() or not parts[3].isdigit():
            continue
        kind = parts[0]
        siid = int(parts[2])
        second = int(parts[3])
        row = {
            "kind": kind,
            "siid": siid,
            "description": _field(item, "description"),
            "format": _field(item, "format"),
            "readable": _spec_bool(item, "readable"),
            "writable": _spec_bool(item, "writeable", "writable"),
            "unit": _field(item, "unit"),
            "value_range": _spec_range(_field(item, "value_range")),
            "value_list": _spec_value_list(_field(item, "value_list")),
        }
        if kind == "prop":
            row["piid"] = second
        else:
            row["aiid"] = second
            row["in_params"] = _spec_in_params(_field(item, "in_params"))
        rows.append(row)
    return rows


async def _invoke(operation: str, func, *args, **kwargs):
    try:
        return await func(*args, **kwargs), None
    except Exception:
        app_log(operation, "cloud_failed")
        return None, json_error(503, "cloud_failed", "cloud failed")


async def _prepare(request: web.Request):
    client = request.app["client"]
    if client is None:
        app_log("request", "not_logged_in")
        return None, json_error(503, "not_logged_in", "not logged in")
    try:
        refreshed = await refresh_if_needed(request.app["settings"], client)
    except Exception:
        request.app["runtime"]["refresh_ok"] = False
        app_log("refresh", "refresh_failed")
        return None, json_error(503, "refresh_failed", "refresh failed")
    if refreshed is False:
        request.app["runtime"]["refresh_ok"] = False
        app_log("refresh", "refresh_failed")
        return None, json_error(503, "refresh_failed", "refresh failed")
    if refreshed is True:
        request.app["runtime"]["refresh_ok"] = True
    return client, None


async def _load_home(client, settings: Settings):
    homes, error = await _invoke(
        "get_homes", client.get_homes_async, fetch_share_home=False
    )
    if error is not None:
        return None, error
    home = find_home(homes, settings.home_id)
    if home is None:
        app_log("get_homes", "home_not_found")
        return None, json_error(409, "home_not_found", "home not found")
    return home, None


async def _load_devices(client, home):
    devices, error = await _invoke(
        "get_devices", client.get_devices_async, home_infos=[home]
    )
    if error is not None:
        return None, None, error
    return flatten_devices(devices), devices, None


async def _load_scenes(client, home):
    scenes, error = await _invoke(
        "get_scenes", client.get_manual_scenes_async, home_infos=[home]
    )
    if error is not None:
        return None, None, error
    if isinstance(scenes, dict):
        values = list(scenes.values())
    elif isinstance(scenes, list):
        values = list(scenes)
    else:
        app_log("get_scenes", "cloud_failed")
        return None, None, json_error(503, "cloud_failed", "cloud failed")
    public: list[dict] = []
    originals: dict[str, object] = {}
    for scene in values:
        safe = safe_scene(scene, home)
        if safe is None:
            continue
        public.append(safe)
        originals[safe["scene_id"]] = scene
    return public, originals, None


def _resolve_device(rows: list[dict], did: str | None, name: str | None):
    if did is not None and did != "":
        for row in rows:
            if row["did"] == did:
                return row, None
        app_log("device", "home_mismatch")
        return None, json_error(403, "home_mismatch", "device not in home")
    if name is None or name.strip() == "":
        return None, json_error(400, "bad_request", "bad request")
    found = match_candidates(name, rows)
    if len(found) == 0:
        app_log("device", "not_found")
        return None, json_error(404, "not_found", "not found")
    if len(found) > 1:
        app_log("device", "ambiguous")
        return None, json_error(
            409,
            "ambiguous",
            "ambiguous",
            [_device_candidate(row) for row in found],
        )
    return found[0], None


def _body_target(body: dict) -> tuple[str | None, str | None, web.Response | None]:
    if not isinstance(body, dict):
        return None, None, json_error(400, "bad_request", "bad request")
    did = body.get("did")
    name = body.get("name")
    did_text = did if isinstance(did, str) and did != "" else None
    if did is not None and not isinstance(did, str):
        ident = _identifier(did)
        did_text = ident
    name_text = name if isinstance(name, str) and name.strip() != "" else None
    if did_text is None and name_text is None:
        return None, None, json_error(400, "bad_request", "bad request")
    return did_text, name_text, None


async def health(_request: web.Request) -> web.Response:
    return json_ok({"ok": True})


async def status(request: web.Request) -> web.Response:
    settings: Settings = request.app["settings"]
    signed_in = logged_in(settings.state_dir)
    refresh_ok = bool(request.app["runtime"]["refresh_ok"]) if signed_in else False
    return json_ok(
        {
            "logged_in": signed_in,
            "home_id": settings.home_id,
            "refresh_ok": refresh_ok,
        }
    )


async def list_devices(request: web.Request) -> web.Response:
    client, error = await _prepare(request)
    if error is not None:
        return error
    home, error = await _load_home(client, request.app["settings"])
    if error is not None:
        return error
    rows, _raw, error = await _load_devices(client, home)
    if error is not None:
        return error
    selected = _filter_devices(
        rows, request.query.get("name"), request.query.get("room")
    )
    return json_ok({"devices": [_public_device(row) for row in selected]})


async def _spec_for(request: web.Request, client, urn: str) -> list[dict] | None:
    if type(client).__module__ == "miot.cloud" and type(client).__name__ == "MIoTHttpClient":
        return await _parse_with_sdk(request, urn)
    parser = getattr(type(client), "parse_lite_async", None)
    if parser is None:
        return []
    parsed, error = await _invoke(
        "spec", client.parse_lite_async, urn, skip_proprietary=True
    )
    if error is not None:
        return None
    return spec_items(parsed)


async def _parse_with_sdk(request: web.Request, urn: str) -> list[dict] | None:
    silence_miot_cloud()
    settings: Settings = request.app["settings"]
    parser = request.app.get("spec_parser")
    if parser is None:
        from miot.const import SYSTEM_LANGUAGE_DEFAULT
        from miot.spec import MIoTSpecParser
        from miot.storage import MIoTStorage

        loop = asyncio.get_running_loop()
        storage = MIoTStorage(settings.state_dir, loop)
        parser = MIoTSpecParser(storage, SYSTEM_LANGUAGE_DEFAULT, loop)
        request.app["spec_parser"] = parser
    try:
        parsed = await parser.parse_lite_async(urn, skip_proprietary=True)
    except Exception:
        app_log("spec", "cloud_failed")
        return None
    return spec_items(parsed)


async def device_detail(request: web.Request) -> web.Response:
    client, error = await _prepare(request)
    if error is not None:
        return error
    did = request.match_info.get("did", "")
    home, error = await _load_home(client, request.app["settings"])
    if error is not None:
        return error
    rows, raw_devices, error = await _load_devices(client, home)
    if error is not None:
        return error
    device, error = _resolve_device(rows, did, None)
    if error is not None:
        return error
    raw = _find_raw(raw_devices, device["did"]) if isinstance(raw_devices, dict) else None
    urn = _text(_field(raw, "urn")) if raw is not None else ""
    if urn == "":
        real = (
            type(client).__module__ == "miot.cloud"
            and type(client).__name__ == "MIoTHttpClient"
        )
        if real:
            app_log("spec", "spec_unavailable")
            return json_error(502, "spec_unavailable", "spec unavailable")
        return json_ok({"did": device["did"], "items": []})
    items = await _spec_for(request, client, urn)
    if items is None:
        return json_error(502, "spec_unavailable", "spec unavailable")
    return json_ok({"did": device["did"], "items": items})


def _find_raw(devices: dict, did: str):
    for device in devices.values():
        if _identifier(_field(device, "did")) == did:
            return device
        subs = _field(device, "sub_devices") or {}
        if not isinstance(subs, dict):
            continue
        for sub in subs.values():
            if _identifier(_field(sub, "did")) == did:
                return sub
    return None


async def get_props(request: web.Request) -> web.Response:
    client, error = await _prepare(request)
    if error is not None:
        return error
    siid = _query_int(request.query.get("siid"))
    piid = _query_int(request.query.get("piid"))
    if siid is None or piid is None:
        return json_error(400, "bad_request", "bad request")
    did = request.query.get("did")
    name = request.query.get("name")
    if did is not None and did == "":
        did = None
    home, error = await _load_home(client, request.app["settings"])
    if error is not None:
        return error
    rows, _raw, error = await _load_devices(client, home)
    if error is not None:
        return error
    device, error = _resolve_device(rows, did, name)
    if error is not None:
        return error
    from miot.types import MIoTGetPropertyParam

    param = MIoTGetPropertyParam(did=device["did"], siid=siid, piid=piid)
    results, error = await _invoke("get_props", client.get_props_async, [param])
    if error is not None:
        return error
    if not isinstance(results, list) or len(results) != 1:
        app_log("get_props", "prop_failed")
        return json_error(502, "prop_failed", "property failed")
    item = _result_mapping(results[0])
    if item is None or not _code_ok(item.get("code")) or "value" not in item:
        app_log("get_props", "prop_failed")
        return json_error(502, "prop_failed", "property failed")
    if not _ids_agree(
        item, {"did": device["did"], "siid": siid, "piid": piid}, required=True
    ):
        app_log("get_props", "prop_failed")
        return json_error(502, "prop_failed", "property failed")
    return json_ok(
        {
            "did": device["did"],
            "siid": siid,
            "piid": piid,
            "value": item["value"],
        }
    )


async def put_props(request: web.Request) -> web.Response:
    client, error = await _prepare(request)
    if error is not None:
        return error
    try:
        body = await request.json()
    except Exception:
        return json_error(400, "bad_request", "bad request")
    did, name, error = _body_target(body)
    if error is not None:
        return error
    siid = _as_int(body.get("siid"))
    piid = _as_int(body.get("piid"))
    if siid is None or piid is None or "value" not in body:
        return json_error(400, "bad_request", "bad request")
    home, error = await _load_home(client, request.app["settings"])
    if error is not None:
        return error
    rows, _raw, error = await _load_devices(client, home)
    if error is not None:
        return error
    device, error = _resolve_device(rows, did, name)
    if error is not None:
        return error
    if _denied(device["model"], request.app["settings"].deny_models):
        app_log("set_prop", "denied")
        return json_error(403, "denied", "denied")
    from miot.types import MIoTSetPropertyParam

    param = MIoTSetPropertyParam(
        did=device["did"], siid=siid, piid=piid, value=body["value"]
    )
    result, error = await _invoke("set_prop", client.set_prop_async, param)
    if error is not None:
        return error
    mapped = _result_mapping(result)
    if mapped is None or not _code_ok(mapped.get("code")):
        app_log("set_prop", "prop_failed")
        return json_error(502, "prop_failed", "property failed")
    if not _ids_agree(
        mapped, {"did": device["did"], "siid": siid, "piid": piid}, required=False
    ):
        app_log("set_prop", "prop_failed")
        return json_error(502, "prop_failed", "property failed")
    return json_ok(
        {"did": device["did"], "siid": siid, "piid": piid, "code": 0}
    )


async def post_action(request: web.Request) -> web.Response:
    client, error = await _prepare(request)
    if error is not None:
        return error
    try:
        body = await request.json()
    except Exception:
        return json_error(400, "bad_request", "bad request")
    did, name, error = _body_target(body)
    if error is not None:
        return error
    siid = _as_int(body.get("siid"))
    aiid = _as_int(body.get("aiid"))
    if siid is None or aiid is None:
        return json_error(400, "bad_request", "bad request")
    if "in" in body:
        incoming = body.get("in")
        if not isinstance(incoming, list):
            return json_error(400, "bad_request", "bad request")
    else:
        incoming = []
    home, error = await _load_home(client, request.app["settings"])
    if error is not None:
        return error
    rows, _raw, error = await _load_devices(client, home)
    if error is not None:
        return error
    device, error = _resolve_device(rows, did, name)
    if error is not None:
        return error
    if _denied(device["model"], request.app["settings"].deny_models):
        app_log("action", "denied")
        return json_error(403, "denied", "denied")
    from miot.types import MIoTActionParam

    param = MIoTActionParam(did=device["did"], siid=siid, aiid=aiid, in_=incoming)
    result, error = await _invoke("action", client.action_async, param)
    if error is not None:
        return error
    mapped = _result_mapping(result)
    if mapped is None or not _code_ok(mapped.get("code")):
        app_log("action", "action_failed")
        return json_error(502, "action_failed", "action failed")
    if not _ids_agree(
        mapped, {"did": device["did"], "siid": siid, "aiid": aiid}, required=False
    ):
        app_log("action", "action_failed")
        return json_error(502, "action_failed", "action failed")
    out = _action_out(mapped.get("out"))
    if out is None:
        app_log("action", "action_failed")
        return json_error(502, "action_failed", "action failed")
    return json_ok(
        {
            "did": device["did"],
            "siid": siid,
            "aiid": aiid,
            "code": 0,
            "out": out,
        }
    )


async def list_scenes(request: web.Request) -> web.Response:
    client, error = await _prepare(request)
    if error is not None:
        return error
    home, error = await _load_home(client, request.app["settings"])
    if error is not None:
        return error
    scenes, _originals, error = await _load_scenes(client, home)
    if error is not None:
        return error
    name = request.query.get("name")
    if name is not None and name.strip() != "":
        scenes = match_candidates(name, scenes)
    return json_ok({"scenes": [_public_scene(scene) for scene in scenes]})


async def run_scene(request: web.Request) -> web.Response:
    client, error = await _prepare(request)
    if error is not None:
        return error
    try:
        body = await request.json()
    except Exception:
        return json_error(400, "bad_request", "bad request")
    if not isinstance(body, dict):
        return json_error(400, "bad_request", "bad request")
    scene_id = body.get("scene_id")
    name = body.get("name")
    scene_text = scene_id if isinstance(scene_id, str) and scene_id != "" else None
    if scene_id is not None and scene_text is None:
        scene_text = _identifier(scene_id)
    name_text = name if isinstance(name, str) and name.strip() != "" else None
    if scene_text is None and name_text is None:
        return json_error(400, "bad_request", "bad request")
    home, error = await _load_home(client, request.app["settings"])
    if error is not None:
        return error
    scenes, originals, error = await _load_scenes(client, home)
    if error is not None:
        return error
    if scene_text is not None:
        chosen = next((scene for scene in scenes if scene["scene_id"] == scene_text), None)
        if chosen is None:
            app_log("run_scene", "not_found")
            return json_error(404, "not_found", "not found")
    else:
        found = match_candidates(name_text or "", scenes)
        if len(found) == 0:
            app_log("run_scene", "not_found")
            return json_error(404, "not_found", "not found")
        if len(found) > 1:
            app_log("run_scene", "ambiguous")
            return json_error(
                409,
                "ambiguous",
                "ambiguous",
                [_scene_candidate(scene) for scene in found],
            )
        chosen = found[0]
    target = originals.get(chosen["scene_id"])
    if target is None:
        app_log("run_scene", "not_found")
        return json_error(404, "not_found", "not found")
    result, error = await _invoke("run_scene", client.run_manual_scene_async, target)
    if error is not None:
        return error
    if result is not True:
        app_log("run_scene", "scene_failed")
        return json_error(502, "scene_failed", "scene failed")
    return json_ok({"ok": True})


@web.middleware
async def access_middleware(request: web.Request, handler):
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        _ACCESS.info("%s %s %s", request.method, request.path, exc.status)
        raise
    except Exception:
        app_log("request", "internal")
        response = json_error(500, "internal", "internal")
    _ACCESS.info("%s %s %s", request.method, request.path, response.status)
    return response


@web.middleware
async def auth_middleware(request: web.Request, handler):
    settings: Settings = request.app["settings"]
    header = request.headers.get("Authorization")
    if not is_authorized(header, settings.token):
        return json_error(
            401,
            "unauthorized",
            "unauthorized",
            headers={"WWW-Authenticate": WWW_AUTHENTICATE},
        )
    return await handler(request)


def create_app(settings: Settings, client) -> web.Application:
    """Build the app. Tests bind it themselves; serve does not relax the port."""
    silence_miot_cloud()
    app = web.Application(middlewares=[access_middleware, auth_middleware])
    app["settings"] = settings
    app["client"] = client
    app["runtime"] = {"refresh_ok": initial_refresh_ok(settings.state_dir)}
    app.router.add_get("/health", health, allow_head=False)
    app.router.add_get("/api/status", status, allow_head=False)
    app.router.add_get("/api/devices", list_devices, allow_head=False)
    app.router.add_get("/api/devices/{did}", device_detail, allow_head=False)
    app.router.add_get("/api/props", get_props, allow_head=False)
    app.router.add_put("/api/props", put_props)
    app.router.add_post("/api/actions", post_action)
    app.router.add_get("/api/scenes", list_scenes, allow_head=False)
    app.router.add_post("/api/scenes/run", run_scene)
    return app
