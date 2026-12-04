"""OIDC status and the session gate. No Keycloak and no database."""

from __future__ import annotations

import asyncio
import importlib
import sys

from harness import SERVICE_TOKEN, configure_env, load_settings, running_app


def _load_oauth_sdk() -> None:
    """Import miloco-miot's cloud client before the harness can stub `miot`.

    `running_app` installs an empty `miot` package so device tests can build
    parameter objects without the SDK. That stub makes `miot.cloud` unimportable.
    Xiaomi begin has to call the real `MIoTOAuth2Client.gen_auth_url`.
    """
    current = sys.modules.get("miot")
    if current is not None and getattr(current, "__file__", None) is None:
        for name in list(sys.modules):
            if name == "miot" or name.startswith("miot."):
                del sys.modules[name]
    importlib.import_module("miot.cloud")


def test_oidc_status_is_public_and_off_without_config(tmp_path, monkeypatch):
    asyncio.run(_status(tmp_path, monkeypatch))


async def _status(tmp_path, monkeypatch) -> None:
    _load_oauth_sdk()
    for name in (
        "OIDC_ISSUER",
        "OIDC_CLIENT_ID",
        "OIDC_CLIENT_SECRET",
        "OIDC_REDIRECT_URI",
        "OIDC_AUDIENCE",
        "WEB_ORIGIN",
        "DATABASE_URL",
        "SMART_HOME_WEB_DIST",
    ):
        monkeypatch.delenv(name, raising=False)
    configure_env(monkeypatch, tmp_path / "state")
    settings = load_settings()
    async with running_app(settings, object()) as http:
        status, raw, _headers = await http.request("GET", "/api/auth/oidc/status")
        assert status == 200
        assert '"enabled": false' in raw or '"enabled":false' in raw
        status, _raw, _headers = await http.request("GET", "/api/me")
        assert status == 401
        status, raw, headers = await http.request("GET", "/")
        assert status == 200
        assert headers["Content-Type"].startswith("text/html")
        assert "这里只看状态" in raw
        status, _raw, _headers = await http.request(
            "POST",
            "/api/xiaomi/begin",
            headers={"Authorization": f"Bearer {SERVICE_TOKEN}"},
        )
        assert status == 200
        assert "http" in _raw
