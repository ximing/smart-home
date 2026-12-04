"""Name matching: strip, casefold, substring of name or room. Empty query misses."""

from __future__ import annotations

import asyncio
import json

from harness import (
    DEVICE_TOKEN,
    SERVICE_TOKEN,
    FakeCloud,
    assert_no_secrets,
    bearer,
    configure_env,
    Record,
    device,
    home,
    load_settings,
    param_attr,
    running_app,
    write_oauth,
)
from smarthome.names import match_candidates, matches_name_or_room, text_contains


def test_matcher_strips_casefolds_and_rejects_empty_query():
    assert text_contains("  Floor Lamp  ", "floor lamp")
    assert text_contains("SS", "Straße Lamp")
    assert text_contains("oor", "Floor Lamp")
    assert matches_name_or_room("south hall", "sensor", "South Hall")
    assert not text_contains("", "lamp")
    assert not text_contains("   ", "lamp")
    assert not text_contains("lamp", None)
    rows = [
        {"name": "Straße Lamp", "room": "客厅"},
        {"name": "sensor", "room": "South Hall"},
        {"name": "sensor", "room": "South Hallway"},
    ]
    assert [row["name"] for row in match_candidates("  ss ", rows)] == ["Straße Lamp"]
    assert [row["room"] for row in match_candidates("south hall", rows)] == [
        "South Hall",
        "South Hallway",
    ]
    assert match_candidates("", rows) == []
    assert match_candidates("   ", rows) == []
    assert match_candidates("missing", rows) == []


def test_unique_name_writes_once_and_ambiguous_name_does_not(tmp_path, monkeypatch):
    asyncio.run(_unique_and_ambiguous(tmp_path, monkeypatch))


async def _unique_and_ambiguous(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    fake.homes = {settings.home_id: home()}
    lamp = device(did="lamp-1", name="Floor Lamp", room_name="书房", token=DEVICE_TOKEN)
    other = device(did="vent-1", name="新风", room_name="次卧", token=DEVICE_TOKEN)
    fake.devices = {lamp.did: lamp, other.did: other}

    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "  floor lamp ", "siid": 2, "piid": 1, "value": 26},
        )
        assert status == 200
        body = json.loads(raw)
        assert body["did"] == "lamp-1"
        assert body["siid"] == 2
        assert body["piid"] == 1
        assert body["code"] == 0
        assert fake.calls["set_prop_async"] == 1
        call = next(item for item in fake.invocations if item["method"] == "set_prop_async")
        assert param_attr(call, "did") == "lamp-1"
        assert param_attr(call, "siid") == 2
        assert param_attr(call, "piid") == 1
        assert param_attr(call, "value") == 26
        assert_no_secrets(raw, [DEVICE_TOKEN, SERVICE_TOKEN])

        before = fake.calls["set_prop_async"]
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "灯", "siid": 2, "piid": 1, "value": 1},
        )
        # Neither device name contains 灯, so this is not the ambiguous pair.
        assert fake.calls["set_prop_async"] == before

    fake.calls["set_prop_async"] = 0
    belt = device(did="belt-1", name="灯带", room_name="客厅", token=DEVICE_TOKEN)
    desk = device(did="desk-1", name="台灯", room_name="书房", token=DEVICE_TOKEN)
    fake.devices = {belt.did: belt, desk.did: desk}
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "灯", "siid": 2, "piid": 1, "value": True},
        )
        assert status == 409
        body = json.loads(raw)
        assert body["error"]["code"] == "ambiguous"
        dids = {item["did"] for item in body["error"]["candidates"]}
        assert dids == {"belt-1", "desk-1"}
        for candidate in body["error"]["candidates"]:
            assert set(candidate) == {"did", "name", "room"}
        assert fake.calls["set_prop_async"] == 0
        assert_no_secrets(raw, [DEVICE_TOKEN, SERVICE_TOKEN])


def test_room_substring_casefold_and_empty_query(tmp_path, monkeypatch):
    asyncio.run(_room_and_empty(tmp_path, monkeypatch))


async def _room_and_empty(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    fake.homes = {settings.home_id: home()}
    sensor = device(did="sensor-1", name="pm25", room_name="South Hall", token=DEVICE_TOKEN)
    fake.devices = {sensor.did: sensor}

    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "  SOUTH hall ", "siid": 3, "piid": 4, "value": 1},
        )
        assert status == 200
        assert json.loads(raw)["did"] == "sensor-1"
        assert fake.calls["set_prop_async"] == 1
        call = next(item for item in fake.invocations if item["method"] == "set_prop_async")
        assert param_attr(call, "did") == "sensor-1"
        assert param_attr(call, "value") == 1

        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "   ", "siid": 3, "piid": 4, "value": 1},
        )
        assert status in {400, 404}
        body = json.loads(raw)
        assert body["error"]["code"] in {"bad_request", "not_found"}
        assert fake.calls["set_prop_async"] == 1

        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "zzzz", "siid": 3, "piid": 4, "value": 1},
        )
        assert status == 404
        assert json.loads(raw)["error"]["code"] == "not_found"
        assert fake.calls["set_prop_async"] == 1

    hall = device(did="hall-1", name="alpha", room_name="South Hall", token=DEVICE_TOKEN)
    way = device(did="way-1", name="beta", room_name="South Hallway", token=DEVICE_TOKEN)
    fake.devices = {hall.did: hall, way.did: way}
    fake.calls["set_prop_async"] = 0
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "south hall", "siid": 1, "piid": 1, "value": 0},
        )
        assert status == 409
        body = json.loads(raw)
        assert body["error"]["code"] == "ambiguous"
        assert {item["did"] for item in body["error"]["candidates"]} == {"hall-1", "way-1"}
        assert fake.calls["set_prop_async"] == 0


def test_casefold_street_name_writes_the_one_match(tmp_path, monkeypatch):
    asyncio.run(_casefold_write(tmp_path, monkeypatch))


async def _casefold_write(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    fake.homes = {settings.home_id: home()}
    lamp = device(did="ss-1", name="Straße Lamp", room_name="走廊", token=DEVICE_TOKEN)
    fake.devices = {lamp.did: lamp}
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "SS", "siid": 2, "piid": 1, "value": 7},
        )
        assert status == 200
        assert json.loads(raw)["did"] == "ss-1"
        assert fake.calls["set_prop_async"] == 1


def test_did_skips_name_match_and_unknown_did_is_forbidden(tmp_path, monkeypatch):
    asyncio.run(_did_paths(tmp_path, monkeypatch))


async def _did_paths(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    fake.homes = {settings.home_id: home()}
    one = device(did="one", name="灯带", room_name="客厅")
    two = device(did="two", name="台灯", room_name="客厅")
    fake.devices = {one.did: one, two.did: two}
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"did": "two", "siid": 2, "piid": 1, "value": 3},
        )
        assert status == 200
        assert json.loads(raw)["did"] == "two"
        assert fake.calls["set_prop_async"] == 1
        call = next(item for item in fake.invocations if item["method"] == "set_prop_async")
        assert param_attr(call, "did") == "two"

        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"did": "missing", "siid": 2, "piid": 1, "value": 3},
        )
        assert status == 403
        assert json.loads(raw)["error"]["code"] == "home_mismatch"
        assert fake.calls["set_prop_async"] == 1


def test_denied_model_skips_write_but_stays_readable(tmp_path, monkeypatch):
    asyncio.run(_denied(tmp_path, monkeypatch))


async def _denied(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state, SMART_HOME_DENY_MODELS="camera.,lock.")
    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    fake.homes = {settings.home_id: home()}
    camera = device(did="cam-1", name="门口", room_name="玄关", model="camera.indoor.v1")
    lamp = device(did="lamp-1", name="阅读灯", room_name="书房", model="light.demo.v1")
    fake.devices = {camera.did: camera, lamp.did: lamp}
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "GET", "/api/devices", headers=bearer(SERVICE_TOKEN)
        )
        assert status == 200
        dids = {item["did"] for item in json.loads(raw)["devices"]}
        assert "cam-1" in dids
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"did": "cam-1", "siid": 2, "piid": 1, "value": False},
        )
        assert status == 403
        assert json.loads(raw)["error"]["code"] == "denied"
        assert fake.calls["set_prop_async"] == 0
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"did": "lamp-1", "siid": 2, "piid": 1, "value": True},
        )
        assert status == 200
        assert fake.calls["set_prop_async"] == 1


def test_missing_home_does_not_write(tmp_path, monkeypatch):
    asyncio.run(_missing_home(tmp_path, monkeypatch))


async def _missing_home(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    fake.homes = {"other-home": home(home_id="other-home", home_name="别处")}
    fake.devices = {"lamp-1": device(did="lamp-1", name="灯")}
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "PUT",
            "/api/props",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "灯", "siid": 2, "piid": 1, "value": 1},
        )
        assert status == 409
        assert json.loads(raw)["error"]["code"] == "home_not_found"
        assert fake.calls["set_prop_async"] == 0


def test_scene_run_unique_ambiguous_and_false(tmp_path, monkeypatch):
    asyncio.run(_scenes(tmp_path, monkeypatch))


async def _scenes(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    selected = home()
    fake.homes = {settings.home_id: selected}
    leave = Record(
        scene_id="leave-1",
        scene_name="Good Night",
        room_id="r1",
        room_name="主卧",
    )
    fake.scenes = {"leave-1": leave}
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "POST",
            "/api/scenes/run",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "  good night "},
        )
        assert status == 200
        assert json.loads(raw) == {"ok": True}
        assert fake.calls["run_manual_scene_async"] == 1
        call = next(
            item for item in fake.invocations if item["method"] == "run_manual_scene_async"
        )
        assert call["args"][0] is leave

        status, raw, _headers = await http.request(
            "POST",
            "/api/scenes/run",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "   "},
        )
        assert status in {400, 404}
        assert fake.calls["run_manual_scene_async"] == 1

    home_mode = Record(scene_id="home-1", scene_name="回家模式", room_id="r1")
    home_light = Record(scene_id="home-2", scene_name="回家灯光", room_id="r2")
    fake.scenes = {"home-1": home_mode, "home-2": home_light}
    fake.calls["run_manual_scene_async"] = 0
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "POST",
            "/api/scenes/run",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "回家"},
        )
        assert status == 409
        body = json.loads(raw)
        assert body["error"]["code"] == "ambiguous"
        assert {item["scene_id"] for item in body["error"]["candidates"]} == {
            "home-1",
            "home-2",
        }
        for candidate in body["error"]["candidates"]:
            assert set(candidate) == {"scene_id", "name", "room"}
        assert fake.calls["run_manual_scene_async"] == 0

        fake.scene_result = False
        fake.scenes = {"leave-1": leave}
        status, raw, _headers = await http.request(
            "POST",
            "/api/scenes/run",
            headers=bearer(SERVICE_TOKEN),
            json={"scene_id": "leave-1"},
        )
        assert status == 502
        body = json.loads(raw)
        assert body["error"]["code"] == "scene_failed"
        assert body.get("ok") is not True
        assert fake.calls["run_manual_scene_async"] == 1
