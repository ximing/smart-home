"""Read-only status page and named caller tokens."""

from __future__ import annotations

import asyncio
import json
import os

from harness import (
    CHILD_TOKEN,
    DEVICE_TOKEN,
    ERROR_TOKEN,
    LEAKY_SSID,
    OAUTH_ACCESS,
    SERVICE_TOKEN,
    FakeCloud,
    Record,
    assert_no_secrets,
    bearer,
    capture_logs,
    configure_env,
    device,
    home,
    invocations,
    load_settings,
    running_app,
    write_oauth,
)

CANARIES = [
    DEVICE_TOKEN,
    CHILD_TOKEN,
    OAUTH_ACCESS,
    ERROR_TOKEN,
    SERVICE_TOKEN,
    LEAKY_SSID,
]


def _house(fake: FakeCloud) -> None:
    vent = device(
        did="vent-1",
        name="新风",
        room_name="次卧",
        model="vent.demo",
        urn="",
        token=CHILD_TOKEN,
        sub_devices={},
    )
    parent = device(
        did="ac-1",
        name="大金空调",
        room_name="客厅",
        model="ac.demo",
        urn="urn:ac",
        token=DEVICE_TOKEN,
        sub_devices={"vent-1": vent},
    )
    fake.homes = {parent.home_id: home()}
    fake.devices = {parent.did: parent}
    fake.scenes = {
        "scene-1": Record(scene_id="scene-1", scene_name="回家", room_id=None),
    }
    fake.spec = {
        "prop.0.2.1": Record(
            description="设定温度",
            format="float",
            readable=True,
            writeable=True,
            unit="celsius",
            value_range=None,
            value_list=None,
        ),
        "prop.0.2.2": Record(
            description="当前温度",
            format="float",
            readable=True,
            writeable=False,
            unit="celsius",
            value_range=None,
            value_list=None,
        ),
        "prop.0.2.3": Record(
            description="模式",
            format="uint8",
            readable=True,
            writeable=True,
            unit="none",
            value_range=None,
            value_list=[{"value": 2, "description": "制冷", "name": "cool"}],
        ),
        "prop.0.2.4": Record(
            description="内部",
            format="string",
            readable=False,
            writeable=False,
            unit="none",
            value_range=None,
            value_list=None,
        ),
        "action.0.3.1": Record(
            description="Boost",
            format=None,
            readable=False,
            writeable=False,
            unit=None,
            value_range=None,
            value_list=None,
            in_params=[],
        ),
    }
    fake.props_result = [
        {
            "did": "ac-1",
            "siid": 2,
            "piid": 1,
            "code": 0,
            "value": 26,
            "token": DEVICE_TOKEN,
            "message": ERROR_TOKEN,
        },
        {
            "did": "ac-1",
            "siid": 2,
            "piid": 2,
            "code": -1,
            "value": LEAKY_SSID,
            "token": DEVICE_TOKEN,
            "message": ERROR_TOKEN,
        },
        {
            "did": "ac-1",
            "siid": 2,
            "piid": 3,
            "code": 0,
            "value": 2,
            "token": OAUTH_ACCESS,
        },
        {
            "did": "ac-1",
            "siid": 2,
            "piid": 5,
            "code": 0,
            "value": {"token": DEVICE_TOKEN},
        },
    ]


def test_page_is_public_and_has_no_controls(tmp_path, monkeypatch):
    asyncio.run(_page(tmp_path, monkeypatch))


async def _page(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    settings = load_settings()
    fake = FakeCloud()
    async with running_app(settings, fake) as http:
        status, raw, headers = await http.request("GET", "/")
        assert status == 200
        assert headers["Content-Type"].startswith("text/html")
        assert "这里只看状态" in raw
        assert "/api/snapshot" in raw
        assert "/api/actions" not in raw
        assert "/api/scenes/run" not in raw
        assert "/api/props" not in raw
        assert_no_secrets(raw, CANARIES)
        status, raw, _headers = await http.request("POST", "/")
        assert status == 401
        status, raw, _headers = await http.request("GET", "/api/snapshot")
        assert status == 401
        assert fake.total() == 0
        status, _raw, _headers = await http.request("GET", "/favicon.ico")
        assert status == 204


def test_snapshot_reads_props_and_drops_secrets(tmp_path, monkeypatch):
    asyncio.run(_snapshot(tmp_path, monkeypatch))


async def _snapshot(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    settings = load_settings()
    fake = FakeCloud()
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "GET", "/api/snapshot", headers=bearer(SERVICE_TOKEN)
        )
        assert status == 200
        body = json.loads(raw)
        assert body["logged_in"] is False
        assert body["rooms"] == []
        assert body["scenes"] == []
        assert fake.total() == 0

    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    _house(fake)
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "GET", "/api/snapshot", headers=bearer(SERVICE_TOKEN)
        )
        assert status == 200
        assert_no_secrets(raw, CANARIES)
        body = json.loads(raw)
        assert body["logged_in"] is True
        assert body["refresh_ok"] is True
        assert body["home_name"] == "我的家"
        rooms = {room["room"]: room["devices"] for room in body["rooms"]}
        assert [item["name"] for item in rooms["客厅"]] == ["大金空调"]
        assert [item["name"] for item in rooms["次卧"]] == ["新风"]
        props = {item["piid"]: item for item in rooms["客厅"][0]["props"]}
        assert sorted(props) == [1, 3]
        assert props[1]["description"] == "设定温度"
        assert props[1]["value"] == 26
        assert props[3]["value"] == 2
        assert props[3]["value_list"][0]["description"] == "制冷"
        assert rooms["次卧"][0]["props"] == []
        assert body["scenes"] == [
            {"scene_id": "scene-1", "scene_name": "回家", "room": ""}
        ]
        parsed = invocations(fake, "parse_lite_async")
        assert len(parsed) == 1
        assert parsed[0]["kwargs"]["skip_proprietary"] is True
        calls = invocations(fake, "get_props_async")
        assert len(calls) == 1
        asked = sorted(item.piid for item in calls[0]["args"][0])
        assert asked == [1, 2, 3]
        assert all(item.did == "ac-1" for item in calls[0]["args"][0])


def test_named_keys_authorize_until_revoked(tmp_path, monkeypatch):
    asyncio.run(_keys(tmp_path, monkeypatch))


async def _keys(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    settings = load_settings()
    fake = FakeCloud()
    secrets = list(CANARIES)
    with capture_logs() as logs:
        async with running_app(settings, fake) as http:
            status, raw, _headers = await http.request(
                "POST",
                "/api/keys",
                headers=bearer(SERVICE_TOKEN),
                json={"name": "  笔记本  "},
            )
            assert status == 200
            created = json.loads(raw)
            token = created["token"]
            secrets.append(token)
            assert token.startswith("shk_")
            assert created["name"] == "笔记本"
            assert created["hint"] == token[-4:]
            assert_no_secrets(raw, CANARIES)

            status, raw, _headers = await http.request(
                "GET", "/api/keys", headers=bearer(SERVICE_TOKEN)
            )
            assert status == 200
            listed = json.loads(raw)
            assert listed["keys"][0]["id"] == "env"
            assert listed["keys"][0]["revocable"] is False
            assert listed["keys"][1]["id"] == created["id"]
            assert listed["keys"][1]["revocable"] is True
            assert "token" not in listed["keys"][1]
            assert_no_secrets(raw, secrets)

            stored = (state / "api_keys.json").read_text(encoding="utf-8")
            assert token not in stored
            assert token[:8] not in stored
            assert (state / "api_keys.json").stat().st_mode & 0o777 == 0o600

            status, raw, _headers = await http.request(
                "GET", "/api/status", headers=bearer(token)
            )
            assert status == 200
            assert json.loads(raw)["logged_in"] is False

            status, _raw, _headers = await http.request(
                "DELETE",
                "/api/keys/" + created["id"],
                headers=bearer(SERVICE_TOKEN),
            )
            assert status == 200
            status, _raw, _headers = await http.request(
                "GET", "/api/status", headers=bearer(token)
            )
            assert status == 401
            status, _raw, _headers = await http.request(
                "GET", "/api/status", headers=bearer(SERVICE_TOKEN)
            )
            assert status == 200
            status, _raw, _headers = await http.request(
                "DELETE", "/api/keys/env", headers=bearer(SERVICE_TOKEN)
            )
            assert status == 404
            status, raw, _headers = await http.request(
                "POST",
                "/api/keys",
                headers=bearer(SERVICE_TOKEN),
                json={"name": "bad\nname"},
            )
            assert status == 400
    assert_no_secrets("\n".join(logs), secrets)
    assert fake.total() == 0


def test_corrupt_or_full_key_file_is_refused(tmp_path, monkeypatch):
    asyncio.run(_corrupt_or_full(tmp_path, monkeypatch))


async def _corrupt_or_full(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    state.mkdir()
    configure_env(monkeypatch, state)
    settings = load_settings()
    fake = FakeCloud()
    rows = [
        {
            "id": f"{index:016x}",
            "name": "已有",
            "hint": "wxyz",
            "sha256": "ab" * 32,
            "created": 1,
        }
        for index in range(20)
    ]
    path = state / "api_keys.json"
    path.write_text(json.dumps({"keys": rows}), encoding="utf-8")
    async with running_app(settings, fake) as http:
        status, raw, _headers = await http.request(
            "POST",
            "/api/keys",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "再来一把"},
        )
        assert status == 409
        assert json.loads(raw)["error"]["code"] == "too_many"
        assert len(json.loads(path.read_text(encoding="utf-8"))["keys"]) == 20

        path.write_text("{", encoding="utf-8")
        status, raw, _headers = await http.request(
            "GET", "/api/keys", headers=bearer(SERVICE_TOKEN)
        )
        assert status == 200
        body = json.loads(raw)
        assert body["keys_unreadable"] is True
        assert [item["id"] for item in body["keys"]] == ["env"]
        status, raw, _headers = await http.request(
            "POST",
            "/api/keys",
            headers=bearer(SERVICE_TOKEN),
            json={"name": "笔记本"},
        )
        assert status == 500
        assert path.read_text(encoding="utf-8") == "{"
        assert_no_secrets(raw, CANARIES)
