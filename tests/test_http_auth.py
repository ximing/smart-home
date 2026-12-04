"""Bearer auth, health, and status. The fake cloud client stays idle without oauth."""

from __future__ import annotations

import asyncio
import json

from harness import (
    CLOUD_METHODS,
    HOME_ID,
    QUERY_SECRET,
    SERVICE_TOKEN,
    WRONG_TOKEN,
    FakeCloud,
    assert_no_secrets,
    capture_logs,
    configure_env,
    load_settings,
    running_app,
)


def _secrets() -> list[str]:
    return [SERVICE_TOKEN, WRONG_TOKEN, QUERY_SECRET]


def test_unauthorized_requests_are_401_and_logs_are_clean(tmp_path, monkeypatch):
    asyncio.run(_unauthorized(tmp_path, monkeypatch))


async def _unauthorized(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    state.mkdir()
    configure_env(monkeypatch, state)
    (state / "oauth.json.bak").write_text("BAKTOKEN-99-not-oauth\n", encoding="utf-8")
    settings = load_settings()
    fake = FakeCloud()
    secrets = _secrets() + ["BAKTOKEN-99-not-oauth"]
    cases = [
        ("no-header", None),
        ("empty-bearer", {"Authorization": "Bearer "}),
        ("wrong-bearer", {"Authorization": f"Bearer {WRONG_TOKEN}"}),
        ("wrong-scheme", {"Authorization": f"Basic {SERVICE_TOKEN}"}),
    ]
    with capture_logs() as logs:
        async with running_app(settings, fake) as http:
            assert http.host == "127.0.0.1"
            for name, headers in cases:
                status, raw, response_headers = await http.request(
                    "GET",
                    f"/health?access_token={QUERY_SECRET}",
                    headers=headers,
                )
                assert status == 401, name
                assert response_headers.get("WWW-Authenticate") == 'Bearer realm="smart-home"'
                assert_no_secrets(raw, secrets)
                assert QUERY_SECRET not in raw
    text = "\n".join(logs)
    assert "GET /health 401" in text
    assert "Authorization" not in text
    assert "authorization" not in text
    assert_no_secrets(text, secrets)
    for method in CLOUD_METHODS:
        assert fake.calls[method] == 0


def test_health_and_status_with_bearer_and_no_oauth(tmp_path, monkeypatch):
    asyncio.run(_health_and_status(tmp_path, monkeypatch))


async def _health_and_status(tmp_path, monkeypatch) -> None:
    state = tmp_path / "state"
    state.mkdir()
    configure_env(monkeypatch, state)
    (state / "oauth.json.bak").write_text(SERVICE_TOKEN + "\n", encoding="utf-8")
    settings = load_settings()
    fake = FakeCloud()
    secrets = [SERVICE_TOKEN]
    with capture_logs() as logs:
        async with running_app(settings, fake) as http:
            status, raw, _headers = await http.request(
                "GET", "/health", headers={"Authorization": f"Bearer {SERVICE_TOKEN}"}
            )
            assert status == 200
            assert json.loads(raw) == {"ok": True}
            status, raw, _headers = await http.request(
                "GET", "/api/status", headers={"Authorization": f"Bearer {SERVICE_TOKEN}"}
            )
            assert status == 200
            body = json.loads(raw)
            assert body["logged_in"] is False
            assert body["home_id"] == HOME_ID
            assert isinstance(body["refresh_ok"], bool)
            assert_no_secrets(raw, secrets)
            for method in CLOUD_METHODS:
                assert fake.calls[method] == 0, method
    text = "\n".join(logs)
    assert "GET /health 200" in text
    assert "GET /api/status 200" in text
    assert "Authorization" not in text
    assert_no_secrets(text, secrets)
