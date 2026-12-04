"""smart-home login, homes, and serve."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from urllib.parse import parse_qs, urlsplit

from aiohttp import web

from smarthome.config import (
    REQUIRED_BIND,
    REQUIRED_PORT,
    Settings,
    load_settings,
    serve_config_errors,
)
from smarthome.http_api import _home_pair, create_app, iter_homes
from smarthome.miot_session import (
    app_log,
    ensure_state_dir,
    load_or_create_uuid,
    logged_in,
    open_http_client,
    open_oauth_client,
    read_oauth,
    refresh_if_needed,
    save_oauth,
    silence_miot_cloud,
)


def _configure_logging() -> None:
    silence_miot_cloud()
    formatter = logging.Formatter("%(message)s")
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(formatter)
    for name in ("smarthome", "smarthome.access"):
        logger = logging.getLogger(name)
        logger.setLevel(logging.INFO)
        logger.propagate = False
        if not any(isinstance(item, logging.StreamHandler) for item in logger.handlers):
            logger.addHandler(handler)
    root = logging.getLogger()
    if not root.handlers:
        root.addHandler(logging.NullHandler())


def _fail(code: str) -> int:
    print(code, file=sys.stderr)
    return 1


def _parse_redirect(url: str) -> tuple[str, str] | None:
    parsed = urlsplit(url.strip())
    query = parse_qs(parsed.query, keep_blank_values=False)
    code_values = query.get("code") or []
    state_values = query.get("state") or []
    if len(code_values) != 1 or len(state_values) != 1:
        return None
    code = code_values[0]
    state = state_values[0]
    if not isinstance(code, str) or code == "":
        return None
    if not isinstance(state, str) or state == "":
        return None
    return code, state


def _print_home_line(home_id: str, home_name: str) -> None:
    safe_name = home_name.replace("\r", " ").replace("\n", " ")
    print(f"{home_id} {safe_name}")


def _choose_home(homes: object) -> int:
    pairs: list[tuple[str, str]] = []
    for home in iter_homes(homes):
        pair = _home_pair(home)
        if pair is not None:
            pairs.append(pair)
    if len(pairs) == 0:
        return _fail("login_failed")
    for home_id, home_name in pairs:
        _print_home_line(home_id, home_name)
    if len(pairs) == 1:
        print(f"SMART_HOME_HOME_ID={pairs[0][0]}")
        return 0
    sys.stdout.write("home_id:\n")
    sys.stdout.flush()
    selected = sys.stdin.readline()
    if selected == "":
        return _fail("login_failed")
    selected = selected.strip()
    known = {home_id for home_id, _name in pairs}
    if selected not in known:
        return _fail("login_failed")
    print(f"SMART_HOME_HOME_ID={selected}")
    return 0


async def _close(client) -> None:
    if client is None:
        return
    deinit = getattr(type(client), "deinit_async", None)
    if deinit is None:
        return
    try:
        await client.deinit_async()
    except Exception:
        return


async def _login(settings: Settings) -> int:
    if not settings.redirect_allowed():
        return _fail("SMART_HOME_REDIRECT_URI")
    silence_miot_cloud()
    ensure_state_dir(settings.state_dir)
    device_uuid = load_or_create_uuid(settings.state_dir)
    oauth = open_oauth_client(settings.redirect_uri, device_uuid)
    http = None
    try:
        url = oauth.gen_auth_url()
        sys.stdout.write(url + "\n")
        sys.stdout.write("redirect:\n")
        sys.stdout.flush()
        pasted = sys.stdin.readline()
        if pasted.strip() == "":
            return _fail("login_failed")
        extracted = _parse_redirect(pasted)
        if extracted is None:
            return _fail("login_failed")
        code, state = extracted
        if await oauth.check_state_async(state) is not True:
            return _fail("login_failed")
        info = await oauth.get_access_token_async(code)
        save_oauth(
            settings.state_dir,
            info.access_token,
            info.refresh_token,
            int(info.expires_ts),
        )
        http = open_http_client(info.access_token)
        homes = await http.get_homes_async(fetch_share_home=False)
        return _choose_home(homes)
    except Exception:
        app_log("login", "login_failed")
        return _fail("login_failed")
    finally:
        await _close(http)
        await _close(oauth)


async def _homes(settings: Settings) -> int:
    silence_miot_cloud()
    if not logged_in(settings.state_dir):
        return _fail("not_logged_in")
    oauth = read_oauth(settings.state_dir)
    if oauth is None:
        return _fail("not_logged_in")
    http = open_http_client(oauth["access_token"])
    try:
        refreshed = await refresh_if_needed(settings, http)
        if refreshed is False:
            app_log("refresh", "refresh_failed")
            return _fail("refresh_failed")
        homes = await http.get_homes_async(fetch_share_home=False)
        for home in iter_homes(homes):
            pair = _home_pair(home)
            if pair is not None:
                _print_home_line(pair[0], pair[1])
        return 0
    except Exception:
        app_log("homes", "homes_failed")
        return _fail("homes_failed")
    finally:
        await _close(http)


async def _serve(settings: Settings) -> None:
    silence_miot_cloud()
    client = None
    runner = None
    try:
        oauth = read_oauth(settings.state_dir)
        if oauth is not None:
            client = open_http_client(oauth["access_token"])
        app = create_app(settings, client)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, REQUIRED_BIND, REQUIRED_PORT)
        await site.start()
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:
                pass
        await stop.wait()
    finally:
        parser = None
        if runner is not None:
            parser = runner.app.get("spec_parser")
            await runner.cleanup()
        if parser is not None:
            try:
                await parser.deinit_async()
            except Exception:
                pass
        await _close(client)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="smart-home")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("login")
    sub.add_parser("homes")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", default=None)
    return parser


def run(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        settings = load_settings(bind_override=args.host, port_override=args.port)
        errors = serve_config_errors(settings)
        if errors:
            for name in errors:
                print(name, file=sys.stderr)
            return 1
        _configure_logging()
        try:
            asyncio.run(_serve(settings))
        except KeyboardInterrupt:
            return 0
        except Exception:
            app_log("serve", "serve_failed")
            return _fail("serve_failed")
        return 0
    settings = load_settings()
    _configure_logging()
    if args.command == "login":
        try:
            return asyncio.run(_login(settings))
        except KeyboardInterrupt:
            return _fail("login_failed")
    if args.command == "homes":
        try:
            return asyncio.run(_homes(settings))
        except KeyboardInterrupt:
            return _fail("homes_failed")
    return _fail("bad_request")


def main(argv: list[str] | None = None) -> None:
    sys.exit(run(argv))


if __name__ == "__main__":
    main()
