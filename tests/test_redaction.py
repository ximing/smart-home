"""Device tokens, oauth tokens, and cloud error text stay out of responses and logs."""

from __future__ import annotations

import asyncio
import json

from harness import (
    CHILD_TOKEN,
    DEVICE_TOKEN,
    ERROR_TOKEN,
    LEAKY_BSSID,
    LEAKY_IP,
    LEAKY_SSID,
    MALFORMED_TOKEN,
    OAUTH_ACCESS,
    OAUTH_REFRESH,
    RAW_TOKEN,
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
    run_serve,
    write_oauth,
)

CANARIES = [
    DEVICE_TOKEN,
    CHILD_TOKEN,
    MALFORMED_TOKEN,
    RAW_TOKEN,
    OAUTH_ACCESS,
    OAUTH_REFRESH,
    ERROR_TOKEN,
    SERVICE_TOKEN,
    LEAKY_IP,
    LEAKY_SSID,
    LEAKY_BSSID,
]


def _seed(fake: FakeCloud, settings) -> Record:
    child = device(
        did="vent-1",
        name="新风",
        room_name="次卧",
        model="vent.demo",
        urn="urn:vent",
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
        sub_devices={"vent-1": child},
    )
    raw = {
        "did": "raw-1",
        "name": "原始设备",
        "room_name": "书房",
        "model": "raw.model",
        "online": True,
        "home_id": settings.home_id,
        "urn": "urn:raw",
        "token": RAW_TOKEN,
        "local_ip": LEAKY_IP,
        "ssid": LEAKY_SSID,
        "bssid": LEAKY_BSSID,
        "sub_devices": RAW_TOKEN,
    }
    nameless = {
        "token": MALFORMED_TOKEN,
        "name": "没有 did",
        "local_ip": LEAKY_IP,
        "sub_devices": {},
    }
    other = device(
        did="belt-1",
        name="灯带",
        room_name="客厅",
        token=DEVICE_TOKEN,
        sub_devices={},
    )
    desk = device(
        did="desk-1",
        name="台灯",
        room_name="书房",
        token=DEVICE_TOKEN,
        sub_devices={},
    )
    fake.homes = {settings.home_id: home()}
    fake.devices = {
        parent.did: parent,
        "raw-1": raw,
        "nameless": nameless,
        other.did: other,
        desk.did: desk,
    }
    fake.spec = {
        "prop.0.2.1": Record(
            description="Target Temperature",
            format="float",
            readable=True,
            writeable=True,
            unit="celsius",
            value_range=None,
            value_list=None,
        ),
        "prop.0.2.2": Record(
            description="Current Temperature",
            format="float",
            readable=True,
            writeable=False,
            unit="celsius",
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
            in_params=[{"name": "level", "format": "uint8"}],
        ),
    }
    return parent


def test_list_detail_and_candidates_drop_secrets(tmp_path, monkeypatch):
    asyncio.run(_surfaces(tmp_path, monkeypatch))


async def _surfaces(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    parent = _seed(fake, settings)
    headers = bearer(SERVICE_TOKEN)
    with capture_logs() as logs:
        async with running_app(settings, fake) as http:
            status, raw, _headers = await http.request("GET", "/api/devices", headers=headers)
            assert status == 200
            body = json.loads(raw)
            assert set(body) == {"devices"}
            by_id = {item["did"]: item for item in body["devices"]}
            assert "ac-1" in by_id
            assert "vent-1" in by_id
            assert "raw-1" in by_id
            assert all(set(item) == {"did", "name", "room", "model", "online"} for item in body["devices"])
            assert by_id["ac-1"]["room"] == "客厅"
            assert by_id["ac-1"]["online"] is True
            assert by_id["vent-1"]["name"] == "新风"
            assert_no_secrets(raw, CANARIES)
            device_calls = invocations(fake, "get_devices_async")
            assert device_calls
            assert device_calls[0]["kwargs"]["home_infos"][0].home_id == settings.home_id

            status, raw, _headers = await http.request(
                "GET", "/api/devices/ac-1", headers=headers
            )
            assert status == 200
            detail = json.loads(raw)
            assert detail["did"] == "ac-1"
            flags = [item.get("writable") for item in detail["items"]]
            assert True in flags
            assert False in flags
            assert "writeable" not in raw
            assert_no_secrets(raw, CANARIES)
            parsed = invocations(fake, "parse_lite_async")
            assert parsed
            assert parsed[0]["args"][0] == parent.urn
            assert parsed[0]["kwargs"]["skip_proprietary"] is True

            status, raw, _headers = await http.request(
                "PUT",
                "/api/props",
                headers=headers,
                json={"name": "灯", "siid": 2, "piid": 1, "value": 1},
            )
            assert status == 409
            ambiguous = json.loads(raw)
            assert ambiguous["error"]["code"] == "ambiguous"
            assert {item["did"] for item in ambiguous["error"]["candidates"]} == {
                "belt-1",
                "desk-1",
            }
            assert fake.calls["set_prop_async"] == 0
            assert_no_secrets(raw, CANARIES)
    assert_no_secrets("\n".join(logs), CANARIES)


def test_oauth_failure_and_cloud_exception_are_scrubbed(tmp_path, monkeypatch):
    asyncio.run(_oauth_and_exception(tmp_path, monkeypatch))


async def _oauth_and_exception(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    write_oauth(state, expires_ts=1)
    settings = load_settings()
    fake = FakeCloud()
    _seed(fake, settings)
    fake.refresh_error = RuntimeError(f"refresh failed access={OAUTH_ACCESS}")
    headers = bearer(SERVICE_TOKEN)
    secrets = CANARIES
    with capture_logs() as logs:
        async with running_app(settings, fake) as http:
            status, raw, _headers = await http.request("GET", "/api/status", headers=headers)
            assert status == 200
            body = json.loads(raw)
            assert body["logged_in"] is True
            assert body["refresh_ok"] is False
            assert_no_secrets(raw, secrets)

            status, raw, _headers = await http.request(
                "PUT",
                "/api/props",
                headers=headers,
                json={"did": "ac-1", "siid": 2, "piid": 1, "value": 1},
            )
            assert status == 503
            assert json.loads(raw)["error"]["code"] == "refresh_failed"
            assert fake.calls["set_prop_async"] == 0
            assert_no_secrets(raw, secrets)
    assert_no_secrets("\n".join(logs), secrets)

    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    _seed(fake, settings)
    fake.devices_error = RuntimeError(
        f"malformed device token={DEVICE_TOKEN} oauth={OAUTH_ACCESS} raw={RAW_TOKEN}"
    )
    with capture_logs() as logs:
        async with running_app(settings, fake) as http:
            status, raw, _headers = await http.request("GET", "/api/devices", headers=headers)
            assert status == 503
            assert DEVICE_TOKEN not in raw
            assert OAUTH_ACCESS not in raw
            assert RAW_TOKEN[:8] not in raw
            assert_no_secrets(raw, secrets)
    assert_no_secrets("\n".join(logs), secrets)


def test_cloud_error_payload_is_not_copied(tmp_path, monkeypatch):
    asyncio.run(_error_payload(tmp_path, monkeypatch))


async def _error_payload(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    configure_env(monkeypatch, state)
    write_oauth(state)
    settings = load_settings()
    fake = FakeCloud()
    _seed(fake, settings)
    fake.set_prop_result = {
        "did": "ac-1",
        "siid": 2,
        "piid": 1,
        "code": -7,
        "message": f"cloud said {ERROR_TOKEN}",
        "token": ERROR_TOKEN,
    }
    fake.props_result = [
        {
            "did": "ac-1",
            "siid": 2,
            "piid": 1,
            "code": -1,
            "message": ERROR_TOKEN,
            "token": DEVICE_TOKEN,
            "value": LEAKY_SSID,
        }
    ]
    fake.action_result = {
        "did": "ac-1",
        "siid": 3,
        "aiid": 1,
        "code": 0,
        "out": [{"piid": None, "value": "boost"}],
        "token": DEVICE_TOKEN,
        "message": OAUTH_ACCESS,
    }
    headers = bearer(SERVICE_TOKEN)
    with capture_logs() as logs:
        async with running_app(settings, fake) as http:
            status, raw, _headers = await http.request(
                "PUT",
                "/api/props",
                headers=headers,
                json={"did": "ac-1", "siid": 2, "piid": 1, "value": 26},
            )
            assert status >= 400
            body = json.loads(raw)
            assert body.get("ok") is not True
            assert body.get("code") != 0
            assert fake.calls["set_prop_async"] == 1
            assert_no_secrets(raw, CANARIES)

            fake.set_prop_error = RuntimeError(f"sdk exception {ERROR_TOKEN} {OAUTH_REFRESH}")
            status, raw, _headers = await http.request(
                "PUT",
                "/api/props",
                headers=headers,
                json={"did": "ac-1", "siid": 2, "piid": 1, "value": 26},
            )
            assert status >= 400
            assert fake.calls["set_prop_async"] == 2
            assert_no_secrets(raw, CANARIES)

            status, raw, _headers = await http.request(
                "GET",
                "/api/props?did=ac-1&siid=2&piid=1",
                headers=headers,
            )
            assert status >= 400
            assert fake.calls["get_props_async"] == 1
            assert_no_secrets(raw, CANARIES)

            status, raw, _headers = await http.request(
                "POST",
                "/api/actions",
                headers=headers,
                json={
                    "did": "ac-1",
                    "siid": 3,
                    "aiid": 1,
                    "in": [{"piid": None, "value": "x"}],
                },
            )
            assert status == 200
            body = json.loads(raw)
            assert body["code"] == 0
            assert body["out"][0]["piid"] is None
            assert body["out"][0]["value"] == "boost"
            assert set(body) <= {"did", "siid", "aiid", "code", "out"}
            action_call = invocations(fake, "action_async")[-1]
            sent = action_call["args"][0].in_
            assert sent[0]["piid"] is None
            assert_no_secrets(raw, CANARIES)
    assert_no_secrets("\n".join(logs), CANARIES)


def test_cli_output_hides_oauth_and_service_tokens(tmp_path):
    state = tmp_path / "state"
    write_oauth(state)
    result = run_serve(
        tmp_path,
        ["serve", "--host", "10.2.3.4", "--port", "8301"],
        SMART_HOME_TOKEN=SERVICE_TOKEN,
        SMART_HOME_HOME_ID="home-1001",
        SMART_HOME_STATE_DIR=str(state),
    )
    assert result.returncode == 1
    blob = result.stdout + result.stderr
    assert_no_secrets(blob, CANARIES)
    assert result.binds.strip() == ""
    assert result.connects.strip() == ""
